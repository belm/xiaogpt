"""Own one speaker listener. A failed connection must not take down the console."""

import asyncio
import logging
import time
from contextlib import aclosing, contextmanager
from functools import partial
from pathlib import Path

from xiaogpt.bot import Chatbot
from xiaogpt.utils import split_sentences
from xiaogpt.xiaogpt import MiGPT, XiaomiLoginError
from . import habits, magpie, semantic
from .fallback import Reply
from .learning import Learner, extract
from .memory import CREDENTIAL, command
from .privacy import confidential, local
from .settings import Invalid, Settings
from .store import Store

logger = logging.getLogger(__name__)


class RecordedBot(Chatbot):
    def __init__(self, config, *, store, source, settings=None, interrupted=None):
        super().__init__(config)
        self.store = store
        self.source = source
        self.settings = settings
        self.interrupted = interrupted
        self.answered_by = None
        self.request_profile = config.profile_id
        self.memory = store.memory
        self.privacy = store.privacy
        self.epoch = self.privacy.generation
        self.isolated = False
        self.allow_followup = True
        self.voice_record_id = None
        self.search_info = None

    def is_local_command(self, query):
        return (
            local(query)
            or self.store.planner.recognizes(query)
            or (self.memory.active(self.config) and command(query) is not None)
        )

    async def prepare_messages(self, query, trace):
        if not self.isolated and self.memory.active(self.config):
            notes = self.memory.notes()
            recent = self.memory.recent(self.source)
            generation = self.memory.generation[self.source]
            scores = await self.memory.semantic.scores(
                notes, habits.recall_query(query, recent)
            )
            if (
                generation != self.memory.generation[self.source]
                or self.epoch != self.privacy.generation
            ):
                raise Invalid("对话或隐私设置已变更，请重新提问")
            return self.memory.messages(
                self.config, self.source, query, scores=scores, trace=trace
            )
        return super()._messages(query)

    @contextmanager
    def measure(self, query):
        shared = self.memory.active(self.config)
        epoch = self.privacy.generation
        self.isolated = self.store.private or confidential(query)
        if self.isolated or epoch != self.epoch:
            self.history.clear()
        self.epoch = epoch
        self.voice_record_id = None
        if shared:
            self.history.clear()
            self.memory.recent(self.source)
        generation = self.memory.generation[self.source]
        destination = self.memory.destination
        start = time.monotonic()
        answer = ""
        ok = False
        reply = Reply(self, query)
        try:
            yield reply
            if reply.notice:
                answer = reply.notice
                return
            answer = self.history[-1].text if self.history else ""
            if not answer:
                raise Invalid("模型返回了空回答")
            ok = True
            self.answered_by = reply.config
        except (asyncio.CancelledError, GeneratorExit):
            answer = "已中断"
            raise
        finally:
            elapsed = round((time.monotonic() - start) * 1000)
            # A reset or permission change during streaming wins.
            current = shared and generation == self.memory.generation[self.source]
            if (
                self.isolated
                or epoch != self.privacy.generation
                or CREDENTIAL.search(answer)
            ):
                self.allow_followup = False
                self.history.clear()
                self.privacy.recorded(self.source, None)
            else:
                self.search_info = reply.search if ok else None
                try:
                    record_id = self.store.record(
                        self.source,
                        reply.config,
                        query,
                        answer or "模型请求失败",
                        elapsed,
                        ok,
                        learn=current
                        and not reply.search
                        and not reply.fallback_from
                        and destination == self.memory.destination,
                        fallback_from=reply.fallback_from,
                        usage=reply.usage if ok else None,
                        trace=reply.trace if current else None,
                        search=self.search_info,
                    )
                except Exception as exc:
                    logger.error("Failed to save history (%s)", type(exc).__name__)
                    record_id = None
                self.privacy.recorded(self.source, record_id)
                if self.source == "voice":
                    self.voice_record_id = record_id
                if shared:
                    self.history.clear()
                    if ok and current:
                        self.memory.append(
                            self.source, reply.config, query, answer, record_id
                        )
            self.isolated = False

    def handle(self, query):
        self.answered_by = None
        self.search_info = None
        self.first_token_at = None
        self.voice_record_id = None
        if self.store.planner.recognizes(query):
            self.privacy.pending.pop(self.source, None)
            self.privacy.recorded(self.source, None)
            self.allow_followup = False
            return self.store.planner.command(query, private=confidential(query))
        reply = self.privacy.handle(self.config, self.source, query)
        self.allow_followup = not (
            self.store.private or confidential(query) or local(query)
        )
        return reply

    async def ask(self, query, **options):
        if reply := self.handle(query):
            return reply
        with self.measure(query) as reply:
            return "".join([part async for part in reply.run(options, streaming=False)])

    async def ask_stream(self, query, **options):
        if reply := self.handle(query):
            yield reply
            return
        with self.measure(query) as reply:
            async with aclosing(reply.run(options, streaming=True)) as chunks:
                async for part in split_sentences(chunks):
                    yield part


class Runtime:
    def __init__(
        self,
        settings: Settings,
        store: Store,
        *,
        speaker_cls=MiGPT,
        native_notifications=False,
    ):
        self.settings = settings
        self.store = store
        self.store.days = settings.raw.get("history_days", 30)
        self.store.expire()
        self.store.memory.reconcile(settings.public()["profiles"])
        self.learner = Learner(store, settings)
        self.learning_task = None
        self.semantic_task = None
        self.planner_task = None
        self.health = store.health
        self.native_notifications = native_notifications
        self.health_task = None
        self.health.configure(
            native_notifications and settings.raw.get("health_notifications", True)
        )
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
        settings = self.settings.public()
        return {
            "state": state,
            "error": self.error,
            "last_poll": last,
            "started": self.started,
            "now": time.time(),
            "connected": self.connected_at,
            "paused": self.store.paused,
            "private": self.store.private,
            "followup": self.speaker.followup_status() if self.speaker else None,
            "alerts": self.health.public(settings["profiles"]),
            "stats": self.store.summary(),
            "recent": self.store.history(limit=5)["items"],
            "settings": settings,
            "sharing": self.store.memory.summary(),
        }

    async def _load_semantic(self):
        index = self.store.memory.semantic
        await index.load(self.settings.path.parent / semantic.FOLDER)
        if index.state == "ready":
            self.store.event("本机中文语义检索已就绪")
        elif index.state == "failed":
            self.store.event("本机语义模型加载失败，已切换到词语检索", "error")

    def start(self):
        if self.semantic_task is None:
            self.semantic_task = asyncio.create_task(self._load_semantic())
        if self.native_notifications and self.health_task is None:
            self.health_task = asyncio.create_task(self.health.run())
        if self.learning_task is None:
            self.learning_task = asyncio.create_task(self.learner.run())
        if self.planner_task is None:
            self.planner_task = asyncio.create_task(self.store.planner.run(self))
        if not self.store.paused and self.listener is None:
            self.phase = "connecting"
            self.listener = asyncio.create_task(self._supervise())

    async def _run_once(self):
        # A heartbeat is a successful Xiaomi conversation poll, not merely a live PID.
        def interrupted():
            queue = getattr(self.speaker, "last_record", None)
            return queue is not None and not queue.empty()

        factory = partial(
            RecordedBot,
            store=self.store,
            source="voice",
            settings=self.settings,
            interrupted=interrupted,
        )
        bot = self.speaker_cls(self.settings.config(), chatbot_factory=factory)
        bot.volume_warning = partial(self.store.event, level="error")
        bot.voice_event = self.store.metrics.voice_event
        bot.model_failed = partial(self.health.report, "model", True)
        bot.allow_implicit = lambda: not self.store.private and not self.store.paused
        self.speaker = bot
        self.store.privacy.on_enable = bot.end_followup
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
                    self.health.report("listener", False)
                    self.health.report("login", False)
                    self.store.event("已连接小米音箱，开始监听")
                if time.time() - (bot.last_poll_at or started) > 90 and (
                    not bot.last_poll_at or bot.polling_event.is_set()
                ):
                    raise TimeoutError
        finally:
            run.cancel()
            await asyncio.gather(run, return_exceptions=True)
            await bot.close()
            self.store.privacy.on_enable = None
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
                    self.health.report("model", True, "main")
                elif (
                    isinstance(exc, XiaomiLoginError)
                    or not (Path.home() / ".mi.token").is_file()
                ):
                    self.error = "小米登录未通过，请在 Mac 上重新登录"
                    self.health.clear("listener")
                    self.health.report("login", True)
                else:
                    self.error = f"连接中断，{delay} 秒后重试（{type(exc).__name__}）"
                    self.health.report("listener", True)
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
        if action in ("privacy_on", "privacy_off"):
            self.store.privacy.set(action == "privacy_on")
            return
        if action not in ("resume", "pause", "restart"):
            raise Invalid("未知的控制操作")
        async with self.changing:
            await self._stop()
            self.store.paused = action == "pause"
            if self.store.paused:
                self.health.clear("listener", "login")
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
                self.health.configure(
                    self.native_notifications
                    and self.settings.raw.get("health_notifications", True)
                )
                if data["action"] in ("memory_model", "restore"):
                    self.health.clear("memory")
                if data["action"] in ("delete", "profile", "restore"):
                    self.health.clear("model")
                if data["action"] == "followup":
                    seconds = self.settings.raw["followup_seconds"]
                    if self.speaker:
                        self.speaker.end_followup()
                        self.speaker.config.followup_seconds = seconds
                    self.store.event(
                        "已开启 15 秒连续追问" if seconds else "已关闭连续追问"
                    )
                    return self.snapshot()
                if data["action"] == "fallback":
                    self.store.event("已更新备用助手授权")
                    return self.snapshot()
                if data["action"] == "web_search":
                    self.store.event("已更新联网搜索设置")
                    return self.snapshot()
                if data["action"] == "restore":
                    self.store.memory.set_analyzer(self.settings.memory_model)
                if (
                    previous["wake_diagnostics"]
                    and not self.settings.device_settings()["wake_diagnostics"]
                ):
                    self.store.db.execute("DELETE FROM wake_counts")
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
                    {"settings": "已更新音箱设置", "restore": "已恢复配置备份"}.get(
                        data["action"], "已更新语音助手配置"
                    )
                )
                self.start()
        return self.snapshot()

    async def close(self):
        tasks = [
            t
            for t in (
                self.learning_task,
                self.planner_task,
                self.health_task,
                self.semantic_task,
            )
            if t
        ]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await self._stop()
        await self._close_chats()
        self.store.db.close()

    async def chat(self, pid, question, reset):
        return (await self.chat_reply(pid, question, reset))["answer"]

    async def chat_reply(self, pid, question, reset):
        async with self.chat_lock:
            if pid not in self.web_bots:
                try:
                    config = self.settings.for_profile(pid)
                except ValueError:
                    if any(p["id"] == pid for p in self.settings.public()["profiles"]):
                        self.health.report("model", True, pid)
                    raise
                bot = RecordedBot(
                    config,
                    store=self.store,
                    source="web",
                    settings=self.settings,
                )
                self.web_bots[pid] = bot
            bot = self.web_bots[pid]
            if reset:
                bot.history.clear()
                if self.store.memory.active(bot.config):
                    self.store.memory.clear("web")
            try:
                async with asyncio.timeout(75):
                    answer = await bot.ask(question, **bot.config.gpt_options)
            except TimeoutError:
                self.health.report("model", True, bot.request_profile)
                raise
            result = {"answer": answer}
            if bot.search_info:
                result["search"] = bot.search_info
            target = bot.answered_by
            if target and target.profile_id != pid:
                result["fallback"] = (
                    target.assistant_name or target.model.split(":", 1)[1]
                )
            return result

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

    async def test_search(self, data):
        url, key, saved = self.settings.prepare_search(data)
        epoch = self.store.privacy.generation
        if self.store.private:
            raise Invalid("隐私模式中，暂停联网搜索测试")
        try:
            result = await magpie.search(
                url,
                key or saved,
                "中国国家博物馆每周哪天闭馆",
                lambda: epoch == self.store.privacy.generation,
            )
        except magpie.SearchError as exc:
            raise Invalid(str(exc)) from None
        return result.public()
