"""Exercise real model adapters with an offline transport and temporary grants."""

import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import httpx2
from republic.errors import APIConnectionError

from xiaogpt.admin import magpie
from xiaogpt.admin.memory import endpoint
from xiaogpt.admin.runtime import RecordedBot, Runtime
from xiaogpt.admin.settings import Invalid, Settings
from xiaogpt.admin.store import Store
from xiaogpt.voice import speech_hint

if __package__:
    from .test_bot import completion
else:
    from test_bot import completion


def blank(payload):
    if payload.get("stream"):
        return streamed(" ")
    return httpx2.Response(
        200, json={"choices": [{"message": {"role": "assistant", "content": " "}}]}
    )


def streamed(text, *, fail=False, delay=0):
    class Stream(httpx2.AsyncByteStream):
        async def __aiter__(self):
            delta = {"choices": [{"index": 0, "delta": {"content": text}}]}
            yield f"data: {json.dumps(delta)}\n\n".encode()
            if fail:
                raise httpx2.ReadError("connection interrupted")
            await asyncio.sleep(delay)
            yield b'data: {"choices":[{"index":0,"delta":{},"finish_reason":"stop"}]}\n\n'
            yield b"data: [DONE]\n\n"

    return httpx2.Response(
        200, headers={"content-type": "text/event-stream"}, stream=Stream()
    )


class FallbackTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        root = self.enterContext(tempfile.TemporaryDirectory())
        path = Path(root) / "settings.yaml"
        path.write_text(
            json.dumps(
                {
                    "hardware": "OH2P",
                    "keyword": ["小弟"],
                    "assistant_name": "小弟",
                    "api_base": "https://one.example/v1",
                    "model": "openai:first",
                    "api_format": "chat",
                    "prompt": "主助手提示",
                    "keyword_models": {
                        "小欧": {
                            "api_key_env": "OTHER",
                            "assistant_name": "小欧",
                            "api_base": "https://two.example/v1",
                            "model": "openai:second",
                            "prompt": "备用提示",
                        },
                    },
                }
            )
        )
        ring = SimpleNamespace(
            get_password=lambda _, base: "two" if "two." in base else "one"
        )
        self.settings = Settings(path, ring)
        self.store = Store(":memory:")
        self.addCleanup(self.store.db.close)
        self.memory = self.store.memory
        self.bot = RecordedBot(
            self.settings.config(),
            store=self.store,
            source="voice",
            settings=self.settings,
        )
        self.addAsyncCleanup(self.bot.close)
        self.memory.configure({"main": endpoint(self.bot.config.api_base)}, 5, True)
        self.hosts = []
        self.requests = []
        self.primary = blank
        self.backup = completion
        self.before_failure = None

        async def respond(_, request):
            data = json.loads(request.content)
            self.hosts.append(request.url.host)
            self.requests.append((data, request.headers["authorization"]))
            if request.url.host == "one.example":
                if self.before_failure:
                    await self.before_failure()
                return self.primary(data)
            return self.backup(data)

        self.enterContext(
            patch.object(httpx2.AsyncHTTPTransport, "handle_async_request", respond)
        )

    def grant(self, target="OTHER", owner="main"):
        self.settings.save(
            dict(
                action="fallback",
                id=owner,
                target=target,
                revision=self.settings.revision,
            )
        )

    async def ask(self, streaming=False, text="今天天气如何"):
        if streaming:
            return "".join([part async for part in self.bot.ask_stream(text)])
        return await self.bot.ask(text)

    async def test_explicit_grant_only_and_endpoint_changes_revoke(self):
        with self.assertRaises(Invalid):
            await self.ask()
        self.assertEqual(self.hosts, ["one.example"])
        self.grant()
        self.assertEqual(self.settings.public()["profiles"][0]["fallback"], "OTHER")
        self.settings.keys.clear()
        with self.assertRaises(Invalid):
            await self.ask()
        self.settings.reload_keys()
        for base in ("https://new.example/v1", "https://two.example/v1"):
            profile = self.settings.public()["profiles"][1]
            self.settings.keys[base] = "fixture"
            self.settings.save(
                {
                    **profile,
                    "base": base,
                    "action": "profile",
                    "revision": self.settings.revision,
                }
            )
            self.assertIsNone(self.settings.fallback(self.bot.config))
        self.assertEqual(self.hosts, ["one.example"] * 2)

    async def test_http_failure_uses_fresh_context_and_real_answerer_once(self):
        self.grant()
        self.memory.save_note("喜欢蓝色", "manual")
        self.primary = completion
        await self.ask(text="前一个问题")
        self.assertIs(self.bot.answered_by, self.bot.config)
        self.assertEqual(self.hosts, ["one.example"])
        self.primary = lambda _: httpx2.Response(
            400, json={"error": {"message": "unavailable"}}
        )
        self.assertEqual(await self.bot.ask("第二个问题", temperature=0.8), "ok")
        self.assertEqual(self.hosts, ["one.example", "one.example", "two.example"])
        self.assertIn("蓝色", str(self.requests[-2]))
        data, auth = self.requests[-1]
        self.assertEqual((auth, data["model"]), ("Bearer two", "second"))
        self.assertNotIn("temperature", data)
        self.assertEqual(
            data["messages"],
            [
                {"role": "system", "content": "备用提示\n" + speech_hint("第二个问题")},
                {"role": "user", "content": "第二个问题"},
            ],
        )
        self.assertEqual(self.bot.answered_by.profile_id, "OTHER")
        self.assertEqual(list(self.store.health.active), [("model", "main")])
        row = self.store.history()["items"][0]
        self.assertEqual(
            (row["assistant"], row["model"], row["fallback_from"]),
            ("小欧", "second", "小弟"),
        )
        self.assertEqual(self.bot.voice_record_id, row["id"])
        self.assertEqual(self.memory.public()["pending"], 1)
        self.primary = completion
        await self.ask(text="刚才谁回答的呢")
        self.assertFalse(self.store.health.active)
        self.assertIn("[小欧] ok", str(self.requests[-1]))
        await self.bot.ask("记住我喜欢绿色")
        self.assertIsNone(self.bot.answered_by)

    async def test_unshared_source_does_not_join_backup_memory(self):
        self.grant()
        target = self.settings.for_profile("OTHER")
        self.memory.configure({"OTHER": endpoint(target.api_base)}, 5, True)
        await self.ask()
        self.assertFalse(self.memory.public()["pending"])
        self.assertFalse(self.memory.recent("voice"))
        self.primary = completion
        await self.ask(text="还有呢")
        self.assertIn("今天天气如何", str(self.requests[-1]))

    async def test_empty_and_first_text_timeout_in_both_modes(self):
        self.grant()

        async def hang():
            await asyncio.Future()

        for before in (None, hang):
            self.before_failure = before
            for streaming in (False, True):
                with patch("xiaogpt.admin.fallback.FIRST_TEXT_TIMEOUT", 0.02):
                    answer = await self.ask(streaming)
                self.assertEqual(answer, "你好。今天不错！" if streaming else "ok")
                self.assertIsNotNone(self.bot.first_token_at)
                self.assertEqual(self.hosts[-2:], ["one.example", "two.example"])
        self.assertEqual(len(self.hosts), 8)
        self.assertFalse(self.memory.public()["pending"])

    async def test_never_replays_partial_or_spoken_text(self):
        self.grant()
        for text in ("半句话", "完整的句子。"):
            self.primary = lambda _: streamed(text, fail=True)
            yielded = []
            with self.assertRaises(APIConnectionError):
                async for part in self.bot.ask_stream("请讲一个故事"):
                    yielded.append(part)
            self.assertEqual(yielded, [text] if text.endswith("。") else [])
            self.assertIsNone(self.bot.answered_by)
        self.primary = lambda _: streamed("已经有字", delay=0.08)
        with patch("xiaogpt.admin.fallback.FIRST_TEXT_TIMEOUT", 0.04):
            self.assertEqual(await self.ask(True), "已经有字")
        self.assertEqual(self.hosts, ["one.example"] * 3)

    async def test_no_chain_when_target_also_has_backup(self):
        self.grant()
        self.grant(target="main", owner="OTHER")
        self.backup = blank
        with self.assertRaises(Invalid):
            await self.ask(True)
        self.assertEqual(self.hosts, ["one.example", "two.example"])
        row = self.store.history()["items"][0]
        self.assertEqual(
            (row["assistant"], row["fallback_from"], row["ok"]), ("小欧", "小弟", 0)
        )
        self.assertFalse(self.memory.public()["pending"])
        self.assertFalse(self.memory.recent("voice"))

    async def test_search_never_retries_without_sources_or_transfers_to_backup(self):
        self.grant()
        self.settings.raw["web_search"] = {
            "url": "https://search.example/mcp",
            "modes": {"main": "manual"},
        }
        result = magpie.Result("来源内容", ["https://source.example/"], 100)
        with patch.object(magpie, "search", return_value=result) as search:
            with self.assertRaises(Invalid):
                await self.ask(True, "联网搜索上海天气")
            self.assertEqual(self.hosts, ["one.example"])
            self.assertIn("来源内容", str(self.requests[-1]))
            search.side_effect = magpie.SearchError("没有查到资料。")
            self.assertEqual(await self.ask(True, "联网搜索杭州天气"), "没有查到资料。")
            self.assertEqual(self.hosts, ["one.example"])
            self.assertFalse(self.memory.recent("voice"))

    async def test_private_sensitive_and_local_commands_never_forward(self):
        self.grant()
        for text in (
            "这条别记住，今天天气如何",
            "密码是示例",
            "我的邮箱是 a@example.org",
        ):
            with self.assertRaises(Invalid):
                await self.ask(text=text)
        await self.bot.ask("记住我喜欢红色")
        await self.bot.ask("开启隐私模式")
        with self.assertRaises(Invalid):
            await self.ask(True)
        self.assertEqual(self.hosts, ["one.example"] * 4)
        self.primary = completion
        with patch("xiaogpt.bot.print") as output:
            await self.ask(True)
            await self.ask()
            output.assert_not_called()

    async def test_rechecks_authorization_privacy_and_interruption_before_handoff(self):
        for action in ("revoke", "replace", "privacy", "interrupt", "clear"):
            self.grant()
            interrupted = False
            self.bot.interrupted = lambda: interrupted

            async def change():
                nonlocal interrupted
                if action in ("revoke", "replace"):
                    self.grant(target="")
                    if action == "replace":
                        self.grant()
                elif action == "privacy":
                    self.store.privacy.set(True)
                    self.store.privacy.set(False)
                elif action == "interrupt":
                    interrupted = True
                else:
                    self.memory.clear("voice")

            self.before_failure = change
            with self.assertRaises(Invalid):
                await self.ask(True)
        self.assertEqual(self.hosts, ["one.example"] * 5)

    async def test_cancellation_never_starts_backup(self):
        self.grant()
        for streaming in (False, True):
            entered = asyncio.Event()

            async def wait():
                entered.set()
                await asyncio.Future()

            self.before_failure = wait
            task = asyncio.create_task(self.ask(streaming))
            await asyncio.wait_for(entered.wait(), 1)
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
        self.assertEqual(self.hosts, ["one.example"] * 2)

    async def test_web_runtime_routes_to_backup(self):
        self.grant()
        rt = Runtime(self.settings, self.store)
        self.addAsyncCleanup(rt.close)
        await rt.chat("main", "来自网页", True)
        self.assertEqual(rt.web_bots["main"].answered_by.assistant_name, "小欧")
        self.assertEqual(self.hosts, ["one.example", "two.example"])
        self.assertEqual(self.store.history()["items"][0]["source"], "web")
