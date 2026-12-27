"""Route only the leading trigger in Xiaomi's transcript, keeping the question intact."""

from __future__ import annotations

import re
from typing import NamedTuple
from unicodedata import normalize

from pypinyin import lazy_pinyin

from xiaogpt.config import KEY_WORD, WAKEUP_KEYWORD

PAUSE = re.compile(r"[\s,，、。.!！?？:：…;；~～]*")
REPEATED = re.compile(r"([\u3400-\u9fff]{2,})\1")
KINSHIP = re.compile(r"小([哥弟姐妹叔姨])\1")


def compact(text: str) -> str:
    return normalize("NFKC", "".join(text.split())).lower()


def alias_list(value: str | list[str]) -> list[str]:
    if isinstance(value, str):
        return [s.strip() for s in re.split(r"[,，、\n]", value) if s.strip()]
    return value


def uses_pinyin(keyword: str, mode: str) -> bool:
    # Keep short commands such as 请 and 帮我 literal by default.
    return mode == "pinyin" or (
        mode == "auto" and bool(REPEATED.fullmatch(compact(keyword)))
    )


def sounds(text: str) -> tuple[str, ...]:
    syllables = lazy_pinyin(text, errors=list)
    # ASR can spell 小欧 and 小弟 with a Latin letter or transcribe 欧 as 哦.
    for i in range(1, len(syllables)):
        if syllables[i - 1] == "xiao":
            if syllables[i] == "o":
                syllables[i] = "ou"
            elif syllables[i] == "d":
                syllables[i] = "di"
    return tuple(syllables)


class Match(NamedTuple):
    keyword: str
    question: str
    method: str


class KeywordMatcher:
    def __init__(self, keywords, models, mode="auto", aliases=()):
        keywords = [keywords] if isinstance(keywords, str) else list(keywords)
        self.keywords = [*models, *keywords]
        self.literal: dict[str, tuple[str, str]] = {}
        self.phonetic: dict[tuple[str, ...], str | None] = {}
        self.conflict = False

        for word, item in models.items():
            self._add(
                word, item.get("keyword_match", "auto"), item.get("keyword_aliases", [])
            )
        for index, word in enumerate(keywords):
            self._add(word, mode, aliases if index == 0 else ())

        self.lengths = {len(text) for text in self.literal}
        self.max_length = max(self.lengths, default=0)
        # Collapse repetitions of short names only. Do not swallow a second
        # command word in "帮我，帮我妈妈写封信" or change four-character routes.
        self.names = {
            word
            for word in self.keywords
            if len(compact(word)) == 2 and compact(word) not in KEY_WORD
        }
        if self.phonetic:
            for text, (word, _) in self.literal.items():
                if self.phonetic.get(sounds(text), word) != word:
                    self.conflict = True

    def _add(self, word, mode, aliases):
        for phrase in (word, *alias_list(aliases)):
            text = compact(phrase)
            if not text:
                continue
            method = "exact" if phrase == word else "alias"
            if self.literal.setdefault(text, (word, method))[0] != word:
                self.conflict = True
        if uses_pinyin(word, mode):
            key = sounds(compact(word))
            if self.phonetic.setdefault(key, word) != word:
                # For hand-edited YAML, keep literal routes but never guess a model.
                self.phonetic[key] = None
                self.conflict = True

    def _prefix(self, query: str, pos: int) -> tuple[str, str, int] | None:
        prefix = ""
        best = None
        # Keep offsets in the original string. Only compare complete triggers, with
        # the longest prefix winning and literal matches taking priority on ties.
        for size in range(1, self.max_length + 1):
            if pos >= len(query):
                break
            prefix += query[pos]
            pos = PAUSE.match(query, pos + 1).end()
            if size not in self.lengths:
                continue
            text = compact(prefix)
            if literal := self.literal.get(text):
                word, method = literal
                best = word, method, pos
            elif self.phonetic and (word := self.phonetic.get(sounds(text))):
                best = word, "pinyin", pos
        return best

    def classify(self, query: str) -> tuple[Match | None, str]:
        """Return a route and a content-free category for optional counters."""
        query = query.strip()
        pos = len(WAKEUP_KEYWORD) if query.startswith(WAKEUP_KEYWORD) else 0
        pos = PAUSE.match(query, pos).end()
        first = self._prefix(query, pos)
        if not first:
            return None, "unmatched"
        word, method, end = first
        if word in self.names:
            while True:
                # An unbroken "小弟弟" is a noun. An explicit pause as in
                # "小弟，弟弟在做什么" still leaves the question intact.
                if KINSHIP.match(query, pos):
                    return None, "rejected"
                pos = end
                repeat = self._prefix(query, pos)
                if not repeat or repeat[0] not in self.names:
                    break
                if repeat[0] != word:
                    # Mixed names must not silently route to the wrong provider.
                    return None, "rejected"
                end = repeat[2]
        match = Match(word, query[end:], method)
        return match, method if match.question else "empty"

    def match(self, query: str) -> Match | None:
        return self.classify(query)[0]
