"""Content-free health signals for the signed-in console and the local Mac."""

import asyncio
import time
from contextlib import contextmanager

# Do not interpolate exception text, provider data, or transcripts into notifications.
ISSUES = {
    "login": ("小米登录需要检查", "请在 Mac 上运行「重新登录小米.command」完成验证。"),
    "listener": ("音箱监听中断", "正在自动重连。请检查设备、网络和小米登录状态。"),
    "model": ("回答模型请求失败", "请在「语音助手」中检查连接、密钥和额度。"),
    "memory": ("记忆整理失败", "请在「共享记忆」查看分析日志和重试状态。"),
}
COOLDOWN = 15 * 60


async def notify(kind):
    title, hint = ISSUES[kind]
    process = await asyncio.create_subprocess_exec(
        "/usr/bin/osascript",
        "-e",
        "on run argv",
        "-e",
        'display notification (item 2 of argv) with title "XiaoGPT" subtitle (item 1 of argv)',
        "-e",
        "end run",
        "--",
        title,
        hint,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        async with asyncio.timeout(5):
            if await process.wait():
                raise OSError("notification failed")
    finally:
        if process.returncode is None:
            try:
                process.kill()
            except ProcessLookupError:
                pass
            await process.wait()


class Health:
    """One active incident per component, with a bounded desktop delivery queue."""

    def __init__(self, store):
        self.store = store
        self.active = {}
        self.sent = {}
        self.pending = set()
        self.ready = asyncio.Event()
        self.enabled = False

    def configure(self, enabled):
        self.enabled = enabled
        if not enabled:
            self.pending.clear()

    def report(self, kind, failed, target=""):
        key = (kind, target)
        if not failed:
            if self.active.pop(key, None) is not None:
                self.store.event(ISSUES[kind][0] + "，已恢复")
            return
        if key in self.active:
            return
        self.active[key] = time.time()
        self.store.event(ISSUES[kind][0], "error")
        if (
            self.enabled
            and time.monotonic() - self.sent.get(kind, -COOLDOWN) >= COOLDOWN
        ):
            self.pending.add(kind)
            self.ready.set()

    @contextmanager
    def track_model(self, profile):
        # Closing a stream when the user interrupts it is not a model failure.
        try:
            yield
        except Exception:
            self.report("model", True, profile)
            raise
        else:
            self.report("model", False, profile)

    def clear(self, *kinds):
        self.active = {k: t for k, t in self.active.items() if k[0] not in kinds}
        self.pending.difference_update(kinds)

    def public(self, profiles):
        names = {p["id"]: p["name"] for p in profiles}
        return [
            dict(
                kind=kind,
                title=ISSUES[kind][0],
                hint=ISSUES[kind][1],
                since=since,
                assistant=names.get(pid, ""),
            )
            for (kind, pid), since in self.active.items()
        ]

    async def run(self):
        while True:
            await self.ready.wait()
            self.ready.clear()
            while self.pending:
                kind = self.pending.pop()
                if not self.enabled or not any(k == kind for k, _ in self.active):
                    continue
                self.sent[kind] = time.monotonic()
                try:
                    await notify(kind)
                except (OSError, TimeoutError):
                    self.store.event("Mac 健康通知未能送出，请检查通知权限", "error")
