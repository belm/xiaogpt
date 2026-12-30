"""Exercise the Magpie HTTP exchange entirely on a temporary loopback server."""

import asyncio
import json
import unittest
from unittest.mock import patch

from aiohttp import web
from aiohttp.test_utils import TestServer

from xiaogpt.admin import magpie
from xiaogpt.admin.settings import Invalid, search_url
from xiaogpt.admin.web_search import term_for


class SearchIntentTests(unittest.TestCase):
    def test_explicit_auto_and_negative_instructions(self):
        for prefix in (
            "联网搜索，",
            "上网查一下",
            "请帮我搜一下",
            "麻烦你查查",
            "搜索 ",
        ):
            with self.subTest(prefix=prefix):
                self.assertEqual(
                    term_for(prefix + "故宫开放时间？", "manual"), "故宫开放时间"
                )
                self.assertIsNone(term_for(prefix + "故宫开放时间？", "off"))
        for query in ("今天杭州天气如何", "最新新闻", "现在金价多少", "最近发布了什么"):
            self.assertEqual(term_for(query, "auto"), query)
            self.assertIsNone(term_for(query, "manual"))
        for query in (
            "不用联网，今天杭州天气如何",
            "帮我搜一下故宫，但不要联网",
            "不需要搜索，最近发布了什么",
            "记住我喜欢看最新新闻",
            "我今天的日程",
            "今天讲个故事",
            "搜索引擎是什么",
            "上网课要准备什么",
            "联网失败怎么办",
            "网上购物安全吗",
            "我的行程和天气预报",
        ):
            self.assertIsNone(term_for(query, "auto"), query)
        self.assertEqual(term_for("上网查一下下周的天气", "manual"), "下周的天气")

    def test_plaintext_allowed_only_on_loopback_or_tailnet(self):
        for url in (
            "http://100.64.1.20:3333/mcp",
            "http://127.0.0.1:8123/",
            "https://search.example/mcp",
        ):
            self.assertEqual(search_url(url), url)
        for url in (
            "http://public.example/",
            "file:///tmp/test",
            "https://user:test@example.org",
            "https://example.org/?key=abc",
            "https://example.org/#secret",
            "http://100.128.0.1",
            "https://example.org:0/",
            "https://example.org\\else",
            "https://example.org\n",
        ):
            with self.assertRaises(Invalid, msg=url):
                search_url(url)


class MagpieTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.requests = []
        self.text = (
            "周一闭馆。[web:0]\n\nSources:\n"
            "- https://a.example/visit?utm_source=other — https://a.example/visit\n"
            "- https://b.example/item?id=4#open"
        )
        self.result = None
        self.status = 200
        self.sse = False
        self.allowed = True

        async def handler(request):
            data = await request.json()
            self.requests.append((data, request.headers))
            if self.status != 200:
                return web.Response(
                    status=self.status, headers={"Location": "/else"}, text="sensitive"
                )
            match data["method"]:
                case "initialize":
                    return web.json_response(
                        dict(
                            jsonrpc="2.0",
                            id=data["id"],
                            result={
                                "protocolVersion": "2025-06-18",
                                "capabilities": {"tools": {}},
                            },
                        ),
                        headers={"Mcp-Session-Id": "session-123"},
                    )
                case "notifications/initialized":
                    return web.Response(status=202)
                case "tools/call":
                    reply = dict(
                        jsonrpc="2.0",
                        id=data["id"],
                        result=self.result
                        or {
                            "content": [{"type": "text", "text": self.text}],
                            "isError": False,
                        },
                    )
                    if self.sse:
                        return web.Response(
                            content_type="text/event-stream",
                            text=(
                                ': keepalive\n\ndata: {"method":"notifications/progress"}\n\n'
                                "event: message\ndata: " + json.dumps(reply) + "\n\n"
                            ),
                        )
                    return web.json_response(reply)
                case _:
                    raise AssertionError

        app = web.Application()
        app.router.add_post("/mcp", handler)
        server = TestServer(app)
        await server.start_server()
        self.addAsyncCleanup(server.close)
        self.url = str(server.make_url("/mcp"))

    async def search(self):
        return await magpie.search(
            self.url, "sample-search-token", "国博开放时间", lambda: self.allowed
        )

    async def test_session_and_sources(self):
        result = await self.search()
        self.assertEqual(result.text, "周一闭馆。")
        self.assertEqual(
            result.sources,
            ["https://a.example/visit", "https://b.example/item?id=4#open"],
        )
        self.assertNotIn("周一", str(result.public()))
        self.assertEqual(
            [r[0]["method"] for r in self.requests],
            ["initialize", "notifications/initialized", "tools/call"],
        )
        self.assertNotIn("id", self.requests[1][0])
        for body, headers in self.requests:
            self.assertEqual(headers["Authorization"], "Bearer sample-search-token")
            self.assertNotIn("sample-search-token", str(body))
            if body["method"] != "initialize":
                self.assertEqual(headers["Mcp-Session-Id"], "session-123")
                self.assertEqual(headers["MCP-Protocol-Version"], "2025-06-18")
        call = self.requests[-1][0]["params"]
        self.assertEqual(
            call,
            {
                "name": "web_search",
                "arguments": {
                    "query": "国博开放时间",
                    "count": 5,
                    "search_context_size": "low",
                },
            },
        )

    async def test_sse_inline_links_and_bounded_input(self):
        self.sse = True
        self.text = "开馆。[[1]](https://guide.example/info)" + "文" * 4200
        result = await self.search()
        self.assertEqual(result.sources, ["https://guide.example/info"])
        self.assertTrue(result.text.startswith("开馆。文"))
        self.assertEqual(len(result.text), 4000)
        with (
            patch.object(magpie, "MAX_BYTES", 250),
            self.assertRaises(magpie.SearchError),
        ):
            await self.search()

    async def test_no_redirects_or_remote_errors(self):
        for i, status in enumerate((307, 401, 429, 500), 1):
            self.status = status
            with self.assertRaises(magpie.SearchError) as err:
                await self.search()
            self.assertNotIn("sensitive", str(err.exception))
            self.assertEqual(len(self.requests), i)

    async def test_unsafe_empty_or_tool_error_is_not_a_result(self):
        for data in (
            {"isError": True, "content": [{"type": "text", "text": self.text}]},
            {"content": [{"type": "text", "text": "sample-search-token " + self.text}]},
            {
                "content": [
                    {"type": "text", "text": "看这里 https://user:pass@bad.example/"}
                ]
            },
            {
                "content": [
                    {"type": "text", "text": "看这里 [运行](javascript:alert(1))"}
                ]
            },
            {"content": [{"type": "image", "data": "binary"}]},
            {"content": None},
        ):
            self.result = data
            with self.assertRaises(magpie.SearchError) as err:
                await self.search()
            self.assertNotIn("sample-search-token", str(err.exception))

    async def test_revocation_during_handshake_or_before_answer(self):
        for boundary in (0, 1):
            self.requests.clear()
            with self.assertRaisesRegex(magpie.SearchError, "取消"):
                await magpie.search(
                    self.url,
                    "sample-search-token",
                    "本轮查询",
                    lambda: len(self.requests) < 3 and bool(boundary),
                )
            self.assertEqual(len(self.requests), 2 + boundary)

    async def test_timeout_and_cancellation(self):
        started = asyncio.Event()

        async def wait(*args):
            started.set()
            await asyncio.Future()

        with patch.object(magpie, "_call", wait):
            with (
                patch.object(magpie, "TIMEOUT", 0.01),
                self.assertRaisesRegex(magpie.SearchError, "超时"),
            ):
                await self.search()
            started.clear()
            task = asyncio.create_task(self.search())
            await asyncio.wait_for(started.wait(), 1)
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
