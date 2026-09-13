from __future__ import annotations

import pickle
from pathlib import Path, PurePosixPath

import pytest

from maatlog.image_contracts import (
    CACHE_SCHEMA_VERSION,
    DEFAULT_ENCODER_PROFILE,
    FORMAT_EXTENSIONS,
    SNIFF_HEADER_BYTES,
    BackendInfo,
    EncoderProfile,
    ImageFetchPriority,
    ImageFormat,
    ImageLoading,
    ImageUsage,
    SourceImageIdentity,
    build_source_identity,
    compute_content_hash,
    compute_variant_key,
    sniff_image_format,
    sniff_source_format,
    variant_cache_relpath,
    variant_public_basename,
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


IDENTITY = SourceImageIdentity(source_relpath="posts/img/hero.jpg", content_hash="a" * 64)
BACKEND = BackendInfo(
    backend_id="pillow",
    backend_version="11.3.0",
    codec_versions=(("jpeg", "9.6.0"), ("zlib", "1.3.1")),
    supported_formats=frozenset({ImageFormat.JPEG, ImageFormat.PNG, ImageFormat.WEBP}),
    pipeline_schema=1,
)


def key(**overrides: object) -> str:
    arguments: dict[str, object] = {
        "identity": IDENTITY,
        "width": 768,
        "image_format": ImageFormat.JPEG,
        "encoder": DEFAULT_ENCODER_PROFILE,
        "backend": BACKEND,
    }
    arguments.update(overrides)
    return compute_variant_key(**arguments)  # type: ignore[arg-type]


def test_content_hash_is_sha256_of_file_bytes(tmp_path: Path) -> None:
    target = tmp_path / "a.bin"
    target.write_bytes(b"maatlog")
    import hashlib

    assert compute_content_hash(target) == hashlib.sha256(b"maatlog").hexdigest()


def test_build_source_identity_uses_posix_relative_path(tmp_path: Path) -> None:
    srcdir = tmp_path / "src"
    image = srcdir / "posts" / "img" / "hero.jpg"
    image.parent.mkdir(parents=True)
    image.write_bytes(b"bytes")
    identity = build_source_identity(image, srcdir=srcdir)
    assert identity.source_relpath == "posts/img/hero.jpg"
    assert identity.content_hash == compute_content_hash(image)


def test_variant_key_is_stable_for_the_same_inputs() -> None:
    assert key() == key()
    assert len(key()) == 64


@pytest.mark.parametrize(
    "overrides",
    [
        {"identity": SourceImageIdentity(source_relpath="other/hero.jpg", content_hash="a" * 64)},
        {"identity": SourceImageIdentity(source_relpath="posts/img/hero.jpg", content_hash="b" * 64)},
        {"width": 960},
        {"image_format": ImageFormat.WEBP},
        {"encoder": EncoderProfile(profile_id="other")},
        {
            "backend": BackendInfo(
                backend_id="other",
                backend_version="11.3.0",
                codec_versions=(("jpeg", "9.6.0"), ("zlib", "1.3.1")),
                supported_formats=frozenset({ImageFormat.JPEG}),
                pipeline_schema=1,
            )
        },
        {
            "backend": BackendInfo(
                backend_id="pillow",
                backend_version="12.0.0",
                codec_versions=(("jpeg", "9.6.0"), ("zlib", "1.3.1")),
                supported_formats=frozenset({ImageFormat.JPEG}),
                pipeline_schema=1,
            )
        },
        {
            "backend": BackendInfo(
                backend_id="pillow",
                backend_version="11.3.0",
                codec_versions=(("jpeg", "9.7.0"), ("zlib", "1.3.1")),
                supported_formats=frozenset({ImageFormat.JPEG}),
                pipeline_schema=1,
            )
        },
        {
            "backend": BackendInfo(
                backend_id="pillow",
                backend_version="11.3.0",
                codec_versions=(("jpeg", "9.6.0"), ("zlib", "1.3.1")),
                supported_formats=frozenset({ImageFormat.JPEG}),
                pipeline_schema=2,
            )
        },
    ],
)
def test_variant_key_changes_with_every_input(overrides: dict[str, object]) -> None:
    assert key(**overrides) != key()


def test_variant_key_ignores_supported_formats() -> None:
    """``supported_formats`` describes the backend's capability, not the output bytes."""
    narrowed = BackendInfo(
        backend_id="pillow",
        backend_version="11.3.0",
        codec_versions=(("jpeg", "9.6.0"), ("zlib", "1.3.1")),
        supported_formats=frozenset({ImageFormat.JPEG}),
        pipeline_schema=1,
    )
    assert key(backend=narrowed) == key()


def test_backend_codec_fingerprint_is_sorted() -> None:
    backend = BackendInfo(
        backend_id="pillow",
        backend_version="11.3.0",
        codec_versions=(("zlib", "1.3.1"), ("jpeg", "9.6.0")),
        supported_formats=frozenset({ImageFormat.JPEG}),
        pipeline_schema=1,
    )
    assert backend.codec_fingerprint == "jpeg=9.6.0,zlib=1.3.1"


def test_default_encoder_profile_values_are_pinned() -> None:
    profile = DEFAULT_ENCODER_PROFILE
    assert profile.profile_id == "maatlog-encoder-1"
    assert profile.resample == "lanczos"
    assert profile.jpeg_quality == 82
    assert profile.jpeg_progressive is True
    assert profile.jpeg_optimize is True
    assert profile.jpeg_subsampling == 2
    assert profile.png_optimize is True
    assert profile.png_compress_level == 9
    assert profile.webp_quality == 82
    assert profile.webp_method == 6
    assert profile.webp_alpha_quality == 100
    assert profile.webp_exact is True


def test_policy_identifiers_are_pinned() -> None:
    from maatlog.image_contracts import ICC_POLICY_ID, METADATA_POLICY_ID, ORIENTATION_POLICY_ID

    assert CACHE_SCHEMA_VERSION == 1
    assert ORIENTATION_POLICY_ID == "exif-transpose-1"
    assert METADATA_POLICY_ID == "strip-exif-gps-xmp-1"
    assert ICC_POLICY_ID == "preserve-or-srgb-1"


def test_variant_cache_relpath_shards_by_key_prefix() -> None:
    value = key()
    assert variant_cache_relpath(value, ImageFormat.JPEG) == PurePosixPath(f"{value[:2]}/{value}.jpg")


@pytest.mark.parametrize(
    ("relpath", "expected_stem"),
    [
        ("posts/img/hero.jpg", "hero"),
        ("posts/img/写真.jpg", "image"),
        ("posts/img/my photo (1).jpg", "my-photo-1"),
        ("posts/img/...jpg", "image"),
        ("posts/img/" + "x" * 80 + ".jpg", "x" * 40),
    ],
)
def test_variant_public_basename_is_ascii_and_safe(relpath: str, expected_stem: str) -> None:
    identity = SourceImageIdentity(source_relpath=relpath, content_hash="a" * 64)
    value = compute_variant_key(
        identity=identity,
        width=768,
        image_format=ImageFormat.JPEG,
        encoder=DEFAULT_ENCODER_PROFILE,
        backend=BACKEND,
    )
    basename = variant_public_basename(identity=identity, key=value, width=768, image_format=ImageFormat.JPEG)
    assert basename == f"{expected_stem}-768w-{value[:16]}.jpg"
    assert basename.isascii()
    assert "/" not in basename


def test_variant_public_basename_differs_per_key() -> None:
    first = variant_public_basename(identity=IDENTITY, key=key(), width=768, image_format=ImageFormat.JPEG)
    second = variant_public_basename(identity=IDENTITY, key=key(width=960), width=960, image_format=ImageFormat.JPEG)
    assert first != second


def test_identity_is_picklable() -> None:
    assert pickle.loads(pickle.dumps(IDENTITY)) == IDENTITY
