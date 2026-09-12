from __future__ import annotations

import pytest

from maatlog.social_metadata import SocialMetadataView, dispatcher
from maatlog.views import MaatlogTemplateContext, PageKind


@pytest.mark.parametrize(
    ("page_kind", "expected"),
    [("post", "post"), ("profile", "profile"), ("home", "site"), ("archive", "site")],
)
def test_dispatcher_routes_to_one_owned_projector(
    monkeypatch: pytest.MonkeyPatch, page_kind: PageKind, expected: str
) -> None:
    calls: list[tuple[str, str | None]] = []

    def projector(context: MaatlogTemplateContext, *, page_url: str | None) -> SocialMetadataView:
        calls.append((expected, page_url))
        return SocialMetadataView(json_ld=expected)

    def fail(*args: object, **kwargs: object) -> SocialMetadataView:
        raise AssertionError("unowned projector must not run")

    for owner in ("post", "profile", "site"):
        monkeypatch.setattr(dispatcher, f"project_{owner}_metadata", fail)
    monkeypatch.setattr(dispatcher, f"project_{expected}_metadata", projector)
    result = dispatcher.project_social_metadata(
        MaatlogTemplateContext(page_kind=page_kind),
        page_url="https://example.test/page.html",
    )
    assert result.json_ld == expected
    assert calls == [(expected, "https://example.test/page.html")]


def test_normal_page_dispatches_nowhere(monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(*args: object, **kwargs: object) -> SocialMetadataView:
        raise AssertionError("projector must not run")

    monkeypatch.setattr(dispatcher, "project_post_metadata", fail)
    monkeypatch.setattr(dispatcher, "project_profile_metadata", fail)
    monkeypatch.setattr(dispatcher, "project_site_metadata", fail)
    assert dispatcher.project_social_metadata(MaatlogTemplateContext(), page_url=None) == SocialMetadataView()
