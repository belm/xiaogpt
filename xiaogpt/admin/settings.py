"""Edit only the speaker and model fields exposed by the local console."""

from __future__ import annotations

import os
import re
import secrets
import tempfile
from copy import deepcopy
from ipaddress import ip_address
from pathlib import Path
from urllib.parse import urlsplit

import yaml

from xiaogpt.config import Config, valid_volume
from xiaogpt.keywords import KeywordMatcher, alias_list, uses_pinyin
from .tailnet import TAILNET, bypass_model_proxy
from .voice_settings import voice_public, voice_update

SERVICE = "xiaomi-sound.llm"
MEMORY_SERVICE = SERVICE + ".memory"
SEARCH_SERVICE = SERVICE + ".magpie"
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


def validate_key(data, saved):
    key = field(data, "key", 2048, "API 密钥", required=False)
    if key and (not key.isascii() or not key.isprintable() or re.search(r"\s", key)):
        raise Invalid("请检查 API 密钥格式")
    if not key and not saved:
        raise Invalid("该接口未保存密钥，请填写新密钥")
    return key


def search_url(value):
    """A bearer token may travel over plain HTTP only on loopback or the tailnet."""
    try:
        parts = urlsplit(value)
        host = parts.hostname
        if (
            not host
            or parts.username is not None
            or parts.port == 0
            or re.search(r"[\s\\?#]", value)
            or not value.isprintable()
        ):
            raise ValueError
        if parts.scheme == "https":
            return value
        if parts.scheme == "http":
            if host == "localhost":
                return value
            address = ip_address(host)
            if address.is_loopback or address in TAILNET:
                return value
    except ValueError:
        pass
    raise Invalid(
        "请填写不含凭据和查询参数的 HTTPS 地址，本机和 Tailscale IP 可用 HTTP"
    )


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
    return keyword, {
        "assistant_name": name,
        "keyword_match": mode,
        "keyword_aliases": list(dict.fromkeys(s.strip() for s in aliases)),
        **validate_model(data),
        "prompt": field(data, "prompt", 4000, "系统提示词", required=False),
    }


def validate_model(data):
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
    return {"api_base": base, "model": "openai:" + model, "api_format": fmt}


def public_model(item, key):
    return {
        "base": item["api_base"],
        "model": item["model"].removeprefix("openai:"),
        "format": item.get("api_format", "chat"),
        "has_key": bool(key),
    }


def profiles(raw):
    yield "main", raw["keyword"][0], raw
    for keyword, item in raw.get("keyword_models", {}).items():
        yield item["api_key_env"], keyword, item


def _routes(raw):
    # A grant is tied to both concrete profiles and providers. Never infer a new
    # destination when a profile disappears, or gets pointed at a different API.
    return {
        pid: [p["api_base"], p["model"], p.get("api_format") or "chat"]
        for pid, _, p in profiles(raw)
    }


def _grants(raw):
    routes = _routes(raw)
    result = {}
    for pid, grant in raw.get("failovers", {}).items():
        target = grant.get("id")
        if (
            pid in routes
            and target in routes
            and pid != target
            and routes[pid] == grant.get("source")
            and routes[target] == grant.get("target")
        ):
            result[pid] = grant
    return result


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
        self.reload_keys()

    @property
    def memory_model(self):
        return self.raw.get("memory_model")

    def _read_key(self, service, base):
        bypass_model_proxy(base)
        try:
            return self.ring.get_password(service, base) or ""
        except Exception:
            return ""

    def reload_keys(self):
        self.keys = {
            p["api_base"]: self._read_key(SERVICE, p["api_base"])
            for _, _, p in profiles(self.raw)
        }
        self.memory_key = ""
        self.search_key = ""
        url = self.raw.get("web_search", {}).get("url")
        if url:
            self.search_key = self._read_key(SEARCH_SERVICE, search_url(url))
        if self.memory_model is not None:
            item = self.memory_model
            base = item["api_base"]
            service = MEMORY_SERVICE if item.get("separate_key") else SERVICE
            if service == SERVICE and base in self.keys:
                self.memory_key = self.keys[base]
            else:
                self.memory_key = self._read_key(service, base)

    def device_settings(self):
        return {
            "hardware": self.raw["hardware"],
            "did": str(self.raw.get("mi_did", "")),
            "days": self.raw.get("history_days", 30),
            **{name: bool(self.raw.get(name)) for name in FLAGS},
            **voice_public(self.raw),
        }

    def public(self):
        rows = []
        grants = _grants(self.raw)
        for pid, kw, item in profiles(self.raw):
            mode = item.get("keyword_match", "auto")
            rows.append(
                {
                    "id": pid,
                    "fallback": grants.get(pid, {}).get("id", ""),
                    "keyword": kw,
                    "keyword_match": mode,
                    "keyword_aliases": alias_list(item.get("keyword_aliases", [])),
                    "uses_pinyin": uses_pinyin(kw, mode),
                    "name": item.get("assistant_name", kw),
                    **public_model(item, self.keys.get(item["api_base"])),
                    "prompt": item.get("prompt", self.raw.get("prompt", "")),
                }
            )
        return {
            "profiles": rows,
            "web_search": {
                "url": self.raw.get("web_search", {}).get("url", ""),
                "modes": {p["id"]: self.search_mode(p["id"]) for p in rows},
                "has_key": bool(self.search_key),
            },
            "memory_model": (
                public_model(self.memory_model, self.memory_key)
                if self.memory_model is not None
                else None
            ),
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

    def fallback(self, config):
        grant = _grants(self.raw).get(config.profile_id)
        if not grant or grant["source"] != [
            config.api_base,
            config.model,
            config.api_format or "chat",
        ]:
            return None
        try:
            target = self.for_profile(grant["id"])
        except ValueError:
            return None
        if (
            grant["target"]
            == [target.api_base, target.model, target.api_format or "chat"]
            and target.api_key
        ):
            return target
        return None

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
        key = validate_key(data, self.keys.get(item["api_base"]))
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

    def prepare_memory_model(self, data):
        item = validate_model(data)
        base = item["api_base"]
        current = self.memory_model or {}
        same = base == current.get("api_base")
        saved = self.memory_key if same else self.keys.get(base)
        key = validate_key(data, saved)
        if key or (same and current.get("separate_key")):
            item["separate_key"] = True
        return item, key, saved

    def search_mode(self, pid):
        return self.raw.get("web_search", {}).get("modes", {}).get(pid, "off")

    def prepare_search(self, data):
        url = search_url(field(data, "url", 512, "Magpie MCP 地址"))
        saved = (
            self.search_key if url == self.raw.get("web_search", {}).get("url") else ""
        )
        token = field(data, "key", 2048, "搜索密钥", required=False)
        key = validate_key({"key": token.removeprefix("Bearer ")}, saved)
        return url, key, saved

    def memory_config(self, data=None):
        if data is None:
            item, key = self.memory_model, self.memory_key
        else:
            item, new_key, saved = self.prepare_memory_model(data)
            key = new_key or saved
            bypass_model_proxy(item["api_base"])
        if item is None or not key:
            # Config would otherwise look up a provider key in the environment.
            raise Invalid("请为记忆分析模型设置密钥")
        return Config(
            **{k: item[k] for k in ("api_base", "api_format", "model")},
            api_key=key,
            prompt="",
        )

    def test_config(self, data):
        if data.get("action") == "memory_model":
            return self.memory_config(data)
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
        service = SERVICE
        match data.get("action"):
            case "followup":
                seconds = data.get("seconds")
                if type(seconds) is not int or seconds not in (0, 15):
                    raise Invalid("快捷追问可选择 15 秒或关闭")
                voice_update(raw, {"followup_seconds": seconds})
            case "restore":
                from .backup import restore

                raw = restore(self, data)
            case "fallback":
                pid = field(data, "id", 128, "助手")
                other = field(data, "target", 128, "备用助手", required=False)
                routes = _routes(raw)
                if pid not in routes or (
                    other and (other not in routes or pid == other)
                ):
                    raise Invalid("请选择另一位可用的助手")
                grants = _grants(raw)
                if other:
                    if not all(self.keys.get(routes[p][0]) for p in (pid, other)):
                        raise Invalid("请先设置两位助手的接口密钥")
                    grants[pid] = dict(
                        id=other, source=routes[pid], target=routes[other]
                    )
                else:
                    grants.pop(pid, None)
                raw["failovers"] = grants
            case "web_search":
                base, key, _ = self.prepare_search(data)
                modes = data.get("modes")
                if (
                    not isinstance(modes, dict)
                    or modes.keys() != _routes(raw).keys()
                    or any(
                        mode not in ("off", "manual", "auto") for mode in modes.values()
                    )
                ):
                    raise Invalid("请为每位助手选择联网模式")
                raw["web_search"] = {"url": base, "modes": dict(modes)}
                service = SEARCH_SERVICE
            case "memory_model":
                if data.get("mode") == "original":
                    raw.pop("memory_model", None)
                elif data.get("mode") == "dedicated":
                    item, key, _ = self.prepare_memory_model(data)
                    raw["memory_model"] = item
                    base = item["api_base"]
                    service = MEMORY_SERVICE
                else:
                    raise Invalid("请选择记忆分析方式")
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
                raw.get("web_search", {}).get("modes", {}).pop(data["id"], None)
            case "settings":
                voice_update(raw, data)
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
        if "failovers" in raw:
            # Remove stale grants on write so reverting a URL cannot revive consent.
            grants = _grants(raw)
            if grants:
                raw["failovers"] = grants
            else:
                raw.pop("failovers")
        if raw == self.raw and not key:
            return False
        # Write the new file first. A Keychain error must not replace the working config.
        old_key = self.ring.get_password(service, base) if key else None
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
                        self.ring.set_password(service, base, key)
                    os.replace(temp, self.path)
                except Exception:
                    # macOS keyring replaces a password by deleting the previous item.
                    if key:
                        saved = self.ring.get_password(service, base)
                        if old_key and saved != old_key:
                            self.ring.set_password(service, base, old_key)
                        elif not old_key and saved == key:
                            self.ring.delete_password(service, base)
                    raise
            finally:
                temp.unlink(missing_ok=True)
        self.raw = raw
        self.revision = secrets.token_hex(8)
        self.reload_keys()
        return True
