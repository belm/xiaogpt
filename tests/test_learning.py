"""Exercise the memory worker without real credentials, providers or a listener."""

import json
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from xiaogpt.admin.analysis_log import LIMIT
from xiaogpt.admin.learning import BATCH, Learner, parse_changes
from xiaogpt.admin.memory import MAX_NOTES, endpoint
from xiaogpt.admin.store import Store
from xiaogpt.config import Config


class MemoryWorkerTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.path = Path(home.name) / "test.db"
        self.cfg = Config(api_base="https://one.example/v1", api_key="fake")
        self.settings = SimpleNamespace(
            memory_model=None, for_profile=lambda pid: self.cfg
        )
        self.open_store()
        self.memory.configure({"main": endpoint(self.cfg.api_base)}, 0, True)
        self.extract = AsyncMock(return_value=[])
        target = patch("xiaogpt.admin.learning.extract", self.extract)
        target.start()
        self.addCleanup(target.stop)

    def open_store(self):
        self.store = Store(self.path)
        self.addCleanup(self.store.db.close)
        self.memory = self.store.memory
        self.worker = Learner(self.store, self.settings)

    def record(self, question="我喜欢喝茶", *, age=1000, ok=True):
        with patch("time.time", return_value=time.time() - age):
            return self.store.record("web", self.cfg, question, "好", 5, ok, learn=True)

    async def test_batch_limits_no_work_on_idle_and_restart(self):
        self.record(age=2, ok=False)
        self.record(age=899)
        await self.worker.process()
        self.extract.assert_not_awaited()
        for _ in range(BATCH - 1):
            self.record(age=0)
        self.store.db.close()
        self.open_store()
        await self.worker.process()
        self.assertEqual(len(self.extract.await_args.args[-1]), BATCH)
        self.record(age=1801)
        self.record(age=1)
        await self.worker.process()
        self.assertEqual(len(self.extract.await_args.args[-1]), 2)
        self.record(age=901)
        await self.worker.process()
        self.store.db.close()
        self.open_store()
        await self.worker.process()
        self.assertEqual(self.extract.await_count, 3)
        self.assertEqual(self.memory.public()["pending"], 0)

    async def test_legacy_queue_and_destination_binding_survive_restart(self):
        self.record()
        self.store.db.execute("ALTER TABLE memory_queue DROP COLUMN destination")
        self.store.db.close()
        self.open_store()
        self.assertEqual(len(self.worker.pending()), 1)
        self.settings.memory_model = {"api_base": "https://analysis.example/v1"}
        self.memory.set_analyzer(self.settings.memory_model)
        self.assertFalse(self.worker.pending())
        self.record()
        self.store.db.close()
        self.open_store()
        self.assertEqual(len(self.worker.pending()), 1)
        self.store.db.close()
        self.settings.memory_model = None
        self.open_store()
        self.assertFalse(self.worker.pending())
        self.assertEqual(len(self.store.history()["items"]), 2)

    async def test_update_pins_duplicate_and_rejects_unsupported_changes(self):
        self.memory.save_note("喜欢茶", "manual")
        pinned = self.memory.notes()[0]["id"]
        self.record()
        self.extract.return_value = [
            (pinned, "不喝茶", "喝茶"),
            (None, "喜欢茶", "喝茶"),
            (987, "不存在", "喝茶"),
            (None, "习惯早起", "喝茶"),
        ]
        await self.worker.process()
        run = self.memory.analysis.summary()["items"][0]
        self.assertEqual((run["added"], run["updated"]), (1, 0))
        self.assertEqual(
            [r["text"] for r in self.memory.notes()], ["习惯早起", "喜欢茶"]
        )
        self.memory.local_answer("记住习惯早起", "voice")
        self.assertEqual(self.memory.notes()[0]["source"], "voice")
        data = {
            "changes": [
                {"id": False, "text": "错误编号", "quote": "我喜欢喝茶"},
                {"id": 0, "text": "喜欢咖啡", "quote": "助手自己说的"},
                {"id": 0, "text": "验证码123", "quote": "我喜欢喝茶"},
                {"id": 0, "text": "喜欢喝茶", "quote": "喜欢喝茶"},
            ]
        }
        reply = "```json\n" + json.dumps(data) + "\n```"
        self.assertEqual(
            parse_changes(reply, ["我喜欢喝茶"]), [(None, "喜欢喝茶", "喜欢喝茶")]
        )

    async def test_deleting_source_or_note_during_analysis_wins(self):
        self.memory.save_note("喜欢茶", "auto")
        note_id = self.memory.notes()[0]["id"]
        self.record()

        async def remove_note(*_):
            self.memory.update(
                {"revision": self.memory.revision, "action": "delete", "id": note_id},
                self.settings,
            )
            return [(None, "喜欢茶", "喝茶")]

        self.extract.side_effect = remove_note
        await self.worker.process()
        record_id = self.record()

        async def remove_question(*_):
            self.store.delete(record_id)
            return [(None, "喜欢茶", "喝茶")]

        self.extract.side_effect = remove_question
        await self.worker.process()
        self.assertEqual(self.extract.await_count, 2)
        self.assertEqual(self.memory.public()["pending"], 0)
        self.assertFalse(self.memory.notes())
        self.assertFalse(self.memory.analysis.summary()["items"])

    async def test_changed_endpoint_opt_out_and_expiry_cancel_work(self):
        self.record(age=32 * 86400)
        self.store.expire()
        self.assertFalse(self.worker.pending())
        self.record()
        self.memory.configure(self.memory.members, 5, False)
        self.assertFalse(self.worker.pending())
        self.memory.configure(self.memory.members, 5, True)
        self.record()
        self.memory.reconcile([{"id": "main", "base": "https://changed.example/v1"}])
        await self.worker.process()
        self.assertFalse(self.worker.pending())
        self.extract.assert_not_awaited()

    async def test_retry_never_processes_new_rows_as_failed_or_logs_content(self):
        self.record()
        self.extract.side_effect = ValueError("private response")
        await self.worker.process()
        self.record(age=1)
        await self.worker.process()
        self.extract.assert_awaited_once()
        for seconds in (65, 370):
            with patch("time.time", return_value=time.time() + seconds):
                await self.worker.process()
        self.assertEqual(self.extract.await_count, 3)
        self.assertNotIn("private", str(self.store.events()))
        runs = self.memory.analysis.summary()["items"]
        self.assertEqual([r["status"] for r in runs], ["failed", "retry", "retry"])
        self.assertEqual([r["attempt"] for r in runs], [3, 2, 1])
        self.assertEqual(runs[0]["reason"], "模型返回格式有误")
        self.assertIsNone(runs[0]["uncited"])
        self.assertIsNone(runs[0]["retry_at"])
        self.assertTrue(runs[1]["retry_at"])
        self.assertNotIn("private", str(runs))
        self.assertEqual(len(self.worker.pending()), 1)
        self.assertEqual(self.worker.pending()[0]["attempts"], 0)

    async def test_config_failure_does_not_expose_error_or_claim_a_response(self):
        self.record()
        with patch.object(
            self.settings, "for_profile", side_effect=ValueError("private")
        ):
            await self.worker.process()
        self.extract.assert_not_awaited()
        run = self.memory.analysis.summary()["items"][0]
        self.assertEqual(run["reason"], "模型配置或密钥不可用")
        self.assertNotIn("private", str(run) + str(self.store.events()))

    async def test_analysis_and_notebook_commit_together(self):
        self.record()
        self.extract.return_value = [(None, "喜欢喝茶", "喝茶")]
        with (
            patch.object(self.memory.analysis, "record", side_effect=RuntimeError),
            self.assertRaises(RuntimeError),
        ):
            await self.worker.process()
        self.assertFalse(self.memory.notes())
        self.assertEqual(len(self.worker.pending()), 1)
        self.assertEqual(self.memory.analysis.summary()["count"], 0)
        await self.worker.process()
        self.assertEqual(len(self.memory.notes()), 1)
        self.assertFalse(self.worker.pending())
        self.assertEqual(self.memory.analysis.summary()["items"][0]["added"], 1)

    async def test_analysis_log_tracks_only_committed_changes_and_matched_turns(self):
        self.memory.save_note("以前常喝茶", "auto")
        key = self.memory.notes()[0]["id"]
        self.memory.save_note("喜欢蓝色", "manual")
        self.record("已经戒茶了，我家养了猫")
        self.record("天气如何")
        self.record("喜欢蓝色")
        self.extract.return_value = [
            (key, "现在很少喝茶", "戒茶"),
            (key, "已经戒茶", "戒茶"),
            (None, "家里养猫", "养了猫"),
            (None, "喜欢蓝色", "喜欢蓝色"),
        ]
        await self.worker.process()
        self.store.db.close()
        self.open_store()
        log = self.memory.public()["analysis"]
        self.assertEqual(log["count"], 1)
        run = log["items"][0]
        self.assertEqual(run["status"], "done")
        self.assertEqual((run["turns"], run["existing"], run["uncited"]), (3, 2, 2))
        self.assertEqual((run["added"], run["updated"], run["evicted"]), (1, 1, 0))
        self.assertEqual(run["model"], self.cfg.model.split(":", 1)[1])
        self.assertGreaterEqual(run["elapsed"], 0)
        self.assertNotIn("喝茶", str(log) + str(self.store.events()))
        detail = self.memory.analysis.detail(run["id"])
        self.assertEqual([r["cited"] for r in detail["inputs"]], [1, 0, 0])
        self.assertEqual(
            detail["changes"],
            [
                {"kind": "added", "before_text": None, "after_text": "家里养猫"},
                {
                    "kind": "updated",
                    "before_text": "以前常喝茶",
                    "after_text": "已经戒茶",
                },
            ],
        )
        self.memory.save_note("手动纠正", "manual", key)
        self.assertNotIn("茶", str(self.memory.analysis.detail(run["id"])["changes"]))
        cat = next(n for n in self.memory.notes() if n["text"] == "家里养猫")
        self.memory.update(
            {"action": "delete", "id": cat["id"], "revision": self.memory.revision},
            self.settings,
        )
        self.assertNotIn("养猫", str(self.memory.analysis.detail(run["id"])["changes"]))

    async def test_no_change_logs_expiry_deletion_and_capacity(self):
        for _ in range(LIMIT + 1):
            self.record("临时提问")
            await self.worker.process()
        log = self.memory.analysis.summary()
        self.assertEqual(log["count"], LIMIT)
        self.assertEqual(len(self.memory.public()["analysis"]["items"]), 3)
        latest = log["items"][0]
        self.assertEqual(
            (latest["status"], latest["uncited"], latest["added"]), ("done", 1, 0)
        )
        self.assertFalse(self.memory.analysis.detail(latest["id"])["changes"])
        self.record(age=32 * 86400)
        self.record()
        await self.worker.process()
        self.store.expire()
        self.assertEqual(self.memory.analysis.summary()["count"], LIMIT - 1)
        self.record()
        removed = self.record()
        await self.worker.process()
        self.store.delete(removed)
        self.assertEqual(self.memory.analysis.summary()["count"], LIMIT - 1)
        self.record()
        await self.worker.process()
        self.memory.analysis.clear(latest["id"])
        self.assertEqual(self.memory.analysis.summary()["count"], 1)
        self.assertEqual(
            self.store.db.execute("SELECT count(*) FROM analysis_inputs").fetchone()[0],
            1,
        )
        self.assertFalse(self.store.db.execute("PRAGMA foreign_key_check").fetchall())

    async def test_analysis_log_includes_eviction_without_old_text(self):
        for n in range(MAX_NOTES):
            self.memory.save_note(f"旧偏好 {n}", "auto")
        self.record()
        self.extract.return_value = [(None, "喜欢喝茶", "喝茶")]
        await self.worker.process()
        log = self.memory.analysis
        latest = log.summary()["items"][0]
        self.assertEqual((latest["added"], latest["evicted"]), (1, 1))
        self.assertNotIn("旧偏好", str(log.detail(latest["id"])))

    def test_capacity_recycles_only_automatic_notes(self):
        self.memory.save_note("固定称呼", "manual")
        for index in range(MAX_NOTES):
            self.memory.save_note(f"偏好 {index}", "auto")
        notes = [n["text"] for n in self.memory.notes()]
        self.assertEqual(len(notes), MAX_NOTES)
        self.assertNotIn("偏好 0", notes)
        self.assertIn("固定称呼", notes)

    async def test_duplicate_adds_evidence_and_correction_reuses_id(self):
        self.memory.save_note("喜欢喝咖啡", "auto")
        key = self.memory.notes()[0]["id"]
        for question, note, saved in (
            ("我喜欢咖啡", "我喜欢咖啡。", "喜欢喝咖啡"),
            ("我已经戒咖啡了", "不喝咖啡", "不喝咖啡"),
        ):
            self.record(question)
            self.extract.return_value = [(None, note, question)]
            await self.worker.process()
            (item,) = self.memory.notes()
            self.assertEqual(
                (item["id"], item["text"], item["evidence"]), (key, saved, 1)
            )
        self.assertEqual(self.memory.analysis.summary()["items"][0]["updated"], 1)

    async def test_temporary_and_protected_conflicts_are_not_overwritten(self):
        self.memory.save_note("喜欢喝咖啡", "auto")
        self.memory.save_note("喜欢吃香菜", "manual")
        self.record("今天不喝咖啡")
        self.record("我以后不吃香菜了")
        self.extract.return_value = [
            (None, "不喝咖啡", "今天不喝咖啡"),
            (None, "不吃香菜", "我以后不吃香菜了"),
        ]
        await self.worker.process()
        self.assertEqual(len(self.memory.notes()), 2)
        latest = self.memory.analysis.summary()["items"][0]
        inputs = self.memory.analysis.detail(latest["id"])["inputs"]
        self.assertIn("依据不足", inputs[0]["decision"])
        self.assertIn("受保护", inputs[1]["decision"])
        self.assertFalse(latest["added"] or latest["updated"])

    async def test_decisions_are_allowlisted_and_follow_deletion(self):
        questions = ["天气好吗", "今天我要做什么", "上周看展"]
        ids = [self.record(q) for q in questions]
        self.extract.return_value = parse_changes(
            json.dumps(
                {
                    "changes": [
                        {
                            "id": 0,
                            "text": "去看展",
                            "quote": "看展",
                            "category": "plan",
                            "until": "2001-01-01",
                        }
                    ],
                    "skipped": [
                        {"turn": 1, "reason": "question"},
                        {"turn": 2, "reason": "untrusted response"},
                        {"turn": True, "reason": "sensitive"},
                        {"turn": 2, "reason": ["temporary"]},
                    ],
                }
            ),
            questions,
        )
        await self.worker.process()
        self.assertFalse(self.memory.notes())
        run = self.memory.analysis.summary()["items"][0]
        rows = self.memory.analysis.detail(run["id"])["inputs"]
        self.assertEqual(rows[0]["decision"], "模型判断 · 普通提问")
        self.assertIn("未提供", rows[1]["decision"])
        self.assertIn("过期", rows[2]["decision"])
        self.assertNotIn("untrusted response", "".join(self.store.db.iterdump()))
        self.store.delete(ids[2])
        self.assertFalse(self.memory.analysis.summary()["items"])

    async def test_alert_recovery(self):
        self.record()
        self.extract.side_effect = TimeoutError
        await self.worker.process()
        self.assertIn(("memory", "main"), self.store.health.active)
        self.extract.side_effect = None
        with patch("time.time", return_value=time.time() + 80):
            await self.worker.process()
        self.assertFalse(self.store.health.active)
