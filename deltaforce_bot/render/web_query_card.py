"""`/query` 卡片：上下文装配 + JPEG 质量阶梯压缩。"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from deltaforce_bot.models.web_query import QueryAnswer
from deltaforce_bot.render.renderer import CardRenderer, RenderError

logger = logging.getLogger(__name__)

TEMPLATE_NAME = "web_query.html.j2"
CARD_VIEWPORT_WIDTH = 1000
CARD_WIDTH = 1000
CARD_HEIGHT = 1300
DEFAULT_TARGET_BYTES = 350 * 1024
DEFAULT_HARD_LIMIT_BYTES = 700 * 1024
QUALITY_LADDER = (88, 82, 76, 70)
CARD_FOOTER = "AI 生成内容仅供参考 · 请核实来源"


@dataclass(frozen=True)
class WebQueryCardParagraph:
    text: str
    bullet: bool


@dataclass(frozen=True)
class WebQueryCardSource:
    title: str
    site: str


@dataclass(frozen=True)
class WebQueryCardContext:
    title: str
    summary: str
    paragraphs: list[WebQueryCardParagraph]
    sources: list[WebQueryCardSource]
    background_url: str | None
    generated_at: str
    footer: str
    image_url: str | None = None
    image_caption: str = ""


def build_web_query_context(
    answer: QueryAnswer,
    *,
    background_url: str | None,
    generated_at: str,
) -> WebQueryCardContext:
    return WebQueryCardContext(
        title=answer.title,
        summary=answer.summary,
        paragraphs=[
            WebQueryCardParagraph(text=paragraph.text, bullet=paragraph.bullet)
            for paragraph in answer.paragraphs
        ],
        sources=[
            WebQueryCardSource(title=source.title, site=source.site)
            for source in answer.sources
        ],
        background_url=background_url,
        generated_at=generated_at,
        footer=CARD_FOOTER,
        image_url=answer.image_url,
        image_caption=answer.image_caption,
    )


async def render_web_query_card(
    renderer: CardRenderer | None,
    context: WebQueryCardContext,
    *,
    target_bytes: int = DEFAULT_TARGET_BYTES,
    hard_limit_bytes: int = DEFAULT_HARD_LIMIT_BYTES,
) -> bytes | None:
    if renderer is None:
        return None

    best: bytes | None = None
    best_quality = 0
    for quality in QUALITY_LADDER:
        try:
            image = await renderer.render_template(
                context,
                template_name=TEMPLATE_NAME,
                screenshot_type="jpeg",
                quality=quality,
                viewport_width=CARD_VIEWPORT_WIDTH,
            )
        except RenderError as exc:
            logger.warning("query 卡片渲染失败（质量 %s）：%s", quality, exc)
            break
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "query 卡片渲染异常（质量 %s）：%s: %s",
                quality,
                exc.__class__.__name__,
                exc,
            )
            break

        if best is None or len(image) < len(best):
            best = image
            best_quality = quality
        if len(image) <= target_bytes:
            logger.info(
                "query 卡片渲染完成：%s KB（JPEG 质量 %s）",
                len(image) // 1024,
                quality,
            )
            return image

    if best is None:
        logger.warning("query 卡片渲染失败，改用文字")
        return None
    if len(best) <= hard_limit_bytes:
        logger.info(
            "query 卡片压缩到 %s KB（JPEG 质量 %s，未达目标但低于硬上限）",
            len(best) // 1024,
            best_quality,
        )
        return best
    logger.warning(
        "query 卡片压缩后仍然过大（>%s KB），改用文字",
        hard_limit_bytes // 1024,
    )
    return None
