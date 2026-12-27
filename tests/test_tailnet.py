import os
import unittest
from unittest.mock import AsyncMock, Mock, patch

from aiohttp import web
from aiohttp.test_utils import make_mocked_request

from xiaogpt.admin.server import guard
from xiaogpt.admin.tailnet import TAILNET_KEY, Tailnet, addresses, bypass_model_proxy


def node(address, user=42, tags=None):
    return {
        "UserID": user,
        "TailscaleIPs": ["fd7a:115c:a1e0::1", address],
        "Tags": tags,
    }


HOST = "100.101.102.1"
PHONE = "100.101.102.2"
STATUS = {
    "BackendState": "Running",
    "Self": node(HOST),
    "Peer": {
        "phone": node(PHONE),
        "other": node("100.101.102.3", user=43),
        "server": node("100.101.102.4", tags=["tag:server"]),
        "lan": node("192.168.1.42"),
    },
}


class TailnetTests(unittest.IsolatedAsyncioTestCase):
    @patch.dict(os.environ, {"NO_PROXY": "localhost", "no_proxy": "127.0.0.1"})
    def test_proxy_exclusions_come_from_the_private_model_address(self):
        bypass_model_proxy("https://api.example/v1")
        bypass_model_proxy("http://192.168.1.2:8080/")
        self.assertEqual(os.environ["NO_PROXY"], "localhost")
        for _ in range(2):
            bypass_model_proxy(f"http://{HOST}:8080/v1")
        for key in ("NO_PROXY", "no_proxy"):
            self.assertEqual(os.environ[key], f"{HOST},localhost,127.0.0.1")

    def test_only_personal_devices_and_tailnet_addresses(self):
        self.assertEqual(addresses(STATUS, 42), (HOST, {HOST, PHONE}))
        for status in (
            {},
            {**STATUS, "BackendState": "Stopped"},
            {**STATUS, "Self": node(HOST, user=43)},
            {**STATUS, "Self": node("0.0.0.0")},
            {**STATUS, "Self": node("192.168.1.3")},
            {**STATUS, "Self": node(HOST, tags=["tag:server"])},
        ):
            self.assertEqual(addresses(status, 42), (None, set()))

    @patch("xiaogpt.admin.tailnet._status")
    @patch("xiaogpt.admin.tailnet.web.TCPSite")
    async def test_recovery_revocation_and_rebinding(self, site, status):
        net = Tailnet(42)
        runner = Mock()
        site.return_value = AsyncMock()
        status.return_value = STATUS
        site.return_value.start.side_effect = [OSError(), None, None]
        await net.refresh(runner, 17321)
        self.assertIsNone(net.host)
        await net.refresh(runner, 17321)
        self.assertTrue(net.permits(HOST, PHONE))
        status.return_value = {**STATUS, "Peer": {}}
        await net.refresh(runner, 17321)
        self.assertFalse(net.permits(HOST, PHONE))
        self.assertEqual(site.call_count, 2)
        status.side_effect = FileNotFoundError()
        await net.refresh(runner, 17321)
        self.assertIsNone(net.host)
        self.assertEqual(site.return_value.stop.await_count, 2)
        status.side_effect = None
        status.return_value = {**STATUS, "Self": node("100.101.102.5")}
        await net.refresh(runner, 17321)
        site.assert_called_with(runner, "100.101.102.5", 17321)
        self.assertTrue(net.permits("100.101.102.5", PHONE))
        self.assertFalse(net.permits(HOST, PHONE))

    async def test_socket_peer_and_same_origin_required(self):
        app = web.Application()
        net = Tailnet(42)
        net.host, net.allowed = addresses(STATUS, 42)
        app[TAILNET_KEY] = net
        headers = {
            "Host": f"{HOST}:17321",
            "Origin": f"http://{HOST}:17321",
            "Content-Type": "application/json",
            "X-XiaoGPT": "1",
            "X-Forwarded-For": PHONE,
        }
        handler = AsyncMock(return_value=web.Response())

        async def request(remote=PHONE, **changes):
            t = Mock()
            t.get_extra_info.side_effect = {
                "peername": (remote, 44444),
                "sockname": (HOST, 17321),
            }.get
            req = make_mocked_request(
                "POST", "/api/save", {**headers, **changes}, app=app, transport=t
            )
            return await guard(req, handler)

        self.assertEqual((await request()).status, 200)
        for changes in (
            {"remote": "100.101.102.3"},
            {"remote": "192.168.1.3"},
            {"Host": "localhost:17321"},
            {"Origin": "http://127.0.0.1:17321"},
        ):
            with self.assertRaises(web.HTTPForbidden):
                await request(**changes)
        handler.assert_awaited_once()
