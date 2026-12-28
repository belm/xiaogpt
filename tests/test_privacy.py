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

    async def test_speech_style_is_per_request_and_does_not_modify_web(self):
        await self.bot.ask("黑洞是什么")
        self.assertIn("一两句", self.sent[-1][0]["content"])
        await self.bot.ask("展开讲")
        self.assertIn("完整展开", self.sent[-1][0]["content"])
        self.assertNotIn("一两句", str(self.sent[-1]))
        await self.web.ask("讲故事")
        self.assertNotIn("音箱播报", str(self.sent[-1]))
        self.bot.config.brief_voice = False
        await self.bot.ask("详细讲")
        self.assertNotIn("音箱播报", str(self.sent[-1]))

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

    async def test_spoken_commands_stay_local_and_skip_followup(self):
        instruction = "五分钟后提醒我带伞"
        self.assertTrue(self.bot.is_local_command(instruction))
        self.assertIn("已安排", await self.bot.ask(instruction))
        self.assertFalse(self.bot.allow_followup)
        self.assertIn("带伞", await self.web.ask("有哪些提醒"))
        self.assertIn("暂停", await self.web.ask("取消带伞的提醒"))
        self.assertFalse(self.store.planner.public()["items"][0]["enabled"])
        self.assertIn("隐私", await self.web.ask("这句别记，五分钟后提醒我带水"))
        await self.web.ask("开启隐私模式")
        self.assertIn("隐私", await self.bot.ask(instruction))
        self.assertNotIn("带伞", await self.bot.ask("我的提醒"))
        await self.bot.ask("关闭隐私模式")
        self.assertTrue(self.bot.is_local_command("这 句 别 记"))
        self.assertIn("不会保存在本机", await self.bot.ask("这 句 别 记"))
        self.assertEqual(len(self.store.planner.public()["items"]), 1)
        self.assertEqual(self.sent, [])
        self.assertEqual(self.store.summary()["total"], 0)
        self.assertFalse(self.memory.recent("voice"))
        self.assertFalse(self.memory.notes())

    async def test_usage_respects_privacy_and_deletion(self):
        async def reported(transport, request):
            data = completion({}).json()
            data["usage"] = {"prompt_tokens": 24, "completion_tokens": 7}
            return httpx2.Response(200, json=data)

        with patch.object(httpx2.AsyncHTTPTransport, "handle_async_request", reported):
            await self.bot.ask("普通提问")
            key = self.bot.voice_record_id
            await self.bot.ask("这句话别记，临时提问")
        rows = self.store.metrics.public("7")["models"]
        self.assertEqual(len(rows), 1)
        self.assertEqual(
            (
                rows[0]["turns"],
                rows[0]["reported"],
                rows[0]["input_tokens"],
                rows[0]["output_tokens"],
            ),
            (1, 1, 24, 7),
        )
        self.store.delete(key)
        self.assertEqual(
            self.store.db.execute("SELECT count(*) FROM chat_usage").fetchone()[0], 0
        )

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
