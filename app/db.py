"""SQLite: обращения, лимиты, события."""

from __future__ import annotations

import logging
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Iterator

logger = logging.getLogger(__name__)

SCHEMA = """
CREATE TABLE IF NOT EXISTS tickets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    client_id TEXT NOT NULL,
    message TEXT NOT NULL,
    category TEXT NOT NULL,
    confidence REAL NOT NULL,
    priority TEXT NOT NULL,
    needs_human INTEGER NOT NULL,
    draft_reply TEXT NOT NULL,
    source TEXT NOT NULL,
    latency_ms INTEGER NOT NULL,
    prompt_tokens INTEGER NOT NULL DEFAULT 0,
    completion_tokens INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS rate_limit (
    client_id TEXT PRIMARY KEY,
    window_start REAL NOT NULL,
    count INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    type TEXT NOT NULL,
    detail TEXT DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_tickets_client ON tickets(client_id);
CREATE INDEX IF NOT EXISTS idx_events_type ON events(type);
"""


def now_iso() -> str:
    return datetime.utcnow().isoformat(timespec="seconds")


@contextmanager
def connect(db_path: Path | str) -> Iterator[sqlite3.Connection]:
    target = Path(db_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(target, timeout=10.0, isolation_level=None)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA journal_mode=WAL")
    connection.execute("PRAGMA foreign_keys=ON")
    try:
        yield connection
    finally:
        connection.close()


def init_db(db_path: Path | str) -> None:
    with connect(db_path) as connection:
        connection.executescript(SCHEMA)
    logger.debug("схема готова: %s", db_path)


def insert_ticket(db_path: Path | str, data: dict) -> int:
    with connect(db_path) as connection:
        cursor = connection.execute(
            """
            INSERT INTO tickets (client_id, message, category, confidence, priority,
                                 needs_human, draft_reply, source, latency_ms,
                                 prompt_tokens, completion_tokens, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                data["client_id"],
                data["message"],
                data["category"],
                float(data["confidence"]),
                data["priority"],
                1 if data["needs_human"] else 0,
                data["draft_reply"],
                data["source"],
                int(data["latency_ms"]),
                int(data.get("prompt_tokens", 0)),
                int(data.get("completion_tokens", 0)),
                now_iso(),
            ),
        )
        return int(cursor.lastrowid)


def row_to_ticket(row: sqlite3.Row) -> dict:
    item = dict(row)
    item["needs_human"] = bool(item["needs_human"])
    return item


def get_ticket(db_path: Path | str, ticket_id: int) -> dict | None:
    with connect(db_path) as connection:
        row = connection.execute("SELECT * FROM tickets WHERE id = ?", (ticket_id,)).fetchone()
    return row_to_ticket(row) if row else None


def list_tickets(db_path: Path | str, client_id: str | None, limit: int) -> list[dict]:
    with connect(db_path) as connection:
        if client_id:
            rows = connection.execute(
                "SELECT * FROM tickets WHERE client_id = ? ORDER BY id DESC LIMIT ?",
                (client_id, limit),
            ).fetchall()
        else:
            rows = connection.execute(
                "SELECT * FROM tickets ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
    return [row_to_ticket(row) for row in rows]


def add_event(db_path: Path | str, event_type: str, detail: str = "") -> None:
    with connect(db_path) as connection:
        connection.execute(
            "INSERT INTO events (type, detail, created_at) VALUES (?, ?, ?)",
            (event_type, detail[:300], now_iso()),
        )


def stats(db_path: Path | str) -> dict:
    with connect(db_path) as connection:
        total = connection.execute("SELECT COUNT(*) FROM tickets").fetchone()[0]
        by_category = {
            row["category"]: row["cnt"]
            for row in connection.execute(
                "SELECT category, COUNT(*) AS cnt FROM tickets GROUP BY category"
            ).fetchall()
        }
        by_source = {
            row["source"]: row["cnt"]
            for row in connection.execute(
                "SELECT source, COUNT(*) AS cnt FROM tickets GROUP BY source"
            ).fetchall()
        }
        average = connection.execute(
            "SELECT AVG(latency_ms) AS avg_ms FROM tickets"
        ).fetchone()["avg_ms"]
        events = {
            row["type"]: row["cnt"]
            for row in connection.execute(
                "SELECT type, COUNT(*) AS cnt FROM events GROUP BY type"
            ).fetchall()
        }
    return {
        "total": int(total),
        "by_category": by_category,
        "by_source": by_source,
        "avg_latency_ms": round(float(average or 0), 1),
        "events": events,
        "fallback_share": round(by_source.get("fallback", 0) / total, 3) if total else 0.0,
    }