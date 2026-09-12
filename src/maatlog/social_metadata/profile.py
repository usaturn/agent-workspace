"""Stateless profile metadata projection boundary."""

from __future__ import annotations

from typing import TYPE_CHECKING

from .views import SocialMetadataView

if TYPE_CHECKING:
    from maatlog.views import MaatlogTemplateContext


def project_profile_metadata(
    context: MaatlogTemplateContext,
    *,
    page_url: str | None,
) -> SocialMetadataView:
    del context, page_url
    return SocialMetadataView()
