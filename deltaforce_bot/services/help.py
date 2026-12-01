"""帮助页的静态内容与纯文本兜底。

按功能模块分组：工具 / 娱乐 / 天尊 / 大模型（聊天 + 搜索）。
卡片和文字兜底共用同一份说明；新增功能时只改这个文件即可。
"""

from __future__ import annotations

from dataclasses import dataclass, field

HELP_TITLE = "五点老师 · 帮助命令"
HELP_SUBTITLE = "按模块查看指令，或直接 @五点 聊天"
HELP_FOOTER = "各模块按群白名单开放 ｜ 发送 /帮助 随时查看 ｜ 数据仅供参考"


@dataclass(frozen=True)
class HelpCommandSpec:
    command: str
    example: str = ""


@dataclass(frozen=True)
class HelpModule:
    key: str
    title: str
    accent: str
    note: str = ""


@dataclass(frozen=True)
class HelpSection:
    module: str
    title: str
    badge: str
    commands: tuple[HelpCommandSpec, ...] = field(default_factory=tuple)
    note: str = ""


HELP_MODULES: tuple[HelpModule, ...] = (
    HelpModule("utility", "工具模块", "#e0453a", "数据查询与方案计算"),
    HelpModule("fun", "娱乐模块", "#d977a8", "表情包与每日玩法"),
    HelpModule("challenge", "天尊模块", "#2f8f9d", "每日挑战"),
    HelpModule("llm", "大模型模块", "#5b7cfa", "聊天与联网搜索"),
)

HELP_SECTIONS: tuple[HelpSection, ...] = (
    # 工具模块
    HelpSection(
        module="utility",
        title="卡战备",
        badge="数据",
        commands=(
            HelpCommandSpec(
                "/卡战备 <地图> <难度> [兑换]",
                "/卡战备 巴克什 绝密",
            ),
        ),
        note="「兑换」可选，包含军需处兑换方案",
    ),
    HelpSection(
        module="utility",
        title="每日密码",
        badge="每日",
        commands=(
            HelpCommandSpec("/每日密码", "/每日密码"),
        ),
        note="每天 11:00 自动推送，群友可随时查询",
    ),
    HelpSection(
        module="utility",
        title="制造利润",
        badge="制造",
        commands=(
            HelpCommandSpec("/制造利润", "/制造利润"),
        ),
        note="四个制造台 Lv3；结果缓存 12 小时",
    ),
    # 娱乐模块
    HelpSection(
        module="fun",
        title="猪猪表情包",
        badge="娱乐",
        commands=(
            HelpCommandSpec("发「猪 / zhu / pig / 🐖 / 🐷」", "猪"),
        ),
        note="精确触发，随机回一张本地猪图",
    ),
    HelpSection(
        module="fun",
        title="猪结婚",
        badge="娱乐",
        commands=(
            HelpCommandSpec("/waifu", "/waifu"),
        ),
        note="每天每群配对一次，重复发送结果不变",
    ),
    HelpSection(
        module="fun",
        title="直播订阅",
        badge="B站",
        commands=(
            HelpCommandSpec("/直播订阅 添加 <B站UID>", "/直播订阅 添加 672328094"),
            HelpCommandSpec("/直播订阅 列表"),
            HelpCommandSpec("/直播订阅 查询 <B站UID>"),
            HelpCommandSpec("/直播订阅 删除 <B站UID>"),
        ),
        note="仅群主/群管理员/SUPERUSERS 可增删；订阅只在本群生效；仅支持 B 站",
    ),
    # 天尊模块
    HelpSection(
        module="challenge",
        title="每日天尊挑战",
        badge="挑战",
        commands=(
            HelpCommandSpec("/每日天尊挑战", "/每日天尊挑战"),
        ),
        note="随机怪物 + 武器，同一人当天结果不变",
    ),
    # 大模型模块
    HelpSection(
        module="llm",
        title="群聊",
        badge="聊天",
        commands=(
            HelpCommandSpec("@五点 / 引用机器人消息", "@五点 今天绝航亏麻了"),
        ),
        note="群里直接聊天即可，回复会拆成短句",
    ),
    HelpSection(
        module="llm",
        title="管理员",
        badge="权限",
        commands=(
            HelpCommandSpec("@五点 上下文清理 提取摘要"),
            HelpCommandSpec("@五点 上下文清理 直接清理"),
        ),
        note="仅 SUPERUSERS 可用",
    ),
    HelpSection(
        module="llm",
        title="AI 搜索",
        badge="搜索",
        commands=(
            HelpCommandSpec("/query <问题>", "/query 三角洲新赛季有什么改动"),
        ),
        note="联网搜索后汇总成卡片；每人每小时最多 2 次，全机器人每日 40 次",
    ),
)


def sections_for_module(module_key: str) -> tuple[HelpSection, ...]:
    """按模块取功能区块，保持 HELP_SECTIONS 中的顺序。"""
    return tuple(section for section in HELP_SECTIONS if section.module == module_key)


def format_help_text() -> str:
    """渲染失败时的文字版帮助，和卡片内容保持一致。"""
    lines = [f"【{HELP_TITLE}】", HELP_SUBTITLE, ""]
    for module in HELP_MODULES:
        lines.append(f"【{module.title}】{module.note}")
        for section in sections_for_module(module.key):
            lines.append(f"  【{section.title}】")
            for command in section.commands:
                lines.append(f"    {command.command}")
                if command.example:
                    lines.append(f"      示例：{command.example}")
            if section.note:
                lines.append(f"      提示：{section.note}")
        lines.append("")
    lines.append(HELP_FOOTER)
    return "\n".join(lines)
