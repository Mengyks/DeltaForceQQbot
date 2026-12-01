"""`/query` 联网搜索插件。

流程：校验问题 → 抢全局锁/额度 → 小调用生成“接下来要做什么” → 确认消息
→ 后台联网搜索/总结/截图 → 发送图片（失败回退文字）。

全局悲观锁：同一时刻只允许一个查询；拿不到锁直接失败，不排队。
"""

from __future__ import annotations

import asyncio
import base64
import logging
import math
import time

from nonebot import on_message
from nonebot.adapters.onebot.v11 import (
    Bot,
    GroupMessageEvent,
    Message,
    MessageSegment,
)
from nonebot.rule import Rule

from deltaforce_bot.runtime import get_runtime
from deltaforce_bot.services.text import parse_query_command
from deltaforce_bot.services.web_query import (
    QueryAdmission,
    WebQueryError,
    WebQuerySearchError,
    WebQueryTimeout,
)

logger = logging.getLogger(__name__)

_tasks: set[asyncio.Task] = set()


def _is_query_command(event: GroupMessageEvent) -> bool:
    if not isinstance(event, GroupMessageEvent):
        return False
    matched, _ = parse_query_command(event.get_plaintext() or "")
    if not matched:
        return False
    try:
        settings = get_runtime().settings
    except Exception:  # noqa: BLE001  运行时未初始化时不触发
        return False
    return event.group_id in settings.query_group_set


query_matcher = on_message(rule=Rule(_is_query_command), priority=10, block=True)


def _admission_message(admission: QueryAdmission, settings) -> str:
    if admission.reason == "busy":
        return "现在有别的查询正在进行，请稍后再试（不排队）～"
    if admission.reason == "daily_limit":
        return (
            f"今天全机器人的 {settings.query_daily_limit} 次查询额度已经用完了，"
            "明天再来吧～"
        )
    if admission.reason == "user_limit":
        minutes = max(1, math.ceil(admission.wait_seconds / 60))
        return (
            f"每人每小时最多查询 {settings.query_user_limit} 次，"
            f"还要等约 {minutes} 分钟～"
        )
    return "搜索功能还没准备好，先找管理员看看～"


def _ack_message(event: GroupMessageEvent, question: str, plan: str) -> Message:
    segments: list[MessageSegment] = []
    if event.message_id:
        segments.append(MessageSegment.reply(event.message_id))
    segments.append(MessageSegment.text(f"/query {question}\n{plan}"))
    return Message(segments)


def _image_message(image: bytes, *, message_id: int = 0) -> Message:
    segments: list[MessageSegment] = []
    if message_id:
        segments.append(MessageSegment.reply(message_id))
    segments.append(
        MessageSegment.image("base64://" + base64.b64encode(image).decode())
    )
    return Message(segments)


async def _send_image(
    bot: Bot,
    *,
    group_id: int,
    message_id: int,
    image: bytes,
) -> bool:
    try:
        await bot.send_group_msg(
            group_id=group_id,
            message=_image_message(image, message_id=message_id),
        )
        return True
    except Exception as exc:  # noqa: BLE001  发图失败由调用方回退文字
        logger.warning(
            "query 图片发送失败：group=%s %s: %s",
            group_id,
            exc.__class__.__name__,
            exc,
        )
        return False


async def _send_text(
    bot: Bot,
    *,
    group_id: int,
    message_id: int,
    text: str,
) -> bool:
    segments: list[MessageSegment] = []
    if message_id:
        segments.append(MessageSegment.reply(message_id))
    segments.append(MessageSegment.text(text[:1800]))
    try:
        await bot.send_group_msg(group_id=group_id, message=Message(segments))
        return True
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "query 文字发送失败：group=%s %s: %s",
            group_id,
            exc.__class__.__name__,
            exc,
        )
        return False


async def _run_query(
    bot: Bot,
    event: GroupMessageEvent,
    question: str,
    service,
) -> None:
    started = time.monotonic()
    group_id = event.group_id
    message_id = int(event.message_id or 0)
    try:
        answer = await service.answer(question)
        image = await service.render(answer)
        if image is not None and await _send_image(
            bot,
            group_id=group_id,
            message_id=message_id,
            image=image,
        ):
            logger.info(
                "回复 query（图片 %s KB）：group=%s user=%s %.1fs 来源=%s",
                len(image) // 1024,
                group_id,
                event.user_id,
                time.monotonic() - started,
                len(answer.sources),
            )
            return
        if await _send_text(
            bot,
            group_id=group_id,
            message_id=message_id,
            text=answer.plain_text(),
        ):
            logger.info(
                "回复 query（文字降级）：group=%s user=%s %.1fs",
                group_id,
                event.user_id,
                time.monotonic() - started,
            )
    except WebQueryTimeout as exc:
        logger.warning("query 超时：group=%s %s", group_id, exc)
        await _send_text(
            bot,
            group_id=group_id,
            message_id=message_id,
            text="这次搜索超时了，稍后再试～",
        )
    except WebQuerySearchError as exc:
        logger.warning("query 搜索失败：group=%s %s", group_id, exc)
        await _send_text(
            bot,
            group_id=group_id,
            message_id=message_id,
            text="联网搜索失败了，稍后再试～",
        )
    except WebQueryError as exc:
        logger.warning("query 失败：group=%s %s", group_id, exc)
        await _send_text(
            bot,
            group_id=group_id,
            message_id=message_id,
            text="这次查询没成功，稍后再试～",
        )
    except asyncio.CancelledError:
        raise
    except Exception:  # noqa: BLE001
        logger.exception("query 未预期错误：group=%s user=%s", group_id, event.user_id)
        await _send_text(
            bot,
            group_id=group_id,
            message_id=message_id,
            text="这次查询出了点问题，稍后再试～",
        )
    finally:
        service.release()


@query_matcher.handle()
async def handle_query(bot: Bot, event: GroupMessageEvent) -> None:
    runtime = get_runtime()
    settings = runtime.settings
    matched, question = parse_query_command(event.get_plaintext() or "")
    if not matched:
        return
    if not question:
        await query_matcher.finish(
            "用法：/query <问题>，例如 /query 三角洲新赛季有什么改动"
        )
        return

    max_chars = max(int(getattr(settings, "query_max_question_chars", 300)), 1)
    if len(question) > max_chars:
        await query_matcher.finish(f"问题太长了，请控制在 {max_chars} 字以内～")
        return

    service = getattr(runtime, "web_query", None)
    if service is None or not service.available:
        await query_matcher.finish("搜索功能还没准备好，先找管理员看看～")
        return

    admission = service.begin(event.user_id)
    if not admission.ok:
        await query_matcher.finish(_admission_message(admission, settings))
        return

    try:
        plan = await service.plan(question)
        await query_matcher.send(_ack_message(event, question, plan))
    except asyncio.CancelledError:
        service.release()
        raise
    except Exception:  # noqa: BLE001
        service.release()
        logger.exception("query 确认消息失败：group=%s", event.group_id)
        await query_matcher.finish("这次查询没开始成功，稍后再试～")
        return

    try:
        task = asyncio.create_task(
            _run_query(bot, event, question, service),
            name=f"web-query-{event.group_id}-{event.user_id}",
        )
    except Exception:  # noqa: BLE001
        service.release()
        logger.exception("query 后台任务创建失败：group=%s", event.group_id)
        return
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)
