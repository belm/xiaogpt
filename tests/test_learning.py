"""Exercise the memory worker without real credentials, providers or a listener."""

import json
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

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
            (pinned, "不喝茶"),
            (None, "喜欢茶"),
            (987, "不存在"),
            (None, "习惯早起"),
        ]
        await self.worker.process()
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
        self.assertEqual(parse_changes(reply, ["我喜欢喝茶"]), [(None, "喜欢喝茶")])

    async def test_deleting_source_or_note_during_analysis_wins(self):
        self.memory.save_note("喜欢茶", "auto")
        note_id = self.memory.notes()[0]["id"]
        self.record()

        async def remove_note(*_):
            self.memory.update(
                {"revision": self.memory.revision, "action": "delete", "id": note_id},
                self.settings,
            )
            return [(None, "喜欢茶")]

        self.extract.side_effect = remove_note
        await self.worker.process()
        record_id = self.record()

        async def remove_question(*_):
            self.store.delete(record_id)
            return [(None, "喜欢茶")]

        self.extract.side_effect = remove_question
        await self.worker.process()
        self.assertEqual(self.extract.await_count, 2)
        self.assertEqual(self.memory.public()["pending"], 0)
        self.assertFalse(self.memory.notes())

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
        self.assertEqual(len(self.worker.pending()), 1)
        self.assertEqual(self.worker.pending()[0]["attempts"], 0)

    def test_capacity_recycles_only_automatic_notes(self):
        self.memory.save_note("固定称呼", "manual")
        for index in range(MAX_NOTES):
            self.memory.save_note(f"偏好 {index}", "auto")
        notes = [n["text"] for n in self.memory.notes()]
        self.assertEqual(len(notes), MAX_NOTES)
        self.assertNotIn("偏好 0", notes)
        self.assertIn("固定称呼", notes)
