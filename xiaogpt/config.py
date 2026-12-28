from __future__ import annotations

import argparse
import json
import os
import re
from dataclasses import dataclass, field, replace
from typing import Any, Iterable, Literal

import yaml

from xiaogpt.utils import validate_proxy

LATEST_ASK_API = "https://userprofile.mina.mi.com/device_profile/v2/conversation?source=dialogu&hardware={hardware}&timestamp={timestamp}&limit=2"
COOKIE_TEMPLATE = "deviceId={device_id}; serviceToken={service_token}; userId={user_id}"
WAKEUP_KEYWORD = "小爱同学"

HARDWARE_COMMAND_DICT = {
    # hardware: (tts_command, wakeup_command)
    "LX06": ("5-1", "5-5"),
    "L05B": ("5-3", "5-4"),
    "S12": ("5-1", "5-5"),  # 第一代小爱，型号 MDZ-25-DA
    "S12A": ("5-1", "5-5"),
    "LX01": ("5-1", "5-5"),
    "L06A": ("5-1", "5-5"),
    "LX04": ("5-1", "5-4"),
    "L05C": ("5-3", "5-4"),
    "L17A": ("7-3", "7-4"),
    "X08E": ("7-3", "7-4"),
    "LX05A": ("5-1", "5-5"),  # 小爱红外版
    "LX5A": ("5-1", "5-5"),  # 小爱红外版
    "L07A": ("5-1", "5-5"),  # Redmi 小爱音箱 Play(l7a)
    "L15A": ("7-3", "7-4"),
    "X6A": ("7-3", "7-4"),  # 小米智能家庭屏 6
    "X10A": ("7-3", "7-4"),  # 小米智能家庭屏 10
    # add more here
}

DEFAULT_COMMAND = ("5-1", "5-5")

# Official API key environment variables, used when `api_key` is not given
PROVIDER_API_KEY_ENVS = {
    "openai": "OPENAI_API_KEY",
    "doubao": "ARK_API_KEY",
}

KEY_WORD = ("帮我", "请")
CHANGE_PROMPT_KEY_WORD = ("更改提示词",)
PROMPT = "以下请用 300 字以内回答，请只回答文字不要带链接"
# simulate_xiaoai_question
MI_ASK_SIMULATE_DATA = {
    "code": 0,
    "message": "Success",
    "data": '{"bitSet":[0,1,1],"records":[{"bitSet":[0,1,1,1,1],"answers":[{"bitSet":[0,1,1,1],"type":"TTS","tts":{"bitSet":[0,1],"text":"Fake Answer"}}],"time":1677851434593,"query":"Fake Question","requestId":"fada34f8fa0c3f408ee6761ec7391d85"}],"nextEndTime":1677849207387}',
}


def valid_volume(value: object) -> bool:
    return type(value) is int and 0 <= value <= 100


def validate_voice(
    followup_seconds,
    notice_delay_ms,
    wake_diagnostics,
    quiet_hours,
    brief_voice=True,
    health_notifications=True,
):
    if type(followup_seconds) is not int or not 0 <= followup_seconds <= 120:
        raise ValueError("追问时长须为 0 到 120 秒的整数")
    if type(notice_delay_ms) is not int or not -1 <= notice_delay_ms <= 30000:
        raise ValueError("提示延迟须为 -1 到 30000 毫秒的整数")
    if type(wake_diagnostics) is not bool:
        raise ValueError("请检查唤醒诊断开关")
    if type(brief_voice) is not bool or type(health_notifications) is not bool:
        raise ValueError("请检查语音精简和健康通知开关")
    if quiet_hours is not None and (
        not isinstance(quiet_hours, dict)
        or set(quiet_hours) != {"start", "end", "volume"}
        or not valid_volume(quiet_hours["volume"])
        or quiet_hours["start"] == quiet_hours["end"]
        or any(
            not isinstance(t, str)
            or not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", t)
            for t in (quiet_hours["start"], quiet_hours["end"])
        )
    ):
        raise ValueError("请选择不同的起止时间和 0 到 100 的整数音量")


@dataclass
class Config:
    hardware: str = "LX06"
    account: str = os.getenv("MI_USER", "")
    password: str = os.getenv("MI_PASS", "")
    # Republic model spec in the form of `provider:model`
    model: str = os.getenv("XIAOGPT_MODEL", "openai:gpt-4o-mini")
    # Defaults to REPUBLIC_<PROVIDER>_API_KEY / REPUBLIC_<PROVIDER>_API_BASE when not given
    api_key: str = field(default="", repr=False)
    api_base: str | None = None
    # Chat API format, e.g. "chat" for OpenAI-compatible services
    api_format: str | None = None
    volc_access_key: str = os.getenv("VOLC_ACCESS_KEY", "")
    volc_secret_key: str = os.getenv("VOLC_SECRET_KEY", "")
    proxy: str | None = None
    mi_did: str = os.getenv("MI_DID", "")
    keyword: Iterable[str] = KEY_WORD
    keyword_match: Literal["auto", "exact", "pinyin"] = "auto"
    keyword_aliases: list[str] = field(default_factory=list)
    wake_diagnostics: bool = False
    followup_seconds: int = 0
    brief_voice: bool = True
    health_notifications: bool = True
    notice_delay_ms: int = 1500
    quiet_hours: dict | None = None
    # Additional triggers select independent models on the same speaker.
    keyword_models: dict[str, dict[str, Any]] = field(default_factory=dict)
    # The local service can supply keys directly without exporting them to its environment.
    keyword_keys: dict[str, str] | None = field(default=None, init=False, repr=False)
    profile_id: str = field(default="main", init=False)
    assistant_name: str = ""
    change_prompt_keyword: Iterable[str] = CHANGE_PROMPT_KEY_WORD
    prompt: str = PROMPT
    mute_xiaoai: bool = False
    ai_volume: int | None = None
    cookie: str = ""
    use_command: bool = False
    verbose: int = 0
    start_conversation: str = "开始持续对话"
    end_conversation: str = "结束持续对话"
    stream: bool = False
    tts: Literal[
        "mi", "edge", "azure", "openai", "baidu", "google", "volc", "minimax", "fish"
    ] = "mi"
    tts_options: dict[str, Any] = field(default_factory=dict)
    gpt_options: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        validate_voice(
            self.followup_seconds,
            self.notice_delay_ms,
            self.wake_diagnostics,
            self.quiet_hours,
            self.brief_voice,
            self.health_notifications,
        )
        if self.ai_volume is not None and not valid_volume(self.ai_volume):
            raise ValueError("ai_volume must be null or an integer from 0 to 100")
        if self.proxy:
            validate_proxy(self.proxy)
        if "model" in self.gpt_options:
            # Backward compatibility: `gpt_options.model` overrides the model name
            model = self.gpt_options.pop("model")
            if ":" not in model:
                model = f"{self.model.split(':', 1)[0]}:{model}"
            self.model = model
        if ":" not in self.model:
            raise ValueError(
                f"Invalid model {self.model!r}, it must be in the form of `provider:model`, "
                "e.g. openai:gpt-4o-mini"
            )
        if not self.api_key:
            # Also read the key from the provider's official environment variable
            provider = self.model.split(":", 1)[0]
            if env := PROVIDER_API_KEY_ENVS.get(provider):
                self.api_key = os.getenv(env, "")

    def for_keyword(self, keyword: str) -> Config:
        if keyword not in self.keyword_models:
            return self
        settings = self.keyword_models[keyword]
        # Never fall back to the primary provider's key for a different endpoint.
        env = settings["api_key_env"]
        key = (
            os.getenv(env) if self.keyword_keys is None else self.keyword_keys.get(env)
        )
        if not key:
            raise ValueError(f"Missing API key in {env} for {keyword}")
        profile = replace(
            self,
            model=settings["model"],
            api_base=settings["api_base"],
            api_format=settings.get("api_format", "chat"),
            api_key=key,
            assistant_name=settings.get("assistant_name", ""),
            prompt=settings.get("prompt", self.prompt),
            keyword=[keyword],
            keyword_match=settings.get("keyword_match", "auto"),
            keyword_aliases=settings.get("keyword_aliases", []),
            keyword_models={},
            gpt_options={},
        )
        profile.profile_id = env
        return profile

    @property
    def tts_command(self) -> str:
        return HARDWARE_COMMAND_DICT.get(self.hardware, DEFAULT_COMMAND)[0]

    @property
    def wakeup_command(self) -> str:
        return HARDWARE_COMMAND_DICT.get(self.hardware, DEFAULT_COMMAND)[1]

    @classmethod
    def from_options(cls, options: argparse.Namespace) -> Config:
        config = {}
        if options.config:
            config = cls.read_from_file(options.config)
        for key, value in vars(options).items():
            if value is not None and key in cls.__dataclass_fields__:
                config[key] = value
        if config.get("tts") == "volc":
            config.setdefault("tts_options", {}).setdefault(
                "access_key", config.get("volc_access_key")
            )
            config.setdefault("tts_options", {}).setdefault(
                "secret_key", config.get("volc_secret_key")
            )
        elif config.get("tts") == "fish":
            config.setdefault("tts_options", {}).setdefault(
                "api_key", config.get("fish_api_key")
            )
            if voice := config.get("fish_voice_key"):
                config.setdefault("tts_options", {}).setdefault("voice", voice)

        return cls(**config)

    @classmethod
    def read_from_file(cls, config_path: str) -> dict:
        result = {}
        with open(config_path, "rb") as f:
            if config_path.endswith(".json"):
                config = json.load(f)
            else:
                config = yaml.safe_load(f)
            for key, value in config.items():
                if value is None:
                    continue
                if key == "keyword":
                    if not isinstance(value, list):
                        value = [value]
                    value = [kw for kw in value if kw]
                elif key == "openai_key":
                    key = "api_key"
                elif key == "enable_edge_tts":
                    key, value = "tts", "edge"
                if (
                    key in cls.__dataclass_fields__
                    and cls.__dataclass_fields__[key].init
                ):
                    result[key] = value
        return result
