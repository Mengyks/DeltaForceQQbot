"""猪结婚活跃度：被动记录群消息计数，懒加载昨日权重。

- 只记录数量：日期、群号、QQ 号、当天消息条数；
- 不保存消息内容、图片、消息 ID；
- 固定配对用户不记录（他们不会进入随机候选池）；
- 当天第一次 `/waifu` 时读取昨天该群的计数；没有数据时由调用方降级均匀随机。
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable
from datetime import datetime, timedelta, timezone

from deltaforce_bot.adapters.waifu_activity_store import WaifuActivityStore
from deltaforce_bot.adapters.waifu_store import WaifuStore

logger = logging.getLogger(__name__)

_TZ = timezone(timedelta(hours=8))


def today_utc8() -> str:
    return datetime.now(_TZ).strftime("%Y-%m-%d")


def day_from_timestamp(timestamp: float) -> str:
    return datetime.fromtimestamp(float(timestamp), _TZ).strftime("%Y-%m-%d")


def previous_day(day: str) -> str:
    parsed = datetime.strptime(day, "%Y-%m-%d")
    return (parsed - timedelta(days=1)).strftime("%Y-%m-%d")


class WaifuActivityService:
    def __init__(
        self,
        store: WaifuActivityStore,
        waifu_store: WaifuStore,
        *,
        today_fn: Callable[[], str] = today_utc8,
        fixed_refresh_seconds: float = 60.0,
    ) -> None:
        self.store = store
        self._waifu_store = waifu_store
        self._today_fn = today_fn
        self._fixed_refresh_seconds = max(float(fixed_refresh_seconds), 1.0)
        self._fixed_ids: set[int] = set()
        self._fixed_checked_at = -1e9
        self._fixed_lock = asyncio.Lock()

    async def record_message(
        self,
        *,
        group_id: int,
        user_id: int,
        timestamp: float,
    ) -> None:
        """记录一条群消息的计数；不保存任何内容。"""
        if int(group_id) <= 0 or int(user_id) <= 0:
            return
        await self._refresh_fixed_if_needed()
        if int(user_id) in self._fixed_ids:
            return
        day = day_from_timestamp(timestamp)
        await asyncio.to_thread(
            self.store.increment,
            day,
            int(group_id),
            int(user_id),
        )

    async def counts_for(self, group_id: int) -> dict[int, int] | None:
        """返回该群昨天的计数；没有可用数据时返回 None（调用方均匀随机）。"""
        day = previous_day(self._today_fn())
        counts = await asyncio.to_thread(self.store.load_counts, group_id, day)
        return counts or None

    async def prune_before(self, day: str) -> int:
        return int(await asyncio.to_thread(self.store.prune_before, day))

    async def _refresh_fixed_if_needed(self) -> None:
        now = time.monotonic()
        if now - self._fixed_checked_at < self._fixed_refresh_seconds:
            return
        async with self._fixed_lock:
            now = time.monotonic()
            if now - self._fixed_checked_at < self._fixed_refresh_seconds:
                return
            try:
                fixed_ids = await asyncio.to_thread(
                    self._waifu_store.fixed_user_ids
                )
            except Exception as exc:  # noqa: BLE001  缓存失败不影响记录
                logger.warning(
                    "猪结婚活跃度刷新固定配对失败：%s: %s",
                    exc.__class__.__name__,
                    exc,
                )
            else:
                self._fixed_ids = {int(item) for item in fixed_ids}
            self._fixed_checked_at = now
