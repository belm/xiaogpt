"""Verify temporary AI playback levels without a physical speaker."""

import asyncio
import unittest
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from xiaogpt.config import Config
from xiaogpt.tts.volume import effective_volume, reply_volume
from xiaogpt.xiaogpt import MiGPT


class FakeSpeaker:
    def __init__(self, volume=58):
        self.volume = volume
        self.status = 0
        self.reads = 0
        self.writes = []

    async def player_get_status(self, device_id):
        self.reads += 1
        return {"status": self.status, "volume": self.volume}

    async def player_set_volume(self, device_id, level):
        self.writes.append(level)
        self.volume = level
        return True


class VolumeTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.speaker = FakeSpeaker()
        self.warn = Mock()

    def override(self, target=26):
        return reply_volume(self.speaker, "test", target, self.warn)

    def test_config_only_accepts_integer_percentages_or_none(self):
        for value in (True, False, "45", 1.5, -1, 101):
            with self.assertRaises(ValueError):
                Config(ai_volume=value)

    def test_local_schedule_across_midnight_and_same_day(self):
        config = Config(quiet_hours=dict(start="22:00", end="07:00", volume=20))

        def level(hour, minute=0):
            return effective_volume(config, datetime(2026, 12, 28, hour, minute))

        self.assertEqual(
            [level(21, 59), level(22), level(0), level(6, 59), level(7)],
            [None, 20, 20, 20, None],
        )
        config.ai_volume = 0
        self.assertEqual(level(23), 0)
        config.ai_volume = 50
        config.quiet_hours = dict(start="13:30", end="14:00", volume=0)
        self.assertEqual([level(13, 29), level(13, 30), level(14)], [50, 0, 50])

    async def test_follow_silent_and_unchanged_avoid_writes(self):
        for level in (None, 0):
            async with self.override(level):
                self.assertEqual(self.speaker.volume, 58)
        self.assertEqual(self.speaker.reads, 0)
        async with self.override(58):
            pass
        self.assertEqual(self.speaker.writes, [])
        self.warn.assert_not_called()

    async def test_restores_muted_speaker_after_playback_exception(self):
        self.speaker.volume = 0
        with self.assertRaises(RuntimeError):
            async with self.override():
                self.assertEqual(self.speaker.volume, 26)
                raise RuntimeError
        self.assertEqual(self.speaker.writes, [26, 0])

    async def test_manual_volume_change_wins(self):
        async with self.override():
            self.speaker.volume = 0
        self.assertEqual(self.speaker.writes, [26])
        self.assertEqual(self.speaker.volume, 0)

    async def test_missing_volume_skips_the_override(self):
        self.speaker.volume = None
        async with self.override():
            self.assertEqual(self.speaker.writes, [])
        self.assertEqual(self.speaker.writes, [])
        self.warn.assert_called_once()

    async def test_rejected_write_does_not_stop_the_reply(self):
        self.speaker.player_set_volume = AsyncMock(return_value=False)
        async with self.override():
            self.assertEqual(self.speaker.volume, 58)
        self.speaker.player_set_volume.assert_awaited_once_with("test", 26)
        self.warn.assert_called_once()

    async def test_restore_retries_a_transient_read_failure(self):
        async with self.override():
            self.speaker.player_get_status = AsyncMock(
                side_effect=[TimeoutError, {"volume": 26}]
            )
        self.assertEqual(self.speaker.writes, [26, 58])
        self.warn.assert_not_called()

    async def test_cancelled_write_can_still_reach_speaker(self):
        applied = asyncio.Event()
        write = self.speaker.player_set_volume

        async def delayed(device, level):
            await write(device, level)
            if level == 26:
                applied.set()
                await asyncio.Future()
            return True

        async def play():
            async with self.override():
                self.fail("Playback was cancelled")

        self.speaker.player_set_volume = delayed
        task = asyncio.create_task(play())
        await asyncio.wait_for(applied.wait(), 1)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertEqual(self.speaker.writes, [26, 58])

    async def test_prompt_and_all_chunks_share_one_override(self):
        bot = MiGPT(
            Config(keyword=["小欧"], mute_xiaoai=True, ai_volume=26, notice_delay_ms=0)
        )
        self.addAsyncCleanup(bot.close)
        bot.mina_service = self.speaker
        bot.stop_if_xiaoai_is_playing = AsyncMock()
        bot.last_record.get = AsyncMock(
            side_effect=[{"query": "放音乐"}, {"query": "小欧问好"}, StopAsyncIteration]
        )
        bot._chatbot_for = Mock(
            return_value=SimpleNamespace(config=bot.config, name="小欧")
        )
        heard = []

        async def say(text):
            heard.append((text, self.speaker.volume))

        async def answer(query, chatbot):
            yield "你好"
            bot.config.ai_volume = 0  # A save mid-reply only affects the next turn.
            yield "世界"

        async def synthesize(lang, stream):
            async for part in stream:
                await say(part)

        bot.do_tts = say
        bot.ask_gpt = answer
        bot.tts = SimpleNamespace(synthesize=synthesize)
        with self.assertRaises(StopAsyncIteration):
            await bot._listen()
        self.assertEqual(
            heard, [("正在问小欧，请耐心等待", 26), ("你好", 26), ("世界", 26)]
        )
        self.assertEqual(self.speaker.writes, [26, 58])


class AnnouncementTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.speaker = FakeSpeaker()
        bot = self.bot = MiGPT(Config(ai_volume=35))
        self.addAsyncCleanup(bot.close)
        bot.mina_service = self.speaker
        bot.polling_event.set()
        bot.do_tts = AsyncMock()
        bot.volume_warning = Mock()

    async def test_defer_during_conversations_music_or_unconfirmed_idle_state(self):
        bot = self.bot
        async with bot._speaking:
            self.assertEqual(await bot.announce("会话中"), "busy")
        bot.in_conversation = True
        self.assertEqual(await bot.announce("持续对话"), "busy")
        bot.in_conversation = False
        bot._followup.open("小弟", 10)
        self.assertEqual(await bot.announce("追问"), "busy")
        bot._followup.close()
        bot.polling_event.clear()
        self.assertEqual(await bot.announce("未就绪"), "busy")
        bot.polling_event.set()
        for status in (1, None, -1):
            self.speaker.status = status
            self.assertEqual(await bot.announce("播放状态"), "busy")
        bot.do_tts.assert_not_awaited()
        self.assertEqual(self.speaker.writes, [])

    async def test_incoming_turn_has_priority_even_during_setup(self):
        bot = self.bot
        setter = self.speaker.player_set_volume

        async def incoming(device_id, volume):
            bot.polling_event.clear()
            return await setter(device_id, volume)

        self.speaker.player_set_volume = incoming
        self.assertEqual(await bot.announce("提醒"), "busy")
        bot.do_tts.assert_not_awaited()
        self.assertEqual(self.speaker.volume, 58)

    async def test_reminders_and_answers_share_schedule_and_restore_volume(self):
        bot = self.bot
        bot.config.quiet_hours = dict(start="22:00", end="07:00", volume=12)

        async def dispatch(text):
            self.assertEqual(self.speaker.volume, 12)
            self.assertEqual(await bot.announce("另一条"), "busy")

        bot.do_tts.side_effect = dispatch
        with (
            patch("xiaogpt.tts.volume.datetime") as clock,
            patch("xiaogpt.xiaogpt.calculate_tts_elapse", return_value=0),
        ):
            clock.now.return_value = datetime(2026, 12, 28, 23)
            self.assertEqual(await bot.announce("提醒"), "done")
            bot.config.quiet_hours["volume"] = 0
            self.assertEqual(await bot.announce("已静音"), "muted")
        bot.do_tts.assert_awaited_once_with("提醒")
        self.assertEqual(self.speaker.writes, [12, 58])

    async def test_playback_failure_propagates_and_releases_speaker(self):
        self.bot.do_tts.side_effect = OSError
        with self.assertRaises(OSError):
            await self.bot.announce("提醒")
        self.assertFalse(self.bot._speaking.locked())
        self.assertEqual(self.speaker.writes, [35, 58])
