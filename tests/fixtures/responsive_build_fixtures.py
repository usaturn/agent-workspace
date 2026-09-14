"""C-dedicated responsive-image build doubles for issue #215 (lane C, parent #207).

Consumes the frozen shared doubles without changing them: the fake payload
bytes are never decoded, and geometry always comes from the declared probe.
"""

from __future__ import annotations

import os
from pathlib import Path

from fixtures.responsive_image_fixtures import FakeVariantGenerator, make_test_png

from maatlog.image_contracts import GeneratedVariant, ImageFormat, SourceImageProbe, VariantRequest

PROBE = SourceImageProbe(
    image_format=ImageFormat.PNG,
    width=1600,
    height=900,
    is_multi_frame=False,
    has_alpha=True,
)


class RecordingGenerator(FakeVariantGenerator):
    def __init__(self) -> None:
        super().__init__({"hero.png": PROBE, "top.png": PROBE})
        self.pids: list[int] = []
        self.probed: list[Path] = []

    def probe(self, source_path: Path, *, image_format: ImageFormat) -> SourceImageProbe:
        self.pids.append(os.getpid())
        self.probed.append(source_path)
        return super().probe(source_path, image_format=image_format)

    def generate(self, request: VariantRequest) -> GeneratedVariant:
        self.pids.append(os.getpid())
        return super().generate(request)


FILES: dict[str, str | bytes] = {
    "posts/one.rst": ":maatlog-post: true\n:maatlog-slug: one\n"
    ":maatlog-published-at: 2026-07-01T00:00:00Z\n"
    ":maatlog-image: ../img/hero.png\n\nOne\n===\n\n"
    ".. maatlog:maattop:: ../img/top.png\n\nBody.\n",
    "listing.rst": "Listing\n=======\n\n.. maatlog:post-list::\n",
    "img/hero.png": make_test_png(1600, 900),
    "img/top.png": make_test_png(1600, 900),
}
