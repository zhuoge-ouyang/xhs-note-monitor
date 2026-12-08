"""配置文件读写与默认配置构建。"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Optional

from .models import AccountConfig, AppConfig, CategoryRule, FeishuConfig
from .paths import CONFIG_FILE, ensure_runtime_dirs

DEFAULT_TARGET_PROFILE_URL = (
    "https://www.xiaohongshu.com/user/profile/6b09331e000000000500c810"
    "?xsec_token=ABUnlAKseckFc0sEpZj72JbXBMU_NNJc-8X972F1Isr60=&xsec_source=pc_search"
)


def extract_user_id_from_url(url: str) -> str:
    """从任意小红书主页链接中提取 24 位 user_id。"""
    if not url:
        return ""
    match = re.search(r"/user/profile/([0-9a-zA-Z]+)", url)
    return match.group(1) if match else ""


def build_default_config() -> AppConfig:
    """构造首次启动时的默认配置，预置目标账号与分类规则。"""
    default_account = AccountConfig(
        id="6b09331e000000000500c810",
        name="步步造片 AI class(有课)",
        red_id="27008980824",
        user_id="6b09331e000000000500c810",
        profile_url=DEFAULT_TARGET_PROFILE_URL,
        enabled=True,
        notes="AI商业视觉线下实训（电商/人像/短片）",
    )

    default_categories = [
        CategoryRule(
            name="学员作品",
            color="#007AFF",
            keywords=[
                "学员", "作品集", "作品合集", "作业", "结业", "4天学习", "学习作品",
                "students", "student", "往期", "近期学员", "出炉", "成果",
            ],
        ),
        CategoryRule(
            name="电商案例",
            color="#FF9500",
            keywords=[
                "电商", "商拍", "产品图", "主图", "详情页", "静物", "服装", "鞋包",
                "护肤", "美妆", "珠宝", "淘宝", "天猫", "商业大片", "结款", "甲方", "品牌",
            ],
        ),
        CategoryRule(
            name="人像视觉",
            color="#AF52DE",
            keywords=[
                "人像", "写真", "时尚", "模特", "肖像", "棚拍", "大片", "杂志",
                "穿搭", "造型", "光影", "摄影",
            ],
        ),
        CategoryRule(
            name="AI短片",
            color="#FF2D55",
            keywords=[
                "短片", "视频", "TVC", "广告片", "动画", "分镜", "运镜", "动态",
                "剪辑", "电影感", "可灵", "即梦", "Runway", "Sora", "Veo",
            ],
            prefer_video=True,
        ),
        CategoryRule(
            name="课程招生",
            color="#34C759",
            keywords=[
                "线下实训", "实训", "课程", "开班", "报名", "招生", "有课", "学费",
                "线下课", "小班", "训练营", "咨询", "商业合作", "不说AI视觉",
            ],
        ),
        CategoryRule(
            name="日常干货",
            color="#5AC8FA",
            keywords=[
                "团队", "工作流", "教程", "干货", "提示词", "prompt", "ComfyUI",
                "Midjourney", "实战", "幕后", "花絮", "课堂", "日常", "经验", "分享",
            ],
        ),
    ]

    return AppConfig(
        accounts=[default_account],
        categories=default_categories,
        feishu=FeishuConfig(enabled=False),
        window_hours=24,
        schedule_enabled=True,
        schedule_mode="interval",
        interval_minutes=180,
        daily_times=["09:00", "21:00"],
        active_account_id="ALL",
        auto_smart_classify=True,
        headless_crawl=True,
        download_videos=True,
        request_delay_sec=2.5,
        max_scan_notes=30,
        browser_executable="",
    )


class ConfigManager:
    """负责 config.json 的持久化与热更新。"""

    def __init__(self, path: Optional[Path] = None) -> None:
        ensure_runtime_dirs()
        self.path = path or CONFIG_FILE

    def load(self) -> AppConfig:
        if not self.path.exists():
            cfg = build_default_config()
            self.save(cfg)
            return cfg
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            cfg = AppConfig.from_dict(raw)
            if not cfg.categories:
                cfg.categories = build_default_config().categories
            return cfg
        except Exception:
            # 配置文件损坏时保留坏文件备份，不静默丢失用户改动
            backup = self.path.with_suffix(".broken.json")
            try:
                backup.write_bytes(self.path.read_bytes())
            except OSError:
                pass
            cfg = build_default_config()
            self.save(cfg)
            return cfg

    def save(self, cfg: AppConfig) -> AppConfig:
        for acc in cfg.accounts:
            if acc.profile_url and not acc.user_id:
                acc.user_id = extract_user_id_from_url(acc.profile_url)
            if not acc.id:
                acc.id = acc.user_id or acc.red_id or acc.name
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(
            json.dumps(cfg.to_dict(), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        return cfg
