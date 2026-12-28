"""Exercise local ranking, short-term compression, consent and invalidation offline."""

import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx2

from xiaogpt.admin import context, habits, quality, semantic
from xiaogpt.admin.memory import endpoint
from xiaogpt.admin.runtime import RecordedBot
from xiaogpt.admin.settings import Invalid
from xiaogpt.admin.store import Store
from xiaogpt.config import Config

if __package__:
    from .test_bot import completion
else:
    from test_bot import completion


class Vector:
    def __init__(self, label):
        self.label = label

    def __matmul__(self, other):
        return 0.8 if self.label == other.label else 0.23


class Encoder:
    def __init__(self):
        self.calls = []

    def encode(self, text):
        self.calls.append(text)
        return Vector("sleep" if "入眠" in text or "睡不着" in text else text)


class RetrievalTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        root = self.enterContext(tempfile.TemporaryDirectory())
        self.path = Path(root) / "test.sqlite"
        self.store = Store(self.path)
        self.addCleanup(self.store.db.close)
        self.mem = self.store.memory
        self.cfg = Config(
            api_base="https://example.org",
            api_key="fake",
            api_format="chat",
            assistant_name="甲",
        )
        self.mem.configure({"main": endpoint(self.cfg.api_base)}, 3)
        self.encoder = Encoder()
        self.index = self.mem.semantic
        self.index.encoder = self.encoder
        self.index.state = "ready"
        self.bot = RecordedBot(self.cfg, store=self.store, source="voice")
        self.addAsyncCleanup(self.bot.close)
        self.sent = []

        async def respond(_, request):
            data = json.loads(request.content)
            self.sent.append(data["messages"])
            return completion(data)

        self.enterContext(
            patch.object(httpx2.AsyncHTTPTransport, "handle_async_request", respond)
        )

    async def test_matching_requires_no_exact_word_and_logs_references_not_copies(self):
        self.mem.save_note("睡不着时喜欢白噪声", "auto")
        key = self.mem.notes()[0]["id"]
        self.mem.save_note("花盆每周浇水", "auto")
        await self.bot.ask("如何快速入眠")
        self.assertIn("白噪声", str(self.sent[-1][-1]))
        self.assertNotIn("花盆", str(self.sent[-1]))
        self.assertNotIn("白噪声", str(self.sent[-1][0]))
        record = self.bot.voice_record_id
        self.assertEqual(
            self.mem.references(record),
            dict(
                recent=0,
                compressed=0,
                hits=[dict(text="睡不着时喜欢白噪声", reason="语义相近")],
            ),
        )
        self.assertEqual("".join(self.store.db.iterdump()).count("白噪声"), 1)
        await self.bot.ask("入眠的方法")
        self.assertEqual(self.encoder.calls.count("睡不着时喜欢白噪声"), 1)
        self.mem.save_note("修改过的内容", "manual", key)
        self.assertFalse(self.mem.references(record)["hits"])
        self.assertFalse(self.index.vectors)
        self.store.delete(record)
        self.assertEqual(self.mem.references(record), {})
        self.assertFalse(self.store.db.execute("PRAGMA foreign_key_check").fetchall())

    async def test_opt_out_secret_and_private_turns_skip_semantic_lookup(self):
        self.mem.save_note("睡不着时喜欢白噪声", "auto")
        await self.bot.ask("本轮别记，如何入眠")
        await self.bot.ask("如何设置密码")
        self.store.privacy.set(True)
        await self.bot.ask("入眠")
        self.assertFalse(self.encoder.calls)
        self.assertNotIn("白噪声", str(self.sent))
        self.assertFalse(self.store.history()["items"])

    async def test_error_falls_back_to_terms_without_affecting_chat(self):
        self.mem.save_note("睡不着时喜欢白噪声", "auto")
        with patch.object(self.encoder, "encode", side_effect=RuntimeError("private")):
            await self.bot.ask("白噪声有用吗")
        self.assertIn("白噪声", str(self.sent[0]))
        self.assertEqual(self.index.state, "failed")
        self.assertNotIn("private", str(self.store.events()))

    async def test_timeout_keeps_completed_batches_but_not_questions(self):
        notes = [{"id": n, "text": f"note{n}"} for n in range(semantic.BATCH_SIZE + 1)]
        original = self.index._batch

        def slow(rows):
            if rows[0][0] == semantic.BATCH_SIZE:
                raise TimeoutError()
            return original(rows)

        with patch.object(self.index, "_batch", side_effect=slow):
            self.assertFalse(await self.index.scores(notes, "第一次检索"))
        self.assertEqual(len(self.index.vectors), semantic.BATCH_SIZE)
        self.assertEqual(len(await self.index.scores(notes, "第二次检索")), len(notes))
        self.assertEqual(self.encoder.calls.count("note0"), 1)
        self.assertEqual(set(self.index.vectors), {n["id"] for n in notes})

    async def test_invalidation_during_batch_discards_its_vectors(self):
        async def stale(*args):
            self.index.invalidate()
            return {1: Vector("old")}

        with patch("xiaogpt.admin.semantic.asyncio.to_thread", side_effect=stale):
            self.assertFalse(
                await self.index.scores([{"id": 1, "text": "old"}], "旧数据")
            )
        self.assertFalse(self.index.vectors)

    async def test_changes_while_computing_cannot_revive_context(self):
        self.mem.save_note("睡不着时喜欢白噪声", "auto")

        async def change(*_):
            self.store.privacy.set(True)
            return {}

        with (
            patch.object(self.index, "scores", side_effect=change),
            self.assertRaises(Invalid),
        ):
            await self.bot.ask("入眠")
        self.assertFalse(self.sent)
        self.assertFalse(self.store.history()["items"])

    async def test_preview_uses_only_current_notes_and_no_storage(self):
        self.mem.save_note("我在减肥，要控制碳水", "auto")
        self.add("之前的发言")
        preview = await self.mem.preview("晚上吃点什么好")
        self.assertEqual(preview["hits"][0]["reason"], "饮食偏好")
        self.assertNotIn("之前的发言", str(self.encoder.calls))
        self.assertNotIn("吃点什么", "".join(self.store.db.iterdump()))
        self.assertFalse(self.sent)

    def add(self, question, answer="这是回复"):
        key = self.store.record("voice", self.cfg, question, answer, 1, True)
        self.mem.append("voice", self.cfg, question, answer, key)
        return key

    async def test_digest_extends_only_the_same_channel_and_deleting_source_wins(self):
        key = self.add(
            "讨论去哪里。" + "一段很长的开场。" * 12 + "最后决定去南京，预算两千。"
        )
        for i in range(3):
            self.add(f"后续{i}")
        self.assertEqual(len(self.mem.recent("voice")), 3)
        self.assertNotIn("南京", str(self.mem.recent("voice")))
        self.assertIn("南京", str(self.mem.public()["digests"]["voice"]))
        self.assertNotIn("南京", str(self.mem.messages(self.cfg, "web", "还有呢")))
        await self.bot.ask("刚才的预算是多少")
        self.assertIn("南京", str(self.sent[0][-1]))
        self.assertNotIn("南京", str(self.sent[0][0]))
        info = self.mem.references(self.bot.voice_record_id)
        self.assertEqual((info["recent"], info["compressed"]), (3, 1))
        self.store.delete(key)
        self.assertFalse(self.mem.digests["voice"])
        self.assertFalse(self.mem.recent("voice"))
        self.assertNotIn("南京", str(self.mem.messages(self.cfg, "voice", "预算")))

    def test_digest_bounds_reset_idle_restart_and_switches(self):
        for i in range(24):
            self.add("问题" * 55 + "。", "答复" * 500)
        entries = self.mem.public()["digests"]["voice"]
        self.assertGreater(len(entries), 0)
        self.assertLessEqual(len(entries), context.TURN_LIMIT)
        self.assertLessEqual(
            sum(len(x["answer"]) + len(x["question"]) for x in entries),
            context.CHAR_LIMIT,
        )
        fresh = Store(self.path)
        self.addCleanup(fresh.db.close)
        self.assertFalse(fresh.memory.digests["voice"])
        self.mem.turns["voice"][-1]["at"] = time.monotonic() - 1801
        self.assertFalse(self.mem.public()["digests"]["voice"])
        self.mem.configure(self.mem.members, 3, extend=False)
        for i in range(6):
            self.add(str(i))
        self.assertFalse(self.mem.digests["voice"])
        self.assertFalse(self.mem.extend)
        self.mem.configure(self.mem.members, 0, extend=True)
        self.add("不要保留")
        self.assertFalse(self.mem.recent("voice"))

    def test_summary_keeps_late_decisions_in_spoken_input(self):
        text = "嗯那个然后" * 28 + "最后决定乘高铁预算六百元"
        for tail in ("", "然后还有" * 30):
            summary = context.excerpt(text + tail, 56)
            self.assertIn("最后决定乘高铁预算六百元", summary)
            self.assertLessEqual(len(summary), 56)

    def test_expiry_and_privacy_clear_digests_and_references(self):
        key = self.add("旧发言")
        for i in range(3):
            self.add(str(i))
        self.store.db.execute("UPDATE conversations SET created=0 WHERE id=?", (key,))
        self.store.expire()
        self.assertFalse(self.mem.digests["voice"])
        for i in range(5):
            self.add(str(i))
        self.assertTrue(self.mem.digests["voice"])
        self.store.privacy.set(True)
        self.assertFalse(self.mem.digests["voice"])
        self.assertFalse(self.mem.recent("voice"))

    def test_semantic_hits_are_bounded_and_not_arbitrary(self):
        for i in range(8):
            self.mem.save_note(f"笔记第{i}条", "auto")
        notes = self.mem.notes()
        scores = {n["id"]: 0.91 - i * 0.04 for i, n in enumerate(notes)}
        self.assertEqual(
            habits.recall(notes, "有什么建议", [], scores=scores),
            [n["text"] for n in notes[:3]],
        )
        self.assertFalse(
            habits.recall(
                notes, "有什么建议", [], scores={n["id"]: 0.33 for n in notes}
            )
        )

    def test_review_does_not_edit_existing_or_mix_speakers(self):
        for text in ("我喜欢喝茶", "我不喝茶", "妈妈喜欢喝茶", "爸爸不喝茶"):
            self.mem.save_note(text, "manual")
        self.assertEqual(len(self.mem.public()["review"]), 2)
        self.assertEqual(len(self.mem.notes()), 4)
        self.assertIsNone(quality.claim("妈妈喜欢喝茶"))
        self.assertIsNone(quality.claim("我每天喝茶"))
        self.assertEqual(
            set(habits.recall(self.mem.notes(), "喝茶", [])),
            {"妈妈喜欢喝茶", "爸爸不喝茶"},
        )

    def test_automatic_correction_cannot_overwrite_an_unrelated_claim(self):
        self.mem.save_note("家里的猫叫团子", "auto")
        notes = self.mem.notes()
        key = notes[0]["id"]
        _, _, reason = quality.resolve(notes, key, "不喝咖啡", "我已经戒咖啡了")
        self.assertIn("对象不一致", reason)
        self.assertEqual(quality.claim("家里的猫叫团子"), quality.claim("我家猫叫团子"))

    def test_ambiguous_notes_do_not_displace_semantic_matches(self):
        for text in ("喜欢蓝色", "喜欢安静", "喜欢春天", "喜欢喝茶", "我不喝茶"):
            self.mem.save_note(text, "auto")
        notes = self.mem.notes()
        scores = {n["id"]: 0.95 - i * 0.05 for i, n in enumerate(notes)}
        self.assertEqual(
            habits.recall(notes, "给点建议", [], scores=scores),
            ["喜欢春天", "喜欢安静", "喜欢蓝色"],
        )

    def test_recall_prefers_explicit_claim_and_deduplicates(self):
        self.mem.save_note("我不喝茶", "manual")
        self.mem.save_note("喜欢喝茶", "auto")
        self.mem.save_note("我爱咖啡", "auto")
        self.mem.save_note("喜欢喝咖啡", "auto")
        self.assertEqual(
            set(habits.recall(self.mem.notes(), "喝茶还是喝咖啡", [])),
            {"我不喝茶", "喜欢喝咖啡"},
        )
        self.assertEqual(len(self.mem.notes()), 4)
