from __future__ import annotations

import os
import pickle
from dataclasses import replace
from pathlib import Path

import pytest
from conftest import SphinxFactory
from fixtures.responsive_build_fixtures import FILES, PROBE, RecordingGenerator
from fixtures.responsive_image_fixtures import (
    FAKE_BACKEND,
    GIF_BYTES,
    JPEG_HEADER_BYTES,
    SVG_BYTES,
    WEBP_HEADER_BYTES,
    FakeVariantGenerator,
    make_test_png,
)

from maatlog.errors import Diagnostic, MaatlogBuildError
from maatlog.image_contracts import (
    IMAGE_BACKEND_MISSING,
    IMAGE_CACHE_UNWRITABLE,
    IMAGE_CODEC_MISSING,
    IMAGE_DECODE_FAILED,
    IMAGE_ENCODE_FAILED,
    IMAGE_TOO_LARGE,
    BackendInfo,
    GeneratedVariant,
    ImageFormat,
    ImageProcessingError,
    SourceImageProbe,
    VariantRequest,
    register_variant_generator_factory,
)
from maatlog.responsive_image_build import prepare_responsive_images, responsive_manifest

MULTIFRAME_PROBE = SourceImageProbe(
    image_format=ImageFormat.PNG,
    width=1600,
    height=900,
    is_multi_frame=True,
    has_alpha=True,
)

JPEG_PROBE = SourceImageProbe(
    image_format=ImageFormat.JPEG,
    width=1600,
    height=900,
    is_multi_frame=False,
    has_alpha=False,
)


class CustomRecordingGenerator(RecordingGenerator):
    """A RecordingGenerator with caller-chosen probes for fallback tests."""

    def __init__(self, probes: dict[str, SourceImageProbe], *, backend: BackendInfo | None = None) -> None:
        FakeVariantGenerator.__init__(self, probes, backend=backend)
        self.pids: list[int] = []
        self.probed: list[Path] = []


def _post_with_image(image: str, *, maattop: str | None = None) -> str:
    top = f"\n.. maatlog:maattop:: {maattop}\n" if maattop is not None else ""
    return (
        ":maatlog-post: true\n:maatlog-slug: one\n"
        ":maatlog-published-at: 2026-07-01T00:00:00Z\n"
        f":maatlog-image: {image}\n\nOne\n===\n{top}\nBody.\n"
    )


def test_parent_builds_one_manifest_entry_per_source(make_sphinx: SphinxFactory) -> None:
    generator = RecordingGenerator()
    app = make_sphinx(files=FILES, config={"maatlog_responsive_images": True})
    register_variant_generator_factory(app, lambda: generator)
    app.build()
    manifest = responsive_manifest(app.env)
    assert set(manifest) == {"img/hero.png", "img/top.png"}
    assert tuple(v.width for v in manifest["img/hero.png"].variants) == (480, 768, 960, 1200, 1600)
    assert len(generator.probed) == 2
    assert set(generator.pids) == {os.getpid()}
    assert pickle.loads(pickle.dumps(dict(manifest))) == dict(manifest)


def test_prepare_returns_maattop_owners_for_rewrite(make_sphinx: SphinxFactory) -> None:
    generator = RecordingGenerator()
    app = make_sphinx(files=FILES, config={"maatlog_responsive_images": True})
    register_variant_generator_factory(app, lambda: generator)
    app.build()
    assert prepare_responsive_images(app, app.env) == ["posts/one"]


def test_disabled_build_resolves_no_backend_and_computes_nothing(
    make_sphinx: SphinxFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(*args: object, **kwargs: object) -> object:
        raise AssertionError("must not be called on a disabled build")

    monkeypatch.setattr("maatlog.responsive_image_build.build_source_identity", fail)
    monkeypatch.setattr("maatlog.responsive_image_build.sniff_source_format", fail)
    monkeypatch.setattr("maatlog.responsive_image_build.select_candidate_widths", fail)
    constructed: list[int] = []

    def factory() -> RecordingGenerator:
        constructed.append(1)
        raise AssertionError("factory must not be called on a disabled build")

    app = make_sphinx(files=FILES, config={"maatlog_responsive_images": False})
    register_variant_generator_factory(app, factory)
    app.build()
    assert constructed == []
    assert responsive_manifest(app.env) == {}


@pytest.mark.parametrize("builder", ["text", "singlehtml"])
def test_enabled_non_full_html_builders_generate_nothing(make_sphinx: SphinxFactory, builder: str) -> None:
    generator = RecordingGenerator()
    app = make_sphinx(files=FILES, config={"maatlog_responsive_images": True}, builder=builder)
    register_variant_generator_factory(app, lambda: generator)
    app.build()
    assert generator.probed == []
    assert generator.generate_calls == ()
    assert responsive_manifest(app.env) == {}
    assert [path for path in Path(app.outdir).rglob("maatlog")] == []


def test_enabled_without_a_generator_fails_with_backend_missing(make_sphinx: SphinxFactory) -> None:
    with pytest.raises(MaatlogBuildError) as error:
        app = make_sphinx(files=FILES, config={"maatlog_responsive_images": True})
        app.build()
    diagnostic = error.value.diagnostics[0]
    assert diagnostic.code == IMAGE_BACKEND_MISSING
    assert "maatlog[images]" in (diagnostic.expected or "")


def test_describe_backend_failure_keeps_its_diagnostic(make_sphinx: SphinxFactory) -> None:
    diagnostic = Diagnostic(
        code=IMAGE_BACKEND_MISSING,
        message="No usable image backend is installed",
        expected='Pillow installed via: pip install "maatlog[images]"',
    )

    class BrokenBackend(CustomRecordingGenerator):
        def describe_backend(self) -> BackendInfo:
            raise ImageProcessingError(diagnostic)

    app = make_sphinx(files=FILES, config={"maatlog_responsive_images": True})
    register_variant_generator_factory(app, lambda: BrokenBackend({"hero.png": PROBE, "top.png": PROBE}))
    with pytest.raises(MaatlogBuildError) as error:
        app.build()
    assert error.value.diagnostics[0].code == IMAGE_BACKEND_MISSING
    assert error.value.diagnostics[0].message == "No usable image backend is installed"
    assert responsive_manifest(app.env) == {}
    assert not (Path(app.outdir) / "posts" / "one.html").exists()


def test_unsupported_formats_publish_the_original_without_backend_calls(make_sphinx: SphinxFactory) -> None:
    files = {
        "posts/one.rst": _post_with_image("../img/hero.gif", maattop="../img/top.svg"),
        "img/hero.gif": GIF_BYTES,
        "img/top.svg": SVG_BYTES,
    }
    generator = CustomRecordingGenerator({"hero.gif": PROBE, "top.svg": PROBE})
    app = make_sphinx(files=files, config={"maatlog_responsive_images": True})
    register_variant_generator_factory(app, lambda: generator)
    app.build()
    assert generator.probed == []
    assert generator.generate_calls == ()
    assert responsive_manifest(app.env) == {}
    assert "img/hero.gif" in app.builder.images
    assert "img/top.svg" in app.builder.images
    assert (Path(app.outdir) / "_images" / "hero.gif").is_file()
    assert (Path(app.outdir) / "_images" / "top.svg").is_file()


def test_animated_source_leaves_no_manifest_entry(make_sphinx: SphinxFactory) -> None:
    files = {
        "posts/one.rst": _post_with_image("../img/hero.png"),
        "img/hero.png": make_test_png(1600, 900),
    }
    generator = CustomRecordingGenerator({"hero.png": MULTIFRAME_PROBE})
    app = make_sphinx(files=files, config={"maatlog_responsive_images": True})
    register_variant_generator_factory(app, lambda: generator)
    app.build()
    assert len(generator.probed) == 1
    assert generator.generate_calls == ()
    assert responsive_manifest(app.env) == {}


def test_source_format_follows_content_not_extension(
    make_sphinx: SphinxFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    files = {
        "posts/one.rst": _post_with_image("../img/photo.png"),
        "img/photo.png": JPEG_HEADER_BYTES + bytes(128),
    }
    generator = CustomRecordingGenerator({"photo.png": JPEG_PROBE})
    seen: list[ImageFormat] = []
    original_probe = generator.probe

    def probe_spy(source_path: Path, *, image_format: ImageFormat) -> SourceImageProbe:
        seen.append(image_format)
        return original_probe(source_path, image_format=image_format)

    monkeypatch.setattr(generator, "probe", probe_spy)
    app = make_sphinx(files=files, config={"maatlog_responsive_images": True})
    register_variant_generator_factory(app, lambda: generator)
    app.build()
    manifest = responsive_manifest(app.env)
    assert seen == [ImageFormat.JPEG]
    assert manifest["img/photo.png"].image_format == ImageFormat.JPEG


def test_backend_without_a_matching_codec_fails(make_sphinx: SphinxFactory) -> None:
    generator = CustomRecordingGenerator(
        {"hero.png": PROBE}, backend=replace(FAKE_BACKEND, supported_formats=frozenset())
    )
    app = make_sphinx(files=FILES, config={"maatlog_responsive_images": True})
    register_variant_generator_factory(app, lambda: generator)
    with pytest.raises(MaatlogBuildError) as error:
        app.build()
    assert error.value.diagnostics[0].code == IMAGE_CODEC_MISSING
    assert responsive_manifest(app.env) == {}


@pytest.mark.parametrize(
    "code",
    [IMAGE_DECODE_FAILED, IMAGE_TOO_LARGE, IMAGE_ENCODE_FAILED, IMAGE_CACHE_UNWRITABLE],
)
def test_backend_failures_keep_their_code_and_publish_nothing(make_sphinx: SphinxFactory, code: str) -> None:
    diagnostic = Diagnostic(code=code, message=f"backend failed with {code}")

    class FailingGenerator(CustomRecordingGenerator):
        def probe(self, source_path: Path, *, image_format: ImageFormat) -> SourceImageProbe:
            if code in (IMAGE_DECODE_FAILED, IMAGE_TOO_LARGE) and source_path.name == "top.png":
                raise ImageProcessingError(diagnostic)
            return super().probe(source_path, image_format=image_format)

        def generate(self, request: VariantRequest) -> GeneratedVariant:
            if code in (IMAGE_ENCODE_FAILED, IMAGE_CACHE_UNWRITABLE):
                raise ImageProcessingError(diagnostic)
            return super().generate(request)

    app = make_sphinx(files=FILES, config={"maatlog_responsive_images": True})
    register_variant_generator_factory(app, lambda: FailingGenerator({"hero.png": PROBE, "top.png": PROBE}))
    with pytest.raises(MaatlogBuildError) as error:
        app.build()
    assert error.value.diagnostics[0].code == code
    assert responsive_manifest(app.env) == {}


def test_shared_source_is_probed_once_for_all_usages(make_sphinx: SphinxFactory) -> None:
    files = {
        "posts/one.rst": _post_with_image("../img/shared.png", maattop="../img/shared.png"),
        "posts/two.rst": (
            ":maatlog-post: true\n:maatlog-slug: two\n"
            ":maatlog-published-at: 2026-07-02T00:00:00Z\n"
            ":maatlog-image: ../img/shared.png\n\nTwo\n===\n\nBody.\n"
        ),
        "img/shared.png": make_test_png(1600, 900),
    }
    generator = CustomRecordingGenerator({"shared.png": PROBE})
    app = make_sphinx(files=files, config={"maatlog_responsive_images": True})
    register_variant_generator_factory(app, lambda: generator)
    app.build()
    manifest = responsive_manifest(app.env)
    assert set(manifest) == {"img/shared.png"}
    assert len(generator.probed) == 1
    assert len(generator.generate_calls) == 5


def test_normalized_special_character_paths_resolve_to_the_right_sources(make_sphinx: SphinxFactory) -> None:
    names = ("my photo.png", "a,b.png", "日本語.png", "100%.png")
    files: dict[str, str | bytes] = {}
    for index, name in enumerate(names):
        files[f"posts/p{index}.rst"] = (
            ":maatlog-post: true\n"
            f":maatlog-slug: p{index}\n"
            ":maatlog-published-at: 2026-07-01T00:00:00Z\n"
            f":maatlog-image: ../img/{name}\n\nP{index}\n====\n\nBody.\n"
        )
        files[f"img/{name}"] = make_test_png(1600, 900)
    generator = CustomRecordingGenerator({name: PROBE for name in names})
    app = make_sphinx(files=files, config={"maatlog_responsive_images": True})
    register_variant_generator_factory(app, lambda: generator)
    app.build()
    manifest = responsive_manifest(app.env)
    assert set(manifest) == {f"img/{name}" for name in names}
    for name in names:
        assert tuple(v.width for v in manifest[f"img/{name}"].variants) == (480, 768, 960, 1200, 1600)
    assert len(generator.probed) == 4


def test_webp_source_generates_webp_variants(make_sphinx: SphinxFactory) -> None:
    webp_probe = SourceImageProbe(
        image_format=ImageFormat.WEBP,
        width=1600,
        height=900,
        is_multi_frame=False,
        has_alpha=False,
    )
    files = {
        "posts/one.rst": _post_with_image("../img/hero.webp"),
        "img/hero.webp": WEBP_HEADER_BYTES + bytes(128),
    }
    generator = CustomRecordingGenerator({"hero.webp": webp_probe})
    app = make_sphinx(files=files, config={"maatlog_responsive_images": True})
    register_variant_generator_factory(app, lambda: generator)
    app.build()
    manifest = responsive_manifest(app.env)
    assert manifest["img/hero.webp"].image_format == ImageFormat.WEBP
    assert tuple(v.width for v in manifest["img/hero.webp"].variants) == (480, 768, 960, 1200, 1600)
