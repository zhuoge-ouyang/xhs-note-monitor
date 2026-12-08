"""核心模块自动化单元测试（含多对象切换、双模式定时、跨领域智能分类、Excel三表与安全服务）。"""

from __future__ import annotations

import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import urlopen

from openpyxl import load_workbook

from src.classifier import classify_note
from src.config_manager import ConfigManager, build_default_config
from src.crawler import parse_note_detail_payload
from src.local_server import LocalAssetServer
from src.models import AccountConfig, CrawlRunResult
from src.notifier import FeishuNotifier
from src.scheduler import compute_next_daily_timestamp
from src.storage import NoteStorage, sanitize_filename


class TestCoreWorkflow(unittest.TestCase):
    def test_default_config_contains_target_account(self) -> None:
        cfg = build_default_config()
        self.assertEqual(len(cfg.accounts), 1)
        acc = cfg.accounts[0]
        self.assertEqual(acc.user_id, "6b09331e000000000500c810")
        self.assertEqual(acc.red_id, "27008980824")
        self.assertEqual(cfg.window_hours, 24)
        self.assertTrue(cfg.auto_smart_classify)
        self.assertEqual(cfg.schedule_mode, "interval")
        self.assertFalse(cfg.feishu.enabled)

    def test_classifier_rules_and_cross_domain_smart_fallback(self) -> None:
        rules = build_default_config().categories
        # 1) 命中自定义规则
        r1 = classify_note("往期学员 4天学习作品集出炉🔥", "零基础4天成果", ["AI摄影"], "normal", rules)
        self.assertEqual(r1.category, "学员作品")
        self.assertEqual(r1.source, "rule")

        # 2) 新增美食/探店监控对象：不命中 AI 规则时，由全领域内容自适应智能分类自动归类
        r_food = classify_note(
            "杭州周末宝藏咖啡店探店，手冲和提拉米苏太绝了",
            "藏在老巷子里的独立甜品餐厅打卡",
            ["杭州探店"],
            "normal",
            rules,
            auto_smart=True,
            account_hint="杭州咖啡甜品探店博主",
        )
        self.assertEqual(r_food.category, "美食与探店")
        self.assertEqual(r_food.source, "smart_topic")

        # 3) 完全小众领域：通过有辨识度的话题标签自动归纳分类
        r_tag = classify_note(
            "今天刚到的新款机械表上手体验",
            "盘面纹理很细腻",
            ["机械腕表"],
            "normal",
            rules,
            auto_smart=True,
        )
        self.assertEqual(r_tag.category, "机械腕表")
        self.assertEqual(r_tag.source, "hashtag")

    def test_daily_times_scheduler_calculation(self) -> None:
        base = datetime(2026, 12, 8, 10, 30, 0)
        next_ts = compute_next_daily_timestamp(["09:00", "21:15"], now_dt=base)
        next_dt = datetime.fromtimestamp(next_ts)
        self.assertEqual(next_dt.strftime("%Y-%m-%d %H:%M"), "2026-12-08 21:15")

        late = datetime(2026, 12, 8, 22, 0, 0)
        next_day_ts = compute_next_daily_timestamp(["09:00", "21:15"], now_dt=late)
        next_day_dt = datetime.fromtimestamp(next_day_ts)
        self.assertEqual(next_day_dt.strftime("%Y-%m-%d %H:%M"), "2026-12-09 09:00")

    def test_multi_account_stats_and_excel_three_sheets(self) -> None:
        cfg = build_default_config()
        acc1 = cfg.accounts[0]
        acc2 = AccountConfig(
            id="acc_food_002",
            name="杭州吃货雷达",
            user_id="acc_food_002",
            profile_url="https://www.xiaohongshu.com/user/profile/acc_food_002",
            notes="杭州美食咖啡探店",
        )
        now_ms = int(datetime.now().timestamp() * 1000)

        rec1 = parse_note_detail_payload(
            raw={
                "note_card": {
                    "note_id": "note_test_001",
                    "title": "往期学员 4天学习作品集出炉🔥",
                    "desc": "不懂摄影也能做出商业大片 #学员作品[话题]#",
                    "type": "normal",
                    "time": now_ms,
                    "user": {"nickname": acc1.name},
                    "interact_info": {"liked_count": "12", "collected_count": "8"},
                    "image_list": [
                        {"info_list": [{"image_scene": "WB_DFT", "url": "https://sns-webpic-qc.xhscdn.com/hd1.jpg"}]}
                    ],
                }
            },
            account=acc1,
            note_url="https://www.xiaohongshu.com/explore/note_test_001",
            rules=cfg.categories,
            auto_smart_classify=True,
        )
        rec2 = parse_note_detail_payload(
            raw={
                "note_card": {
                    "note_id": "note_test_002",
                    "title": "杭州超绝咖啡甜品探店打卡",
                    "desc": "周末新发现的宝藏餐厅美食",
                    "type": "normal",
                    "time": now_ms - 60000,
                    "user": {"nickname": acc2.name},
                    "interact_info": {"liked_count": "55", "collected_count": "30"},
                    "image_list": [],
                }
            },
            account=acc2,
            note_url="https://www.xiaohongshu.com/explore/note_test_002",
            rules=cfg.categories,
            auto_smart_classify=True,
        )
        assert rec1 is not None and rec2 is not None
        self.assertEqual(rec1.category, "学员作品")
        self.assertEqual(rec2.category, "美食与探店")

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            storage = NoteStorage(
                output_dir=root / "output",
                index_file=root / "data" / "notes_index.json",
                excel_file=root / "output" / "笔记总台账.xlsx",
            )
            storage.save_note(rec1, download_media=False)
            storage.save_note(rec2, download_media=False)

            all_stats = storage.get_stats("ALL")
            self.assertEqual(all_stats["total_notes"], 2)
            self.assertEqual(all_stats["account_counts"][acc1.id], 1)
            self.assertEqual(all_stats["account_counts"][acc2.id], 1)

            acc2_stats = storage.get_stats(acc2.id)
            self.assertEqual(acc2_stats["total_notes"], 1)
            self.assertEqual(acc2_stats["category_counts"], {"美食与探店": 1})

            wb = load_workbook(root / "output" / "笔记总台账.xlsx")
            self.assertEqual(wb.sheetnames, ["全部笔记台账", "分类与日期统计", "按监控对象汇总"])
            self.assertEqual(wb["按监控对象汇总"].max_row, 3)

            notifier = FeishuNotifier(cfg.feishu)
            run_res = CrawlRunResult(
                success=True,
                started_at="2026-12-08 22:00:00",
                finished_at="2026-12-08 22:01:00",
                new_notes=[rec1, rec2],
            )
            dispatch_res = notifier.dispatch(notifier.build_new_notes_payload(run_res))
            self.assertFalse(dispatch_res["sent"])

    def test_local_asset_server_and_traversal_guard(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ui_dir = root / "ui"
            out_dir = root / "output"
            av_dir = root / "avatars"
            ui_dir.mkdir()
            out_dir.mkdir()
            av_dir.mkdir()
            (ui_dir / "index.html").write_text("<h1>OK</h1>", encoding="utf-8")
            (out_dir / "pic.txt").write_text("imgdata", encoding="utf-8")
            (av_dir / "u1.jpg").write_bytes(b"fakejpg")
            (root / "secret.txt").write_text("secret", encoding="utf-8")

            server = LocalAssetServer(ui_dir=ui_dir, output_dir=out_dir, avatars_dir=av_dir)
            base = server.start()
            try:
                with urlopen(f"{base}/") as r:
                    self.assertEqual(r.status, 200)
                with urlopen(f"{base}/media/pic.txt") as r:
                    self.assertEqual(r.read(), b"imgdata")
                with urlopen(f"{base}/avatar/u1.jpg") as r:
                    self.assertEqual(r.read(), b"fakejpg")
                with self.assertRaises(HTTPError) as ctx:
                    urlopen(f"{base}/media/../secret.txt")
                self.assertIn(ctx.exception.code, (403, 404))
                with self.assertRaises(HTTPError) as ctx2:
                    urlopen(f"{base}/avatar/../secret.txt")
                self.assertIn(ctx2.exception.code, (403, 404))
            finally:
                server.stop()

    def test_sanitize_and_config_roundtrip(self) -> None:
        self.assertEqual(sanitize_filename('a/b:c*d?"e<f>g|h'), "a b c d e f g h")
        with tempfile.TemporaryDirectory() as tmp:
            cm = ConfigManager(path=Path(tmp) / "config.json")
            cfg = cm.load()
            cfg.schedule_mode = "daily_times"
            cfg.daily_times = ["21:30", "08:30"]
            cm.save(cfg)
            reloaded = cm.load()
            self.assertEqual(reloaded.schedule_mode, "daily_times")
            self.assertEqual(reloaded.daily_times, ["08:30", "21:30"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
