"""DeepSeek + ChatGPT（OpenAI 兼容）协同 AI 服务：单篇图文/视频拆解、原创仿写框架、账号思路复盘。"""

from __future__ import annotations

import base64
import json
import mimetypes
import re
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Optional

import httpx

from .models import AIConfig, AIProviderConfig, AccountConfig, NoteRecord

LogCallback = Callable[[str, str], None]

PROVIDER_LABELS = {
    "deepseek": "DeepSeek",
    "openai": "ChatGPT",
}

MAX_VISION_IMAGES = 8
MAX_ASR_FILE_BYTES = 24 * 1024 * 1024  # OpenAI Whisper 单文件 25MB 限制，留 1MB 安全余量


def _normalize_base_url(base_url: str, fallback: str) -> str:
    url = (base_url or fallback).strip().rstrip("/")
    if not url:
        return fallback.rstrip("/")
    return url


def _extract_json_block(text: str) -> Optional[dict[str, Any]]:
    """尽量从大模型输出中提取结构化 JSON 对象，兼容 ```json 代码块与前后说明文字。"""
    raw = (text or "").strip()
    if not raw:
        return None
    # 1) 直接解析
    try:
        parsed = json.loads(raw)
        if isinstance(parsed, dict):
            return parsed
    except Exception:
        pass
    # 2) 提取 ```json ... ``` 或 ``` ... ```
    fence_match = re.search(r"```(?:json)?\s*(\{[\s\S]*\})\s*```", raw, re.IGNORECASE)
    if fence_match:
        try:
            parsed = json.loads(fence_match.group(1))
            if isinstance(parsed, dict):
                return parsed
        except Exception:
            pass
    # 3) 提取首尾花括号
    first = raw.find("{")
    last = raw.rfind("}")
    if first != -1 and last > first:
        try:
            parsed = json.loads(raw[first : last + 1])
            if isinstance(parsed, dict):
                return parsed
        except Exception:
            pass
    return None


def _encode_image_file_as_data_url(path: Path) -> Optional[str]:
    if not path.is_file():
        return None
    try:
        data = path.read_bytes()
        if not data or len(data) > 12 * 1024 * 1024:
            return None
        ctype, _ = mimetypes.guess_type(str(path))
        if not ctype or not ctype.startswith("image/"):
            ext = path.suffix.lower()
            ctype = {
                ".png": "image/png",
                ".webp": "image/webp",
                ".gif": "image/gif",
            }.get(ext, "image/jpeg")
        b64 = base64.b64encode(data).decode("ascii")
        return f"data:{ctype};base64,{b64}"
    except OSError:
        return None


def _friendly_http_error(provider_label: str, status_code: int, body_text: str) -> str:
    detail = ""
    try:
        j = json.loads(body_text)
        err = j.get("error")
        if isinstance(err, dict):
            detail = str(err.get("message") or err.get("code") or "")
        elif isinstance(err, str):
            detail = err
    except Exception:
        detail = (body_text or "").strip()[:160]

    if status_code == 400 and any(
        kw in detail.lower() for kw in ("image_url", "vision", "multimodal", "unknown variant", "does not support image")
    ):
        return (
            f"{provider_label} 当前接口或模型不支持直接接收图片（{detail}）。"
            "请前往「定时与 AI 设置」关闭该服务商的「允许发送图片/视频帧」开关，或切换至支持识图的模型/ChatGPT。"
        )
    if status_code == 401:
        return f"{provider_label} API 密钥无效或已过期（401），请核对密钥。{(' ' + detail) if detail else ''}"
    if status_code == 402:
        return f"{provider_label} 账户余额不足（402），请先充值。{(' ' + detail) if detail else ''}"
    if status_code == 404:
        return f"{provider_label} 接口地址或模型名称不存在（404），请核对 Base URL 与模型名。{(' ' + detail) if detail else ''}"
    if status_code == 429:
        return f"{provider_label} 请求频率受限或额度已满（429），请稍后再试。{(' ' + detail) if detail else ''}"
    return f"{provider_label} 请求失败（HTTP {status_code}）：{detail or '请检查接口地址与网络连通性'}"


def _build_deconstruction_markdown(note: NoteRecord, data: dict[str, Any]) -> str:
    lines = [
        f"# 爆款拆解：{note.title or note.note_id}",
        "",
        f"- **来源账号**：{note.account_name or '未知'}",
        f"- **笔记类型**：{'视频笔记' if note.note_type == 'video' else '图文笔记'}",
        f"- **互动参考**：赞 {note.liked_count} ｜ 收藏 {note.collected_count} ｜ 评论 {note.comment_count}",
        f"- **分析模型**：{data.get('provider_label', '')} (`{data.get('model', '')}`)",
        f"- **实际读取材料**：{'、'.join(data.get('materials_used') or []) or '标题与正文'}",
    ]
    if note.note_url:
        lines.append(f"- **原文链接**：{note.note_url}")
    if data.get("notices"):
        lines.append(f"- **说明提示**：{'；'.join(data['notices'])}")

    lines.extend([
        "",
        "## 一句话定位",
        data.get("one_liner") or "（无）",
        "",
        "## 目标受众",
        data.get("target_audience") or "（无）",
        "",
        "## 封面与标题钩子",
        data.get("hook_analysis") or "（无）",
        "",
        "## 内容拆解结构",
    ])
    for idx, step in enumerate(data.get("structure_steps") or [], start=1):
        if isinstance(step, dict):
            stage = step.get("timing_or_page") or f"阶段 {idx}"
            title = step.get("step") or ""
            what = step.get("what_it_does") or ""
            tech = step.get("technique") or ""
            lines.append(f"{idx}. **{stage}{' · ' + title if title else ''}**：{what}" + (f"（技巧：{tech}）" if tech else ""))
        else:
            lines.append(f"{idx}. {step}")

    lines.extend(["", "## 为什么流量好（可复用亮点）"])
    for item in data.get("why_it_works") or []:
        lines.append(f"- {item}")

    if data.get("reusable_formula"):
        lines.extend(["", "## 可套用内容公式", f"> {data['reusable_formula']}"])

    if data.get("angles"):
        lines.extend(["", "## 推荐原创切入角度"])
        for idx, ang in enumerate(data["angles"], start=1):
            if isinstance(ang, dict):
                lines.append(
                    f"{idx}. **{ang.get('title', '切入角度')}**：{ang.get('positioning', '')}"
                    + (f" ｜ 差异化：{ang.get('differentiation', '')}" if ang.get("differentiation") else "")
                )

    return "\n".join(lines).strip()


def _build_rewrite_markdown(note: NoteRecord, data: dict[str, Any]) -> str:
    lines = [
        f"# 原创仿写方案：{data.get('angle_title') or note.title or note.note_id}",
        "",
        f"- **参考原笔记**：{note.title or note.note_id}（{note.account_name}）",
        f"- **生成模型**：{data.get('provider_label', '')} (`{data.get('model', '')}`)",
        f"- **生成时间**：{data.get('created_at', '')}",
    ]
    if data.get("user_idea"):
        lines.append(f"- **你的创作方向/手头素材**：{data['user_idea']}")

    lines.extend(["", "## 备选爆款标题"])
    for idx, t in enumerate(data.get("titles") or [], start=1):
        lines.append(f"{idx}. {t}")

    if data.get("cover_idea"):
        lines.extend(["", "## 封面视觉与大字建议", data["cover_idea"]])

    lines.extend(["", "## 逐页 / 分段制作大纲"])
    for idx, sec in enumerate(data.get("outline") or [], start=1):
        if isinstance(sec, dict):
            head = sec.get("section") or f"第 {idx} 部分"
            vis = sec.get("visual") or ""
            copy_text = sec.get("copy_or_script") or ""
            tip = sec.get("tip") or ""
            lines.append(f"### {idx}. {head}")
            if vis:
                lines.append(f"- **画面/出图**：{vis}")
            if copy_text:
                lines.append(f"- **文字/口播**：{copy_text}")
            if tip:
                lines.append(f"- **执行提醒**：{tip}")
        else:
            lines.append(f"- {sec}")

    if data.get("full_copy"):
        lines.extend(["", "## 完整小红书正文参考", data["full_copy"]])

    if data.get("hashtags"):
        lines.extend(["", "## 推荐话题标签", " ".join("#" + str(t).lstrip("#") for t in data["hashtags"])])

    if data.get("asset_checklist"):
        lines.extend(["", "## 待准备原图 / 录屏 / 实测清单"])
        for item in data["asset_checklist"]:
            lines.append(f"- [ ] {item}")

    if data.get("originality_check"):
        lines.extend(["", "## 原创度自查要点"])
        for item in data["originality_check"]:
            lines.append(f"- {item}")

    return "\n".join(lines).strip()


def _build_account_review_markdown(account_name: str, data: dict[str, Any]) -> str:
    lines = [
        f"# 对标账号内容思路复盘：{account_name}",
        "",
        f"- **样本范围**：共分析 {data.get('sample_count', 0)} 篇已归档笔记",
        f"- **分析模型**：{data.get('provider_label', '')} (`{data.get('model', '')}`)",
        f"- **生成时间**：{data.get('created_at', '')}",
        "",
        "## 账号定位与核心人设",
        data.get("positioning") or "（无）",
        "",
        "## 主要内容板块",
    ]
    for p in data.get("content_pillars") or []:
        if isinstance(p, dict):
            lines.append(f"- **{p.get('name', '主题')}**：{p.get('detail', '')}")
        else:
            lines.append(f"- {p}")

    lines.extend(["", "## 高流量笔记的共同套路"])
    for item in data.get("top_patterns") or []:
        lines.append(f"- {item}")

    if data.get("hook_style"):
        lines.extend(["", "## 标题与封面风格总结", data["hook_style"]])

    lines.extend(["", "## 给你的模仿与超越切入建议"])
    for idx, tip in enumerate(data.get("actionable_plan") or [], start=1):
        lines.append(f"{idx}. {tip}")

    return "\n".join(lines).strip()


class AIContentService:
    """封装 DeepSeek 与 ChatGPT（OpenAI 兼容接口）调用，统一提供拆解、仿写与复盘能力。"""

    def __init__(self, log_cb: Optional[LogCallback] = None) -> None:
        self._log_cb = log_cb

    def _log(self, level: str, msg: str) -> None:
        if self._log_cb:
            self._log_cb(level, msg)

    def _select_provider(
        self,
        ai_cfg: AIConfig,
        *,
        need_vision: bool = False,
        requested: str = "auto",
        model_override: str = "",
    ) -> tuple[str, AIProviderConfig, bool, list[str]]:
        """返回 (provider_key, provider_cfg, can_use_vision, notices)。"""
        notices: list[str] = []
        ds = ai_cfg.deepseek
        oa = ai_cfg.openai
        has_ds = bool(ds.api_key.strip())
        has_oa = bool(oa.api_key.strip())

        if not has_ds and not has_oa:
            raise ValueError("尚未配置 DeepSeek 或 ChatGPT 的 API 密钥，请先前往「定时与 AI 设置」填写。")

        def _with_override(cfg: AIProviderConfig) -> AIProviderConfig:
            m = (model_override or "").strip()
            if not m:
                return cfg
            return AIProviderConfig(
                api_key=cfg.api_key,
                base_url=cfg.base_url,
                model=m,
                supports_vision=cfg.supports_vision,
            )

        req = (requested or "auto").strip().lower()
        if req == "deepseek":
            if not has_ds:
                raise ValueError("已指定使用 DeepSeek，但尚未填写 DeepSeek API 密钥。")
            return "deepseek", _with_override(ds), bool(need_vision and ds.supports_vision), notices

        if req == "openai":
            if not has_oa:
                raise ValueError("已指定使用 ChatGPT，但尚未填写 ChatGPT API 密钥。")
            return "openai", _with_override(oa), bool(need_vision and oa.supports_vision), notices

        # auto 模式按全局配置分工（支持全 ChatGPT、全 DeepSeek 或混合协同）
        if need_vision:
            preferred = ai_cfg.vision_provider
            if preferred == "openai" and has_oa:
                return "openai", _with_override(oa), bool(oa.supports_vision), notices
            if preferred == "deepseek" and has_ds:
                return "deepseek", _with_override(ds), bool(ds.supports_vision), notices
            if has_oa:
                return "openai", _with_override(oa), bool(oa.supports_vision), notices
            return "deepseek", _with_override(ds), bool(ds.supports_vision), notices

        preferred = ai_cfg.text_provider
        if preferred == "deepseek" and has_ds:
            return "deepseek", _with_override(ds), False, notices
        if preferred == "openai" and has_oa:
            return "openai", _with_override(oa), False, notices
        if has_ds:
            return "deepseek", _with_override(ds), False, notices
        return "openai", _with_override(oa), False, notices

    def _chat_completion(
        self,
        provider_key: str,
        provider_cfg: AIProviderConfig,
        messages: list[dict[str, Any]],
        *,
        timeout_sec: int = 90,
        temperature: float = 0.5,
        max_tokens: int = 2800,
    ) -> str:
        fallback_url = "https://api.deepseek.com/v1" if provider_key == "deepseek" else "https://api.openai.com/v1"
        fallback_model = "deepseek-chat" if provider_key == "deepseek" else "gpt-6.3"
        base_url = _normalize_base_url(provider_cfg.base_url, fallback_url)
        model = (provider_cfg.model or fallback_model).strip()
        endpoint = f"{base_url}/chat/completions"
        label = PROVIDER_LABELS.get(provider_key, provider_key)

        headers = {
            "Authorization": f"Bearer {provider_cfg.api_key.strip()}",
            "Content-Type": "application/json",
        }
        payload: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }

        try:
            with httpx.Client(timeout=httpx.Timeout(connect=20.0, read=float(timeout_sec), write=30.0, pool=20.0)) as client:
                resp = client.post(endpoint, headers=headers, json=payload)
        except httpx.TimeoutException as exc:
            raise RuntimeError(f"{label} 响应超时（超过 {timeout_sec} 秒），请检查网络或中转地址后重试。") from exc
        except httpx.HTTPError as exc:
            raise RuntimeError(f"无法连接 {label}（{base_url}）：{exc}。若在国内访问 ChatGPT，请填写可用中转 Base URL。") from exc

        if resp.status_code >= 400:
            raise RuntimeError(_friendly_http_error(label, resp.status_code, resp.text))

        try:
            data = resp.json()
            choices = data.get("choices") or []
            content = (choices[0].get("message") or {}).get("content") or ""
        except Exception as exc:
            raise RuntimeError(f"{label} 返回数据格式异常：{exc}") from exc

        if isinstance(content, list):
            parts = [str(p.get("text") or "") for p in content if isinstance(p, dict)]
            content = "\n".join(parts)
        return str(content).strip()

    def transcribe_video_if_possible(
        self,
        video_path: Path,
        ai_cfg: AIConfig,
    ) -> tuple[str, str]:
        """调用 OpenAI 兼容语音转文字接口提取视频口播，返回 (transcript, notice)。"""
        if not ai_cfg.enable_video_asr:
            return "", "已关闭视频语音自动转写。"
        if not ai_cfg.openai.api_key.strip():
            return "", "未配置 ChatGPT 密钥，未自动转写视频口播（可手动补充口播字幕）。"
        if not video_path.is_file():
            return "", "未找到本地视频文件，无法提取视频口播。"
        size = video_path.stat().st_size
        if size <= 0:
            return "", "本地视频文件为空。"
        if size > MAX_ASR_FILE_BYTES:
            mb = round(size / (1024 * 1024), 1)
            return "", f"视频文件体积 {mb}MB 超过语音转写接口单次 24MB 限制，本次未转写口播（可手动粘贴字幕）。"

        base_url = _normalize_base_url(ai_cfg.openai.base_url, "https://api.openai.com/v1")
        endpoint = f"{base_url}/audio/transcriptions"
        asr_model = (ai_cfg.asr_model or "whisper-1").strip()
        headers = {"Authorization": f"Bearer {ai_cfg.openai.api_key.strip()}"}

        try:
            with video_path.open("rb") as fh:
                files = {"file": (video_path.name, fh, "video/mp4")}
                data = {"model": asr_model, "language": "zh"}
                with httpx.Client(timeout=httpx.Timeout(connect=20.0, read=120.0, write=60.0, pool=20.0)) as client:
                    resp = client.post(endpoint, headers=headers, files=files, data=data)
            if resp.status_code >= 400:
                return "", f"视频口播转写接口返回 {resp.status_code}（当前中转或模型可能不支持音频转写），已跳过口播转写。"
            body = resp.json()
            text = str(body.get("text") or "").strip()
            if not text:
                return "", "视频未识别到明显人声口播（可能为纯画面/纯配乐视频）。"
            return text, ""
        except Exception as exc:
            return "", f"视频语音转写失败（{exc}），本次基于正文与画面关键帧继续拆解。"

    def test_connection(
        self,
        provider_key: str,
        provider_cfg: AIProviderConfig,
    ) -> dict[str, Any]:
        """验证指定服务商（DeepSeek / ChatGPT）的密钥、地址与模型可用性。"""
        label = PROVIDER_LABELS.get(provider_key, provider_key)
        if not provider_cfg.api_key.strip():
            return {"ok": False, "message": f"请先填写 {label} 的 API 密钥。"}

        t0 = time.perf_counter()
        try:
            reply = self._chat_completion(
                provider_key,
                provider_cfg,
                [{"role": "user", "content": "请只回复：OK"}],
                timeout_sec=25,
                temperature=0.0,
                max_tokens=16,
            )
            ms = int((time.perf_counter() - t0) * 1000)
            return {
                "ok": True,
                "latency_ms": ms,
                "reply": reply[:40],
                "message": f"{label} 连接成功（耗时 {ms} ms，模型 {provider_cfg.model or '默认'}）",
            }
        except Exception as exc:
            return {"ok": False, "message": str(exc)}

    def deconstruct_note(
        self,
        note: NoteRecord,
        output_dir: Path,
        ai_cfg: AIConfig,
        *,
        video_frames: Optional[list[str]] = None,
        extra_context: str = "",
        provider: str = "auto",
        model_override: str = "",
    ) -> tuple[dict[str, Any], str]:
        """对单篇图文或视频笔记做结构化爆款拆解，返回 (result_dict, new_transcript_if_generated)。"""
        local_img_paths = [
            output_dir / rel for rel in (note.local_images or []) if rel and (output_dir / rel).is_file()
        ]
        clean_video_frames = [
            f for f in (video_frames or []) if isinstance(f, str) and f.startswith("data:image/")
        ][:MAX_VISION_IMAGES]
        has_visuals = bool(local_img_paths or clean_video_frames)

        req_provider = (provider or "auto").strip().lower()
        provider_key, provider_cfg, can_use_vision, notices = self._select_provider(
            ai_cfg,
            need_vision=has_visuals,
            requested=req_provider,
            model_override=model_override,
        )
        label = PROVIDER_LABELS.get(provider_key, provider_key)

        materials_used: list[str] = ["标题与正文"]
        if note.tags:
            materials_used.append(f"话题标签({len(note.tags)}个)")

        # 视频口播转写（已有手工字幕直接复用；仅在开启自动转写、已配 ChatGPT 密钥且未显式指定纯 DeepSeek 时尝试）
        transcript = (note.manual_transcript or "").strip()
        generated_transcript = ""
        if transcript:
            materials_used.append("口播/补充文字稿")
        elif (
            note.note_type == "video"
            and note.local_video
            and ai_cfg.enable_video_asr
            and bool(ai_cfg.openai.api_key.strip())
            and req_provider != "deepseek"
        ):
            v_path = output_dir / note.local_video
            if v_path.is_file():
                self._log("info", "正在尝试提取视频语音口播字幕…")
                asr_text, asr_notice = self.transcribe_video_if_possible(v_path, ai_cfg)
                if asr_text:
                    transcript = asr_text
                    generated_transcript = asr_text
                    materials_used.append("视频自动转写口播")
                elif asr_notice:
                    notices.append(asr_notice)

        # 准备视觉输入（仅在所选模型开启识图能力时发送原图/视频关键帧，顶部材料条如实展示）
        visual_data_urls: list[str] = []
        if can_use_vision:
            if note.note_type == "video" and clean_video_frames:
                visual_data_urls = clean_video_frames[:MAX_VISION_IMAGES]
                materials_used.append(f"视频关键画面({len(visual_data_urls)}帧)")
            elif local_img_paths:
                for p in local_img_paths[:MAX_VISION_IMAGES]:
                    encoded = _encode_image_file_as_data_url(p)
                    if encoded:
                        visual_data_urls.append(encoded)
                if visual_data_urls:
                    suffix = f"（共{len(local_img_paths)}张，读取前{len(visual_data_urls)}张）" if len(local_img_paths) > len(visual_data_urls) else ""
                    materials_used.append(f"笔记原图({len(visual_data_urls)}张){suffix}")

        if extra_context.strip():
            materials_used.append("补充背景说明")

        system_prompt = (
            "你是一位精通小红书 AIGC 赛道的资深爆款内容拆解顾问，擅长把一条高表现图文或视频笔记拆成"
            "可核对、可复用的教学与创作框架。\n"
            "严格要求：\n"
            "1. 只依据实际提供的文字、图片/关键帧和口播内容分析，没看到的内容绝不编造。\n"
            "2. 用简体中文输出，语言务实、直击重点，不说空话套话。\n"
            "3. 必须严格返回单个合法 JSON 对象（不要输出多余解释），字段结构如下：\n"
            "{\n"
            '  "one_liner": "一句话说清这篇笔记在教什么、解决什么具体问题",\n'
            '  "target_audience": "精准受众是谁、处于什么痛点场景",\n'
            '  "hook_analysis": "封面视觉与标题钩子拆解（为什么让人忍不住点进来）",\n'
            '  "structure_steps": [\n'
            '    {"timing_or_page": "封面/图1 或 00:00-00:05", "step": "环节名称", "what_it_does": "这一页/这一段具体讲了或展示了什么", "technique": "用到的表达/留人技巧"}\n'
            "  ],\n"
            '  "why_it_works": ["可核对的爆款原因1", "爆款原因2", "爆款原因3"],\n'
            '  "reusable_formula": "提炼成一句可直接套用的小红书爆款内容公式",\n'
            '  "angles": [\n'
            '    {"title": "原创切入角度1（不撞车）", "positioning": "核心讲法与新场景", "differentiation": "和原作的差异点（怎么避免洗稿）", "suitable_for": "适合什么手头素材"},\n'
            '    {"title": "原创切入角度2", "positioning": "...", "differentiation": "...", "suitable_for": "..."},\n'
            '    {"title": "原创切入角度3", "positioning": "...", "differentiation": "...", "suitable_for": "..."}\n'
            "  ]\n"
            "}"
        )

        text_lines = [
            f"【笔记标题】{note.title or '（无标题）'}",
            f"【作者账号】{note.account_name or '未知'}",
            f"【笔记类型】{'视频笔记' if note.note_type == 'video' else '图文笔记'}",
            f"【互动参考】点赞 {note.liked_count} ｜ 收藏 {note.collected_count} ｜ 评论 {note.comment_count}",
            f"【话题标签】{' '.join('#' + t for t in note.tags) if note.tags else '无'}",
            f"【正文内容】\n{note.desc or '（无正文文字）'}",
        ]
        if transcript:
            text_lines.append(f"\n【视频口播/补充文字稿】\n{transcript[:4000]}")
        if extra_context.strip():
            text_lines.append(f"\n【用户补充说明/想重点关注的点】\n{extra_context.strip()[:1200]}")
        if ai_cfg.creator_persona.strip():
            text_lines.append(f"\n【我的账号定位（生成3个原创切入角度时请贴合）】\n{ai_cfg.creator_persona.strip()}")

        user_prompt_text = "\n".join(text_lines)

        if visual_data_urls:
            user_content: Any = [{"type": "text", "text": user_prompt_text}]
            for idx, data_url in enumerate(visual_data_urls, start=1):
                label_txt = f"第 {idx} 帧视频关键画面：" if note.note_type == "video" else f"第 {idx} 页笔记原图："
                user_content.append({"type": "text", "text": label_txt})
                user_content.append({"type": "image_url", "image_url": {"url": data_url, "detail": "auto"}})
        else:
            user_content = user_prompt_text

        self._log("info", f"正在调用 {label}（{provider_cfg.model}）拆解「{note.title or note.note_id}」…")
        raw_reply = self._chat_completion(
            provider_key,
            provider_cfg,
            [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_content},
            ],
            timeout_sec=ai_cfg.timeout_sec,
            temperature=0.45,
            max_tokens=3000,
        )

        parsed = _extract_json_block(raw_reply)
        if not parsed:
            parsed = {
                "one_liner": "已完成拆解（模型返回自由文本格式）",
                "target_audience": "见下方完整分析",
                "hook_analysis": raw_reply[:600],
                "structure_steps": [],
                "why_it_works": [],
                "reusable_formula": "",
                "angles": [
                    {
                        "title": "同类技法换垂直场景实测",
                        "positioning": "用相同展示结构，换成自己手头的真实案例对比",
                        "differentiation": "全部替换为自有案例图与实测参数",
                        "suitable_for": "已有实测图或录屏素材",
                    }
                ],
            }

        result = {
            "note_id": note.note_id,
            "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "provider": provider_key,
            "provider_label": label,
            "model": provider_cfg.model,
            "vision_enabled": bool(visual_data_urls),
            "materials_used": materials_used,
            "notices": notices,
            "one_liner": str(parsed.get("one_liner") or "").strip(),
            "target_audience": str(parsed.get("target_audience") or "").strip(),
            "hook_analysis": str(parsed.get("hook_analysis") or "").strip(),
            "structure_steps": parsed.get("structure_steps") if isinstance(parsed.get("structure_steps"), list) else [],
            "why_it_works": parsed.get("why_it_works") if isinstance(parsed.get("why_it_works"), list) else [],
            "reusable_formula": str(parsed.get("reusable_formula") or "").strip(),
            "angles": parsed.get("angles") if isinstance(parsed.get("angles"), list) else [],
            "raw_text": raw_reply if not parsed.get("structure_steps") else "",
        }
        result["markdown"] = _build_deconstruction_markdown(note, result)
        self._log("success", f"已完成单篇拆解：「{note.title or note.note_id}」（{label}）")
        return result, generated_transcript

    def generate_rewrite(
        self,
        note: NoteRecord,
        deconstruction: Optional[dict[str, Any]],
        ai_cfg: AIConfig,
        *,
        angle_title: str = "",
        angle_desc: str = "",
        user_idea: str = "",
        output_format: str = "auto",  # "auto" | "normal" | "video"
        provider: str = "auto",
        model_override: str = "",
    ) -> dict[str, Any]:
        """基于爆款拆解与创作者自有想法，生成可直接执行的原创仿写大纲、正文与素材清单。"""
        provider_key, provider_cfg, _, notices = self._select_provider(
            ai_cfg, need_vision=False, requested=provider, model_override=model_override
        )
        label = PROVIDER_LABELS.get(provider_key, provider_key)
        target_fmt = note.note_type if output_format == "auto" else output_format
        fmt_label = "短视频分镜与口播方案" if target_fmt == "video" else "小红书逐页图文方案"

        system_prompt = (
            "你是一位顶级小红书 AIGC 原创内容策划与文案总监。你的任务是帮助创作者借鉴爆款的底层结构与表达节奏，"
            "用**全新案例、实测过程和自己的观点**重新做出一条高转化、零抄袭感、拿来就能拍/写的原创小红书内容。\n"
            "严格要求：\n"
            "1. 绝不直接照抄原作句子，必须彻底换成新的切入点、新案例、新对比或新演示步骤。\n"
            "2. 标题要有强小红书网感（痛点/反差/具体结果/干货价值），不要生硬机器味。\n"
            "3. 严格输出单个合法 JSON 对象，字段如下：\n"
            "{\n"
            '  "titles": ["备选标题1", "备选标题2", "备选标题3", "备选标题4", "备选标题5"],\n'
            '  "cover_idea": "封面构图建议 + 封面主副大字文案",\n'
            '  "outline": [\n'
            '    {"section": "图1封面 / 00:00-00:05 开头钩子", "visual": "需要展示的画面/对比图/录屏操作", "copy_or_script": "这一页图上文字或口播话术", "tip": "拍摄/出图或节奏提醒"}\n'
            "  ],\n"
            '  "full_copy": "可直接微调发布的小红书完整正文（分段清晰，自然带结尾互动引导）",\n'
            '  "hashtags": ["标签1", "标签2", "标签3", "标签4", "标签5"],\n'
            '  "asset_checklist": ["要准备的自制原图/对比样本1", "AI实测步骤/录屏任务2", "需要核实的模型参数或失败对照图3"],\n'
            '  "originality_check": ["借鉴了什么方法/结构", "哪些案例与画面必须使用自己实测素材，避免与原作撞车"]\n'
            "}"
        )

        dec_summary = ""
        if deconstruction:
            dec_summary = (
                f"- 原作核心：{deconstruction.get('one_liner', '')}\n"
                f"- 爆款公式：{deconstruction.get('reusable_formula', '')}\n"
                f"- 钩子分析：{deconstruction.get('hook_analysis', '')}\n"
                f"- 结构拆解：{json.dumps(deconstruction.get('structure_steps') or [], ensure_ascii=False)[:1400]}"
            )

        user_prompt = "\n".join([
            f"【目标产出形式】{fmt_label}",
            f"【参考爆款标题】{note.title or '（无标题）'}",
            f"【参考爆款正文摘录】{(note.desc or '')[:1200]}",
            f"【已拆解结构摘要】\n{dec_summary or '（未前置拆解，请直接分析参考原文结构后原创重构）'}",
            f"【选定的原创切入角度】{angle_title or '请为我设计最容易起量且不撞车的原创角度'}",
            f"【切入角度说明】{angle_desc or '无'}",
            f"【创作者补充想法 / 手头已有素材或想讲的产品】{user_idea or '未特别指定，请结合 AIGC 实用场景给出最容易低成本实测的方案'}",
            f"【我的账号人设定位】{ai_cfg.creator_persona or 'AIGC 实操创作者，用通俗实战帮观众看懂怎么上手出效果'}",
        ])

        self._log("info", f"正在调用 {label}（{provider_cfg.model}）生成原创仿写框架…")
        raw_reply = self._chat_completion(
            provider_key,
            provider_cfg,
            [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            timeout_sec=ai_cfg.timeout_sec,
            temperature=0.72,
            max_tokens=3200,
        )

        parsed = _extract_json_block(raw_reply)
        if not parsed:
            parsed = {
                "titles": [angle_title or f"原创重构：{note.title}"],
                "cover_idea": "见完整正文参考",
                "outline": [],
                "full_copy": raw_reply,
                "hashtags": note.tags[:5],
                "asset_checklist": [],
                "originality_check": [],
            }

        result = {
            "id": f"rw_{int(time.time())}",
            "note_id": note.note_id,
            "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "provider": provider_key,
            "provider_label": label,
            "model": provider_cfg.model,
            "output_format": target_fmt,
            "angle_title": angle_title or "原创仿写方案",
            "angle_desc": angle_desc,
            "user_idea": user_idea,
            "notices": notices,
            "titles": parsed.get("titles") if isinstance(parsed.get("titles"), list) else [],
            "cover_idea": str(parsed.get("cover_idea") or "").strip(),
            "outline": parsed.get("outline") if isinstance(parsed.get("outline"), list) else [],
            "full_copy": str(parsed.get("full_copy") or "").strip(),
            "hashtags": parsed.get("hashtags") if isinstance(parsed.get("hashtags"), list) else [],
            "asset_checklist": parsed.get("asset_checklist") if isinstance(parsed.get("asset_checklist"), list) else [],
            "originality_check": parsed.get("originality_check") if isinstance(parsed.get("originality_check"), list) else [],
        }
        result["markdown"] = _build_rewrite_markdown(note, result)
        self._log("success", f"原创仿写框架生成完成（{label}）")
        return result

    def review_account(
        self,
        account: AccountConfig,
        notes: list[NoteRecord],
        ai_cfg: AIConfig,
        *,
        provider: str = "auto",
        model_override: str = "",
    ) -> dict[str, Any]:
        """汇总某对标账号近期已抓笔记，分析账号整体内容策略与起号套路。"""
        if not notes:
            raise ValueError(f"账号「{account.name}」暂时没有已抓取的笔记，请先抓取几篇笔记后再复盘。")

        provider_key, provider_cfg, _, notices = self._select_provider(
            ai_cfg, need_vision=False, requested=provider, model_override=model_override
        )
        label = PROVIDER_LABELS.get(provider_key, provider_key)

        sample = notes[:25]
        lines = []
        for idx, n in enumerate(sample, start=1):
            snippet = (n.desc or "").replace("\n", " ")[:140]
            lines.append(
                f"{idx}. [{n.publish_date or '近期'}][{'视频' if n.note_type == 'video' else '图文'}][{n.category}] "
                f"标题：{n.title or '无标题'} ｜ 赞:{n.liked_count} 藏:{n.collected_count} 评:{n.comment_count} ｜ 摘要：{snippet}"
            )

        system_prompt = (
            "你是一位资深小红书对标账号拆解专家。请根据提供的博主近期笔记样本，拆透这个账号的内容打法与爆款规律。\n"
            "要求客观务实、只基于样本数据，严格返回单个合法 JSON 对象：\n"
            "{\n"
            '  "positioning": "账号整体定位、核心卖点与变现/引流意图推测",\n'
            '  "content_pillars": [\n'
            '    {"name": "内容板块1", "detail": "大概占比与主要讲法"}\n'
            "  ],\n"
            '  "top_patterns": ["流量最好笔记的共同特征1", "特征2", "特征3"],\n'
            '  "hook_style": "高频标题套路、封面风格与选题节奏总结",\n'
            '  "actionable_plan": ["我们可以直接借鉴和切入的第1个动作", "第2个动作", "第3个动作"]\n'
            "}"
        )

        user_prompt = "\n".join([
            f"【对标账号名称】{account.name}",
            f"【账号备注/简介】{account.notes or account.auto_classify_hint or '无'}",
            f"【我的账号定位】{ai_cfg.creator_persona or 'AIGC 创作博主'}",
            f"【已抓取笔记样本（共 {len(sample)} 篇）】",
            *lines,
        ])

        self._log("info", f"正在调用 {label}（{provider_cfg.model}）分析对标账号「{account.name}」的整体内容思路…")
        raw_reply = self._chat_completion(
            provider_key,
            provider_cfg,
            [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            timeout_sec=ai_cfg.timeout_sec,
            temperature=0.5,
            max_tokens=2600,
        )

        parsed = _extract_json_block(raw_reply)
        if not parsed:
            parsed = {
                "positioning": raw_reply[:800],
                "content_pillars": [],
                "top_patterns": [],
                "hook_style": "",
                "actionable_plan": [],
            }

        result = {
            "account_id": account.id,
            "account_name": account.name,
            "sample_count": len(sample),
            "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "provider": provider_key,
            "provider_label": label,
            "model": provider_cfg.model,
            "notices": notices,
            "positioning": str(parsed.get("positioning") or "").strip(),
            "content_pillars": parsed.get("content_pillars") if isinstance(parsed.get("content_pillars"), list) else [],
            "top_patterns": parsed.get("top_patterns") if isinstance(parsed.get("top_patterns"), list) else [],
            "hook_style": str(parsed.get("hook_style") or "").strip(),
            "actionable_plan": parsed.get("actionable_plan") if isinstance(parsed.get("actionable_plan"), list) else [],
        }
        result["markdown"] = _build_account_review_markdown(account.name, result)
        self._log("success", f"已完成对标账号「{account.name}」整体思路复盘（{label}）")
        return result
