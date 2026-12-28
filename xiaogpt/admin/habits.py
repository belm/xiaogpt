"""Local topic matching, selective recall and a daily count of distinct days."""

import re
import time
from collections import Counter
from datetime import date, datetime, timedelta

from . import quality
from .analysis_log import differences
from .settings import Invalid

CATEGORIES = ("fact", "preference", "habit", "plan", "style", "topic")
RECALL_COUNT = 12
RECALL_CHARS = 1400
HORIZON = 30
THRESHOLD = 3
DAY = 86400

# The local review only counts broad, non-sensitive topics. Never keep a second
# copy of a question, infer individual identity, or persist a generated topic.
TOPICS = {
    "天气和穿衣": r"天气|温度|气温|下雨|下雪|降雨|降温|带伞|穿衣|穿什么|冷不冷|热不热",
    "饮食和烹饪": r"早餐|晚餐|午餐|早饭|午饭|晚饭|菜谱|做饭|怎么做菜|吃什|好吃|清淡|口味|不吃|辣椒|忌口|海鲜|素食|食谱|餐厅",
    "饮品": r"饮料|饮品|喝什么|喝点|咖啡|牛奶|果汁|奶茶|喝茶|红茶|白茶|绿茶|乌龙茶",
    "路线和交通": r"路况|堵车|通勤|地铁|公交|交通|开车|路线|导航",
    "运动锻炼": r"运动|跑步|健身|骑车|骑行|游泳|瑜伽|徒步|爬山|锻炼",
    "音乐": r"放首歌|音乐|歌曲|歌单|听歌|唱歌|这首歌|专辑",
    "故事和儿歌": r"讲个故事|童话|儿歌|睡前故事|儿童故事|讲故事|寓言",
    "图书和电影": r"哪本书|读书|阅读|小说|电影|电视剧|纪录片|影视",
    "语言学习": r"英语|英文|单词|口语|外语|翻译|怎么读|日语|法语",
    "旅行": r"景点|出游|旅游|旅行|酒店|住宿|机票|行程|攻略",
    "宠物": r"宠物|(?<!熊)猫|狗|小鸟|鹦鹉|金鱼",
    "园艺": r"园艺|浇水|施肥|多肉|盆栽|养花",
    "日程": r"计划|安排|日程|什么时候去",
}
SKIP = re.compile(r"(?<!要)不要|别再|不想|不再|别提|隐私|忘记|假如|假设|如果|翻译这句")


def topics(text):
    return {name for name, pattern in TOPICS.items() if re.search(pattern, text)}


def classify(text):
    for category, pattern in (
        ("style", r"回答|回复|先说结论|语速|少说废话|简短一点|说话方式|播报时"),
        ("plan", r"下周|下个月|下月|明天|后天|今晚|这周末|本周|计划去|计划在"),
        ("topic", r"最近|这阵子|这几天|近期|目前在"),
        ("habit", r"习惯|经常|每天|每周|通常|总是|常在"),
        ("preference", r"喜欢|偏好|爱吃|爱喝|不爱|不喝|不吃|戒|讨厌|偏爱|口味|倾向"),
    ):
        if re.search(pattern, text):
            return category
    return "fact"


def automatic_expiry(category, until, text, created):
    """Expire temporary model notes relative to their evidence, never on retry."""
    if category not in ("plan", "topic"):
        return None
    start = datetime.fromtimestamp(created).date()
    end = start + timedelta(days=6 if category == "plan" else 20)
    if category == "plan":
        if "下个月" in text or "下月" in text:
            following = start.replace(day=1) + timedelta(days=62)
            end = following.replace(day=1) - timedelta(days=1)
        for word, offset in (
            ("下周", 13 - start.weekday()),
            ("本周", 6 - start.weekday()),
            ("这周末", 6 - start.weekday()),
            ("后天", 2),
            ("明天", 1),
            ("今天", 0),
            ("今晚", 0),
        ):
            if word in text:
                end = start + timedelta(days=offset)
                break
    if until and isinstance(until, str):
        try:
            end = min(date.fromisoformat(until), start + timedelta(days=179))
        except ValueError:
            pass
    if end < start:
        raise Invalid("计划已过期")
    return datetime.combine(end + timedelta(days=1), datetime.min.time()).timestamp()


def _terms(text):
    words = set(re.findall(r"[a-zA-Z0-9]{2,}", text.casefold()))
    for seq in re.findall(r"[\u3400-\u9fff]+", text):
        words.update(seq[i : i + 2] for i in range(len(seq) - 1))
    return words - {
        "今天",
        "明天",
        "最近",
        "什么",
        "怎么",
        "如何",
        "帮我",
        "我想",
        "可以",
        "推荐",
        "一个",
        "一下",
        "给我",
        "觉得",
        "我们",
    }


def recall_query(query, recent):
    if recent and re.search(
        r"还有|刚才|换一个|那个|这个|然后|接着|再来|呢[？?]?$", query
    ):
        query += "\n" + recent[-1]["question"]
    return query


def recall(items, query, recent, *, scores=None, trace=None):
    """Mix a few nearest semantic matches with local terms and explicit preferences."""
    query = recall_query(query, recent)
    hidden = quality.suppressed(items)
    items = [n for n in items if n["id"] not in hidden]
    semantic = dict(
        sorted(
            (
                (key, value)
                for key, value in (scores or {}).items()
                if value >= 0.55 and key not in hidden
            ),
            key=lambda pair: pair[1],
            reverse=True,
        )[:3]
    )
    terms, related = _terms(query), topics(query)
    food = re.compile(
        r"碳水|减肥|减脂|低糖|轻食|少油|吃点|吃什|晚餐|晚饭|午餐|午饭|早餐|早饭|菜谱"
    )
    plans = bool(re.search(r"计划|日程|安排|明天|后天|下周|本周", query))
    candidates = []
    for index, item in enumerate(items):
        text, kind = item["text"], item["category"]
        pinned = item["source"] != "auto"
        reasons = []
        common = len(_terms(text) & terms)
        subjects = len(topics(text) & related)
        score = common * 4 + subjects * 6
        if item["id"] in semantic:
            score += 6 + (semantic[item["id"]] - 0.55) * 22
            reasons.append("语义相近")
        if common:
            reasons.append("词语匹配")
        if subjects:
            reasons.append("话题相关")
        elif food.search(query) and food.search(text):
            score += 6
            reasons.append("饮食偏好")
        if kind == "style":
            score += 8
            reasons.append("回答偏好")
        if kind == "plan" and plans:
            score += 5
            reasons.append("近期日程")
        if not score and not (pinned and kind in ("fact", "preference") and index < 4):
            continue
        candidates.append(
            (score + 2 * pinned + min(item["days"], 3), -index, item, reasons)
        )
    selected = []
    budget = RECALL_CHARS
    for _, _, item, reasons in sorted(candidates, reverse=True):
        text = item["text"]
        if len(text) <= budget:
            selected.append(text)
            if trace is not None:
                trace.append(
                    (item["id"], item["updated"], " · ".join(reasons) or "常用资料")
                )
            budget -= len(text)
            if len(selected) == RECALL_COUNT:
                break
    return selected


def prepare(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS note_evidence (
            note_id INTEGER NOT NULL REFERENCES shared_notes ON DELETE CASCADE,
            record_id INTEGER NOT NULL REFERENCES conversations ON DELETE CASCADE,
            PRIMARY KEY (note_id,record_id)
        );
        CREATE INDEX IF NOT EXISTS evidence_record ON note_evidence(record_id);
        CREATE TABLE IF NOT EXISTS habit_hits (
            record_id INTEGER PRIMARY KEY REFERENCES conversations ON DELETE CASCADE,
            profile TEXT NOT NULL, destination TEXT NOT NULL, topic TEXT NOT NULL,
            day INTEGER NOT NULL, slot TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS recent_hits ON habit_hits(day);
        CREATE TRIGGER IF NOT EXISTS forget_habit AFTER DELETE ON shared_notes
        WHEN OLD.pattern IS NOT NULL
        BEGIN
            DELETE FROM habit_hits WHERE topic=OLD.pattern;
        END;
        CREATE TRIGGER IF NOT EXISTS override_habit AFTER UPDATE OF pattern ON shared_notes
        WHEN OLD.pattern IS NOT NULL AND NEW.pattern IS NULL
        BEGIN
            DELETE FROM habit_hits WHERE topic=OLD.pattern;
        END;
    """)


def observe(db, batch):
    # Only see eligible, committed new batches. Do not scan old conversations.
    for row in batch:
        text = row["question"]
        matches = topics(text)
        if len(matches) != 1 or SKIP.search(text):
            continue
        at = datetime.fromtimestamp(row["created"])
        slot = next(
            label
            for hour, label in (
                (5, "凌晨"),
                (11, "早晨"),
                (14, "中午"),
                (18, "下午"),
                (24, "晚上"),
            )
            if at.hour < hour
        )
        db.execute(
            "INSERT OR IGNORE INTO habit_hits VALUES (?,?,?,?,?,?)",
            (
                row["record_id"],
                row["profile"],
                row["destination"],
                matches.pop(),
                at.toordinal(),
                slot,
            ),
        )


def groups(db, today):
    rows = db.execute(
        """SELECT record_id,topic,slot,day FROM habit_hits
           WHERE day>=? AND day<=? ORDER BY day,record_id""",
        (today - HORIZON + 1, today),
    )
    result = {}
    for row in rows:
        # One representative utterance per day. A long conversation is one vote.
        result.setdefault(row["topic"], {}).setdefault(row["day"], row)
    return result


def blocked_topics(notes):
    return {
        topic
        for n in notes
        if not n["pattern"] and (n["source"] != "auto" or n["category"] == "habit")
        for topic in topics(n["text"])
    }


def candidates(db, notes):
    today = datetime.fromtimestamp(time.time()).toordinal()
    saved = {n["pattern"] for n in notes} | blocked_topics(notes)
    return [
        {"topic": topic, "days": len(days)}
        for topic, days in groups(db, today).items()
        if len(days) >= 2 and topic not in saved
    ]


def review(memory, store):
    """Each day after 03:00 local time, review the last 30 completed days."""
    now = datetime.fromtimestamp(time.time())
    today = now.toordinal()
    if now.hour < 3:
        return
    db = memory.db
    row = db.execute("SELECT value FROM state WHERE name='habit_review'").fetchone()
    if row and row[0] >= today:
        return
    with db:
        db.execute("BEGIN")
        db.execute("DELETE FROM habit_hits WHERE day<?", (today - HORIZON,))
        db.execute("INSERT OR REPLACE INTO state VALUES ('habit_review',?)", (today,))
        for topic, days in groups(db, today - 1).items():
            if len(days) < THRESHOLD:
                continue
            started = time.monotonic()
            notes = memory.notes()
            old = next((n for n in notes if n["pattern"] == topic), None)
            if topic in blocked_topics(notes):
                # Never infer over an explicit preference or a manual correction.
                continue
            batch = list(days.values())
            if (
                old
                and old["updated"]
                >= datetime.combine(
                    date.fromordinal(max(days) + 1), datetime.min.time()
                ).timestamp()
            ):
                continue
            slot, count = Counter(r["slot"] for r in batch).most_common(1)[0]
            period = (
                "在" + slot if count >= THRESHOLD and count * 3 >= len(days) * 2 else ""
            )
            text = f"最近常{period}聊到{topic}"
            try:
                saved = memory.save_note(
                    text,
                    "auto",
                    old["id"] if old else None,
                    category="habit",
                    pattern=topic,
                    expires=time.time() + 45 * DAY,
                )
            except Invalid:
                continue
            if not saved:
                continue
            memory.link_evidence(text, batch)
            actual = list(differences(notes, memory.notes()))
            memory.analysis.record(
                batch,
                len(notes),
                "本机跨天整理",
                started,
                "done",
                changes=actual,
                kind="habit",
            )
            store.event(f"跨天整理已更新 1 条使用习惯，依据来自 {len(days)} 天")
