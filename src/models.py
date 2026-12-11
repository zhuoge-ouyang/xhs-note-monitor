"""核心领域数据模型定义（支持多监控对象、双模式定时与内容自适应智能分类）。"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

APPLE_AVATAR_PALETTE = [
    "#1D1D1F",
    "#007AFF",
    "#AF52DE",
    "#FF2D55",
    "#FF9500",
    "#30B0C7",
    "#34C759",
    "#5856D6",
]


def pick_avatar_color(seed: str) -> str:
    if not seed:
        return APPLE_AVATAR_PALETTE[0]
    idx = sum(ord(ch) for ch in seed) % len(APPLE_AVATAR_PALETTE)
    return APPLE_AVATAR_PALETTE[idx]


@dataclass
class AccountConfig:
    """被监控的小红书目标账号配置。"""

    id: str
    name: str
    red_id: str = ""
    user_id: str = ""
    profile_url: str = ""
    enabled: bool = True
    notes: str = ""
    avatar_color: str = ""
    avatar_url: str = ""
    avatar_local: str = ""
    auto_classify_hint: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> AccountConfig:
        acc_id = str(data.get("id") or data.get("user_id") or data.get("red_id") or "default").strip()
        name = str(data.get("name") or "未命名账号").strip()
        color = str(data.get("avatar_color") or "").strip() or pick_avatar_color(acc_id or name)
        return cls(
            id=acc_id,
            name=name,
            red_id=str(data.get("red_id") or "").strip(),
            user_id=str(data.get("user_id") or "").strip(),
            profile_url=str(data.get("profile_url") or "").strip(),
            enabled=bool(data.get("enabled", True)),
            notes=str(data.get("notes") or "").strip(),
            avatar_color=color,
            avatar_url=str(data.get("avatar_url") or "").strip(),
            avatar_local=str(data.get("avatar_local") or "").strip(),
            auto_classify_hint=str(data.get("auto_classify_hint") or "").strip(),
        )


@dataclass
class CategoryRule:
    """单条笔记自定义分类规则。"""

    name: str
    color: str
    keywords: list[str] = field(default_factory=list)
    prefer_video: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> CategoryRule:
        return cls(
            name=str(data.get("name") or "其他").strip(),
            color=str(data.get("color") or "#8E8E93").strip(),
            keywords=[str(k).strip() for k in data.get("keywords", []) if str(k).strip()],
            prefer_video=bool(data.get("prefer_video", False)),
        )


@dataclass
class FeishuConfig:
    """飞书提醒预留配置（当前仅预留接口与数据结构，默认不启用推送）。"""

    enabled: bool = False
    webhook_url: str = ""
    sign_secret: str = ""
    notify_on_new_notes: bool = True
    notify_on_login_expired: bool = True

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> FeishuConfig:
        return cls(
            enabled=bool(data.get("enabled", False)),
            webhook_url=str(data.get("webhook_url") or "").strip(),
            sign_secret=str(data.get("sign_secret") or "").strip(),
            notify_on_new_notes=bool(data.get("notify_on_new_notes", True)),
            notify_on_login_expired=bool(data.get("notify_on_login_expired", True)),
        )


def normalize_daily_times(times: list[str] | Any) -> list[str]:
    """清洗并排序 HH:MM 格式的每日固定巡检时刻列表。"""
    if not isinstance(times, list):
        return ["09:00", "21:00"]
    cleaned: set[str] = set()
    for item in times:
        s = str(item or "").strip().replace("：", ":")
        parts = s.split(":")
        if len(parts) != 2:
            continue
        try:
            hh = int(parts[0])
            mm = int(parts[1])
            if 0 <= hh <= 23 and 0 <= mm <= 59:
                cleaned.add(f"{hh:02d}:{mm:02d}")
        except ValueError:
            continue
    return sorted(cleaned) if cleaned else ["09:00", "21:00"]


@dataclass
class AIProviderConfig:
    """单个 OpenAI 兼容大模型服务商配置（如 DeepSeek / ChatGPT）。"""

    api_key: str = ""
    base_url: str = ""
    model: str = ""
    supports_vision: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(
        cls,
        data: dict[str, Any] | Any,
        default_base_url: str = "",
        default_model: str = "",
        default_supports_vision: bool = False,
    ) -> AIProviderConfig:
        raw = data if isinstance(data, dict) else {}
        raw_vision = raw.get("supports_vision")
        supports_vision = default_supports_vision if raw_vision is None else bool(raw_vision)
        return cls(
            api_key=str(raw.get("api_key") or "").strip(),
            base_url=str(raw.get("base_url") or default_base_url).strip().rstrip("/"),
            model=str(raw.get("model") or default_model).strip(),
            supports_vision=supports_vision,
        )


@dataclass
class AIConfig:
    """AI 拆解与仿写大模型协同配置（支持任意模型名、全流程 ChatGPT 或混合协同）。"""

    deepseek: AIProviderConfig = field(
        default_factory=lambda: AIProviderConfig(
            api_key="",
            base_url="https://api.deepseek.com/v1",
            model="deepseek-chat",
            supports_vision=False,
        )
    )
    openai: AIProviderConfig = field(
        default_factory=lambda: AIProviderConfig(
            api_key="",
            base_url="https://api.openai.com/v1",
            model="gpt-6.3",
            supports_vision=True,
        )
    )
    text_provider: str = "deepseek"  # "deepseek" | "openai"
    vision_provider: str = "openai"  # "openai" | "deepseek"
    enable_video_asr: bool = True
    asr_model: str = "whisper-1"
    creator_persona: str = ""
    timeout_sec: int = 90

    def to_dict(self) -> dict[str, Any]:
        return {
            "deepseek": self.deepseek.to_dict(),
            "openai": self.openai.to_dict(),
            "text_provider": self.text_provider if self.text_provider in ("deepseek", "openai") else "deepseek",
            "vision_provider": self.vision_provider if self.vision_provider in ("openai", "deepseek") else "openai",
            "enable_video_asr": bool(self.enable_video_asr),
            "asr_model": str(self.asr_model or "whisper-1").strip(),
            "creator_persona": str(self.creator_persona or "").strip(),
            "timeout_sec": max(20, min(300, int(self.timeout_sec or 90))),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any] | Any) -> AIConfig:
        raw = data if isinstance(data, dict) else {}
        tp = str(raw.get("text_provider") or "deepseek").strip().lower()
        vp = str(raw.get("vision_provider") or "openai").strip().lower()
        return cls(
            deepseek=AIProviderConfig.from_dict(
                raw.get("deepseek"),
                default_base_url="https://api.deepseek.com/v1",
                default_model="deepseek-chat",
                default_supports_vision=False,
            ),
            openai=AIProviderConfig.from_dict(
                raw.get("openai"),
                default_base_url="https://api.openai.com/v1",
                default_model="gpt-6.3",
                default_supports_vision=True,
            ),
            text_provider=tp if tp in ("deepseek", "openai") else "deepseek",
            vision_provider=vp if vp in ("openai", "deepseek") else "openai",
            enable_video_asr=bool(raw.get("enable_video_asr", True)),
            asr_model=str(raw.get("asr_model") or "whisper-1").strip(),
            creator_persona=str(raw.get("creator_persona") or "").strip(),
            timeout_sec=max(20, min(300, int(raw.get("timeout_sec", 90) or 90))),
        )


@dataclass
class AppConfig:
    """全局应用配置。"""

    accounts: list[AccountConfig] = field(default_factory=list)
    categories: list[CategoryRule] = field(default_factory=list)
    feishu: FeishuConfig = field(default_factory=FeishuConfig)
    ai: AIConfig = field(default_factory=AIConfig)
    window_hours: int = 24
    schedule_enabled: bool = True
    schedule_mode: str = "interval"  # "interval" | "daily_times"
    interval_minutes: int = 180
    daily_times: list[str] = field(default_factory=lambda: ["09:00", "21:00"])
    active_account_id: str = "ALL"
    auto_smart_classify: bool = True
    headless_crawl: bool = True
    download_videos: bool = True
    request_delay_sec: float = 2.5
    max_scan_notes: int = 30
    browser_executable: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "accounts": [a.to_dict() for a in self.accounts],
            "categories": [c.to_dict() for c in self.categories],
            "feishu": self.feishu.to_dict(),
            "ai": self.ai.to_dict(),
            "window_hours": int(self.window_hours),
            "schedule_enabled": bool(self.schedule_enabled),
            "schedule_mode": self.schedule_mode if self.schedule_mode in ("interval", "daily_times") else "interval",
            "interval_minutes": int(self.interval_minutes),
            "daily_times": normalize_daily_times(self.daily_times),
            "active_account_id": str(self.active_account_id or "ALL"),
            "auto_smart_classify": bool(self.auto_smart_classify),
            "headless_crawl": bool(self.headless_crawl),
            "download_videos": bool(self.download_videos),
            "request_delay_sec": float(self.request_delay_sec),
            "max_scan_notes": int(self.max_scan_notes),
            "browser_executable": str(self.browser_executable),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> AppConfig:
        mode = str(data.get("schedule_mode") or "interval").strip()
        if mode not in ("interval", "daily_times"):
            mode = "interval"
        return cls(
            accounts=[AccountConfig.from_dict(a) for a in data.get("accounts", [])],
            categories=[CategoryRule.from_dict(c) for c in data.get("categories", [])],
            feishu=FeishuConfig.from_dict(data.get("feishu", {})),
            ai=AIConfig.from_dict(data.get("ai", {})),
            window_hours=max(1, int(data.get("window_hours", 24))),
            schedule_enabled=bool(data.get("schedule_enabled", True)),
            schedule_mode=mode,
            interval_minutes=max(15, int(data.get("interval_minutes", 180))),
            daily_times=normalize_daily_times(data.get("daily_times", ["09:00", "21:00"])),
            active_account_id=str(data.get("active_account_id") or "ALL"),
            auto_smart_classify=bool(data.get("auto_smart_classify", True)),
            headless_crawl=bool(data.get("headless_crawl", True)),
            download_videos=bool(data.get("download_videos", True)),
            request_delay_sec=max(1.0, float(data.get("request_delay_sec", 2.5))),
            max_scan_notes=max(5, int(data.get("max_scan_notes", 30))),
            browser_executable=str(data.get("browser_executable") or "").strip(),
        )


@dataclass
class NoteRecord:
    """单篇抓取并分类归档后的小红书笔记记录。"""

    note_id: str
    account_id: str
    account_name: str
    title: str
    desc: str
    note_type: str  # "normal" | "video"
    publish_time: str  # ISO "YYYY-MM-DD HH:MM:SS"
    publish_timestamp_ms: int
    publish_date: str  # "YYYY-MM-DD"
    captured_at: str  # ISO "YYYY-MM-DD HH:MM:SS"
    category: str
    category_color: str
    classify_source: str = "rule"  # "rule" | "smart_topic" | "hashtag" | "fallback"
    matched_keywords: list[str] = field(default_factory=list)
    tags: list[str] = field(default_factory=list)
    liked_count: str = "0"
    collected_count: str = "0"
    comment_count: str = "0"
    share_count: str = "0"
    note_url: str = ""
    image_urls: list[str] = field(default_factory=list)
    local_images: list[str] = field(default_factory=list)
    video_url: str = ""
    video_backup_urls: list[str] = field(default_factory=list)
    local_video: str = ""
    folder_rel_path: str = ""
    is_pinned: bool = False
    ip_location: str = ""
    is_starred: bool = False
    is_read: bool = False
    source_mode: str = "account"  # "account" | "single_url" | "manual"
    manual_transcript: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> NoteRecord:
        return cls(
            note_id=str(data.get("note_id", "")),
            account_id=str(data.get("account_id", "")),
            account_name=str(data.get("account_name", "")),
            title=str(data.get("title", "")),
            desc=str(data.get("desc", "")),
            note_type=str(data.get("note_type", "normal")),
            publish_time=str(data.get("publish_time", "")),
            publish_timestamp_ms=int(data.get("publish_timestamp_ms", 0)),
            publish_date=str(data.get("publish_date", "")),
            captured_at=str(data.get("captured_at", "")),
            category=str(data.get("category", "其他")),
            category_color=str(data.get("category_color", "#8E8E93")),
            classify_source=str(data.get("classify_source", "rule")),
            matched_keywords=list(data.get("matched_keywords", [])),
            tags=list(data.get("tags", [])),
            liked_count=str(data.get("liked_count", "0")),
            collected_count=str(data.get("collected_count", "0")),
            comment_count=str(data.get("comment_count", "0")),
            share_count=str(data.get("share_count", "0")),
            note_url=str(data.get("note_url", "")),
            image_urls=list(data.get("image_urls", [])),
            local_images=list(data.get("local_images", [])),
            video_url=str(data.get("video_url", "")),
            video_backup_urls=list(data.get("video_backup_urls", [])),
            local_video=str(data.get("local_video", "")),
            folder_rel_path=str(data.get("folder_rel_path", "")),
            is_pinned=bool(data.get("is_pinned", False)),
            ip_location=str(data.get("ip_location", "")),
            is_starred=bool(data.get("is_starred", False)),
            is_read=bool(data.get("is_read", False)),
            source_mode=str(data.get("source_mode") or "account"),
            manual_transcript=str(data.get("manual_transcript") or ""),
        )


@dataclass
class CrawlRunResult:
    """一次完整定时或手动抓取的执行摘要。"""

    success: bool
    started_at: str
    finished_at: str
    accounts_checked: int = 0
    notes_scanned: int = 0
    new_notes: list[NoteRecord] = field(default_factory=list)
    skipped_existing: int = 0
    skipped_older: int = 0
    images_downloaded: int = 0
    videos_downloaded: int = 0
    login_expired: bool = False
    error_message: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "success": self.success,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "accounts_checked": self.accounts_checked,
            "notes_scanned": self.notes_scanned,
            "new_notes_count": len(self.new_notes),
            "new_notes": [n.to_dict() for n in self.new_notes],
            "skipped_existing": self.skipped_existing,
            "skipped_older": self.skipped_older,
            "images_downloaded": self.images_downloaded,
            "videos_downloaded": self.videos_downloaded,
            "login_expired": self.login_expired,
            "error_message": self.error_message,
        }
