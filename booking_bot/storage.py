"""Хранилище записей в SQLite."""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from .slots import Busy

SCHEMA = """
CREATE TABLE IF NOT EXISTS bookings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    user_name TEXT NOT NULL,
    service_id TEXT NOT NULL,
    start TEXT NOT NULL,
    duration_min INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'active',
    reminded INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_bookings_start ON bookings(start);
"""


@dataclass
class Booking:
    id: int
    user_id: int
    user_name: str
    service_id: str
    start: datetime
    duration_min: int
    status: str

    @property
    def end(self) -> datetime:
        return self.start + timedelta(minutes=self.duration_min)


class SlotTaken(Exception):
    """Слот заняли, пока клиент выбирал."""


class Storage:
    def __init__(self, path: str = "bookings.db") -> None:
        self.conn = sqlite3.connect(path, isolation_level=None)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)

    @staticmethod
    def _row(row: sqlite3.Row) -> Booking:
        return Booking(
            id=row["id"],
            user_id=row["user_id"],
            user_name=row["user_name"],
            service_id=row["service_id"],
            start=datetime.fromisoformat(row["start"]),
            duration_min=row["duration_min"],
            status=row["status"],
        )

    def _active_between(self, start: datetime, end: datetime) -> list[Booking]:
        rows = self.conn.execute(
            "SELECT * FROM bookings WHERE status='active' AND start >= ? AND start < ? ORDER BY start",
            (start.isoformat(), end.isoformat()),
        ).fetchall()
        return [self._row(r) for r in rows]

    def busy_on(self, day: date) -> list[Busy]:
        # Берём и предыдущий день на случай записей, переходящих через полночь.
        start = datetime.combine(day, datetime.min.time())
        bookings = self._active_between(start - timedelta(days=1), start + timedelta(days=1))
        return [Busy(b.start, b.duration_min) for b in bookings]

    def add(self, user_id: int, user_name: str, service_id: str, start: datetime,
            duration_min: int, now: datetime) -> Booking:
        end = start + timedelta(minutes=duration_min)
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            for b in self._active_between(start - timedelta(days=1), end):
                if b.start < end and start < b.end:
                    raise SlotTaken
            cur = self.conn.execute(
                "INSERT INTO bookings (user_id, user_name, service_id, start, duration_min, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (user_id, user_name, service_id, start.isoformat(), duration_min, now.isoformat()),
            )
            self.conn.execute("COMMIT")
        except Exception:
            self.conn.execute("ROLLBACK")
            raise
        return self.get(cur.lastrowid)

    def get(self, booking_id: int) -> Booking | None:
        row = self.conn.execute("SELECT * FROM bookings WHERE id=?", (booking_id,)).fetchone()
        return self._row(row) if row else None

    def upcoming_for_user(self, user_id: int, now: datetime) -> list[Booking]:
        rows = self.conn.execute(
            "SELECT * FROM bookings WHERE user_id=? AND status='active' AND start >= ? ORDER BY start",
            (user_id, now.isoformat()),
        ).fetchall()
        return [self._row(r) for r in rows]

    def upcoming(self, now: datetime, days: int) -> list[Booking]:
        return self._active_between(now, now + timedelta(days=days))

    def cancel(self, booking_id: int, user_id: int | None = None) -> Booking | None:
        """Отменяет запись. Если передан user_id, отменить можно только свою запись."""
        booking = self.get(booking_id)
        if not booking or booking.status != "active":
            return None
        if user_id is not None and booking.user_id != user_id:
            return None
        self.conn.execute("UPDATE bookings SET status='cancelled' WHERE id=?", (booking_id,))
        booking.status = "cancelled"
        return booking

    def due_reminders(self, now: datetime, hours_before: int) -> list[Booking]:
        rows = self.conn.execute(
            "SELECT * FROM bookings WHERE status='active' AND reminded=0 AND start > ? AND start <= ?",
            (now.isoformat(), (now + timedelta(hours=hours_before)).isoformat()),
        ).fetchall()
        return [self._row(r) for r in rows]

    def mark_reminded(self, booking_id: int) -> None:
        self.conn.execute("UPDATE bookings SET reminded=1 WHERE id=?", (booking_id,))
