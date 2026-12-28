import asyncio
import unittest
from unittest.mock import AsyncMock, patch

from xiaogpt.admin.health import COOLDOWN
from xiaogpt.admin.store import Store


class AlertTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.store = Store(":memory:")
        self.addCleanup(self.store.db.close)
        self.health = self.store.health
        self.health.configure(True)
        self.notify = self.enterContext(
            patch("xiaogpt.admin.health.notify", new_callable=AsyncMock)
        )

    async def test_deduplicate_recover_and_limit_by_kind(self):
        h = self.health
        task = asyncio.create_task(h.run())
        try:
            for _ in range(3):
                h.report("login", True)
            await asyncio.sleep(0)
            self.notify.assert_awaited_once_with("login")
            h.report("login", False)
            self.assertFalse(h.public([]))
            h.report("login", True)
            await asyncio.sleep(0)
            self.assertEqual(self.notify.await_count, 1)
            h.sent["login"] -= COOLDOWN
            h.report("login", False)
            h.report("login", True)
            await asyncio.sleep(0)
            self.assertEqual(self.notify.await_count, 2)
            h.configure(False)
            h.report("memory", True)
            await asyncio.sleep(0)
            self.assertEqual(self.notify.await_count, 2)
            self.assertEqual(len(h.public([])), 2)
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    async def test_no_raw_errors_and_no_alert_on_interrupt(self):
        with self.assertRaises(asyncio.CancelledError), self.health.track_model("main"):
            raise asyncio.CancelledError
        self.assertFalse(self.health.public([]))
        with self.assertRaises(TimeoutError), self.health.track_model("main"):
            raise TimeoutError("private body")
        self.assertEqual(self.health.pending, {"model"})
        self.assertNotIn(
            "private body", str(self.health.public([])) + str(self.store.events())
        )
