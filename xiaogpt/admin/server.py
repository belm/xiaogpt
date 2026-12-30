"""Local HTTP console with an optional account-restricted Tailscale listener."""

import asyncio
import json
import logging
from pathlib import Path

from aiohttp import web

from . import backup

from .account import Account
from .runtime import Runtime
from .settings import Invalid, field
from .tailnet import TAILNET_KEY

STATIC = Path(__file__).with_name("static")
logger = logging.getLogger(__name__)


@web.middleware
async def guard(request, handler):
    host, port = request.transport.get_extra_info("sockname")[:2]
    # Reject DNS rebinding and cross-origin writes, including simple HTML forms.
    if host == "127.0.0.1":
        if request.host not in (f"127.0.0.1:{port}", f"localhost:{port}"):
            raise web.HTTPForbidden()
    elif (
        request.host != f"{host}:{port}"
        or not (network := request.app.get(TAILNET_KEY))
        or not network.permits(host, request.remote)
    ):
        raise web.HTTPForbidden()
    origin = request.headers.get("Origin")
    if origin and origin != f"http://{request.host}":
        raise web.HTTPForbidden()
    if request.path.startswith("/api/"):
        if request.headers.get("X-XiaoGPT") != "1" or request.headers.get(
            "Sec-Fetch-Site", "same-origin"
        ) not in ("same-origin", "none"):
            raise web.HTTPForbidden()
        if request.method == "POST" and (
            not origin or request.content_type != "application/json"
        ):
            raise web.HTTPForbidden()
    try:
        response = await handler(request)
    except Invalid as exc:
        response = web.json_response({"error": str(exc)}, status=400)
    except (json.JSONDecodeError, UnicodeError):
        response = web.json_response({"error": "请求格式不正确"}, status=400)
    except TimeoutError:
        response = web.json_response({"error": "请求超时，请稍后再试"}, status=504)
    except web.HTTPException:
        raise
    except Exception as exc:
        logger.error("%s failed (%s)", request.path, type(exc).__name__)
        msg = (
            "请求失败，请检查模型、接口地址和密钥"
            if request.path in ("/api/chat", "/api/test")
            else "操作失败，请检查配置文件和钥匙串权限"
        )
        response = web.json_response({"error": msg}, status=502)
    response.headers.update(
        {
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
            "X-Frame-Options": "DENY",
            "Referrer-Policy": "no-referrer",
            "Content-Security-Policy": "default-src 'self'; img-src 'self' data:; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
        }
    )
    return response


def create_app(runtime: Runtime):
    account = Account(runtime.store.db)

    @web.middleware
    async def authenticated(request, handler):
        if request.path.startswith("/api/") and request.path != "/api/auth":
            if not account.valid(request):
                return web.json_response({"error": "请登录管理后台"}, status=401)
        return await handler(request)

    app = web.Application(middlewares=[guard, authenticated], client_max_size=65536)

    async def lifetime(app):
        runtime.store.event("管理服务已启动")
        runtime.start()

        async def prune():
            while True:
                await asyncio.sleep(3600)
                runtime.store.expire()

        cleaner = asyncio.create_task(prune())
        try:
            yield
        finally:
            cleaner.cancel()
            await asyncio.gather(cleaner, return_exceptions=True)
            await runtime.close()

    async def static(request):
        name = request.path.lstrip("/")
        if not name:
            name = "index.html" if account.valid(request) else "login.html"
        return web.FileResponse(STATIC / name)

    async def get(request):
        if request.path == "/api/status":
            return web.json_response(runtime.snapshot())
        if request.path == "/api/events":
            return web.json_response(runtime.store.events())
        if request.path == "/api/metrics":
            return web.json_response(
                runtime.store.metrics.public(request.query.get("days", "7"))
            )
        if request.path == "/api/backup":
            return web.json_response(backup.export_settings(runtime.settings))
        if request.path == "/api/planner":
            return web.json_response(runtime.store.planner.public())
        if request.path == "/api/memory":
            return web.json_response(runtime.store.memory.public())
        if request.path in ("/api/analysis", "/api/recall"):
            log = runtime.store.memory.analysis
            if "id" not in request.query and request.path == "/api/analysis":
                return web.json_response(log.summary())
            key = request.query.get("id", "")
            if (
                not key.isascii()
                or not key.isdigit()
                or len(key) > 19
                or not 0 < int(key) < 2**63
            ):
                raise Invalid("无效的记录编号")
            if request.path == "/api/recall":
                return web.json_response(runtime.store.references(int(key)))
            return web.json_response(log.detail(int(key)))
        before = request.query.get("before", "0")
        if not before.isascii() or not before.isdigit() or len(before) > 16:
            raise Invalid("无效的记录位置")
        result = runtime.store.history(
            search=request.query.get("q", "")[:200],
            source=request.query.get("source", ""),
            assistant=request.query.get("assistant", ""),
            before=int(before),
        )
        return web.json_response(result)

    async def post(request):
        data = await request.json()
        if not isinstance(data, dict):
            raise Invalid("请求格式不正确")
        match request.path:
            case "/api/control":
                await runtime.control(data.get("action"))
                result = runtime.snapshot()
            case "/api/save":
                if data.get("action") in ("restore", "fallback", "web_search"):
                    await account.confirm(request, data.get("password"))
                result = await runtime.save(data)
            case "/api/backup":
                result = backup.preview(runtime.settings, data.get("backup"))
            case "/api/planner":
                result = runtime.store.planner.update(data)
            case "/api/memory":
                if data.get("action") == "preview":
                    result = await runtime.store.memory.preview(
                        field(data, "query", 500, "检索测试")
                    )
                else:
                    result = runtime.store.memory.update(data, runtime.settings)
            case "/api/test":
                if data.get("action") == "web_search":
                    result = await runtime.test_search(data)
                else:
                    result = {"elapsed": await runtime.test(data)}
            case "/api/recognize":
                result = runtime.settings.recognize(
                    field(data, "query", 500, "测试文本")
                )
            case "/api/chat":
                result = await runtime.chat_reply(
                    field(data, "id", 128, "助手"),
                    field(data, "question", 3000, "问题"),
                    data.get("reset") is True,
                )
            case "/api/delete":
                key = data.get("id")
                if type(key) is not int or not 0 < key < 2**63:
                    raise Invalid("请选择要删除的记录")
                runtime.store.delete(key)
                result = {"deleted": True}
        return web.json_response(result)

    app.cleanup_ctx.append(lifetime)
    app.router.add_get("/api/auth", account.handle)
    app.router.add_post("/api/auth", account.handle)
    for name in (
        "",
        "app.js",
        "style.css",
        "icons.js",
        "wave.js",
        "mark.svg",
        "login.js",
        "login.css",
        "memory_plus.css",
        "memory_plus.js",
        "voice.js",
        "web_search.js",
        "backup.js",
        "insights.js",
        "insights.css",
        "planner.js",
        "planner.css",
    ):
        app.router.add_get("/" + name, static)
    for name in (
        "status",
        "history",
        "events",
        "memory",
        "analysis",
        "recall",
        "backup",
        "metrics",
        "planner",
    ):
        app.router.add_get("/api/" + name, get)
    for name in (
        "control",
        "save",
        "test",
        "recognize",
        "chat",
        "delete",
        "memory",
        "backup",
        "planner",
    ):
        app.router.add_post("/api/" + name, post)
    return app
