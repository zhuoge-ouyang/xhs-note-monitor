"""核心模块自动化单元测试（含多对象切换、双模式定时、跨领域智能分类、Excel三表与安全服务）。"""

from __future__ import annotations

import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from openpyxl import load_workbook

from src.classifier import classify_note
from src.config_manager import ConfigManager, build_default_config
from src.crawler import extract_video_candidates, parse_note_detail_payload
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

    def test_obfuscated_video_stream_and_1080p_selection(self) -> None:
        cfg = build_default_config()
        acc = cfg.accounts[0]
        now_ms = int(datetime.now().timestamp() * 1000)
        # 模拟小红书将 stream 键名动态混淆为 EF4 / EF5，且同组含 720p 与 1080p
        raw_payload = {
            "note_card": {
                "note_id": "vid_obf_001",
                "title": "AI审美积累｜高级感网站设计",
                "desc": "分享高级感模板 #ai[话题]#",
                "type": "video",
                "time": now_ms,
                "user": {"nickname": "超级小恒"},
                "image_list": [{"url_default": "http://sns-webpic-qc.xhscdn.com/cover.webp"}],
                "video": {
                    "media": {
                        "stream": {
                            "EF4": [
                                {
                                    "videoCodec": "h264",
                                    "width": 720,
                                    "height": 1280,
                                    "avgBitrate": 1500000,
                                    "masterUrl": "http://sns-video-v4.xhscdn.com/stream/720p.mp4",
                                    "backupUrls": ["http://sns-video-v4.xhscdn.com/stream/720p_bak.mp4"],
                                },
                                {
                                    "videoCodec": "h264",
                                    "width": 1080,
                                    "height": 1920,
                                    "avgBitrate": 3200000,
                                    "masterUrl": "http://sns-video-v4.xhscdn.com/stream/1080p.mp4",
                                    "backupUrls": ["http://sns-video-v4.xhscdn.com/stream/1080p_bak.mp4"],
                                },
                            ],
                            "EF5": [
                                {
                                    "videoCodec": "h265",
                                    "width": 1080,
                                    "height": 1920,
                                    "avgBitrate": 2400000,
                                    "masterUrl": "http://sns-video-v4.xhscdn.com/stream/1080p_h265.mp4",
                                }
                            ],
                        }
                    }
                },
            }
        }
        rec = parse_note_detail_payload(
            raw=raw_payload,
            account=acc,
            note_url="https://www.xiaohongshu.com/explore/vid_obf_001",
            rules=cfg.categories,
            auto_smart_classify=True,
        )
        assert rec is not None
        self.assertEqual(rec.note_type, "video")
        # 优先选择 H.264 1080p 主链并转 HTTPS
        self.assertEqual(rec.video_url, "https://sns-video-v4.xhscdn.com/stream/1080p.mp4")
        self.assertIn("https://sns-video-v4.xhscdn.com/stream/1080p_bak.mp4", rec.video_backup_urls)
        self.assertIn("https://sns-video-v4.xhscdn.com/stream/720p.mp4", rec.video_backup_urls)

        # 验证 mediaV2 为 JSON 字符串时的兼容解析与实播流兜底合并
        media_v2_json = json.dumps(
            {
                "stream": {
                    "ZZ9": [
                        {
                            "video_codec": "h264",
                            "width": 1080,
                            "height": 1920,
                            "master_url": "http://sns-video-v4.xhscdn.com/stream/v2_1080.mp4",
                        }
                    ]
                }
            }
        )
        cands = extract_video_candidates(
            {"mediaV2": media_v2_json},
            extra_urls=["https://sns-video-v4.xhscdn.com/stream/fallback_live.mp4"],
        )
        self.assertEqual(cands[0], "https://sns-video-v4.xhscdn.com/stream/v2_1080.mp4")
        self.assertEqual(cands[1], "https://sns-video-v4.xhscdn.com/stream/fallback_live.mp4")

    def test_video_range_streaming_and_fallback_attach(self) -> None:
        from http.server import BaseHTTPRequestHandler, HTTPServer
        import threading

        fake_mp4 = b"\x00\x00\x00\x18ftypmp42" + b"0123456789ABCDEF" * 64

        class MockCDNHandler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: object) -> None:
                return

            def do_GET(self) -> None:
                if self.path == "/primary.mp4":
                    self.send_response(403)
                    self.end_headers()
                    return
                if self.path == "/backup.mp4":
                    self.send_response(200)
                    self.send_header("Content-Type", "video/mp4")
                    self.send_header("Content-Length", str(len(fake_mp4)))
                    self.end_headers()
                    self.wfile.write(fake_mp4)
                    return
                self.send_response(404)
                self.end_headers()

        cdn = HTTPServer(("127.0.0.1", 0), MockCDNHandler)
        cdn_port = cdn.server_address[1]
        cdn_thread = threading.Thread(target=cdn.serve_forever, daemon=True)
        cdn_thread.start()

        cfg = build_default_config()
        acc = cfg.accounts[0]
        now_ms = int(datetime.now().timestamp() * 1000)

        try:
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                ui_dir = root / "ui"
                out_dir = root / "output"
                av_dir = root / "avatars"
                ui_dir.mkdir()
                out_dir.mkdir()
                av_dir.mkdir()

                storage = NoteStorage(
                    output_dir=out_dir,
                    index_file=root / "data" / "notes_index.json",
                    excel_file=out_dir / "笔记总台账.xlsx",
                )
                rec = parse_note_detail_payload(
                    raw={
                        "note_card": {
                            "note_id": "vid_repair_001",
                            "title": "缺失视频补全测试",
                            "desc": "先无视频存档，后补下",
                            "type": "video",
                            "time": now_ms,
                            "user": {"nickname": acc.name},
                            "image_list": [],
                        }
                    },
                    account=acc,
                    note_url="https://www.xiaohongshu.com/explore/vid_repair_001",
                    rules=cfg.categories,
                )
                assert rec is not None
                storage.save_note(rec, download_media=False)
                self.assertEqual(storage.get_stats("ALL")["missing_videos"], 1)
                self.assertEqual(len(storage.list_missing_video_notes()), 1)

                # 主链 403 -> 自动切换备用链成功并原地补全
                updated, ok = storage.attach_video_to_note(
                    "vid_repair_001",
                    [f"http://127.0.0.1:{cdn_port}/primary.mp4", f"http://127.0.0.1:{cdn_port}/backup.mp4"],
                )
                self.assertTrue(ok)
                assert updated is not None
                self.assertTrue(updated.local_video.endswith("video.mp4"))
                self.assertEqual(storage.get_stats("ALL")["total_videos"], 1)
                self.assertEqual(storage.get_stats("ALL")["missing_videos"], 0)
                md_text = (out_dir / updated.folder_rel_path / "笔记内容.md").read_text(encoding="utf-8")
                self.assertIn("video.mp4", md_text)

                # 验证 LocalAssetServer 对 video.mp4 的 HTTP Range (206) 与 416 支持
                server = LocalAssetServer(ui_dir=ui_dir, output_dir=out_dir, avatars_dir=av_dir)
                base = server.start()
                try:
                    media_url = f"{base}/media/" + "/".join(updated.local_video.split("/"))
                    from urllib.parse import quote
                    safe_media_url = f"{base}/media/" + "/".join(quote(seg) for seg in updated.local_video.split("/"))
                    req_partial = Request(safe_media_url, headers={"Range": "bytes=0-15"})
                    with urlopen(req_partial) as r:
                        self.assertEqual(r.status, 206)
                        self.assertEqual(r.headers.get("Accept-Ranges"), "bytes")
                        self.assertEqual(r.headers.get("Content-Type"), "video/mp4")
                        self.assertEqual(r.headers.get("Content-Range"), f"bytes 0-15/{len(fake_mp4)}")
                        self.assertEqual(r.read(), fake_mp4[:16])

                    req_suffix = Request(safe_media_url, headers={"Range": "bytes=-8"})
                    with urlopen(req_suffix) as r2:
                        self.assertEqual(r2.status, 206)
                        self.assertEqual(r2.read(), fake_mp4[-8:])

                    req_bad = Request(safe_media_url, headers={"Range": f"bytes={len(fake_mp4) + 10}-"})
                    with self.assertRaises(HTTPError) as ctx:
                        urlopen(req_bad)
                    self.assertEqual(ctx.exception.code, 416)
                finally:
                    server.stop()
        finally:
            cdn.shutdown()
            cdn.server_close()

    def test_aigc_studio_models_storage_and_ai_routing(self) -> None:
        from src.ai_service import AIContentService, _extract_json_block
        from src.crawler import extract_note_url_info
        from src.models import AIConfig, AIProviderConfig
        from src.paths import ASSETS_DIR
        from src.storage import AIWorkspaceStorage, parse_count_value

        # 1) 热度解析与单篇链接提取
        self.assertEqual(parse_count_value("1.2万"), 12000)
        self.assertEqual(parse_count_value("3.5k"), 3500)
        self.assertEqual(parse_count_value("128"), 128)

        u1, nid1, tok1 = extract_note_url_info(
            "【AI换背景光影实测】复制打开小红书 https://www.xiaohongshu.com/explore/67a1b2c3d4e5f6a7b8c9d0e1?xsec_token=ABC_123&xsec_source=pc"
        )
        self.assertEqual(nid1, "67a1b2c3d4e5f6a7b8c9d0e1")
        self.assertEqual(tok1, "ABC_123")
        self.assertTrue(u1.startswith("https://www.xiaohongshu.com/explore/"))

        u2, nid2, _ = extract_note_url_info("快看这条爆款 http://xhslink.com/a/xyz123！")
        self.assertEqual(u2, "http://xhslink.com/a/xyz123")
        self.assertEqual(nid2, "")

        # 2) AI 协同路由（混合协同 / 全流程 ChatGPT + 自定义模型 / DeepSeek 可选多模态开关 / 零冗余提示）
        svc = AIContentService()
        cfg_both = AIConfig(
            deepseek=AIProviderConfig(
                api_key="ds-test",
                base_url="https://api.deepseek.com/v1",
                model="deepseek-chat",
                supports_vision=False,
            ),
            openai=AIProviderConfig(
                api_key="oa-test",
                base_url="https://api.openai.com/v1",
                model="gpt-6.3",
                supports_vision=True,
            ),
        )
        pk_text, cfg_t, vis_text, notices_t = svc._select_provider(cfg_both, need_vision=False, requested="auto")
        self.assertEqual(pk_text, "deepseek")
        self.assertEqual(cfg_t.model, "deepseek-chat")
        self.assertFalse(vis_text)
        self.assertEqual(notices_t, [])

        pk_vis, cfg_v, vis_ok, notices_v = svc._select_provider(cfg_both, need_vision=True, requested="auto")
        self.assertEqual(pk_vis, "openai")
        self.assertEqual(cfg_v.model, "gpt-6.3")
        self.assertTrue(vis_ok)
        self.assertEqual(notices_v, [])

        # 全流程 ChatGPT + 临时覆盖任意新模型名
        cfg_oa_all = AIConfig(
            openai=AIProviderConfig(api_key="oa-test", model="gpt-6.3", supports_vision=True),
            text_provider="openai",
            vision_provider="openai",
        )
        pk_all, cfg_all, vis_all, notices_all = svc._select_provider(
            cfg_oa_all, need_vision=False, requested="auto", model_override="gpt-6.3-pro"
        )
        self.assertEqual(pk_all, "openai")
        self.assertEqual(cfg_all.model, "gpt-6.3-pro")
        self.assertFalse(vis_all)
        self.assertEqual(notices_all, [])

        # 单配 DeepSeek 默认纯文不产生冗余提示；开启 supports_vision 后放行识图
        cfg_ds_only = AIConfig(
            deepseek=AIProviderConfig(api_key="ds-test", model="deepseek-chat", supports_vision=False),
            openai=AIProviderConfig(api_key=""),
        )
        pk_fb, _, vis_fb, notices_fb = svc._select_provider(cfg_ds_only, need_vision=True, requested="deepseek")
        self.assertEqual(pk_fb, "deepseek")
        self.assertFalse(vis_fb)
        self.assertEqual(notices_fb, [])

        cfg_ds_vis = AIConfig(
            deepseek=AIProviderConfig(api_key="ds-test", model="deepseek-vl2", supports_vision=True),
            openai=AIProviderConfig(api_key=""),
        )
        pk_dv, cfg_dv, vis_dv, notices_dv = svc._select_provider(cfg_ds_vis, need_vision=True, requested="deepseek")
        self.assertEqual(pk_dv, "deepseek")
        self.assertEqual(cfg_dv.model, "deepseek-vl2")
        self.assertTrue(vis_dv)
        self.assertEqual(notices_dv, [])

        # 3) JSON 代码块提取容错
        parsed = _extract_json_block('说明文字\n```json\n{"one_liner": "测试拆解", "angles": []}\n```')
        self.assertIsNotNone(parsed)
        assert parsed is not None
        self.assertEqual(parsed["one_liner"], "测试拆解")

        # 4) 手动导入笔记、星标/排序、AI 拆解/仿写持久化与静态图标路由
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            out_dir = root / "output"
            ui_dir = root / "ui"
            av_dir = root / "avatars"
            ui_dir.mkdir()
            av_dir.mkdir()
            (ui_dir / "index.html").write_text("<html></html>", encoding="utf-8")

            storage = NoteStorage(
                output_dir=out_dir,
                index_file=root / "notes_index.json",
                excel_file=out_dir / "台账.xlsx",
            )
            fake_png_b64 = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+ip1sAAAAASUVORK5CYII="
            n_low = storage.save_manual_note(
                title="低赞测试",
                desc="普通文案",
                liked_count="25",
                collected_count="10",
                images_data_urls=[fake_png_b64],
            )
            n_high = storage.save_manual_note(
                title="爆款AI换背景",
                desc="超详细补光与接触阴影实测",
                liked_count="1.5万",
                collected_count="6800",
                manual_transcript="大家好今天实测 AI 换背景",
            )
            self.assertEqual(len(n_low.local_images), 1)
            storage.update_note_meta(n_high.note_id, is_starred=True, is_read=True)

            by_liked = storage.list_notes(sort_by="liked")
            self.assertEqual(by_liked[0].note_id, n_high.note_id)
            starred = storage.list_notes(starred_only=True)
            self.assertEqual([x.note_id for x in starred], [n_high.note_id])

            ws_store = AIWorkspaceStorage(
                workspace_file=root / "ai_workspace.json",
                exports_dir=out_dir / "AI拆解与仿写",
            )
            ws_store.save_deconstruction(n_high.note_id, {"one_liner": "教换背景补光", "provider_label": "ChatGPT", "markdown": "# 拆解"})
            ws_store.append_rewrite(n_high.note_id, {"angle_title": "女装实测", "markdown": "# 仿写"})
            ws_store.save_account_review("acc_1", {"account_name": "测试号", "positioning": "AIGC干货"})

            reloaded = AIWorkspaceStorage(workspace_file=root / "ai_workspace.json", exports_dir=out_dir / "AI拆解与仿写")
            self.assertEqual(reloaded.get_note_workspace(n_high.note_id)["deconstruction"]["one_liner"], "教换背景补光")
            self.assertEqual(len(reloaded.get_note_workspace(n_high.note_id)["rewrites"]), 1)
            self.assertEqual(reloaded.get_account_review("acc_1")["positioning"], "AIGC干货")
            exported = reloaded.export_markdown("女装实测", "# 仿写正文", prefix="原创仿写")
            self.assertTrue(exported.is_file())

            server = LocalAssetServer(ui_dir=ui_dir, output_dir=out_dir, avatars_dir=av_dir, assets_dir=ASSETS_DIR)
            base = server.start()
            try:
                with urlopen(f"{base}/assets/app.png") as r_png:
                    self.assertEqual(r_png.status, 200)
                    self.assertEqual(r_png.headers.get("Content-Type"), "image/png")
                    self.assertGreater(len(r_png.read()), 1000)
            finally:
                server.stop()


if __name__ == "__main__":
    unittest.main(verbosity=2)
