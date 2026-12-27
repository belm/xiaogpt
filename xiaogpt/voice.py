"""Local state for the one speech turn requested by an automatic speaker wake."""

from __future__ import annotations

import re
import time
from dataclasses import dataclass

from .config import WAKEUP_KEYWORD

STOP_WORDS = {"结束对话", "结束持续对话", "退出对话", "结束追问", "停止对话", "不用了"}
PRIVATE = re.compile(
    r"密码|验证码|密钥|口令|银行卡|身份证|私钥|助记词|手机号|"
    r"sk-[a-z0-9_-]{12,}|(?:api[ _-]?key|password|access[ _-]?token|authorization|cookie|bearer)[\s:=：]|"
    r"(?:\d[\s-]*){8}",
    re.I,
)


def safe_implicit(text: str) -> bool:
    return (
        bool(text)
        and not "".join(text.split()).lstrip("，,。.！!？?").startswith(WAKEUP_KEYWORD)
        and not PRIVATE.search(text)
    )


def is_stop(text: str, custom: str) -> bool:
    text = text.strip().rstrip("。！？!?，,、… ").strip()
    return text in STOP_WORDS or bool(custom and text == custom)


@dataclass
class Followup:
    keyword: str = ""
    opened_ms: int = 0
    deadline: float = 0.0

    def open(self, keyword: str, seconds: int):
        # Only called after an acknowledged hardware wake command.
        self.keyword = keyword
        self.opened_ms = int(time.time() * 1000)
        self.deadline = time.monotonic() + seconds

    def close(self):
        self.deadline = 0.0
        self.keyword = ""

    @property
    def active(self) -> bool:
        return time.monotonic() < self.deadline

    def accepts(self, timestamp: int | None, seconds: int) -> bool:
        # A queued transcript from before playback finished must never become
        # an implicit question, even if the cloud delivered it late.
        return (
            seconds > 0
            and self.active
            and type(timestamp) is int
            and self.opened_ms <= timestamp < self.opened_ms + seconds * 1000
        )
