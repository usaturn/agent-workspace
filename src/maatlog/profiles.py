"""Author profile projection: statistics, avatars, About bodies, and views.

Profiles come from configuration, not from documents, so nothing here is stored
on the domain index. Statistics are recomputed from the published index each
build, which keeps the domain pickle, ``env-merge-info`` and ``env-purge-doc``
free of profile state.
"""

from __future__ import annotations

from collections.abc import Sequence
from zoneinfo import ZoneInfo

from .model import Post
from .views import AuthorStatsView

#: Initials never exceed two characters ("Alice Anderson" -> "AA").
_MAX_INITIALS = 2


def author_initials(display_name: str) -> str:
    """Return up to two uppercase initials derived from *display_name*.

    Used when a profile configures no avatar. Returns an empty string when the
    display name carries no words; the theme then draws an empty avatar frame.
    """
    words = [word for word in display_name.split() if word]
    return "".join(word[0].upper() for word in words[:_MAX_INITIALS])


def author_stats(published: Sequence[Post], author_id: str, *, timezone: ZoneInfo) -> AuthorStatsView:
    """Compute post count, first writing year, and latest publication for *author_id*.

    *published* must be the domain index's published posts, which are guaranteed
    to carry ``published_at``. Years are resolved in ``maatlog_timezone`` so the
    value agrees with the month archives (:func:`maatlog.taxonomy._project_months`).
    """
    dates = [
        post.published_at for post in published if author_id in post.authors and post.published_at is not None
    ]
    if not dates:
        return AuthorStatsView(post_count=0, writing_since=None, latest_post=None)
    return AuthorStatsView(
        post_count=len(dates),
        writing_since=min(dates).astimezone(timezone).year,
        latest_post=max(dates),
    )
