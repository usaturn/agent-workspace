from dataclasses import FrozenInstanceError

import pytest

from maatlog.social_metadata import OpenGraphPropertyView, SocialMetadataView, TwitterCardPropertyView
from maatlog.views import MaatlogTemplateContext, as_template_mapping, empty_context


def test_social_metadata_view_preserves_attribute_kinds_and_order() -> None:
    metadata = SocialMetadataView(
        open_graph=(
            OpenGraphPropertyView(property="og:title", content="Title"),
            OpenGraphPropertyView(property="article:tag", content="one"),
            OpenGraphPropertyView(property="article:tag", content="two"),
        ),
        twitter=(TwitterCardPropertyView(name="twitter:card", content="summary"),),
        json_ld='{"@type":"Thing"}',
    )
    assert [item.property for item in metadata.open_graph] == ["og:title", "article:tag", "article:tag"]
    assert metadata.twitter[0].name == "twitter:card"
    with pytest.raises(FrozenInstanceError):
        metadata.json_ld = None  # type: ignore[misc]


def test_template_context_always_contains_empty_metadata() -> None:
    context = empty_context()
    assert isinstance(context, MaatlogTemplateContext)
    assert context.metadata == SocialMetadataView()
    assert as_template_mapping(context)["metadata"] == {
        "open_graph": (),
        "twitter": (),
        "json_ld": None,
    }
