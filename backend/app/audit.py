"""Append-only record of every query the agent tried, allowed or not.

Kept in a small SQLite file because the agent's database role cannot write anywhere.
Result rows are not stored, only counts, so the log holds no business data.
"""

import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS query_audit (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    at          TEXT    NOT NULL,
    question    TEXT    NOT NULL,
    sql         TEXT    NOT NULL,
    verdict     TEXT    NOT NULL,   -- ok | rejected | error
    message     TEXT    NOT NULL DEFAULT '',
    row_count   INTEGER,
    elapsed_ms  INTEGER
)
"""


class AuditLog:
    def __init__(self, path: str) -> None:
        self.path = path
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.execute(SCHEMA)
            self._conn.commit()

    def record(
        self,
        question: str,
        sql: str,
        verdict: str,
        message: str = "",
        row_count: int | None = None,
        elapsed_ms: int | None = None,
    ) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO query_audit (at, question, sql, verdict, message, row_count, elapsed_ms)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)",
                (datetime.now(timezone.utc).isoformat(), question, sql, verdict, message, row_count, elapsed_ms),
            )
            self._conn.commit()

    def recent(self, limit: int = 50) -> list[dict]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM query_audit ORDER BY id DESC LIMIT ?", (max(1, min(limit, 500)),)
            ).fetchall()
        return [dict(r) for r in rows]
