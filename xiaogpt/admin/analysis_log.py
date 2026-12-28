"""Local, bounded history of the changes committed by the memory worker."""

import time

from .settings import Invalid

LIMIT = 100


def differences(before, after):
    """Compare the actual notebook snapshots, including capacity evictions."""
    old = {n["id"]: n["text"] for n in before}
    new = {n["id"]: n["text"] for n in after}
    for key, text in new.items():
        if text != old.get(key):
            yield key, "updated" if key in old else "added", old.get(key), text
    for key in old.keys() - new.keys():
        # Avoid keeping another copy of a fact evicted from the notebook.
        yield key, "evicted", None, None


class AnalysisLog:
    def __init__(self, db):
        self.db = db
        db.executescript("""
            CREATE TABLE IF NOT EXISTS analysis_runs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                created REAL NOT NULL, elapsed INTEGER NOT NULL, model TEXT NOT NULL,
                attempt INTEGER NOT NULL, existing INTEGER NOT NULL,
                status TEXT NOT NULL, reason TEXT NOT NULL, retry_at REAL
            );
            CREATE TABLE IF NOT EXISTS analysis_inputs (
                run_id INTEGER NOT NULL REFERENCES analysis_runs ON DELETE CASCADE,
                record_id INTEGER NOT NULL REFERENCES conversations ON DELETE CASCADE,
                cited INTEGER NOT NULL, PRIMARY KEY (run_id,record_id)
            );
            CREATE INDEX IF NOT EXISTS analysis_by_record ON analysis_inputs(record_id);
            CREATE TABLE IF NOT EXISTS analysis_changes (
                run_id INTEGER NOT NULL REFERENCES analysis_runs ON DELETE CASCADE,
                note_id INTEGER NOT NULL, kind TEXT NOT NULL,
                before_text TEXT, after_text TEXT, PRIMARY KEY (run_id,note_id)
            );
            CREATE TRIGGER IF NOT EXISTS forget_analysis BEFORE DELETE ON conversations
            BEGIN
                DELETE FROM analysis_runs WHERE id IN
                    (SELECT run_id FROM analysis_inputs WHERE record_id=OLD.id);
            END;
            CREATE TRIGGER IF NOT EXISTS hide_deleted_note AFTER DELETE ON shared_notes
            BEGIN
                UPDATE analysis_changes SET before_text=NULL, after_text=NULL
                    WHERE note_id=OLD.id;
            END;
            CREATE TRIGGER IF NOT EXISTS hide_corrected_note AFTER UPDATE ON shared_notes
            WHEN NEW.source!='auto' AND NEW.text!=OLD.text
            BEGIN
                UPDATE analysis_changes SET before_text=NULL, after_text=NULL
                    WHERE note_id=OLD.id;
            END;
        """)
        columns = {r["name"] for r in db.execute("PRAGMA table_info(analysis_runs)")}
        if not any(
            r["name"] == "decision"
            for r in db.execute("PRAGMA table_info(analysis_inputs)")
        ):
            db.execute(
                "ALTER TABLE analysis_inputs ADD COLUMN decision TEXT NOT NULL DEFAULT ''"
            )
        for name, kind in (
            ("kind", "TEXT NOT NULL DEFAULT 'model'"),
            ("input_tokens", "INTEGER"),
            ("output_tokens", "INTEGER"),
        ):
            if name not in columns:
                db.execute(f"ALTER TABLE analysis_runs ADD COLUMN {name} {kind}")

    def record(
        self,
        batch,
        existing,
        model,
        started,
        status,
        *,
        changes=(),
        quotes=(),
        decisions=None,
        reason="",
        retry_at=None,
        kind="model",
        usage=None,
    ):
        # The caller commits this entry with the corresponding queue and note edits.
        elapsed = round((time.monotonic() - started) * 1000)
        key = self.db.execute(
            """INSERT INTO analysis_runs
               (created,elapsed,model,attempt,existing,status,reason,retry_at,kind,
                input_tokens,output_tokens) VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
            (
                time.time(),
                elapsed,
                model,
                1 if kind == "habit" else batch[0]["attempts"] + 1,
                existing,
                status,
                reason,
                retry_at,
                kind,
                *(usage or (None, None)),
            ),
        ).lastrowid
        self.db.executemany(
            "INSERT INTO analysis_inputs (run_id,record_id,cited,decision) VALUES (?,?,?,?)",
            [
                (
                    key,
                    r["record_id"],
                    int(kind == "habit" or any(q in r["question"] for q in quotes)),
                    (decisions or {}).get(r["record_id"], ""),
                )
                for r in batch
            ],
        )
        self.db.executemany(
            "INSERT INTO analysis_changes VALUES (?,?,?,?,?)",
            [(key, *change) for change in changes],
        )
        self.db.execute(
            """DELETE FROM analysis_runs WHERE id<=(
                 SELECT id FROM analysis_runs ORDER BY id DESC LIMIT 1 OFFSET ?
               )""",
            (LIMIT,),
        )

    def _items(self, limit, since=0):
        rows = self.db.execute(
            """SELECT r.*,
                (SELECT count(*) FROM analysis_inputs WHERE run_id=r.id) AS turns,
                CASE WHEN r.status='done' THEN
                    (SELECT count(*) FROM analysis_inputs WHERE run_id=r.id AND cited=0)
                END AS uncited,
                (SELECT count(*) FROM analysis_changes WHERE run_id=r.id AND kind='added') AS added,
                (SELECT count(*) FROM analysis_changes WHERE run_id=r.id AND kind='updated') AS updated,
                (SELECT count(*) FROM analysis_changes WHERE run_id=r.id AND kind='evicted') AS evicted
               FROM analysis_runs r WHERE r.created>=? ORDER BY id DESC LIMIT ?""",
            (since, limit),
        )
        return [dict(r) for r in rows]

    def stats(self, since=0):
        # Local habit reviews make no model call and must not dilute failure rates.
        items = self._items(LIMIT, since)
        calls = [r for r in items if r["kind"] == "model"]
        done = [r for r in calls if r["status"] == "done"]
        reported = [r for r in calls if r["input_tokens"] is not None]
        return {
            "attempts": len(calls),
            "done": len(done),
            "changes": sum(bool(r["added"] or r["updated"]) for r in done),
            "retries": sum(r["status"] == "retry" for r in calls),
            "failed": sum(r["status"] == "failed" for r in calls),
            "discarded": sum(r["status"] == "discarded" for r in calls),
            **{
                k: sum(r[k] for r in done)
                for k in ("turns", "uncited", "added", "updated", "evicted")
            },
            "reported": len(reported),
            "input_tokens": (
                sum(r["input_tokens"] for r in reported) if reported else None
            ),
            "output_tokens": (
                sum(r["output_tokens"] for r in reported) if reported else None
            ),
            "habits": len(items) - len(calls),
        }

    def summary(self, limit=LIMIT):
        return {
            "items": self._items(limit),
            "stats": self.stats(),
            "count": self.db.execute("SELECT count(*) FROM analysis_runs").fetchone()[
                0
            ],
            "limit": LIMIT,
        }

    def detail(self, key):
        # Resolve questions on demand, never store a second transcript or the reply.
        inputs = self.db.execute(
            """SELECT c.id,c.created,c.assistant,c.source,c.question,i.cited,i.decision
               FROM analysis_inputs i JOIN conversations c ON c.id=i.record_id
               WHERE i.run_id=? ORDER BY i.record_id""",
            (key,),
        ).fetchall()
        if not inputs:
            raise Invalid("这条分析日志已清除，请刷新后查看")
        changes = self.db.execute(
            """SELECT kind,before_text,after_text FROM analysis_changes
               WHERE run_id=? ORDER BY kind,note_id""",
            (key,),
        )
        return {
            "inputs": [dict(r) for r in inputs],
            "changes": [dict(r) for r in changes],
        }

    def clear(self, through):
        # Keep any newer attempts that finished after the user opened the log.
        if type(through) is not int or not 0 < through < 2**63:
            raise Invalid("请选择要清除的分析日志")
        self.db.execute("DELETE FROM analysis_runs WHERE id<=?", (through,))
