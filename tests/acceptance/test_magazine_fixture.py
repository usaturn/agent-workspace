"""Magazine 専用 fixture がビルドでき、既存コーパスと分離されていることを確認する."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from acceptance.site import AcceptanceSite


def test_magazine_fixture_builds_a_dedicated_home(magazine_site: AcceptanceSite) -> None:
    result = magazine_site.build("html", theme="maatlog-default")

    assert result.succeeded
    assert result.exists("home.html")
    assert result.exists("blog.html")
    assert result.exists("index.html")
