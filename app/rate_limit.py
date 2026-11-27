"""Лимит запросов на клиента: окно в SQLite, атомарное обновление."""

from __future__ import annotations

import time
from pathlib import Path

from app.db import connect


class RateLimiter:
    def __init__(self, db_path: Path | str, limit_per_minute: int = 20, window_seconds: int = 60) -> None:
        self.db_path = db_path
        self.limit = max(1, int(limit_per_minute))
        self.window = max(1, int(window_seconds))

    def check(self, client_id: str, now: float | None = None) -> tuple[bool, int]:
        """Вернуть (разрешено, сколько секунд ждать)."""
        moment = time.time() if now is None else now
        with connect(self.db_path) as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                row = connection.execute(
                    "SELECT window_start, count FROM rate_limit WHERE client_id = ?",
                    (client_id,),
                ).fetchone()

                if row is None:
                    connection.execute(
                        "INSERT INTO rate_limit (client_id, window_start, count) VALUES (?, ?, 1)",
                        (client_id, moment),
                    )
                    connection.execute("COMMIT")
                    return True, 0

                window_start = float(row["window_start"])
                count = int(row["count"])

                if moment - window_start >= self.window:
                    connection.execute(
                        "UPDATE rate_limit SET window_start = ?, count = 1 WHERE client_id = ?",
                        (moment, client_id),
                    )
                    connection.execute("COMMIT")
                    return True, 0

                if count >= self.limit:
                    retry_after = max(1, int(round(self.window - (moment - window_start))))
                    connection.execute("COMMIT")
                    return False, retry_after

                connection.execute(
                    "UPDATE rate_limit SET count = count + 1 WHERE client_id = ?", (client_id,)
                )
                connection.execute("COMMIT")
                return True, 0
            except Exception:
                connection.execute("ROLLBACK")
                raise