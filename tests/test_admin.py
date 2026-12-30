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

from xiaogpt.admin import magpie
from xiaogpt.admin.runtime import Runtime
from xiaogpt.admin.server import create_app
from xiaogpt.admin.settings import MEMORY_SERVICE, SEARCH_SERVICE, SERVICE, Settings
from xiaogpt.admin.store import Store
from xiaogpt.xiaogpt import MiGPT

if __package__:
    from .test_bot import completion
else:
    from test_bot import completion


class Keyring:
    def __init__(self):
        self.keys = {
            (SERVICE, "https://one.example/v1"): "secret-one",
            (SERVICE, "https://two.example/v1"): "secret-two",
        }

    def get_password(self, service, username):
        return self.keys.get((service, username))

    def set_password(self, service, username, password):
        self.keys[service, username] = password

    def delete_password(self, service, username):
        del self.keys[service, username]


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
        await self.post(
            "auth",
            {"action": "setup", "username": "owner", "password": "test-only login"},
        )

    async def post(self, path, body, code=200):
        r = await self.client.post("/api/" + path, json=body, headers=self.headers)
        self.assertEqual(r.status, code, await r.text())
        return await r.json()

    async def test_metrics_backup_and_fallback_permissions(self):
        for path in ("metrics?days=7", "backup"):
            r = await self.client.get("/api/" + path, headers=self.headers)
            self.assertEqual(r.status, 200)
            self.assertNotIn("secret-", await r.text())
            self.assertNotIn("one.example", await r.text())
        backup = await r.json()
        self.assertNotIn("failovers", str(backup))
        bad = await self.client.get("/api/metrics?days=8", headers=self.headers)
        self.assertEqual(bad.status, 400)
        self.assertIsNone(self.cfg.fallback(self.cfg.for_profile("main")))
        grant = dict(
            action="fallback",
            id="main",
            revision=self.cfg.revision,
            target="SECOND_KEY",
        )
        await self.post("save", grant, 400)
        await self.post(
            "save", {**grant, "target": "main", "password": "test-only login"}, 400
        )
        result = await self.post("save", {**grant, "password": "test-only login"})
        self.assertEqual(result["settings"]["profiles"][0]["fallback"], "SECOND_KEY")
        self.assertNotIn("test-only login", self.path.read_text())
        source = self.cfg.for_profile("main")
        self.assertEqual(self.cfg.fallback(source).model, "openai:second")
        self.assertIsNone(self.cfg.fallback(self.cfg.for_profile("SECOND_KEY")))
        profile = self.cfg.public()["profiles"][1]
        for model in ["third", "second"]:
            await self.post(
                "save",
                {
                    **profile,
                    "action": "profile",
                    "model": model,
                    "revision": self.cfg.revision,
                },
            )
            self.assertIsNone(self.cfg.fallback(source))
        backup["speaker"]["ai_volume"] = 42
        preview = await self.post("backup", {"backup": backup})
        change = dict(
            action="restore",
            backup=backup,
            token=preview["token"],
            revision=self.cfg.revision,
        )
        await self.post("save", change, 400)
        self.assertIsNone(self.cfg.public()["ai_volume"])
        result = await self.post("save", {**change, "password": "test-only login"})
        self.assertEqual(result["settings"]["ai_volume"], 42)

    def search_settings(self, **changes):
        return {
            "action": "web_search",
            "revision": self.cfg.revision,
            "url": "https://magpie.example/mcp",
            "key": "Bearer sample-search-token",
            "modes": {"main": "manual", "SECOND_KEY": "auto"},
            "password": "test-only login",
            **changes,
        }

    async def test_search_consent_key_scope_and_sample(self):
        bot = await self.connect()
        self.assertEqual(self.cfg.search_mode("main"), "off")
        await self.post("save", self.search_settings(password=""), 400)
        await self.post("save", self.search_settings(modes={"main": "auto"}), 400)
        await self.post(
            "save",
            self.search_settings(modes={"main": "auto", "SECOND_KEY": True}),
            400,
        )
        with patch.object(
            magpie,
            "search",
            return_value=magpie.Result("sample", ["https://source.example/"], 70),
        ) as search:
            result = await self.post("test", self.search_settings())
            self.assertEqual(
                result, {"elapsed": 70, "sources": ["https://source.example/"]}
            )
            self.assertIn("博物馆", search.await_args.args[2])
            self.assertEqual(self.cfg.search_key, "")
            self.assertFalse(self.store.history()["items"])
            state = await self.post("save", self.search_settings())
            self.assertIs(self.rt.speaker, bot)
            self.assertTrue(state["settings"]["web_search"]["has_key"])
            self.assertEqual(
                self.ring.get_password(SEARCH_SERVICE, self.search_settings()["url"]),
                "sample-search-token",
            )
            self.assertEqual(
                Settings(self.path, self.ring).search_key, "sample-search-token"
            )
            self.assertNotIn(
                "sample-search-token",
                str(state) + self.path.read_text() + str(self.store.events()),
            )
            backup = await self.client.get("/api/backup", headers=self.headers)
            self.assertNotIn("magpie", await backup.text())
            for path in ("save", "test"):
                await self.post(
                    path,
                    self.search_settings(key="", url="https://other.example/mcp"),
                    400,
                )
            await self.post("test", self.search_settings(key=""))
            self.assertEqual(search.await_args.args[1], "sample-search-token")
            await self.post("control", {"action": "privacy_on"})
            await self.post("test", self.search_settings(), 400)
            self.assertEqual(search.await_count, 2)

    async def test_search_web_and_voice_sources_do_not_enter_learning(self):
        await self.share(automatic=True)
        await self.memory("save", text="家庭喜欢蓝色")
        await self.post("save", self.search_settings())
        bot = await self.connect()
        answer = magpie.Result("外部文档片段", ["https://museum.example/visit"], 1234)
        sent = []

        async def respond(_, request):
            body = json.loads(request.content)
            sent.append(body["messages"])
            return completion(body)

        with (
            patch.object(magpie, "search", return_value=answer) as search,
            patch.object(httpx2.AsyncHTTPTransport, "handle_async_request", respond),
        ):
            self.assertEqual(await self.rt.chat("main", "普通问题", False), "ok")
            search.assert_not_awaited()
            result = await self.post(
                "chat", {"id": "main", "question": "帮我搜一下博物馆开门时间"}
            )
            self.assertEqual(result, {"answer": "ok", "search": answer.public()})
            self.assertEqual(search.await_args.args[2], "博物馆开门时间")
            self.assertNotIn("普通问题", str(sent[-1]))
            self.assertNotIn("家庭喜欢蓝色", str(sent[-1]))
            self.assertNotIn("sample-search-token", str(sent))
            self.assertIn("外部文档片段", sent[-1][-1]["content"])
            self.assertNotIn("外部文档片段", sent[-1][0]["content"])
            message = self.store.history()["items"][0]
            url = "/api/recall?id=" + str(message["id"])
            self.assertEqual(
                await (await self.client.get(url, headers=self.headers)).json(),
                {"search": answer.public()},
            )
            await self.post("delete", {"id": message["id"]})
            self.assertFalse(self.store.references(message["id"]))
            voice = bot._chatbot_for("小欧 小欧")
            parts = [p async for p in voice.ask_stream("今天杭州天气如何")]
            self.assertTrue(parts)
            self.assertIn("音箱播报", sent[-1][0]["content"])
            self.assertEqual(
                self.store.references(voice.voice_record_id)["search"], answer.public()
            )
            self.assertEqual(search.await_count, 2)
            self.assertEqual(self.store.memory.public()["pending"], 1)
            self.assertNotIn("外部文档片段", str(list(self.store.db.iterdump())))
            self.assertNotIn("外部文档片段", str(self.store.memory.recent("voice")))
            self.store.days = 0
            result = await self.rt.chat_reply("main", "联网搜索杭州西湖", False)
            self.assertEqual(result["search"], answer.public())
            self.assertEqual(
                self.store.db.execute("SELECT count(*) FROM web_sources").fetchone()[0],
                1,
            )
            self.assertNotIn(
                "search", await self.rt.chat_reply("main", "普通问题", False)
            )

    async def test_private_or_local_search_and_failures(self):
        await self.post("save", self.search_settings())
        with (
            patch.object(
                magpie, "search", side_effect=magpie.SearchError("搜索超时。")
            ) as search,
            patch.object(
                httpx2.AsyncHTTPTransport,
                "handle_async_request",
                return_value=completion({}),
            ) as model,
        ):
            for text in (
                "联网搜索我的家庭住址",
                "帮我查一下账号",
                "帮我搜一下 a@example.org",
                "搜一下密码",
            ):
                self.assertIn("隐私", await self.rt.chat("main", text, False))
            await self.rt.chat("main", "开启隐私模式", False)
            self.assertIn("隐私", await self.rt.chat("main", "搜一下新闻", False))
            await self.rt.chat("main", "关闭隐私模式", False)
            self.assertIn(
                "已安排", await self.rt.chat("main", "十分钟后提醒我查一下天气", False)
            )
            self.assertFalse(self.store.history()["items"])
            model.assert_not_awaited()
            await self.rt.chat("main", "今天杭州天气", False)
            await self.rt.chat("SECOND_KEY", "不要联网，今天杭州天气", False)
            search.assert_not_awaited()
            result = await self.rt.chat_reply("main", "帮我搜一下天气", False)
            self.assertEqual(result, {"answer": "搜索超时。"})
            self.assertEqual(model.await_count, 2)
            row = self.store.history()["items"][0]
            self.assertFalse(row["ok"])
            self.assertEqual(row["answer"], result["answer"])
            self.assertFalse(self.store.health.active)

    async def test_schedule_from_chat_and_manage_from_console(self):
        answer = await self.post(
            "chat", {"id": "main", "question": "十分钟后提醒我浇花"}
        )
        self.assertIn("已安排", answer["answer"])
        r = await self.client.get("/api/planner", headers=self.headers)
        item = (await r.json())["items"][0]
        self.assertEqual(item["title"], "浇花")
        payload = dict(id=item["id"], version=item["version"], action="pause")
        state = await self.post("planner", payload)
        self.assertFalse(state["items"][0]["enabled"])
        await self.post("planner", payload, 400)
        self.assertEqual(self.store.history()["items"], [])
        task = self.rt.planner_task
        self.rt.start()
        self.assertIs(self.rt.planner_task, task)
        self.assertFalse(task.done())

    async def test_loopback_and_redaction(self):
        for path in [
            "/",
            "/app.js",
            "/web_search.js",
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
        self.assertEqual(self.ring.get_password(SERVICE, p["base"]), "secret-one")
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

    async def test_quick_followup_works_without_restarting_listener(self):
        bot = await self.connect()
        for seconds in (15, 0):
            data = dict(revision=self.cfg.revision, action="followup", seconds=seconds)
            await self.post("save", {**data, "seconds": True}, 400)
            result = await self.post("save", data)
            self.assertIs(bot, self.rt.speaker)
            self.assertEqual(result["settings"]["followup_seconds"], seconds)
            self.assertEqual(bot.config.followup_seconds, seconds)
            self.assertFalse(result["followup"]["active"])
            if seconds:
                bot._followup.open("小欧", 15)
            await self.post("save", data, 400)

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

    async def share(
        self, members=("main", "SECOND_KEY"), rounds=5, code=200, automatic=False
    ):
        return await self.post(
            "memory",
            {
                "action": "configure",
                "revision": self.store.memory.revision,
                "settings_revision": self.cfg.revision,
                "members": list(members),
                "rounds": rounds,
                "automatic": automatic,
            },
            code,
        )

    async def memory(self, action, code=200, **fields):
        return await self.post(
            "memory",
            {
                "action": action,
                "revision": self.store.memory.revision,
                **fields,
            },
            code,
        )

    async def test_preview_and_supporting_notes_only_for_authorized_history(self):
        await self.share()
        await self.memory("save", text="晚餐偏好清淡")
        await self.memory("preview", query=" ", code=400)
        preview = await self.memory("preview", query="晚饭吃什么")
        self.assertIn("清淡", preview["hits"][0]["text"])
        self.assertFalse(self.store.summary()["total"])
        await self.memory(
            "configure",
            members=["main"],
            rounds=3,
            extend="yes",
            settings_revision=self.cfg.revision,
            code=400,
        )
        with patch.object(
            httpx2.AsyncHTTPTransport,
            "handle_async_request",
            return_value=completion({}),
        ):
            await self.rt.chat("main", "晚饭吃什么", False)
        record = self.store.history()["items"][0]["id"]
        url = "/api/recall?id=" + str(record)
        self.assertEqual((await self.client.get(url)).status, 403)
        result = await self.client.get(url, headers=self.headers)
        self.assertEqual((await result.json())["hits"], preview["hits"])
        self.assertEqual(
            (await self.client.get("/api/recall", headers=self.headers)).status, 400
        )
        await self.post("delete", dict(id=record))
        self.assertEqual(
            await (await self.client.get(url, headers=self.headers)).json(), {}
        )

    async def test_shared_long_term_notes_are_explicit_local_and_persistent(self):
        r = await self.client.get("/api/memory")
        self.assertEqual(r.status, 403)
        self.assertFalse(self.rt.snapshot()["sharing"]["members"])
        await self.share()
        bot = await self.connect()
        primary = bot._chatbot_for("小弟 小弟")
        secondary = bot._chatbot_for("小欧 小欧")
        with patch.object(httpx2.AsyncHTTPTransport, "handle_async_request") as remote:
            self.assertTrue(primary.is_local_command("请记住，我喜欢蓝色。"))
            self.assertFalse(secondary.is_local_command("记住了什么？"))
            self.assertFalse(primary.is_local_command("不要记住我说的话"))
            reply = [part async for part in primary.ask_stream("请记住，我喜欢蓝色。")]
            self.assertIn("共享记忆", reply[0])
            self.assertIn("已经记住", await secondary.ask("帮我记住我喜欢蓝色"))
            self.assertIn("敏感", await primary.ask("记住我的验证码是1234"))
            self.assertIn(
                "共享记忆", await self.rt.chat("SECOND_KEY", "记住，早餐喝茶", False)
            )
            remote.assert_not_awaited()
        self.assertEqual(self.store.summary()["total"], 0)
        self.assertNotIn("我喜欢蓝色", str(self.rt.snapshot()))
        self.assertNotIn("我喜欢蓝色", str(self.store.events()))
        other = Store(self.path.parent / "history.db")
        try:
            self.assertEqual(
                [r["text"] for r in other.memory.notes()], ["早餐喝茶", "我喜欢蓝色"]
            )
            self.assertTrue(other.memory.active(self.cfg.for_profile("SECOND_KEY")))
            self.assertEqual(other.memory.recent("voice"), [])
        finally:
            other.db.close()

    async def test_shared_history_switches_provider_and_preserves_channel_boundaries(
        self,
    ):
        await self.share()
        listener = await self.connect()
        main = listener._chatbot_for("小弟 小弟")
        other = listener._chatbot_for("小欧 小欧")
        requests = []

        async def respond(transport, request):
            body = json.loads(request.content)
            requests.append((request.url.host, body["messages"]))
            return completion(body)

        with patch.object(httpx2.AsyncHTTPTransport, "handle_async_request", respond):
            await main.ask("记住我喜欢爬山")
            _ = [part async for part in main.ask_stream("推荐线路")]
            await other.ask("第二条呢")
            await self.rt.chat("SECOND_KEY", "后台私聊", True)
            await self.rt.chat("main", "接上句", False)
            await main.ask("刚才谁回答的")
            await self.rt.chat("main", "全新话题", True)
            await self.post("test", self.cfg.public()["profiles"][0])
        self.assertEqual([r[0] for r in requests[:2]], ["one.example", "two.example"])
        for _, messages in requests[:-1]:
            self.assertIn("我喜欢爬山", messages[-1]["content"])
            self.assertNotIn("我喜欢爬山", messages[0]["content"])
        self.assertNotIn("我喜欢爬山", str(requests[-1]))
        self.assertIn("推荐线路", str(requests[1]))
        self.assertIn("[小弟] 你好。今天不错！", str(requests[1]))
        self.assertNotIn("推荐线路", str(requests[2]))
        self.assertIn("后台私聊", str(requests[3]))
        self.assertNotIn("后台私聊", str(requests[4]))
        self.assertIn("[小欧] ok", str(requests[4]))
        self.assertNotIn("接上句", str(requests[5]))
        self.assertNotIn("我喜欢爬山", str(self.store.history()))
        self.assertNotIn("用户资料", str(self.store.history()))

    async def test_scope_validation_and_revocation_when_endpoint_changes(self):
        await self.share(["unavailable"], code=400)
        await self.share(rounds=True, code=400)
        await self.share(rounds=99, code=400)
        await self.share()
        await self.memory("save", text="周末骑车")
        profiles = self.cfg.public()["profiles"]
        result = await self.post(
            "save",
            {
                **profiles[1],
                "action": "profile",
                "revision": self.cfg.revision,
                "base": "https://changed.example/v1",
                "key": "test",
            },
        )
        self.assertEqual(result["sharing"]["members"], ["main"])
        self.assertTrue(self.store.memory.active(self.cfg.config()))
        self.assertFalse(self.store.memory.active(self.cfg.for_profile("SECOND_KEY")))
        with patch.object(
            httpx2.AsyncHTTPTransport,
            "handle_async_request",
            return_value=httpx2.Response(
                200,
                json={"choices": [{"message": {"role": "assistant", "content": "好"}}]},
            ),
        ) as mock:
            await self.rt.chat("SECOND_KEY", "你好", False)
            self.assertNotIn("周末骑车", mock.await_args.args[-1].content.decode())

    async def test_note_edit_delete_and_invalid_input(self):
        await self.share()
        for text in ("", [], "x" * 201, "我的密码是示例"):
            await self.memory("save", 400, text=text)
        data = await self.memory("save", text="原始内容")
        key = data["items"][0]["id"]
        self.assertNotIn("原始内容", self.path.read_text())
        await self.memory("save", text="新内容", id=key)
        await self.memory("delete", 400, id=key, revision=data["revision"])
        await self.memory("delete", 400, id=True)
        await self.memory("clear", 400, source=[])
        r = await self.client.get("/api/memory", headers=self.headers)
        self.assertEqual((await r.json())["items"][0]["text"], "新内容")
        self.store.memory.append("voice", self.cfg.config(), "问", "新内容", None)
        result = await self.memory("delete", id=key)
        self.assertFalse(result["items"])
        self.assertFalse(result["recent"]["voice"])
        self.assertNotIn(
            "新内容",
            str(self.store.memory.messages(self.cfg.config(), "voice", "你好")),
        )

    async def test_auto_memory_compares_new_statements_across_assistants(self):
        await self.share(automatic="yes", code=400)
        await self.share()
        await self.memory("save", text="喜欢骑车")
        speaker = await self.connect()
        main = speaker._chatbot_for("小弟 小弟")
        other = speaker._chatbot_for("小欧 小欧")
        requests = []
        answers = []

        async def respond(transport, request):
            body = json.loads(request.content)
            msgs = body["messages"]
            if "整理这台音箱" not in msgs[0]["content"]:
                answers.append(msgs)
                return completion(body)
            payload = json.loads(msgs[1]["content"])
            requests.append((request.url.host, payload))
            existing = payload["existing"]
            if len(requests) == 1:
                result = {"id": 0, "text": "早晨喝咖啡", "quote": "每天早晨喝咖啡"}
            else:
                result = {
                    "id": existing[0]["id"],
                    "text": "已经戒咖啡",
                    "quote": "我已经戒咖啡了",
                }
            text = json.dumps({"changes": [result]})
            return httpx2.Response(
                200,
                json={"choices": [{"message": {"role": "assistant", "content": text}}]},
            )

        with patch.object(httpx2.AsyncHTTPTransport, "handle_async_request", respond):
            await main.ask("开启前的提问")
            public = await self.share(automatic=True)
            self.assertTrue(public["automatic"])
            self.assertEqual(public["pending"], 0)
            _ = [part async for part in main.ask_stream("我每天早晨喝咖啡")]
            await main.ask("今晚不喝")
            await other.ask("我已经戒咖啡了")
            await self.rt.learner.process()
            self.assertFalse(requests)
            self.assertEqual(self.store.memory.public()["pending"], 3)
            with patch("xiaogpt.admin.learning.QUIET", 0):
                await self.rt.learner.process()
                await self.rt.learner.process()
            self.assertEqual([r[0] for r in requests], ["one.example", "two.example"])
            first, second = (r[1] for r in requests)
            self.assertTrue(first["existing"][0]["pinned"])
            self.assertEqual(first["existing"][0]["text"], "喜欢骑车")
            self.assertEqual(
                [r["text"] for r in first["new"]], ["我每天早晨喝咖啡", "今晚不喝"]
            )
            self.assertEqual(
                second["new"], [{"source": "voice", "text": "我已经戒咖啡了"}]
            )
            self.assertEqual(second["existing"][0]["text"], "早晨喝咖啡")
            self.assertFalse(second["existing"][0]["pinned"])
            self.assertNotIn("你好。今天不错", str(requests))
            self.assertNotIn("开启前", str(requests))
            data = self.store.memory.public()
            self.assertEqual(data["pending"], 0)
            self.assertEqual(len(data["recent"]["voice"]), 3)
            self.assertEqual(data["items"][0]["id"], second["existing"][0]["id"])
            self.assertEqual(data["items"][0]["source"], "auto")
            self.assertEqual(self.store.summary()["total"], 4)
            await self.rt.chat("main", "平常喝什么", True)
            self.assertIn("已经戒咖啡", str(answers[-1]))
            self.assertNotIn("早晨喝咖啡", str(answers[-1]))
            self.assertNotIn("咖啡", str(self.store.events()))

    def analyzer(self, **fields):
        profile = self.cfg.public()["profiles"][1]
        return {
            "action": "memory_model",
            "revision": self.cfg.revision,
            "mode": "dedicated",
            "model": profile["model"],
            "base": profile["base"],
            "format": profile["format"],
            **fields,
        }

    async def test_one_analyzer_for_mixed_turns_without_changing_chat(self):
        await self.share(automatic=True)
        await self.memory("save", text="喜欢骑车")
        speaker = await self.connect()
        main = speaker._chatbot_for("小弟 小弟")
        other = speaker._chatbot_for("小欧 小欧")
        calls = []

        async def respond(transport, request):
            body = json.loads(request.content)
            calls.append(
                (request.url.host, body["model"], request.headers["authorization"])
            )
            if body["model"] != "analysis":
                return completion(body)
            calls[-1] += (json.loads(body["messages"][1]["content"]),)
            change = {"id": 0, "text": "习惯喝白茶", "quote": "我习惯喝白茶"}
            msg = {"role": "assistant", "content": json.dumps({"changes": [change]})}
            return httpx2.Response(200, json={"choices": [{"message": msg}]})

        with patch.object(httpx2.AsyncHTTPTransport, "handle_async_request", respond):
            await main.ask("配置前的提问")
            original = self.cfg.public()["profiles"]
            saved = await self.post("save", self.analyzer(model="analysis"))
            self.assertEqual(saved["settings"]["profiles"], original)
            self.assertIs(speaker, self.rt.speaker)
            self.assertTrue(self.store.memory.recent("voice"))
            self.assertEqual(self.store.memory.public()["pending"], 0)
            await main.ask("我习惯喝白茶")
            await self.rt.chat("SECOND_KEY", "推荐一下茶具", False)
            await other.ask("红茶怎么样")
            await main.ask("白茶呢")
            with patch("xiaogpt.admin.learning.QUIET", 0):
                await self.rt.learner.process()
                await self.rt.learner.process()

        self.assertEqual(
            [c[1] for c in calls],
            ["first", "first", "second", "second", "first", "analysis"],
        )
        self.assertEqual(
            calls[-1][:3], ("two.example", "analysis", "Bearer secret-two")
        )
        payload = calls[-1][3]
        self.assertEqual(payload["existing"][0]["text"], "喜欢骑车")
        self.assertEqual(
            payload["new"],
            [
                {"source": "voice", "text": "我习惯喝白茶"},
                {"source": "web", "text": "推荐一下茶具"},
                {"source": "voice", "text": "红茶怎么样"},
                {"source": "voice", "text": "白茶呢"},
            ],
        )
        self.assertEqual(self.store.memory.notes()[0]["text"], "习惯喝白茶")
        self.assertEqual(self.store.memory.public()["pending"], 0)
        self.assertEqual(self.store.summary()["total"], 5)
        self.assertEqual((await self.client.get("/api/analysis")).status, 403)
        response = await self.client.get("/api/analysis", headers=self.headers)
        log = await response.json()
        self.assertEqual(log["count"], 1)
        self.assertNotIn("白茶", str(log) + str(self.store.events()))
        run = log["items"][0]
        self.assertEqual(run["model"], "analysis")
        self.assertEqual((run["existing"], run["turns"], run["uncited"]), (1, 4, 3))
        detail_url = "/api/analysis?id=" + str(run["id"])
        details = await (await self.client.get(detail_url, headers=self.headers)).json()
        self.assertEqual(
            [r["question"] for r in details["inputs"]],
            [r["text"] for r in payload["new"]],
        )
        self.assertEqual(details["changes"][0]["after_text"], "习惯喝白茶")
        self.assertNotIn("secret-", str(details))
        self.assertNotIn("answer", str(details))
        self.assertNotIn("喜欢骑车", str(details))
        for bad in ("", "-1", "x", "0", "9" * 20):
            r = await self.client.get("/api/analysis?id=" + bad, headers=self.headers)
            self.assertEqual(r.status, 400)
        self.store.record("web", self.cfg.config(), "下一轮", "好", 1, True, learn=True)
        await self.memory("clear_analysis", 400, through=True)
        await self.memory("clear_analysis", through=run["id"])
        self.assertEqual(
            (await self.client.get(detail_url, headers=self.headers)).status, 400
        )
        self.assertEqual(self.store.memory.public()["analysis"]["count"], 0)
        self.assertEqual(len(self.store.memory.notes()), 2)
        self.assertEqual(len(self.rt.learner.pending()), 1)
        self.assertEqual(self.store.summary()["total"], 6)

    async def test_analyzer_snapshot_private_key_and_no_fallback(self):
        self.assertIsNone(self.cfg.public()["memory_model"])
        for fields in (
            {"mode": None},
            {"base": "https://other.example/v1"},
            {"base": "https://user:pass@other.example", "key": "test"},
            {"model": ""},
            {"format": "invalid"},
            {"key": "bad key"},
        ):
            await self.post("save", self.analyzer(**fields), 400)
        data = self.analyzer(key="private-analyzer", format="responses")
        saved = await self.post("save", data)
        await self.post("save", data, 400)
        self.assertNotIn("private-analyzer", str(saved) + self.path.read_text())
        self.assertEqual(self.cfg.for_profile("SECOND_KEY").api_key, "secret-two")
        with patch("xiaogpt.admin.settings.os.replace", side_effect=OSError):
            with self.assertRaises(OSError):
                self.cfg.save(self.analyzer(key="replacement"))
        await self.post("save", self.analyzer(model="dedicated", format="responses"))
        profile = self.cfg.public()["profiles"][1]
        await self.post(
            "save",
            {
                **profile,
                "revision": self.cfg.revision,
                "action": "profile",
                "model": "changed",
            },
        )
        config = Settings(self.path, self.ring).memory_config()
        self.assertEqual(
            (config.model, config.api_key, config.api_format),
            ("openai:dedicated", "private-analyzer", "responses"),
        )
        self.ring.delete_password(MEMORY_SERVICE, config.api_base)
        self.cfg.reload_keys()
        self.assertFalse(self.cfg.public()["memory_model"]["has_key"])
        await self.share(automatic=True)
        self.store.record(
            "voice", self.cfg.config(), "我常喝茶", "好", 10, True, learn=True
        )
        with (
            patch("xiaogpt.admin.learning.QUIET", 0),
            patch("xiaogpt.admin.learning.extract") as extract,
        ):
            await self.rt.learner.process()
            extract.assert_not_awaited()
        self.assertEqual(self.rt.learner.pending()[0]["attempts"], 1)
        await self.post("save", self.analyzer(mode="original"))
        self.assertFalse(self.rt.learner.pending())
        self.assertIsNone(Settings(self.path, self.ring).memory_model)

    async def test_analyzer_preview_uses_only_sample_and_never_saves(self):
        await self.memory("save", text="已有记忆")
        self.store.record("voice", self.cfg.config(), "私密提问", "私密回答", 10, True)
        data = self.analyzer(base="https://new.example/v1", key="test-only")
        content = '{"changes":[]}'

        async def respond(transport, request):
            self.assertEqual(request.url.host, "new.example")
            self.assertEqual(request.headers["authorization"], "Bearer test-only")
            payload = json.loads(json.loads(request.content)["messages"][1]["content"])
            self.assertEqual(payload["existing"], [])
            self.assertNotIn("私密", str(payload))
            msg = {"role": "assistant", "content": content}
            return httpx2.Response(200, json={"choices": [{"message": msg}]})

        with patch.object(httpx2.AsyncHTTPTransport, "handle_async_request", respond):
            self.assertIn("elapsed", await self.post("test", data))
            content = "ok"
            await self.post("test", data, 400)
        self.assertIsNone(self.cfg.memory_model)
        self.assertNotIn("test-only", str(self.ring.keys))
        self.assertEqual(self.store.summary()["total"], 1)
        self.assertEqual(len(self.store.memory.notes()), 1)
        self.assertEqual(self.store.memory.analysis.summary()["count"], 0)

    async def test_switch_mid_voice_reply_keeps_context_without_forwarding(self):
        await self.share(automatic=True)
        bot = (await self.connect())._chatbot_for("小弟 小弟")

        async def respond(transport, request):
            await self.post("save", self.analyzer())
            return completion(json.loads(request.content))

        with patch.object(httpx2.AsyncHTTPTransport, "handle_async_request", respond):
            await bot.ask("切换前的发言")
        self.assertFalse(self.rt.learner.pending())
        self.assertEqual(len(self.store.memory.recent("voice")), 1)
        self.assertEqual(self.store.summary()["total"], 1)

    async def test_switch_while_analyzing_drops_stale_results(self):
        await self.share(automatic=True)
        await self.post("save", self.analyzer())
        self.store.record(
            "web", self.cfg.config(), "我常喝茶", "好", 10, True, learn=True
        )

        async def switch(*_):
            await self.post("save", self.analyzer(model="new-model"))
            return [(None, "旧结果", "喝茶")]

        with (
            patch("xiaogpt.admin.learning.QUIET", 0),
            patch("xiaogpt.admin.learning.extract", side_effect=switch) as extract,
        ):
            await self.rt.learner.process()
            extract.assert_awaited_once()
        self.assertEqual(len(self.rt.learner.pending()), 1)
        self.assertFalse(self.store.memory.notes())
        self.assertEqual(
            self.store.memory.analysis.summary()["items"][0]["status"], "discarded"
        )
        await self.post(
            "save", self.analyzer(base="https://different.example/v1", key="custom")
        )
        self.assertFalse(self.rt.learner.pending())
        self.assertEqual(self.store.summary()["total"], 1)

    async def test_learning_disabled_revoked_or_not_recording(self):
        await self.share(automatic=True)
        with patch.object(
            httpx2.AsyncHTTPTransport,
            "handle_async_request",
            side_effect=lambda request: completion(json.loads(request.content)),
        ):
            await self.rt.chat("main", "记住我喜欢下棋", False)
            await self.rt.chat("main", "我的验证码是1234", False)
            await self.rt.chat("SECOND_KEY", "这件事不要记，我喜欢甜食", False)
            await self.rt.chat("SECOND_KEY", "我经常跑步", False)
            self.assertEqual(self.store.memory.public()["pending"], 1)
            self.assertEqual((await self.share(["main"], automatic=True))["pending"], 0)
            await self.rt.chat("SECOND_KEY", "未共享的发言", False)
            self.assertEqual(self.store.memory.public()["pending"], 0)
            await self.rt.chat("main", "只记录这条", False)
            self.assertEqual(self.store.memory.public()["pending"], 1)
            await self.post(
                "save", {**self.cfg.public(), "action": "settings", "days": 0}
            )
            await self.rt.chat("main", "关闭记录后的发言", False)
            self.assertEqual(self.store.memory.public()["pending"], 0)

    async def test_context_bounds_reset_and_no_recording(self):
        await self.share(rounds=3)
        await self.memory("save", text="长期保留")
        self.store.days = 0

        async def respond(transport, request):
            return completion(json.loads(request.content))

        with patch.object(httpx2.AsyncHTTPTransport, "handle_async_request", respond):
            for index in range(5):
                await self.rt.chat("main", str(index), False)
            rows = self.store.memory.public()["recent"]["web"]
            self.assertEqual([r["question"] for r in rows], ["2", "3", "4"])
            self.assertEqual(self.store.summary()["total"], 0)
            await self.rt.chat("SECOND_KEY", "清空上下文", False)
            self.assertEqual(self.store.memory.recent("web"), [])
            await self.rt.chat("main", "过期测试", False)
            self.store.memory.recent("web")[-1]["at"] -= 1801
            self.assertEqual(self.store.memory.recent("web"), [])
            await self.share(rounds=0)
            await self.rt.chat("main", "不保留", False)
            self.assertFalse(self.store.memory.recent("web"))
            self.assertEqual(self.store.memory.notes()[0]["text"], "长期保留")

    async def test_clearing_context_during_reply_cannot_repopulate_it(self):
        await self.share()

        async def respond(transport, request):
            await self.memory("clear", source="web")
            return completion(json.loads(request.content))

        with patch.object(httpx2.AsyncHTTPTransport, "handle_async_request", respond):
            await self.rt.chat("main", "正在回答", False)
        self.assertFalse(self.store.memory.recent("web"))

    async def test_voice_handoff_after_explicit_note_in_stream_mode(self):
        self.cfg.raw["keyword"] = ["小弟"]
        routes = self.cfg.raw["keyword_models"]
        routes["小欧"] = routes.pop("小欧 小欧")
        self.cfg.raw["stream"] = True
        await self.share()
        speaker = await self.connect()
        speaker.stop_if_xiaoai_is_playing = AsyncMock()
        speaker.do_tts = AsyncMock()
        replies = asyncio.Queue()
        sent = []

        async def respond(transport, request):
            payload = json.loads(request.content)
            sent.append(payload["messages"])
            return completion(payload)

        async def consume(stream):
            await replies.put("".join([part async for part in stream]))

        async def say(text):
            await speaker.last_record.put({"query": "小爱同学，" + text})
            return await asyncio.wait_for(replies.get(), 3)

        speaker.speak = consume
        with patch.object(httpx2.AsyncHTTPTransport, "handle_async_request", respond):
            self.assertIn("记住了", await say("小弟，请你记住我养了一只猫"))
            speaker.do_tts.assert_not_awaited()
            await say("小欧，起个名字")
            await say("小弟，再起一个")
            self.assertIn("已清空", await say("小欧，清空上下文"))
        self.assertEqual(len(sent), 2)
        self.assertIn("我养了一只猫", sent[0][-1]["content"])
        self.assertIn("起个名字", str(sent[1]))
        self.assertIn("[小欧]", str(sent[1]))
        self.assertFalse(self.store.memory.recent("voice"))
        self.assertEqual(len(self.store.memory.notes()), 1)
        self.assertEqual(self.store.summary()["voice"], 2)
