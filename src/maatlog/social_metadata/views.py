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


#: Characters that must not reach a ``<script>`` element raw: ``<`` / ``>`` could end
#: the element, ``&`` could start an entity, and U+2028 / U+2029 are raw JavaScript line
#: terminators. :func:`maatlog.social_metadata.serialize_json_ld` escapes exactly these.
_SCRIPT_UNSAFE_CHARACTERS = ("<", ">", "&", "\u2028", "\u2029")


@dataclass(frozen=True, slots=True)
class SocialMetadataView:
    open_graph: tuple[OpenGraphPropertyView, ...] = ()
    twitter: tuple[TwitterCardPropertyView, ...] = ()
    #: Only the return value of :func:`maatlog.social_metadata.serialize_json_ld` may be
    #: assigned: the shared partial renders it with ``|safe``, so an unescaped string
    #: would inject markup. ``__post_init__`` rejects anything else.
    json_ld: str | None = None

    def __post_init__(self) -> None:
        if self.json_ld is None:
            return
        unsafe = [character for character in _SCRIPT_UNSAFE_CHARACTERS if character in self.json_ld]
        if unsafe:
            found = " ".join(f"U+{ord(character):04X}" for character in unsafe)
            msg = (
                f"json_ld contains characters that are unsafe inside <script>: {found}. "
                "Assign the return value of maatlog.social_metadata.serialize_json_ld() instead."
            )
            raise ValueError(msg)
