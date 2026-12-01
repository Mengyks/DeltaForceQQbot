"""猪结婚的每日配对存储（独立 SQLite）。

每天每个群形成若干互不重叠的配对：
- ``waifu_pairs`` 一对一行，存拼好的图片；
- ``waifu_members`` 每个成员一行（A→B 和 B→A），用主键保证
  同一天同一个群里的一个人只能出现在一对里。

刻意不复用聊天/每日密码数据库；旧数据按天清理。
"""

from __future__ import annotations

import logging
import sqlite3
import threading
import time
from collections.abc import Iterable
from pathlib import Path

from deltaforce_bot.models.waifu import WaifuResult

logger = logging.getLogger(__name__)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS waifu_pairs (
    pair_id INTEGER PRIMARY KEY AUTOINCREMENT,
    day TEXT NOT NULL,
    group_id INTEGER NOT NULL,
    image BLOB NOT NULL,
    created_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS waifu_members (
    day TEXT NOT NULL,
    group_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    partner_id INTEGER NOT NULL,
    partner_name TEXT NOT NULL,
    pair_id INTEGER NOT NULL,
    PRIMARY KEY (day, group_id, user_id)
);

CREATE INDEX IF NOT EXISTS idx_waifu_pairs_day_group
    ON waifu_pairs(day, group_id);

CREATE TABLE IF NOT EXISTS waifu_fixed_pairs (
    user_id INTEGER PRIMARY KEY,
    partner_id INTEGER NOT NULL UNIQUE,
    created_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS waifu_fixed_results (
    day TEXT NOT NULL,
    group_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    partner_id INTEGER NOT NULL,
    partner_name TEXT NOT NULL,
    image BLOB NOT NULL,
    created_at REAL NOT NULL,
    PRIMARY KEY (day, group_id, user_id)
);
"""


class WaifuPairConflict(RuntimeError):
    """并发配对时目标已被别人占用（唯一约束冲突）。"""


class WaifuStore:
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

    def get_partner(self, day: str, group_id: int, user_id: int) -> WaifuResult | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT m.partner_id, m.partner_name, p.image"
                " FROM waifu_members m"
                " JOIN waifu_pairs p ON p.pair_id = m.pair_id"
                " WHERE m.day = ? AND m.group_id = ? AND m.user_id = ?",
                (day, int(group_id), int(user_id)),
            ).fetchone()
        if row is None:
            return None
        return WaifuResult(
            partner_id=int(row["partner_id"]),
            partner_name=str(row["partner_name"]),
            image=bytes(row["image"]),
        )

    def get_fixed_result(
        self, day: str, group_id: int, user_id: int
    ) -> WaifuResult | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT partner_id, partner_name, image FROM waifu_fixed_results"
                " WHERE day = ? AND group_id = ? AND user_id = ?",
                (day, int(group_id), int(user_id)),
            ).fetchone()
        if row is None:
            return None
        return WaifuResult(
            partner_id=int(row["partner_id"]),
            partner_name=str(row["partner_name"]),
            image=bytes(row["image"]),
        )

    def save_fixed_result(
        self,
        day: str,
        group_id: int,
        user_id: int,
        partner_id: int,
        partner_name: str,
        image: bytes,
        *,
        created_at: float | None = None,
    ) -> None:
        created = time.time() if created_at is None else float(created_at)
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT INTO waifu_fixed_results"
                "(day, group_id, user_id, partner_id, partner_name, image, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)"
                " ON CONFLICT(day, group_id, user_id) DO UPDATE SET"
                " partner_id = excluded.partner_id,"
                " partner_name = excluded.partner_name,"
                " image = excluded.image,"
                " created_at = excluded.created_at",
                (
                    day,
                    int(group_id),
                    int(user_id),
                    int(partner_id),
                    partner_name,
                    sqlite3.Binary(image),
                    created,
                ),
            )

    def fixed_partner(self, user_id: int) -> int | None:
        """查询固定伴侣；兼容手工只写了一行的数据（双向查）。"""
        with self._lock:
            row = self._conn.execute(
                "SELECT partner_id AS partner_id FROM waifu_fixed_pairs"
                " WHERE user_id = ?"
                " UNION"
                " SELECT user_id AS partner_id FROM waifu_fixed_pairs"
                " WHERE partner_id = ?"
                " LIMIT 1",
                (int(user_id), int(user_id)),
            ).fetchone()
        return int(row["partner_id"]) if row is not None else None

    def fixed_user_ids(self) -> set[int]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT user_id, partner_id FROM waifu_fixed_pairs"
            ).fetchall()
        ids: set[int] = set()
        for row in rows:
            ids.add(int(row["user_id"]))
            ids.add(int(row["partner_id"]))
        return ids

    def fixed_pairs(self) -> list[tuple[int, int]]:
        """返回每组固定配对一次（小号在前），兼容单向手工数据。"""
        with self._lock:
            rows = self._conn.execute(
                "SELECT user_id, partner_id FROM waifu_fixed_pairs"
            ).fetchall()
        pairs: set[tuple[int, int]] = set()
        for row in rows:
            user_a = int(row["user_id"])
            user_b = int(row["partner_id"])
            if user_a > 0 and user_b > 0 and user_a != user_b:
                pairs.add((min(user_a, user_b), max(user_a, user_b)))
        return sorted(pairs)

    def add_fixed_pair(
        self,
        user_a: int,
        user_b: int,
        *,
        created_at: float | None = None,
    ) -> bool:
        """硬写入一组固定配对（双向两行）；冲突或已存在返回 False。"""
        a, b = int(user_a), int(user_b)
        if a <= 0 or b <= 0 or a == b:
            return False
        created = time.time() if created_at is None else float(created_at)
        with self._lock, self._conn:
            rows = self._conn.execute(
                "SELECT user_id, partner_id FROM waifu_fixed_pairs"
                " WHERE user_id IN (?, ?) OR partner_id IN (?, ?)",
                (a, b, a, b),
            ).fetchall()
            mapping = {
                int(row["user_id"]): int(row["partner_id"]) for row in rows
            }
            reverse = {
                int(row["partner_id"]): int(row["user_id"]) for row in rows
            }
            if mapping.get(a) == b and mapping.get(b) == a:
                return False
            for user_id, partner_id in mapping.items():
                expected = b if user_id == a else a
                if user_id in (a, b) and partner_id != expected:
                    logger.warning(
                        "固定配对冲突：QQ %s 已绑定 %s，跳过 %s/%s",
                        user_id,
                        partner_id,
                        a,
                        b,
                    )
                    return False
            for partner_id, user_id in reverse.items():
                expected = b if partner_id == a else a
                if partner_id in (a, b) and user_id != expected:
                    logger.warning(
                        "固定配对冲突：QQ %s 已被 %s 绑定，跳过 %s/%s",
                        partner_id,
                        user_id,
                        a,
                        b,
                    )
                    return False
            values: list[tuple[int, int, float]] = []
            if mapping.get(a) != b:
                values.append((a, b, created))
            if mapping.get(b) != a:
                values.append((b, a, created))
            if not values:
                return False
            try:
                self._conn.executemany(
                    "INSERT INTO waifu_fixed_pairs"
                    "(user_id, partner_id, created_at) VALUES (?, ?, ?)",
                    values,
                )
            except sqlite3.IntegrityError as exc:
                logger.warning("固定配对写入冲突：%s/%s：%s", a, b, exc)
                return False
        return True

    def ensure_fixed_pairs(self, pairs: Iterable[tuple[int, int]]) -> int:
        added = 0
        for user_a, user_b in pairs:
            if self.add_fixed_pair(user_a, user_b):
                added += 1
        return added

    def remove_pair_for_user(self, day: str, group_id: int, user_id: int) -> bool:
        """删除该用户当天的整组随机配对（含对方成员行和图片）。"""
        with self._lock, self._conn:
            rows = self._conn.execute(
                "SELECT pair_id FROM waifu_members"
                " WHERE day = ? AND group_id = ? AND user_id = ?",
                (day, int(group_id), int(user_id)),
            ).fetchall()
            pair_ids = {int(row["pair_id"]) for row in rows}
            for pair_id in pair_ids:
                self._conn.execute(
                    "DELETE FROM waifu_members WHERE pair_id = ?", (pair_id,)
                )
                self._conn.execute(
                    "DELETE FROM waifu_pairs WHERE pair_id = ?", (pair_id,)
                )
        return bool(pair_ids)

    def paired_users(self, day: str, group_id: int) -> set[int]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT user_id FROM waifu_members WHERE day = ? AND group_id = ?",
                (day, int(group_id)),
            ).fetchall()
        return {int(row["user_id"]) for row in rows}

    def create_pair(
        self,
        day: str,
        group_id: int,
        user_a: int,
        name_a: str,
        user_b: int,
        name_b: str,
        image: bytes,
        *,
        created_at: float | None = None,
    ) -> None:
        """写入 A-B 配对；任意一方已被配对时抛 WaifuPairConflict。"""
        created = time.time() if created_at is None else float(created_at)
        try:
            with self._lock, self._conn:
                cursor = self._conn.execute(
                    "INSERT INTO waifu_pairs(day, group_id, image, created_at)"
                    " VALUES (?, ?, ?, ?)",
                    (day, int(group_id), sqlite3.Binary(image), created),
                )
                pair_id = int(cursor.lastrowid)
                self._conn.executemany(
                    "INSERT INTO waifu_members"
                    "(day, group_id, user_id, partner_id, partner_name, pair_id)"
                    " VALUES (?, ?, ?, ?, ?, ?)",
                    (
                        (day, int(group_id), int(user_a), int(user_b), name_b, pair_id),
                        (day, int(group_id), int(user_b), int(user_a), name_a, pair_id),
                    ),
                )
        except sqlite3.IntegrityError as exc:
            raise WaifuPairConflict(f"{user_a}/{user_b} 已被配对") from exc

    def pair_count(self, day: str, group_id: int) -> int:
        with self._lock:
            row = self._conn.execute(
                "SELECT COUNT(*) AS n FROM waifu_pairs WHERE day = ? AND group_id = ?",
                (day, int(group_id)),
            ).fetchone()
        return int(row["n"]) if row is not None else 0

    def prune_before(self, day: str) -> int:
        """删除早于 day（YYYY-MM-DD）的配对和成员行；返回删除的配对数。"""
        with self._lock, self._conn:
            row = self._conn.execute(
                "SELECT COUNT(*) AS n FROM waifu_pairs WHERE day < ?",
                (day,),
            ).fetchone()
            self._conn.execute("DELETE FROM waifu_members WHERE day < ?", (day,))
            self._conn.execute("DELETE FROM waifu_pairs WHERE day < ?", (day,))
            self._conn.execute(
                "DELETE FROM waifu_fixed_results WHERE day < ?", (day,)
            )
        return int(row["n"]) if row is not None else 0

    def close(self) -> None:
        with self._lock:
            if self._conn is None:
                return
            try:
                self._conn.close()
            finally:
                self._conn = None  # type: ignore[assignment]
