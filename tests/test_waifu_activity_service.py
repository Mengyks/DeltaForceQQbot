"""猪结婚活跃度服务：被动计数、固定配对跳过、昨日懒加载。"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from deltaforce_bot.adapters.waifu_activity_store import WaifuActivityStore
from deltaforce_bot.adapters.waifu_store import WaifuStore
from deltaforce_bot.services.waifu_activity import (
    WaifuActivityService,
    day_from_timestamp,
    previous_day,
)

TZ = timezone(timedelta(hours=8))
GROUP = 30000
TODAY = "2026-12-01"
YESTERDAY = "2026-11-30"


def ts(text: str) -> float:
    return datetime.strptime(text, "%Y-%m-%d %H:%M:%S").replace(tzinfo=TZ).timestamp()


@pytest.fixture
def waifu_store(tmp_path: Path) -> WaifuStore:
    instance = WaifuStore(tmp_path / "waifu.sqlite3")
    yield instance
    instance.close()


@pytest.fixture
def activity_store(tmp_path: Path) -> WaifuActivityStore:
    instance = WaifuActivityStore(tmp_path / "waifu_activity.sqlite3")
    yield instance
    instance.close()


def make_service(
    activity_store: WaifuActivityStore,
    waifu_store: WaifuStore,
    *,
    today: str = TODAY,
) -> WaifuActivityService:
    return WaifuActivityService(
        activity_store,
        waifu_store,
        today_fn=lambda: today,
        fixed_refresh_seconds=1.0,
    )


def test_day_helpers() -> None:
    assert previous_day(TODAY) == YESTERDAY
    assert day_from_timestamp(ts("2026-11-30 23:59:59")) == YESTERDAY
    assert day_from_timestamp(ts("2026-12-01 00:00:00")) == TODAY


async def test_record_and_load_yesterday_counts(
    activity_store: WaifuActivityStore,
    waifu_store: WaifuStore,
) -> None:
    service = make_service(activity_store, waifu_store)

    await service.record_message(
        group_id=GROUP, user_id=2, timestamp=ts("2026-11-30 10:00:00")
    )
    await service.record_message(
        group_id=GROUP, user_id=2, timestamp=ts("2026-11-30 11:00:00")
    )
    await service.record_message(
        group_id=GROUP, user_id=3, timestamp=ts("2026-11-30 12:00:00")
    )

    assert await service.counts_for(GROUP) == {2: 2, 3: 1}
    assert await service.counts_for(GROUP + 1) is None


async def test_no_data_returns_none(
    activity_store: WaifuActivityStore,
    waifu_store: WaifuStore,
) -> None:
    service = make_service(activity_store, waifu_store)
    assert await service.counts_for(GROUP) is None


async def test_fixed_pair_users_are_not_recorded(
    activity_store: WaifuActivityStore,
    waifu_store: WaifuStore,
) -> None:
    waifu_store.add_fixed_pair(100, 200)
    service = make_service(activity_store, waifu_store)

    await service.record_message(
        group_id=GROUP, user_id=100, timestamp=ts("2026-11-30 10:00:00")
    )
    await service.record_message(
        group_id=GROUP, user_id=200, timestamp=ts("2026-11-30 10:01:00")
    )
    await service.record_message(
        group_id=GROUP, user_id=300, timestamp=ts("2026-11-30 10:02:00")
    )

    assert await service.counts_for(GROUP) == {300: 1}
    assert activity_store.load_counts(GROUP, YESTERDAY) == {300: 1}


async def test_event_timestamp_assigns_day(
    activity_store: WaifuActivityStore,
    waifu_store: WaifuStore,
) -> None:
    service = make_service(activity_store, waifu_store)

    await service.record_message(
        group_id=GROUP, user_id=2, timestamp=ts("2026-11-30 23:59:59")
    )
    await service.record_message(
        group_id=GROUP, user_id=3, timestamp=ts("2026-12-01 00:00:00")
    )

    assert await service.counts_for(GROUP) == {2: 1}
    assert activity_store.load_counts(GROUP, TODAY) == {3: 1}


async def test_invalid_ids_are_ignored(
    activity_store: WaifuActivityStore,
    waifu_store: WaifuStore,
) -> None:
    service = make_service(activity_store, waifu_store)

    await service.record_message(
        group_id=0, user_id=2, timestamp=ts("2026-11-30 10:00:00")
    )
    await service.record_message(
        group_id=GROUP, user_id=0, timestamp=ts("2026-11-30 10:00:00")
    )

    assert await service.counts_for(GROUP) is None


async def test_prune_before(activity_store: WaifuActivityStore, waifu_store: WaifuStore) -> None:
    service = make_service(activity_store, waifu_store)
    activity_store.increment("2026-11-01", GROUP, 2)
    activity_store.increment(YESTERDAY, GROUP, 2)

    removed = await service.prune_before(YESTERDAY)

    assert removed == 1
    assert activity_store.load_counts(GROUP, "2026-11-01") == {}
    assert activity_store.load_counts(GROUP, YESTERDAY) == {2: 1}
