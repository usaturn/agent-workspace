from __future__ import annotations

from pathlib import Path

import pytest

from maatlog.image_contracts import (
    FORMAT_EXTENSIONS,
    SNIFF_HEADER_BYTES,
    ImageFetchPriority,
    ImageFormat,
    ImageLoading,
    ImageUsage,
    sniff_image_format,
    sniff_source_format,
)

JPEG_HEADER = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00"
PNG_HEADER = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"
WEBP_HEADER = b"RIFF\x24\x00\x00\x00WEBPVP8 "
GIF87A = b"GIF87a\x01\x00\x01\x00"
GIF89A = b"GIF89a\x01\x00\x01\x00"
SVG_PLAIN = b'<svg xmlns="http://www.w3.org/2000/svg"></svg>'
SVG_XML_DECL = b'<?xml version="1.0"?><svg></svg>'
SVG_BOM = b"\xef\xbb\xbf<svg></svg>"


@pytest.mark.parametrize(
    ("header", "expected"),
    [
        (JPEG_HEADER, ImageFormat.JPEG),
        (PNG_HEADER, ImageFormat.PNG),
        (WEBP_HEADER, ImageFormat.WEBP),
        (GIF87A, None),
        (GIF89A, None),
        (SVG_PLAIN, None),
        (SVG_XML_DECL, None),
        (SVG_BOM, None),
        (b"", None),
        (b"\xff\xd8", None),
        (b"RIFF\x24\x00\x00\x00WAVE", None),
        (b"not an image at all", None),
    ],
)
def test_sniff_image_format(header: bytes, expected: ImageFormat | None) -> None:
    assert sniff_image_format(header) is expected


def test_sniff_source_format_ignores_extension(tmp_path: Path) -> None:
    misnamed = tmp_path / "photo.png"
    misnamed.write_bytes(JPEG_HEADER + b"\x00" * 64)
    assert sniff_source_format(misnamed) is ImageFormat.JPEG


def test_sniff_source_format_reads_only_the_header(tmp_path: Path) -> None:
    target = tmp_path / "big.png"
    target.write_bytes(PNG_HEADER + b"\x00" * 4096)
    assert sniff_source_format(target) is ImageFormat.PNG
    assert SNIFF_HEADER_BYTES < 4096


def test_sniff_source_format_returns_none_for_empty_file(tmp_path: Path) -> None:
    target = tmp_path / "empty.png"
    target.write_bytes(b"")
    assert sniff_source_format(target) is None


def test_format_extensions_cover_every_format() -> None:
    assert set(FORMAT_EXTENSIONS) == set(ImageFormat)
    assert FORMAT_EXTENSIONS[ImageFormat.JPEG] == ".jpg"
    assert FORMAT_EXTENSIONS[ImageFormat.PNG] == ".png"
    assert FORMAT_EXTENSIONS[ImageFormat.WEBP] == ".webp"


def test_usage_values_are_stable() -> None:
    assert [item.value for item in ImageUsage] == [
        "post-top",
        "post-representative",
        "home-lead",
        "home-secondary",
        "home-latest",
        "archive-card",
    ]


def test_loading_and_priority_values_are_stable() -> None:
    assert [item.value for item in ImageLoading] == ["eager", "lazy"]
    assert [item.value for item in ImageFetchPriority] == ["high", "auto", "low"]
