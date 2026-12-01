"""猪结婚活跃度计数 SQLite：按天/按群累加、读取与清理。"""

from __future__ import annotations

from pathlib import Path

import pytest

from deltaforce_bot.adapters.waifu_activity_store import WaifuActivityStore

DAY = "2026-11-30"
PREV = "2026-11-29"
GROUP = 30000
OTHER_GROUP = 30001


@pytest.fixture
def store(tmp_path: Path) -> WaifuActivityStore:
    instance = WaifuActivityStore(tmp_path / "waifu_activity.sqlite3")
    yield instance
    instance.close()


def test_increment_accumulates_one_row_per_user_day(store: WaifuActivityStore) -> None:
    store.increment(DAY, GROUP, 2)
    store.increment(DAY, GROUP, 2)
    store.increment(DAY, GROUP, 3)

    assert store.load_counts(GROUP, DAY) == {2: 2, 3: 1}
    assert store.load_counts(GROUP, PREV) == {}
    assert store.load_counts(OTHER_GROUP, DAY) == {}


def test_day_and_group_are_isolated(store: WaifuActivityStore) -> None:
    store.increment(DAY, GROUP, 2)
    store.increment(PREV, GROUP, 2)
    store.increment(DAY, GROUP, 2)
    store.increment(DAY, OTHER_GROUP, 2)

    assert store.load_counts(GROUP, DAY) == {2: 2}
    assert store.load_counts(GROUP, PREV) == {2: 1}
    assert store.load_counts(OTHER_GROUP, DAY) == {2: 1}


def test_prune_before_removes_old_days(store: WaifuActivityStore) -> None:
    store.increment(PREV, GROUP, 2)
    store.increment(DAY, GROUP, 2)

    removed = store.prune_before(DAY)

    assert removed == 1
    assert store.load_counts(GROUP, PREV) == {}
    assert store.load_counts(GROUP, DAY) == {2: 1}
