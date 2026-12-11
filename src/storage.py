"""按「账号 / 日期 / 类别 / 时间_标题」分类归档笔记与图片，并维护索引和 Excel 总台账。"""

from __future__ import annotations

import base64
import json
import mimetypes
import re
import threading
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Callable, Optional
from urllib.parse import urlparse

import httpx
from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from .models import NoteRecord
from .paths import (
    AI_EXPORTS_DIR,
    AI_WORKSPACE_FILE,
    EXCEL_FILE,
    INDEX_FILE,
    OUTPUT_DIR,
    ensure_runtime_dirs,
)

INVALID_FS_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]+')
WHITESPACE_RE = re.compile(r"\s+")
COUNT_RE = re.compile(r"([0-9]+(?:\.[0-9]+)?)\s*([万wWkK千+]*)")


def parse_count_value(raw: Any) -> int:
    """将小红书互动展示字符串（如 '1.2万'、'3.5k'、'128'）解析为可排序整数。"""
    if isinstance(raw, (int, float)):
        return max(0, int(raw))
    text = str(raw or "").strip().replace(",", "")
    if not text:
        return 0
    m = COUNT_RE.search(text)
    if not m:
        return 0
    num = float(m.group(1))
    unit = (m.group(2) or "").lower()
    if "万" in unit or "w" in unit:
        num *= 10000
    elif "千" in unit or "k" in unit:
        num *= 1000
    return max(0, int(round(num)))


def sanitize_filename(name: str, max_len: int = 48, fallback: str = "无标题") -> str:
    """将任意文本清洗为安全、简洁的 Windows 文件/文件夹名。"""
    cleaned = INVALID_FS_CHARS.sub(" ", (name or "").strip())
    cleaned = WHITESPACE_RE.sub(" ", cleaned).strip(" .")
    if not cleaned:
        cleaned = fallback
    if len(cleaned) > max_len:
        cleaned = cleaned[:max_len].rstrip(" .")
    return cleaned or fallback


def _guess_extension(url: str, content_type: str, default_ext: str = ".jpg") -> str:
    ct = (content_type or "").split(";")[0].strip().lower()
    if ct in ("image/jpeg", "image/jpg"):
        return ".jpg"
    if ct == "image/png":
        return ".png"
    if ct == "image/webp":
        return ".webp"
    if ct == "image/gif":
        return ".gif"
    if ct == "video/mp4":
        return ".mp4"
    if ct:
        guessed = mimetypes.guess_extension(ct)
        if guessed:
            return ".jpg" if guessed == ".jpe" else guessed
    path = urlparse(url).path.lower()
    for ext in (".jpg", ".jpeg", ".png", ".webp", ".gif", ".mp4"):
        if path.endswith(ext):
            return ".jpg" if ext == ".jpeg" else ext
    return default_ext


class NoteStorage:
    """线程安全的笔记索引、媒体文件归档与 Excel 台账管理器。"""

    def __init__(
        self,
        output_dir: Optional[Path] = None,
        index_file: Optional[Path] = None,
        excel_file: Optional[Path] = None,
    ) -> None:
        ensure_runtime_dirs()
        self.output_dir = output_dir or OUTPUT_DIR
        self.index_file = index_file or INDEX_FILE
        self.excel_file = excel_file or EXCEL_FILE
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.index_file.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._records: dict[str, NoteRecord] = {}
        self._load_index()

    def _load_index(self) -> None:
        with self._lock:
            if not self.index_file.exists():
                self._records = {}
                return
            try:
                raw = json.loads(self.index_file.read_text(encoding="utf-8"))
                items = raw.get("notes", []) if isinstance(raw, dict) else raw
                self._records = {
                    rec.note_id: rec
                    for item in items
                    if isinstance(item, dict) and item.get("note_id")
                    for rec in [NoteRecord.from_dict(item)]
                }
            except Exception:
                self._records = {}

    def _save_index(self) -> None:
        with self._lock:
            ordered = self.list_notes()
            payload = {
                "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "count": len(ordered),
                "notes": [r.to_dict() for r in ordered],
            }
            self.index_file.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )

    def has_note(self, note_id: str) -> bool:
        with self._lock:
            return note_id in self._records

    def get_note(self, note_id: str) -> Optional[NoteRecord]:
        with self._lock:
            return self._records.get(note_id)

    def update_note_meta(
        self,
        note_id: str,
        *,
        is_starred: Optional[bool] = None,
        is_read: Optional[bool] = None,
        manual_transcript: Optional[str] = None,
    ) -> Optional[NoteRecord]:
        """更新笔记收藏、已读状态或手工补充口播/文字稿。"""
        with self._lock:
            rec = self._records.get(note_id)
            if not rec:
                return None
            if is_starred is not None:
                rec.is_starred = bool(is_starred)
            if is_read is not None:
                rec.is_read = bool(is_read)
            if manual_transcript is not None:
                rec.manual_transcript = str(manual_transcript).strip()
            self._save_index()
            if rec.folder_rel_path:
                folder = self.output_dir / rec.folder_rel_path
                if folder.exists():
                    try:
                        self._write_note_files(folder, rec)
                    except OSError:
                        pass
            return rec

    def save_manual_note(
        self,
        *,
        title: str,
        desc: str,
        note_url: str = "",
        author_name: str = "手动导入",
        note_type: str = "normal",
        category: str = "手动素材",
        category_color: str = "#AF52DE",
        tags: Optional[list[str]] = None,
        liked_count: str = "0",
        collected_count: str = "0",
        manual_transcript: str = "",
        images_data_urls: Optional[list[str]] = None,
    ) -> NoteRecord:
        """创建一条手动补材笔记（用于快速贴文案/截图直接进入 AI 拆解与仿写）。"""
        now = datetime.now()
        note_id = f"manual_{now.strftime('%Y%m%d%H%M%S')}_{uuid.uuid4().hex[:6]}"
        clean_title = (title or "").strip() or (desc or "").strip().splitlines()[0][:36] if (title or desc) else "未命名手动素材"
        record = NoteRecord(
            note_id=note_id,
            account_id="manual_imports",
            account_name=(author_name or "").strip() or "手动导入",
            title=clean_title,
            desc=(desc or "").strip(),
            note_type="video" if note_type == "video" else "normal",
            publish_time=now.strftime("%Y-%m-%d %H:%M:%S"),
            publish_timestamp_ms=int(now.timestamp() * 1000),
            publish_date=now.strftime("%Y-%m-%d"),
            captured_at=now.strftime("%Y-%m-%d %H:%M:%S"),
            category=category or "手动素材",
            category_color=category_color or "#AF52DE",
            classify_source="manual",
            matched_keywords=[],
            tags=[str(t).strip().lstrip("#") for t in (tags or []) if str(t).strip()],
            liked_count=str(liked_count or "0").strip() or "0",
            collected_count=str(collected_count or "0").strip() or "0",
            comment_count="0",
            share_count="0",
            note_url=(note_url or "").strip(),
            source_mode="manual",
            manual_transcript=(manual_transcript or "").strip(),
        )
        folder = self.build_note_folder(record)
        record.folder_rel_path = folder.relative_to(self.output_dir).as_posix()

        local_imgs: list[str] = []
        for idx, data_url in enumerate(images_data_urls or [], start=1):
            if not isinstance(data_url, str) or "base64," not in data_url:
                continue
            try:
                header, b64_body = data_url.split("base64,", 1)
                ext = ".png"
                if "image/jpeg" in header or "image/jpg" in header:
                    ext = ".jpg"
                elif "image/webp" in header:
                    ext = ".webp"
                raw_bytes = base64.b64decode(b64_body)
                if not raw_bytes:
                    continue
                target = folder / f"{idx:02d}{ext}"
                target.write_bytes(raw_bytes)
                local_imgs.append(target.relative_to(self.output_dir).as_posix())
            except Exception:
                continue
        record.local_images = local_imgs
        self._write_note_files(folder, record)
        with self._lock:
            self._records[record.note_id] = record
            self._save_index()
        self.export_excel()
        return record

    def _has_local_video_file(self, record: NoteRecord) -> bool:
        if not record.local_video:
            return False
        target = self.output_dir / record.local_video
        try:
            return target.is_file() and target.stat().st_size > 0
        except OSError:
            return False

    def list_missing_video_notes(
        self,
        account_id: str = "",
        note_ids: Optional[list[str]] = None,
    ) -> list[NoteRecord]:
        """列出已归档但缺少本地视频文件的视频笔记。"""
        id_filter = set(note_ids) if note_ids else None
        items = self.list_notes(account_id=account_id)
        result: list[NoteRecord] = []
        for rec in items:
            if id_filter is not None and rec.note_id not in id_filter:
                continue
            if rec.note_type == "video" and not self._has_local_video_file(rec):
                result.append(rec)
        return result

    def list_notes(
        self,
        category: str = "",
        date: str = "",
        account_id: str = "",
        query: str = "",
        hours: int = 0,
        sort_by: str = "newest",
        starred_only: bool = False,
        unread_only: bool = False,
        note_type: str = "",
    ) -> list[NoteRecord]:
        with self._lock:
            items = list(self._records.values())
        if category and category != "全部":
            items = [r for r in items if r.category == category]
        if date and date != "全部":
            items = [r for r in items if r.publish_date == date]
        if account_id and account_id not in ("全部", "ALL"):
            items = [r for r in items if r.account_id == account_id]
        if starred_only:
            items = [r for r in items if r.is_starred]
        if unread_only:
            items = [r for r in items if not r.is_read]
        if note_type in ("normal", "video"):
            items = [r for r in items if r.note_type == note_type]
        if hours and hours > 0:
            cutoff_ms = int((datetime.now() - timedelta(hours=hours)).timestamp() * 1000)
            items = [r for r in items if r.publish_timestamp_ms >= cutoff_ms]
        if query:
            q = query.strip().lower()
            items = [
                r
                for r in items
                if q in r.title.lower()
                or q in r.desc.lower()
                or q in r.category.lower()
                or q in r.account_name.lower()
                or any(q in t.lower() for t in r.tags)
            ]
        if sort_by == "liked":
            items.sort(
                key=lambda r: (parse_count_value(r.liked_count), parse_count_value(r.collected_count), r.publish_timestamp_ms),
                reverse=True,
            )
        elif sort_by == "collected":
            items.sort(
                key=lambda r: (parse_count_value(r.collected_count), parse_count_value(r.liked_count), r.publish_timestamp_ms),
                reverse=True,
            )
        else:
            items.sort(key=lambda r: (r.publish_timestamp_ms, r.captured_at), reverse=True)
        return items

    def get_stats(self, account_id: str = "") -> dict[str, Any]:
        with self._lock:
            all_records = list(self._records.values())

        account_counts: dict[str, int] = {}
        for r in all_records:
            account_counts[r.account_id] = account_counts.get(r.account_id, 0) + 1

        if account_id and account_id not in ("全部", "ALL"):
            scoped = [r for r in all_records if r.account_id == account_id]
        else:
            scoped = all_records

        now = datetime.now()
        cutoff_24h_ms = int((now - timedelta(hours=24)).timestamp() * 1000)
        today_str = now.strftime("%Y-%m-%d")

        notes_24h = [n for n in scoped if n.publish_timestamp_ms >= cutoff_24h_ms]
        notes_today = [n for n in scoped if n.publish_date == today_str]
        total_images = sum(len(n.local_images) for n in scoped)
        total_videos = sum(1 for n in scoped if self._has_local_video_file(n))
        missing_videos = sum(1 for n in scoped if n.note_type == "video" and not self._has_local_video_file(n))

        cat_counts: dict[str, int] = {}
        cat_colors: dict[str, str] = {}
        date_counts: dict[str, int] = {}
        for n in scoped:
            cat_counts[n.category] = cat_counts.get(n.category, 0) + 1
            if n.category and n.category not in cat_colors:
                cat_colors[n.category] = n.category_color or "#007AFF"
            if n.publish_date:
                date_counts[n.publish_date] = date_counts.get(n.publish_date, 0) + 1

        dates_sorted = sorted(date_counts.keys(), reverse=True)
        return {
            "scoped_account_id": account_id or "ALL",
            "global_total_notes": len(all_records),
            "account_counts": account_counts,
            "total_notes": len(scoped),
            "notes_24h": len(notes_24h),
            "notes_today": len(notes_today),
            "total_images": total_images,
            "total_videos": total_videos,
            "missing_videos": missing_videos,
            "category_counts": cat_counts,
            "category_colors": cat_colors,
            "date_counts": {d: date_counts[d] for d in dates_sorted},
            "dates": dates_sorted,
            "excel_exists": self.excel_file.exists(),
            "output_dir": str(self.output_dir),
        }

    def build_note_folder(self, record: NoteRecord) -> Path:
        """构建目录：output/<账号名>/<YYYY-MM-DD>/<类别>/<HH时MM分>_<标题>/"""
        account_dir = sanitize_filename(record.account_name, max_len=36, fallback="小红书账号")
        date_dir = sanitize_filename(record.publish_date or datetime.now().strftime("%Y-%m-%d"), max_len=16)
        category_dir = sanitize_filename(record.category or "其他", max_len=24, fallback="其他")

        time_prefix = "00时00分"
        if record.publish_time and len(record.publish_time) >= 16:
            hh = record.publish_time[11:13]
            mm = record.publish_time[14:16]
            time_prefix = f"{hh}时{mm}分"

        title_slug = sanitize_filename(record.title or record.desc[:24], max_len=36, fallback=record.note_id[:10])
        base_folder = self.output_dir / account_dir / date_dir / category_dir / f"{time_prefix}_{title_slug}"

        # 若同名但非同一篇笔记，附带短 note_id 防覆盖
        folder = base_folder
        if folder.exists():
            meta_file = folder / "meta.json"
            if meta_file.exists():
                try:
                    existing = json.loads(meta_file.read_text(encoding="utf-8"))
                    if existing.get("note_id") != record.note_id:
                        folder = base_folder.with_name(f"{base_folder.name}_{record.note_id[:6]}")
                except Exception:
                    folder = base_folder.with_name(f"{base_folder.name}_{record.note_id[:6]}")
        folder.mkdir(parents=True, exist_ok=True)
        return folder

    def save_note(
        self,
        record: NoteRecord,
        download_media: bool = True,
        download_video: bool = True,
        log_fn: Optional[Callable[[str], None]] = None,
    ) -> tuple[NoteRecord, int, int]:
        """下载媒体资源并落盘保存单篇笔记，返回 (record, downloaded_images, downloaded_videos)。"""
        folder = self.build_note_folder(record)
        record.folder_rel_path = folder.relative_to(self.output_dir).as_posix()

        downloaded_images = 0
        downloaded_videos = 0

        if download_media and record.image_urls:
            local_imgs: list[str] = []
            headers = {
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
                ),
                "Referer": "https://www.xiaohongshu.com/",
            }
            with httpx.Client(timeout=30.0, follow_redirects=True, headers=headers) as client:
                for idx, img_url in enumerate(record.image_urls, start=1):
                    if not img_url:
                        continue
                    try:
                        resp = client.get(img_url)
                        resp.raise_for_status()
                        ext = _guess_extension(img_url, resp.headers.get("content-type", ""), ".jpg")
                        target = folder / f"{idx:02d}{ext}"
                        target.write_bytes(resp.content)
                        local_imgs.append(target.relative_to(self.output_dir).as_posix())
                        downloaded_images += 1
                    except Exception as exc:
                        if log_fn:
                            log_fn(f"第 {idx} 张图片下载失败（已跳过）：{exc}")
            record.local_images = local_imgs

        if download_media and download_video:
            candidates = [u for u in [record.video_url, *record.video_backup_urls] if u]
            if candidates:
                rel_video, used_url = self._download_video_with_fallbacks(folder, candidates, log_fn=log_fn)
                if rel_video:
                    record.local_video = rel_video
                    record.video_url = used_url
                    downloaded_videos = 1

        self._write_note_files(folder, record)

        with self._lock:
            self._records[record.note_id] = record
            self._save_index()

        self.export_excel()
        return record, downloaded_images, downloaded_videos

    def _download_video_with_fallbacks(
        self,
        folder: Path,
        candidate_urls: list[str],
        log_fn: Optional[Callable[[str], None]] = None,
    ) -> tuple[str, str]:
        """按优先级依次尝试主链与备用链流式下载视频，返回 (rel_path, used_url)。"""
        deduped: list[str] = []
        for u in candidate_urls:
            clean_u = (u or "").strip()
            if clean_u and clean_u not in deduped:
                deduped.append(clean_u)
        if not deduped:
            return "", ""

        headers = {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
            ),
            "Referer": "https://www.xiaohongshu.com/",
        }
        part_path = folder / ".video_download.part"

        with httpx.Client(timeout=httpx.Timeout(connect=20.0, read=120.0, write=30.0, pool=20.0), follow_redirects=True, headers=headers) as client:
            for idx, v_url in enumerate(deduped, start=1):
                try:
                    with client.stream("GET", v_url) as resp:
                        resp.raise_for_status()
                        ct = (resp.headers.get("content-type") or "").split(";")[0].strip().lower()
                        if ct.startswith("text/") or ct == "application/json":
                            raise ValueError(f"响应类型异常（{ct}），非视频流")
                        ext = _guess_extension(v_url, ct, ".mp4")
                        if ext not in (".mp4", ".webm", ".mov", ".m4v"):
                            ext = ".mp4"
                        written = 0
                        with part_path.open("wb") as f:
                            for chunk in resp.iter_bytes(chunk_size=65536):
                                if chunk:
                                    f.write(chunk)
                                    written += len(chunk)
                        if written <= 0:
                            raise ValueError("视频响应内容为空")
                        v_target = folder / f"video{ext}"
                        part_path.replace(v_target)
                        return v_target.relative_to(self.output_dir).as_posix(), v_url
                except Exception as exc:
                    try:
                        if part_path.exists():
                            part_path.unlink()
                    except OSError:
                        pass
                    if log_fn:
                        if idx < len(deduped):
                            log_fn(f"视频线路 {idx}/{len(deduped)} 下载失败（{exc}），自动切换备用线路…")
                        else:
                            log_fn(f"视频下载失败（已保留封面与正文，全部 {len(deduped)} 条线路均不可用）：{exc}")
        return "", ""

    def attach_video_to_note(
        self,
        note_id: str,
        candidate_urls: list[str],
        log_fn: Optional[Callable[[str], None]] = None,
    ) -> tuple[Optional[NoteRecord], bool]:
        """为已存在的笔记原地补下视频文件，并同步更新 meta.json、Markdown、索引与台账。"""
        with self._lock:
            record = self._records.get(note_id)
        if not record:
            return None, False

        folder = (self.output_dir / record.folder_rel_path) if record.folder_rel_path else self.build_note_folder(record)
        folder.mkdir(parents=True, exist_ok=True)
        record.folder_rel_path = folder.relative_to(self.output_dir).as_posix()

        rel_video, used_url = self._download_video_with_fallbacks(folder, candidate_urls, log_fn=log_fn)
        if not rel_video:
            return record, False

        record.note_type = "video"
        record.video_url = used_url
        record.video_backup_urls = [u for u in candidate_urls if u and u != used_url][:7]
        record.local_video = rel_video
        self._write_note_files(folder, record)

        with self._lock:
            self._records[record.note_id] = record
            self._save_index()
        self.export_excel()
        return record, True

    def _write_note_files(self, folder: Path, record: NoteRecord) -> None:
        meta_path = folder / "meta.json"
        meta_path.write_text(
            json.dumps(record.to_dict(), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

        lines = [
            f"# {record.title or '无标题笔记'}",
            "",
            f"- **账号**：{record.account_name}",
            f"- **分类**：`{record.category}`"
            + (f"（命中词：{'、'.join(record.matched_keywords)}）" if record.matched_keywords else ""),
            f"- **发布时间**：{record.publish_time}",
            f"- **采集时间**：{record.captured_at}",
            f"- **笔记类型**：{'视频笔记' if record.note_type == 'video' else '图文笔记'}",
            f"- **互动数据**：赞 {record.liked_count} ｜ 收藏 {record.collected_count} ｜ 评论 {record.comment_count} ｜ 分享 {record.share_count}",
        ]
        if record.ip_location:
            lines.append(f"- **IP 属地**：{record.ip_location}")
        if record.tags:
            lines.append(f"- **话题标签**：{' '.join('#' + t.lstrip('#') for t in record.tags)}")
        if record.note_url:
            lines.append(f"- **原文链接**：{record.note_url}")

        lines.extend(["", "## 正文内容", "", record.desc or "（无正文文字）", ""])

        if record.local_images:
            lines.append("## 笔记图片")
            lines.append("")
            for img_rel in record.local_images:
                img_name = Path(img_rel).name
                lines.append(f"![{img_name}](./{img_name})")
            lines.append("")
        if record.local_video:
            v_name = Path(record.local_video).name
            lines.append(f"## 笔记视频\n\n- 本地视频文件：`./{v_name}`\n")

        (folder / "笔记内容.md").write_text("\n".join(lines), encoding="utf-8")

    def reclassify_all(
        self,
        classify_fn: Callable[[NoteRecord], tuple[str, str, list[str], str]],
        account_id: str = "",
    ) -> int:
        """修改分类规则或触发智能分类后，刷新已抓笔记的分类字段并重建 Excel 台账。"""
        changed = 0
        with self._lock:
            for rec in self._records.values():
                if account_id and account_id not in ("全部", "ALL") and rec.account_id != account_id:
                    continue
                cat, color, hits, src = classify_fn(rec)
                if (
                    rec.category != cat
                    or rec.category_color != color
                    or rec.matched_keywords != hits
                    or rec.classify_source != src
                ):
                    rec.category = cat
                    rec.category_color = color
                    rec.matched_keywords = hits
                    rec.classify_source = src
                    changed += 1
                    folder = self.output_dir / rec.folder_rel_path
                    if folder.exists():
                        self._write_note_files(folder, rec)
            self._save_index()
        self.export_excel()
        return changed

    def export_excel(self) -> Path:
        """生成或刷新高可读性的「笔记总台账.xlsx」（含总表与分类汇总表）。"""
        with self._lock:
            records = self.list_notes()

        wb = Workbook()
        ws = wb.active
        ws.title = "全部笔记台账"

        headers = [
            "发布日期",
            "发布时间",
            "自动类别",
            "账号名称",
            "笔记类型",
            "笔记标题",
            "正文摘要",
            "话题标签",
            "图片数",
            "点赞",
            "收藏",
            "评论",
            "原文链接",
            "本地归档目录",
            "采集时间",
        ]

        header_fill = PatternFill("solid", fgColor="1D1D1F")
        header_font = Font(name="Microsoft YaHei UI", size=10, bold=True, color="FFFFFF")
        cell_font = Font(name="Microsoft YaHei UI", size=10, color="1D1D1F")
        link_font = Font(name="Microsoft YaHei UI", size=10, color="007AFF", underline="single")
        zebra_fill = PatternFill("solid", fgColor="F5F5F7")
        thin_side = Side(style="thin", color="E5E5EA")
        border = Border(left=thin_side, right=thin_side, top=thin_side, bottom=thin_side)

        ws.append(headers)
        ws.row_dimensions[1].height = 28
        for col_idx in range(1, len(headers) + 1):
            c = ws.cell(row=1, column=col_idx)
            c.fill = header_fill
            c.font = header_font
            c.alignment = Alignment(horizontal="center", vertical="center")
            c.border = border

        for row_idx, rec in enumerate(records, start=2):
            row_vals = [
                rec.publish_date,
                rec.publish_time,
                rec.category,
                rec.account_name,
                "视频" if rec.note_type == "video" else "图文",
                rec.title or "无标题",
                (rec.desc or "").replace("\r\n", " ").replace("\n", " ")[:180],
                " ".join("#" + t.lstrip("#") for t in rec.tags),
                len(rec.local_images) if rec.local_images else len(rec.image_urls),
                rec.liked_count,
                rec.collected_count,
                rec.comment_count,
                rec.note_url,
                rec.folder_rel_path,
                rec.captured_at,
            ]
            ws.append(row_vals)
            ws.row_dimensions[row_idx].height = 24
            for col_idx in range(1, len(headers) + 1):
                cell = ws.cell(row=row_idx, column=col_idx)
                cell.font = cell_font
                cell.border = border
                if row_idx % 2 == 1:
                    cell.fill = zebra_fill
                if col_idx in (1, 2, 3, 5, 9, 10, 11, 12, 15):
                    cell.alignment = Alignment(horizontal="center", vertical="center")
                else:
                    cell.alignment = Alignment(horizontal="left", vertical="center", wrap_text=False)

            if rec.note_url:
                link_cell = ws.cell(row=row_idx, column=13)
                link_cell.hyperlink = rec.note_url
                link_cell.value = "打开原文"
                link_cell.font = link_font
                link_cell.alignment = Alignment(horizontal="center", vertical="center")

            if rec.folder_rel_path:
                dir_cell = ws.cell(row=row_idx, column=14)
                abs_folder = (self.output_dir / rec.folder_rel_path).resolve()
                dir_cell.hyperlink = abs_folder.as_uri()
                dir_cell.value = rec.folder_rel_path
                dir_cell.font = link_font

        widths = [13, 20, 13, 24, 9, 32, 46, 26, 9, 9, 9, 9, 12, 42, 20]
        for idx, width in enumerate(widths, start=1):
            ws.column_dimensions[get_column_letter(idx)].width = width

        ws.freeze_panes = "A2"
        ws.auto_filter.ref = f"A1:{get_column_letter(len(headers))}{max(1, len(records) + 1)}"

        # 第二个工作表：分类汇总统计
        ws_sum = wb.create_sheet(title="分类与日期统计")
        ws_sum.append(["类别", "笔记篇数", "总图片数", "最近发布时间"])
        ws_sum.row_dimensions[1].height = 26
        for col_idx in range(1, 5):
            c = ws_sum.cell(row=1, column=col_idx)
            c.fill = header_fill
            c.font = header_font
            c.alignment = Alignment(horizontal="center", vertical="center")
            c.border = border

        cat_groups: dict[str, list[NoteRecord]] = {}
        for r in records:
            cat_groups.setdefault(r.category, []).append(r)

        for r_idx, (cat_name, group) in enumerate(
            sorted(cat_groups.items(), key=lambda kv: len(kv[1]), reverse=True),
            start=2,
        ):
            latest = max((g.publish_time for g in group), default="")
            imgs = sum(len(g.local_images) for g in group)
            ws_sum.append([cat_name, len(group), imgs, latest])
            ws_sum.row_dimensions[r_idx].height = 23
            for c_idx in range(1, 5):
                cell = ws_sum.cell(row=r_idx, column=c_idx)
                cell.font = cell_font
                cell.border = border
                cell.alignment = Alignment(horizontal="center", vertical="center")

        for idx, w in enumerate([18, 12, 12, 22], start=1):
            ws_sum.column_dimensions[get_column_letter(idx)].width = w

        # 第三个工作表：按监控账号汇总
        ws_acc = wb.create_sheet(title="按监控对象汇总")
        ws_acc.append(["监控对象", "累计笔记", "累计图片", "主要类别分布", "最近发布时间"])
        ws_acc.row_dimensions[1].height = 26
        for col_idx in range(1, 6):
            c = ws_acc.cell(row=1, column=col_idx)
            c.fill = header_fill
            c.font = header_font
            c.alignment = Alignment(horizontal="center", vertical="center")
            c.border = border

        acc_groups: dict[str, list[NoteRecord]] = {}
        for r in records:
            acc_groups.setdefault(r.account_name or r.account_id, []).append(r)

        for r_idx, (acc_name, group) in enumerate(
            sorted(acc_groups.items(), key=lambda kv: len(kv[1]), reverse=True),
            start=2,
        ):
            latest = max((g.publish_time for g in group), default="")
            imgs = sum(len(g.local_images) for g in group)
            c_dist: dict[str, int] = {}
            for g in group:
                c_dist[g.category] = c_dist.get(g.category, 0) + 1
            dist_str = " / ".join(f"{k}({v})" for k, v in sorted(c_dist.items(), key=lambda x: x[1], reverse=True)[:5])
            ws_acc.append([acc_name, len(group), imgs, dist_str, latest])
            ws_acc.row_dimensions[r_idx].height = 23
            for c_idx in range(1, 6):
                cell = ws_acc.cell(row=r_idx, column=c_idx)
                cell.font = cell_font
                cell.border = border
                cell.alignment = Alignment(horizontal="left" if c_idx in (1, 4) else "center", vertical="center")

        for idx, w in enumerate([26, 12, 12, 38, 22], start=1):
            ws_acc.column_dimensions[get_column_letter(idx)].width = w

        # 防止 Excel 被用户打开占用时写盘抛异常，写临时文件后原子替换
        tmp_path = self.excel_file.with_suffix(".tmp.xlsx")
        try:
            wb.save(tmp_path)
            tmp_path.replace(self.excel_file)
        except PermissionError:
            # 文件正被 Excel 占用时保留临时副本并留痕
            pass
        return self.excel_file


class AIWorkspaceStorage:
    """线程安全管理 AI 单篇拆解报告、仿写方案与对标账号整体思路复盘的本地存档。"""

    def __init__(
        self,
        workspace_file: Optional[Path] = None,
        exports_dir: Optional[Path] = None,
    ) -> None:
        ensure_runtime_dirs()
        self.workspace_file = workspace_file or AI_WORKSPACE_FILE
        self.exports_dir = exports_dir or AI_EXPORTS_DIR
        self.workspace_file.parent.mkdir(parents=True, exist_ok=True)
        self.exports_dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._data: dict[str, Any] = {
            "note_workspaces": {},
            "account_reviews": {},
        }
        self._load()

    def _load(self) -> None:
        with self._lock:
            if not self.workspace_file.exists():
                return
            try:
                raw = json.loads(self.workspace_file.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    self._data["note_workspaces"] = (
                        raw.get("note_workspaces") if isinstance(raw.get("note_workspaces"), dict) else {}
                    )
                    self._data["account_reviews"] = (
                        raw.get("account_reviews") if isinstance(raw.get("account_reviews"), dict) else {}
                    )
            except Exception:
                pass

    def _save(self) -> None:
        with self._lock:
            payload = {
                "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "note_workspaces": self._data["note_workspaces"],
                "account_reviews": self._data["account_reviews"],
            }
            self.workspace_file.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )

    def get_note_workspace(self, note_id: str) -> dict[str, Any]:
        with self._lock:
            entry = self._data["note_workspaces"].get(note_id)
            return json.loads(json.dumps(entry, ensure_ascii=False)) if isinstance(entry, dict) else {}

    def save_deconstruction(self, note_id: str, result: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            ws = self._data["note_workspaces"].setdefault(note_id, {})
            ws["note_id"] = note_id
            ws["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            ws["deconstruction"] = result
            if isinstance(result.get("angles"), list) and result["angles"]:
                ws["angles"] = result["angles"]
            ws.setdefault("rewrites", [])
            self._save()
            return json.loads(json.dumps(ws, ensure_ascii=False))

    def save_angles(self, note_id: str, angles: list[dict[str, Any]]) -> dict[str, Any]:
        with self._lock:
            ws = self._data["note_workspaces"].setdefault(note_id, {})
            ws["note_id"] = note_id
            ws["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            ws["angles"] = angles
            ws.setdefault("rewrites", [])
            self._save()
            return json.loads(json.dumps(ws, ensure_ascii=False))

    def append_rewrite(self, note_id: str, rewrite_item: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            ws = self._data["note_workspaces"].setdefault(note_id, {})
            ws["note_id"] = note_id
            ws["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            rewrites = ws.setdefault("rewrites", [])
            rewrites.insert(0, rewrite_item)
            ws["rewrites"] = rewrites[:12]
            self._save()
            return json.loads(json.dumps(ws, ensure_ascii=False))

    def list_note_summary(self) -> dict[str, dict[str, Any]]:
        """返回每篇已分析笔记的摘要索引，供图库徽标与最近记录展示。"""
        with self._lock:
            out: dict[str, dict[str, Any]] = {}
            for nid, ws in self._data["note_workspaces"].items():
                if not isinstance(ws, dict):
                    continue
                dec = ws.get("deconstruction") if isinstance(ws.get("deconstruction"), dict) else None
                rewrites = ws.get("rewrites") if isinstance(ws.get("rewrites"), list) else []
                out[nid] = {
                    "note_id": nid,
                    "has_deconstruction": bool(dec),
                    "rewrite_count": len(rewrites),
                    "updated_at": str(ws.get("updated_at") or ""),
                    "one_liner": str((dec or {}).get("one_liner") or ""),
                    "provider_label": str((dec or {}).get("provider_label") or ""),
                }
            return out

    def get_account_review(self, account_id: str) -> dict[str, Any]:
        with self._lock:
            entry = self._data["account_reviews"].get(account_id)
            return json.loads(json.dumps(entry, ensure_ascii=False)) if isinstance(entry, dict) else {}

    def save_account_review(self, account_id: str, review: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            self._data["account_reviews"][account_id] = review
            self._save()
            return json.loads(json.dumps(review, ensure_ascii=False))

    def list_account_reviews(self) -> dict[str, dict[str, Any]]:
        with self._lock:
            return json.loads(json.dumps(self._data["account_reviews"], ensure_ascii=False))

    def export_markdown(self, title: str, content: str, prefix: str = "拆解复刻") -> Path:
        """把拆解或仿写结果导出到 output/AI拆解与仿写/ 目录。"""
        self.exports_dir.mkdir(parents=True, exist_ok=True)
        ts = datetime.now().strftime("%Y%m%d_%H%M")
        slug = sanitize_filename(title, max_len=40, fallback="未命名")
        target = self.exports_dir / f"{ts}_{prefix}_{slug}.md"
        target.write_text(content, encoding="utf-8")
        return target
