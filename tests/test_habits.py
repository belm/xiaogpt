"""Exercise local recall, opt-outs, provenance, and calendar boundaries offline."""

import json
import sqlite3
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import httpx2

from xiaogpt.admin import habits
from xiaogpt.admin.learning import Learner, parse_changes
from xiaogpt.admin.memory import endpoint
from xiaogpt.admin.settings import Invalid
from xiaogpt.admin.store import Store
from xiaogpt.config import Config


class HabitTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.now = datetime(2026, 1, 5, 8)
        self.enterContext(patch("time.time", side_effect=lambda: self.now.timestamp()))
        self.enterContext(patch("xiaogpt.admin.learning.QUIET", 0))
        self.settings = SimpleNamespace(
            memory_model=None, for_profile=lambda _: self.cfg
        )
        self.cfg = Config(api_base="https://sample.example/v1", api_key="fake")
        self.store = Store(":memory:")
        self.addCleanup(self.store.db.close)
        self.mem = self.store.memory
        self.mem.configure({"main": endpoint(self.cfg.api_base)}, 5, True)
        self.worker = Learner(self.store, self.settings)
        self.mock = self.enterContext(
            patch("xiaogpt.admin.learning.extract", new_callable=AsyncMock)
        )
        self.mock.return_value = []

    def record(self, text, learn=True):
        return self.store.record(
            "voice", self.cfg, text, "模型回答", 1, True, learn=learn
        )

    async def submit(self, text):
        key = self.record(text)
        await self.worker.process()
        return key

    def edit(self, action="save", **data):
        return self.mem.update(
            {"revision": self.mem.revision, "action": action, **data}, self.settings
        )

    async def test_promote_only_across_days_without_extra_provider_call(self):
        await self.submit("明天会下雨吗")
        await self.submit("今天温度多少")
        self.assertFalse(self.mem.public()["habits"])
        self.now += timedelta(days=1)
        await self.submit("今天穿什么")
        self.assertEqual(
            self.mem.public()["habits"], [{"topic": "天气和穿衣", "days": 2}]
        )
        self.assertFalse(self.mem.notes())
        self.now += timedelta(days=1)
        await self.submit("今天的天气怎么样")
        self.now += timedelta(hours=18)
        await self.worker.process()
        self.assertFalse(self.mem.notes())
        self.now += timedelta(hours=2)
        await self.worker.process()
        await self.worker.process()
        self.assertEqual(self.mock.await_count, 4)
        (item,) = self.mem.notes()
        self.assertIn("早晨", item["text"])
        self.assertEqual(
            (item["category"], item["days"], item["evidence"]), ("habit", 3, 3)
        )
        self.assertEqual(item["confidence"], "repeated")
        self.assertFalse(self.mem.public()["habits"])
        sources = self.edit("evidence", id=item["id"])
        self.assertIn("今天穿什么", str(sources))
        self.assertNotIn("模型回答", str(sources))
        log = self.mem.analysis.summary()
        latest = log["items"][0]
        self.assertEqual(
            (latest["kind"], latest["added"], latest["uncited"]), ("habit", 1, 0)
        )
        self.assertEqual((log["stats"]["habits"], log["stats"]["attempts"]), (1, 4))
        self.now += timedelta(days=46)
        await self.worker.process()
        self.assertFalse(self.mem.notes())
        self.assertFalse(self.mem.public()["habits"])
        self.assertNotIn("早晨", str(self.mem.analysis.detail(latest["id"])["changes"]))

    async def test_candidates_obey_deletion_expiry_and_opt_out(self):
        self.record("明天天气呢", learn=False)
        self.record("天气如何，别记住这条")
        await self.worker.process()
        self.mock.assert_not_awaited()
        key = await self.submit("会下雨吗")
        self.now += timedelta(days=1)
        await self.submit("气温多少")
        self.assertTrue(self.mem.public()["habits"])
        self.store.delete(key)
        self.assertFalse(self.mem.public()["habits"])
        self.now += timedelta(days=1)
        await self.submit("会下雪吗")
        self.assertTrue(self.mem.public()["habits"])
        self.edit("dismiss_habit", topic="天气和穿衣")
        self.assertFalse(self.mem.public()["habits"])
        for action in ("cancel", "drop", "switch", "expire"):
            self.mem.set_analyzer(None)
            self.mem.configure({"main": endpoint(self.cfg.api_base)}, 5, True)
            await self.submit("天气如何")
            self.now += timedelta(days=1)
            await self.submit("天气怎样")
            self.assertTrue(self.mem.public()["habits"])
            if action == "cancel":
                self.mem.configure(self.mem.members, 5, False)
            elif action == "drop":
                self.mem.configure({}, 5, True)
            elif action == "switch":
                self.mem.set_analyzer({"api_base": "https://new.example"})
            else:
                self.now += timedelta(days=31)
                self.store.expire()
                self.assertFalse(
                    self.store.db.execute("SELECT 1 FROM habit_hits").fetchone()
                )
            self.assertFalse(self.mem.public()["habits"])
            self.assertFalse(self.mem.notes())
        self.assertFalse(self.store.db.execute("PRAGMA foreign_key_check").fetchall())

    async def test_manual_override_and_forgotten_habit_cannot_be_recreated(self):
        self.edit(text="讲故事要简洁", category="style")
        for _ in range(3):
            await self.submit("讲个故事")
            await self.submit("今日温度多少")
            self.now += timedelta(days=1)
        await self.worker.process()
        weather, manual = self.mem.notes()
        self.assertEqual(manual["confidence"], "explicit")
        self.assertIn("天气", weather["text"])
        self.mem.delete_note(weather["id"])
        self.now += timedelta(days=1)
        await self.worker.process()
        self.assertEqual(self.mem.notes(), [manual])
        self.assertFalse(self.mem.public()["habits"])
        self.mem.delete_note(manual["id"])
        self.assertFalse(self.mem.public()["habits"])
        self.now += timedelta(days=1)
        await self.worker.process()
        self.assertFalse(self.mem.notes())

    async def test_privacy_during_analysis_aborts_result(self):
        async def enable(*_):
            self.store.privacy.set(True)
            return [(None, "喜欢运动", "跑步")]

        self.mock.side_effect = enable
        await self.submit("我喜欢跑步")
        self.assertFalse(self.mem.notes())
        self.assertEqual(self.mem.analysis.summary()["count"], 0)
        self.assertIsNone(self.record("我喜欢跑步"))
        await self.worker.process()
        self.assertEqual(self.mock.await_count, 1)
        self.assertEqual(self.mem.public()["pending"], 1)
        self.assertFalse(self.store.db.execute("SELECT 1 FROM habit_hits").fetchone())

    async def test_classification_expiry_repeated_evidence_and_manual_protection(self):
        def proposal(key, category, text, quote):
            result = {
                "changes": [dict(id=key, category=category, text=text, quote=quote)]
            }
            self.mock.return_value = parse_changes(json.dumps(result), [quote])

        proposal(0, "preference", "喜欢绿色", "爱绿色")
        first = await self.submit("我爱绿色")
        (item,) = self.mem.notes()
        self.assertEqual(item["confidence"], "single")
        self.now += timedelta(days=1)
        proposal(item["id"], "preference", "喜欢绿色", "爱绿色")
        await self.submit("我爱绿色")
        (confirmed,) = self.mem.notes()
        self.assertEqual((confirmed["days"], confirmed["confidence"]), (2, "repeated"))
        self.store.delete(first)
        self.assertEqual(self.mem.notes()[0]["days"], 1)
        self.edit(id=item["id"], text="喜欢蓝色", category="preference")
        self.assertFalse(self.edit("evidence", id=item["id"])["items"])
        with self.assertRaises(Invalid):
            self.mem.save_note("喜欢其他颜色", "auto", item["id"])
        proposal(0, "plan", "一月七日出游", "明天准备出游")
        await self.submit("明天准备出游")
        plan = self.mem.notes()[0]
        self.assertEqual(plan["category"], "plan")
        self.assertEqual(datetime.fromtimestamp(plan["expires"]), datetime(2026, 1, 8))
        self.assertIn("出游", str(self.mem.messages(self.cfg, "voice", "明天的日程")))
        self.now = datetime(2026, 1, 8)
        self.assertNotIn(
            "出游", str(self.mem.messages(self.cfg, "voice", "今天的日程"))
        )
        self.assertEqual(len(self.mem.notes()), 1)

    def test_manual_fields_and_bounded_query_retrieval(self):
        with self.assertRaises(Invalid):
            self.edit(text="限时", lifetime="365")
        with self.assertRaises(Invalid):
            self.edit(text="分类", category=[])
        with self.assertRaises(Invalid):
            self.edit("evidence", id=True)
        self.edit(text="明天去看展", lifetime="1")
        (note,) = self.mem.notes()
        self.assertEqual(note["category"], "plan")
        self.now += timedelta(hours=3)
        self.edit(id=note["id"], text="明天去看画展", lifetime="keep")
        self.assertEqual(self.mem.notes()[0]["expires"], note["expires"])
        self.now += timedelta(hours=21)
        self.assertFalse(self.mem.notes())
        self.mem.save_note("回答要简洁", "auto")
        self.mem.save_note("喜欢清淡的口味", "auto")
        self.mem.save_note("养了一只小猫", "auto")
        for i in range(20):
            self.mem.save_note(f"书名第{i}册", "auto")
        messages = self.mem.messages(self.cfg, "web", "推荐一份晚餐")
        self.assertIn("简洁", str(messages))
        self.assertIn("清淡", str(messages))
        self.assertNotIn("小猫", str(messages))
        self.assertNotIn("书名", str(messages))
        self.assertNotIn("清淡", str(messages[0]))
        self.mem.append("voice", self.cfg, "今天晚饭吃什么", "喝粥", None)
        self.assertIn("清淡", str(self.mem.messages(self.cfg, "voice", "还有呢")))
        self.assertNotIn("清淡", str(self.mem.messages(self.cfg, "web", "还有呢")))
        results = habits.recall(self.mem.notes(), "书名", [])
        self.assertEqual(len(results), habits.RECALL_COUNT)
        self.assertLessEqual(sum(map(len, results)), habits.RECALL_CHARS)


class MemorySchemaTests(unittest.IsolatedAsyncioTestCase):
    def test_migrate_preserves_original_memory_and_run(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "store.sqlite"
            db = sqlite3.connect(path)
            db.executescript("""
                CREATE TABLE shared_notes (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, text TEXT NOT NULL UNIQUE,
                    source TEXT NOT NULL, updated REAL NOT NULL);
                INSERT INTO shared_notes VALUES (2,'喜欢清淡','manual',123);
                CREATE TABLE analysis_runs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    created REAL NOT NULL, elapsed INTEGER NOT NULL, model TEXT NOT NULL,
                    attempt INTEGER NOT NULL, existing INTEGER NOT NULL,
                    status TEXT NOT NULL, reason TEXT NOT NULL, retry_at REAL);
                INSERT INTO analysis_runs VALUES (3,123,150,'test',1,1,'done','',NULL);
            """)
            db.close()
            for _ in range(2):
                store = Store(path)
                try:
                    (item,) = store.memory.notes()
                    self.assertEqual(
                        (item["id"], item["category"], item["text"]),
                        (2, "preference", "喜欢清淡"),
                    )
                    self.assertIsNone(item["expires"])
                    log = store.memory.analysis.summary()
                    self.assertEqual(log["stats"]["done"], 1)
                    self.assertEqual(log["stats"]["reported"], 0)
                    self.assertIsNone(log["stats"]["input_tokens"])
                finally:
                    store.db.close()

    async def test_provider_usage_including_invalid_reply_without_raw_body(self):
        store = Store(":memory:")
        self.addCleanup(store.db.close)
        cfg = Config(
            api_base="https://analysis.example/v1", api_key="fake", api_format="chat"
        )
        store.memory.configure({"main": endpoint(cfg.api_base)}, 5, True)
        worker = Learner(
            store, SimpleNamespace(memory_model=None, for_profile=lambda _: cfg)
        )
        messages = iter(['{"changes":[]}', "private reply"])

        async def reply(_, request):
            body = json.loads(request.content)
            data = json.loads(body["messages"][-1]["content"])
            self.assertEqual(len(data["dates"]), 1)
            return httpx2.Response(
                200,
                json={
                    "choices": [
                        {"message": {"role": "assistant", "content": next(messages)}}
                    ],
                    "usage": {"prompt_tokens": 22, "completion_tokens": 9},
                },
            )

        with (
            patch("xiaogpt.admin.learning.QUIET", 0),
            patch.object(httpx2.AsyncHTTPTransport, "handle_async_request", reply),
        ):
            for _ in range(2):
                store.record("web", cfg, "我喜欢绿色", "好", 1, True, learn=True)
                await worker.process()
        log = store.memory.analysis.summary()
        self.assertNotIn("private", str(log))
        stats = log["stats"]
        self.assertEqual(
            (stats["attempts"], stats["done"], stats["retries"]), (2, 1, 1)
        )
        self.assertEqual(
            (stats["reported"], stats["input_tokens"], stats["output_tokens"]),
            (2, 44, 18),
        )
        self.assertEqual(
            store.memory.analysis.stats(since=log["items"][0]["created"] + 1)[
                "attempts"
            ],
            0,
        )
