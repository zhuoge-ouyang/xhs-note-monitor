"""统一管理开发模式与 PyInstaller 打包后的资源与用户数据路径。"""

from __future__ import annotations

import sys
from pathlib import Path


def get_bundle_dir() -> Path:
    """返回只读打包资源所在目录（UI 静态文件、图标等）。"""
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS)
    return Path(__file__).resolve().parent.parent


def get_app_dir() -> Path:
    """返回可写应用根目录（打包后为 exe 同级目录，确保配置与成果持久化）。"""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


APP_NAME = "AIGC创作台"
APP_SUBTITLE = "小红书对标拆解与原创工作台"
APP_USER_MODEL_ID = "AIGCStudio.Desktop.App.1"

BUNDLE_DIR = get_bundle_dir()
APP_DIR = get_app_dir()
UI_DIR = BUNDLE_DIR / "ui"
ASSETS_DIR = BUNDLE_DIR / "assets"
DATA_DIR = APP_DIR / "data"
AVATARS_DIR = DATA_DIR / "avatars"
BROWSER_PROFILE_DIR = DATA_DIR / "browser_profile"
OUTPUT_DIR = APP_DIR / "output"
AI_EXPORTS_DIR = OUTPUT_DIR / "AI拆解与仿写"
CONFIG_FILE = APP_DIR / "config.json"
INDEX_FILE = DATA_DIR / "notes_index.json"
AI_WORKSPACE_FILE = DATA_DIR / "ai_workspace.json"
LOG_FILE = DATA_DIR / "app.log"
EXCEL_FILE = OUTPUT_DIR / "笔记总台账.xlsx"


def ensure_runtime_dirs() -> None:
    """确保所有运行期数据目录存在。"""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    AVATARS_DIR.mkdir(parents=True, exist_ok=True)
    BROWSER_PROFILE_DIR.mkdir(parents=True, exist_ok=True)
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    AI_EXPORTS_DIR.mkdir(parents=True, exist_ok=True)
