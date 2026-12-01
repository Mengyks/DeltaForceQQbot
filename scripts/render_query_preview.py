"""本地预览 `/query` 卡片（随机背景，不请求任何接口）。

    python scripts/render_query_preview.py
    python scripts/render_query_preview.py --background 夏日晴空
"""

from __future__ import annotations

import argparse
import asyncio
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from deltaforce_bot.config import get_settings  # noqa: E402
from deltaforce_bot.models.web_query import (  # noqa: E402
    QueryAnswer,
    QueryParagraph,
    QuerySource,
)
from deltaforce_bot.adapters.query_background import QueryBackgroundProvider  # noqa: E402
from deltaforce_bot.render.assets import file_url  # noqa: E402
from deltaforce_bot.render.renderer import CardRenderer  # noqa: E402
from deltaforce_bot.render.web_query_card import (  # noqa: E402
    build_web_query_context,
    render_web_query_card,
)

SAMPLE = QueryAnswer(
    title="新赛季改动集中在撤离收益与枪械平衡",
    summary="官方公告确认新赛季调整了撤离点收益、部分枪械后坐力与护甲耐久；社区实测与公告基本一致，但具体数值仍可能随热更新变化。",
    paragraphs=(
        QueryParagraph(
            "根据官方版本说明，新赛季对撤离收益做了重新分配：高价值撤离点的保底收益提高，"
            "但连续撤离的额外奖励被下调，目的是鼓励玩家尝试不同路线。公告没有给出完整的数值表，"
            "只说明会在赛季中期根据数据继续微调。"
        ),
        QueryParagraph(
            "枪械方面，突击步枪的整体后坐力有小幅下降，精确射手步枪的移动射击惩罚则被提高。"
            "社区实测视频显示，M4A1 与 AK-12 的垂直后坐力变化最明显，而狙击枪的手感变化不大。"
        ),
        QueryParagraph("玩家需要重点关注的三点：", False),
        QueryParagraph("撤离收益改为按路线分段计算，不再简单叠加。", True),
        QueryParagraph("护甲耐久修复费用上调，四级甲的使用成本明显增加。", True),
        QueryParagraph("新地图的物资密度高于旧图，但撤离点更集中，前期冲突会更频繁。", True),
        QueryParagraph(
            "以上信息来自官方公告与社区实测；热更新可能随时调整数值，进游戏前建议再看一眼官方补丁说明。"
        ),
    ),
    sources=(
        QuerySource("新赛季版本说明 - 官方公告", "https://example.com/patch", "example.com"),
        QuerySource("撤离收益实测数据", "https://example.com/evac", "example.com"),
        QuerySource("枪械后坐力对比测试", "https://news.example.com/guns", "news.example.com"),
        QuerySource("新地图物资分布", "https://example.com/map", "example.com"),
        QuerySource("社区热更新汇总", "https://bbs.example.com/hotfix", "bbs.example.com"),
    ),
    question="三角洲新赛季有什么改动",
)


async def main(out_dir: Path, output_name: str, background_hint: str) -> None:
    settings = get_settings()
    picker = random.choice
    if background_hint:
        candidates = sorted(settings.query_background_dir.glob(f"*{background_hint}*"))
        if not candidates:
            print(f"× 找不到包含「{background_hint}」的背景图")
            raise SystemExit(1)
        picker = lambda _images: candidates[0]  # noqa: E731

    provider = QueryBackgroundProvider(
        settings.query_background_dir,
        picker=picker,
    )
    print(
        f"背景图集：{settings.query_background_dir}"
        f"（{provider.count} 张，存在：{settings.query_background_dir.exists()}）"
    )
    background = provider.pick()
    print(f"本次背景：{background.name if background else '（渐变兜底）'}")
    context = build_web_query_context(
        SAMPLE,
        background_url=file_url(background),
        generated_at="2026-12-01 12:30",
    )
    renderer = CardRenderer(
        timeout=max(settings.render_timeout, 20.0),
        chromium_path=settings.render_chromium_path,
    )
    out_dir.mkdir(parents=True, exist_ok=True)
    try:
        image = await render_web_query_card(renderer, context)
        if image is None:
            print("× query 卡片渲染失败")
            raise SystemExit(1)
        path = out_dir / output_name
        path.write_bytes(image)
        print(f"√ query 卡片：{len(image) // 1024} KB → {path}")
    finally:
        await renderer.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="query 卡片预览")
    parser.add_argument("--out", type=Path, default=Path("assets/_preview"))
    parser.add_argument("--name", default="query_preview.jpg")
    parser.add_argument("--background", default="", help="按文件名关键字指定背景")
    args = parser.parse_args()
    asyncio.run(main(args.out, args.name, args.background))
