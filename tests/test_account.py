"""Exercise real HTTP login and reset paths with a temporary console."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from aiohttp.test_utils import TestServer, TestClient

from xiaogpt.admin.account import Account, COOKIE
from xiaogpt.admin.runtime import Runtime
from xiaogpt.admin.server import create_app
from xiaogpt.admin.settings import Settings
from xiaogpt.admin.store import Store


class ConsoleLoginTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name) / "config.yaml"
        path.write_text(
            "hardware: TEST\nkeyword: [test]\nmodel: openai:test\napi_base: https://one.example/v1\n"
        )
        self.store = Store(path.with_suffix(".db"))
        self.store.paused = True
        self.client = TestClient(
            TestServer(create_app(Runtime(Settings(path, None), self.store)))
        )
        await self.client.start_server()
        self.addAsyncCleanup(self.client.close)
        self.headers = {
            "X-XiaoGPT": "1",
            "Origin": str(self.client.make_url("/").origin()),
        }
        self.user = {"username": "tester", "password": "test-only input"}

    async def auth(self, action, status=200, **kw):
        r = await self.client.post(
            "/api/auth",
            json={**self.user, "action": action, **kw},
            headers=self.headers,
        )
        self.assertEqual(r.status, status, await r.text())
        return r

    async def check_access(self, status):
        for path in (
            "status",
            "memory",
            "history",
            "events",
            "analysis",
            "metrics",
            "planner",
            "backup",
        ):
            r = await self.client.get("/api/" + path, headers=self.headers)
            self.assertEqual(r.status, status)
            if status == 401:
                self.assertNotIn("one.example", await r.text())

    async def test_admin_and_logout(self):
        await self.check_access(401)
        for path in (
            "save",
            "control",
            "chat",
            "test",
            "delete",
            "memory",
            "recognize",
            "planner",
            "backup",
        ):
            self.assertEqual(
                (
                    await self.client.post(
                        "/api/" + path, headers=self.headers, json={}
                    )
                ).status,
                401,
            )
        self.assertIn("login.js", await (await self.client.get("/")).text())
        await self.auth("setup", 400, password="abc")
        r = await self.auth("setup")
        self.assertTrue(r.cookies[COOKIE]["httponly"])
        self.assertEqual(r.cookies[COOKIE]["samesite"], "Strict")
        await self.auth("setup", 400)
        await self.check_access(200)
        self.assertNotIn(self.user["password"], str(list(self.store.db.iterdump())))
        await self.auth("logout")
        await self.check_access(401)
        await self.auth("login", 400, username=None)
        await self.auth("login", 400, password="incorrect")
        await self.auth("login")
        await self.auth("change", 400, current="incorrect")
        await self.auth(
            "change",
            username="admin",
            current=self.user["password"],
            password="new test credential",
        )
        await self.check_access(200)
        await self.auth("logout")
        await self.auth("login", 400)
        await self.auth("login", username="admin", password="new test credential")
        self.store.db.execute("UPDATE administrator SET salt=randomblob(16)")
        await self.check_access(401)

    async def test_attempt_limit_and_session_expiry(self):
        await self.auth("setup")
        with patch("xiaogpt.admin.account.LIFETIME", 0):
            await self.auth("login")
        await self.check_access(401)
        for _ in range(5):
            await self.auth("login", 400, password="wrong")
        r = await self.auth("login", 400)
        self.assertIn("过多", (await r.json())["error"])

    async def test_no_remote_enrollment(self):
        from unittest.mock import Mock, AsyncMock
        from xiaogpt.admin.settings import Invalid

        request = Mock(
            method="POST",
            remote="remote",
            json=AsyncMock(return_value={**self.user, "action": "setup"}),
        )
        auth = Account(self.store.db)
        with self.assertRaises(Invalid):
            await auth.handle(request)
        self.assertIsNone(auth.account())
