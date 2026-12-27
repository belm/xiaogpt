import json
import os
import unittest
from unittest.mock import AsyncMock, Mock, patch

import httpx2

from xiaogpt.config import Config
from xiaogpt.keywords import KeywordMatcher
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
            notice_delay_ms=0,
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

    async def test_transcribed_names_preserve_original_question_and_route(self):
        self.enable_second_model()
        question = "3.14 和 3.141 哪个大？用 English 说，再说小鸥。"
        for keyword, variants in (
            (
                "小欧 小欧",
                ("小鸥小鸥", "晓欧、小殴", "小欧小哦", "小噢小O", "小 Ｏ，小 o"),
            ),
            ("小弟 小弟", ("小迪小地", "晓帝，小弟", "小 滴、小D", "小Ｄ小笛")),
        ):
            for prefix in variants:
                with self.subTest(prefix=prefix):
                    record = {"query": " 小爱同学！" + prefix + "，" + question}
                    self.assertEqual(
                        self.bot._route_question(record), (keyword, question)
                    )

    async def test_homophones_still_require_a_complete_prefix_and_question(self):
        self.enable_second_model()
        for query in (
            "小爱同学，小鸥，今天天气怎么样",
            "小D开灯",
            "小迪小鸥，打开空调",
            "小欧小弟，几点了",
            "小鸥小鸥！",
            "小爱同学 小迪、小D……",
            "播放小鸥小鸥的歌",
            "小度小度，开灯",
            "小爱小爱，开灯",
            "小奥小奥，开灯",
            "小爱同学，帮我调音量",
        ):
            with self.subTest(query=query):
                self.assertFalse(self.bot.need_ask_gpt({"query": query}))

    async def test_matching_modes_and_aliases_are_per_assistant(self):
        self.enable_second_model()
        self.bot.config.keyword_match = "exact"
        self.bot.config.keyword_aliases = ["小德 小德"]
        self.bot.config.keyword_models["小欧 小欧"]["keyword_aliases"] = ["小奥小奥"]
        for query, expected in (
            ("小迪小迪问好", ("", "")),
            ("小弟，小弟问好", ("小弟 小弟", "问好")),
            ("小德小德问好", ("小弟 小弟", "问好")),
            ("小鸥小欧问好", ("小欧 小欧", "问好")),
            ("小奥，小奥，问好", ("小欧 小欧", "问好")),
            ("小傲小傲问好", ("", "")),
        ):
            self.assertEqual(self.bot._route_question({"query": query}), expected)

    def test_auto_is_conservative_and_pinyin_can_be_enabled_explicitly(self):
        matcher = KeywordMatcher(["帮我", "请", "小欧"], {})
        for query in ("邦我查天气", "晴天", "小鸥问好"):
            self.assertIsNone(matcher.match(query))
        matcher = KeywordMatcher(["小欧"], {}, "pinyin")
        self.assertEqual(matcher.match("小鸥问好"), ("小欧", "问好", "pinyin"))

    def test_short_names_collapse_only_repetitions_at_the_start(self):
        m = KeywordMatcher(
            ["小欧"], {"小弟": {"keyword_match": "pinyin"}}, "pinyin", ["小奥"]
        )
        for phrase, name in (
            ("小爱同学，小欧小欧", "小欧"),
            ("小鸥、小奥 小O", "小欧"),
            ("小奥小欧", "小欧"),
            ("小D 小迪小弟", "小弟"),
        ):
            with self.subTest(phrase=phrase):
                self.assertEqual(m.classify(phrase + "！")[1], "empty")
                result = m.match(phrase + "，3.14 与 3 哪个大？请小欧回答。")
                self.assertEqual(result.keyword, name)
                self.assertEqual(result.question, "3.14 与 3 哪个大？请小欧回答。")
        for phrase in (
            "小欧小弟，问好",
            "小迪小欧",
            "小弟弟在做什么",
            "小爱同学 小弟弟",
        ):
            self.assertEqual(m.classify(phrase), (None, "rejected"))
        self.assertEqual(m.match("小弟，弟弟呢").question, "弟弟呢")
        self.assertEqual(m.match("小欧欧洲大吗").question, "欧洲大吗")
        self.assertEqual(
            KeywordMatcher(["帮我"], {}).match("帮我帮我妈妈写信").question,
            "帮我妈妈写信",
        )

    async def test_wake_diagnostics_only_count_once_on_consumption_and_never_include_text(
        self,
    ):
        self.bot.config = Config(keyword=["小弟"], wake_diagnostics=True)
        self.bot.voice_event = Mock()
        self.bot.need_ask_gpt({"query": "小弟弟的隐私"})
        self.bot.voice_event.assert_not_called()
        self.bot.last_record.get = AsyncMock(
            side_effect=[
                {"query": "小弟弟的隐私"},
                {"query": "小弟小弟"},
                {"query": "未匹配的内容"},
                StopAsyncIteration,
            ]
        )
        with self.assertRaises(StopAsyncIteration):
            await self.bot._listen()
        self.assertEqual(
            [c.args[0] for c in self.bot.voice_event.call_args_list],
            [{"kind": "wake", "method": m} for m in ("rejected", "empty", "unmatched")],
        )

    def test_longest_prefix_wins_and_ambiguous_yaml_does_not_guess(self):
        matcher = KeywordMatcher(["小欧"], {"小欧小欧": {}})
        self.assertEqual(matcher.match("小欧小鸥 问好"), ("小欧小欧", "问好", "pinyin"))
        matcher = KeywordMatcher(["小欧小欧"], {"小鸥小鸥": {}})
        self.assertTrue(matcher.conflict)
        self.assertIsNone(matcher.match("晓欧晓鸥问好"))
        self.assertEqual(matcher.match("小鸥小鸥问好"), ("小鸥小鸥", "问好", "exact"))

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
                {"query": "小爱同学，小迪 小弟，继续"},
                {"query": "小鸥小O，还记得吗"},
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
