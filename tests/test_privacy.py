import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import httpx2

from xiaogpt.admin.memory import endpoint
from xiaogpt.admin.runtime import RecordedBot
from xiaogpt.admin.store import Store
from xiaogpt.config import Config

if __package__:
    from .test_bot import completion
else:
    from test_bot import completion


class PrivacyTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "temp.db"
        self.store = Store(self.path)
        self.addCleanup(self.store.db.close)
        self.memory = self.store.memory
        base = "https://one.example/v1"
        self.memory.configure({"main": endpoint(base)}, 5, True)
        cfg = Config(api_base=base, api_key="test", api_format="chat")
        self.bot = RecordedBot(cfg, store=self.store, source="voice")
        self.addAsyncCleanup(self.bot.close)
        self.web = RecordedBot(cfg, store=self.store, source="web")
        self.addAsyncCleanup(self.web.close)
        self.sent = []

        async def respond(transport, request):
            payload = json.loads(request.content)
            self.sent.append(payload["messages"])
            return completion(payload)

        mock = patch.object(httpx2.AsyncHTTPTransport, "handle_async_request", respond)
        mock.start()
        self.addCleanup(mock.stop)

    async def test_private_turn_is_never_shared(self):
        await self.bot.ask("记住我喜欢红色")
        await self.bot.ask("之前的话")
        self.assertTrue(
            [part async for part in self.bot.ask_stream("这句话别记，这是一条私密提问")]
        )
        self.assertNotIn("红色", str(self.sent[-1]))
        self.assertFalse(self.bot.allow_followup)
        self.assertIsNone(self.bot.voice_record_id)
        await self.bot.ask("之后呢")
        self.assertNotIn("私密", str(self.sent[-1]))
        self.assertNotIn("私密", str(list(self.store.db.iterdump())))
        self.assertEqual(self.memory.public()["pending"], 2)
        self.assertEqual(len(self.memory.recent("voice")), 2)

    async def test_global_privacy_persists_and_clears_context(self):
        await self.bot.ask("之前")
        await self.web.ask("开启隐私模式")
        self.assertTrue(self.store.private)
        another = Store(self.path)
        self.assertTrue(another.private)
        another.db.close()
        await self.bot.ask("记住我喜欢红色")
        self.assertFalse(self.memory.notes())
        await self.bot.ask("隐私内容")
        await self.web.ask("关闭隐私模式")
        self.assertFalse(self.memory.recent("voice"))
        await self.bot.ask("重新开始")
        self.assertNotIn("之前", str(self.sent[-1]))
        self.assertNotIn("隐私内容", str(list(self.store.db.iterdump())))
        self.assertEqual(len(self.sent), 3)
        self.assertEqual(self.store.summary()["total"], 2)

    async def test_local_forget_scoped_and_confirmed(self):
        await self.bot.ask("你好")
        await self.web.ask("网页")
        await self.bot.ask("忘掉刚才说的")
        self.assertEqual(self.store.history()["items"][0]["question"], "网页")
        self.assertEqual(self.memory.public()["pending"], 1)
        await self.bot.ask("记住我喜欢喝茶")
        self.assertIn("喝茶", await self.bot.ask("你记得我什么？"))
        self.assertIn("确认", await self.bot.ask("忘掉我喜欢喝茶这件事"))
        await self.web.ask("确认忘掉")
        self.assertTrue(self.memory.notes())
        await self.bot.ask("确认忘掉")
        self.assertFalse(self.memory.notes())
        self.assertEqual(len(self.sent), 2)

    async def test_private_switch_mid_request_drops_response(self):
        with self.bot.measure("正在回答"):
            self.store.privacy.set(True)
            self.store.privacy.set(False)
            from types import SimpleNamespace

            self.bot.history.append(SimpleNamespace(text="回答"))
        self.assertFalse(self.memory.recent("voice"))
        self.assertFalse(self.store.history()["items"])
