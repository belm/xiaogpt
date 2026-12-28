"""Portable settings only. Restore never imports addresses, tokens, or authorizations."""

import json
import secrets
import time
from copy import deepcopy
from hashlib import sha256

from xiaogpt.config import valid_volume
from .memory import CREDENTIAL, endpoint
from .settings import (
    FLAGS,
    Invalid,
    _grants,
    matcher,
    profiles,
    validate_model,
    validate_profile,
)
from .voice_settings import voice_public, voice_update

SCHEMA = "xiaogpt-settings-v1"
MAX_BYTES = 48 * 1024
SPEAKER = {
    "mute_xiaoai": "打断小爱原生回答",
    "use_command": "使用 MIoT 指令播报",
    "stream": "流式回答",
    "ai_volume": "AI 回答音量",
    "followup_seconds": "连续追问时长（秒）",
    "notice_delay_ms": "等待提示延迟（毫秒）",
    "quiet_hours": "定时音量",
    "wake_diagnostics": "触发诊断",
    "brief_voice": "精简语音回答",
    "health_notifications": "Mac 健康通知",
}
ASSISTANT = {
    "name": "名称",
    "keyword": "触发词",
    "keyword_match": "匹配方式",
    "keyword_aliases": "别名",
    "model": "模型 ID",
    "format": "接口格式",
}
MODEL = {"endpoint", "model", "format"}
INVALID = "备份格式不正确，请选择由 XiaoGPT 导出的配置文件"


def _identity(pid):
    # Local environment variable names can themselves identify the owner.
    return "main" if pid == "main" else sha256(pid.encode()).hexdigest()


def _model(item):
    return {
        "endpoint": endpoint(item["base"]),
        "model": item["model"],
        "format": item["format"],
    }


def _check_size(payload):
    try:
        encoded = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode()
    except (TypeError, ValueError, RecursionError):
        raise Invalid(INVALID) from None
    if len(encoded) > MAX_BYTES:
        raise Invalid("配置备份超过 48 KB，无法导入或导出")


def export_settings(settings):
    """Use an allow-list, including for nested values. Nothing here grants access."""
    data = settings.public()
    memory = data["memory_model"]
    result = {
        "schema": SCHEMA,
        "speaker": {
            **{k: data[k] for k in (*FLAGS, "ai_volume")},
            **voice_public(settings.raw),
        },
        "assistants": [
            {
                "slot": _identity(item["id"]),
                **_model(item),
                **{k: item[k] for k in ASSISTANT},
            }
            for item in data["profiles"]
        ],
        "analyzer": _model(memory) if memory else None,
    }
    _validate(result)
    return result


def _fields(obj, names):
    if not isinstance(obj, dict) or obj.keys() != set(names):
        raise Invalid(INVALID)


def _validate(payload):
    _check_size(payload)
    _fields(payload, ("schema", "speaker", "assistants", "analyzer"))
    items = payload["assistants"]
    if payload["schema"] != SCHEMA or not isinstance(items, list) or not items:
        raise Invalid(INVALID)
    speaker = payload["speaker"]
    # Earlier v1 exports lack both switches. Preserve the local choices on import.
    legacy = SPEAKER.keys() - {"brief_voice", "health_notifications"}
    _fields(
        speaker,
        legacy if isinstance(speaker, dict) and speaker.keys() == legacy else SPEAKER,
    )
    if any(type(speaker[k]) is not bool for k in FLAGS) or (
        speaker["ai_volume"] is not None and not valid_volume(speaker["ai_volume"])
    ):
        raise Invalid("备份中的播报设置无效")
    if speaker["quiet_hours"] is not None:
        _fields(speaker["quiet_hours"], ("start", "end", "volume"))
    voice_update({}, speaker)
    slots = set()
    for item in items:
        _fields(item, set(ASSISTANT) | {"endpoint", "slot"})
        slot = item["slot"]
        if (
            not isinstance(slot, str)
            or slot in slots
            or (slot != "main" and not _fingerprint(slot))
            or not isinstance(item["keyword_aliases"], list)
        ):
            raise Invalid(INVALID)
        slots.add(slot)
        # Check only the portable settings. The address stays on the local Mac.
        validate_profile({**item, "base": "https://backup.invalid"}, {})
        if not _fingerprint(item["endpoint"]):
            raise Invalid(INVALID)
    if "main" not in slots:
        raise Invalid(INVALID)
    if (memory := payload["analyzer"]) is not None:
        _fields(memory, MODEL)
        if not _fingerprint(memory["endpoint"]):
            raise Invalid(INVALID)
        validate_model({**memory, "base": "https://backup.invalid"})
    public_text = json.dumps(payload, ensure_ascii=False)
    if CREDENTIAL.search(public_text) or "://" in public_text:
        raise Invalid("配置中含有疑似凭据，请检查名称、别名和模型 ID")


def _fingerprint(value):
    return (
        isinstance(value, str)
        and len(value) == 64
        and set(value) <= set("0123456789abcdef")
    )


def _plan(settings, payload):
    _validate(payload)
    public = settings.public()
    original = export_settings(settings)
    raw = deepcopy(settings.raw)
    changes, skipped = [], []

    def diff(label, old, new):
        if old == new:
            return False
        changes.append({"label": label, "before": old, "after": new})
        return True

    speaker = original["speaker"] | payload["speaker"]
    for name, label in SPEAKER.items():
        if diff(label, original["speaker"][name], speaker[name]):
            if name in FLAGS or name == "ai_volume":
                if speaker[name] is None:
                    raw.pop(name, None)
                else:
                    raw[name] = speaker[name]
    if any(original["speaker"][name] != speaker[name] for name in voice_public(raw)):
        voice_update(raw, speaker)

    # Match a backed-up assistant to an authorized local slot. On another Mac
    # a newly created assistant may have the same name but a different ID.
    slots = {_identity(p["id"]): p for p in public["profiles"]}
    names = {p["name"]: p for p in public["profiles"] if p["id"] != "main"}
    updates = {}
    for src in payload["assistants"]:
        dest = slots.get(src["slot"]) or names.get(src["name"])
        if not dest or endpoint(dest["base"]) != src["endpoint"]:
            skipped.append(f"{src['name']} · 请先在本机配置相同的助手和接口")
            continue
        if not dest["has_key"]:
            skipped.append(f"{dest['name']} · 请先在本机保存接口密钥")
            continue
        if dest["id"] in updates:
            raise Invalid("多个备份条目对应同一助手，请检查助手名称")
        word, item = validate_profile({**src, "base": dest["base"]}, {})
        normalized = {
            **src,
            "name": item["assistant_name"],
            "keyword": word,
            "keyword_aliases": item["keyword_aliases"],
            "model": item["model"].removeprefix("openai:"),
        }
        fields = {}
        for key, label in ASSISTANT.items():
            if (
                diff(f"{dest['name']} · {label}", dest[key], normalized[key])
                and key != "keyword"
            ):
                target = {"name": "assistant_name", "format": "api_format"}.get(
                    key, key
                )
                fields[target] = item[target]
        updates[dest["id"]] = word, fields

    extras, names, words = {}, set(), set(raw["keyword"][1:])
    for pid, old, profile in list(profiles(raw)):
        word, fields = updates.get(pid, (old, {}))
        profile.update(fields)
        if word != old:
            # Legacy settings may derive an assistant's name from the keyword.
            profile.setdefault("assistant_name", old)
        name = profile.get("assistant_name", word)
        if name in names or word in words:
            raise Invalid("恢复后助手名称或触发词重复，请先检查本机配置")
        names.add(name)
        words.add(word)
        if pid == "main":
            raw["keyword"][0] = word
        else:
            extras[word] = profile
    if "keyword_models" in raw:
        raw["keyword_models"] = extras
    if matcher(raw).conflict:
        raise Invalid("恢复后触发词或别名重复或同音，请先检查本机助手")

    # A different model invalidates the local user's prior failover consent.
    # Restrict the calculation to current grants so stale grants cannot revive.
    if "failovers" in raw:
        active = _grants(settings.raw)
        kept = _grants({**raw, "failovers": active})
        labels = {p["id"]: p["name"] for p in public["profiles"]}
        for pid, route in active.items():
            if pid not in kept:
                diff(
                    f"{labels[pid]} · 备用助手",
                    labels[route["id"]],
                    "关闭（模型已更改）",
                )
        if kept:
            raw["failovers"] = kept
        else:
            raw.pop("failovers")

    memory = payload["analyzer"]
    dest = public["memory_model"]
    if memory:
        if (
            not dest
            or endpoint(dest["base"]) != memory["endpoint"]
            or not dest["has_key"]
        ):
            skipped.append("记忆分析模型 · 请先在本机配置相同接口和密钥")
        else:
            checked = validate_model({**memory, "base": dest["base"]})
            for name, key in (("model", "model"), ("format", "api_format")):
                value = checked[key].removeprefix("openai:")
                if diff(f"记忆分析 · {ASSISTANT[name]}", dest[name], value):
                    raw["memory_model"][key] = checked[key]
    return raw, changes, skipped


def preview(settings, payload):
    _, changes, skipped = _plan(settings, payload)
    token = secrets.token_urlsafe(24)
    # Keep only the validated preview for a short time, in this process.
    settings.restore_preview = (
        token,
        time.monotonic() + 300,
        settings.revision,
        deepcopy(payload),
        deepcopy(changes),
    )
    return {
        "token": token,
        "revision": settings.revision,
        "changes": changes,
        "skipped": skipped,
    }


def restore(settings, data):
    """Return a candidate for Settings.save's existing atomic file replacement."""
    saved = getattr(settings, "restore_preview", None)
    if (
        not saved
        or data.get("token") != saved[0]
        or time.monotonic() > saved[1]
        or settings.revision != saved[2]
        or data.get("revision") != saved[2]
        or data.get("backup") != saved[3]
    ):
        raise Invalid("预览已过期或配置已更改，请重新选择备份文件")
    settings.restore_preview = None
    raw, changes, _ = _plan(settings, saved[3])
    if changes != saved[4]:
        raise Invalid("本机可恢复内容已变更，请重新预览")
    if not changes:
        raise Invalid("没有可恢复的配置变更")
    return raw
