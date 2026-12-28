"""Simulate Xiaomi transcripts, streamed answers and hardware replies offline."""

import asyncio
import json
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from xiaogpt.admin.settings import Invalid
from xiaogpt.admin.voice_settings import voice_public, voice_update
from xiaogpt.config import Config
from xiaogpt.tts import TetosFileTTS, TetosLiveTTS
from xiaogpt.xiaogpt import MiGPT


class VoiceSettingsTests(unittest.TestCase):
    def test_schedule_validation_rejects_malformed_and_ambiguous_times(self):
        raw = {}
        period = dict(start="22:00", end="07:00", volume=20)
        voice_update(raw, dict(quiet_hours=period))
        for invalid in (
            {},
            True,
            period | {"start": "9:00"},
            period | {"end": "24:00"},
            period | {"start": "08:60"},
            period | {"start": "07:00"},
            period | {"start": None},
            period | {"volume": False},
            period | {"volume": 101},
            period | {"extra": 1},
        ):
            with self.subTest(invalid=invalid):
                with self.assertRaises(Invalid):
                    voice_update(raw, dict(quiet_hours=invalid))
                self.assertEqual(raw["quiet_hours"], period)
        voice_update(raw, dict(quiet_hours=None))
        self.assertIsNone(voice_public(raw)["quiet_hours"])

    def test_defaults_partial_saves_and_strict_validation(self):
        raw = {}
        self.assertEqual(
            voice_public(raw),
            dict(
                followup_seconds=0,
                notice_delay_ms=1500,
                wake_diagnostics=False,
                brief_voice=True,
                health_notifications=True,
                quiet_hours=None,
            ),
        )
        voice_update(raw, dict(followup_seconds=30))
        voice_update(raw, dict(notice_delay_ms=-1))
        self.assertEqual(raw, dict(followup_seconds=30, notice_delay_ms=-1))
        saved = raw.copy()
        for invalid in (
            dict(followup_seconds=True),
            dict(followup_seconds=-1),
            dict(followup_seconds=121),
            dict(wake_diagnostics="on"),
            dict(brief_voice=1),
            dict(health_notifications="0"),
            dict(notice_delay_ms=1.5),
            dict(notice_delay_ms=30001),
            dict(notice_delay_ms=-2),
        ):
            with self.subTest(invalid=invalid):
                with self.assertRaises(Invalid):
                    voice_update(raw, invalid)
                self.assertEqual(raw, saved)
                with self.assertRaises(ValueError):
                    Config(**invalid)


class VoiceTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        config = Config(
            keyword=["小弟"],
            keyword_match="pinyin",
            assistant_name="小弟",
            keyword_models={"小欧": {"keyword_match": "pinyin"}},
            start_conversation="",
            end_conversation="",
            mute_xiaoai=True,
        )
        bot = self.bot = MiGPT(config)
        self.addAsyncCleanup(bot.close)
        bot.stop_if_xiaoai_is_playing = AsyncMock()
        bot.wakeup_xiaoai = AsyncMock(return_value=0)
        bot.do_tts = AsyncMock()
        bot.volume_warning = Mock()
        self.events = []
        bot.voice_event = self.events.append
        self.chats = []
        self.spoken = []
        self.assistant = SimpleNamespace(config=config, name="test")

        def select(keyword):
            self.chats.append(keyword)
            return self.assistant

        async def answer(query, chatbot):
            chatbot.first_token_at = time.monotonic()
            chatbot.voice_record_id = len(self.chats)
            yield "回答"

        async def speak(text):
            self.spoken.extend([part async for part in text])

        bot._chatbot_for = select
        bot.ask_gpt = answer
        bot.speak = speak

    async def say(self, text, at=None):
        await self.bot._handle_record(
            {"query": text, "time": int(time.time() * 1000) if at is None else at}
        )

    async def test_fresh_timed_questions_keep_the_selected_assistant_until_exit(self):
        await self.say("小欧，推荐晚饭")
        self.bot.wakeup_xiaoai.assert_not_awaited()
        await self.say("还有呢")
        self.assertEqual(self.chats, ["小欧"])
        self.bot.config.followup_seconds = 10
        for query in (
            "小鸥，推荐晚饭",
            "还有呢",
            "小弟，怎么做",
            "多久",
            "结束对话。",
            "继续",
        ):
            await self.say(query)
        self.assertEqual(self.chats, ["小欧", "小欧", "小欧", "小弟", "小弟"])
        self.assertEqual(self.bot.wakeup_xiaoai.await_count, 4)
        self.assertFalse(self.bot._followup.active)
        self.bot.do_tts.assert_not_awaited()

    async def test_no_implicit_question_when_wakeup_fails_or_expires(self):
        self.bot.config.followup_seconds = 10
        self.bot.wakeup_xiaoai.side_effect = [-1, False, None, OSError("private"), 0]
        for _ in range(4):
            await self.say("小欧，问好")
            self.assertFalse(self.bot._followup.active)
            await self.say("无授权")
        await self.say("小欧，问好")
        self.bot._followup.deadline = time.monotonic() - 1
        await self.say("超时")
        self.assertEqual(self.chats, ["小欧"] * 5)
        self.assertNotIn("private", str(self.bot.volume_warning.call_args_list))

    async def test_stop_phrase_and_toggle_during_device_acknowledgement(self):
        self.bot.config.followup_seconds = 15
        await self.say("小欧，给我个建议")
        self.assertTrue(self.bot.followup_status()["last"]["confirmed"])
        await self.say("谢谢，不用了。")
        self.assertFalse(self.bot.followup_status()["active"])
        self.assertEqual(len(self.chats), 1)

        async def delayed():
            self.bot.end_followup()
            return 0

        self.bot.wakeup_xiaoai.side_effect = delayed
        await self.say("小弟，怎么做")
        self.assertFalse(self.bot.followup_status()["active"])

    async def test_old_ambiguous_or_native_requests_disarm_the_window(self):
        self.bot.config.followup_seconds = 10
        for data in (
            {"query": "无时间戳"},
            {"query": "旧消息", "time": 1},
            {"query": "小爱同学，关灯", "time": int(time.time() * 1000)},
            {"query": "我的密码", "time": int(time.time() * 1000)},
            {"query": "小弟弟在做什么", "time": int(time.time() * 1000)},
            {"query": "小弟小弟", "time": int(time.time() * 1000)},
        ):
            await self.say("小欧，问好")
            if data.get("time", 0) > 1:
                data["time"] = self.bot._followup.opened_ms
            await self.bot._handle_record(data)
            self.assertFalse(self.bot._followup.active)
            await self.say("继续")
        self.assertEqual(self.chats, ["小欧"] * 6)

    async def test_explicit_continuous_mode_uses_last_assistant_and_respects_exit(self):
        self.bot.config.start_conversation = "进入对话"
        self.bot.config.end_conversation = "再见"
        for query in (
            "进入对话",
            "小欧 问好",
            "再来一个",
            "小弟 介绍水果",
            "然后呢",
            "再见",
            "继续",
        ):
            await self.say(query)
        self.assertEqual(self.chats, ["小欧", "小欧", "小弟", "小弟"])
        self.assertFalse(self.bot.in_conversation)

    async def test_unaddressed_local_commands_require_an_explicit_assistant(self):
        self.bot.config.followup_seconds = 10
        self.assistant.is_local_command = lambda q: q == "确认忘掉"
        await self.say("小欧，问好")
        await self.say("确认忘掉")
        self.bot.do_tts.assert_awaited_once()
        self.assertFalse(self.bot._followup.active)
        self.assertEqual(self.spoken, ["回答"])
        await self.say("小欧，确认忘掉")
        self.assertEqual(self.spoken, ["回答", "回答"])
        self.assertFalse(self.bot._followup.active)

    async def test_interrupted_continuous_mode_must_be_woken_again(self):
        self.bot.config.start_conversation = "进入对话"
        await self.say("进入对话")

        async def interrupt(stream):
            await anext(stream)
            self.bot.last_record.put_nowait({"query": "这轮不该转发"})

        self.bot.speak = interrupt
        await self.say("小欧，问好")
        self.assertEqual(self.events[0]["status"], "interrupted")
        await self.bot._handle_record(self.bot.last_record.get_nowait())
        self.assertEqual(self.chats, ["小欧"])
        self.assertFalse(self.bot.in_conversation)

    async def test_native_and_sensitive_phrases_also_close_manual_mode(self):
        self.bot.config.start_conversation = "进入对话"
        for text in ("我的验证码", "，小爱 同学，听歌", None):
            await self.say("进入对话")
            await self.say(text)
            self.assertFalse(self.bot.in_conversation)
        self.assertFalse(self.chats)

    async def test_private_replies_and_changing_privacy_stop_automatic_wakes(self):
        self.bot.config.followup_seconds = 10
        await self.say("小欧，问好")
        self.assistant.allow_followup = False
        await self.say("这句别记，推荐晚饭")
        self.assertEqual(self.spoken, ["回答", "回答"])
        self.assertFalse(self.bot._followup.active)
        self.assistant.allow_followup = True
        await self.say("小弟，问好")
        self.bot.allow_implicit = lambda: False
        await self.say("还有呢")
        self.assertEqual(len(self.spoken), 3)
        self.assertFalse(self.bot._followup.active)
        await self.say("小弟，私密提问")
        self.assertEqual(len(self.spoken), 4)
        self.assertFalse(self.bot._followup.active)

    async def test_notice_plays_only_for_slow_remote_answers_and_statistics_are_bounded(
        self,
    ):
        self.bot.config.notice_delay_ms = 5
        noticed = asyncio.Event()
        self.bot.do_tts.side_effect = lambda _: noticed.set()

        async def slow(query, chatbot):
            chatbot.first_token_at = time.monotonic()
            await noticed.wait()
            chatbot.voice_record_id = 41
            yield "回复"

        self.bot.ask_gpt = slow
        async with asyncio.timeout(2):
            await self.bot._handle_record({"query": "小弟，私密内容", "_poll_ms": 700})
        self.bot.do_tts.assert_awaited_once()
        event = self.events[0]
        self.assertEqual(
            (event["status"], event["poll_ms"], event["record_id"]), ("done", 700, 41)
        )
        self.assertLessEqual(event["first_token_ms"], event["first_sentence_ms"])
        self.assertLessEqual(event["first_sentence_ms"], event["total_ms"])
        self.assertNotIn("私密内容", str(self.events))
        self.bot.config.notice_delay_ms = 0
        self.assistant.is_local_command = lambda q: True
        await self.say("小弟，本地指令")
        self.bot.do_tts.assert_awaited_once()
        self.bot.config.ai_volume = 0
        self.assistant.is_local_command = lambda q: False
        await self.say("小弟，静音")
        self.assertEqual(self.events[-1]["status"], "muted")
        self.assertIsNone(self.events[-1]["first_sentence_ms"])
        self.bot.do_tts.assert_awaited_once()

    async def test_stream_flushes_first_sentence_even_if_model_completed(self):
        async def stream(*args):
            yield "第一句。"
            yield "第二句。"
            yield "第三句。"

        self.bot.config.stream = True
        self.assistant.ask_stream = stream
        del self.bot.ask_gpt
        await self.say("小欧，问好")
        self.assertEqual(self.spoken, ["第一句。", "第二句。第三句。"])
        self.assertFalse(self.events)  # No saved conversation, no answer statistics.
        self.bot.do_tts.assert_not_awaited()

    async def test_native_playback_rejection_is_observable(self):
        self.bot.config.followup_seconds = 10
        self.bot.mina_service = SimpleNamespace(
            account=None, text_to_speech=AsyncMock(return_value=False)
        )
        del self.bot.speak
        with patch("xiaogpt.xiaogpt.detect_language", return_value="zh"):
            await self.say("小弟，问好")
        self.assertEqual(self.events[0]["status"], "playback_error")
        self.bot.volume_warning.assert_called_once()
        self.bot.wakeup_xiaoai.assert_not_awaited()

    async def test_late_model_errors_remain_separate_from_playback_errors(self):
        async def partial(query, chatbot):
            chatbot.voice_record_id = 1
            yield "开头。"
            raise ValueError("secret")

        self.bot.ask_gpt = partial
        await self.say("小弟，问好")
        self.assertEqual(self.events[0]["status"], "model_error")
        self.assertNotIn("secret", str(self.bot.volume_warning.call_args_list))
        self.bot.do_tts.assert_awaited_once()

    async def test_timeout_stops_model_without_disclosing_its_exception(self):
        del self.bot.ask_gpt
        self.bot.config.stream = True

        async def hanging(*args):
            self.assistant.voice_record_id = 1
            await asyncio.Future()
            yield "unreachable"

        self.assistant.ask_stream = hanging
        with patch("xiaogpt.xiaogpt.MODEL_TIMEOUT", 0.01):
            async with asyncio.timeout(2):
                await self.say("小欧，问好")
        self.assertEqual(self.events[0]["status"], "timeout")
        self.assertFalse(self.bot.polling_event.is_set())
        self.assertIsNone(self.bot._stream_queue)

    async def test_interruption_stops_stream_while_waiting_for_first_sentence(self):
        del self.bot.ask_gpt
        self.bot.config.stream = True
        started = asyncio.Event()
        stopped = asyncio.Event()

        async def stream(*args):
            self.assistant.voice_record_id = 2
            started.set()
            try:
                await asyncio.Future()
                yield "不播报"
            finally:
                stopped.set()

        self.assistant.ask_stream = stream
        async with asyncio.timeout(2):
            task = asyncio.create_task(self.say("小弟，讲故事"))
            await started.wait()
            rec = {"query": "小欧，下一个", "time": self.bot.last_timestamp + 1}
            self.bot._get_last_query({"data": json.dumps({"records": [rec]})})
            await task
        self.assertTrue(stopped.is_set())
        self.assertEqual(self.events[0]["status"], "interrupted")
        self.bot.do_tts.assert_not_awaited()
        self.assertEqual(self.spoken, [])


class CustomSpeechTests(unittest.IsolatedAsyncioTestCase):
    def setup_tts(self, engine):
        # Exercise only the producer and playback, without starting an HTTP server.
        tts = engine.__new__(engine)
        tts.hostname = "localhost"
        tts.port = 8050
        tts.device_id = "speaker"
        tts.mina_service = SimpleNamespace(play_by_url=AsyncMock(return_value=False))
        return tts

    async def test_failed_audio_generation_ends_immediately(self):
        tts = self.setup_tts(TetosFileTTS)
        tts.make_audio_file = AsyncMock(side_effect=ValueError)

        async def stream():
            yield "回答"

        async with asyncio.timeout(1):
            with self.assertRaises(ValueError):
                await tts.synthesize("zh-", stream())
        tts.mina_service.play_by_url.assert_not_awaited()

    async def test_rejected_file_or_live_speech_cancels_a_running_worker(self):
        for engine in (TetosFileTTS, TetosLiveTTS):
            tts = self.setup_tts(engine)
            started = asyncio.Event()
            finished = asyncio.Event()

            async def stream():
                try:
                    yield "回答"
                    started.set()
                    await asyncio.Future()
                finally:
                    finished.set()

            async def play(*args, **kwargs):
                await started.wait()
                return False

            async def live(text_stream, lang):
                async for part in text_stream:
                    yield part.encode()

            tts.mina_service.play_by_url.side_effect = play
            tts.speaker = SimpleNamespace(live=live)
            tts.make_audio_file = AsyncMock(return_value=(Path("file.mp3"), 0.1))
            async with asyncio.timeout(1):
                with self.assertRaises(OSError):
                    await tts.synthesize("zh-", stream())
            self.assertTrue(finished.is_set())
