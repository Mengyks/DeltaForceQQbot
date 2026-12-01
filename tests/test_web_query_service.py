"""`/query` 服务层：解析、全局锁、用户/每日额度、计划与搜索调用。"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from deltaforce_bot.adapters.llm import LLMError, LLMResult
from deltaforce_bot.services.web_query import (
    WebQuerySearchError,
    WebQueryService,
    parse_answer,
)
from tests.support import make_settings


class FakeClock:
    def __init__(self, start: float = 1_700_000_000.0) -> None:
        self.value = start

    def monotonic(self) -> float:
        return self.value

    def now(self) -> datetime:
        return datetime.fromtimestamp(self.value, tz=timezone(timedelta(hours=8)))

    def advance(self, seconds: float) -> None:
        self.value += seconds


class FakeClient:
    available = True

    def __init__(
        self,
        *,
        search_result: LLMResult | None = None,
        plan_text: str = "先查官方公告，再核对社区消息。",
        error: Exception | None = None,
    ) -> None:
        self.search_result = search_result
        self.plan_text = plan_text
        self.error = error
        self.calls: list[dict] = []

    async def chat(self, messages: list[dict], **kwargs):
        self.calls.append({"messages": messages, "kwargs": kwargs})
        if self.error is not None:
            raise self.error
        if kwargs.get("tools"):
            return self.search_result or LLMResult("【标题】默认标题\n【摘要】默认摘要", model="test-model")
        return LLMResult(self.plan_text, model="test-model")


def make_query_settings(**overrides):
    base = {
        "llm_enabled": True,
        "query_enabled": True,
        "query_groups": "30000",
        "llm_api_key": "test-key",
        "llm_base_url": "https://llm.test/v1",
        "llm_model": "test-model",
        "query_timeout": 5.0,
        "query_plan_timeout": 1.0,
        "query_plan_max_tokens": 120,
        "query_max_answer_tokens": 2000,
        "query_user_limit": 2,
        "query_user_window": 3600,
        "query_daily_limit": 40,
        "query_max_sources": 5,
    }
    base.update(overrides)
    return make_settings(**base)


def make_service(*, clock: FakeClock | None = None, client: FakeClient | None = None, **overrides):
    clock = clock or FakeClock()
    settings = make_query_settings(**overrides)
    return WebQueryService(
        settings,
        client or FakeClient(),
        now_fn=clock.now,
        monotonic_fn=clock.monotonic,
    )


def test_available_requires_master_and_switch() -> None:
    service = make_service(query_enabled=False)
    assert service.available is False
    admission = service.begin(1)
    assert admission.ok is False
    assert admission.reason == "unavailable"

    master_off = make_service(llm_enabled=False)
    assert master_off.available is False


def test_global_lock_rejects_second_query_until_release() -> None:
    service = make_service()
    first = service.begin(1)
    assert first.ok is True
    assert service.busy is True

    second = service.begin(2)
    assert second.ok is False
    assert second.reason == "busy"

    service.release()
    assert service.busy is False
    third = service.begin(2)
    assert third.ok is True


def test_user_limit_two_per_hour() -> None:
    clock = FakeClock()
    service = make_service(clock=clock)

    assert service.begin(1).ok is True
    service.release()
    assert service.begin(1).ok is True
    service.release()

    limited = service.begin(1)
    assert limited.ok is False
    assert limited.reason == "user_limit"
    assert limited.wait_seconds > 0

    clock.advance(3601)
    assert service.begin(1).ok is True


def test_daily_limit_is_global_and_resets_next_day() -> None:
    clock = FakeClock()
    service = make_service(clock=clock, query_daily_limit=2, query_user_limit=10)

    assert service.begin(1).ok is True
    service.release()
    assert service.begin(2).ok is True
    service.release()

    blocked = service.begin(3)
    assert blocked.ok is False
    assert blocked.reason == "daily_limit"
    assert service.daily_used == 2

    clock.advance(86400)
    assert service.begin(3).ok is True


def test_parse_answer_extracts_sections_and_sources() -> None:
    result = LLMResult(
        text=(
            "【标题】测试标题\n"
            "【摘要】测试摘要，回答核心结论。\n"
            "【正文】\n"
            "第一段正文内容。\n"
            "· 要点一\n"
            "· 要点二\n"
        ),
        model="test-model",
        prompt_tokens=10,
        completion_tokens=5,
        annotations=(
            {
                "type": "url_citation",
                "url_citation": {
                    "url": "https://example.com/a",
                    "title": "示例来源 A",
                },
            },
            {
                "type": "url_citation",
                "url_citation": {
                    "url": "https://example.com/a#section",
                    "title": "重复的 A",
                },
            },
            {
                "type": "url_citation",
                "url_citation": {
                    "url": "https://news.example.com/b",
                    "title": "示例来源 B | News",
                },
            },
        ),
        server_tool_calls=(
            {
                "calls": [
                    {
                        "sources": [
                            {
                                "url": "https://example.com/a",
                                "title": "示例来源 A",
                                "site_name": "Example",
                            },
                            {
                                "url": "https://news.example.com/b",
                                "title": "示例来源 B",
                                "site_name": "News",
                            },
                        ]
                    }
                ]
            },
        ),
    )

    answer = parse_answer(result, "测试问题", max_sources=5)

    assert answer.title == "测试标题"
    assert answer.summary == "测试摘要，回答核心结论。"
    assert [paragraph.text for paragraph in answer.paragraphs] == [
        "第一段正文内容。",
        "要点一",
        "要点二",
    ]
    assert [paragraph.bullet for paragraph in answer.paragraphs] == [False, True, True]
    assert len(answer.sources) == 2
    assert answer.sources[0].site == "Example"
    assert answer.sources[1].site == "News"
    assert answer.sources[1].title == "示例来源 B"
    assert answer.prompt_tokens == 10
    assert answer.completion_tokens == 5
    assert "【测试标题】" in answer.plain_text()
    assert "示例来源 A" in answer.plain_text()


def test_parse_answer_falls_back_without_markers() -> None:
    result = LLMResult(text="- 第一条。\n- 第二条。", model="test-model")
    answer = parse_answer(result, "原始问题", max_sources=5)

    assert answer.title == "原始问题"
    assert answer.summary == "第一条。"
    assert [paragraph.bullet for paragraph in answer.paragraphs] == [True, True]
    assert [paragraph.text for paragraph in answer.paragraphs] == ["第一条。", "第二条。"]


def test_sources_fall_back_to_search_results_when_no_annotations() -> None:
    result = LLMResult(
        text="【标题】标题\n【摘要】摘要\n【正文】正文",
        server_tool_calls=(
            {
                "calls": [
                    {
                        "sources": [
                            {"url": "https://a.example/1", "title": "A1", "site_name": "A"},
                            {"url": "https://b.example/2", "title": "B2", "site_name": "B"},
                            {"url": "https://c.example/3", "title": "C3", "site_name": "C"},
                        ]
                    }
                ]
            },
        ),
    )
    answer = parse_answer(result, "问题", max_sources=2)

    assert [source.title for source in answer.sources] == ["A1", "B2"]
    assert [source.site for source in answer.sources] == ["A", "B"]


async def test_plan_uses_small_call_and_falls_back_on_error() -> None:
    client = FakeClient(plan_text="我先查官方公告，再核对社区消息。")
    service = make_service(client=client)

    plan = await service.plan("测试问题")
    assert "官方公告" in plan
    call = client.calls[0]
    assert call["kwargs"]["max_tokens"] == 120
    assert call["kwargs"]["temperature"] == 0.3
    assert call["kwargs"]["max_attempts"] == 1
    assert call["kwargs"]["allow_reasoning_fallback"] is False
    assert "tools" not in call["kwargs"]

    failing = make_service(client=FakeClient(error=LLMError("boom")))
    fallback = await failing.plan("测试问题")
    assert "我先联网检索" in fallback
    assert "测试问题" in fallback

    long_plan = make_service(client=FakeClient(plan_text="一" * 200))
    shortened = await long_plan.plan("测试问题")
    assert len(shortened) <= 90
    assert shortened.endswith("…")


async def test_answer_uses_web_search_tool_and_parses() -> None:
    result = LLMResult(
        text="【标题】标题\n【摘要】摘要\n【正文】正文内容",
        model="test-model",
        annotations=(
            {
                "type": "url_citation",
                "url_citation": {"url": "https://example.com/a", "title": "来源 A"},
            },
        ),
    )
    client = FakeClient(search_result=result)
    service = make_service(client=client)

    answer = await service.answer("测试问题")

    assert answer.title == "标题"
    assert answer.sources[0].title == "来源 A"
    call = client.calls[0]
    assert call["kwargs"]["tools"] == [{"type": "deepseek_web_search"}]
    assert call["kwargs"]["tool_choice"] is None
    assert call["kwargs"]["max_attempts"] == 1
    assert call["kwargs"]["allow_reasoning_fallback"] is False
    assert "今天日期" in call["messages"][0]["content"]


async def test_answer_wraps_llm_error() -> None:
    service = make_service(client=FakeClient(error=LLMError("boom")))
    with pytest.raises(WebQuerySearchError):
        await service.answer("测试问题")
