"""One question may use one explicitly authorized backup before any text arrives."""

import asyncio
import time
from contextlib import aclosing

import republic
from republic.events import TextDelta

from xiaogpt.bot import Chatbot
from xiaogpt.voice import speech_hint
from . import magpie, web_search
from .learning import eligible, token_counts
from .memory import command
from .settings import Invalid

FIRST_TEXT_TIMEOUT = 25


class Reply:
    def __init__(self, bot, query):
        self.bot = bot
        self.query = query
        self.config = bot.config
        self.fallback_from = ""
        self.usage = None
        self.trace = {}
        self.search = None
        self.notice = ""

    def _approved(self):
        bot = self.bot
        if (
            bot.settings is None
            or bot.isolated
            or bot.store.private
            or bot.epoch != bot.privacy.generation
            or asyncio.current_task().cancelling()
            or (bot.interrupted and bot.interrupted())
            or bot.is_local_command(self.query)
            or command(self.query)
            or not eligible(self.query, "")
        ):
            return None
        return bot.settings.fallback(bot.config)

    def _binding(self, target):
        if target is None:
            return None
        return (
            getattr(self.bot.settings, "revision", None),
            self.bot.memory.generation[self.bot.source],
            target.profile_id,
            target.api_base,
            target.api_format,
            target.model,
        )

    async def run(self, options, *, streaming):
        bot = self.bot
        mode = (
            bot.settings.search_mode(self.config.profile_id) if bot.settings else "off"
        )
        term = web_search.term_for(self.query, mode)
        if term is None:
            messages = await bot.prepare_messages(self.query, self.trace)
            granted = self._binding(self._approved())
        else:
            try:
                result = await web_search.lookup(bot, self.query, term)
            except magpie.SearchError as exc:
                self.notice = str(exc)
                bot.allow_followup = False
                yield self.notice
                return
            self.search = result.public()
            messages = web_search.messages(self.config, self.query, result)
            # Existing backup consent covers only the original question. Never
            # send web material there or retry without evidence.
            granted = None
        timeout = FIRST_TEXT_TIMEOUT if granted else None
        try:
            with bot.store.health.track_model(self.config.profile_id):
                async with aclosing(
                    self._request(bot, messages, options, streaming, timeout)
                ) as parts:
                    async for part in parts:
                        yield part
            return
        except Exception:
            # Cancellation and generator closure propagate without forwarding.
            # Even a partial first sentence must never be replayed.
            if not granted or bot.first_token_at is not None:
                raise
            target = self._approved()
            if self._binding(target) != granted:
                raise

        # No previous messages, shared notes, primary options, or follow-on route.
        self.config = target
        self.fallback_from = bot.config.assistant_name or bot.name
        backup = Chatbot(target)
        try:
            with bot.store.health.track_model(self.config.profile_id):
                async with aclosing(
                    self._request(
                        backup, backup._messages(self.query), {}, streaming, None
                    )
                ) as parts:
                    async for part in parts:
                        yield part
        finally:
            await backup.close()

    async def _request(self, client, messages, options, streaming, timeout):
        self.bot.request_profile = client.config.profile_id
        if self.bot.source == "voice" and client.config.brief_voice:
            hint = speech_hint(self.query)
            if messages[0].role == "system":
                messages[0] = republic.system(messages[0].text + "\n" + hint)
            else:
                messages.insert(0, republic.system(hint))
        # Keep the service silent, including on private turns. Start the clock
        # on raw text deltas before the speaker buffers complete sentences.
        async with asyncio.timeout(timeout) as deadline:
            if streaming:
                async with client.model.stream(messages, **options) as stream:
                    async for event in stream:
                        if not isinstance(event, TextDelta) or not event.chunk:
                            continue
                        if self.bot.first_token_at is None:
                            if not event.chunk.strip():
                                continue
                            self.bot.first_token_at = time.monotonic()
                            deadline.reschedule(None)
                        yield event.chunk
                response = stream.response
            else:
                response = await client.model.chat(messages, **options)

        if not response.text or not response.text.strip():
            raise Invalid("模型返回了空回答")
        self.usage = token_counts(response)
        if self.bot.first_token_at is None:
            self.bot.first_token_at = time.monotonic()
            yield response.text
        # A later primary turn may use plain answer text, never provider metadata.
        message = (
            republic.assistant(response.text)
            if self.fallback_from
            else response.message
        )
        self.bot._add_history(self.query, message)
