"""猪结婚活跃度计数（独立 SQLite）。

只保存“日期 + 群 + 用户 + 消息条数”，不保存任何消息内容、图片或消息 ID。
每个用户每天一行；记录器收到群消息时只做一次计数累加。
"""

from __future__ import annotations

import sqlite3
import threading
from pathlib import Path

_SCHEMA = """
CREATE TABLE IF NOT EXISTS waifu_activity_daily (
    day TEXT NOT NULL,
    group_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    message_count INTEGER NOT NULL,
    PRIMARY KEY (day, group_id, user_id)
);
CREATE INDEX IF NOT EXISTS idx_waifu_activity_group_day
    ON waifu_activity_daily(group_id, day);
"""


class WaifuActivityStore:
    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(self.path), timeout=5, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.execute("PRAGMA synchronous=NORMAL")
            self._conn.execute("PRAGMA busy_timeout=5000")
            self._conn.executescript(_SCHEMA)
            self._conn.commit()

    def increment(
        self,
        day: str,
        group_id: int,
        user_id: int,
        *,
        amount: int = 1,
    ) -> None:
        """给某用户某天计数 +amount；只存计数。"""
        delta = max(int(amount), 1)
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT INTO waifu_activity_daily"
                "(day, group_id, user_id, message_count)"
                " VALUES (?, ?, ?, ?)"
                " ON CONFLICT(day, group_id, user_id) DO UPDATE SET"
                " message_count = message_count + excluded.message_count",
                (str(day), int(group_id), int(user_id), delta),
            )

    def load_counts(self, group_id: int, day: str) -> dict[int, int]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT user_id, message_count FROM waifu_activity_daily"
                " WHERE group_id = ? AND day = ?",
                (int(group_id), str(day)),
            ).fetchall()
        return {
            int(row["user_id"]): int(row["message_count"])
            for row in rows
            if int(row["message_count"]) > 0
        }

    def prune_before(self, day: str) -> int:
        """删除早于 day 的计数；返回删除的行数。"""
        with self._lock, self._conn:
            cursor = self._conn.execute(
                "DELETE FROM waifu_activity_daily WHERE day < ?", (str(day),)
            )
            deleted = int(cursor.rowcount or 0)
        return deleted

    def close(self) -> None:
        with self._lock:
            if self._conn is None:
                return
            try:
                self._conn.close()
            finally:
                self._conn = None  # type: ignore[assignment]
