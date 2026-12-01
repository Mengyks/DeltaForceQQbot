"""`/query` 卡片：背景处理、字体/缩进、模板字段与压缩阶梯。"""

from __future__ import annotations

from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape
from PIL import Image

from deltaforce_bot.adapters.query_background import QueryBackgroundProvider
from deltaforce_bot.models.web_query import QueryAnswer, QueryParagraph, QuerySource
from deltaforce_bot.render.renderer import TEMPLATE_DIR, RenderError
from deltaforce_bot.render.web_query_card import (
    build_web_query_context,
    render_web_query_card,
)


def make_answer(*, image_url: str | None = None, image_caption: str = "") -> QueryAnswer:
    return QueryAnswer(
        title="测试标题",
        summary="这是一段测试摘要。",
        paragraphs=(
            QueryParagraph("第一段正文，应该缩进两格。"),
            QueryParagraph("要点一", True),
            QueryParagraph("要点二", True),
        ),
        sources=(
            QuerySource("示例来源 A", "https://example.com/a", "example.com"),
            QuerySource("示例来源 B", "https://news.example.com/b", "news.example.com"),
        ),
        question="测试问题",
        image_url=image_url,
        image_caption=image_caption,
    )


def make_context(*, with_background: bool = True, **answer_kwargs):
    return build_web_query_context(
        make_answer(**answer_kwargs),
        background_url="file:///tmp/query-bg.jpg" if with_background else None,
        generated_at="2026-12-01 12:30",
    )


def test_background_is_darkened_and_cached(tmp_path: Path) -> None:
    source_dir = tmp_path / "背景"
    source_dir.mkdir()
    Image.new("RGB", (200, 300), (255, 255, 255)).save(source_dir / "亮图.png")
    cache_dir = tmp_path / "cache"
    provider = QueryBackgroundProvider(
        source_dir,
        width=100,
        height=150,
        cache_dir=cache_dir,
        picker=lambda images: images[0],
    )

    assert provider.available is True
    assert provider.count == 1

    first = provider.pick()
    assert first is not None and first.exists()
    with Image.open(first) as processed:
        assert processed.size == (100, 150)
        gray = list(processed.convert("L").getdata())
        assert sum(gray) / len(gray) < 160  # 原图纯白，处理后必须明显变暗

    second = provider.pick()
    assert second == first
    assert len(list(cache_dir.glob("*.jpg"))) == 1


def test_background_missing_directory_falls_back(tmp_path: Path) -> None:
    provider = QueryBackgroundProvider(tmp_path / "不存在")
    assert provider.available is False
    assert provider.pick() is None


def test_context_and_template_use_songti_and_indentation() -> None:
    context = make_context()
    env = Environment(
        loader=FileSystemLoader(str(TEMPLATE_DIR)),
        autoescape=select_autoescape(["html", "j2"]),
    )
    html = env.get_template("web_query.html.j2").render(**context.__dict__)

    assert context.title == "测试标题"
    assert context.sources[0].site == "example.com"
    assert "AI SEARCH" in html
    assert "测试标题" in html
    assert "这是一段测试摘要。" in html
    assert "text-indent: 2em" in html
    assert "position: relative" in html
    assert "SimSun" in html
    assert "Liberation Sans" in html
    assert "AR PL UMing CN" in html
    assert "参考来源" in html
    assert "example.com" in html
    assert "background-image" in html
    assert "body-text p.bullet" in html


def test_template_without_background_uses_gradient() -> None:
    context = make_context(with_background=False)
    env = Environment(
        loader=FileSystemLoader(str(TEMPLATE_DIR)),
        autoescape=select_autoescape(["html", "j2"]),
    )
    html = env.get_template("web_query.html.j2").render(**context.__dict__)
    assert "no-image" in html
    assert "background-image" not in html


def test_template_supports_optional_image() -> None:
    context = make_context(image_url="file:///tmp/chart.png", image_caption="示意图")
    env = Environment(
        loader=FileSystemLoader(str(TEMPLATE_DIR)),
        autoescape=select_autoescape(["html", "j2"]),
    )
    html = env.get_template("web_query.html.j2").render(**context.__dict__)
    assert "<figure" in html
    assert "file:///tmp/chart.png" in html
    assert "示意图" in html


class StubRenderer:
    def __init__(self, sizes: dict[int, int], *, error: Exception | None = None) -> None:
        self.sizes = sizes
        self.error = error
        self.calls: list[dict] = []

    async def render_template(self, context, **kwargs):
        self.calls.append(kwargs)
        if self.error is not None:
            raise self.error
        quality = int(kwargs.get("quality") or 0)
        return b"x" * self.sizes.get(quality, 0)


async def test_render_quality_ladder() -> None:
    context = make_context()
    renderer = StubRenderer({88: 900, 82: 500, 76: 200})

    image = await render_web_query_card(
        renderer, context, target_bytes=300, hard_limit_bytes=1000
    )

    assert image is not None and len(image) == 200
    assert [call["quality"] for call in renderer.calls] == [88, 82, 76]
    assert all(call["screenshot_type"] == "jpeg" for call in renderer.calls)
    assert all(call["viewport_width"] == 1000 for call in renderer.calls)


async def test_render_large_or_failed() -> None:
    context = make_context()
    too_large = StubRenderer({quality: 2000 for quality in (88, 82, 76, 70)})
    assert (
        await render_web_query_card(
            too_large, context, target_bytes=100, hard_limit_bytes=1000
        )
        is None
    )

    failing = StubRenderer({}, error=RenderError("boom"))
    assert await render_web_query_card(failing, context) is None
    assert await render_web_query_card(None, context) is None
