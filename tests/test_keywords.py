import json
import os
import unittest
from unittest.mock import AsyncMock, patch

import httpx2

from xiaogpt.config import Config
from xiaogpt.xiaogpt import MiGPT


class KeywordTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.bot = MiGPT(
            Config(
                keyword=["小弟 小弟"],
                start_conversation="",
                end_conversation="",
                change_prompt_keyword=[],
            )
        )
        self.addAsyncCleanup(self.bot.close)

    async def test_speech_recognition_pauses(self):
        for prefix in (
            "小弟小弟",
            "小弟 小弟 ",
            "小弟，小弟，",
            "小弟、 小弟。",
            " 小爱同学，小弟, 小弟！",
        ):
            with self.subTest(prefix=prefix):
                record = {"query": prefix + "请解释，什么是彩虹？"}
                self.assertTrue(self.bot.need_ask_gpt(record))
                self.assertEqual(self.bot._question(record), "请解释，什么是彩虹？")

    async def test_only_explicit_questions_interrupt_xiaoai(self):
        for query in (
            "",
            "小弟",
            "小弟小弟！",
            "请解释彩虹",
            "帮我放音乐",
            "小欧小欧，解释彩虹",
            "小弟小欧，解释彩虹",
            "你知道小弟小弟吗",
            "开始持续对话",
            "更改提示词",
        ):
            with self.subTest(query=query):
                self.assertFalse(self.bot.need_ask_gpt({"query": query}))

    async def test_default_conversation_still_works(self):
        self.bot.config = Config()
        self.assertEqual(self.bot._question({"query": "帮我想个名字"}), "想个名字")
        self.bot.in_conversation = True
        self.assertEqual(self.bot._question({"query": "还有吗"}), "还有吗")
        self.assertFalse(self.bot.need_ask_gpt({"query": "小爱同学"}))

    def enable_second_model(self):
        self.bot.config = Config(
            keyword=["小弟 小弟"],
            model="openai:first",
            api_base="https://first.example/v1",
            api_key="first-secret",
            api_format="chat",
            assistant_name="小弟",
            keyword_models={
                "小欧 小欧": {
                    "model": "openai:second",
                    "api_base": "https://second.example/v1",
                    "api_key_env": "SECOND_API_KEY",
                    "assistant_name": "小欧",
                },
            },
            start_conversation="",
            end_conversation="",
            mute_xiaoai=True,
        )

    async def test_second_keyword_is_explicit(self):
        self.enable_second_model()
        for phrase in ("小欧小欧", "小欧 小欧，", "小爱同学，小欧、小欧！"):
            record = {"query": phrase + "解释彩虹"}
            self.assertTrue(self.bot.need_ask_gpt(record))
            self.assertEqual(
                self.bot._route_question(record), ("小欧 小欧", "解释彩虹")
            )
        for query in (
            "小欧小欧！",
            "小欧，解释彩虹",
            "你认识小欧小欧吗",
            "小弟小欧，播放音乐",
        ):
            self.assertFalse(self.bot.need_ask_gpt({"query": query}))

    async def test_missing_key_never_uses_primary_credentials(self):
        self.enable_second_model()
        with patch.dict(os.environ, {"SECOND_API_KEY": "", "OPENAI_API_KEY": "other"}):
            with self.assertRaisesRegex(ValueError, "SECOND_API_KEY"):
                self.bot._chatbot_for("小欧 小欧")
            self.assertEqual(self.bot.chatbot.config.api_key, "first-secret")

    @patch.dict(os.environ, {"SECOND_API_KEY": "second-secret"})
    async def test_alternating_questions_use_separate_endpoints_and_histories(self):
        self.enable_second_model()
        calls = []

        async def respond(transport, request):
            body = json.loads(request.content)
            calls.append(
                (
                    str(request.url),
                    request.headers["authorization"],
                    body["model"],
                    [m["content"] for m in body["messages"] if m["role"] != "system"],
                )
            )
            return httpx2.Response(
                200,
                json={
                    "choices": [{"message": {"role": "assistant", "content": "收到"}}],
                },
            )

        class Done(Exception):
            pass

        self.bot.init_all_data = AsyncMock()
        self.bot.poll_latest_ask = AsyncMock()
        self.bot.stop_if_xiaoai_is_playing = AsyncMock()
        self.bot.do_tts = AsyncMock()
        self.bot.last_record.get = AsyncMock(
            side_effect=[
                {"query": "请播放音乐"},
                {"query": "小弟小弟，苹果"},
                {"query": "小欧，小欧，樱桃"},
                {"query": "小爱同学，小弟 小弟，继续"},
                {"query": "小欧小欧，还记得吗"},
                Done(),
            ]
        )

        async def consume(stream):
            return [part async for part in stream]

        self.bot.speak = consume
        with patch.object(httpx2.AsyncHTTPTransport, "handle_async_request", respond):
            with self.assertRaises(Done):
                await self.bot.run_forever()
        first = (
            "https://first.example/v1/chat/completions",
            "Bearer first-secret",
            "first",
        )
        second = (
            "https://second.example/v1/chat/completions",
            "Bearer second-secret",
            "second",
        )
        self.assertEqual(
            calls,
            [
                (*first, ["苹果"]),
                (*second, ["樱桃"]),
                (*first, ["苹果", "收到", "继续"]),
                (*second, ["樱桃", "收到", "还记得吗"]),
            ],
        )
        self.assertEqual(self.bot.stop_if_xiaoai_is_playing.await_count, 4)
        self.assertEqual(
            [call.args[0] for call in self.bot.do_tts.await_args_list],
            ["正在问小弟，请耐心等待", "正在问小欧，请耐心等待"] * 2,
        )
