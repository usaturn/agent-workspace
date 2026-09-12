"""Immutable social metadata values for templates."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class OpenGraphPropertyView:
    property: str
    content: str


@dataclass(frozen=True, slots=True)
class TwitterCardPropertyView:
    name: str
    content: str


@dataclass(frozen=True, slots=True)
class SocialMetadataView:
    open_graph: tuple[OpenGraphPropertyView, ...] = ()
    twitter: tuple[TwitterCardPropertyView, ...] = ()
    json_ld: str | None = None
