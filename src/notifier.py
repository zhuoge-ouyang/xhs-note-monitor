"""消息提醒扩展层：预留飞书机器人提醒接口（当前默认关闭，不执行外部推送）。"""

from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import datetime
from typing import Any

from .models import CrawlRunResult, FeishuConfig


class BaseNotifier(ABC):
    """通知渠道统一抽象，后续可扩展飞书、企微、钉钉或邮件。"""

    @abstractmethod
    def build_new_notes_payload(self, result: CrawlRunResult) -> dict[str, Any]:
        """构造新笔记摘要通知结构。"""

    @abstractmethod
    def build_login_expired_payload(self, account_names: list[str]) -> dict[str, Any]:
        """构造登录态过期提醒结构。"""

    @abstractmethod
    def dispatch(self, payload: dict[str, Any]) -> dict[str, Any]:
        """执行发送（预留阶段仅记录状态而不对外请求）。"""


class FeishuNotifier(BaseNotifier):
    """飞书机器人通知预留实现。

    说明：
    - 当前按用户需求暂不启用真实推送，仅完成标准飞书交互卡片数据结构组装与配置挂载。
    - 后续启用时，只需在设置中填入飞书自定义机器人 Webhook（及可选签名密钥），
      并启用发送实现即可无缝上线。
    """

    def __init__(self, config: FeishuConfig) -> None:
        self.config = config

    def build_new_notes_payload(self, result: CrawlRunResult) -> dict[str, Any]:
        """生成标准飞书 Interactive Card 报文结构（便于未来直接 POST 到 Webhook）。"""
        elements: list[dict[str, Any]] = [
            {
                "tag": "div",
                "text": {
                    "tag": "lark_md",
                    "content": (
                        f"**采集时间**：{result.finished_at}\n"
                        f"**新增笔记**：{len(result.new_notes)} 篇 ｜ "
                        f"**下载图片**：{result.images_downloaded} 张"
                    ),
                },
            },
            {"tag": "hr"},
        ]

        for idx, note in enumerate(result.new_notes[:10], start=1):
            title = note.title or "无标题笔记"
            line = (
                f"**{idx}. [{note.category}] {title}**\n"
                f"发布：{note.publish_time} ｜ 图片：{len(note.local_images)} 张"
            )
            if note.note_url:
                line += f" ｜ [查看原文]({note.note_url})"
            elements.append({"tag": "div", "text": {"tag": "lark_md", "content": line}})

        return {
            "msg_type": "interactive",
            "card": {
                "header": {
                    "template": "blue",
                    "title": {"tag": "plain_text", "content": "小红书动态监控 · 发现新笔记"},
                },
                "elements": elements,
            },
        }

    def build_login_expired_payload(self, account_names: list[str]) -> dict[str, Any]:
        targets = "、".join(account_names) if account_names else "目标账号"
        return {
            "msg_type": "interactive",
            "card": {
                "header": {
                    "template": "orange",
                    "title": {"tag": "plain_text", "content": "小红书登录态已过期，请重新扫码"},
                },
                "elements": [
                    {
                        "tag": "div",
                        "text": {
                            "tag": "lark_md",
                            "content": (
                                f"**检测时间**：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n"
                                f"**受影响监控**：{targets}\n"
                                "请在桌面工具中点击「登录小红书」重新扫码续期。"
                            ),
                        },
                    }
                ],
            },
        }

    def dispatch(self, payload: dict[str, Any]) -> dict[str, Any]:
        """预留分发口：当前版本仅返回预留状态，不做实际外发。"""
        if not self.config.enabled:
            return {
                "sent": False,
                "status": "disabled",
                "message": "飞书提醒接口已预留（当前处于关闭状态）。",
                "preview": payload,
            }
        if not self.config.webhook_url:
            return {
                "sent": False,
                "status": "unconfigured",
                "message": "尚未填写飞书 Webhook 地址，暂未推送。",
                "preview": payload,
            }
        # 当前按需求暂不做真实推送，保留标准返回契约供后续一键开启
        return {
            "sent": False,
            "status": "stub_ready",
            "message": "飞书推送通道已预留并完成报文封装，待后续开启正式发送。",
            "preview": payload,
        }
