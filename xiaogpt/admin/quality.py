"""Conservative checks on proposed automatic notes. Never edit user-pinned notes."""

import re
import unicodedata
from collections import defaultdict

# Only these labels can come from model output. Do not store free-form explanations.
SKIPS = {
    "question": "普通提问",
    "temporary": "仅本次需要",
    "duplicate": "已有相同记忆",
    "conflict": "与已有记忆冲突",
    "uncertain": "依据不足",
    "sensitive": "涉及隐私",
    "expired": "时间已过",
    "irrelevant": "缺少长期价值",
}
PREFERENCE = re.compile(
    r"(?:我|用户|本人)?(?:现在|已经|以后|从此|平时)?"
    r"(不再喜欢|不再爱|不再|不喜欢|不爱|已经戒掉|戒掉|戒|讨厌|从不|不|喜欢|爱|偏爱|喜爱|偏好)"
    r"(喝|吃|听|看|用|玩)?(.{1,30}?)了?$"
)
NEGATIVE = re.compile(r"不|戒|讨厌|从不")
CORRECTION = re.compile(
    r"戒|不再|改成|改为|改名|换成|从现在|从今|以后|今后|现在|已经|不[吃喝].+了"
)
TRANSIENT = re.compile(r"今天|今晚|这次|本次|暂时|如果|假如|假设|明天|开玩笑")
IDENTITY = re.compile(
    r"(?:我|用户)?(?:的)?(家[的里]*[猫狗]|名字|昵称|最喜欢的颜色)(?:名字)?(?:叫做|叫|是|改成|改为)(.{1,16})"
)


def normalize(text):
    text = unicodedata.normalize("NFKC", text).casefold()
    return re.sub(r"[\s，,。.!！?？、:：]", "", text)


def claim(text):
    """Match narrow, unambiguous claims. Never collapse people or qualified habits."""
    text = normalize(text)
    if m := IDENTITY.fullmatch(text):
        subject = m[1][-1] if m[1].startswith("家") else m[1]
        return ("identity", subject), m[2]
    if m := PREFERENCE.fullmatch(text):
        verb, action, subject = m.groups()
        if verb in {"不", "不再", "从不"} and not action:
            return None
        if re.search("但|只在|有时|偶尔|不太|除了|因为|而且|或者|改成|以前", subject):
            return None
        # Foods/drinks use the same object for “喜欢喝茶” and “戒茶”.
        if action in ("喝", "吃"):
            action = None
        return ("preference", action, subject), not NEGATIVE.match(verb)
    return None


def protected(note):
    return note["source"] != "auto" or bool(note.get("pattern"))


def resolve(notes, key, text, quote):
    """Return the target, canonical text and a fixed local rejection reason."""
    target = next((n for n in notes if n["id"] == key), None)
    if key is not None and (not target or protected(target)):
        return key, text, "目标受保护或已变更"
    new = claim(text)
    normalized = normalize(text)
    duplicate = None
    conflicts = []
    for item in notes:
        old = claim(item["text"])
        if normalize(item["text"]) == normalized or (new and old == new):
            if protected(item):
                return key, text, "已有受保护的相同记忆"
            if duplicate:
                continue
            duplicate = item
        elif new and old and new[0] == old[0]:
            conflicts.append(item)
    if conflicts:
        if any(protected(n) for n in conflicts):
            return key, text, "与受保护的记忆冲突"
        if len(conflicts) > 1 or duplicate or key not in (None, conflicts[0]["id"]):
            return key, text, "存在多条冲突，未覆盖"
        if (
            TRANSIENT.search(quote)
            or not CORRECTION.search(quote)
            or claim(quote) != new
        ):
            return key, text, "变更依据不足，保留原记忆"
        return conflicts[0]["id"], text, ""
    if duplicate:
        return duplicate["id"], duplicate["text"], ""
    if target and (old := claim(target["text"])):
        if TRANSIENT.search(quote):
            return key, text, "变更依据不足，保留原记忆"
        if new and old[0] != new[0]:
            return key, text, "变更对象不一致，保留原记忆"
    return key, text, ""


def overlaps(notes):
    groups = defaultdict(list)
    for n in notes:
        pair = claim(n["text"])
        slot, value = pair or (("exact", normalize(n["text"])), True)
        groups[slot].append((n, value))
    return (group for group in groups.values() if len(group) > 1)


def suppressed(notes):
    """Pick one newest, explicit note per claim. Omit unresolved contradictions."""
    hidden = set()
    for group in overlaps(notes):
        hidden.update(n["id"] for n, _ in group)
        preferred = [(n, v) for n, v in group if n["source"] != "auto"] or group
        if len({value for _, value in preferred}) == 1:
            hidden.remove(preferred[0][0]["id"])
    return hidden


def review(notes):
    """Flag existing overlaps for review without deleting historical data."""
    issues = {}
    for group in overlaps(notes):
        label = "可能重复" if len({v for _, v in group}) == 1 else "可能冲突"
        for note, _ in group:
            issues[note["id"]] = label
    return issues
