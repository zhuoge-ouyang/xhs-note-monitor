"""跨领域内容自适应智能分类引擎：自定义规则 + 全赛道语义主题识别 + 话题自动归纳。"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass

from .models import CategoryRule, NoteRecord

FALLBACK_CATEGORY = "其他"
FALLBACK_COLOR = "#8E8E93"

# 覆盖小红书全主流内容赛道的通用语义分类库（用于任意新监控对象的自动智能分类）
SMART_TOPIC_LIBRARY: list[CategoryRule] = [
    CategoryRule(
        name="作品展示",
        color="#007AFF",
        keywords=[
            "作品集", "作品", "成片", "出片", "样片", "合集", "成果", "出炉", "案例展示",
            "画作", "插画", "设计稿", "poster", "portfolio", "students", "作业",
        ],
    ),
    CategoryRule(
        name="教程干货",
        color="#5856D6",
        keywords=[
            "教程", "干货", "保姆级", "步骤", "技巧", "攻略", "新手", "避坑", "方法论",
            "拆解", "参数", "指南", "教学", "手把手", "经验", "公式", "秘籍", "实操",
        ],
    ),
    CategoryRule(
        name="商业与电商",
        color="#FF9500",
        keywords=[
            "电商", "商拍", "产品图", "主图", "详情页", "甲方", "结款", "变现", "接单",
            "品牌", "带货", "转化", "商业", "选品", "运营", "起号", "流量", "成交",
        ],
    ),
    CategoryRule(
        name="人像与穿搭",
        color="#AF52DE",
        keywords=[
            "人像", "写真", "穿搭", "造型", "时尚", "ootd", "模特", "妆造", "审美",
            "胶片", "氛围感", "肖像", "棚拍", "大片", "杂志", "风格", "显瘦", "搭配",
        ],
    ),
    CategoryRule(
        name="视频与短片",
        color="#FF2D55",
        keywords=[
            "短片", "tvc", "广告片", "动画", "分镜", "剪辑", "运镜", "vlog", "电影感",
            "动态", "视频", "大片感", "混剪", "预告", "镜头",
        ],
        prefer_video=True,
    ),
    CategoryRule(
        name="课程与招募",
        color="#34C759",
        keywords=[
            "课程", "实训", "开班", "报名", "招生", "训练营", "线下课", "小班", "试听",
            "学费", "咨询", "合作", "招募", "有课", "私教", "陪跑",
        ],
    ),
    CategoryRule(
        name="AI与科技",
        color="#0A84FF",
        keywords=[
            "ai", "人工智能", "大模型", "comfyui", "midjourney", "工作流", "agent",
            "提示词", "prompt", "软件", "效率工具", "自动化", "数码", "科技", "手机", "电脑",
            "可灵", "即梦", "sora", "runway",
        ],
    ),
    CategoryRule(
        name="美食与探店",
        color="#FF6B35",
        keywords=[
            "探店", "美食", "餐厅", "咖啡", "甜品", "食谱", "做饭", "好吃", "打卡",
            "烘焙", "奶茶", "火锅", "烧烤", "减脂餐", "早餐", "宵夜", "菜谱",
        ],
    ),
    CategoryRule(
        name="美妆与护肤",
        color="#FF375F",
        keywords=[
            "护肤", "美妆", "口红", "粉底", "眼影", "防晒", "精华", "抗老", "素颜",
            "妆容", "底妆", "化妆", "皮肤", "面膜", "腮红",
        ],
    ),
    CategoryRule(
        name="旅行与户外",
        color="#32ADE6",
        keywords=[
            "旅行", "旅游", "景点", "酒店", "民宿", "自驾", "露营", "徒步", "海边",
            "citywalk", "拍照机位", "机票", "度假", "古镇", "登山", "出游",
        ],
    ),
    CategoryRule(
        name="家居与好物",
        color="#A2845E",
        keywords=[
            "家居", "装修", "软装", "收纳", "好物", "种草", "开箱", "平替", "清单",
            "桌面", "极简", "家具", "租房改造", "小物", "必买",
        ],
    ),
    CategoryRule(
        name="测评与对比",
        color="#FF9F0A",
        keywords=[
            "测评", "实测", "对比", "横评", "优缺点", "值不值得", "真实体验", "拔草",
            "红黑榜", "深度评测", "亲测", "pk",
        ],
    ),
    CategoryRule(
        name="职场与成长",
        color="#30B0C7",
        keywords=[
            "职场", "副业", "成长", "读书", "复盘", "思维", "管理", "面试", "自律",
            "搞钱", "认知", "书单", "学习方法", "效率",
        ],
    ),
    CategoryRule(
        name="生活与日常",
        color="#5AC8FA",
        keywords=[
            "日常", "碎碎念", "记录", "幕后", "花絮", "团队", "课堂", "周末", "心情",
            "plog", "生活", "随手拍", "今日份", "分享",
        ],
    ),
]

GENERIC_STOP_TAGS = {
    "小红书", "小红书成长助手", "笔记灵感", "日常", "分享", "推荐", "记录", "生活",
    "我的日常", "热门", "今日分享", "每日分享", "话题", "干货", "打卡",
}

TAG_COLOR_PALETTE = [
    "#007AFF", "#5856D6", "#AF52DE", "#FF2D55", "#FF9500",
    "#34C759", "#30B0C7", "#32ADE6", "#A2845E", "#FF6B35",
]


def _pick_tag_color(name: str) -> str:
    return TAG_COLOR_PALETTE[sum(ord(c) for c in name) % len(TAG_COLOR_PALETTE)]


@dataclass
class ClassificationResult:
    """单篇笔记的分类结果（透明记录分类来源与命中依据）。"""

    category: str
    color: str
    matched_keywords: list[str]
    score: float
    source: str  # "rule" | "smart_topic" | "hashtag" | "fallback"


def _score_rules(
    title_low: str,
    desc_low: str,
    tags_low: str,
    hint_low: str,
    is_video: bool,
    rules: list[CategoryRule],
) -> tuple[CategoryRule | None, float, list[str]]:
    best_rule: CategoryRule | None = None
    best_score = 0.0
    best_hits: list[str] = []

    for rule in rules:
        score = 0.0
        hits: list[str] = []
        for kw in rule.keywords:
            kw_low = kw.lower().strip()
            if not kw_low:
                continue
            matched = False
            if kw_low in title_low:
                score += 3.2
                matched = True
            if kw_low in tags_low:
                score += 2.4
                matched = True
            if kw_low in desc_low:
                score += 1.1
                matched = True
            if hint_low and kw_low in hint_low:
                # 账号定位简介作为上下文辅助，不单独触发分类，仅在正文/标题已有关联或做消歧时加微权
                score += 0.25
            if matched and kw not in hits:
                hits.append(kw)

        # 如果只命中了账号简介而笔记本身一个关键词都没命中，则不算命中
        if not hits:
            score = 0.0

        if is_video and rule.prefer_video:
            score += 1.6 if score > 0 else 1.3

        if score > best_score:
            best_score = score
            best_rule = rule
            best_hits = hits

    return best_rule, round(best_score, 2), best_hits[:8]


def classify_note(
    title: str,
    desc: str,
    tags: list[str],
    note_type: str,
    rules: list[CategoryRule],
    auto_smart: bool = True,
    account_hint: str = "",
) -> ClassificationResult:
    """三层递进分类：1) 用户自定义规则 -> 2) 全赛道内容语义智能分类 -> 3) 核心话题自动归纳。"""
    title_low = (title or "").lower()
    desc_low = (desc or "").lower()
    tags_low = " ".join(tags or []).lower()
    hint_low = (account_hint or "").lower()
    is_video = (note_type or "").lower() == "video"

    # 1) 计算用户自定义规则得分（给予 1.25 倍优先偏好，但允许高置信度的跨领域智能主题胜出）
    best_rule, best_score, best_hits = _score_rules(
        title_low, desc_low, tags_low, hint_low, is_video, rules
    )

    # 2) 当开启内容自适应智能分类时，与全赛道语义主题库公平竞选
    smart_rule: CategoryRule | None = None
    smart_score = 0.0
    smart_hits: list[str] = []
    if auto_smart:
        smart_rule, smart_score, smart_hits = _score_rules(
            title_low, desc_low, tags_low, hint_low, is_video, SMART_TOPIC_LIBRARY
        )

    rule_weighted = best_score * 1.25
    if best_rule is not None and best_score >= 1.1 and rule_weighted >= smart_score:
        return ClassificationResult(
            category=best_rule.name,
            color=best_rule.color,
            matched_keywords=best_hits,
            score=best_score,
            source="rule",
        )

    if auto_smart and smart_rule is not None and smart_score >= 1.1:
        return ClassificationResult(
            category=smart_rule.name,
            color=smart_rule.color,
            matched_keywords=smart_hits,
            score=smart_score,
            source="smart_topic",
        )

    # 3) 若均未命中，则从笔记自身有辨识度的话题标签自动提炼主题分类
    if auto_smart:
        for raw_tag in tags or []:
            clean = str(raw_tag).strip().lstrip("#")
            if 2 <= len(clean) <= 8 and clean not in GENERIC_STOP_TAGS:
                return ClassificationResult(
                    category=clean,
                    color=_pick_tag_color(clean),
                    matched_keywords=[f"#{clean}"],
                    score=1.0,
                    source="hashtag",
                )

    return ClassificationResult(
        category=FALLBACK_CATEGORY,
        color=FALLBACK_COLOR,
        matched_keywords=[],
        score=0.0,
        source="fallback",
    )


def summarize_account_topics(notes: list[NoteRecord], max_topics: int = 6) -> list[dict[str, object]]:
    """分析某个监控对象已抓取的内容，归纳出高频主题与推荐分类，供界面一键查看/生成。"""
    cat_counter: Counter[str] = Counter()
    tag_counter: Counter[str] = Counter()
    for n in notes:
        if n.category:
            cat_counter[n.category] += 1
        for t in n.tags:
            clean = t.strip().lstrip("#")
            if 2 <= len(clean) <= 10 and clean not in GENERIC_STOP_TAGS:
                tag_counter[clean] += 1

    suggested: list[dict[str, object]] = []
    for tag, cnt in tag_counter.most_common(max_topics):
        suggested.append(
            {
                "name": tag,
                "count": cnt,
                "color": _pick_tag_color(tag),
                "keywords": [tag],
            }
        )
    return suggested
