"""Verify temporary AI playback levels without a physical speaker."""

import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

from xiaogpt.config import Config
from xiaogpt.tts.volume import reply_volume
from xiaogpt.xiaogpt import MiGPT


class FakeSpeaker:
    def __init__(self, volume=58):
        self.volume = volume
        self.reads = 0
        self.writes = []

    async def player_get_status(self, device_id):
        self.reads += 1
        return {"volume": self.volume}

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
        bot = MiGPT(Config(keyword=["小欧"], mute_xiaoai=True, ai_volume=26))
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
