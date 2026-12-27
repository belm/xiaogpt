"""Exercise the local console with a temporary home, in-memory keys and no cloud calls."""

import asyncio
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

import httpx2
import yaml
from aiohttp.test_utils import TestClient, TestServer

from xiaogpt.admin.runtime import Runtime
from xiaogpt.admin.server import create_app
from xiaogpt.admin.settings import Settings
from xiaogpt.admin.store import Store
from xiaogpt.xiaogpt import MiGPT


class Keyring:
    def __init__(self):
        self.keys = {
            "https://one.example/v1": "secret-one",
            "https://two.example/v1": "secret-two",
        }

    def get_password(self, service, username):
        return self.keys.get(username)

    def set_password(self, service, username, password):
        self.keys[username] = password

    def delete_password(self, service, username):
        del self.keys[username]


class Speaker(MiGPT):
    async def init_all_data(self):
        self.last_poll_at = time.time()

    async def poll_latest_ask(self):
        await asyncio.Future()


class ConsoleTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "config.yaml"
        self.path.write_text(
            yaml.safe_dump(
                {
                    "hardware": "OH2P",
                    "mi_did": "123",
                    "password": "private-login",
                    "keyword": ["小弟 小弟"],
                    "assistant_name": "小弟",
                    "model": "openai:first",
                    "api_format": "chat",
                    "api_base": "https://one.example/v1",
                    "mute_xiaoai": True,
                    "start_conversation": "",
                    "end_conversation": "",
                    "change_prompt_keyword": [],
                    "keyword_models": {
                        "小欧 小欧": {
                            "assistant_name": "小欧",
                            "model": "openai:second",
                            "api_base": "https://two.example/v1",
                            "api_key_env": "SECOND_KEY",
                        }
                    },
                }
            )
        )
        self.ring = Keyring()
        self.cfg = Settings(self.path, self.ring)
        self.store = Store(Path(tmp.name) / "history.db")
        self.store.paused = True
        self.rt = Runtime(self.cfg, self.store, speaker_cls=Speaker)
        self.client = TestClient(TestServer(create_app(self.rt)))
        await self.client.start_server()
        self.addAsyncCleanup(self.client.close)
        self.headers = {
            "X-XiaoGPT": "1",
            "Origin": str(self.client.make_url("/").origin()),
        }

    async def post(self, path, body, code=200):
        r = await self.client.post("/api/" + path, json=body, headers=self.headers)
        self.assertEqual(r.status, code, await r.text())
        return await r.json()

    async def test_loopback_and_redaction(self):
        for path in [
            "/",
            "/app.js",
            "/wave.js",
            "/icons.js",
            "/mark.svg",
            "/style.css",
        ]:
            async with self.client.get(path) as r:
                self.assertEqual(r.status, 200)
                self.assertIn(
                    "frame-ancestors 'none'", r.headers["Content-Security-Policy"]
                )
                await r.read()
        r = await self.client.get("/api/status", headers=self.headers)
        self.assertEqual(r.status, 200)
        public = await r.text()
        self.assertNotIn("secret-", public)
        self.assertNotIn("private-login", public)
        self.assertNotIn("cookie", public)
        for headers in (
            {},
            {**self.headers, "Host": "external.invalid"},
            {**self.headers, "Origin": "https://external.invalid"},
        ):
            r = await self.client.post(
                "/api/control", json={"action": "resume"}, headers=headers
            )
            self.assertEqual(r.status, 403)
        self.assertTrue(self.store.paused)
        r = await self.client.get("/xiao_config.yaml")
        self.assertEqual(r.status, 404)

    async def test_trigger_preview_uses_saved_rules_without_cloud_or_history(self):
        profiles = self.cfg.public()["profiles"]
        self.assertTrue(all(p["uses_pinyin"] for p in profiles))
        self.cfg.keys.clear()
        for prefix, name, method in (
            ("小弟小弟", "小弟", "exact"),
            ("小迪、小D", "小弟", "pinyin"),
            ("小爱同学，小鸥小欧", "小欧", "pinyin"),
        ):
            response = await self.post("recognize", {"query": prefix + "，<测试>？"})
            self.assertEqual(
                response,
                {
                    "matched": True,
                    "name": name,
                    "method": method,
                    "question": "<测试>？",
                },
            )
        for text in ("小爱同学，开灯", "小欧几点了", "小鸥小鸥！"):
            self.assertFalse((await self.post("recognize", {"query": text}))["matched"])
        for text in ("", "啊" * 501, []):
            await self.post("recognize", {"query": text}, 400)
        self.assertTrue(self.store.paused)
        self.assertEqual(self.store.summary()["total"], 0)

    async def test_edit_trigger_rules_and_reject_cross_assistant_collisions(self):
        p = self.cfg.public()["profiles"][1]
        p.update(action="profile", revision=self.cfg.revision)
        original = self.path.read_bytes()
        for change in (
            {"keyword": "小迪 小帝"},
            {"keyword_aliases": ["小D小D"]},
            {"keyword_aliases": ["小 弟小弟"]},
            {"keyword_aliases": ["bad/alias"]},
            {"keyword_aliases": ["词"] * 11},
            {"keyword_aliases": [42]},
            {"keyword_aliases": None},
            {"keyword_match": "unknown"},
        ):
            await self.post("save", {**p, **change}, 400)
        self.assertEqual(self.path.read_bytes(), original)
        p.update(keyword_match="exact", keyword_aliases="小奥小奥， 小澳 小澳")
        saved = await self.post("save", p)
        other = saved["settings"]["profiles"][1]
        self.assertFalse(other["uses_pinyin"])
        self.assertEqual(other["keyword_aliases"], ["小奥小奥", "小澳 小澳"])
        cfg = Settings(self.path, self.ring)
        self.assertFalse(cfg.recognize("小鸥小欧你好")["matched"])
        self.assertEqual(cfg.recognize("小奥，小奥，问好")["method"], "alias")
        self.assertEqual(cfg.for_profile(other["id"]).keyword_match, "exact")
        bot = await self.connect()
        self.assertEqual(
            bot._route_question({"query": "小澳小澳问好"}), ("小欧 小欧", "问好")
        )
        self.assertFalse(bot.need_ask_gpt({"query": "小鸥小欧问好"}))
        self.assertTrue(bot.need_ask_gpt({"query": "小迪小帝问好"}))
        main = saved["settings"]["profiles"][0]
        main.update(
            action="profile", revision=self.cfg.revision, keyword_aliases=["小奥小奥"]
        )
        await self.post("save", main, 400)

    async def test_key_is_not_forwarded_or_written_to_yaml(self):
        p = self.cfg.public()["profiles"][1]
        p.update(action="profile", revision=self.cfg.revision)
        await self.post("save", {**p, "keyword": "小弟小弟"}, 400)
        await self.post("save", {**p, "base": "https://other.example/v1"}, 400)
        await self.post(
            "save", {**p, "base": "https://a:b@other.example/v1", "key": "test"}, 400
        )
        self.assertEqual(self.cfg.for_profile(p["id"]).api_key, "secret-two")
        new = await self.post(
            "save",
            {**p, "key": "new-secret", "keyword": "小欧 欧", "model": "new-model"},
        )
        self.assertNotIn("new-secret", str(new))
        self.assertNotIn("new-secret", self.path.read_text())
        cfg = Settings(self.path, self.ring).config()
        self.assertEqual(cfg.api_key, "secret-one")
        other = cfg.for_keyword("小欧 欧")
        self.assertEqual(
            (other.model, other.api_key), ("openai:new-model", "new-secret")
        )
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        self.assertTrue(new["paused"])
        await self.post("save", p, 400)

    async def test_keychain_rollback_and_profile_lifecycle(self):
        original = self.path.read_bytes()
        p = self.cfg.public()["profiles"][0]
        with patch("xiaogpt.admin.settings.os.replace", side_effect=OSError):
            with self.assertRaises(OSError):
                self.cfg.save(
                    {
                        **p,
                        "action": "profile",
                        "key": "other",
                        "revision": self.cfg.revision,
                    }
                )
        self.assertEqual(self.path.read_bytes(), original)
        self.assertEqual(self.ring.get_password("", p["base"]), "secret-one")
        new = await self.post(
            "save",
            {
                **p,
                "id": "",
                "revision": self.cfg.revision,
                "action": "profile",
                "keyword": "其他",
                "name": "其他",
            },
        )
        p3 = new["settings"]["profiles"][-1]
        self.assertNotEqual(p3["id"], "main")
        self.assertEqual(self.cfg.for_profile(p3["id"]).api_key, "secret-one")
        await self.post(
            "save",
            {"id": "main", "action": "delete", "revision": self.cfg.revision},
            400,
        )
        await self.post(
            "save", {"id": p3["id"], "action": "delete", "revision": self.cfg.revision}
        )
        self.assertEqual(len(self.cfg.public()["profiles"]), 2)

    async def connect(self):
        await self.post("control", {"action": "resume"})
        async with asyncio.timeout(3):
            while self.rt.snapshot()["state"] != "running":
                await asyncio.sleep(0.01)
        return self.rt.speaker

    async def test_reply_volume_persists_without_resetting_the_listener(self):
        bot = await self.connect()
        listener = self.rt.listener
        assistant = bot._chatbot_for("小欧 小欧")
        self.assertIsNone(self.cfg.public()["ai_volume"])
        original = self.path.read_bytes()
        for bad in (True, False, -1, 101, 1.5, "30", []):
            data = {**self.cfg.public(), "action": "settings", "ai_volume": bad}
            await self.post("save", data, 400)
        self.assertEqual(self.path.read_bytes(), original)
        for volume in (0, 37, 100, None):
            data = {**self.cfg.public(), "action": "settings", "ai_volume": volume}
            saved = await self.post("save", data)
            self.assertEqual(saved["settings"]["ai_volume"], volume)
            self.assertEqual(bot.config.ai_volume, volume)
            self.assertEqual(Settings(self.path, self.ring).config().ai_volume, volume)
            self.assertIs(self.rt.listener, listener)
            self.assertIs(bot._chatbot_for("小欧 小欧"), assistant)
            self.assertFalse(bot.mi_session.closed)
            if volume == 37:
                legacy = {**self.cfg.public(), "action": "settings"}
                del legacy["ai_volume"]
                saved = await self.post("save", legacy)
                self.assertEqual(saved["settings"]["ai_volume"], 37)

    async def test_silent_voice_answer_is_still_recorded(self):
        await self.post(
            "save", {**self.cfg.public(), "action": "settings", "ai_volume": 0}
        )
        bot = await self.connect()
        bot.stop_if_xiaoai_is_playing = AsyncMock()
        bot.do_tts = AsyncMock()
        bot.speak = AsyncMock()
        reply = httpx2.Response(
            200,
            json={"choices": [{"message": {"role": "assistant", "content": "收到"}}]},
        )
        with patch.object(
            httpx2.AsyncHTTPTransport, "handle_async_request", return_value=reply
        ):
            await bot.last_record.put({"query": "小弟小弟，问好"})
            async with asyncio.timeout(3):
                while not self.store.summary()["voice"]:
                    await asyncio.sleep(0.01)
        self.assertEqual(self.store.history()["items"][0]["answer"], "收到")
        bot.do_tts.assert_not_awaited()
        bot.speak.assert_not_awaited()

    async def test_pause_and_reconfigure_do_not_leak_pollers(self):
        bot = await self.connect()
        old = self.rt.listener
        result = await self.post(
            "save", {**self.cfg.public(), "stream": True, "action": "settings"}
        )
        self.assertTrue(result["settings"]["stream"])
        self.assertTrue(old.done())
        self.assertTrue(bot.mi_session.closed)
        self.assertIsNot(self.rt.listener, old)
        result = await self.post("control", {"action": "pause"})
        self.assertTrue(result["paused"])
        self.assertIsNone(self.rt.listener)
        await self.post("save", {**self.cfg.public(), "days": 0, "action": "settings"})
        self.assertIsNone(self.rt.listener)
        self.assertEqual(self.store.days, 0)

    async def test_voice_and_web_exchanges_are_isolated(self):
        seen = []

        async def respond(transport, request):
            data = json.loads(request.content)
            seen.append(
                (
                    request.headers["authorization"],
                    [m["content"] for m in data["messages"] if m["role"] != "system"],
                )
            )
            return httpx2.Response(
                200,
                json={
                    "choices": [
                        {"message": {"role": "assistant", "content": "你好，世界"}}
                    ]
                },
            )

        bot = await self.connect()
        bot.stop_if_xiaoai_is_playing = AsyncMock()
        bot.do_tts = AsyncMock()
        done = asyncio.Event()

        async def consume(stream):
            async for _ in stream:
                pass
            done.set()

        bot.speak = consume
        with patch.object(httpx2.AsyncHTTPTransport, "handle_async_request", respond):
            await bot.last_record.put({"query": "帮我打开空调"})
            await bot.last_record.put({"query": "小爱同学，小鸥小O，声波"})
            await asyncio.wait_for(done.wait(), 3)
            await self.post("chat", {"id": "SECOND_KEY", "question": "键盘提问"})
            await self.post("test", self.cfg.public()["profiles"][0])
        self.assertEqual(
            seen[:2],
            [("Bearer secret-two", ["声波"]), ("Bearer secret-two", ["键盘提问"])],
        )
        self.assertEqual(self.store.summary()["total"], 2)
        self.assertEqual(self.store.summary()["voice"], 1)
        r = await self.client.get(
            "/api/history?source=voice&q=声波", headers=self.headers
        )
        rows = (await r.json())["items"]
        self.assertEqual(
            [(r["assistant"], r["answer"]) for r in rows], [("小欧", "你好，世界")]
        )
        await self.post("delete", {"id": rows[0]["id"]})
        self.assertEqual(self.store.summary()["total"], 1)

    async def test_retention_and_pagination(self):
        cfg = self.cfg.config()
        with patch("time.time", return_value=time.time() - 31 * 86400):
            self.store.record("voice", cfg, "old", "answer", 200, True)
        self.store.expire()
        self.assertEqual(self.store.history()["items"], [])
        for n in range(26):
            self.store.record("web", cfg, str(n), "answer", 500, True)
        page = self.store.history()
        self.assertTrue(page["more"])
        last = self.store.history(before=page["items"][-1]["id"])
        self.assertEqual(len(last["items"]), 1)
        self.store.days = 0
        self.store.record("voice", cfg, "do not save", "answer", 200, True)
        self.assertEqual(self.store.summary()["total"], 26)
