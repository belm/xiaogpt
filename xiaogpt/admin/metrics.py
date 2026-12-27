"""Summarize saved turns without copying their text or logging unrecognized speech."""

from datetime import date, datetime, timedelta

from .analysis_log import LIMIT
from .settings import Invalid

METHODS = (
    "exact",
    "alias",
    "pinyin",
    "unmatched",
    "rejected",
    "empty",
    "followup",
    "conversation",
)
OUTCOMES = ("done", "muted", "interrupted", "playback_error", "model_error", "timeout")
FIELDS = ("poll_ms", "first_token_ms", "first_sentence_ms", "total_ms")


class Metrics:
    def __init__(self, store):
        self.store = store
        self.db = store.db
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS chat_usage (
                record_id INTEGER PRIMARY KEY REFERENCES conversations(id) ON DELETE CASCADE,
                input_tokens INTEGER NOT NULL, output_tokens INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS voice_timings (
                record_id INTEGER PRIMARY KEY REFERENCES conversations(id) ON DELETE CASCADE,
                poll_ms INTEGER, first_token_ms INTEGER, first_sentence_ms INTEGER,
                total_ms INTEGER, status TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS wake_counts (
                day TEXT, method TEXT, amount INTEGER NOT NULL,
                PRIMARY KEY(day, method)
            );
        """)

    def expire(self):
        if self.store.days == 0:
            self.db.execute("DELETE FROM wake_counts")
        else:
            self.db.execute(
                "DELETE FROM wake_counts WHERE day < ?",
                (
                    (
                        date.today() - timedelta(days=min(self.store.days, 30) - 1)
                    ).isoformat(),
                ),
            )

    def voice_event(self, event):
        if self.store.days == 0 or self.store.private:
            return
        if event.get("kind") == "wake" and event.get("method") in METHODS:
            self.db.execute(
                """INSERT INTO wake_counts VALUES (?,?,1)
                   ON CONFLICT(day,method) DO UPDATE SET amount=amount+1""",
                (date.today().isoformat(), event["method"]),
            )
        elif event.get("kind") == "answer" and event.get("status") in OUTCOMES:
            values = [event.get(k) for k in FIELDS]
            if any(
                v is not None and (type(v) is not int or not 0 <= v < 2**63)
                for v in values
            ):
                return
            # A turn deleted while speaking must stay deleted.
            self.db.execute(
                """INSERT OR REPLACE INTO voice_timings
                SELECT id,?,?,?,?,? FROM conversations WHERE id=? AND source='voice'""",
                (*values, event["status"], event.get("record_id")),
            )

    def public(self, days):
        if days not in ("7", "30"):
            raise Invalid("请选择近 7 天或 30 天")
        start = datetime.now().replace(
            hour=0, minute=0, second=0, microsecond=0
        ) - timedelta(days=int(days) - 1)
        since = start.timestamp()
        daily = {
            (start.date() + timedelta(days=n)).isoformat(): dict(
                total=0, voice=0, ok=0, elapsed=None
            )
            for n in range(int(days))
        }
        for row in self.db.execute(
            """
            SELECT date(created,'unixepoch','localtime') AS day,count(*) AS total,
                   sum(source='voice') AS voice, sum(ok) AS ok,
                   round(avg(CASE WHEN ok THEN elapsed END)) AS elapsed
            FROM conversations WHERE created>=? GROUP BY day""",
            (since,),
        ):
            if row["day"] in daily:
                daily[row["day"]] = dict(row)
        assistants = [
            dict(row)
            for row in self.db.execute(
                """
            SELECT assistant, count(*) AS total, sum(ok) AS ok,
                   round(avg(CASE WHEN ok THEN elapsed END)) AS elapsed,
                   sum(fallback_from!='') AS fallback
            FROM conversations WHERE created>=? GROUP BY assistant ORDER BY total DESC,assistant""",
                (since,),
            )
        ]
        models = [
            dict(row)
            for row in self.db.execute(
                """
                SELECT model, count(*) AS turns, count(u.record_id) AS reported,
                       sum(u.input_tokens) AS input_tokens, sum(u.output_tokens) AS output_tokens
                  FROM conversations c LEFT JOIN chat_usage u ON u.record_id=c.id
                 WHERE created>=? AND ok=1 GROUP BY model ORDER BY turns DESC,model""",
                (since,),
            )
        ]
        voice = (
            " FROM voice_timings JOIN conversations ON id=record_id WHERE created>=?"
        )
        statuses = dict(
            self.db.execute(
                "SELECT status,count(*)" + voice + " GROUP BY status", (since,)
            )
        )
        timings = dict(
            self.db.execute(
                "SELECT "
                + ", ".join(
                    f"round(avg({key})) AS {key},count({key}) AS {key}_n"
                    for key in FIELDS
                )
                + voice
                + " AND status='done'",
                (since,),
            ).fetchone()
        )
        wakes = dict(
            self.db.execute(
                "SELECT method,sum(amount) FROM wake_counts WHERE day>=? GROUP BY method",
                (start.date().isoformat(),),
            )
        )
        return {
            "daily": [dict(data, day=day) for day, data in daily.items()],
            "assistants": assistants,
            "models": models,
            "timings": timings,
            "outcomes": statuses,
            "wake": wakes,
            "learning": self.store.memory.analysis.stats(since),
            "log_limit": LIMIT,
        }
