"""Use synthetic Mac wall times and an isolated speaker for all schedules."""

import asyncio
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from xiaogpt.admin.planner import Planner
from xiaogpt.admin.settings import Invalid
from xiaogpt.admin.store import Store


class PlannerTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "planner.db"
        self.open()
        self.now = datetime(2026, 12, 25, 8, 0, 20)
        clock = patch("xiaogpt.admin.planner._now", side_effect=lambda: self.now)
        clock.start()
        self.addCleanup(clock.stop)
        self.announce = AsyncMock(return_value="done")
        self.runtime = SimpleNamespace(
            settings=SimpleNamespace(raw={}),
            speaker=SimpleNamespace(last_poll_at=1, announce=self.announce),
        )
        self.data = {
            "action": "save",
            "kind": "reminder",
            "title": "带雨伞",
            "repeat": "once",
            "due": "2026-12-25T08:01:00",
        }

    def open(self):
        self.store = Store(self.path)
        self.addCleanup(self.store.db.close)
        self.planner = Planner(self.store)

    def item(self):
        return self.planner.public()["items"][0]

    def test_voice_queries_cancellation_and_private_mode(self):
        self.assertIsNone(self.planner.command("天气怎么样"))
        self.assertIn("五分钟后", self.planner.command("明天提醒我"))
        self.assertIn(
            "今天这个时间已过", self.planner.command("今天早上七点提醒我取快递")
        )
        self.assertIn("8点5分", self.planner.command("五分钟后提醒我喝水"))
        self.assertEqual(self.item()["due"], "2026-12-25T08:05:20")
        self.assertIn("15点30分", self.planner.command("明天下午三点半，提醒我买菜。"))
        self.assertIn("取快递", self.planner.command("提醒我后天09:20取快递"))
        reply = self.planner.command("明天有哪些日程？")
        self.assertIn("买菜", reply)
        self.assertNotIn("取快递", reply)
        self.assertIn("多条", self.planner.command("取消提醒"))
        self.assertIn("已暂停", self.planner.command("取消喝水的提醒"))
        self.assertIn("已暂停", self.planner.command("取消刚才的提醒"))
        self.assertIn("买菜", self.planner.command("查看所有提醒"))
        self.assertIn("隐私", self.planner.command("10分钟后提醒我吃饭", private=True))
        self.assertIn(
            "隐私", self.planner.command("十分钟后提醒我吃饭，这段话不要记录")
        )
        self.assertIn("隐私", self.planner.command("十分钟后提醒我更改密码"))
        self.store.privacy.set(True)
        self.assertIn("隐私", self.planner.command("明天有哪些日程"))
        with self.assertRaises(Invalid):
            self.planner.update(self.data)
        self.assertEqual(len(self.planner.public()["items"]), 3)
        self.assertFalse(self.store.history()["items"])
        self.assertNotIn("买菜", str(self.store.events()))

    def test_voice_recurring_relative_and_error_cases(self):
        for text, expected in (
            ("请在半个小时后提醒我散步", "2026-12-25T08:30:20"),
            ("一小时零五分钟后提醒我复习", "2026-12-25T09:05:20"),
            ("明晚八点一刻提醒我练琴", "2026-12-26T20:15:00"),
            ("每个工作日上午八点提醒我浇水", "2026-12-28T08:00:00"),
            ("每天七点播报早安", "2026-12-26T07:00:00"),
            ("帮我设置一个提醒，今天中午十二点吃饭", "2026-12-25T12:00:00"),
            ("新增日程，后天上午九点一刻去图书馆", "2026-12-27T09:15:00"),
            ("明天上午8点15提醒我晨练", "2026-12-26T08:15:00"),
        ):
            self.assertTrue(self.planner.recognizes(text))
            self.planner.command(text)
            self.assertIn(
                expected, [row["due"] for row in self.planner.public()["items"]]
            )
        count = len(self.planner.public()["items"])
        for text in (
            "明天25:00提醒我吃饭",
            "明天三点六十分提醒我吃饭",
            "零分钟后提醒我喝水",
            "下周一中午提醒我散步",
            "明天八点提醒我记录密码",
            "每天早晨七点播报",
        ):
            self.assertTrue(self.planner.command(text))
        self.assertEqual(len(self.planner.public()["items"]), count)

    def test_edit_pause_resume_delete_and_time_validation(self):
        for patch_data in (
            {"due": "2026-12-25T08:00:00"},
            {"due": "2026-02-30T08:00:00"},
            {"due": None},
            {"repeat": "holidays"},
            {"kind": "invalid"},
            {"title": "a" * 101},
            {"title": "https://example.test"},
            {"title": "验证码"},
            {"title": "第一行\n第二行"},
            {"id": True},
        ):
            with self.subTest(patch_data=patch_data), self.assertRaises(Invalid):
                self.planner.update({**self.data, **patch_data})
        self.planner.update(self.data)
        row = self.item()
        self.planner.update({**row, "action": "save", "title": "散步"})
        self.assertEqual(self.item()["title"], "散步")
        with self.assertRaises(Invalid):
            self.planner.update({**row, "action": "delete"})
        self.planner.update({**self.item(), "action": "pause"})
        self.assertFalse(self.item()["enabled"])
        self.planner.update({**self.item(), "action": "resume"})
        self.assertTrue(self.item()["enabled"])
        self.planner.update({**self.item(), "action": "delete"})
        self.assertFalse(self.planner.public()["items"])

    async def test_restart_busy_speaker_and_only_one_delivery(self):
        self.planner.update(self.data)
        await self.planner.tick(self.runtime)
        self.announce.assert_not_awaited()
        self.store.db.close()
        self.open()
        self.now += timedelta(minutes=1)
        self.announce.side_effect = ["busy", "done"]
        await self.planner.tick(self.runtime)
        self.assertTrue(self.item()["enabled"])
        await asyncio.gather(
            self.planner.tick(self.runtime), self.planner.tick(self.runtime)
        )
        self.assertEqual(self.announce.await_count, 2)
        self.announce.assert_awaited_with("提醒你，带雨伞")
        self.assertEqual(self.item()["result"], "done")
        self.assertFalse(self.item()["enabled"])
        self.store.db.close()
        self.open()
        await self.planner.tick(self.runtime)
        self.assertEqual(self.announce.await_count, 2)
        self.assertNotIn("带雨伞", str(self.store.events()))

    async def test_weekdays_expiry_and_disabled_announcements(self):
        self.planner.update({**self.data, "repeat": "weekdays"})
        self.now += timedelta(minutes=1)
        self.store.paused = True
        await self.planner.tick(self.runtime)
        self.assertEqual(self.item()["result"], "skipped")
        self.assertEqual(self.item()["due"], "2026-12-28T08:01:00")
        self.store.paused = False
        self.store.privacy.set(True)
        self.now += timedelta(days=3)
        await self.planner.tick(self.runtime)
        self.assertEqual(self.item()["result"], "skipped")
        self.store.privacy.set(False)
        self.now += timedelta(days=1, minutes=10)
        await self.planner.tick(self.runtime)
        self.assertEqual(self.item()["result"], "missed")
        self.announce.assert_not_awaited()
        self.now += timedelta(days=1, minutes=-10)
        self.announce.return_value = "muted"
        await self.planner.tick(self.runtime)
        self.assertEqual(self.item()["result"], "muted")
        self.assertEqual(self.item()["due"], "2026-12-31T08:01:00")
        self.announce.side_effect = RuntimeError("private")
        self.now += timedelta(days=1)
        await self.planner.tick(self.runtime)
        self.assertEqual(self.item()["result"], "error")
        self.assertNotIn("private", str(self.store.events()))
        self.assertNotIn("带雨伞", str(self.store.events()))

    async def test_restart_catches_up_only_current_workday_within_grace(self):
        self.planner.update(self.data)
        self.planner.command("每个工作日上午八点零二分提醒我浇水")
        self.store.db.close()
        self.open()
        self.now += timedelta(days=3, minutes=3)
        await self.planner.tick(self.runtime)
        self.announce.assert_awaited_once_with("提醒你，浇水")
        repeating, expired = self.planner.public()["items"]
        self.assertEqual(repeating["due"], "2026-12-29T08:02:00")
        self.assertEqual(repeating["previous"], "2026-12-28T08:02:00")
        self.assertEqual(expired["result"], "missed")
        await self.planner.tick(self.runtime)
        self.announce.assert_awaited_once()

    async def test_mute_at_scheduled_time_or_delivery_prevents_late_audio(self):
        self.runtime.settings.raw = {
            "quiet_hours": {"start": "22:00", "end": "08:02", "volume": 0},
            "ai_volume": 15,
        }
        self.planner.update(self.data)
        self.now += timedelta(minutes=2)
        await self.planner.tick(self.runtime)
        self.assertEqual(self.item()["result"], "muted")
        self.planner.command("晚上九点五十九分提醒我关窗")
        self.now = self.now.replace(hour=22, minute=0)
        await self.planner.tick(self.runtime)
        self.assertEqual(self.item()["result"], "muted")
        self.runtime.settings.raw["quiet_hours"]["volume"] = 12
        self.runtime.settings.raw["ai_volume"] = 0
        self.planner.command("一分钟后提醒我洗漱")
        self.now += timedelta(minutes=1)
        await self.planner.tick(self.runtime)
        self.assertEqual(self.item()["result"], "muted")
        self.announce.assert_not_awaited()

    async def test_daily_local_brief_and_free_text_broadcast(self):
        self.planner.command("每天早上九点播报今日日程")
        self.planner.command("十点提醒我散步")
        self.planner.command("每天十一点播报准备午餐")
        self.planner.command("明天下午三点提醒我开会")
        self.now = self.now.replace(hour=9)
        await self.planner.tick(self.runtime)
        spoken = self.announce.await_args.args[0]
        self.assertIn("星期五", spoken)
        self.assertIn("散步", spoken)
        self.assertIn("准备午餐", spoken)
        self.assertNotIn("开会", spoken)
        self.now = self.now.replace(hour=11)
        await self.planner.tick(self.runtime)
        await self.planner.tick(self.runtime)
        self.announce.assert_awaited_with("准备午餐")
        self.assertIn(
            "2026-12-26T09:00:00", [i["due"] for i in self.planner.public()["items"]]
        )

    async def test_interrupted_dispatch_and_disconnected_speaker(self):
        self.planner.update(self.data)
        self.now += timedelta(minutes=1)
        with patch.object(self.runtime, "speaker", None):
            await self.planner.tick(self.runtime)
        self.assertTrue(self.item()["enabled"])

        async def interrupt(text):
            with self.assertRaises(Invalid):
                self.planner.update({**self.item(), "action": "delete"})
            raise asyncio.CancelledError

        self.announce.side_effect = interrupt
        with self.assertRaises(asyncio.CancelledError):
            await self.planner.tick(self.runtime)
        self.store.db.close()
        self.open()
        await self.planner.tick(self.runtime)
        self.assertEqual(self.item()["result"], "interrupted")
        self.announce.assert_awaited_once()
