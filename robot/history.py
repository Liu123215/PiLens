"""Bounded local mission journal. Never persist credentials, prompts, or pictures."""

import json
import sqlite3
from datetime import datetime, timezone


def timestamp():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def summary(run):
    return dict(
        distance=run["distance"], elapsed=run["elapsed"], done=run["done"], total=len(run["steps"])
    )


def serialize(data):
    return json.dumps(data, allow_nan=False, ensure_ascii=False, separators=(",", ":"))


class Journal:
    # Called under the host lock. Only a single host may own a file.
    def __init__(self, path=":memory:"):
        self.db = sqlite3.connect(path, check_same_thread=False, timeout=1)
        with self.db:
            self.db.execute("""CREATE TABLE IF NOT EXISTS runs(
                id INTEGER PRIMARY KEY AUTOINCREMENT, started TEXT, status TEXT, data TEXT,
                summary TEXT
            )""")
            if "summary" not in {row[1] for row in self.db.execute("PRAGMA table_info(runs)")}:
                self.db.execute("ALTER TABLE runs ADD COLUMN summary TEXT")
                for key, raw in self.db.execute("SELECT id,data FROM runs").fetchall():
                    self.db.execute(
                        "UPDATE runs SET summary=? WHERE id=?",
                        (serialize(summary(json.loads(raw))), key),
                    )
            self.db.execute(
                "UPDATE runs SET status='interrupted' WHERE status IN ('running','paused')"
            )

    def begin(self, data):
        with self.db:
            row = self.db.execute(
                "INSERT INTO runs(started,status,data,summary) VALUES(?,?,?,?)",
                (timestamp(), "running", serialize(data), serialize(summary(data))),
            )
            self.db.execute(
                "DELETE FROM runs WHERE id NOT IN (SELECT id FROM runs ORDER BY id DESC LIMIT 50)"
            )
        return row.lastrowid

    def update(self, key, data, status="running"):
        with self.db:
            self.db.execute(
                "UPDATE runs SET status=?,data=?,summary=? WHERE id=?",
                (status, serialize(data), serialize(summary(data)), key),
            )

    def list(self):
        # Avoid reading every trajectory and scan into the control thread.
        rows = self.db.execute("SELECT id,started,status,summary FROM runs ORDER BY id DESC")
        return [
            dict(json.loads(raw), id=key, started=started, status=status)
            for key, started, status, raw in rows
        ]

    def get(self, key):
        row = self.db.execute("SELECT started,status,data FROM runs WHERE id=?", (key,)).fetchone()
        if not row:
            raise ValueError("记录不存在或已过期")
        return dict(json.loads(row[2]), id=key, started=row[0], status=row[1])

    def close(self):
        self.db.close()
