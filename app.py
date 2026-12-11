"""AIGC创作台 — 小红书对标拆解与原创仿写桌面应用入口。"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from src.api import DesktopAPI
from src.local_server import LocalAssetServer
from src.paths import APP_NAME, APP_USER_MODEL_ID, ASSETS_DIR, ensure_runtime_dirs


def _configure_windows_identity() -> None:
    """在创建窗口前注册独立 AppUserModelID，确保 Windows 任务栏与进程列表统一显示独立图标。"""
    if sys.platform != "win32":
        return
    try:
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_USER_MODEL_ID)
    except Exception:
        pass


def _inject_windows_window_icon(icon_path: Path) -> None:
    """向当前进程主窗口显式注入大/小图标（兼容任务栏、Alt+Tab 与标题栏左上角，避免默认白纸图标）。"""
    if sys.platform != "win32" or not icon_path.is_file():
        return
    try:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        IMAGE_ICON = 1
        LR_LOADFROMFILE = 0x0010
        LR_DEFAULTSIZE = 0x0040
        WM_SETICON = 0x0080
        ICON_SMALL = 0
        ICON_BIG = 1

        hicon_small = user32.LoadImageW(None, str(icon_path), IMAGE_ICON, 16, 16, LR_LOADFROMFILE)
        hicon_big = user32.LoadImageW(None, str(icon_path), IMAGE_ICON, 48, 48, LR_LOADFROMFILE | LR_DEFAULTSIZE)
        if not hicon_small and not hicon_big:
            return

        current_pid = os.getpid()
        EnumWindowsProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

        def callback(hwnd: int, _lparam: int) -> bool:
            if not user32.IsWindowVisible(hwnd):
                return True
            pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if pid.value == current_pid:
                if hicon_small:
                    user32.SendMessageW(hwnd, WM_SETICON, ICON_SMALL, hicon_small)
                if hicon_big:
                    user32.SendMessageW(hwnd, WM_SETICON, ICON_BIG, hicon_big)
            return True

        user32.EnumWindows(EnumWindowsProc(callback), 0)
    except Exception:
        pass


def run_headless_once(window_hours: int | None = None) -> int:
    """无界面静默执行一次抓取（方便后续接入 Windows 计划任务）。"""
    api = DesktopAPI()
    try:
        res = api.crawler.run_crawl(config=api.config, window_hours_override=window_hours)
        print(
            f"[完成] success={res.success}, new={len(res.new_notes)}, "
            f"images={res.images_downloaded}, error={res.error_message}"
        )
        return 0 if res.success else 1
    finally:
        api.shutdown()


def run_desktop_app() -> int:
    """启动 Apple 风格「AIGC创作台」桌面应用窗口。"""
    _configure_windows_identity()
    import webview

    ensure_runtime_dirs()
    api = DesktopAPI()
    server = LocalAssetServer()
    base_url = server.start()

    icon_path = ASSETS_DIR / "app.ico"
    icon_arg = str(icon_path) if icon_path.is_file() else None

    window = webview.create_window(
        title=APP_NAME,
        url=base_url,
        js_api=api,
        width=1320,
        height=850,
        min_size=(1020, 690),
        background_color="#F2F3F7",
        text_select=True,
    )

    def on_shown() -> None:
        _inject_windows_window_icon(icon_path)

    def on_closed() -> None:
        api.shutdown()
        server.stop()

    window.events.shown += on_shown
    window.events.closed += on_closed
    webview.start(debug=False, icon=icon_arg)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=f"{APP_NAME} — 小红书对标拆解与原创仿写工作台")
    parser.add_argument("--once", action="store_true", help="静默执行一次抓取后退出（无桌面窗口）")
    parser.add_argument("--hours", type=int, default=None, help="覆盖本次抓取时间窗口（小时）")
    args = parser.parse_args()

    if args.once:
        return run_headless_once(window_hours=args.hours)
    return run_desktop_app()


if __name__ == "__main__":
    sys.exit(main())
