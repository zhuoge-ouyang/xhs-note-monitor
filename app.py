"""小红书动态采集与分类助手 — 桌面应用与命令行双模式入口。"""

from __future__ import annotations

import argparse
import sys

from src.api import DesktopAPI
from src.local_server import LocalAssetServer
from src.paths import ensure_runtime_dirs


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
    """启动 Apple 风格桌面应用窗口。"""
    import webview

    ensure_runtime_dirs()
    api = DesktopAPI()
    server = LocalAssetServer()
    base_url = server.start()

    window = webview.create_window(
        title="小红书动态监控",
        url=base_url,
        js_api=api,
        width=1260,
        height=830,
        min_size=(980, 680),
        background_color="#F2F3F7",
        text_select=True,
    )

    def on_closed() -> None:
        api.shutdown()
        server.stop()

    window.events.closed += on_closed
    webview.start(debug=False)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="小红书指定账号动态采集与分类助手")
    parser.add_argument("--once", action="store_true", help="静默执行一次抓取后退出（无桌面窗口）")
    parser.add_argument("--hours", type=int, default=None, help="覆盖本次抓取时间窗口（小时）")
    args = parser.parse_args()

    if args.once:
        return run_headless_once(window_hours=args.hours)
    return run_desktop_app()


if __name__ == "__main__":
    sys.exit(main())
