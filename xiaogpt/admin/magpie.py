"""A one-shot Streamable HTTP client for Magpie's web_search tool only."""

import asyncio
import json
import re
import time
from dataclasses import dataclass
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import aiohttp

PROTOCOL = "2025-06-18"
TIMEOUT = 30
MAX_BYTES = 256 * 1024
UNAVAILABLE = "联网搜索暂时不可用，请稍后再试。"


class SearchError(Exception):
    """Only fixed local messages can reach the console or the speaker."""


@dataclass
class Result:
    text: str
    sources: list[str]
    elapsed: int

    def public(self):
        return {"sources": self.sources, "elapsed": self.elapsed}


async def _response(response, request_id):
    # Accept both JSON and SSE. Stop at the matching reply, even on a live stream.
    sse = response.content_type == "text/event-stream"
    lines = []
    size = 0
    async for line in response.content:
        size += len(line)
        if size > MAX_BYTES:
            raise SearchError(UNAVAILABLE)
        if not sse:
            lines.append(line)
        elif line.startswith(b"data:"):
            lines.append(line[5:].lstrip())
        elif not line.strip() and lines:
            event = json.loads(b"".join(lines))
            lines.clear()
            if event.get("id") == request_id:
                return event
    return json.loads(b"".join(lines))


async def _call(session, url, method, params, request_id=None):
    body = {"jsonrpc": "2.0", "method": method, "params": params}
    if request_id is not None:
        body["id"] = request_id
    async with session.post(url, json=body, allow_redirects=False) as response:
        if response.status in (401, 403):
            raise SearchError("联网搜索未通过验证，请检查搜索密钥。")
        if response.status == 429:
            raise SearchError("联网搜索请求过多，请稍后再试。")
        if not 200 <= response.status < 300:
            raise SearchError(UNAVAILABLE)
        if request_id is None:
            return
        if method == "initialize" and (sid := response.headers.get("Mcp-Session-Id")):
            if not re.fullmatch(r"[!-~]{1,512}", sid):
                raise SearchError(UNAVAILABLE)
            session.headers["Mcp-Session-Id"] = sid
        reply = await _response(response, request_id)
        if (
            reply.get("jsonrpc") != "2.0"
            or reply.get("id") != request_id
            or "error" in reply
            or not isinstance(reply.get("result"), dict)
        ):
            raise SearchError(UNAVAILABLE)
        return reply["result"]


# Magpie can return inline Markdown citations or a separate "Sources:" list.
LINK = re.compile(r"""https?://[^\s<>"'()\[\]，。？！；、（）【】]+""", re.I)
CITATION = re.compile(r"\[\[?\d+\]?\]\(\)|\[web:\d+\]|\[\d+\]")
TRACKING = re.compile(r"utm_.*|hubs_.*|adobe_mc|_ga|gclid|fbclid", re.I)


def _source(link):
    try:
        parts = urlsplit(link.rstrip(".,;！"))
        if (
            not parts.hostname
            or parts.username is not None
            or parts.port == 0
            or "\\" in link
            or not link.isprintable()
            or len(link) > 2048
        ):
            return None
        args = parse_qsl(parts.query, keep_blank_values=True, max_num_fields=50)
        query = urlencode([(k, v) for k, v in args if not TRACKING.fullmatch(k)])
        return urlunsplit(
            (parts.scheme, parts.netloc, parts.path, query, parts.fragment)
        )
    except ValueError:
        return None


def _parse(result, key):
    if result.get("isError"):
        raise SearchError(UNAVAILABLE)
    text = "\n".join(
        item["text"]
        for item in result["content"]
        if item.get("type") == "text" and isinstance(item.get("text"), str)
    )
    if key in text:
        raise SearchError(UNAVAILABLE)
    sources = []
    for match in LINK.finditer(text):
        url = _source(match[0])
        if url and url not in sources:
            sources.append(url)
            if len(sources) == 5:
                break
    body = re.split(
        r"(?im)^[ \t]*(?:Sources|参考来源|来源)[ \t]*[:：]", text, maxsplit=1
    )[0]
    body = CITATION.sub("", LINK.sub("", body)).strip()
    if not sources or not body:
        raise SearchError("没有查到带来源的资料，请换个说法再试。")
    return body[:4000], sources


async def search(url, key, query, permitted):
    if not key:
        raise SearchError("联网搜索未配置密钥，请检查服务设置。")
    start = time.monotonic()
    headers = {
        "Authorization": "Bearer " + key,
        "Accept": "application/json, text/event-stream",
    }
    try:
        async with (
            asyncio.timeout(TIMEOUT),
            aiohttp.ClientSession(
                headers=headers,
                cookie_jar=aiohttp.DummyCookieJar(),
                timeout=aiohttp.ClientTimeout(sock_connect=4),
                trust_env=False,
            ) as session,
        ):
            hello = await _call(
                session,
                url,
                "initialize",
                {
                    "protocolVersion": PROTOCOL,
                    "capabilities": {},
                    "clientInfo": {"name": "xiaogpt", "version": "1.0"},
                },
                1,
            )
            if (
                hello.get("protocolVersion") != PROTOCOL
                or "tools" not in hello["capabilities"]
            ):
                raise SearchError("请检查 Magpie 搜索接口和 MCP 版本。")
            session.headers["MCP-Protocol-Version"] = PROTOCOL
            await _call(session, url, "notifications/initialized", {})
            # The user can interrupt or revoke access during the handshake.
            if not permitted():
                raise SearchError("本次联网搜索已取消。")
            result = await _call(
                session,
                url,
                "tools/call",
                {
                    "name": "web_search",
                    "arguments": {
                        "query": query,
                        "count": 5,
                        "search_context_size": "low",
                    },
                },
                2,
            )
            if not permitted():
                raise SearchError("本次联网搜索已取消。")
            text, sources = _parse(result, key)
            return Result(text, sources, round((time.monotonic() - start) * 1000))
    except TimeoutError:
        raise SearchError("联网搜索超时，请稍后再试。") from None
    except (
        aiohttp.ClientError,
        OSError,
        ValueError,
        TypeError,
        KeyError,
        AttributeError,
        RecursionError,
    ):
        raise SearchError(UNAVAILABLE) from None
