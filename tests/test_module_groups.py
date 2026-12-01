"""功能模块群白名单：回退规则与模块汇总。"""

from __future__ import annotations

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
    }
