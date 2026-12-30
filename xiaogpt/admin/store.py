"""Local conversation history and a bounded, content-free event log."""

import json
import sqlite3
import time
from datetime import datetime
from pathlib import Path

from .learning import eligible
from .health import Health
from .memory import SharedMemory
from .metrics import Metrics
from .planner import Planner
from .privacy import Privacy


class Store:
    def __init__(self, path: Path):
        self.db = sqlite3.connect(path, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
            PRAGMA foreign_keys = ON;
            PRAGMA secure_delete = ON;
            CREATE TABLE IF NOT EXISTS conversations (
                id INTEGER PRIMARY KEY AUTOINCREMENT, created REAL NOT NULL,
                source TEXT NOT NULL, assistant TEXT NOT NULL, model TEXT NOT NULL,
                question TEXT NOT NULL, answer TEXT NOT NULL,
                elapsed INTEGER NOT NULL, ok INTEGER NOT NULL
            );
            CREATE INDEX IF NOT EXISTS by_time ON conversations(created);
            CREATE TABLE IF NOT EXISTS web_sources (
                record_id INTEGER PRIMARY KEY REFERENCES conversations(id) ON DELETE CASCADE,
                elapsed INTEGER NOT NULL, urls TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS events (
                id INTEGER PRIMARY KEY, created REAL, level TEXT, message TEXT
            );
            CREATE TABLE IF NOT EXISTS state (name TEXT PRIMARY KEY, value INTEGER);
        """)
        self.days = 30
        if "fallback_from" not in {
            r["name"] for r in self.db.execute("PRAGMA table_info(conversations)")
        }:
            self.db.execute(
                "ALTER TABLE conversations ADD COLUMN fallback_from TEXT NOT NULL DEFAULT ''"
            )
        self.metrics = Metrics(self)
        self.health = Health(self)
        self.memory = SharedMemory(self.db)
        self.privacy = Privacy(self)
        self.planner = Planner(self)

    @property
    def private(self):
        return self.privacy.enabled

    @property
    def paused(self):
        row = self.db.execute("SELECT value FROM state WHERE name='paused'").fetchone()
        return bool(row and row[0])

    @paused.setter
    def paused(self, value):
        self.db.execute(
            "INSERT OR REPLACE INTO state VALUES ('paused',?)", (int(value),)
        )

    def expire(self):
        self.metrics.expire()
        # Disabling recording does not implicitly delete existing conversations.
        if self.days > 0:
            self.db.execute(
                "DELETE FROM conversations WHERE created < ?",
                (time.time() - 86400 * self.days,),
            )
            self.memory.prune_context()
        else:
            self.db.execute("DELETE FROM memory_queue")
            self.memory.clear_habits()

    def event(self, message, level="info"):
        self.db.execute(
            "INSERT INTO events (created,level,message) VALUES (?,?,?)",
            (time.time(), level, message),
        )
        self.db.execute(
            "DELETE FROM events WHERE id <= (SELECT max(id) - 120 FROM events)"
        )

    def events(self):
        return [
            dict(row)
            for row in self.db.execute("SELECT * FROM events ORDER BY id DESC LIMIT 80")
        ]

    def record(
        self,
        source,
        config,
        question,
        answer,
        elapsed,
        ok,
        *,
        learn=False,
        fallback_from="",
        usage=None,
        trace=None,
        search=None,
    ):
        if self.days == 0 or self.private:
            return
        with self.db:
            self.db.execute("BEGIN")
            key = self.db.execute(
                "INSERT INTO conversations (created,source,assistant,model,question,answer,elapsed,ok,fallback_from) VALUES (?,?,?,?,?,?,?,?,?)",
                (
                    time.time(),
                    source,
                    config.assistant_name,
                    config.model.split(":", 1)[1],
                    question,
                    answer,
                    elapsed,
                    int(ok),
                    fallback_from,
                ),
            ).lastrowid
            if usage is not None:
                self.db.execute("INSERT INTO chat_usage VALUES (?,?,?)", (key, *usage))
            if ok and not fallback_from and trace:
                self.memory.link_context(key, trace)
            if ok and search:
                self.db.execute(
                    "INSERT INTO web_sources VALUES (?,?,?)",
                    (key, search["elapsed"], json.dumps(search["sources"])),
                )
            if (
                learn
                and not fallback_from
                and ok
                and self.memory.automatic
                and self.memory.active(config)
                and eligible(question, answer)
            ):
                self.db.execute(
                    "INSERT INTO memory_queue (record_id,profile,destination) VALUES (?,?,?)",
                    (key, config.profile_id, self.memory.destination),
                )
            return key

    def references(self, key):
        data = self.memory.references(key)
        row = self.db.execute(
            "SELECT elapsed, urls FROM web_sources WHERE record_id=?", (key,)
        ).fetchone()
        if row:
            data["search"] = {
                "elapsed": row["elapsed"],
                "sources": json.loads(row["urls"]),
            }
        return data

    def history(self, *, search="", source="", assistant="", before=0, limit=25):
        where, params = [], []
        if search:
            where.append(
                "(instr(lower(question),lower(?)) OR instr(lower(answer),lower(?)))"
            )
            params.extend([search, search])
        if source:
            where.append("source=?")
            params.append(source)
        if assistant:
            where.append("assistant=?")
            params.append(assistant)
        if before:
            where.append("id < ?")
            params.append(before)
        clause = " WHERE " + " AND ".join(where) if where else ""
        rows = self.db.execute(
            "SELECT c.*, t.status, t.poll_ms, t.first_token_ms, t.first_sentence_ms, t.total_ms "
            "FROM conversations c LEFT JOIN voice_timings t ON t.record_id=c.id"
            + clause
            + " ORDER BY id DESC LIMIT ?",
            params + [limit + 1],
        ).fetchall()
        return {"items": [dict(r) for r in rows[:limit]], "more": len(rows) > limit}

    def delete(self, message_id):
        self.db.execute("DELETE FROM conversations WHERE id=?", (message_id,))
        self.memory.forget_record(message_id)

    def summary(self):
        midnight = (
            datetime.now()
            .replace(hour=0, minute=0, second=0, microsecond=0)
            .timestamp()
        )
        row = self.db.execute(
            """
            SELECT count(*) AS total, count(case when source='voice' then 1 end) AS voice,
            sum(ok) AS success, round(avg(CASE WHEN ok THEN elapsed END)) AS latency
            FROM conversations WHERE created>=?
        """,
            (midnight,),
        ).fetchone()
        return dict(row)
