"""Local state for the one speech turn requested by an automatic speaker wake."""

from __future__ import annotations

import re
import time
from dataclasses import dataclass

from .config import WAKEUP_KEYWORD

STOP_WORDS = {
    "结束对话",
    "结束持续对话",
    "退出对话",
    "结束追问",
    "停止对话",
    "不用了",
    "就这样",
    "先这样",
    "不用继续了",
    "不用了谢谢",
    "谢谢不用了",
    "没事了",
    "再见",
}
LONG_FORM = re.compile(
    r"展开|详细|仔细讲|具体(?:说|讲|解释|怎么)|说清楚|多说|接着讲|继续讲|"
    r"讲完|从头到尾|一步一步|分步骤|完整|故事|童话|朗读|背诵|逐字|全文|长一点|长篇"
)


def speech_hint(question: str) -> str:
    style = (
        "这一轮按要求完整展开，分成适合听的短句，故事要有结尾。"
        if LONG_FORM.search(question)
        else "通常只用一两句、约六十个字以内直接回答，先说结论。"
        "用户要求展开、创作或逐步讲解时按需说完整，保留必要的安全提醒。"
    )
    return (
        "回答将通过音箱播报。"
        + style
        + "使用自然口语，避免表格、链接和排版符号，不要例行反问。"
    )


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
    return re.sub(r"[，,、\s]", "", text) in STOP_WORDS or bool(
        custom and text == custom
    )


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
