"""猪结婚业务逻辑：每天每群形成互不重叠的配对。

规则：
- 固定配对优先：发送者在固定配对表里时直接返回绑定的伴侣；
- 发送者当天已配对：直接返回伴侣和缓存图；
- 未配对：从“未配对、非机器人、非自己、非固定配对成员”的群成员里，
  按昨天发言数加权选一个（沉默成员保留保底权重）；
  拼图（发送者在左、被选中者在右）并写入当天配对；
- 一对形成后，两个成员都不能再被其他人选中；
- 配对按“日期 + 群号”隔离，跨天重置。
"""

from __future__ import annotations

import asyncio
import logging
import random
from datetime import datetime, timedelta, timezone
from typing import Callable, Iterable, Mapping

from deltaforce_bot.adapters.waifu_avatar import WaifuAvatarClient, WaifuAvatarError
from deltaforce_bot.adapters.waifu_store import WaifuPairConflict, WaifuStore
from deltaforce_bot.models.waifu import WaifuMember, WaifuResult
from deltaforce_bot.render.waifu_card import WaifuRenderError, compose, decode_avatar

logger = logging.getLogger(__name__)

_TZ = timezone(timedelta(hours=8))


def today_utc8() -> str:
    return datetime.now(_TZ).strftime("%Y-%m-%d")


class WaifuError(RuntimeError):
    """本功能可预期的失败（插件据此回文字提示）。"""


class WaifuUnavailable(WaifuError):
    """模板/依赖不可用。"""


class WaifuNoCandidates(WaifuError):
    """群里没有其他未配对群友可选。"""


class WaifuAvatarDownloadError(WaifuError):
    """头像下载/解码失败。"""


class WaifuService:
    def __init__(
        self,
        store: WaifuStore,
        avatar_client: WaifuAvatarClient,
        template,
        *,
        max_attempts: int = 3,
        keep_days: int = 2,
        activity_base_weight: int = 1,
        today_fn: Callable[[], str] = today_utc8,
        rng: random.Random | None = None,
    ) -> None:
        self.store = store
        self.avatar_client = avatar_client
        self.template = template
        self.max_attempts = max(int(max_attempts), 1)
        self.keep_days = max(int(keep_days), 1)
        self.activity_base_weight = max(int(activity_base_weight), 0)
        self._today = today_fn
        self._rng = rng or random.Random()
        self._locks: dict[tuple[str, int], asyncio.Lock] = {}
        self._last_prune_day: str | None = None

    @property
    def available(self) -> bool:
        return self.template is not None

    async def handle(
        self,
        *,
        group_id: int,
        sender_id: int,
        sender_name: str,
        members: Iterable[WaifuMember],
        activity_counts: Mapping[int, int] | None = None,
    ) -> WaifuResult:
        if not self.available:
            raise WaifuUnavailable("猪结婚模板不可用")

        member_list = list(members)
        day = self._today()
        await self._prune_once(day)
        async with self._lock_for(day, group_id):
            fixed_partner = await asyncio.to_thread(
                self.store.fixed_partner, sender_id
            )
            if fixed_partner is not None:
                if int(fixed_partner) <= 0 or int(fixed_partner) == int(sender_id):
                    logger.warning(
                        "猪结婚固定配对数据异常：group=%s sender=%s partner=%s，按随机配对处理",
                        group_id,
                        sender_id,
                        fixed_partner,
                    )
                else:
                    return await self._handle_fixed(
                        day=day,
                        group_id=group_id,
                        sender_id=sender_id,
                        partner_id=int(fixed_partner),
                        members=member_list,
                    )

            cached = await asyncio.to_thread(
                self.store.get_partner, day, group_id, sender_id
            )
            if cached is not None:
                cached_partner_fixed = await asyncio.to_thread(
                    self.store.fixed_partner, cached.partner_id
                )
                if cached_partner_fixed is None:
                    logger.debug(
                        "猪结婚命中缓存：group=%s sender=%s partner=%s",
                        group_id,
                        sender_id,
                        cached.partner_id,
                    )
                    return cached
                logger.info(
                    "猪结婚固定配对覆盖旧随机配对：group=%s sender=%s old_partner=%s",
                    group_id,
                    sender_id,
                    cached.partner_id,
                )
                await self._remove_stale_random_pair(day, group_id, sender_id)

            paired = await asyncio.to_thread(
                self.store.paired_users, day, group_id
            )
            fixed_ids = await asyncio.to_thread(self.store.fixed_user_ids)
            candidates = self._candidates(
                member_list, sender_id, paired, exclude_ids=fixed_ids
            )
            if not candidates:
                raise WaifuNoCandidates("没有其他未配对群友可选")

            sender_avatar = await self._fetch_avatar(sender_id)
            try:
                sender_image = await asyncio.to_thread(decode_avatar, sender_avatar)
            except WaifuRenderError as exc:
                raise WaifuAvatarDownloadError(f"发送者头像无法解析：{exc}") from exc

            last_error: Exception | None = None
            ordered = self._weighted_order(candidates, activity_counts)
            for member in ordered[: self.max_attempts]:
                try:
                    target_data = await self._fetch_avatar(member.user_id)
                    image = await asyncio.to_thread(
                        self._compose_one, sender_image, target_data
                    )
                except (WaifuAvatarDownloadError, WaifuRenderError) as exc:
                    last_error = exc
                    logger.warning(
                        "猪结婚候选 %s 处理失败，换下一个：%s",
                        member.user_id,
                        exc,
                    )
                    continue

                try:
                    await asyncio.to_thread(
                        self.store.create_pair,
                        day,
                        group_id,
                        sender_id,
                        sender_name or str(sender_id),
                        member.user_id,
                        member.name or str(member.user_id),
                        image,
                    )
                except WaifuPairConflict as exc:
                    # 并发请求抢先配对了这个成员；换下一个候选
                    last_error = exc
                    logger.debug("猪结婚并发冲突：%s", exc)
                    continue

                logger.info(
                    "猪结婚配对：group=%s %s(%s) ↔ %s(%s)",
                    group_id,
                    sender_id,
                    sender_name,
                    member.user_id,
                    member.name,
                )
                return WaifuResult(
                    partner_id=member.user_id,
                    partner_name=member.name or str(member.user_id),
                    image=image,
                )

            raise WaifuAvatarDownloadError(
                f"没有可用的头像，最后一个错误：{last_error}"
            )

    async def _handle_fixed(
        self,
        *,
        day: str,
        group_id: int,
        sender_id: int,
        partner_id: int,
        members: list[WaifuMember],
    ) -> WaifuResult:
        """固定配对优先：不查随机配对、不做候选筛选，直接返回 A-B 结果。"""
        cached = await asyncio.to_thread(
            self.store.get_fixed_result, day, group_id, sender_id
        )
        if cached is not None and cached.partner_id == partner_id:
            await self._remove_stale_random_pair(day, group_id, sender_id)
            logger.debug(
                "猪结婚固定配对命中缓存：group=%s sender=%s partner=%s",
                group_id,
                sender_id,
                partner_id,
            )
            return cached

        partner_name = self._member_name(members, partner_id)
        sender_avatar = await self._fetch_avatar(sender_id)
        try:
            sender_image = await asyncio.to_thread(decode_avatar, sender_avatar)
        except WaifuRenderError as exc:
            raise WaifuAvatarDownloadError(f"发送者头像无法解析：{exc}") from exc

        target_data = await self._fetch_avatar(partner_id)
        image = await asyncio.to_thread(self._compose_one, sender_image, target_data)
        result = WaifuResult(
            partner_id=partner_id,
            partner_name=partner_name,
            image=image,
        )
        await asyncio.to_thread(
            self.store.save_fixed_result,
            day,
            group_id,
            sender_id,
            partner_id,
            partner_name,
            image,
        )
        await self._remove_stale_random_pair(day, group_id, sender_id)
        logger.info(
            "猪结婚固定配对：group=%s %s ↔ %s(%s)",
            group_id,
            sender_id,
            partner_id,
            partner_name,
        )
        return result

    async def _remove_stale_random_pair(
        self, day: str, group_id: int, sender_id: int
    ) -> None:
        """删除固定用户当天旧的随机配对；失败只记日志，不影响固定结果。"""
        try:
            removed = await asyncio.to_thread(
                self.store.remove_pair_for_user, day, group_id, sender_id
            )
        except Exception as exc:  # noqa: BLE001  清理失败不能影响配对结果
            logger.warning(
                "清理旧随机配对失败：group=%s sender=%s %s: %s",
                group_id,
                sender_id,
                exc.__class__.__name__,
                exc,
            )
            return
        if removed:
            logger.info(
                "猪结婚清理旧随机配对：group=%s sender=%s", group_id, sender_id
            )

    @staticmethod
    def _member_name(members: Iterable[WaifuMember], user_id: int) -> str:
        for member in members:
            if int(member.user_id) == int(user_id):
                return member.name or str(user_id)
        return str(user_id)

    def _candidates(
        self,
        members: Iterable[WaifuMember],
        sender_id: int,
        paired: set[int],
        *,
        exclude_ids: set[int] | None = None,
    ) -> list[WaifuMember]:
        excluded = exclude_ids or set()
        result: list[WaifuMember] = []
        seen: set[int] = set()
        for member in members:
            user_id = int(member.user_id)
            if user_id <= 0 or user_id == int(sender_id):
                continue
            if (
                member.is_robot
                or user_id in paired
                or user_id in seen
                or user_id in excluded
            ):
                continue
            seen.add(user_id)
            result.append(member)
        return result

    def _weighted_order(
        self,
        candidates: list[WaifuMember],
        activity_counts: Mapping[int, int] | None,
    ) -> list[WaifuMember]:
        """按昨天发言数生成候选顺序；没有数据时降级为均匀随机。

        权重 = 保底权重 + 昨天发言条数。沉默成员仍有保底权重；
        固定配对用户已经在 candidates 之外，不参与权重。
        """
        if not candidates:
            return []
        ordered = list(candidates)
        if not activity_counts:
            self._rng.shuffle(ordered)
            return ordered

        weights = [
            max(
                self.activity_base_weight
                + int(activity_counts.get(member.user_id, 0)),
                0,
            )
            for member in candidates
        ]
        if sum(weights) <= 0:
            self._rng.shuffle(ordered)
            return ordered

        pool = list(candidates)
        pool_weights = list(weights)
        ordered = []
        while pool:
            total = sum(pool_weights)
            if total <= 0:
                self._rng.shuffle(pool)
                ordered.extend(pool)
                break
            index = self._rng.choices(range(len(pool)), weights=pool_weights, k=1)[0]
            ordered.append(pool.pop(index))
            pool_weights.pop(index)
        return ordered

    async def _fetch_avatar(self, user_id: int) -> bytes:
        try:
            return await self.avatar_client.fetch(user_id)
        except WaifuAvatarError as exc:
            raise WaifuAvatarDownloadError(
                f"下载 QQ {user_id} 头像失败：{exc}"
            ) from exc

    def _compose_one(self, sender_image, target_data: bytes) -> bytes:
        try:
            target_image = decode_avatar(target_data)
            return compose(self.template, sender_image, target_image)
        except WaifuRenderError as exc:
            raise WaifuRenderError(f"拼图失败：{exc}") from exc

    async def _prune_once(self, day: str) -> None:
        """每天第一次调用时清理过期配对；避免长期运行后 BLOB 越积越多。"""
        if self._last_prune_day == day:
            return
        try:
            cutoff = (
                datetime.strptime(day, "%Y-%m-%d")
                - timedelta(days=self.keep_days - 1)
            ).strftime("%Y-%m-%d")
        except ValueError:
            cutoff = day
        removed = await asyncio.to_thread(self.store.prune_before, cutoff)
        self._last_prune_day = day
        if removed:
            logger.info("猪结婚清理旧配对：%s 组（早于 %s）", removed, cutoff)

    def _lock_for(self, day: str, group_id: int) -> asyncio.Lock:
        key = (day, int(group_id))
        lock = self._locks.get(key)
        if lock is None:
            lock = asyncio.Lock()
            self._locks[key] = lock
        return lock
