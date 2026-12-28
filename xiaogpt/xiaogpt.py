#!/usr/bin/env python3
from __future__ import annotations

import asyncio
import functools
import json
import logging
import os
import re
import time
from contextlib import aclosing, asynccontextmanager
from pathlib import Path
from typing import AsyncIterator

import miservice
from aiohttp import ClientSession, ClientTimeout
from miservice import MiIOService, MiNAService, miio_command
from miservice.miaccount import ACCOUNT_BASE, UA_OTP
from rich import print
from rich.logging import RichHandler
from yarl import URL

from xiaogpt.bot import Chatbot
from xiaogpt.config import (
    COOKIE_TEMPLATE,
    LATEST_ASK_API,
    MI_ASK_SIMULATE_DATA,
    WAKEUP_KEYWORD,
    Config,
)
from xiaogpt.keywords import KeywordMatcher
from xiaogpt.tts import TTS, MiTTS, TetosFileTTS
from xiaogpt.tts.live import TetosLiveTTS
from xiaogpt.tts.volume import effective_volume, reply_volume
from xiaogpt.utils import calculate_tts_elapse, detect_language, parse_cookie_string
from xiaogpt.voice import Followup, is_stop, safe_implicit

EOF = object()
PASS_TOKEN_KEYS = ("deviceId", "userId", "passToken")
MODEL_TIMEOUT = 75


class XiaomiLoginError(ConnectionError):
    """The speaker API rejected Xiaomi credentials after renewal."""


class MiAccount(miservice.MiAccount):
    """Log in again with the last passToken before falling back to the password.

    MiService drops the whole token when a request is rejected, so its relogin
    would start from a new deviceId and may ask for a verification code again.
    """

    pass_token: dict | None = None

    def request(self, url, method="GET", **kwargs):
        request = super().request(url, method, **kwargs)
        if (
            method == "GET"
            and (kwargs.get("headers") or {}).get("User-Agent") == UA_OTP
        ):
            return self._follow_phone_confirmation(request, kwargs)
        return request

    @asynccontextmanager
    async def _follow_phone_confirmation(self, request, kwargs):
        # Backport Yonsm/MiService#64 until a release includes the OTP redirect.
        async with request as response:
            yield response
            page = response.url
            if (
                str(page.origin()) != ACCOUNT_BASE
                or page.path != "/fe/service/verifyPhone"
                or not (confirm_url := page.query.get("confirmUrl"))
            ):
                return

        target = page.join(URL(confirm_url))
        if str(target.origin()) != ACCOUNT_BASE:
            raise ValueError("Unexpected Xiaomi phone confirmation URL")
        async with super().request(str(target), **kwargs) as confirmation:
            confirmation.raise_for_status()
            await confirmation.read()

    async def mi_request(self, sid, url, data, headers, relogin=True):
        await self._load_token()
        return await super().mi_request(sid, url, data, headers, relogin)

    async def login(self, sid):
        await self._load_token()
        if not self.token and self.pass_token:
            self.token = dict(self.pass_token)
        if not await super().login(sid):
            raise XiaomiLoginError
        return True

    async def _load_token(self):
        if self.token is None and self.token_store:
            self.token = await self.token_store.load_token()
        if self.token and all(k in self.token for k in PASS_TOKEN_KEYS):
            self.pass_token = {k: self.token[k] for k in PASS_TOKEN_KEYS}


class MiGPT:
    def __init__(self, config: Config, *, chatbot_factory=Chatbot):
        self.config = config
        self.chatbot_factory = chatbot_factory
        self.last_poll_at = 0.0

        self.mi_token_home = Path(
            os.getenv("XIAOGPT_MI_TOKEN_PATH", Path.home() / ".mi.token")
        )
        self.last_timestamp = int(time.time() * 1000)  # timestamp last call mi speaker
        self.cookie_jar = None
        self.device_id = ""
        self.mina_service = None
        self.miio_service = None
        self.in_conversation = False
        self._conversation_keyword = ""
        self._followup = Followup()
        self.last_wake = None
        self._wake_epoch = 0
        self._speaking = asyncio.Lock()
        self._stream_queue: asyncio.Queue | None = None
        self._chatbots: dict[str, Chatbot] = {}
        self.polling_event = asyncio.Event()
        self.last_record = asyncio.Queue(1)
        # setup logger
        self.log = logging.getLogger("xiaogpt")
        self.volume_warning = self.log.warning
        self.voice_event = None
        self.model_failed = None
        self.log.setLevel(logging.DEBUG if config.verbose else logging.INFO)
        if not self.log.handlers:
            self.log.addHandler(RichHandler())
        self.log.debug("Hardware: %s, model: %s", config.hardware, config.model)
        self.mi_session = ClientSession()

    async def close(self):
        for chatbot in self._chatbots.values():
            await chatbot.close()
        await self.mi_session.close()

    async def poll_latest_ask(self):
        async with ClientSession() as session:
            session._cookie_jar = self.cookie_jar
            log_polling = int(self.config.verbose) > 1
            while True:
                if log_polling:
                    self.log.debug(
                        "Listening new message, timestamp: %s", self.last_timestamp
                    )
                new_record = await self.get_latest_ask_from_xiaoai(session)
                start = time.perf_counter()
                if log_polling:
                    self.log.debug(
                        "Polling_event, timestamp: %s new=%s",
                        self.last_timestamp,
                        bool(new_record),
                    )
                await self.polling_event.wait()
                if (
                    self.config.mute_xiaoai
                    and new_record
                    and self.need_ask_gpt(new_record)
                ):
                    await self.stop_if_xiaoai_is_playing()
                if (d := time.perf_counter() - start) < 1:
                    # sleep to avoid too many request
                    if log_polling:
                        self.log.debug(
                            "Sleep %f, timestamp: %s", d, self.last_timestamp
                        )
                    # if you want force mute xiaoai, comment this line below.
                    await asyncio.sleep(1 - d)

    async def init_all_data(self, refresh_token: bool = False):
        await self.login_miboy(refresh_token)
        await self._init_data_hardware()
        self.mi_session.cookie_jar.update_cookies(self.get_cookie())
        self.cookie_jar = self.mi_session.cookie_jar
        self.__dict__.pop("tts", None)  # Bind playback to the refreshed MiNA service.
        self.tts  # init tts

    async def login_miboy(self, refresh_token: bool = False):
        account = MiAccount(
            self.mi_session,
            self.config.account,
            self.config.password,
            str(self.mi_token_home),
        )
        # MiService loads persisted tokens on first request and reauthenticates
        # only when they are missing or rejected by the service.
        if refresh_token:
            await account.login("micoapi")
        self.mina_service = MiNAService(account)
        self.miio_service = MiIOService(account)

    async def _init_data_hardware(self):
        if self.config.cookie:
            # if use cookie do not need init
            return
        hardware_data = await self.mina_service.device_list()
        # fix multi xiaoai problems we check did first
        # why we use this way to fix?
        # some videos and articles already in the Internet
        # we do not want to change old way, so we check if miotDID in `env` first
        # to set device id

        for h in hardware_data:
            if did := self.config.mi_did:
                if h.get("miotDID", "") == str(did):
                    self.device_id = h.get("deviceID")
                    break
                else:
                    continue
            if h.get("hardware", "") == self.config.hardware:
                self.device_id = h.get("deviceID")
                break
        else:
            raise Exception(
                f"we have no hardware: {self.config.hardware} please use `miservice mina` to check"
            )
        if not self.config.mi_did:
            devices = await self.miio_service.device_list()
            try:
                self.config.mi_did = next(
                    d["did"]
                    for d in devices
                    if d["model"].endswith(self.config.hardware.lower())
                )
            except StopIteration:
                raise Exception(
                    f"cannot find did for hardware: {self.config.hardware} "
                    "please set it via MI_DID env"
                )

    def get_cookie(self) -> dict[str, str]:
        if self.config.cookie:
            cookies = parse_cookie_string(self.config.cookie)
            # set attr from cookie fix #134
            self.device_id = cookies["deviceId"]
            return cookies
        else:
            # use the live token, the persisted one may be missing or stale
            token = self.mina_service.account.token
            cookie_string = COOKIE_TEMPLATE.format(
                device_id=self.device_id,
                service_token=token["micoapi"][1],
                user_id=token["userId"],
            )
            return parse_cookie_string(cookie_string)

    @property
    def chatbot(self) -> Chatbot:
        return self._chatbot_for("")

    def _chatbot_for(self, keyword: str) -> Chatbot:
        # All primary keywords share one conversation. Each extra model owns its own.
        route = keyword if keyword in self.config.keyword_models else ""
        if route not in self._chatbots:
            self._chatbots[route] = self.chatbot_factory(self.config.for_keyword(route))
        return self._chatbots[route]

    async def simulate_xiaoai_question(self):
        data = MI_ASK_SIMULATE_DATA
        # Convert the data['data'] value from a string to a dictionary
        data_dict = json.loads(data["data"])
        # Get the first item in the records list
        record = data_dict["records"][0]
        # Replace the query and time values with user input
        record["query"] = input("Enter the new query: ")
        record["time"] = int(time.time() * 1000)
        # Convert the updated data_dict back to a string and update the data['data'] value
        data["data"] = json.dumps(data_dict)
        await asyncio.sleep(1)

        return data

    @functools.cached_property
    def _matcher(self) -> KeywordMatcher:
        return KeywordMatcher(
            self.config.keyword,
            self.config.keyword_models,
            self.config.keyword_match,
            self.config.keyword_aliases,
        )

    def _report(self, **event):
        if self.voice_event is not None:
            try:
                self.voice_event(event)
            except Exception as exc:
                self.log.warning("Voice statistics failed (%s)", type(exc).__name__)

    def allow_implicit(self) -> bool:
        """The console overrides this to check live privacy and pause state."""
        return True

    def end_followup(self):
        # An in-flight hardware acknowledgement must not re-arm a closed window.
        self._wake_epoch += 1
        self.in_conversation = False
        self._followup.close()

    def followup_status(self):
        return {
            "active": self._followup.active and self.allow_implicit(),
            "last": self.last_wake,
        }

    def _route(self, record: dict | None) -> tuple[str, str, str]:
        query = ((record or {}).get("query") or "").strip()
        match, method = self._matcher.classify(query)
        if match:
            return match.keyword, match.question, method
        if (
            method == "unmatched"
            and (self.in_conversation or self._followup.active)
            and safe_implicit(query)
            and self.allow_implicit()
        ):
            if self.config.start_conversation and self.in_conversation:
                return self._conversation_keyword, query, "conversation"
            if self._followup.accepts(
                record.get("time"), self.config.followup_seconds
            ) and not self.need_change_prompt(record):
                return self._followup.keyword, query, "followup"
        return "", "", method

    def _route_question(self, record: dict | None) -> tuple[str, str]:
        return self._route(record)[:2]

    def _question(self, record: dict | None) -> str:
        return self._route_question(record)[1]

    def need_ask_gpt(self, record):
        return bool(self._question(record))

    def need_change_prompt(self, record):
        query = record.get("query") or ""
        return query.startswith(tuple(self.config.change_prompt_keyword))

    def _change_prompt(self, new_prompt):
        new_prompt = re.sub(
            rf"^({'|'.join(self.config.change_prompt_keyword)})", "", new_prompt
        )
        new_prompt = "以下都" + new_prompt
        print(f"Prompt from {self.config.prompt} change to {new_prompt}")
        self.config.prompt = new_prompt

    async def get_latest_ask_from_xiaoai(self, session: ClientSession) -> dict | None:
        retries = 3
        for i in range(retries):
            try:
                timeout = ClientTimeout(total=15)
                r = await session.get(
                    LATEST_ASK_API.format(
                        hardware=self.config.hardware,
                        timestamp=str(int(time.time() * 1000)),
                    ),
                    timeout=timeout,
                )
            except Exception as e:
                self.log.warning(
                    "Execption when get latest ask from xiaoai: %s", str(e)
                )
                continue
            try:
                if getattr(r, "status", 0) in (401, 403):
                    r.release()
                    if i == 2:
                        raise XiaomiLoginError
                    if i == 1:
                        await self._retry()
                    continue
                data = await r.json()
            except XiaomiLoginError:
                raise
            except Exception:
                self.log.warning("get latest ask from xiaoai error, retry")
                if i == 1:
                    # tricky way to fix #282 #272 # if it is the third time we re init all data
                    print("Maybe outof date trying to re init it")
                    await self._retry()
            else:
                record = self._get_last_query(data)
                if data.get("code", 0) == 0 and data.get("data"):
                    self.last_poll_at = time.time()
                return record
        return None

    async def _retry(self):
        # the conversation API may reject a serviceToken that mina still
        # accepts, so renew it with passToken instead of reusing it
        await self.init_all_data(refresh_token=True)

    def _get_last_query(self, data: dict) -> dict | None:
        if d := data.get("data"):
            records = json.loads(d).get("records")
            if not records:
                return None
            last_record = records[0]
            timestamp = last_record.get("time")
            if type(timestamp) is int and timestamp > self.last_timestamp:
                try:
                    last_record["_poll_ms"] = max(
                        0, int(time.time() * 1000) - timestamp
                    )
                    self.last_record.put_nowait(last_record)
                    self.last_timestamp = timestamp
                    if self._stream_queue is not None:
                        self._stream_queue.put_nowait(EOF)
                    return last_record
                except asyncio.QueueFull:
                    pass
        return None

    async def do_tts(self, value):
        await MiTTS.send(
            self.mina_service, self.miio_service, self.device_id, self.config, value
        )

    def _can_announce(self) -> bool:
        return (
            self.allow_implicit()
            and self.mina_service is not None
            and not self.mi_session.closed
            and self.polling_event.is_set()
            and self.last_record.empty()
            and not self.in_conversation
            and not self._followup.active
        )

    async def announce(self, text: str) -> str:
        """Only dispatch a reminder to an idle speaker, without invoking a model."""
        if self._speaking.locked() or not self._can_announce():
            return "busy"
        volume = effective_volume(self.config)
        if volume == 0:
            return "muted"
        async with self._speaking:
            async with asyncio.timeout(5):
                info = await self.mina_service.player_get_status(self.device_id)
            status = (info or {}).get("status")
            if (
                type(status) is not int
                or status not in (0, 2)
                or not self._can_announce()
            ):
                return "busy"
            async with reply_volume(
                self.mina_service, self.device_id, volume, self.volume_warning
            ):
                # A user turn may have arrived during the status or volume requests.
                if not self._can_announce():
                    return "busy"
                message = self._normalize(text)
                async with asyncio.timeout(90):
                    await self.do_tts(message)
                    await asyncio.sleep(calculate_tts_elapse(message))
                    await self.wait_for_tts_finish()
        return "done"

    async def _notice(self, message: str):
        try:
            async with asyncio.timeout(5):
                await self.do_tts(message)
        except Exception:
            self.volume_warning("音箱未能播报提示语，请检查播报设置")

    async def _failure_notice(self, message: str, volume: int | None):
        if volume == 0:
            return
        await self._notice(message)
        if volume is not None:
            # The voice command returns before the error message finishes.
            await asyncio.sleep(calculate_tts_elapse(message))

    @functools.cached_property
    def tts(self) -> TTS:
        if self.config.tts == "mi":
            return MiTTS(self.mina_service, self.device_id, self.config)
        elif self.config.tts == "fish":
            return TetosLiveTTS(self.mina_service, self.device_id, self.config)
        else:
            return TetosFileTTS(self.mina_service, self.device_id, self.config)

    async def wait_for_tts_finish(self):
        while True:
            if not await self.get_if_xiaoai_is_playing():
                break
            await asyncio.sleep(1)

    @staticmethod
    def _normalize(message: str) -> str:
        message = message.strip().replace(" ", "--")
        message = message.replace("\n", "，")
        message = message.replace('"', "，")
        message = message.replace("*", "")
        return message

    async def ask_gpt(
        self, query: str, chatbot: Chatbot | None = None
    ) -> AsyncIterator[str]:
        chatbot = chatbot or self.chatbot
        if not self.config.stream:
            async with asyncio.timeout(MODEL_TIMEOUT):
                answer = await chatbot.ask(query, **chatbot.config.gpt_options)
            message = self._normalize(answer) if answer else ""
            yield message
            return

        async def collect_stream(queue):
            async with asyncio.timeout(MODEL_TIMEOUT):
                async for message in chatbot.ask_stream(
                    query, **chatbot.config.gpt_options
                ):
                    await queue.put(message)

        self.polling_event.set()
        queue = self._stream_queue = asyncio.Queue()
        first = True
        is_eof = False
        task = asyncio.create_task(collect_stream(queue))
        task.add_done_callback(lambda _: queue.put_nowait(EOF))
        try:
            while not is_eof and self.last_record.empty():
                message = await queue.get()
                if message is EOF or not self.last_record.empty():
                    break
                # Never batch subsequent sentences into the first spoken line.
                while not first and len(message) < 80 and not queue.empty():
                    if (next_msg := queue.get_nowait()) is EOF:
                        is_eof = True
                        break
                    message += next_msg
                if message and (normalized := self._normalize(message)):
                    yield normalized
                    first = False
            if task.done():
                task.result()
        finally:
            self._stream_queue = None
            self.polling_event.clear()
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    async def get_if_xiaoai_is_playing(self):
        playing_info = await self.mina_service.player_get_status(self.device_id)
        return (playing_info or {}).get("status") == 1

    async def stop_if_xiaoai_is_playing(self):
        is_playing = await self.get_if_xiaoai_is_playing()
        if is_playing:
            self.log.debug("Muting xiaoai")
            # stop it
            await self.mina_service.player_pause(self.device_id)

    async def wakeup_xiaoai(self):
        return await miio_command(
            self.miio_service,
            self.config.mi_did,
            f"{self.config.wakeup_command} {WAKEUP_KEYWORD} 0",
        )

    async def _try_wake(self) -> bool:
        if not self.allow_implicit():
            return False
        epoch = self._wake_epoch
        confirmed = False
        try:
            async with asyncio.timeout(5):
                result = await self.wakeup_xiaoai()
            confirmed = type(result) is int and result == 0
        except Exception:
            pass
        if epoch != self._wake_epoch or not self.allow_implicit():
            return False
        self.last_wake = {"at": time.time(), "confirmed": confirmed}
        if confirmed:
            return self.last_record.empty()
        self.volume_warning("音箱未确认主动唤醒，请继续使用助手触发词")
        return False

    async def run_forever(self):
        await self.init_all_data()
        # A reconnect must stop both the poller and consumer before opening a new session.
        tasks = [
            asyncio.create_task(self.poll_latest_ask()),
            asyncio.create_task(self._listen()),
        ]
        try:
            await asyncio.gather(*tasks)
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

    async def _listen(self):
        print(
            f"Running xiaogpt now, 用 [green]{'/'.join(self._matcher.keywords)}[/] 开头来提问"
        )
        if self.config.start_conversation:
            print(f"或用 [green]{self.config.start_conversation}[/] 开始持续对话")
        while True:
            self.polling_event.set()
            new_record = await self.last_record.get()
            self.polling_event.clear()  # stop polling when processing the question
            async with self._speaking:
                await self._handle_record(new_record)

    async def _handle_record(self, record: dict):
        epoch = self._wake_epoch
        if not self.allow_implicit():
            self.in_conversation = False
            self._followup.close()
        raw = (record.get("query") or "").strip()
        keyword, query, method = self._route(record)
        continuous = self.in_conversation
        active = continuous or self._followup.active
        # Consume the wake before playback. A record queued during streaming
        # must never inherit permission from the previous question.
        self.in_conversation = False
        self._followup.close()
        if self.config.start_conversation and raw == self.config.start_conversation:
            await self.stop_if_xiaoai_is_playing()
            self._conversation_keyword = ""
            self.in_conversation = await self._try_wake()
            return
        end = self.config.end_conversation
        if (end and raw == end) or (active and is_stop(query or raw, end)):
            self._conversation_keyword = ""
            await self.stop_if_xiaoai_is_playing()
            return
        if self.need_change_prompt(record):
            if not active:
                self._change_prompt(raw)
            return
        if self.config.wake_diagnostics:
            self._report(kind="wake", method=method)
        if not query:
            return

        if self.config.mute_xiaoai:
            await self.stop_if_xiaoai_is_playing()
        else:
            await asyncio.sleep(8)  # Wait for XiaoAI's own reply.
        volume = effective_volume(self.config)
        async with reply_volume(
            self.mina_service, self.device_id, volume, self.volume_warning
        ):
            try:
                chatbot = self._chatbot_for(keyword)
            except (KeyError, ValueError) as exc:
                self.log.error("请检查 %s 的模型配置 (%s)", keyword, type(exc).__name__)
                if self.model_failed:
                    self.model_failed(
                        self.config.keyword_models.get(keyword, {}).get(
                            "api_key_env", "main"
                        )
                    )
                await self._failure_notice("这个助手还没配置好，请检查设置。", volume)
                return
            local = getattr(chatbot, "is_local_command", None)
            command = bool(local and local(query))
            if method in ("conversation", "followup"):
                if not self.allow_implicit():
                    return
                if command:
                    await self._failure_notice(
                        "请先叫助手名字，再使用这条指令。", volume
                    )
                    return
            answered = await self._answer(query, chatbot, record, volume, command)
        if (
            not answered
            or epoch != self._wake_epoch
            or is_stop(query, end)
            or not getattr(chatbot, "allow_followup", True)
            or not self.last_record.empty()
        ):
            return
        if continuous:
            self._conversation_keyword = keyword
            self.in_conversation = await self._try_wake()
        elif self.config.followup_seconds and await self._try_wake():
            if self.last_record.empty():
                self._followup.open(keyword, self.config.followup_seconds)

    async def _first(self, stream, prompt: str | None):
        delay = self.config.notice_delay_ms
        if not prompt or delay < 0:
            return await anext(stream, None)
        if delay == 0:
            await self._notice(prompt)
            return await anext(stream, None)
        # The timeout decides whether to speak, not whether to cancel the model.
        task = asyncio.create_task(anext(stream, None))
        try:
            done, _ = await asyncio.wait([task], timeout=delay / 1000)
            if not done and self.last_record.empty():
                await self._notice(prompt)
            return await task
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    async def _answer(
        self,
        query: str,
        chatbot: Chatbot,
        record: dict,
        volume: int | None,
        command: bool,
    ) -> bool:
        name = chatbot.config.assistant_name or chatbot.name
        prompt = None if volume == 0 or command else f"正在问{name}，请耐心等待"
        chatbot.voice_record_id = None
        chatbot.first_token_at = None
        started = time.monotonic()
        first_sentence_at = None
        stage = "model"
        status = "interrupted"

        async def ready(first, stream):
            nonlocal stage
            part = first
            while part is not None:
                yield part
                try:
                    part = await anext(stream, None)
                except Exception:
                    stage = "model"
                    raise

        try:
            async with (
                asyncio.timeout(300),
                aclosing(self.ask_gpt(query, chatbot)) as stream,
            ):
                first = await self._first(stream, prompt)
                if not first:
                    if self.last_record.empty():
                        raise ValueError("No speech returned")
                elif volume == 0:
                    async for _ in stream:
                        pass
                    status = "muted"
                else:
                    stage = "playback"
                    first_sentence_at = time.monotonic()
                    await self.speak(ready(first, stream))
                    status = "done"
                if not self.last_record.empty():
                    status = "interrupted"
        except Exception as exc:
            if stage == "playback":
                status = "playback_error"
                self.volume_warning("AI 语音播报失败，请检查音箱和播报设置")
            else:
                status = "timeout" if isinstance(exc, TimeoutError) else "model_error"
                if status == "timeout" and self.model_failed:
                    self.model_failed(
                        getattr(chatbot, "request_profile", chatbot.config.profile_id)
                    )
                self.volume_warning(
                    "语音模型请求超时" if status == "timeout" else "语音模型请求失败"
                )
                await self._failure_notice(f"{name}暂时无法回答，请稍后再试。", volume)
        finally:
            if chatbot.voice_record_id:

                def millis(at):
                    return round((at - started) * 1000) if at is not None else None

                self._report(
                    kind="answer",
                    record_id=chatbot.voice_record_id,
                    poll_ms=record.get("_poll_ms"),
                    first_token_ms=millis(chatbot.first_token_at),
                    first_sentence_ms=millis(first_sentence_at),
                    total_ms=millis(time.monotonic()),
                    status=status,
                )
        return status == "done" and not command

    async def speak(self, text_stream: AsyncIterator[str]) -> None:
        first_chunk = await text_stream.__anext__()
        # Detect the language from the first chunk
        # Add suffix '-' because tetos expects it to exist when selecting voices
        # however, the nation code is never used.
        lang = "zh-" if self.config.tts == "mi" else detect_language(first_chunk) + "-"

        async def gen():  # reconstruct the generator
            yield first_chunk
            async for text in text_stream:
                yield text

        await self.tts.synthesize(lang, gen())
