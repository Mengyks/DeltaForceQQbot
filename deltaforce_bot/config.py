"""运行配置：全部通过环境变量 / .env 注入，敏感项不入库。"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # 数据源（三角洲数据帝开放平台）
    orzice_token: str = ""
    orzice_base_url: str = "https://orzice.com/workApi"
    orzice_timeout: float = 15.0
    orzice_daily_quota: int = 2000

    # 缓存时长（秒）：卡战备方案默认缓存 4 小时
    # 依据：平台按请求次数计费，而已确认战备价格在 4 小时内变化不大
    cache_ttl_tier: int = 14400
    # DIY 自定义凑战备（成本 10 次/请求）
    cache_ttl_diy: int = 3600

    # 功能开关
    custom_enabled: bool = False  # 凑战备（DIY）成本高，默认关闭

    # 限流（每分钟次数）
    rate_limit_user: int = 2
    rate_limit_group: int = 10
    debug_groups: str = ""

    # 功能模块群白名单（按模块对群开放；为空时的回退见各 property）
    # 工具模块：卡战备、每日密码、制造利润；为空沿用 CHAT_GROUPS
    utility_groups: str = ""
    # 娱乐模块：猪猪表情包、猪结婚、直播订阅；为空=关闭
    fun_groups: str = ""
    # 天尊模块：每日天尊挑战；为空沿用 FUN_GROUPS
    challenge_groups: str = ""

    # 大模型模块（LLM）：总开关 + 聊天/搜索两个子模块
    # 总开关关闭时，聊天与搜索都不可用；子模块还各自受白名单限制。
    llm_enabled: bool = False
    query_enabled: bool = False  # 搜索子模块（/query）
    query_groups: str = ""  # 搜索模块群白名单；为空=关闭
    query_timeout: float = 180.0  # 单次联网搜索+总结的总超时（秒）
    query_plan_timeout: float = 12.0  # 确认消息前的“计划”小调用超时
    query_plan_max_tokens: int = 120  # 计划小调用的输出上限
    query_max_answer_tokens: int = 2000  # 搜索总结的输出上限
    query_max_question_chars: int = 300  # 用户问题长度上限
    query_user_limit: int = 2  # 每个用户每小时最多查询次数
    query_user_window: int = 3600  # 用户额度窗口（秒）
    query_daily_limit: int = 40  # 全机器人每日查询上限
    query_image_max_kb: int = 350  # 卡片压缩目标
    query_max_sources: int = 5  # 卡片上最多展示几个来源
    query_background_dir: Path = (
        PROJECT_ROOT / "assets" / "items" / "backgrounds" / "query背景图集"
    )

    # 群聊机器人（v2）：大模型模块下的聊天子模块
    chat_enabled: bool = False
    chat_groups: str = ""  # 群聊模块；同时作为工具模块的回退；为空=关闭
    chat_aliases: str = ""  # 群里叫它的名字，逗号分隔
    chat_ignore_qq: str = ""  # 需要忽略的其他机器人/账号 QQ
    chat_db_path: Path = PROJECT_ROOT / "data" / "chat.sqlite3"
    chat_persona_file: Path = PROJECT_ROOT / "config" / "persona.md"
    chat_max_context_chars: int = 6000
    chat_max_input_chars: int = 2000
    chat_history_ttl_days: int = 7
    chat_followup_window: int = 180  # 秒；机器人回复后开启的跟进窗口
    chat_followup_max_replies: int = 3  # 窗口内最多再回几次（不含开窗那次）
    chat_cooldown: int = 20  # 秒；窗口内两次回复的最小间隔
    chat_ambient_enabled: bool = False  # 没有 @/窗口时，是否也主动参与群聊
    chat_ambient_cooldown: int = 30  # 秒；两次主动参与之间的最小间隔
    chat_ambient_min_chars: int = 2  # 主动参与时忽略更短的消息（"6"/"嗯"）
    chat_rate_user: int = 3  # 次/分钟
    chat_rate_group: int = 20  # 次/分钟
    chat_daily_token_budget: int = 200_000
    chat_vision_enabled: bool = True
    chat_image_max_bytes: int = 8 * 1024 * 1024
    chat_max_images_per_message: int = 4
    chat_reply_chunk_chars: int = 1500
    chat_max_reply_chunks: int = 3
    chat_concurrency: int = 3

    # 本地表情包（LLM 通过工具调用选择分类，服务随机挑一张）
    chat_meme_enabled: bool = True
    chat_meme_dir: Path = PROJECT_ROOT / "assets" / "memes"
    chat_meme_cooldown: int = 30  # 秒；同一群两次发图的最小间隔
    chat_meme_max_per_10min: int = 5
    chat_meme_max_bytes: int = 8 * 1024 * 1024
    chat_meme_recent_exclude: int = 8  # 避开最近发过的 N 张

    # 猪猪表情包（独立功能，不依赖聊天）：群友发「猪 / zhu / pig / 🐖 / 🐷」时随机回一张
    pig_meme_enabled: bool = True
    pig_meme_dir: Path = PROJECT_ROOT / "assets" / "memes" / "pig"
    pig_meme_cooldown: int = 5  # 秒；同一个群两次触发的冷却（按群隔离）
    pig_meme_max_bytes: int = 8 * 1024 * 1024
    pig_meme_recent_exclude: int = 8  # 避开最近发过的 N 张；0 表示不限制

    # 猪结婚（/waifu、/每天日尊挑战）：每天每群形成互不重叠的配对
    waifu_enabled: bool = True
    waifu_db_path: Path = PROJECT_ROOT / "data" / "waifu.sqlite3"
    waifu_template: Path = PROJECT_ROOT / "assets" / "memes" / "waifu" / "猪结婚.jpg"
    waifu_keep_days: int = 2  # 只保留今天和昨天，避免图片 BLOB 越积越多
    waifu_avatar_timeout: float = 10.0
    waifu_avatar_max_bytes: int = 5 * 1024 * 1024
    waifu_max_attempts: int = 3  # 头像失败时最多尝试几个候选

    # 固定配对（硬绑定，不支持指令增删）：A:B, C:D；启动时补写到 waifu_fixed_pairs
    waifu_fixed_pairs: str = "1402798763:729051373"

    # 猪结婚活跃度：被动记录群消息条数，按天聚合；不保存消息内容
    waifu_activity_enabled: bool = True
    waifu_activity_db_path: Path = PROJECT_ROOT / "data" / "waifu_activity.sqlite3"
    waifu_activity_base_weight: int = 1  # 沉默成员保底权重
    waifu_activity_keep_days: int = 30  # 计数保留天数

    # 每日天尊挑战（/每日天尊挑战）：随机怪物 + 武器 + 发送者头像 → HTML 截图
    daily_challenge_enabled: bool = True
    daily_challenge_db_path: Path = PROJECT_ROOT / "data" / "daily_challenge.sqlite3"
    daily_challenge_monster_dir: Path = PROJECT_ROOT / "assets" / "monsters"
    daily_challenge_weapon_dir: Path = PROJECT_ROOT / "assets" / "weapons"
    daily_challenge_background: Path = (
        PROJECT_ROOT / "assets" / "monster_background" / "MonsterBackground.jpeg"
    )
    daily_challenge_keep_days: int = 2
    daily_challenge_image_max_kb: int = 350
    daily_challenge_avatar_timeout: float = 10.0
    daily_challenge_avatar_max_bytes: int = 5 * 1024 * 1024

    # 每日密码（v3）：免费数据源，同一天只取一次，独立 SQLite 缓存
    daily_password_enabled: bool = False
    daily_password_db_path: Path = PROJECT_ROOT / "data" / "daily_password.sqlite3"
    daily_password_groups: str = ""  # 定时推送群；为空时沿用 CHAT_GROUPS
    daily_password_push_enabled: bool = True
    daily_password_refresh_time: str = "00:15"  # 北京时间；预热当天缓存，供手动查询/11 点推送
    daily_password_push_time: str = "11:00"  # 北京时间；固定推送时间
    daily_password_push_window_minutes: int = 60  # 错过推送时间后的补推窗口
    daily_password_query_cooldown: int = 300  # 秒；同一群两次手动查询的最小间隔
    daily_password_sources: str = "4399,eleven"  # 按顺序尝试：4399 → eleven
    daily_password_timeout: float = 15.0
    daily_password_tz_offset: int = 8  # 服务器通常是 UTC，按 UTC+8 计算“今天”、0:15 和 11:00
    daily_password_history_days: int = 7  # 本地快照/推送记录保留天数

    # 直播订阅（v4，B站）：按群订阅，开播时只推送到订阅了该 UID 的群
    live_enabled: bool = False
    live_db_path: Path = PROJECT_ROOT / "data" / "live.sqlite3"
    live_poll_interval: int = 180  # 秒；批量查询所有订阅
    live_timeout: float = 15.0
    live_max_subscriptions: int = 50
    live_history_days: int = 30  # 开播通知记录保留天数
    live_image_max_kb: int = 350  # 卡片压缩目标；超过后自动降质量
    live_rate_user: int = 5  # 添加/删除/查询，次/分钟
    live_rate_group: int = 20
    live_user_agent: str = ""  # 留空使用内置浏览器 UA（B站会拦截默认 python-httpx UA）

    # 制造台利润（v5）：数据帝 Pro，按需查询，四个台固定 Lv3
    crafting_enabled: bool = False
    crafting_cache_ttl: int = 43200  # 12 小时；四个台各一次请求，缓存期内不再扣资源
    crafting_image_max_kb: int = 350  # 卡片压缩目标；超过自动降质量

    # LLM（OpenAI 兼容接口）
    llm_base_url: str = "https://api.deepseek.com/v1"
    llm_api_key: str = ""
    llm_model: str = "deepseek-flash"
    llm_timeout: float = 60.0
    llm_max_output_tokens: int = 800
    llm_temperature: float = 0.8
    llm_summary_max_tokens: int = 500

    # 掉线监控与告警（见 watchdog.py）
    alert_qq: str = ""  # 接收掉线/恢复通知的管理员 QQ，英文逗号分隔
    alert_webhook_url: str = ""  # 可选：外部告警地址（Server酱/飞书/钉钉/通用 JSON）
    alert_webhook_format: str = "json"  # json | serverchan | feishu | dingtalk
    alert_min_downtime: int = 60  # 离线不超过这个秒数不通知（避免网络抖动误报）

    # 展示
    alternatives_default: int = 3  # 除了最省方案，另外列出几条「配装思路」

    # 卡战备入口配置（地图 + 难度 → 接口档位）
    gates_config: Path = PROJECT_ROOT / "config" / "gates.json"

    # 图片卡片渲染
    render_enabled: bool = True  # 渲染失败会自动降级回文字版
    assets_dir: Path = PROJECT_ROOT / "assets" / "items"
    render_timeout: float = 6.0
    # 容器内用 apt 安装的系统 Chromium；本地 Windows 留空会自动尝试 Edge/Chrome
    render_chromium_path: str = ""
    image_cache_ttl: int = 14400  # 图片缓存 4 小时（发送成功后才写入）

    @property
    def debug_group_set(self) -> set[int]:
        ids: set[int] = set()
        for part in self.debug_groups.replace("，", ",").split(","):
            part = part.strip()
            if part.isdigit():
                ids.add(int(part))
        return ids

    @property
    def fun_group_set(self) -> set[int]:
        """娱乐模块：猪猪表情包、猪结婚、直播订阅；为空时全部关闭。"""
        return self._parse_ints(self.fun_groups)

    @property
    def challenge_group_set(self) -> set[int]:
        """天尊模块；为空时沿用 FUN_GROUPS，保持旧配置兼容。"""
        return self._parse_ints(self.challenge_groups) or self.fun_group_set

    @staticmethod
    def _parse_ints(value: str) -> set[int]:
        ids: set[int] = set()
        for part in (value or "").replace("，", ",").split(","):
            part = part.strip()
            if part.isdigit():
                ids.add(int(part))
        return ids

    @property
    def chat_group_set(self) -> set[int]:
        return self._parse_ints(self.chat_groups)

    @property
    def query_group_set(self) -> set[int]:
        """搜索子模块（/query）：总开关或子开关关闭时为空。"""
        if not (self.llm_enabled and self.query_enabled):
            return set()
        return self._parse_ints(self.query_groups)

    @property
    def utility_group_set(self) -> set[int]:
        """工具模块：卡战备、每日密码、制造利润；为空时沿用 CHAT_GROUPS。"""
        return self._parse_ints(self.utility_groups) or self.chat_group_set

    @property
    def module_group_sets(self) -> dict[str, set[int]]:
        """按模块汇总群白名单，供启动日志/管理工具使用。"""
        return {
            "utility": self.utility_group_set,
            "fun": self.fun_group_set,
            "challenge": self.challenge_group_set,
            "chat": self.chat_group_set,
            "query": self.query_group_set,
        }

    @property
    def chat_alias_list(self) -> list[str]:
        aliases: list[str] = []
        for part in (self.chat_aliases or "").replace("，", ",").split(","):
            alias = part.strip()
            if alias and alias not in aliases:
                aliases.append(alias)
        return aliases

    @property
    def chat_ignore_qq_set(self) -> set[str]:
        return {
            part.strip()
            for part in (self.chat_ignore_qq or "").replace("，", ",").split(",")
            if part.strip()
        }

    @property
    def waifu_fixed_pair_list(self) -> list[tuple[int, int]]:
        """解析 WAIFU_FIXED_PAIRS：A:B,C:D；只接受正整数，忽略自配对。"""
        pairs: list[tuple[int, int]] = []
        seen: set[tuple[int, int]] = set()
        for part in (self.waifu_fixed_pairs or "").replace("，", ",").split(","):
            token = part.strip()
            if not token:
                continue
            separator = ":" if ":" in token else ("-" if "-" in token else None)
            if separator is None:
                continue
            left, right = token.split(separator, 1)
            left, right = left.strip(), right.strip()
            if not (left.isdigit() and right.isdigit()):
                continue
            user_a, user_b = int(left), int(right)
            if user_a <= 0 or user_b <= 0 or user_a == user_b:
                continue
            key = (min(user_a, user_b), max(user_a, user_b))
            if key in seen:
                continue
            seen.add(key)
            pairs.append((user_a, user_b))
        return pairs

    @property
    def chat_ready(self) -> bool:
        return bool(
            self.llm_enabled
            and self.chat_enabled
            and self.chat_group_set
            and self.llm_api_key
            and self.llm_base_url
            and self.llm_model
        )

    @property
    def query_ready(self) -> bool:
        """搜索子模块是否具备运行条件（功能实现后由服务/插件使用）。"""
        return bool(
            self.llm_enabled
            and self.query_enabled
            and self.query_group_set
            and self.llm_api_key
            and self.llm_base_url
            and self.llm_model
        )

    @property
    def daily_password_group_set(self) -> set[int]:
        """定时推送目标群；未单独配置时沿用工具模块群（再回退 CHAT_GROUPS）。"""
        return self._parse_ints(self.daily_password_groups) or self.utility_group_set

    @property
    def daily_password_source_list(self) -> list[str]:
        sources: list[str] = []
        for part in (self.daily_password_sources or "").replace("，", ",").split(","):
            name = part.strip().lower()
            if name and name not in sources:
                sources.append(name)
        return sources


@lru_cache
def get_settings() -> Settings:
    return Settings()
