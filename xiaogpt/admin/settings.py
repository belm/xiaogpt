"""Edit only the speaker and model fields exposed by the local console."""

from __future__ import annotations

import os
import re
import secrets
import tempfile
from copy import deepcopy
from pathlib import Path
from urllib.parse import urlsplit

import yaml

from xiaogpt.config import Config, valid_volume
from xiaogpt.keywords import KeywordMatcher, alias_list, uses_pinyin
from .tailnet import bypass_model_proxy

SERVICE = "xiaomi-sound.llm"
FLAGS = ("mute_xiaoai", "stream", "use_command")
RETENTION = (0, 7, 30, 90, 365)


class Invalid(ValueError):
    pass


def field(data, name, maximum, label, *, required=True):
    value = data.get(name, "")
    if (
        not isinstance(value, str)
        or len(value) > maximum
        or (required and not value.strip())
    ):
        raise Invalid(f"请检查{label}，最多 {maximum} 个字符")
    return value.strip()


def validate_profile(data, original):
    name = field(data, "name", 24, "助手名称")
    keyword = field(data, "keyword", 40, "触发词")
    if not re.fullmatch(r"[\w \-]+", keyword) or not keyword.replace(" ", ""):
        raise Invalid("触发词只能使用文字、数字、空格和短横线")
    mode = data.get("keyword_match", original.get("keyword_match", "auto"))
    if mode not in ("auto", "exact", "pinyin"):
        raise Invalid("请选择触发词匹配方式")
    aliases = alias_list(
        data.get("keyword_aliases", original.get("keyword_aliases", []))
    )
    if (
        not isinstance(aliases, list)
        or len(aliases) > 10
        or any(
            not isinstance(s, str)
            or not s.strip()
            or not re.fullmatch(r"[\w \-]{1,40}", s)
            for s in aliases
        )
    ):
        raise Invalid(
            "最多填写 10 个别名，每个限 40 个字，可用文字、数字、空格和短横线"
        )
    model = field(data, "model", 160, "模型 ID").removeprefix("openai:")
    if not re.fullmatch(r"[\w./:+-]+", model):
        raise Invalid("模型 ID 格式不正确")
    base = field(data, "base", 512, "接口地址").rstrip("/")
    try:
        parts = urlsplit(base)
        valid = (
            parts.scheme in ("https", "http")
            and parts.hostname
            and parts.username is None
            and not parts.query
            and not parts.fragment
            and parts.port != 0
            and not re.search(r"[\s\\]", base)
        )
    except ValueError:
        valid = False
    if not valid:
        raise Invalid("请填写完整的 HTTP 或 HTTPS 接口地址，不要包含凭据或查询参数")
    fmt = data.get("format", "chat")
    if fmt not in ("chat", "responses"):
        raise Invalid("请检查接口格式")
    prompt = field(data, "prompt", 4000, "系统提示词", required=False)
    return keyword, {
        "assistant_name": name,
        "keyword_match": mode,
        "keyword_aliases": list(dict.fromkeys(s.strip() for s in aliases)),
        "api_base": base,
        "model": "openai:" + model,
        "api_format": fmt,
        "prompt": prompt,
    }


def profiles(raw):
    yield "main", raw["keyword"][0], raw
    for keyword, item in raw.get("keyword_models", {}).items():
        yield item["api_key_env"], keyword, item


def matcher(raw):
    return KeywordMatcher(
        raw["keyword"],
        raw.get("keyword_models", {}),
        raw.get("keyword_match", "auto"),
        raw.get("keyword_aliases", []),
    )


class Settings:
    def __init__(self, path: Path, ring):
        self.path = path
        self.ring = ring
        self.raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        if isinstance(self.raw.get("keyword"), str):
            self.raw["keyword"] = [self.raw["keyword"]]
        self.revision = secrets.token_hex(8)
        self.keys = {}
        self.reload_keys()

    def reload_keys(self):
        keys = {}
        for _, _, item in profiles(self.raw):
            base = item["api_base"]
            bypass_model_proxy(base)
            try:
                keys[base] = self.ring.get_password(SERVICE, base) or ""
            except Exception:
                keys[base] = ""
        self.keys = keys

    def device_settings(self):
        return {
            "hardware": self.raw["hardware"],
            "did": str(self.raw.get("mi_did", "")),
            "days": self.raw.get("history_days", 30),
            **{name: bool(self.raw.get(name)) for name in FLAGS},
        }

    def public(self):
        rows = []
        for pid, kw, item in profiles(self.raw):
            mode = item.get("keyword_match", "auto")
            rows.append(
                {
                    "id": pid,
                    "keyword": kw,
                    "keyword_match": mode,
                    "keyword_aliases": alias_list(item.get("keyword_aliases", [])),
                    "uses_pinyin": uses_pinyin(kw, mode),
                    "name": item.get("assistant_name", kw),
                    "base": item["api_base"],
                    "model": item["model"].removeprefix("openai:"),
                    "format": item.get("api_format", "chat"),
                    "prompt": item.get("prompt", self.raw.get("prompt", "")),
                    "has_key": bool(self.keys.get(item["api_base"])),
                }
            )
        return {
            "profiles": rows,
            "revision": self.revision,
            "ai_volume": self.raw.get("ai_volume"),
            **self.device_settings(),
        }

    def recognize(self, query):
        match = matcher(self.raw).match(query)
        if not match:
            return {"matched": False}
        item = self.raw.get("keyword_models", {}).get(match.keyword, self.raw)
        return {
            "matched": bool(match.question),
            "name": item.get("assistant_name", match.keyword),
            "method": match.method,
            "question": match.question,
        }

    def config(self):
        # The original CLI still supports env variables. The console uses only the exact
        # endpoint's Keychain entry, never a key inherited from another model.
        data = {
            k: deepcopy(v)
            for k, v in self.raw.items()
            if k in Config.__dataclass_fields__ and Config.__dataclass_fields__[k].init
        }
        data["api_key"] = self.keys.get(data["api_base"], "")
        if not data["api_key"]:
            raise Invalid("请在语音助手中补全主助手的密钥")
        cfg = Config(**data)
        cfg.keyword_keys = {
            pid: self.keys.get(p["api_base"], "")
            for pid, _, p in profiles(self.raw)
            if pid != "main"
        }
        return cfg

    def for_profile(self, pid):
        for profile, kw, _ in profiles(self.raw):
            if profile == pid:
                return self.config().for_keyword(kw)
        raise Invalid("助手不存在，请刷新页面")

    def prepare_profile(self, data):
        raw = deepcopy(self.raw)
        pid = data.get("id", "")
        existing = {key: (word, p) for key, word, p in profiles(raw)}
        if pid and pid not in existing:
            raise Invalid("助手已变更，请刷新页面")
        word, item = validate_profile(data, existing[pid][1] if pid else {})
        for key, (kw, other) in existing.items():
            if key == pid:
                continue
            if other.get("assistant_name") == item["assistant_name"]:
                raise Invalid("助手名称已被使用")
            if kw == word:
                raise Invalid("触发词与其他助手重复")
        key = field(data, "key", 2048, "API 密钥", required=False)
        if key and (
            not key.isascii() or not key.isprintable() or re.search(r"\s", key)
        ):
            raise Invalid("请检查 API 密钥格式")
        if not key and not self.keys.get(item["api_base"]):
            raise Invalid("该接口未保存密钥，请填写新密钥")
        if pid == "main":
            raw.update(item, keyword=[word, *raw["keyword"][1:]])
        else:
            extras = raw.setdefault("keyword_models", {})
            if pid:
                old, original = existing[pid]
                del extras[old]
                item = {**original, **item}
            else:
                item["api_key_env"] = (
                    "XIAOGPT_" + secrets.token_hex(6).upper() + "_API_KEY"
                )
            extras[word] = item
        if matcher(raw).conflict:
            raise Invalid("触发词或别名与其他助手重复或同音，请换一种说法")
        return raw, item, key

    def test_config(self, data):
        _, item, key = self.prepare_profile(data)
        return Config(
            **{k: item[k] for k in ("api_base", "api_format", "model", "prompt")},
            api_key=key or self.keys[item["api_base"]],
        )

    def save(self, data):
        if data.get("revision") != self.revision:
            raise Invalid("配置已更新，请刷新后再编辑")
        raw = deepcopy(self.raw)
        key = base = ""
        match data.get("action"):
            case "profile":
                raw, item, key = self.prepare_profile(data)
                base = item["api_base"]
            case "delete":
                word = next(
                    (
                        kw
                        for pid, kw, _ in profiles(raw)
                        if pid != "main" and pid == data.get("id")
                    ),
                    None,
                )
                if word is None:
                    raise Invalid("不能删除主助手或不存在的助手")
                del raw["keyword_models"][word]
            case "settings":
                hardware = field(data, "hardware", 32, "硬件型号").upper()
                did = field(data, "did", 32, "设备 DID")
                if not re.fullmatch("[A-Z0-9_-]+", hardware) or not re.fullmatch(
                    "[0-9]+", did
                ):
                    raise Invalid("请检查硬件型号和数字设备 DID")
                if type(data.get("days")) is not int or data["days"] not in RETENTION:
                    raise Invalid("请选择记录保留时间")
                if "ai_volume" in data:
                    volume = data["ai_volume"]
                    if volume is None:
                        raw.pop("ai_volume", None)
                    elif valid_volume(volume):
                        raw["ai_volume"] = volume
                    else:
                        raise Invalid("AI 回答音量须为 0 到 100 的整数")
                raw.update(hardware=hardware, mi_did=did, history_days=data["days"])
                for name in FLAGS:
                    if type(data.get(name)) is not bool:
                        raise Invalid("请检查服务选项")
                    raw[name] = data[name]
            case _:
                raise Invalid("不支持的操作")
        if raw == self.raw and not key:
            return False
        # Write the new file first. A Keychain error must not replace the working config.
        old_key = self.ring.get_password(SERVICE, base) if key else None
        with tempfile.NamedTemporaryFile(
            dir=self.path.parent, mode="w", encoding="utf-8", delete=False
        ) as tmp:
            temp = Path(tmp.name)
            try:
                yaml.safe_dump(raw, tmp, allow_unicode=True, sort_keys=False)
                tmp.flush()
                os.fsync(tmp.fileno())
                try:
                    if key:
                        self.ring.set_password(SERVICE, base, key)
                    os.replace(temp, self.path)
                except Exception:
                    # macOS keyring replaces a password by deleting the previous item.
                    if key:
                        saved = self.ring.get_password(SERVICE, base)
                        if old_key and saved != old_key:
                            self.ring.set_password(SERVICE, base, old_key)
                        elif not old_key and saved == key:
                            self.ring.delete_password(SERVICE, base)
                    raise
            finally:
                temp.unlink(missing_ok=True)
        self.raw = raw
        self.revision = secrets.token_hex(8)
        self.reload_keys()
        return True
