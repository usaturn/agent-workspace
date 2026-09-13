"""Shared contracts for MaatLog responsive images.

This module fixes the interface every responsive-image participant agrees on:
the formats MaatLog resizes, how a source image is identified, how a variant's
cache key and published name are derived, which widths are generated, how a
theme receives the result, and where the image backend is injected.

Nothing here imports Pillow. Importing this module must stay free of image
backend cost so that projects with responsive images disabled -- the default --
never pay for a feature they do not use.
"""

from __future__ import annotations

from collections.abc import Mapping
from enum import StrEnum
from pathlib import Path
from types import MappingProxyType
from typing import Final

__all__ = [
    "FORMAT_EXTENSIONS",
    "SNIFF_HEADER_BYTES",
    "ImageFetchPriority",
    "ImageFormat",
    "ImageLoading",
    "ImageUsage",
    "sniff_image_format",
    "sniff_source_format",
]


class ImageFormat(StrEnum):
    """A raster format MaatLog resizes into width variants.

    GIF and SVG are deliberately absent: MaatLog never resizes them, so putting
    them here would create values no generator can serve. Detection returns
    ``None`` for them instead, which callers read as "publish the original".
    """

    JPEG = "jpeg"
    PNG = "png"
    WEBP = "webp"


class ImageUsage(StrEnum):
    """Where a responsive image is drawn, which decides its ``sizes``.

    ``ARCHIVE_CARD`` covers both archive pages and the ``post-list`` directive:
    they share the same grid and card width in the bundled default theme.
    """

    POST_TOP = "post-top"
    POST_REPRESENTATIVE = "post-representative"
    HOME_LEAD = "home-lead"
    HOME_SECONDARY = "home-secondary"
    HOME_LATEST = "home-latest"
    ARCHIVE_CARD = "archive-card"


class ImageLoading(StrEnum):
    EAGER = "eager"
    LAZY = "lazy"


class ImageFetchPriority(StrEnum):
    HIGH = "high"
    AUTO = "auto"
    LOW = "low"


FORMAT_EXTENSIONS: Final[Mapping[ImageFormat, str]] = MappingProxyType(
    {
        ImageFormat.JPEG: ".jpg",
        ImageFormat.PNG: ".png",
        ImageFormat.WEBP: ".webp",
    }
)

#: Bytes read from a source file to identify its format. Every magic number
#: this module recognises fits well inside this window.
SNIFF_HEADER_BYTES: Final = 32

_JPEG_MAGIC: Final = b"\xff\xd8\xff"
_PNG_MAGIC: Final = b"\x89PNG\r\n\x1a\n"
_RIFF_MAGIC: Final = b"RIFF"
_WEBP_MAGIC: Final = b"WEBP"


def sniff_image_format(header: bytes) -> ImageFormat | None:
    """Identify a resizable raster format from *header* bytes.

    Returns ``None`` for anything MaatLog does not resize -- GIF, SVG, unknown
    formats, truncated files. That is not an error: the caller publishes the
    original image with a single ``src``.

    Content decides, never the file extension: a JPEG named ``.png`` is a JPEG.
    """
    if header.startswith(_JPEG_MAGIC):
        return ImageFormat.JPEG
    if header.startswith(_PNG_MAGIC):
        return ImageFormat.PNG
    if header[:4] == _RIFF_MAGIC and header[8:12] == _WEBP_MAGIC:
        return ImageFormat.WEBP
    return None


def sniff_source_format(path: Path) -> ImageFormat | None:
    """Identify *path* by reading only its first :data:`SNIFF_HEADER_BYTES` bytes."""
    try:
        with path.open("rb") as stream:
            header = stream.read(SNIFF_HEADER_BYTES)
    except OSError:
        return None
    return sniff_image_format(header)
