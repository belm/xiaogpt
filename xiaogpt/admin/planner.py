"""Persistent local reminders. Only the configured speaker receives due text."""

import asyncio
import logging
import re
from datetime import datetime, timedelta

from xiaogpt.tts.volume import scheduled_volume
from . import planner_text as words
from .memory import CREDENTIAL
from .privacy import confidential
from .settings import Invalid, field

logger = logging.getLogger(__name__)
GRACE = timedelta(minutes=5)
LIMIT = 100
LENGTH = 100
PRIVATE = re.compile(r"https?://|[\w.+-]+@[\w.-]+\.\w+|(?:\d[ -]*){8}", re.I)


def _stamp(when):
    return when.strftime(words.STAMP)


def _date(value):
    return datetime.strptime(value, words.STAMP)


def _now():
    return datetime.now().replace(microsecond=0)


def _schedule(data, now):
    kind, repeat = data.get("kind"), data.get("repeat")
    if kind not in ("reminder", "broadcast", "briefing") or repeat not in (
        "once",
        "daily",
        "weekdays",
    ):
        raise Invalid("请选择日程类型和重复方式")
    title = (
        "今日简报" if kind == "briefing" else field(data, "title", LENGTH, "播报内容")
    )
    if not title.isprintable() or CREDENTIAL.search(title) or PRIVATE.search(title):
        raise Invalid("请使用简短的纯文字，请勿在提醒里保存密码、联系方式或密钥")
    try:
        due = _date(data["due"])
        if _stamp(due) != data["due"]:
            raise ValueError
        if repeat != "once":
            due = words.next_date(due, repeat, now)
        if due <= now or datetime.fromtimestamp(due.timestamp()) != due:
            raise ValueError
    except (KeyError, TypeError, ValueError, OverflowError, OSError):
        raise Invalid("请按照音箱所在 Mac 的本地时间选择有效的未来日期和时间") from None
    return kind, title, repeat, _stamp(due)


class Planner:
    def __init__(self, store):
        self.store = store
        self.db = store.db
        self.lock = asyncio.Lock()
        self.db.execute("""
            CREATE TABLE IF NOT EXISTS planner_items (
                id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL,
                title TEXT NOT NULL, repeat TEXT NOT NULL, due TEXT NOT NULL,
                enabled INTEGER NOT NULL DEFAULT 1, version INTEGER NOT NULL DEFAULT 1,
                result TEXT NOT NULL DEFAULT '', previous TEXT NOT NULL DEFAULT ''
            )
        """)

    def _items(self, *, active=False):
        where = "WHERE enabled=1" if active else ""
        return self.db.execute(
            f"""SELECT * FROM planner_items {where}
                ORDER BY enabled DESC, CASE WHEN enabled THEN due END, due DESC, id"""
        ).fetchall()

    def public(self):
        return {
            "items": [dict(r) for r in self._items()],
            "now": _stamp(_now()),
            "zone": datetime.now().astimezone().strftime("UTC%z"),
            "limit": LIMIT,
            "length": LENGTH,
            "grace": int(GRACE.total_seconds() // 60),
            "private": self.store.private,
        }

    def _get(self, data):
        key = data.get("id")
        if type(key) is not int or not 0 < key < 2**63:
            raise Invalid("请指定要操作的日程")
        item = self.db.execute(
            "SELECT * FROM planner_items WHERE id=?", (key,)
        ).fetchone()
        version = data.get("version")
        if not item or type(version) is not int or version != item["version"]:
            raise Invalid("日程已变更，请刷新后重试")
        if item["result"] == "sending":
            raise Invalid("这条日程正在播报，请稍后再试")
        return item

    def _add(self, schedule):
        if self.db.execute("SELECT count(*) FROM planner_items").fetchone()[0] >= LIMIT:
            raise Invalid(f"最多保存 {LIMIT} 条日程，请先删除不需要的日程")
        self.db.execute(
            "INSERT INTO planner_items(kind,title,repeat,due) VALUES (?,?,?,?)",
            schedule,
        )

    def update(self, data):
        action = data.get("action")
        if self.store.private and action not in ("delete", "pause"):
            raise Invalid("隐私模式中，暂不创建、修改或启用日程")
        now = _now()
        if action == "save" and "id" not in data:
            self._add(_schedule(data, now))
        else:
            row = self._get(data)
            key = row["id"]
            if action == "save":
                self.db.execute(
                    """UPDATE planner_items SET kind=?, title=?, repeat=?, due=?, enabled=1,
                       version=version+1, result='', previous='' WHERE id=?""",
                    (*_schedule(data, now), key),
                )
            elif action == "delete":
                self.db.execute("DELETE FROM planner_items WHERE id=?", (key,))
            elif action == "resume" and not row["enabled"]:
                *_, due = _schedule(dict(row), now)
                self.db.execute(
                    "UPDATE planner_items SET due=?,enabled=1,version=version+1 WHERE id=?",
                    (due, key),
                )
            elif action == "pause" and row["enabled"]:
                self.db.execute(
                    "UPDATE planner_items SET enabled=0,version=version+1 WHERE id=?",
                    (key,),
                )
            else:
                raise Invalid("不支持的日程操作")
        return self.public()

    @staticmethod
    def recognizes(query):
        return words.recognizes(words.normalized(query))

    def command(self, query, private=False):
        text = words.normalized(query)
        if not words.recognizes(text):
            return None
        if self.store.private:
            return "隐私模式中，已暂停语音管理日程和定时播报。"
        if private or confidential(query) or confidential(text):
            return "这轮提问按隐私处理，不会读取或保存日程。"
        now = _now()
        try:
            if match := words.CANCEL.fullmatch(text):
                return self._cancel(match[1] + match[2])
            if match := words.LIST.fullmatch(text):
                day = match[1]
                if not day and "简报" not in text:
                    return self._agenda(now)
                offset = 2 if day == "后天" else 1 if day in ("明天", "明日") else 0
                return self._agenda(now, now.date() + offset * words.DAY)
            data = words.parse_create(text, now)
            schedule = _schedule(data, now)
            self._add(schedule)
            kind, title, repeat, due = schedule
            verb = "提醒你" if kind == "reminder" else "播报"
            return f"已安排{words.spoken_time(_date(due),repeat)}{verb}{title}。"
        except Invalid as exc:
            return str(exc)

    def _cancel(self, query):
        query = query.strip(words.PUNCT).removesuffix("的").strip(words.PUNCT)
        rows = self._items(active=True)
        if query in ("所有", "全部", "全部的", "所有的"):
            return "请在后台的日程提醒中逐条管理。"
        if query in ("刚才", "刚刚", "上一个", "最近一次"):
            rows = sorted(rows, key=lambda r: r["id"], reverse=True)[:1]
        elif query:
            rows = [r for r in rows if words.normalized(r["title"]) == query]
        if not rows:
            return "没有找到匹配的日程。"
        if len(rows) != 1:
            return "有多条日程，请说出完整内容，或到后台选择要取消的日程。"
        item = rows[0]
        self.update({"action": "pause", "id": item["id"], "version": item["version"]})
        return f"已暂停{item['title']}，可在后台重新启用或删除。"

    def _agenda(self, now, day=None):
        items = []
        for r in self._items(active=True):
            due = _date(r["due"])
            if due <= now or r["result"] == "sending":
                continue
            if day:
                if r["kind"] == "briefing" or due.date() > day:
                    continue
                if due.date() != day and (
                    r["repeat"] == "once"
                    or r["repeat"] == "weekdays"
                    and day.weekday() >= 5
                ):
                    continue
                due = datetime.combine(day, due.time())
            items.append((due, r["title"]))
        prefix = (
            f"{day.month}月{day.day}日，星期{'一二三四五六日'[day.weekday()]}，"
            if day
            else ""
        )
        if not items:
            return prefix + "暂无待办日程。"
        entries = []
        for due, title in sorted(items)[:3]:
            when = words.spoken_time(due)
            if day:
                when = when.split("日", 1)[1]
            entries.append(when + "，" + title[:20])
        return prefix + f"还有{len(items)}项日程。" + "。".join(entries) + "。"

    def _complete(self, row, now, result):
        due = _date(row["due"])
        repeat = row["repeat"]
        # After downtime the latest occurrence may still be within the grace
        # period. Never retry the occurrence that was already being dispatched.
        after = max(due, now - GRACE) if result in ("missed", "interrupted") else now
        next_due = words.next_date(due, repeat, after)
        self.db.execute(
            """UPDATE planner_items SET result=?,previous=due,due=?,enabled=?,
               version=version+1 WHERE id=?""",
            (result, _stamp(next_due), int(repeat != "once"), row["id"]),
        )
        if result in ("error", "interrupted", "missed"):
            self.store.event(
                {
                    "error": "日程播报失败，已跳过本次",
                    "interrupted": "日程播报中断，已跳过本次",
                    "missed": "日程已过期，已跳过本次",
                }[result],
                "error",
            )

    def _due(self, runtime, now):
        # Drain stale entries before waiting. Otherwise a large backlog can
        # consume the entire grace period of a reminder due right now.
        while True:
            row = self.db.execute(
                """SELECT * FROM planner_items WHERE enabled=1 AND due<=?
                   ORDER BY due,id LIMIT 1""",
                (_stamp(now),),
            ).fetchone()
            if not row:
                return
            due = _date(row["due"])
            raw = runtime.settings.raw
            if row["result"] == "sending":
                result = "interrupted"
            elif now - due >= GRACE:
                result = "missed"
            elif self.store.paused or self.store.private:
                result = "skipped"
            elif any(
                scheduled_volume(raw.get("ai_volume"), raw.get("quiet_hours"), when)
                == 0
                for when in (due, now)
            ):
                result = "muted"
            else:
                return row
            self._complete(row, now, result)

    async def tick(self, runtime):
        async with self.lock:
            now = _now()
            row = self._due(runtime, now)
            if not row:
                return
            speaker = runtime.speaker
            if not speaker or not speaker.last_poll_at:
                return
            text = row["title"]
            if row["kind"] == "briefing":
                text = self._agenda(now, now.date())
            elif row["kind"] == "reminder":
                text = "提醒你，" + text
            self.db.execute(
                "UPDATE planner_items SET result='sending' WHERE id=?", (row["id"],)
            )
            try:
                async with asyncio.timeout(120):
                    result = await speaker.announce(text)
            except Exception:
                result = "error"
            if result == "busy":
                self.db.execute(
                    "UPDATE planner_items SET result=? WHERE id=?",
                    (row["result"], row["id"]),
                )
                return
            self._complete(
                row,
                max(now, _now()),
                result if result in ("done", "muted") else "error",
            )

    async def run(self, runtime):
        while True:
            try:
                await self.tick(runtime)
            except Exception as exc:
                logger.error("Planner cycle failed (%s)", type(exc).__name__)
            await asyncio.sleep(3)
