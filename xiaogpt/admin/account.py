"""Single local administrator. Sessions never survive a server or credential change."""

import asyncio
import getpass
import hashlib
import re
import secrets
import sqlite3
import time
from contextlib import closing
from pathlib import Path

from aiohttp import web

from .settings import Invalid

COOKIE = "xiaogpt_session"
LIFETIME = 12 * 3600
ATTEMPTS = 5


def derive(password, salt):
    return hashlib.scrypt(
        password.encode(), salt=salt, n=32768, r=8, p=3, maxmem=64 * 1024**2
    )


def credentials(data):
    name, password = data.get("username"), data.get("password")
    if not isinstance(name, str) or not re.fullmatch(r"[\w.-]{1,40}", name):
        raise Invalid("用户名限 1 到 40 个字，可用中英文、数字、点、短横线和下划线")
    if (
        not isinstance(password, str)
        or not (10 <= len(password) <= 128)
        or not password.strip()
    ):
        raise Invalid("密码须为 10 到 128 个字符，不能全为空格")
    if name == password:
        raise Invalid("请使用和用户名不同的密码")
    return name, password


class Account:
    def __init__(self, db):
        self.db = db
        db.execute("""CREATE TABLE IF NOT EXISTS administrator (
            id INTEGER PRIMARY KEY CHECK(id=1), name TEXT NOT NULL,
            salt BLOB NOT NULL, digest BLOB NOT NULL
        )""")
        self.sessions = {}
        self.errors = {}
        self.lock = asyncio.Lock()

    def account(self):
        return self.db.execute("SELECT name,salt,digest FROM administrator").fetchone()

    def valid(self, request):
        token = request.cookies.get(COOKIE)
        session = self.sessions.get(token)
        if not session:
            return False
        expiry, client, salt = session
        account = self.account()
        if expiry <= time.monotonic() or not account or salt != account[1]:
            self.sessions.pop(token, None)
            return False
        return client == (request.host, request.remote)

    def issue(self, request, account):
        now = time.monotonic()
        self.sessions = {k: v for k, v in self.sessions.items() if v[0] > now}
        self.sessions.pop(request.cookies.get(COOKIE), None)
        if len(self.sessions) >= 24:
            self.sessions.pop(next(iter(self.sessions)))
        token = secrets.token_urlsafe(32)
        self.sessions[token] = (
            now + LIFETIME,
            (request.host, request.remote),
            account[1],
        )
        response = web.json_response({"username": account[0]})
        response.set_cookie(
            COOKIE,
            token,
            httponly=True,
            samesite="Strict",
            max_age=LIFETIME,
            path="/",
            secure=request.secure,
        )
        return response

    async def verify(self, request, password, username=None):
        client = request.remote
        now = time.monotonic()
        failures = [t for t in self.errors.get(client, []) if now - t < 60]
        if len(failures) >= ATTEMPTS:
            raise Invalid("尝试次数过多，请稍后再试")
        account = self.account()
        if not account:
            raise Invalid("请先在本机创建管理员")
        if not isinstance(password, str) or not 1 <= len(password) <= 128:
            raise Invalid("用户名或密码不正确")
        digest = await asyncio.to_thread(derive, password, account[1])
        if (
            not secrets.compare_digest(digest, account[2])
            or username is not None
            and username != account[0]
            or self.account()[1] != account[1]
        ):
            self.errors[client] = [*failures, now]
            raise Invalid("用户名或密码不正确")
        self.errors.pop(client, None)
        return account

    async def confirm(self, request, password):
        async with self.lock:
            if not self.valid(request):
                raise Invalid("登录状态已过期")
            await self.verify(request, password)

    async def handle(self, request):
        current = self.account()
        local = (
            request.remote == "127.0.0.1"
            and request.transport.get_extra_info("sockname")[0] == "127.0.0.1"
        )
        if request.method in ("GET", "HEAD"):
            return web.json_response(
                {
                    "username": current[0] if self.valid(request) else None,
                    "setup": current is None,
                    "local": local,
                }
            )
        data = await request.json()
        if not isinstance(data, dict):
            raise Invalid("请求格式不正确")
        action = data.get("action")
        async with self.lock:
            if action == "logout":
                self.sessions.pop(request.cookies.get(COOKIE), None)
                response = web.json_response({"ok": True})
                response.del_cookie(COOKIE, path="/")
                return response
            if action == "login":
                user = data.get("username")
                if not isinstance(user, str) or not user:
                    raise Invalid("请填写用户名")
                account = await self.verify(request, data.get("password"), user)
            elif action in ("setup", "change"):
                if action == "setup":
                    if self.account() or not local:
                        raise Invalid("仅可在本机首次创建管理员")
                else:
                    if not self.valid(request):
                        raise Invalid("请先登录")
                    current = await self.verify(request, data.get("current"))
                name, password = credentials(data)
                salt = secrets.token_bytes(16)
                digest = await asyncio.to_thread(derive, password, salt)
                if action == "setup":
                    result = self.db.execute(
                        "INSERT OR IGNORE INTO administrator VALUES (1,?,?,?)",
                        (name, salt, digest),
                    )
                else:
                    result = self.db.execute(
                        "UPDATE administrator SET name=?,salt=?,digest=? WHERE id=1 AND salt=?",
                        (name, salt, digest, current[1]),
                    )
                if not result.rowcount:
                    raise Invalid("账号已变更，请重新登录")
                self.sessions.clear()
                account = self.account()
            else:
                raise Invalid("不支持的账号操作")
            return self.issue(request, account)


def reset():
    """Recover access using the local Mac account without opening network enrollment."""
    path = Path.home() / "Library/Application Support/XiaoGPT/console.sqlite3"
    name = input("管理员用户名：").strip()
    password = getpass.getpass("新密码（10 到 128 个字符）：")
    if password != getpass.getpass("再次输入新密码："):
        raise SystemExit("两次密码不一致，未修改账号")
    try:
        credentials({"username": name, "password": password})
    except Invalid as exc:
        raise SystemExit(str(exc)) from None
    salt = secrets.token_bytes(16)
    with closing(sqlite3.connect(path.as_uri() + "?mode=rw", uri=True)) as db, db:
        db.execute(
            "INSERT OR REPLACE INTO administrator VALUES (1,?,?,?)",
            (name, salt, derive(password, salt)),
        )
    print("已重设后台账号，请重新登录。")


if __name__ == "__main__":
    reset()
