import sqlite3
import tempfile
import time
import unittest
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace

from xiaogpt.admin.store import Store
from xiaogpt.admin.settings import Invalid


class MetricsTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        path = Path(temp.name) / "history.db"
        # A pre-upgrade database must survive, without fabricated speech timings.
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("""CREATE TABLE conversations (
                id INTEGER PRIMARY KEY AUTOINCREMENT, created REAL,source TEXT,
                assistant TEXT, model TEXT, question TEXT, answer TEXT,elapsed INTEGER, ok INTEGER
            )""")
            db.execute(
                "INSERT INTO conversations VALUES (1,?,'web','旧助手','first','旧问题','旧回答',100,1)",
                (time.time() - 10 * 86400,),
            )
        self.store = Store(path)
        self.addCleanup(self.store.db.close)
        self.metrics = self.store.metrics
        self.config = SimpleNamespace(model="openai:test", assistant_name="测试")

    def test_metrics_period_success_timing_and_deletion(self):
        original = self.metrics.public("30")
        self.assertEqual(len(original["daily"]), 30)
        self.assertEqual(original["assistants"][0]["fallback"], 0)
        self.assertIsNone(original["timings"]["poll_ms"])
        with self.assertRaises(Invalid):
            self.metrics.public("100")
        self.assertEqual(self.metrics.public("7")["assistants"], [])
        key = self.store.record(
            "voice", self.config, "新的问题", "答案", 122, True, fallback_from="甲"
        )
        failed = self.store.record("voice", self.config, "提问", "失败", 324, False)
        self.store.record("web", self.config, "输入", "成功", 150, True)
        for record_id, status in ((key, "done"), (failed, "timeout")):
            self.metrics.voice_event(
                dict(
                    kind="answer",
                    record_id=record_id,
                    first_sentence_ms=100,
                    poll_ms=35,
                    total_ms=400,
                    status=status,
                )
            )
        result = self.metrics.public("7")
        self.assertEqual(sum(r["total"] for r in result["daily"]), 3)
        self.assertEqual(sum(r["voice"] for r in result["daily"]), 2)
        self.assertEqual(
            result["assistants"],
            [dict(assistant="测试", total=3, ok=2, elapsed=136, fallback=1)],
        )
        self.assertEqual(result["outcomes"], {"done": 1, "timeout": 1})
        self.assertEqual(result["timings"]["poll_ms_n"], 1)
        self.assertEqual(result["timings"]["poll_ms"], 35)
        self.assertIsNone(result["timings"]["first_token_ms"])
        self.assertNotIn("新的问题", str(result))
        self.assertEqual(
            self.store.history(search="新的问题")["items"][0]["status"], "done"
        )
        self.store.delete(key)
        self.metrics.voice_event(dict(kind="answer", record_id=key, status="done"))
        self.assertEqual(self.metrics.public("7")["outcomes"], {"timeout": 1})

    def test_aggregate_only_unrecognized_wakes_optout_and_expiry(self):
        for method in ("exact", "exact", "unmatched", "乱写的内容"):
            self.metrics.voice_event(
                dict(kind="wake", method=method, text="原文不能存")
            )
        self.store.privacy.set(True)
        self.metrics.voice_event(dict(kind="wake", method="alias"))
        self.assertEqual(self.metrics.public("7")["wake"], dict(exact=2, unmatched=1))
        self.assertNotIn("乱写", str(list(self.store.db.iterdump())))
        self.assertNotIn("原文不能存", str(list(self.store.db.iterdump())))
        self.store.privacy.set(False)
        self.store.days = 7
        self.store.expire()
        self.assertEqual(self.metrics.public("30")["assistants"], [])
        self.store.days = 0
        self.store.expire()
        self.metrics.voice_event(dict(kind="wake", method="exact"))
        self.assertEqual(self.metrics.public("7")["wake"], {})
