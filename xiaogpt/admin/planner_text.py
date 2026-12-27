"""Parse common Chinese scheduling instructions on the local Mac."""

import re
import unicodedata
from datetime import datetime, timedelta

from .settings import Invalid

DAY = timedelta(days=1)
STAMP = "%Y-%m-%dT%H:%M:%S"
REPEATS = {"once": "", "daily": "每天", "weekdays": "周一至周五"}
EXAMPLE = "请说具体的时间和事项，例如明天上午九点提醒我开会，或五分钟后提醒我喝水。"
NUMBER = r"[0-9零〇一二两三四五六七八九十]{1,4}"
RELATIVE = re.compile(
    rf"(半个?小时|{NUMBER}个?小时(?:{NUMBER}分钟)?|{NUMBER}分钟)(?:以|之)?后"
)
VERB = re.compile(r"提醒(?:一下)?我?|叫我|(?:定时)?播报")
SETUP = re.compile(r"(?:设(?:置)?|创建|添加|新建|新增)(?:一个|个)?(?:提醒|日程)")
CLOCK = re.compile(
    rf"(?P<day>今天|明天|后天|每天|每日|每个工作日|每周一到周五|工作日|今晚|明晚|今早|明早)?"
    rf"(?P<period>凌晨|清晨|早上|早晨|上午|中午|下午|晚上|傍晚)?"
    rf"(?P<hour>{NUMBER})(?::(?P<digits>\d{{2}})|[点时]"
    rf"(?P<minute>半|一刻|三刻|{NUMBER}(?:分|(?=[,，]?(?:{VERB.pattern}))))?整?)"
)
LIST = re.compile(
    r"(?:请|帮我|请帮我)?(?:查询|看看|查看|说说|播报|告诉我|读一下|列出)?"
    r"(?:一下)?(?:我(?:的)?)?(今天|今日|明天|明日|后天)?"
    r"我?的?有?(?:哪些|什么|几个|所有的?|全部的?)?(?:日程|提醒|安排|简报)(?:有哪些|是什么|有几个|吗)?"
)
CANCEL = re.compile(
    r"(?:请|请帮我|帮我)?(?:取消|关闭|停掉|暂停|删除)(.*)(?:提醒|日程|播报)(.*)"
)
BRIEFINGS = {
    "今日简报",
    "每日简报",
    "今日日程",
    "今天的日程",
    "今天的安排",
    "当天日程",
    "日程",
}
PUNCT = " ,，、。.!！?？:："


def _number(text):
    text = text.translate(str.maketrans("零〇一二两三四五六七八九", "001223456789"))
    if "十" in text:
        left, _, right = text.partition("十")
        if len(left) <= 1 and len(right) <= 1 and "十" not in right:
            return int(left or 1) * 10 + int(right or 0)
    elif text.isdigit():
        return int(text)
    raise Invalid(EXAMPLE)


def _minutes(text):
    if text.startswith("半"):
        return 30
    hours, _, minutes = text.partition("小时")
    if not _:
        return _number(text[:-2])
    return _number(hours.rstrip("个")) * 60 + (_number(minutes[:-2]) if minutes else 0)


def next_date(due, repeat, now):
    """Advance by calendar days rather than 24-hour durations."""
    if repeat == "once":
        return due
    due = due.replace(year=now.year, month=now.month, day=now.day)
    if due <= now:
        due += DAY
    while repeat == "weekdays" and due.weekday() >= 5:
        due += DAY
    return due


def _parse_time(text, now):
    if relative := RELATIVE.match(text):
        minutes = _minutes(relative[1])
        if not 1 <= minutes <= 24 * 60:
            raise Invalid("相对时间请设在一分钟到二十四小时之间。")
        return now + timedelta(minutes=minutes), "once", text[relative.end() :]
    match = CLOCK.match(text)
    if not match:
        raise Invalid(EXAMPLE)
    day, period = match["day"], match["period"]
    hour = _number(match["hour"])
    minute = match["digits"] or match["minute"] or "0"
    parts = {"半": 30, "一刻": 15, "三刻": 45}
    minute = parts[minute] if minute in parts else _number(minute.rstrip("分"))
    if not 0 <= hour <= 23 or not 0 <= minute <= 59:
        raise Invalid("请使用有效的小时和分钟。")
    if period in ("下午", "晚上", "傍晚") or day in ("今晚", "明晚"):
        if hour == 12:
            raise Invalid("凌晨十二点请用二十四小时制零点，并说明是哪一天。")
        if hour < 12:
            hour += 12
    elif period == "中午" and 1 <= hour <= 5:
        hour += 12
    elif period == "凌晨" and hour == 12:
        hour = 0
    due = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if day in ("每天", "每日", "每个工作日", "工作日", "每周一到周五"):
        repeat = "daily" if day in ("每天", "每日") else "weekdays"
        due = next_date(due, repeat, now)
    else:
        repeat = "once"
        if day in ("明天", "明晚", "明早"):
            due += DAY
        elif day == "后天":
            due += 2 * DAY
        elif due <= now:
            if day:
                raise Invalid("今天这个时间已过，请指定一个未来时间。")
            due += DAY
    return due, repeat, text[match.end() :]


def normalized(query):
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", query)).strip(PUNCT)


def recognizes(text):
    return bool(
        LIST.fullmatch(text)
        or CANCEL.fullmatch(text)
        or SETUP.search(text)
        or re.search(r"提醒(?:一下)?我|定时播报", text)
        or (re.search(r"点|分钟后|小时后|:\d\d", text) and VERB.search(text))
    )


def parse_create(text, now):
    text = re.sub(
        rf"^(?:麻烦你?|请你?)?(?:帮我)?(?:{SETUP.pattern})?",
        "",
        text,
    )
    text = text.lstrip(PUNCT).removeprefix("在")
    verb = VERB.match(text)
    if verb:
        text = text[verb.end() :].lstrip(PUNCT).removeprefix("在")
    due, repeat, tail = _parse_time(text, now)
    tail = tail.lstrip(PUNCT)
    if action := VERB.match(tail):
        verb = action
        tail = tail[action.end() :].strip(PUNCT)
    if not tail:
        raise Invalid(EXAMPLE)
    kind = "reminder"
    if verb and "播报" in verb[0]:
        kind = "briefing" if tail in BRIEFINGS else "broadcast"
    return {"kind": kind, "title": tail, "repeat": repeat, "due": due.strftime(STAMP)}


def spoken_time(due, repeat="once"):
    day = REPEATS[repeat] or f"{due.month}月{due.day}日"
    minute = f"{due.minute}分" if due.minute else "整"
    return f"{day}{due.hour}点{minute}"
