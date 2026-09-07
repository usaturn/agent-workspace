"""Table wrapper DOM contract: ``.maatlog-table-wrapper`` (Issue #202, Theme API 1.19)."""

from __future__ import annotations

from maatlog.builders import FULL_HTML_BUILDERS


def test_full_html_builders_constant_names_the_full_capability_tier() -> None:
    # transform の宣言的ゲートと builder_capability が同じ正本を共有するための定数。
    assert FULL_HTML_BUILDERS == ("html", "dirhtml")
