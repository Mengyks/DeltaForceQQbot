"""`/query` 插件：命令规则、确认消息、后台发送与错误降级。"""

from __future__ import annotations

import asyncio
import base64
from types import SimpleNamespace

import nonebot
import pytest
from nonebot.adapters.onebot.v11 import GroupMessageEvent, Message

from deltaforce_bot.models.web_query import QueryAnswer, QueryParagraph, QuerySource
from deltaforce_bot.services.web_query import (
    QueryAdmission,
    WebQuerySearchError,
    WebQueryTimeout,
)
from tests.support import PROJECT_ROOT

PLUGIN_PATH = PROJECT_ROOT / "plugins" / "web_query.py"


def make_event(
    text: str,
    *,
    group_id: int = 30000,
    user_id: int = 20000,
    message_id: int = 42,
) -> GroupMessageEvent:
    return GroupMessageEvent(
        time=0,
        self_id=10000,
        post_type="message",
        message_type="group",
        sub_type="normal",
        message_id=message_id,
        user_id=user_id,
        message=Message(text),
        raw_message=text,
        font=0,
        sender={"card": "群友A", "nickname": "A"},
        group_id=group_id,
    )


@pytest.fixture(scope="module")
def plugin():
    loaded = nonebot.get_plugin("web_query")
    if loaded is not None:
        return loaded
    loaded = nonebot.load_plugin(PLUGIN_PATH)
    assert loaded is not None, "query 插件加载失败"
    return loaded


@pytest.fixture(autouse=True)
def _clear_tasks(plugin):
    plugin.module._tasks.clear()
    yield
    plugin.module._tasks.clear()


def make_answer() -> QueryAnswer:
    return QueryAnswer(
        title="测试标题",
        summary="测试摘要。",
        paragraphs=(QueryParagraph("正文内容。"),),
        sources=(QuerySource("来源 A", "https://example.com/a", "example.com"),),
        question="测试问题",
    )


def make_settings(**overrides):
    base = {
        "query_group_set": {30000},
        "query_daily_limit": 40,
        "query_user_limit": 2,
        "query_user_window": 3600,
        "query_max_question_chars": 300,
    }
    base.update(overrides)
    return SimpleNamespace(**base)


def make_runtime(service, settings=None):
    return SimpleNamespace(settings=settings or make_settings(), web_query=service)


def test_matcher_priority(plugin) -> None:
    assert plugin.module.query_matcher.priority == 10
    assert plugin.module.query_matcher.block is True


def test_command_rule_requires_whitelist(plugin, monkeypatch) -> None:
    monkeypatch.setattr(plugin.module, "get_runtime", lambda: make_runtime(None))
    rule = plugin.module._is_query_command

    assert rule(make_event("/query 测试问题")) is True
    assert rule(make_event("／query 测试问题")) is True
    assert rule(make_event("  /query 测试问题  ")) is True
    assert rule(make_event("/query")) is True
    assert rule(make_event("query 测试问题")) is False
    assert rule(make_event("/queryx 测试问题")) is False
    assert rule(make_event("/query 测试问题", group_id=30001)) is False


def test_admission_messages() -> None:
    settings = make_settings()
    assert "别的查询" in plugin_message("busy", settings)
    assert "40 次" in plugin_message("daily_limit", settings)
    assert "还要等约 2 分钟" in plugin_message("user_limit", settings, wait=90)
    assert "还没准备好" in plugin_message("unavailable", settings)


def plugin_message(reason: str, settings, *, wait: float = 0) -> str:
    from plugins.web_query import _admission_message

    return _admission_message(QueryAdmission(False, reason, wait), settings)


def test_ack_message_echoes_command_and_plan(plugin) -> None:
    message = plugin.module._ack_message(make_event("/query 测试问题"), "测试问题", "先查官方公告。")
    assert [segment.type for segment in message] == ["reply", "text"]
    assert message[1].data["text"] == "/query 测试问题\n先查官方公告。"

    without_reply = plugin.module._ack_message(
        make_event("/query 测试问题", message_id=0),
        "测试问题",
        "先查官方公告。",
    )
    assert [segment.type for segment in without_reply] == ["text"]


class FakeBot:
    def __init__(self, *, fail_first: bool = False) -> None:
        self.fail_first = fail_first
        self.calls = 0
        self.sent: list[Message] = []

    async def send_group_msg(self, *, group_id: int, message: Message) -> None:
        self.calls += 1
        if self.fail_first and self.calls == 1:
            raise RuntimeError("send failed")
        self.sent.append(message)


class FakeService:
    def __init__(
        self,
        *,
        answer: QueryAnswer | None = None,
        image: bytes | None = b"image-bytes",
        answer_error: Exception | None = None,
        available: bool = True,
        admission: QueryAdmission | None = None,
        plan: str = "先查官方公告。",
        plan_error: Exception | None = None,
    ) -> None:
        self.answer_value = answer or make_answer()
        self.image = image
        self.answer_error = answer_error
        self.available = available
        self.admission = admission or QueryAdmission(True)
        self.plan_text = plan
        self.plan_error = plan_error
        self.begin_calls: list[int] = []
        self.released = False

    def begin(self, user_id: int) -> QueryAdmission:
        self.begin_calls.append(user_id)
        return self.admission

    async def plan(self, question: str) -> str:
        if self.plan_error is not None:
            raise self.plan_error
        return self.plan_text

    async def answer(self, question: str) -> QueryAnswer:
        if self.answer_error is not None:
            raise self.answer_error
        return self.answer_value

    async def render(self, answer: QueryAnswer) -> bytes | None:
        return self.image

    def release(self) -> None:
        self.released = True


async def test_run_query_sends_image_and_releases(plugin) -> None:
    bot = FakeBot()
    service = FakeService()
    event = make_event("/query 测试问题")

    await plugin.module._run_query(bot, event, "测试问题", service)

    assert service.released is True
    assert len(bot.sent) == 1
    segments = bot.sent[0]
    assert [segment.type for segment in segments] == ["reply", "image"]
    encoded = str(segments[1].data["file"]).removeprefix("base64://")
    assert base64.b64decode(encoded) == b"image-bytes"


async def test_run_query_falls_back_to_text(plugin) -> None:
    bot = FakeBot()
    service = FakeService(image=None)
    await plugin.module._run_query(bot, make_event("/query 测试问题"), "测试问题", service)

    assert service.released is True
    assert len(bot.sent) == 1
    segments = bot.sent[0]
    assert [segment.type for segment in segments] == ["reply", "text"]
    text = segments[1].data["text"]
    assert "测试标题" in text
    assert "来源 A" in text


async def test_run_query_falls_back_when_image_send_fails(plugin) -> None:
    bot = FakeBot(fail_first=True)
    service = FakeService(image=b"image-bytes")
    await plugin.module._run_query(bot, make_event("/query 测试问题"), "测试问题", service)

    assert service.released is True
    assert len(bot.sent) == 1
    assert bot.sent[0][-1].type == "text"


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (WebQueryTimeout("timeout"), "超时"),
        (WebQuerySearchError("search"), "联网搜索失败"),
        (RuntimeError("boom"), "出了点问题"),
    ],
)
async def test_run_query_error_messages(plugin, error, expected) -> None:
    bot = FakeBot()
    service = FakeService(answer_error=error)
    await plugin.module._run_query(bot, make_event("/query 测试问题"), "测试问题", service)

    assert service.released is True
    assert len(bot.sent) == 1
    assert expected in bot.sent[0][-1].data["text"]


class StopCommand(Exception):
    pass


class FakeMatcher:
    def __init__(self, *, fail_send: bool = False) -> None:
        self.fail_send = fail_send
        self.sent: list[Message] = []
        self.finished: list[str] = []

    async def send(self, message: Message) -> None:
        if self.fail_send:
            raise RuntimeError("send failed")
        self.sent.append(message)

    async def finish(self, message: str) -> None:
        self.finished.append(str(message))
        raise StopCommand


async def call_handler(
    plugin,
    monkeypatch,
    event: GroupMessageEvent,
    service: FakeService,
    *,
    fail_send: bool = False,
    fake_run=None,
):
    matcher = FakeMatcher(fail_send=fail_send)
    monkeypatch.setattr(plugin.module, "query_matcher", matcher)
    monkeypatch.setattr(plugin.module, "get_runtime", lambda: make_runtime(service))
    if fake_run is not None:
        monkeypatch.setattr(plugin.module, "_run_query", fake_run)
    try:
        await plugin.module.handle_query(FakeBot(), event)
    except StopCommand:
        pass
    return matcher


async def test_handler_success_sends_ack_and_releases(plugin, monkeypatch) -> None:
    service = FakeService(plan="我先查官方公告。")

    async def fake_run(bot, event, question, svc):
        svc.release()

    matcher = await call_handler(
        plugin,
        monkeypatch,
        make_event("/query 测试问题"),
        service,
        fake_run=fake_run,
    )
    await asyncio.sleep(0)

    assert matcher.finished == []
    assert len(matcher.sent) == 1
    assert matcher.sent[0][-1].data["text"] == "/query 测试问题\n我先查官方公告。"
    assert service.begin_calls == [20000]
    assert service.released is True


async def test_handler_empty_question_shows_usage(plugin, monkeypatch) -> None:
    service = FakeService()
    matcher = await call_handler(plugin, monkeypatch, make_event("/query"), service)

    assert matcher.sent == []
    assert "用法" in matcher.finished[-1]
    assert service.begin_calls == []


async def test_handler_rejects_long_question(plugin, monkeypatch) -> None:
    service = FakeService()
    event = make_event("/query " + "问" * 301)
    matcher = await call_handler(plugin, monkeypatch, event, service)

    assert matcher.sent == []
    assert "太长" in matcher.finished[-1]
    assert service.begin_calls == []


async def test_handler_unavailable(plugin, monkeypatch) -> None:
    service = FakeService(available=False)
    matcher = await call_handler(
        plugin, monkeypatch, make_event("/query 测试问题"), service
    )

    assert matcher.sent == []
    assert "还没准备好" in matcher.finished[-1]
    assert service.begin_calls == []


async def test_handler_busy(plugin, monkeypatch) -> None:
    service = FakeService(admission=QueryAdmission(False, "busy"))
    matcher = await call_handler(
        plugin, monkeypatch, make_event("/query 测试问题"), service
    )

    assert matcher.sent == []
    assert "别的查询" in matcher.finished[-1]
    assert service.begin_calls == [20000]


async def test_handler_plan_failure_releases(plugin, monkeypatch) -> None:
    service = FakeService(plan_error=RuntimeError("boom"))
    matcher = await call_handler(
        plugin, monkeypatch, make_event("/query 测试问题"), service
    )

    assert matcher.sent == []
    assert "没开始成功" in matcher.finished[-1]
    assert service.released is True


async def test_handler_ack_send_failure_releases(plugin, monkeypatch) -> None:
    service = FakeService()
    matcher = await call_handler(
        plugin,
        monkeypatch,
        make_event("/query 测试问题"),
        service,
        fail_send=True,
    )

    assert matcher.sent == []
    assert "没开始成功" in matcher.finished[-1]
    assert service.released is True
