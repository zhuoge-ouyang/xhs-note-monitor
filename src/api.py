"""暴露给 pywebview 前端界面的后端控制器 API（多监控对象自由切换 + 双模式定时 + 智能分类）。"""

from __future__ import annotations

import os
import sys
import threading
import webbrowser
from collections import deque
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from .classifier import classify_note, summarize_account_topics
from .config_manager import ConfigManager, extract_user_id_from_url
from .crawler import XiaohongshuCrawler, detect_system_browser
from .models import AccountConfig, AppConfig, CrawlRunResult, pick_avatar_color
from .notifier import FeishuNotifier
from .paths import APP_DIR, LOG_FILE, OUTPUT_DIR, ensure_runtime_dirs
from .scheduler import CrawlScheduler
from .storage import NoteStorage

AUTOSTART_REG_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
AUTOSTART_VALUE_NAME = "XHSNoteMonitor"


class DesktopAPI:
    """线程安全的桌面控制中心，衔接 UI、双模式定时调度器、爬虫引擎与飞书预留层。"""

    def __init__(self) -> None:
        ensure_runtime_dirs()
        self.config_manager = ConfigManager()
        self.config: AppConfig = self.config_manager.load()
        self.storage = NoteStorage()
        self._state_lock = threading.RLock()
        self._logs: deque[dict[str, str]] = deque(maxlen=160)
        self._data_version = 1

        self._is_crawling = False
        self._is_logging_in = False
        self._is_checking_login = False
        self._progress: dict[str, Any] = {"stage": "idle", "current": 0, "total": 0, "detail": "待命中"}
        self._last_run: Optional[dict[str, Any]] = None
        self._last_feishu_preview: Optional[dict[str, Any]] = None

        self.crawler = XiaohongshuCrawler(self.storage, log_cb=self._append_log)
        self._login_status: dict[str, Any] = self.crawler.check_login_status(
            browser_executable=self.config.browser_executable, quick_only=True
        )

        self.scheduler = CrawlScheduler(trigger_fn=self._scheduled_trigger)
        self._apply_scheduler()

        browser_path = detect_system_browser(self.config.browser_executable)
        if browser_path:
            self._append_log("info", f"已就绪：检测到系统浏览器 {Path(browser_path).name}")
        else:
            self._append_log("warn", "未自动检测到 Chrome/Edge，请在设置中指定浏览器路径。")

    def _apply_scheduler(self) -> None:
        self.scheduler.configure(
            enabled=self.config.schedule_enabled,
            interval_minutes=self.config.interval_minutes,
            mode=self.config.schedule_mode,
            daily_times=self.config.daily_times,
        )

    def shutdown(self) -> None:
        self.scheduler.stop()
        self.crawler.request_cancel()

    def _append_log(self, level: str, message: str) -> None:
        ts = datetime.now().strftime("%H:%M:%S")
        entry = {"time": ts, "level": level, "message": message}
        with self._state_lock:
            self._logs.append(entry)
        try:
            with LOG_FILE.open("a", encoding="utf-8") as f:
                f.write(f"[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] [{level.upper()}] {message}\n")
        except OSError:
            pass

    def _bump_version(self) -> None:
        with self._state_lock:
            self._data_version += 1

    def _scheduled_trigger(self) -> None:
        self._append_log("info", "定时巡检到点，准备自动检查全部已启用监控对象…")
        self.start_crawl(window_hours=self.config.window_hours, account_id="ALL")

    def _get_account_hint(self, account_id: str) -> str:
        for a in self.config.accounts:
            if a.id == account_id:
                return a.auto_classify_hint or a.notes
        return ""

    def _resolve_active_account(self) -> str:
        active = self.config.active_account_id or "ALL"
        if active == "ALL":
            return "ALL"
        if any(a.id == active for a in self.config.accounts):
            return active
        self.config.active_account_id = "ALL"
        return "ALL"

    # ---------- 前端初始化与实时状态 ----------

    def get_bootstrap(self) -> dict[str, Any]:
        with self._state_lock:
            active_id = self._resolve_active_account()
            return {
                "config": self.config.to_dict(),
                "active_account_id": active_id,
                "stats": self.storage.get_stats(account_id=active_id),
                "notes": [n.to_dict() for n in self.storage.list_notes(account_id=active_id)],
                "all_notes_count": self.storage.get_stats(account_id="ALL")["global_total_notes"],
                "live": self.get_live_state(),
                "autostart": self.get_autostart_status(),
                "browser_detected": detect_system_browser(self.config.browser_executable) or "",
                "app_dir": str(APP_DIR),
            }

    def get_live_state(self) -> dict[str, Any]:
        with self._state_lock:
            return {
                "data_version": self._data_version,
                "is_crawling": self._is_crawling,
                "is_logging_in": self._is_logging_in,
                "is_checking_login": self._is_checking_login,
                "progress": dict(self._progress),
                "login_status": dict(self._login_status),
                "scheduler": self.scheduler.get_status(),
                "last_run": self._last_run,
                "logs": list(self._logs),
            }

    def set_active_account(self, account_id: str) -> dict[str, Any]:
        """自由切换当前全局查看的监控对象（ALL 表示汇总全部对象）。"""
        target = str(account_id or "ALL").strip()
        if target != "ALL" and not any(a.id == target for a in self.config.accounts):
            return {"ok": False, "message": "未找到该监控对象。"}
        self.config.active_account_id = target
        self.config_manager.save(self.config)
        return {
            "ok": True,
            "active_account_id": target,
            "stats": self.storage.get_stats(account_id=target),
            "notes": [n.to_dict() for n in self.storage.list_notes(account_id=target)],
        }

    def list_notes(self, filters: Optional[dict[str, Any]] = None) -> dict[str, Any]:
        f = filters or {}
        acc_id = str(f.get("account_id") or self._resolve_active_account())
        notes = self.storage.list_notes(
            category=str(f.get("category") or ""),
            date=str(f.get("date") or ""),
            account_id=acc_id,
            query=str(f.get("query") or ""),
            hours=int(f.get("hours") or 0),
        )
        return {
            "notes": [n.to_dict() for n in notes],
            "stats": self.storage.get_stats(account_id=acc_id),
        }

    # ---------- 登录态管理 ----------

    def start_login(self) -> dict[str, Any]:
        with self._state_lock:
            if self._is_logging_in:
                return {"ok": False, "message": "登录窗口已经在打开中了。"}
            if self._is_crawling:
                return {"ok": False, "message": "正在执行抓取任务，请先等本轮结束。"}
            self._is_logging_in = True

        def worker() -> None:
            try:
                res = self.crawler.open_login_window(browser_executable=self.config.browser_executable)
                with self._state_lock:
                    self._login_status = {
                        "logged_in": bool(res.get("logged_in")),
                        "nickname": str(res.get("nickname") or ""),
                        "message": str(res.get("message") or ""),
                    }
            finally:
                with self._state_lock:
                    self._is_logging_in = False
                self._bump_version()

        threading.Thread(target=worker, name="LoginWorker", daemon=True).start()
        return {"ok": True, "message": "已拉起独立浏览器窗口，请扫码登录小红书。"}

    def check_login(self) -> dict[str, Any]:
        with self._state_lock:
            if self._is_checking_login or self._is_crawling or self._is_logging_in:
                return {"ok": False, "message": "浏览器正忙，请稍候检测。"}
            self._is_checking_login = True

        def worker() -> None:
            self._append_log("info", "正在实时核验小红书登录状态…")
            try:
                res = self.crawler.check_login_status(
                    browser_executable=self.config.browser_executable, quick_only=False
                )
                with self._state_lock:
                    self._login_status = res
                self._append_log("success" if res.get("logged_in") else "warn", res.get("message", ""))
            finally:
                with self._state_lock:
                    self._is_checking_login = False
                self._bump_version()

        threading.Thread(target=worker, name="CheckLoginWorker", daemon=True).start()
        return {"ok": True, "message": "正在核验登录状态…"}

    # ---------- 抓取调度（支持全部启用账号或定向单账号） ----------

    def start_crawl(self, window_hours: Optional[int] = None, account_id: Optional[str] = None) -> dict[str, Any]:
        with self._state_lock:
            if self._is_crawling:
                return {"ok": False, "message": "抓取任务正在进行中。"}
            if self._is_logging_in:
                return {"ok": False, "message": "请先完成登录窗口的扫码操作。"}
            self._is_crawling = True
            self._progress = {"stage": "starting", "current": 0, "total": 1, "detail": "正在启动巡检…"}

        hours_val = int(window_hours) if window_hours else self.config.window_hours
        target_ids = [account_id] if (account_id and account_id != "ALL") else None

        def on_progress(p: dict[str, Any]) -> None:
            with self._state_lock:
                self._progress = p

        def worker() -> None:
            try:
                res = self.crawler.run_crawl(
                    config=self.config,
                    window_hours_override=hours_val,
                    target_account_ids=target_ids,
                    progress_cb=on_progress,
                )
                notifier = FeishuNotifier(self.config.feishu)
                if res.login_expired:
                    with self._state_lock:
                        self._login_status = {
                            "logged_in": False,
                            "nickname": "",
                            "message": res.error_message,
                        }
                    if self.config.feishu.notify_on_login_expired:
                        payload = notifier.build_login_expired_payload([a.name for a in self.config.accounts if a.enabled])
                        self._last_feishu_preview = notifier.dispatch(payload)
                elif res.success:
                    with self._state_lock:
                        self._login_status["logged_in"] = True
                        self._login_status.pop("unverified", None)
                        if not self._login_status.get("message") or "未登录" in self._login_status.get("message", ""):
                            self._login_status["message"] = "小红书登录会话有效"
                    if res.new_notes and self.config.feishu.notify_on_new_notes:
                        payload = notifier.build_new_notes_payload(res)
                        dispatch_res = notifier.dispatch(payload)
                        self._last_feishu_preview = dispatch_res
                        self._append_log("info", f"飞书接口状态：{dispatch_res['message']}")

                with self._state_lock:
                    self._last_run = res.to_dict()
                self.config_manager.save(self.config)
                self.scheduler.reset_countdown()
            finally:
                with self._state_lock:
                    self._is_crawling = False
                    self._progress = {"stage": "idle", "current": 0, "total": 0, "detail": "待命中"}
                self._bump_version()

        threading.Thread(target=worker, name="CrawlWorker", daemon=True).start()
        scope_label = "当前选中账号" if target_ids else "全部已启用账号"
        return {"ok": True, "message": f"已启动抓取（{scope_label} · 近 {hours_val} 小时）。"}

    def cancel_crawl(self) -> dict[str, Any]:
        self.crawler.request_cancel()
        self._append_log("warn", "已请求停止本轮抓取，将在当前步骤完成后安全退出。")
        return {"ok": True, "message": "已发送停止信号。"}

    def sync_avatars(self, account_id: str = "ALL") -> dict[str, Any]:
        """后台快速同步监控对象的真实小红书 UP 主头像。"""
        with self._state_lock:
            if self._is_crawling or self._is_logging_in:
                return {"ok": False, "message": "浏览器正忙，请等当前任务完成后再同步头像。"}
            self._is_crawling = True
            self._progress = {"stage": "avatar", "current": 0, "total": 1, "detail": "正在拉取 UP 主真实头像…"}

        target_ids = [account_id] if (account_id and account_id != "ALL") else None

        def worker() -> None:
            try:
                res = self.crawler.sync_account_avatars(self.config, target_account_ids=target_ids)
                if res.get("updated", 0) > 0:
                    self.config_manager.save(self.config)
            finally:
                with self._state_lock:
                    self._is_crawling = False
                    self._progress = {"stage": "idle", "current": 0, "total": 0, "detail": "待命中"}
                self._bump_version()

        threading.Thread(target=worker, name="AvatarSyncWorker", daemon=True).start()
        return {"ok": True, "message": "正在同步真实小红书头像，几秒内自动刷新…"}

    def repair_videos(self, account_id: str = "ALL", note_id: str = "") -> dict[str, Any]:
        """后台原地补全已归档但缺少本地 MP4 原片的视频笔记。"""
        with self._state_lock:
            if self._is_crawling or self._is_logging_in:
                return {"ok": False, "message": "浏览器正忙，请等当前任务完成后再补下视频。"}
            note_ids = [note_id] if note_id else None
            missing = self.storage.list_missing_video_notes(
                account_id="" if account_id in ("", "ALL", "全部") else account_id,
                note_ids=note_ids,
            )
            if not missing:
                return {"ok": True, "message": "所有视频笔记都已保存到本地，无需补下。"}
            self._is_crawling = True
            self._progress = {
                "stage": "video_repair",
                "current": 0,
                "total": len(missing),
                "detail": f"正在准备补下 {len(missing)} 个缺失视频…",
            }

        target_ids = [account_id] if (account_id and account_id != "ALL" and not note_id) else None
        target_note_ids = [note_id] if note_id else None

        def on_progress(p: dict[str, Any]) -> None:
            with self._state_lock:
                self._progress = p

        def worker() -> None:
            try:
                res = self.crawler.repair_missing_videos(
                    config=self.config,
                    target_account_ids=target_ids,
                    note_ids=target_note_ids,
                    progress_cb=on_progress,
                )
                if res.get("login_expired"):
                    with self._state_lock:
                        self._login_status = {
                            "logged_in": False,
                            "nickname": "",
                            "message": res.get("message", "登录态已过期"),
                        }
                with self._state_lock:
                    self._last_run = {
                        "success": bool(res.get("ok")),
                        "kind": "video_repair",
                        "repaired": int(res.get("repaired", 0)),
                        "total": int(res.get("total", 0)),
                        "error_message": "" if res.get("ok") else str(res.get("message", "")),
                        "message": str(res.get("message", "")),
                    }
            finally:
                with self._state_lock:
                    self._is_crawling = False
                    self._progress = {"stage": "idle", "current": 0, "total": 0, "detail": "待命中"}
                self._bump_version()

        threading.Thread(target=worker, name="VideoRepairWorker", daemon=True).start()
        return {"ok": True, "message": f"正在补下 {len(missing)} 个缺失视频原片，请稍候…"}

    # ---------- 配置、多监控对象编辑与智能分类 ----------

    def _run_reclassify(self, account_id: str = "") -> int:
        return self.storage.reclassify_all(
            lambda rec: (
                lambda r: (r.category, r.color, r.matched_keywords, r.source)
            )(
                classify_note(
                    title=rec.title,
                    desc=rec.desc,
                    tags=rec.tags,
                    note_type=rec.note_type,
                    rules=self.config.categories,
                    auto_smart=self.config.auto_smart_classify,
                    account_hint=self._get_account_hint(rec.account_id),
                )
            ),
            account_id=account_id,
        )

    def save_settings(self, payload: dict[str, Any]) -> dict[str, Any]:
        try:
            old_cats = [c.to_dict() for c in self.config.categories]
            old_smart = self.config.auto_smart_classify
            new_cfg = AppConfig.from_dict(payload)
            for acc in new_cfg.accounts:
                if acc.profile_url and not acc.user_id:
                    acc.user_id = extract_user_id_from_url(acc.profile_url)
                if not acc.id:
                    acc.id = acc.user_id or acc.red_id or acc.name

            self.config = self.config_manager.save(new_cfg)
            self._apply_scheduler()

            reclassified = 0
            if [c.to_dict() for c in self.config.categories] != old_cats or self.config.auto_smart_classify != old_smart:
                reclassified = self._run_reclassify()
                if reclassified:
                    self._append_log("info", f"分类策略已更新，已重新智能归类 {reclassified} 篇笔记并更新台账。")

            self._append_log("success", "配置已保存并立即生效。")
            self._bump_version()
            return {
                "ok": True,
                "message": "设置已保存" + (f"（已重新分类 {reclassified} 篇笔记）" if reclassified else ""),
                "config": self.config.to_dict(),
                "scheduler": self.scheduler.get_status(),
            }
        except Exception as exc:
            return {"ok": False, "message": f"保存配置失败：{exc}"}

    def add_account(self, account_data: dict[str, Any]) -> dict[str, Any]:
        profile_url = str(account_data.get("profile_url") or "").strip()
        user_id = str(account_data.get("user_id") or "").strip() or extract_user_id_from_url(profile_url)
        red_id = str(account_data.get("red_id") or "").strip()
        name = str(account_data.get("name") or "").strip() or red_id or user_id or "新监控账号"

        if not profile_url and not user_id:
            return {"ok": False, "message": "请至少填写目标账号的主页链接或 User ID。"}

        acc_id = user_id or red_id or f"acc_{int(datetime.now().timestamp())}"
        if any(a.id == acc_id or (user_id and a.user_id == user_id) for a in self.config.accounts):
            return {"ok": False, "message": "该账号已在监控列表中。"}

        notes = str(account_data.get("notes") or "").strip()
        self.config.accounts.append(
            AccountConfig(
                id=acc_id,
                name=name,
                red_id=red_id,
                user_id=user_id,
                profile_url=profile_url,
                enabled=True,
                notes=notes,
                avatar_color=str(account_data.get("avatar_color") or "").strip() or pick_avatar_color(acc_id),
                auto_classify_hint=notes,
            )
        )
        self.config_manager.save(self.config)
        self._append_log("success", f"已新增监控对象：{name}")
        self._bump_version()
        return {"ok": True, "message": f"已添加监控对象：{name}", "config": self.config.to_dict()}

    def update_account(self, account_data: dict[str, Any]) -> dict[str, Any]:
        """编辑已有监控对象的名称、链接、小红书号、备注与颜色。"""
        target_id = str(account_data.get("id") or "").strip()
        acc = next((a for a in self.config.accounts if a.id == target_id), None)
        if not acc:
            return {"ok": False, "message": "未找到要编辑的监控对象。"}

        profile_url = str(account_data.get("profile_url") or "").strip()
        user_id = str(account_data.get("user_id") or "").strip() or extract_user_id_from_url(profile_url)
        if not profile_url and not user_id:
            return {"ok": False, "message": "主页链接或 User ID 不能为空。"}

        acc.name = str(account_data.get("name") or acc.name).strip() or acc.name
        acc.profile_url = profile_url
        if user_id:
            acc.user_id = user_id
        acc.red_id = str(account_data.get("red_id") or "").strip()
        acc.notes = str(account_data.get("notes") or "").strip()
        if acc.notes and not acc.auto_classify_hint:
            acc.auto_classify_hint = acc.notes
        if account_data.get("avatar_color"):
            acc.avatar_color = str(account_data["avatar_color"]).strip()

        self.config_manager.save(self.config)
        self._append_log("success", f"已更新监控对象：{acc.name}")
        self._bump_version()
        return {"ok": True, "message": f"已保存「{acc.name}」的修改", "config": self.config.to_dict()}

    def smart_reclassify(self, account_id: str = "ALL") -> dict[str, Any]:
        """根据抓取到的对象内容，一键执行智能重分类并更新台账，同时返回热点主题建议。"""
        changed = self._run_reclassify(account_id=account_id)
        notes = self.storage.list_notes(account_id=account_id)
        suggested = summarize_account_topics(notes)
        self._append_log("success", f"内容智能分类完成：已更新 {changed} 篇笔记归属并刷新台账。")
        self._bump_version()
        return {
            "ok": True,
            "changed": changed,
            "suggested_topics": suggested,
            "message": f"智能分类完成（更新 {changed} 篇，已同步台账）",
        }

    def preview_feishu_payload(self) -> dict[str, Any]:
        notifier = FeishuNotifier(self.config.feishu)
        recent = self.storage.list_notes()[:3]
        sample = CrawlRunResult(
            success=True,
            started_at=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            finished_at=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            new_notes=recent,
            images_downloaded=sum(len(n.local_images) for n in recent),
        )
        payload = notifier.build_new_notes_payload(sample)
        return {
            "ok": True,
            "status": notifier.dispatch(payload)["status"],
            "message": "当前为飞书接口预留模式（暂未启用真实发送），下方为已就绪的标准卡片报文。",
            "payload": payload,
        }

    # ---------- 本机文件与系统集成 ----------

    def open_output_dir(self) -> dict[str, Any]:
        OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
        os.startfile(str(OUTPUT_DIR.resolve()))
        return {"ok": True}

    def open_excel(self) -> dict[str, Any]:
        path = self.storage.export_excel()
        if path.exists():
            os.startfile(str(path.resolve()))
            return {"ok": True, "message": f"已打开 {path.name}"}
        return {"ok": False, "message": "台账文件尚未生成。"}

    def open_note_folder(self, rel_path: str) -> dict[str, Any]:
        target = (OUTPUT_DIR / rel_path).resolve()
        try:
            target.relative_to(OUTPUT_DIR.resolve())
        except ValueError:
            return {"ok": False, "message": "非法目录路径。"}
        if target.exists():
            os.startfile(str(target))
            return {"ok": True}
        return {"ok": False, "message": "该笔记目录不存在或已被移动。"}

    def open_external_url(self, url: str) -> dict[str, Any]:
        if url and (url.startswith("https://") or url.startswith("http://")):
            webbrowser.open(url)
            return {"ok": True}
        return {"ok": False, "message": "无效链接。"}

    def clear_logs(self) -> dict[str, Any]:
        with self._state_lock:
            self._logs.clear()
        return {"ok": True}

    def get_autostart_status(self) -> bool:
        if sys.platform != "win32":
            return False
        try:
            import winreg

            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, AUTOSTART_REG_KEY, 0, winreg.KEY_READ) as key:
                val, _ = winreg.QueryValueEx(key, AUTOSTART_VALUE_NAME)
                return bool(val)
        except OSError:
            return False

    def set_autostart(self, enabled: bool) -> dict[str, Any]:
        if sys.platform != "win32":
            return {"ok": False, "message": "仅支持 Windows 系统设置开机自启。"}
        try:
            import winreg

            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, AUTOSTART_REG_KEY, 0, winreg.KEY_SET_VALUE) as key:
                if enabled:
                    if getattr(sys, "frozen", False):
                        cmd = f'"{Path(sys.executable).resolve()}"'
                    else:
                        cmd = f'"{sys.executable}" "{(APP_DIR / "app.py").resolve()}"'
                    winreg.SetValueEx(key, AUTOSTART_VALUE_NAME, 0, winreg.REG_SZ, cmd)
                    self._append_log("success", "已开启 Windows 开机自动启动。")
                else:
                    try:
                        winreg.DeleteValue(key, AUTOSTART_VALUE_NAME)
                    except FileNotFoundError:
                        pass
                    self._append_log("info", "已关闭 Windows 开机自动启动。")
            return {"ok": True, "enabled": enabled}
        except Exception as exc:
            return {"ok": False, "message": f"设置开机自启失败：{exc}"}
