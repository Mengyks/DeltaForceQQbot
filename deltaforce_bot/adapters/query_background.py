"""`/query` 卡片背景：从图集随机抽一张，压暗/模糊/加遮罩后缓存。

原型要求：背景图普遍偏亮，必须处理后才能保证文字可读。
处理结果放在 data/query_backgrounds/，按源文件 mtime 缓存；图集增删需要重启。
"""

from __future__ import annotations

import hashlib
import logging
import random
import time
from pathlib import Path
from typing import Callable

from PIL import Image, ImageEnhance, ImageFilter, ImageOps

from deltaforce_bot.config import PROJECT_ROOT
from deltaforce_bot.render.assets import IMAGE_SUFFIXES

logger = logging.getLogger(__name__)

DEFAULT_WIDTH = 1000
DEFAULT_HEIGHT = 1300
DEFAULT_CACHE_DIR = PROJECT_ROOT / "data" / "query_backgrounds"

# 压暗参数：背景是 2160×4700 的高亮壁纸，直接铺会盖住文字。
DEFAULT_BRIGHTNESS = 0.64
DEFAULT_COLOR = 0.86
DEFAULT_CONTRAST = 1.05
DEFAULT_BLUR = 1.8
DEFAULT_OVERLAY = (6, 8, 12, 34)


class QueryBackgroundProvider:
    def __init__(
        self,
        directory: Path,
        *,
        width: int = DEFAULT_WIDTH,
        height: int = DEFAULT_HEIGHT,
        cache_dir: Path | None = None,
        picker: Callable[[list[Path]], Path] = random.choice,
    ) -> None:
        self.directory = Path(directory)
        self.width = width
        self.height = height
        self.cache_dir = Path(cache_dir or DEFAULT_CACHE_DIR)
        self._picker = picker
        self._images = self._scan()

    def _scan(self) -> list[Path]:
        try:
            return sorted(
                path
                for path in self.directory.iterdir()
                if path.is_file() and path.suffix.lower() in IMAGE_SUFFIXES
            )
        except FileNotFoundError:
            logger.warning("query 背景图目录不存在：%s", self.directory)
        except OSError as exc:
            logger.warning("读取 query 背景图目录失败：%s: %s", exc.__class__.__name__, exc)
        return []

    @property
    def available(self) -> bool:
        return bool(self._images)

    @property
    def count(self) -> int:
        return len(self._images)

    def pick(self) -> Path | None:
        if not self._images:
            return None
        source = self._picker(self._images)
        try:
            return self._process(source)
        except Exception as exc:  # noqa: BLE001  背景失败只影响观感，不能拖垮查询
            logger.warning(
                "query 背景处理失败，改用渐变背景：%s: %s",
                exc.__class__.__name__,
                exc,
            )
            return None

    def _cache_path(self, source: Path) -> Path:
        try:
            mtime = source.stat().st_mtime
        except OSError:
            mtime = 0.0
        key = (
            f"{source.resolve()}|{mtime:.0f}|{self.width}x{self.height}"
            f"|{DEFAULT_BRIGHTNESS}|{DEFAULT_BLUR}|center018|v4"
        )
        digest = hashlib.sha1(key.encode("utf-8")).hexdigest()[:16]
        return self.cache_dir / f"query-bg-{digest}.jpg"

    def _process(self, source: Path) -> Path:
        cached = self._cache_path(source)
        if cached.exists():
            return cached

        started = time.monotonic()
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        with Image.open(source) as opened:
            image = ImageOps.exif_transpose(opened).convert("RGB")
            image = ImageOps.fit(
                image,
                (self.width, self.height),
                method=Image.Resampling.LANCZOS,
                centering=(0.5, 0.18),
            )
        image = image.filter(ImageFilter.GaussianBlur(radius=DEFAULT_BLUR))
        image = ImageEnhance.Brightness(image).enhance(DEFAULT_BRIGHTNESS)
        image = ImageEnhance.Color(image).enhance(DEFAULT_COLOR)
        image = ImageEnhance.Contrast(image).enhance(DEFAULT_CONTRAST)

        overlay = Image.new("RGBA", image.size, DEFAULT_OVERLAY)
        image = Image.alpha_composite(image.convert("RGBA"), overlay).convert("RGB")

        temp = cached.with_name(f"{cached.stem}.{int(time.time() * 1000)}.tmp")
        image.save(temp, format="JPEG", quality=82, optimize=True)
        temp.replace(cached)
        logger.info(
            "query 背景已处理：%s → %s（%s KB，%.2fs）",
            source.name,
            cached.name,
            cached.stat().st_size // 1024,
            time.monotonic() - started,
        )
        return cached
