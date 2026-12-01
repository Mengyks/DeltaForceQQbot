"""`/query` 联网搜索的数据模型。"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class QuerySource:
    title: str
    url: str
    site: str = ""


@dataclass(frozen=True)
class QueryParagraph:
    text: str
    bullet: bool = False


@dataclass(frozen=True)
class QueryAnswer:
    title: str
    summary: str
    paragraphs: tuple[QueryParagraph, ...]
    sources: tuple[QuerySource, ...] = ()
    question: str = ""
    image_url: str | None = None
    image_caption: str = ""
    model: str = ""
    prompt_tokens: int = 0
    completion_tokens: int = 0

    def plain_text(self) -> str:
        """图片渲染失败或发送失败时的文字兜底。"""
        lines = [f"【{self.title}】", self.summary, ""]
        for paragraph in self.paragraphs:
            lines.append(("· " if paragraph.bullet else "") + paragraph.text)
        if self.sources:
            lines += ["", "来源："]
            for index, source in enumerate(self.sources, start=1):
                suffix = f"（{source.site}）" if source.site else ""
                lines.append(f"{index}. {source.title}{suffix}")
        return "\n".join(line for line in lines if line is not None).strip()
