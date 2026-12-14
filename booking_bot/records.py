"""Хранилище заявок и заказов (SQLite, данные — JSON)."""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime

SCHEMA = """
CREATE TABLE IF NOT EXISTS records (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL,
    user_id INTEGER NOT NULL,
    user_name TEXT NOT NULL,
    data TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'new',
    created_at TEXT NOT NULL
);
"""


class Records:
    def __init__(self, path: str) -> None:
        self.conn = sqlite3.connect(path, isolation_level=None)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)

    def add(self, kind: str, user_id: int, user_name: str, data: dict, now: datetime) -> int:
        cur = self.conn.execute(
            "INSERT INTO records (kind, user_id, user_name, data, created_at) VALUES (?, ?, ?, ?, ?)",
            (kind, user_id, user_name, json.dumps(data, ensure_ascii=False), now.isoformat()),
        )
        return cur.lastrowid

    def get(self, record_id: int) -> dict | None:
        row = self.conn.execute("SELECT * FROM records WHERE id=?", (record_id,)).fetchone()
        return self._row(row) if row else None

    def latest(self, kind: str, limit: int = 10) -> list[dict]:
        rows = self.conn.execute(
            "SELECT * FROM records WHERE kind=? ORDER BY id DESC LIMIT ?", (kind, limit)
        ).fetchall()
        return [self._row(r) for r in rows]

    def set_status(self, record_id: int, status: str) -> None:
        self.conn.execute("UPDATE records SET status=? WHERE id=?", (status, record_id))

    @staticmethod
    def _row(row: sqlite3.Row) -> dict:
        return {**dict(row), "data": json.loads(row["data"])}
