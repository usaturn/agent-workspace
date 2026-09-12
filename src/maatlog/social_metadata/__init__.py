"""Template-facing social metadata views."""

from .dispatcher import project_social_metadata
from .serialization import serialize_json_ld
from .views import OpenGraphPropertyView, SocialMetadataView, TwitterCardPropertyView

__all__ = [
    "OpenGraphPropertyView",
    "SocialMetadataView",
    "TwitterCardPropertyView",
    "serialize_json_ld",
    "project_social_metadata",
]
