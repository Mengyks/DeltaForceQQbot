"""功能模块群白名单：回退规则与模块汇总。"""

from __future__ import annotations

from deltaforce_bot.config import Settings
from tests.support import make_settings


def test_utility_groups_fallback_to_chat() -> None:
    settings = make_settings(chat_groups="100,200", utility_groups="")
    assert settings.chat_group_set == {100, 200}
    assert settings.utility_group_set == {100, 200}

    explicit = make_settings(chat_groups="100", utility_groups="300，400")
    assert explicit.chat_group_set == {100}
    assert explicit.utility_group_set == {300, 400}


def test_challenge_groups_fallback_to_fun() -> None:
    settings = make_settings(fun_groups="100,200", challenge_groups="")
    assert settings.fun_group_set == {100, 200}
    assert settings.challenge_group_set == {100, 200}

    explicit = make_settings(fun_groups="100", challenge_groups="300")
    assert explicit.fun_group_set == {100}
    assert explicit.challenge_group_set == {300}


def test_daily_password_follows_utility_then_chat() -> None:
    settings = make_settings(chat_groups="100", utility_groups="200")
    assert settings.daily_password_group_set == {200}

    fallback = make_settings(chat_groups="100", utility_groups="")
    assert fallback.daily_password_group_set == {100}

    explicit = make_settings(
        chat_groups="100",
        utility_groups="200",
        daily_password_groups="300,400",
    )
    assert explicit.daily_password_group_set == {300, 400}


def test_module_group_sets_summary() -> None:
    settings = make_settings(
        chat_groups="100",
        utility_groups="100,200",
        fun_groups="200",
        challenge_groups="300",
    )
    assert settings.module_group_sets == {
        "utility": {100, 200},
        "fun": {200},
        "challenge": {300},
        "chat": {100},
        "query": set(),
    }


def test_llm_master_defaults_to_disabled() -> None:
    settings = Settings(_env_file=None)
    assert settings.llm_enabled is False
    assert settings.chat_ready is False
    assert settings.query_ready is False


def test_query_module_requires_llm_master_and_sub_switch() -> None:
    enabled = make_settings(
        llm_enabled=True,
        query_enabled=True,
        query_groups="100，200",
        llm_api_key="test-key",
        llm_base_url="https://llm.test/v1",
        llm_model="test-model",
    )
    assert enabled.query_group_set == {100, 200}
    assert enabled.query_ready is True

    master_off = make_settings(
        llm_enabled=False,
        query_enabled=True,
        query_groups="100",
    )
    assert master_off.query_group_set == set()
    assert master_off.query_ready is False

    sub_off = make_settings(
        llm_enabled=True,
        query_enabled=False,
        query_groups="100",
    )
    assert sub_off.query_group_set == set()

    no_groups = make_settings(
        llm_enabled=True,
        query_enabled=True,
        query_groups="",
    )
    assert no_groups.query_group_set == set()
    assert no_groups.query_ready is False


def test_chat_ready_requires_llm_master() -> None:
    base = {
        "chat_enabled": True,
        "chat_groups": "100",
        "llm_api_key": "test-key",
        "llm_base_url": "https://llm.test/v1",
        "llm_model": "test-model",
    }
    assert make_settings(llm_enabled=True, **base).chat_ready is True
    assert make_settings(llm_enabled=False, **base).chat_ready is False
    no_groups = dict(base)
    no_groups["chat_groups"] = ""
    assert make_settings(llm_enabled=True, **no_groups).chat_ready is False
