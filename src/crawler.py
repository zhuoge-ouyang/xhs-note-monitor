"""小红书独立持久化浏览器会话、登录态管理与 24 小时新笔记/原图抓取引擎。"""

from __future__ import annotations

import json
import os
import random
import re
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Callable, Optional
from urllib.parse import parse_qs, quote, urlparse

import httpx
from playwright.sync_api import BrowserContext, Page, Response, sync_playwright

from .classifier import classify_note
from .models import AccountConfig, AppConfig, CrawlRunResult, NoteRecord
from .paths import AVATARS_DIR, BROWSER_PROFILE_DIR, ensure_runtime_dirs
from .storage import NoteStorage, _guess_extension, sanitize_filename

LogCallback = Callable[[str, str], None]  # (level, message)
ProgressCallback = Callable[[dict[str, Any]], None]

# 在小红书页面中解包 __INITIAL_STATE__（兼容 Vue3 Ref / Pinia 响应式对象）
JS_EXTRACT_PROFILE_NOTES = """
() => {
  const unwrap = (v) => (v && typeof v === 'object' && '_rawValue' in v) ? v._rawValue : (v && typeof v === 'object' && 'value' in v && Object.keys(v).length <= 4 ? v.value : v);
  const state = window.__INITIAL_STATE__;
  if (!state) return { userInfo: null, notes: [], loggedIn: null };
  const userState = state.user || {};
  const userPageData = unwrap(userState.userPageData) || {};
  const basicInfo = (userPageData.basicInfo) || {};
  const loggedIn = unwrap(userState.loggedIn);
  const rawNotes = unwrap(userState.notes) || [];
  const flatNotes = [];
  const pushNote = (item) => {
    if (!item || typeof item !== 'object') return;
    if (Array.isArray(item)) {
      item.forEach(pushNote);
      return;
    }
    const card = item.noteCard || item.note_card || item;
    const noteId = item.id || item.noteId || item.note_id || card.noteId || card.note_id || '';
    if (!noteId) return;
    const interact = card.interactInfo || card.interact_info || {};
    flatNotes.push({
      note_id: String(noteId),
      xsec_token: String(item.xsecToken || item.xsec_token || card.xsecToken || card.xsec_token || ''),
      title: String(card.displayTitle || card.display_title || card.title || ''),
      type: String(card.type || 'normal'),
      is_pinned: Boolean(interact.sticky || card.sticky || item.sticky || false),
      liked_count: String(interact.likedCount || interact.liked_count || '0'),
    });
  };
  pushNote(rawNotes);
  const domAvatarEl = document.querySelector('.avatar-wrapper img, .user-image, img[class*="avatar"]');
  const avatar = basicInfo.imageb || basicInfo.images || basicInfo.image || (domAvatarEl && domAvatarEl.src) || '';
  return {
    loggedIn: typeof loggedIn === 'boolean' ? loggedIn : null,
    userInfo: {
      nickname: basicInfo.nickname || '',
      red_id: basicInfo.redId || basicInfo.red_id || '',
      desc: basicInfo.desc || '',
      avatar: avatar,
    },
    notes: flatNotes,
  };
}
"""

JS_EXTRACT_NOTE_DETAIL = """
(noteId) => {
  const unwrap = (v) => (v && typeof v === 'object' && '_rawValue' in v) ? v._rawValue : (v && typeof v === 'object' && 'value' in v && Object.keys(v).length <= 4 ? v.value : v);
  const state = window.__INITIAL_STATE__;
  if (!state || !state.note) return null;
  const detailMap = unwrap(state.note.noteDetailMap) || {};
  let entry = detailMap[noteId];
  if (!entry) {
    const keys = Object.keys(detailMap);
    if (keys.length > 0) entry = detailMap[keys[0]];
  }
  if (!entry) return null;
  const note = unwrap(entry.note) || entry.note || entry;
  if (!note || typeof note !== 'object') return null;
  return JSON.parse(JSON.stringify(note));
}
"""

JS_EXTRACT_SELF_USER = """
() => {
  const unwrap = (v) => (v && typeof v === 'object' && '_rawValue' in v) ? v._rawValue : v;
  const state = window.__INITIAL_STATE__;
  if (!state || !state.user) return null;
  const info = unwrap(state.user.userInfo) || {};
  const loggedIn = unwrap(state.user.loggedIn);
  return {
    loggedIn: Boolean(loggedIn || (info && (info.userId || info.user_id) && !info.guest)),
    guest: Boolean(info && info.guest),
    nickname: (info && (info.nickname || info.nickName)) || '',
    userId: (info && (info.userId || info.user_id)) || '',
    redId: (info && (info.redId || info.red_id)) || '',
  };
}
"""

TOPIC_TAG_RE = re.compile(r"#([^#\s\[\]]+)(?:\[话题\])?#?")


def detect_system_browser(custom_path: str = "") -> Optional[str]:
    """自动寻找本机已安装的 Chrome 或 Edge 浏览器，避免打包数百 MB 浏览器内核。"""
    if custom_path and Path(custom_path).exists():
        return custom_path

    candidates = [
        Path(os.environ.get("PROGRAMFILES", r"C:\Program Files")) / "Google/Chrome/Application/chrome.exe",
        Path(os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)")) / "Google/Chrome/Application/chrome.exe",
        Path(os.environ.get("LOCALAPPDATA", "")) / "Google/Chrome/Application/chrome.exe",
        Path(os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)")) / "Microsoft/Edge/Application/msedge.exe",
        Path(os.environ.get("PROGRAMFILES", r"C:\Program Files")) / "Microsoft/Edge/Application/msedge.exe",
        Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft/Edge/Application/msedge.exe",
    ]
    for path in candidates:
        if path and path.is_file():
            return str(path)
    return None


def extract_note_url_info(raw_text: str) -> tuple[str, str, str]:
    """从单条链接或小红书 App 分享文本中提取 (url, note_id, xsec_token)。"""
    text = (raw_text or "").strip()
    if not text:
        return "", "", ""
    url_match = re.search(r"https?://[^\s\"'<>，。！？）】》]+", text)
    url = url_match.group(0).rstrip(".,;!?，。；！？）)】") if url_match else text
    if not url.startswith(("http://", "https://")):
        # 支持直接贴 24 位 note_id
        if re.fullmatch(r"[0-9a-fA-F]{24}", text):
            return f"https://www.xiaohongshu.com/explore/{text}", text, ""
        return "", "", ""

    parsed = urlparse(url)
    qs = parse_qs(parsed.query)
    xsec_token = (qs.get("xsec_token") or [""])[0].strip()

    note_id = ""
    m = re.search(r"/(?:explore|discovery/item|note)/([0-9a-zA-Z]+)", parsed.path or "")
    if m:
        note_id = m.group(1).strip()
    return url, note_id, xsec_token


def _normalize_url(url: str) -> str:
    if not url:
        return ""
    u = url.strip()
    if u.startswith("//"):
        return "https:" + u
    if u.startswith("http://"):
        return "https://" + u[len("http://"):]
    return u


def _safe_int(val: Any) -> int:
    try:
        return int(val or 0)
    except (TypeError, ValueError):
        return 0


def _codec_priority(codec_name: str) -> int:
    """按 Windows 桌面端兼容性排序：H.264 最高，其次 H.265、AV1，其余垫底。"""
    c = (codec_name or "").strip().lower()
    if any(k in c for k in ("h264", "avc", "264")):
        return 3
    if any(k in c for k in ("h265", "hevc", "265")):
        return 2
    if "av1" in c:
        return 1
    return 0


def extract_video_candidates(video_obj: Any, extra_urls: Optional[list[str]] = None) -> list[str]:
    """从笔记 video 结构中提取所有 MP4 候选直链（兼容动态混淆的 stream 键名，优选 1080P H.264）。"""
    streams_to_scan: list[dict[str, Any]] = []
    if isinstance(video_obj, dict):
        media = video_obj.get("media")
        if isinstance(media, dict) and isinstance(media.get("stream"), dict):
            streams_to_scan.append(media["stream"])

        # 兼容 mediaV2 / media_v2（小红书有时将其编码为 JSON 字符串）
        for v2_key in ("mediaV2", "media_v2"):
            media_v2 = video_obj.get(v2_key)
            if isinstance(media_v2, str) and media_v2.strip():
                try:
                    media_v2 = json.loads(media_v2)
                except Exception:
                    media_v2 = None
            if isinstance(media_v2, dict) and isinstance(media_v2.get("stream"), dict):
                streams_to_scan.append(media_v2["stream"])

    ranked_entries: list[tuple[tuple[int, int, int, int], list[str]]] = []
    for stream in streams_to_scan:
        for group_key, candidates in stream.items():
            if not isinstance(candidates, list):
                continue
            for item in candidates:
                if not isinstance(item, dict):
                    continue
                urls: list[str] = []
                master = _normalize_url(str(item.get("master_url") or item.get("masterUrl") or ""))
                if master.startswith("https://"):
                    urls.append(master)
                for b_url in item.get("backup_urls") or item.get("backupUrls") or []:
                    norm_b = _normalize_url(str(b_url or ""))
                    if norm_b.startswith("https://") and norm_b not in urls:
                        urls.append(norm_b)
                if not urls:
                    continue

                codec = str(item.get("video_codec") or item.get("videoCodec") or "").strip()
                if not codec and _codec_priority(str(group_key)) > 0:
                    codec = str(group_key)
                width = _safe_int(item.get("width"))
                height = _safe_int(item.get("height"))
                pixels = width * height
                bitrate = _safe_int(
                    item.get("avg_bitrate")
                    or item.get("avgBitrate")
                    or item.get("video_bitrate")
                    or item.get("videoBitrate")
                )
                size = _safe_int(item.get("size"))
                score = (_codec_priority(codec), pixels, bitrate, size)
                ranked_entries.append((score, urls))

    ranked_entries.sort(key=lambda pair: pair[0], reverse=True)

    ordered_urls: list[str] = []
    for _, urls in ranked_entries:
        for u in urls:
            if u not in ordered_urls:
                ordered_urls.append(u)

    # 追加通过网络层兜底捕获到的真实播放流（放末尾或仅在主解析为空时生效）
    for raw_u in extra_urls or []:
        norm_u = _normalize_url(str(raw_u or ""))
        if norm_u.startswith("https://") and norm_u not in ordered_urls:
            ordered_urls.append(norm_u)

    return ordered_urls


def download_account_avatar(
    account_id: str,
    avatar_url: str,
    avatars_dir: Path = AVATARS_DIR,
) -> str:
    """下载并本地缓存 UP 主真实高清头像，返回文件名（供 /avatar/<filename> 安全访问）。"""
    url = _normalize_url(avatar_url)
    if not url or not url.startswith("https://"):
        return ""
    avatars_dir.mkdir(parents=True, exist_ok=True)
    safe_id = sanitize_filename(account_id or "account", max_len=48, fallback="account")
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
        ),
        "Referer": "https://www.xiaohongshu.com/",
    }
    try:
        with httpx.Client(timeout=20.0, follow_redirects=True, headers=headers) as client:
            resp = client.get(url)
            resp.raise_for_status()
            if not resp.content:
                return ""
            ext = _guess_extension(url, resp.headers.get("content-type", ""), ".jpg")
            filename = f"{safe_id}{ext}"
            target = avatars_dir / filename
            target.write_bytes(resp.content)
            return filename
    except Exception:
        return ""


def parse_note_detail_payload(
    raw: dict[str, Any],
    account: AccountConfig,
    note_url: str,
    rules: list[Any],
    is_pinned: bool = False,
    auto_smart_classify: bool = True,
) -> Optional[NoteRecord]:
    """将小红书 feed / __INITIAL_STATE__ 的单篇笔记结构解析为标准 NoteRecord。"""
    if not isinstance(raw, dict):
        return None
    card = raw.get("note_card") or raw.get("noteCard") or raw
    if not isinstance(card, dict):
        return None

    note_id = str(
        card.get("note_id")
        or card.get("noteId")
        or raw.get("id")
        or raw.get("note_id")
        or ""
    ).strip()
    if not note_id:
        return None

    title = str(card.get("title") or card.get("display_title") or card.get("displayTitle") or "").strip()
    desc = str(card.get("desc") or "").strip()
    note_type = str(card.get("type") or "normal").strip().lower()
    ip_location = str(card.get("ip_location") or card.get("ipLocation") or "").strip()

    # 时间戳解析（毫秒）
    ts_raw = (
        card.get("time")
        or card.get("create_time")
        or card.get("createTime")
        or card.get("last_update_time")
        or card.get("lastUpdateTime")
        or 0
    )
    try:
        ts_val = int(ts_raw)
    except (TypeError, ValueError):
        ts_val = 0
    if 0 < ts_val < 10_000_000_000:
        ts_val *= 1000

    if ts_val > 0:
        dt = datetime.fromtimestamp(ts_val / 1000.0)
        publish_time = dt.strftime("%Y-%m-%d %H:%M:%S")
        publish_date = dt.strftime("%Y-%m-%d")
    else:
        publish_time = ""
        publish_date = ""

    # 话题标签
    tags: list[str] = []
    for tag_item in card.get("tag_list") or card.get("tagList") or []:
        if isinstance(tag_item, dict):
            t_name = str(tag_item.get("name") or "").strip()
            if t_name and t_name not in tags:
                tags.append(t_name)
    for m in TOPIC_TAG_RE.findall(desc):
        clean_t = m.strip()
        if clean_t and clean_t not in tags:
            tags.append(clean_t)

    # 互动数据
    interact = card.get("interact_info") or card.get("interactInfo") or {}
    liked = str(interact.get("liked_count") or interact.get("likedCount") or "0")
    collected = str(interact.get("collected_count") or interact.get("collectedCount") or "0")
    comment = str(interact.get("comment_count") or interact.get("commentCount") or "0")
    share = str(interact.get("share_count") or interact.get("shareCount") or "0")

    # 全部高清原图提取（按 scene 优先挑选 WB_DFT 原图）
    image_urls: list[str] = []
    for img in card.get("image_list") or card.get("imageList") or []:
        if not isinstance(img, dict):
            continue
        chosen = ""
        info_list = img.get("info_list") or img.get("infoList") or []
        for info in info_list:
            if isinstance(info, dict) and str(info.get("image_scene") or info.get("imageScene") or "").upper() == "WB_DFT":
                if info.get("url"):
                    chosen = str(info["url"])
                    break
        if not chosen:
            chosen = str(
                img.get("url_default")
                or img.get("urlDefault")
                or img.get("url")
                or img.get("url_pre")
                or img.get("urlPre")
                or ""
            )
        if not chosen and info_list and isinstance(info_list[0], dict):
            chosen = str(info_list[0].get("url") or "")
        chosen = _normalize_url(chosen)
        if chosen and chosen not in image_urls:
            image_urls.append(chosen)

    # 视频直链提取（遍历所有 stream 分组兼容混淆键名，按 H.264 与清晰度优选高清原片）
    captured_video_urls = raw.get("_captured_video_urls") if isinstance(raw.get("_captured_video_urls"), list) else []
    video_candidates = extract_video_candidates(card.get("video"), extra_urls=captured_video_urls)
    video_url = video_candidates[0] if video_candidates else ""
    video_backup_urls = video_candidates[1:8]

    # 作者昵称回填
    user_obj = card.get("user") or {}
    real_author = str(user_obj.get("nickname") or user_obj.get("nick_name") or "").strip() or account.name

    # 自动智能分类（自定义规则 + 跨领域内容自适应语义识别 + 话题自动归纳）
    cls_res = classify_note(
        title=title,
        desc=desc,
        tags=tags,
        note_type=note_type,
        rules=rules,
        auto_smart=auto_smart_classify,
        account_hint=account.auto_classify_hint or account.notes,
    )

    return NoteRecord(
        note_id=note_id,
        account_id=account.id,
        account_name=real_author,
        title=title or (desc[:24] if desc else "无标题笔记"),
        desc=desc,
        note_type="video" if (note_type == "video" or bool(video_url)) else "normal",
        publish_time=publish_time,
        publish_timestamp_ms=ts_val,
        publish_date=publish_date,
        captured_at=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        category=cls_res.category,
        category_color=cls_res.color,
        classify_source=cls_res.source,
        matched_keywords=cls_res.matched_keywords,
        tags=tags,
        liked_count=liked,
        collected_count=collected,
        comment_count=comment,
        share_count=share,
        note_url=note_url,
        image_urls=image_urls,
        video_url=video_url,
        video_backup_urls=video_backup_urls,
        is_pinned=is_pinned,
        ip_location=ip_location,
    )


class XiaohongshuCrawler:
    """小红书持久化浏览器爬取引擎（串行安全访问 browser_profile）。"""

    def __init__(self, storage: NoteStorage, log_cb: Optional[LogCallback] = None) -> None:
        ensure_runtime_dirs()
        self.storage = storage
        self._log_cb = log_cb
        self._browser_lock = threading.Lock()
        self._cancel_event = threading.Event()

    def _log(self, level: str, message: str) -> None:
        if self._log_cb:
            self._log_cb(level, message)

    def request_cancel(self) -> None:
        self._cancel_event.set()

    def _launch_context(self, p: Any, headless: bool, browser_executable: str = "") -> BrowserContext:
        exe = detect_system_browser(browser_executable)
        if not exe:
            raise RuntimeError("未检测到本机 Chrome 或 Edge 浏览器，请在设置中指定浏览器路径。")
        return p.chromium.launch_persistent_context(
            user_data_dir=str(BROWSER_PROFILE_DIR),
            executable_path=exe,
            headless=headless,
            viewport={"width": 1366, "height": 860},
            locale="zh-CN",
            timezone_id="Asia/Shanghai",
            args=[
                "--disable-blink-features=AutomationControlled",
                "--no-first-run",
                "--no-default-browser-check",
            ],
        )

    def _check_page_logged_in(self, context: BrowserContext, page: Page) -> dict[str, Any]:
        """在当前页面上下文中综合 Cookie 与页面用户信息判断登录态。"""
        cookies = context.cookies("https://www.xiaohongshu.com")
        cookie_names = {c.get("name") for c in cookies}
        has_session = "web_session" in cookie_names

        user_meta: dict[str, Any] = {}
        try:
            res = page.evaluate(JS_EXTRACT_SELF_USER)
            if isinstance(res, dict):
                user_meta = res
        except Exception:
            pass

        logged_in = bool(has_session and not user_meta.get("guest", False))
        if user_meta.get("loggedIn") is True:
            logged_in = True
        return {
            "logged_in": logged_in,
            "nickname": str(user_meta.get("nickname") or ""),
            "red_id": str(user_meta.get("redId") or ""),
            "user_id": str(user_meta.get("userId") or ""),
        }

    def check_login_status(self, browser_executable: str = "", quick_only: bool = False) -> dict[str, Any]:
        """检测独立浏览器档案中的小红书登录状态。"""
        if not BROWSER_PROFILE_DIR.exists() or not any(BROWSER_PROFILE_DIR.iterdir()):
            return {
                "logged_in": False,
                "nickname": "",
                "message": "尚未登录小红书，请点击「登录小红书」扫码。",
            }

        if quick_only:
            # 仅快速检查档案是否存在，避免启动界面时卡顿
            cookies_db = BROWSER_PROFILE_DIR / "Default" / "Network" / "Cookies"
            alt_db = BROWSER_PROFILE_DIR / "Default" / "Cookies"
            has_profile = cookies_db.exists() or alt_db.exists()
            return {
                "logged_in": has_profile,
                "nickname": "",
                "unverified": True,
                "message": "已检测到本地登录档案（抓取时会自动校验有效性）。" if has_profile else "尚未登录小红书。",
            }

        if not self._browser_lock.acquire(blocking=False):
            return {"logged_in": False, "busy": True, "message": "浏览器正在执行任务中，请稍候。"}

        try:
            with sync_playwright() as p:
                context = self._launch_context(p, headless=True, browser_executable=browser_executable)
                try:
                    page = context.pages[0] if context.pages else context.new_page()
                    me_payload: dict[str, Any] = {}

                    def on_resp(resp: Response) -> None:
                        if "/api/sns/web/v2/user/me" in resp.url:
                            try:
                                data = resp.json()
                                if isinstance(data, dict) and isinstance(data.get("data"), dict):
                                    me_payload.update(data["data"])
                            except Exception:
                                pass

                    page.on("response", on_resp)
                    page.goto("https://www.xiaohongshu.com/explore", wait_until="domcontentloaded", timeout=25000)
                    page.wait_for_timeout(2500)

                    status = self._check_page_logged_in(context, page)
                    if me_payload:
                        is_guest = bool(me_payload.get("guest", True))
                        status["logged_in"] = not is_guest
                        status["nickname"] = str(me_payload.get("nickname") or status["nickname"])
                        status["red_id"] = str(me_payload.get("red_id") or status["red_id"])

                    status["message"] = (
                        f"已登录：{status['nickname'] or '小红书账号'}"
                        if status["logged_in"]
                        else "登录态已过期或未登录，请重新扫码。"
                    )
                    return status
                finally:
                    context.close()
        except Exception as exc:
            return {"logged_in": False, "nickname": "", "message": f"状态检测异常：{exc}"}
        finally:
            self._browser_lock.release()

    def open_login_window(
        self,
        browser_executable: str = "",
        timeout_sec: int = 300,
    ) -> dict[str, Any]:
        """打开独立的真实 Chrome 窗口供用户手动扫码登录，并自动保存会话。"""
        if not self._browser_lock.acquire(blocking=False):
            return {"success": False, "logged_in": False, "message": "当前有抓取或登录窗口正在运行，请先完成。"}

        self._log("info", "正在打开独立的小红书登录窗口，请在弹出的浏览器中扫码登录…")
        try:
            with sync_playwright() as p:
                context = self._launch_context(p, headless=False, browser_executable=browser_executable)
                try:
                    page = context.pages[0] if context.pages else context.new_page()
                    me_payload: dict[str, Any] = {}

                    def on_resp(resp: Response) -> None:
                        if "/api/sns/web/v2/user/me" in resp.url:
                            try:
                                data = resp.json()
                                if isinstance(data, dict) and isinstance(data.get("data"), dict):
                                    me_payload.update(data["data"])
                            except Exception:
                                pass

                    page.on("response", on_resp)
                    page.goto("https://www.xiaohongshu.com/explore", wait_until="domcontentloaded", timeout=30000)

                    deadline = time.time() + timeout_sec
                    while time.time() < deadline:
                        if page.is_closed():
                            break
                        if me_payload and me_payload.get("guest") is False:
                            nick = str(me_payload.get("nickname") or "小红书账号")
                            self._log("success", f"检测到小红书登录成功：{nick}，正在保存会话…")
                            page.wait_for_timeout(2200)
                            return {
                                "success": True,
                                "logged_in": True,
                                "nickname": nick,
                                "message": f"登录成功（{nick}），会话已本地保存。",
                            }
                        try:
                            st = self._check_page_logged_in(context, page)
                            if st["logged_in"] and st.get("nickname"):
                                self._log("success", f"检测到小红书登录成功：{st['nickname']}，正在保存会话…")
                                page.wait_for_timeout(2000)
                                return {
                                    "success": True,
                                    "logged_in": True,
                                    "nickname": st["nickname"],
                                    "message": f"登录成功（{st['nickname']}），会话已本地保存。",
                                }
                        except Exception:
                            pass
                        time.sleep(1.5)

                    # 用户可能手动登录完直接关闭窗口，最后再检查一次 Cookie
                    cookies = context.cookies("https://www.xiaohongshu.com")
                    if any(c.get("name") == "web_session" for c in cookies):
                        self._log("success", "已保存小红书登录会话。")
                        return {
                            "success": True,
                            "logged_in": True,
                            "nickname": str(me_payload.get("nickname") or ""),
                            "message": "已保存小红书登录会话。",
                        }
                    self._log("warn", "登录窗口已关闭，未检测到有效登录会话。")
                    return {"success": False, "logged_in": False, "message": "未检测到有效登录，请重试扫码。"}
                finally:
                    try:
                        context.close()
                    except Exception:
                        pass
        except Exception as exc:
            self._log("error", f"打开登录窗口失败：{exc}")
            return {"success": False, "logged_in": False, "message": f"打开登录窗口失败：{exc}"}
        finally:
            self._browser_lock.release()

    def _is_captcha_page(self, page: Page) -> bool:
        url = (page.url or "").lower()
        if "captcha" in url or "security" in url:
            return True
        try:
            body_text = page.locator("body").inner_text(timeout=1500)
            if any(k in body_text for k in ("安全验证", "请完成安全验证", "滑动验证")):
                return True
        except Exception:
            pass
        return False

    def _build_profile_url(self, account: AccountConfig) -> str:
        if account.profile_url:
            return account.profile_url.strip()
        if account.user_id:
            return f"https://www.xiaohongshu.com/user/profile/{account.user_id.strip()}"
        return ""

    def _fetch_profile_notes(
        self,
        page: Page,
        account: AccountConfig,
        max_notes: int,
    ) -> tuple[list[dict[str, Any]], str, bool, str]:
        """打开目标主页，拦截官方作品接口并融合 SSR 首屏笔记。

        返回: (notes_list, real_nickname, login_expired, error_msg)
        """
        profile_url = self._build_profile_url(account)
        if not profile_url:
            return [], account.name, False, f"账号「{account.name}」未配置主页链接或 User ID。"

        intercepted_notes: list[dict[str, Any]] = []
        api_login_expired = False

        def on_response(resp: Response) -> None:
            nonlocal api_login_expired
            if "/api/sns/web/v1/user_posted" not in resp.url:
                return
            try:
                payload = resp.json()
            except Exception:
                return
            if not isinstance(payload, dict):
                return
            code = payload.get("code")
            if code in (-100, -101, 401):
                api_login_expired = True
                return
            data = payload.get("data") or {}
            for item in data.get("notes") or []:
                if not isinstance(item, dict):
                    continue
                nid = str(item.get("note_id") or item.get("id") or "").strip()
                if not nid:
                    continue
                interact = item.get("interact_info") or {}
                intercepted_notes.append(
                    {
                        "note_id": nid,
                        "xsec_token": str(item.get("xsec_token") or ""),
                        "title": str(item.get("display_title") or item.get("title") or ""),
                        "type": str(item.get("type") or "normal"),
                        "is_pinned": bool(interact.get("sticky") or item.get("sticky") or False),
                        "liked_count": str(interact.get("liked_count") or "0"),
                    }
                )

        page.on("response", on_response)
        try:
            self._log("info", f"正在访问「{account.name}」主页…")
            page.goto(profile_url, wait_until="domcontentloaded", timeout=35000)
            page.wait_for_timeout(3200)

            if self._is_captcha_page(page):
                return [], account.name, False, "触发小红书安全验证，已主动暂停。请稍后再试或点击登录窗口人工确认。"

            if api_login_expired or "/login" in (page.url or "").lower():
                return [], account.name, True, "小红书登录态已过期，请点击「登录小红书」重新扫码。"

            # 温和滚动一次以触发更多作品加载（如果列表超过首屏）
            if len(intercepted_notes) < max_notes:
                page.mouse.wheel(0, 1200)
                page.wait_for_timeout(1800)

            ssr_data: dict[str, Any] = {}
            try:
                res = page.evaluate(JS_EXTRACT_PROFILE_NOTES)
                if isinstance(res, dict):
                    ssr_data = res
            except Exception:
                pass

            if ssr_data.get("loggedIn") is False and not intercepted_notes:
                return [], account.name, True, "当前处于未登录状态，无法完整读取主页笔记，请重新扫码。"

            real_name = account.name
            u_info = ssr_data.get("userInfo") or {}
            if isinstance(u_info, dict):
                if u_info.get("nickname"):
                    real_name = str(u_info["nickname"]).strip()
                if u_info.get("desc") and not account.auto_classify_hint:
                    account.auto_classify_hint = str(u_info["desc"]).strip()[:200]
                if u_info.get("red_id") and not account.red_id:
                    account.red_id = str(u_info["red_id"]).strip()
                avatar_raw = _normalize_url(str(u_info.get("avatar") or ""))
                if avatar_raw:
                    need_download = (
                        avatar_raw != account.avatar_url
                        or not account.avatar_local
                        or not (AVATARS_DIR / account.avatar_local).is_file()
                    )
                    account.avatar_url = avatar_raw
                    if need_download:
                        saved_avatar = download_account_avatar(account.id, avatar_raw)
                        if saved_avatar:
                            account.avatar_local = saved_avatar
                            self._log("info", f"已同步「{real_name}」真实头像到本地缓存。")

            # 合并 API 拦截结果与 SSR 首屏笔记（按 note_id 去重并保留原顺序）
            merged: list[dict[str, Any]] = []
            seen: set[str] = set()
            for src_list in (intercepted_notes, ssr_data.get("notes") or []):
                for item in src_list:
                    nid = str(item.get("note_id") or "").strip()
                    if not nid or nid in seen:
                        continue
                    seen.add(nid)
                    merged.append(item)
                    if len(merged) >= max_notes:
                        break
                if len(merged) >= max_notes:
                    break

            if not merged:
                return [], real_name, False, (
                    "未能从主页读取到笔记列表（可能主页链接中的临时令牌已过期、页面结构变动或账号暂无公开笔记）。"
                )

            return merged, real_name, False, ""
        finally:
            try:
                page.remove_listener("response", on_response)
            except Exception:
                pass

    def _fetch_note_detail(
        self,
        page: Page,
        note_id: str,
        xsec_token: str,
        direct_url: str = "",
    ) -> tuple[Optional[dict[str, Any]], str, bool, str]:
        """进入单篇笔记详情页，提取完整正文、精准时间戳、高清图片列表和视频地址。"""
        if xsec_token:
            note_url = (
                f"https://www.xiaohongshu.com/explore/{note_id}"
                f"?xsec_token={quote(xsec_token, safe='')}&xsec_source=pc_user"
            )
        elif direct_url:
            note_url = direct_url.strip()
        else:
            note_url = f"https://www.xiaohongshu.com/explore/{note_id}"

        feed_item: dict[str, Any] = {}
        captured_video_urls: list[str] = []
        login_expired = False

        def on_response(resp: Response) -> None:
            nonlocal login_expired
            resp_url = resp.url or ""
            # 兜底监听：记录页面真实播放产生的 MP4 媒体流（仅在页面结构解析不到直链时使用）
            try:
                if resp.status in (200, 206):
                    ct = (resp.headers.get("content-type") or "").lower()
                    url_lower = resp_url.lower()
                    is_video_stream = (
                        ct.startswith("video/mp4")
                        or ("xhscdn.com/stream/" in url_lower and ".m3u8" not in url_lower and ".ts" not in url_lower)
                    )
                    if is_video_stream:
                        norm_v = _normalize_url(resp_url)
                        if norm_v.startswith("https://") and norm_v not in captured_video_urls:
                            captured_video_urls.append(norm_v)
            except Exception:
                pass

            if "/api/sns/web/v1/feed" not in resp_url:
                return
            try:
                payload = resp.json()
            except Exception:
                return
            if not isinstance(payload, dict):
                return
            if payload.get("code") in (-100, -101, 401):
                login_expired = True
                return
            items = (payload.get("data") or {}).get("items") or []
            if items and isinstance(items[0], dict):
                feed_item.update(items[0])

        page.on("response", on_response)
        try:
            page.goto(note_url, wait_until="domcontentloaded", timeout=30000)
            page.wait_for_timeout(2000)

            if self._is_captcha_page(page):
                return None, note_url, False, "访问笔记详情时触发小红书安全验证，已停止本次抓取。"

            if login_expired:
                return None, note_url, True, "小红书登录态已过期。"

            detail_obj: Optional[dict[str, Any]] = None
            if feed_item:
                detail_obj = dict(feed_item)
            else:
                try:
                    ssr_note = page.evaluate(JS_EXTRACT_NOTE_DETAIL, note_id)
                    if isinstance(ssr_note, dict) and (
                        ssr_note.get("noteId") or ssr_note.get("note_id") or ssr_note.get("title") or ssr_note.get("desc")
                    ):
                        detail_obj = dict(ssr_note)
                except Exception:
                    pass

            if not detail_obj:
                return None, note_url, False, f"未能解析笔记 {note_id} 的详情数据。"

            # 若为视频笔记但页面数据结构未解析出直链，按约定启用实播流兜底拦截并显式记录日志
            card = detail_obj.get("note_card") or detail_obj.get("noteCard") or detail_obj
            if isinstance(card, dict) and str(card.get("type") or "").strip().lower() == "video":
                parsed_candidates = extract_video_candidates(card.get("video"))
                if not parsed_candidates:
                    if not captured_video_urls:
                        page.wait_for_timeout(1500)
                    if captured_video_urls:
                        detail_obj["_captured_video_urls"] = list(captured_video_urls)
                        self._log(
                            "warn",
                            f"笔记 {note_id[:10]} 未从结构数据解析出视频直链，已触发实播流兜底捕获（共 {len(captured_video_urls)} 条）。",
                        )
                    else:
                        self._log(
                            "warn",
                            f"笔记 {note_id[:10]} 为视频笔记，但未从页面结构或实播流中获取到视频地址（可能被平台限流或未预加载）。",
                        )

            return detail_obj, note_url, False, ""
        finally:
            try:
                page.remove_listener("response", on_response)
            except Exception:
                pass

    def run_crawl(
        self,
        config: AppConfig,
        window_hours_override: Optional[int] = None,
        target_account_ids: Optional[list[str]] = None,
        progress_cb: Optional[ProgressCallback] = None,
    ) -> CrawlRunResult:
        """执行一次完整的监控账号 24 小时新笔记与图片抓取任务（支持全部启用账号或指定单个账号）。"""
        started_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        self._cancel_event.clear()

        if not self._browser_lock.acquire(blocking=False):
            return CrawlRunResult(
                success=False,
                started_at=started_at,
                finished_at=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                error_message="已有抓取或登录任务正在运行中，请稍候再试。",
            )

        window_hours = int(window_hours_override or config.window_hours or 24)
        cutoff_ms = int((datetime.now() - timedelta(hours=window_hours)).timestamp() * 1000)
        if target_account_ids:
            id_set = set(target_account_ids)
            enabled_accounts = [a for a in config.accounts if a.id in id_set]
        else:
            enabled_accounts = [a for a in config.accounts if a.enabled]

        result = CrawlRunResult(
            success=True,
            started_at=started_at,
            finished_at="",
        )

        if not enabled_accounts:
            result.success = False
            result.error_message = "没有启用任何监控账号，请先在账号设置中启用至少一个目标。"
            result.finished_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            self._browser_lock.release()
            return result

        def emit_progress(stage: str, current: int = 0, total: int = 0, detail: str = "") -> None:
            if progress_cb:
                progress_cb({"stage": stage, "current": current, "total": total, "detail": detail})

        try:
            self._log("info", f"开始抓取任务：检查 {len(enabled_accounts)} 个账号近 {window_hours} 小时内新笔记…")
            emit_progress("starting", 0, len(enabled_accounts), "正在启动独立浏览器会话…")

            with sync_playwright() as p:
                context = self._launch_context(
                    p,
                    headless=config.headless_crawl,
                    browser_executable=config.browser_executable,
                )
                try:
                    page = context.pages[0] if context.pages else context.new_page()

                    # 先校验登录态
                    page.goto("https://www.xiaohongshu.com/explore", wait_until="domcontentloaded", timeout=30000)
                    page.wait_for_timeout(2000)
                    if self._is_captcha_page(page):
                        result.success = False
                        result.error_message = "触发小红书安全验证，已主动暂停。请稍后再试或打开登录窗口确认。"
                        self._log("warn", result.error_message)
                        return result

                    login_info = self._check_page_logged_in(context, page)
                    if not login_info["logged_in"]:
                        result.success = False
                        result.login_expired = True
                        result.error_message = "尚未登录小红书或登录态已过期，请先点击「登录小红书」扫码。"
                        self._log("warn", result.error_message)
                        return result

                    for acc_idx, acc in enumerate(enabled_accounts, start=1):
                        if self._cancel_event.is_set():
                            self._log("warn", "任务已被手动中止。")
                            break

                        result.accounts_checked += 1
                        emit_progress("profile", acc_idx, len(enabled_accounts), f"正在读取「{acc.name}」主页…")

                        profile_notes, real_name, expired, err_msg = self._fetch_profile_notes(
                            page, acc, max_notes=config.max_scan_notes
                        )
                        if expired:
                            result.success = False
                            result.login_expired = True
                            result.error_message = err_msg
                            self._log("warn", err_msg)
                            break
                        if err_msg:
                            result.success = False
                            result.error_message = err_msg
                            self._log("error", err_msg)
                            continue

                        if real_name and real_name != acc.name:
                            acc.name = real_name

                        self._log("info", f"「{acc.name}」主页发现 {len(profile_notes)} 篇近期笔记，开始筛选近 {window_hours} 小时新帖…")

                        consecutive_older = 0
                        total_candidates = len(profile_notes)

                        for idx, item in enumerate(profile_notes, start=1):
                            if self._cancel_event.is_set():
                                break

                            nid = item["note_id"]
                            xsec = item.get("xsec_token", "")
                            is_pinned = bool(item.get("is_pinned", False))
                            short_title = item.get("title") or nid[:10]
                            result.notes_scanned += 1

                            emit_progress(
                                "note",
                                idx,
                                total_candidates,
                                f"核查 ({idx}/{total_candidates})：{short_title[:20]}",
                            )

                            if self.storage.has_note(nid):
                                result.skipped_existing += 1
                                self._log("info", f"已存档跳过：{short_title}")
                                continue

                            # 控制请求节奏，友好访问
                            delay = max(1.0, config.request_delay_sec) + random.uniform(0.2, 1.1)
                            time.sleep(delay)

                            raw_detail, note_url, detail_expired, detail_err = self._fetch_note_detail(
                                page, nid, xsec
                            )
                            if detail_expired:
                                result.success = False
                                result.login_expired = True
                                result.error_message = detail_err
                                self._log("warn", detail_err)
                                break
                            if detail_err or not raw_detail:
                                self._log("warn", detail_err or f"跳过无法解析的笔记：{short_title}")
                                if "安全验证" in (detail_err or ""):
                                    result.success = False
                                    result.error_message = detail_err
                                    break
                                continue

                            rec = parse_note_detail_payload(
                                raw=raw_detail,
                                account=acc,
                                note_url=note_url,
                                rules=config.categories,
                                is_pinned=is_pinned,
                                auto_smart_classify=config.auto_smart_classify,
                            )
                            if not rec:
                                continue

                            # 精准判断发布时间是否在窗口内
                            if rec.publish_timestamp_ms > 0 and rec.publish_timestamp_ms < cutoff_ms:
                                result.skipped_older += 1
                                self._log(
                                    "info",
                                    f"超出 {window_hours} 小时范围跳过：{rec.title}（发布于 {rec.publish_time}）",
                                )
                                if not is_pinned:
                                    consecutive_older += 1
                                    if consecutive_older >= 3:
                                        self._log("info", f"已连续遇到 3 篇超过 {window_hours} 小时的旧笔记，提前结束本账号扫描。")
                                        break
                                continue

                            consecutive_older = 0
                            self._log(
                                "info",
                                f"命中新笔记 [{rec.category}]：{rec.title}（{rec.publish_time}，{len(rec.image_urls)} 图）",
                            )

                            saved_rec, img_cnt, vid_cnt = self.storage.save_note(
                                rec,
                                download_media=True,
                                download_video=config.download_videos,
                                log_fn=lambda msg: self._log("warn", msg),
                            )
                            result.new_notes.append(saved_rec)
                            result.images_downloaded += img_cnt
                            result.videos_downloaded += vid_cnt
                            self._log(
                                "success",
                                f"已归档 [{saved_rec.category}]《{saved_rec.title}》— 保存 {img_cnt} 张图片"
                                + (f" + {vid_cnt} 个视频" if vid_cnt else ""),
                            )

                        if result.login_expired or (not result.success and "安全验证" in result.error_message):
                            break
                finally:
                    try:
                        context.close()
                    except Exception:
                        pass
        except Exception as exc:
            result.success = False
            result.error_message = f"抓取过程出现异常：{exc}"
            self._log("error", result.error_message)
        finally:
            result.finished_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            emit_progress("idle", 0, 0, "抓取结束")
            self._browser_lock.release()

        if result.success:
            self._log(
                "success",
                f"本轮巡检完成：新增 {len(result.new_notes)} 篇笔记、下载 {result.images_downloaded} 张图片"
                + (f"、{result.videos_downloaded} 个视频" if result.videos_downloaded else "")
                + f"（已存在跳过 {result.skipped_existing} 篇，超时段跳过 {result.skipped_older} 篇）。",
            )
        return result

    def repair_missing_videos(
        self,
        config: AppConfig,
        target_account_ids: Optional[list[str]] = None,
        note_ids: Optional[list[str]] = None,
        progress_cb: Optional[ProgressCallback] = None,
    ) -> dict[str, Any]:
        """为已归档但缺失本地 video.mp4 的视频笔记原地补抓高清视频原片并更新台账。"""
        self._cancel_event.clear()
        acc_filter = target_account_ids[0] if (target_account_ids and len(target_account_ids) == 1) else ""
        missing = self.storage.list_missing_video_notes(account_id=acc_filter, note_ids=note_ids)
        if target_account_ids and len(target_account_ids) > 1:
            id_set = set(target_account_ids)
            missing = [r for r in missing if r.account_id in id_set]

        if not missing:
            return {
                "ok": True,
                "repaired": 0,
                "failed": 0,
                "total": 0,
                "login_expired": False,
                "message": "所有视频笔记都已保存到本地，无需补下。",
            }

        if not self._browser_lock.acquire(blocking=False):
            return {
                "ok": False,
                "repaired": 0,
                "failed": 0,
                "total": len(missing),
                "login_expired": False,
                "message": "浏览器正忙，请等当前任务完成后再补下视频。",
            }

        def emit_progress(stage: str, current: int = 0, total: int = 0, detail: str = "") -> None:
            if progress_cb:
                progress_cb({"stage": stage, "current": current, "total": total, "detail": detail})

        repaired = 0
        failed = 0
        total = len(missing)
        login_expired = False
        err_msg = ""

        # 按账号分组，便于一次性拉取新鲜的 xsec_token
        grouped: dict[str, list[NoteRecord]] = {}
        for rec in missing:
            grouped.setdefault(rec.account_id, []).append(rec)
        account_map = {a.id: a for a in config.accounts}

        try:
            self._log("info", f"开始补下缺失视频：共检测到 {total} 篇视频笔记尚未保存原片…")
            emit_progress("video_repair", 0, total, f"准备补下 {total} 个缺失视频…")

            with sync_playwright() as p:
                context = self._launch_context(
                    p,
                    headless=config.headless_crawl,
                    browser_executable=config.browser_executable,
                )
                try:
                    page = context.pages[0] if context.pages else context.new_page()
                    page.goto("https://www.xiaohongshu.com/explore", wait_until="domcontentloaded", timeout=30000)
                    page.wait_for_timeout(1800)

                    if self._is_captcha_page(page):
                        err_msg = "触发小红书安全验证，已暂停补下视频。请稍后再试。"
                        self._log("warn", err_msg)
                        return {"ok": False, "repaired": 0, "failed": total, "total": total, "login_expired": False, "message": err_msg}

                    login_info = self._check_page_logged_in(context, page)
                    if not login_info["logged_in"]:
                        login_expired = True
                        err_msg = "小红书登录态已过期，请重新扫码后再补下视频。"
                        self._log("warn", err_msg)
                        return {"ok": False, "repaired": 0, "failed": total, "total": total, "login_expired": True, "message": err_msg}

                    processed = 0
                    for acc_id, recs in grouped.items():
                        if self._cancel_event.is_set():
                            break
                        acc_cfg = account_map.get(acc_id)
                        fresh_tokens: dict[str, str] = {}
                        if acc_cfg:
                            profile_notes, _, expired, p_err = self._fetch_profile_notes(
                                page, acc_cfg, max_notes=max(config.max_scan_notes, 40)
                            )
                            if expired:
                                login_expired = True
                                err_msg = p_err
                                self._log("warn", err_msg)
                                break
                            if p_err and "安全验证" in p_err:
                                err_msg = p_err
                                self._log("warn", err_msg)
                                break
                            for item in profile_notes:
                                if item.get("note_id") and item.get("xsec_token"):
                                    fresh_tokens[item["note_id"]] = item["xsec_token"]

                        for rec in recs:
                            if self._cancel_event.is_set():
                                break
                            processed += 1
                            emit_progress(
                                "video_repair",
                                processed,
                                total,
                                f"补下视频 ({processed}/{total})：{rec.title[:18]}",
                            )
                            xsec = fresh_tokens.get(rec.note_id, "")
                            if not xsec and rec.note_url:
                                qs = parse_qs(urlparse(rec.note_url).query)
                                xsec = (qs.get("xsec_token") or [""])[0]

                            delay = max(1.0, config.request_delay_sec) + random.uniform(0.2, 0.9)
                            time.sleep(delay)

                            raw_detail, _, detail_expired, detail_err = self._fetch_note_detail(
                                page, rec.note_id, xsec, direct_url=rec.note_url
                            )
                            if detail_expired:
                                login_expired = True
                                err_msg = detail_err
                                self._log("warn", err_msg)
                                break
                            if detail_err or not raw_detail:
                                failed += 1
                                self._log("warn", f"补下失败《{rec.title}》：{detail_err or '详情为空'}")
                                if "安全验证" in (detail_err or ""):
                                    err_msg = detail_err
                                    break
                                continue

                            card = raw_detail.get("note_card") or raw_detail.get("noteCard") or raw_detail
                            captured = (
                                raw_detail.get("_captured_video_urls")
                                if isinstance(raw_detail.get("_captured_video_urls"), list)
                                else []
                            )
                            candidates = extract_video_candidates(
                                card.get("video") if isinstance(card, dict) else {},
                                extra_urls=captured,
                            )
                            if not candidates:
                                failed += 1
                                self._log("warn", f"补下跳过《{rec.title}》：未提取到可用视频直链。")
                                continue

                            updated_rec, ok = self.storage.attach_video_to_note(
                                rec.note_id,
                                candidates,
                                log_fn=lambda msg: self._log("warn", msg),
                            )
                            if ok and updated_rec:
                                repaired += 1
                                self._log("success", f"已补全高清视频：《{updated_rec.title}》→ {Path(updated_rec.local_video).name}")
                            else:
                                failed += 1
                                self._log("warn", f"视频下载全部线路均失败：《{rec.title}》")

                        if login_expired or ("安全验证" in err_msg):
                            break
                finally:
                    try:
                        context.close()
                    except Exception:
                        pass
        except Exception as exc:
            err_msg = f"补下视频异常：{exc}"
            self._log("error", err_msg)
        finally:
            emit_progress("idle", 0, 0, "补下结束")
            self._browser_lock.release()

        if err_msg:
            return {
                "ok": False,
                "repaired": repaired,
                "failed": failed,
                "total": total,
                "login_expired": login_expired,
                "message": err_msg,
            }

        msg = f"视频补全完成：成功补下 {repaired} / {total} 个视频原片" + (f"（{failed} 个失败）" if failed else "。")
        self._log("success" if repaired > 0 else "warn", msg)
        return {
            "ok": repaired > 0 or failed == 0,
            "repaired": repaired,
            "failed": failed,
            "total": total,
            "login_expired": False,
            "message": msg,
        }

    def sync_account_avatars(
        self,
        config: AppConfig,
        target_account_ids: Optional[list[str]] = None,
    ) -> dict[str, Any]:
        """快速拉取监控对象的真实小红书头像、昵称与简介（不翻笔记详情）。"""
        if not self._browser_lock.acquire(blocking=False):
            return {"ok": False, "updated": 0, "message": "浏览器正在执行任务，请稍候再同步头像。"}

        targets = (
            [a for a in config.accounts if a.id in set(target_account_ids)]
            if target_account_ids
            else list(config.accounts)
        )
        updated = 0
        try:
            with sync_playwright() as p:
                context = self._launch_context(
                    p,
                    headless=config.headless_crawl,
                    browser_executable=config.browser_executable,
                )
                try:
                    page = context.pages[0] if context.pages else context.new_page()
                    for acc in targets:
                        url = self._build_profile_url(acc)
                        if not url:
                            continue
                        self._log("info", f"正在同步「{acc.name}」的真实小红书头像…")
                        page.goto(url, wait_until="domcontentloaded", timeout=30000)
                        page.wait_for_timeout(2200)
                        if self._is_captcha_page(page):
                            return {"ok": False, "updated": updated, "message": "触发安全验证，已暂停头像同步。"}
                        ssr_data = page.evaluate(JS_EXTRACT_PROFILE_NOTES) or {}
                        u_info = ssr_data.get("userInfo") if isinstance(ssr_data, dict) else {}
                        if isinstance(u_info, dict):
                            if u_info.get("nickname"):
                                acc.name = str(u_info["nickname"]).strip()
                            if u_info.get("red_id") and not acc.red_id:
                                acc.red_id = str(u_info["red_id"]).strip()
                            if u_info.get("desc") and not acc.auto_classify_hint:
                                acc.auto_classify_hint = str(u_info["desc"]).strip()[:200]
                            avatar_raw = _normalize_url(str(u_info.get("avatar") or ""))
                            if avatar_raw:
                                saved_name = download_account_avatar(acc.id, avatar_raw)
                                if saved_name:
                                    acc.avatar_url = avatar_raw
                                    acc.avatar_local = saved_name
                                    updated += 1
                                    self._log("success", f"已更新「{acc.name}」真实高清头像。")
                finally:
                    try:
                        context.close()
                    except Exception:
                        pass
            return {
                "ok": True,
                "updated": updated,
                "message": f"已同步 {updated} 个监控对象的真实头像。" if updated else "未拉取到新头像，请确认已登录小红书。",
            }
        except Exception as exc:
            self._log("error", f"同步头像异常：{exc}")
            return {"ok": False, "updated": updated, "message": f"同步头像失败：{exc}"}
        finally:
            self._browser_lock.release()

    def crawl_single_note_url(
        self,
        raw_input: str,
        config: AppConfig,
    ) -> dict[str, Any]:
        """按单条小红书笔记链接（支持网页直链与 xhslink 分享短链）抓取并归档到本地。"""
        url, note_id, xsec_token = extract_note_url_info(raw_input)
        if not url:
            return {
                "ok": False,
                "message": "未识别到有效的小红书笔记链接，请粘贴包含 xiaohongshu.com 或 xhslink.com 的链接。",
            }

        if not self._browser_lock.acquire(blocking=False):
            return {"ok": False, "message": "浏览器正在执行抓取或登录任务，请稍候再试。"}

        try:
            with sync_playwright() as p:
                context = self._launch_context(
                    p,
                    headless=config.headless_crawl,
                    browser_executable=config.browser_executable,
                )
                try:
                    page = context.pages[0] if context.pages else context.new_page()
                    # 若为分享短链（xhslink.com）或未直接包含 note_id，先跟随跳转解析真实 URL
                    resolved_url = url
                    if not note_id:
                        self._log("info", f"正在解析小红书分享短链：{url}")
                        page.goto(url, wait_until="domcontentloaded", timeout=30000)
                        page.wait_for_timeout(1800)
                        if self._is_captcha_page(page):
                            return {
                                "ok": False,
                                "message": "打开分享链接时触发小红书安全验证，请先点击「登录小红书」或改用手动补材导入。",
                            }
                        resolved_url = page.url or url
                        _, note_id, token2 = extract_note_url_info(resolved_url)
                        if token2 and not xsec_token:
                            xsec_token = token2
                        if not note_id:
                            return {
                                "ok": False,
                                "message": "未能从该链接解析出小红书笔记编号，请确认粘贴的是单篇笔记链接而非主页链接。",
                            }

                    self._log("info", f"正在抓取单篇笔记详情：{note_id} …")
                    detail, final_url, detail_expired, detail_err = self._fetch_note_detail(
                        page,
                        note_id=note_id,
                        xsec_token=xsec_token,
                        direct_url=resolved_url,
                    )
                    if detail_expired:
                        return {
                            "ok": False,
                            "login_expired": True,
                            "message": "小红书登录态已过期，请先重新扫码登录。",
                        }
                    if not detail:
                        return {
                            "ok": False,
                            "message": detail_err or "未能读取该笔记内容，可能链接已失效或需要重新登录。",
                        }

                    card = detail.get("note_card") or detail.get("noteCard") or detail
                    user_obj = (card.get("user") if isinstance(card, dict) else {}) or {}
                    author_uid = str(user_obj.get("user_id") or user_obj.get("userId") or "").strip()
                    author_name = str(user_obj.get("nickname") or "").strip()

                    matched_acc = next(
                        (a for a in config.accounts if author_uid and (a.user_id == author_uid or a.id == author_uid)),
                        None,
                    )
                    if matched_acc:
                        target_acc = matched_acc
                    else:
                        target_acc = AccountConfig(
                            id="single_imports",
                            name=author_name or "单篇爆款导入",
                            user_id=author_uid,
                            notes="单篇链接直投",
                        )

                    record = parse_note_detail_payload(
                        raw=detail,
                        account=target_acc,
                        note_url=final_url,
                        rules=config.categories,
                        auto_smart_classify=config.auto_smart_classify,
                    )
                    if not record:
                        return {"ok": False, "message": "笔记详情结构解析失败，请稍后重试或改用手动导入。"}

                    record.source_mode = "single_url"
                    if not record.publish_time:
                        now = datetime.now()
                        record.publish_time = now.strftime("%Y-%m-%d %H:%M:%S")
                        record.publish_date = now.strftime("%Y-%m-%d")
                        record.publish_timestamp_ms = int(now.timestamp() * 1000)

                    # 保留已存在的收藏/已读/字幕状态
                    prev = self.storage.get_note(record.note_id)
                    if prev:
                        record.is_starred = prev.is_starred
                        record.is_read = prev.is_read
                        record.manual_transcript = prev.manual_transcript

                    saved_rec, img_cnt, vid_cnt = self.storage.save_note(
                        record,
                        download_media=True,
                        download_video=config.download_videos,
                        log_fn=lambda msg: self._log("warn", msg),
                    )
                    self._log(
                        "success",
                        f"单篇导入成功：「{saved_rec.title or saved_rec.note_id}」（图 {img_cnt} 张 / 视频 {vid_cnt} 个）",
                    )
                    return {
                        "ok": True,
                        "note": saved_rec.to_dict(),
                        "images_downloaded": img_cnt,
                        "videos_downloaded": vid_cnt,
                        "message": f"已抓取并归档「{saved_rec.title or saved_rec.note_id}」",
                    }
                finally:
                    try:
                        context.close()
                    except Exception:
                        pass
        except Exception as exc:
            self._log("error", f"单篇链接抓取失败：{exc}")
            return {"ok": False, "message": f"抓取单篇笔记失败：{exc}"}
        finally:
            self._browser_lock.release()
