"""Own one speaker listener. A failed connection must not take down the console."""

import asyncio
import logging
import time
from contextlib import contextmanager
from functools import partial
from pathlib import Path

from xiaogpt.bot import Chatbot
from xiaogpt.xiaogpt import MiGPT
from .learning import Learner, extract
from .memory import command
from .settings import Invalid, Settings
from .store import Store

logger = logging.getLogger(__name__)


class RecordedBot(Chatbot):
    def __init__(self, config, *, store, source):
        super().__init__(config)
        self.store = store
        self.source = source
        self.memory = store.memory

    def is_local_command(self, query):
        return self.memory.active(self.config) and command(query) is not None

    def _messages(self, query):
        if self.memory.active(self.config):
            return self.memory.messages(self.config, self.source, query)
        return super()._messages(query)

    @contextmanager
    def measure(self, query):
        shared = self.memory.active(self.config)
        if shared:
            self.history.clear()
            self.memory.recent(self.source)
        generation = self.memory.generation[self.source]
        destination = self.memory.destination
        start = time.monotonic()
        answer = ""
        ok = False
        try:
            yield
            answer = self.history[-1].text if self.history else ""
            if not answer:
                raise Invalid("模型返回了空回答")
            ok = True
        except (asyncio.CancelledError, GeneratorExit):
            answer = "已中断"
            raise
        finally:
            elapsed = round((time.monotonic() - start) * 1000)
            # A reset or permission change during streaming wins.
            current = shared and generation == self.memory.generation[self.source]
            try:
                record_id = self.store.record(
                    self.source,
                    self.config,
                    query,
                    answer or "模型请求失败",
                    elapsed,
                    ok,
                    learn=current and destination == self.memory.destination,
                )
            except Exception as exc:
                logger.error("Failed to save history (%s)", type(exc).__name__)
                record_id = None
            if shared:
                self.history.clear()
                if ok and current:
                    self.memory.append(
                        self.source, self.config, query, answer, record_id
                    )

    async def ask(self, query, **options):
        if self.memory.active(self.config):
            if reply := self.memory.local_answer(query, self.source):
                return reply
        with self.measure(query):
            return await super().ask(query, **options)

    async def ask_stream(self, query, **options):
        if self.memory.active(self.config):
            if reply := self.memory.local_answer(query, self.source):
                yield reply
                return
        with self.measure(query):
            async for part in super().ask_stream(query, **options):
                yield part


class Runtime:
    def __init__(self, settings: Settings, store: Store, *, speaker_cls=MiGPT):
        self.settings = settings
        self.store = store
        self.store.days = settings.raw.get("history_days", 30)
        self.store.expire()
        self.store.memory.reconcile(settings.public()["profiles"])
        self.learner = Learner(store, settings)
        self.learning_task = None
        self.speaker_cls = speaker_cls
        self.started = time.time()
        self.listener = None
        self.speaker = None
        self.phase = "paused"
        self.error = ""
        self.connected_at = 0
        self.web_bots = {}
        self.changing = asyncio.Lock()
        self.chat_lock = asyncio.Lock()

    def snapshot(self):
        last = self.speaker.last_poll_at if self.speaker else 0
        state = self.phase
        if state == "connecting" and last:
            state = (
                "running"
                if time.time() - last < 35 or not self.speaker.polling_event.is_set()
                else "unstable"
            )
        return {
            "state": state,
            "error": self.error,
            "last_poll": last,
            "started": self.started,
            "now": time.time(),
            "connected": self.connected_at,
            "paused": self.store.paused,
            "stats": self.store.summary(),
            "recent": self.store.history(limit=5)["items"],
            "settings": self.settings.public(),
            "sharing": self.store.memory.summary(),
        }

    def start(self):
        if self.learning_task is None:
            self.learning_task = asyncio.create_task(self.learner.run())
        if not self.store.paused and self.listener is None:
            self.phase = "connecting"
            self.listener = asyncio.create_task(self._supervise())

    async def _run_once(self):
        # A heartbeat is a successful Xiaomi conversation poll, not merely a live PID.
        factory = partial(RecordedBot, store=self.store, source="voice")
        bot = self.speaker_cls(self.settings.config(), chatbot_factory=factory)
        bot.volume_warning = partial(self.store.event, level="error")
        self.speaker = bot
        run = asyncio.create_task(bot.run_forever())
        started = time.time()
        try:
            while True:
                done, _ = await asyncio.wait([run], timeout=2)
                if done:
                    run.result()
                    raise ConnectionError
                if bot.last_poll_at and not self.connected_at:
                    self.connected_at = bot.last_poll_at
                    self.store.event("已连接小米音箱，开始监听")
                if time.time() - (bot.last_poll_at or started) > 90 and (
                    not bot.last_poll_at or bot.polling_event.is_set()
                ):
                    raise TimeoutError
        finally:
            run.cancel()
            await asyncio.gather(run, return_exceptions=True)
            await bot.close()
            self.speaker = None

    async def _supervise(self):
        delay = 3
        while True:
            self.phase = "connecting"
            self.error = ""
            self.connected_at = 0
            try:
                await self._run_once()
            except Exception as exc:
                if self.connected_at:
                    delay = 3
                self.phase = "retrying"
                if isinstance(exc, Invalid):
                    self.error = str(exc)
                    self.settings.reload_keys()
                elif not (Path.home() / ".mi.token").is_file():
                    self.error = "未检测到小米登录凭据，请重新登录"
                else:
                    self.error = f"连接中断，{delay} 秒后重试（{type(exc).__name__}）"
                self.store.event(self.error, "error")
                await asyncio.sleep(delay)
                delay = min(delay * 2, 60)

    async def _stop(self):
        if self.listener:
            self.listener.cancel()
            await asyncio.gather(self.listener, return_exceptions=True)
            self.listener = None
        self.speaker = None
        self.connected_at = 0
        self.error = ""
        self.phase = "paused"

    async def control(self, action):
        if action not in ("resume", "pause", "restart"):
            raise Invalid("未知的控制操作")
        async with self.changing:
            await self._stop()
            self.store.paused = action == "pause"
            if not self.store.paused:
                self.settings.reload_keys()
            self.store.event(
                {
                    "pause": "已暂停音箱监听",
                    "resume": "已恢复音箱监听",
                    "restart": "正在重新连接音箱",
                }[action]
            )
            self.start()

    async def _close_chats(self):
        for bot in self.web_bots.values():
            await bot.close()
        self.web_bots.clear()

    async def save(self, data):
        async with self.changing, self.chat_lock:
            previous = self.settings.device_settings()
            old_volume = self.settings.raw.get("ai_volume")
            if self.settings.save(data):
                if data["action"] == "memory_model":
                    self.store.memory.set_analyzer(self.settings.memory_model)
                    self.store.event("已更新记忆分析模型")
                    return self.snapshot()
                if (
                    data["action"] == "settings"
                    and self.settings.device_settings() == previous
                ):
                    # The speaker snapshots this setting once per answer.
                    volume = self.settings.raw.get("ai_volume")
                    if self.speaker:
                        self.speaker.config.ai_volume = volume
                    if volume != old_volume:
                        label = "跟随音箱" if volume is None else f"{volume}%"
                        self.store.event(f"AI 回答音量已设为{label}")
                    return self.snapshot()
                self.store.days = self.settings.raw.get("history_days", 30)
                self.store.expire()
                self.store.memory.reconcile(self.settings.public()["profiles"])
                self.store.memory.clear()
                await self._stop()
                await self._close_chats()
                self.store.event(
                    "已更新音箱设置"
                    if data["action"] == "settings"
                    else "已更新语音助手配置"
                )
                self.start()
        return self.snapshot()

    async def close(self):
        if self.learning_task:
            self.learning_task.cancel()
            await asyncio.gather(self.learning_task, return_exceptions=True)
        await self._stop()
        await self._close_chats()
        self.store.db.close()

    async def chat(self, pid, question, reset):
        async with self.chat_lock:
            if pid not in self.web_bots:
                bot = RecordedBot(
                    self.settings.for_profile(pid), store=self.store, source="web"
                )
                self.web_bots[pid] = bot
            bot = self.web_bots[pid]
            if reset:
                bot.history.clear()
                if self.store.memory.active(bot.config):
                    self.store.memory.clear("web")
            async with asyncio.timeout(75):
                return await bot.ask(question, **bot.config.gpt_options)

    async def test(self, data):
        config = self.settings.test_config(data)
        started = time.monotonic()
        if data.get("action") == "memory_model":
            # Test the actual extraction protocol without reading or writing user data.
            sample = [{"source": "voice", "question": "我家养了一只猫，名字叫豆豆。"}]
            try:
                async with asyncio.timeout(45):
                    await extract(config, [], sample)
            except (ValueError, KeyError, TypeError) as exc:
                raise Invalid(
                    "模型未返回有效的记忆分析结果，请检查模型和接口格式"
                ) from exc
            return round((time.monotonic() - started) * 1000)
        bot = Chatbot(config)
        try:
            async with asyncio.timeout(30):
                answer = await bot.ask("连通性测试，请只回答「收到」。")
            if not answer:
                raise Invalid("模型没有返回文字")
            return round((time.monotonic() - started) * 1000)
        finally:
            await bot.close()
