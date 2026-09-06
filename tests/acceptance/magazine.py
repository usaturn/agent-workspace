"""Magazine acceptance fixture の定数とブラウザ検証ヘルパ。

既存 ``tests/acceptance/project`` は件数依存の期待値を持つため、Magazine の
検証記事はこの専用プロジェクトへ分離する（Issue #181）。
"""

from __future__ import annotations

from pathlib import Path

MAGAZINE_PROJECT_ROOT = Path(__file__).resolve().parent / "magazine_project"

#: 専用 Home のドキュメント名（``conf.py`` の ``maatlog_home_docname``）。
HOME_PAGE = "home.html"
#: Archive ルート（``conf.py`` の ``maatlog_archive_docname``）。
ARCHIVE_PAGE = "blog.html"

#: Issue #177 の viewport 表。``(width, height)``。
VIEWPORTS: tuple[tuple[int, int], ...] = (
    (3840, 2160),
    (2560, 1440),
    (1920, 1080),
    (1280, 720),
    (768, 1024),
    (390, 844),
)

#: 契約上 Latest が並ぶ列数（``width -> columns``）。
LATEST_COLUMNS: dict[int, int] = {3840: 3, 2560: 3, 1920: 3, 1280: 2, 768: 1, 390: 1}

#: ``maatlog_page_size``。専用 Home では Latest の上限を意味する。
PAGE_SIZE = 9

#: 公開記事の slug（新しい順）。``conf.py`` の記事群と一致させる。
PUBLISHED_SLUGS: tuple[str, ...] = (
    "mag-lead-en",
    "mag-second-ja",
    "mag-second-noimage",
    "mag-noexcerpt",
    "mag-long-ja-title",
    "mag-06",
    "mag-07",
    "mag-08",
    "mag-09",
    "mag-10",
    "mag-11",
    "mag-oldest",
)

#: 公開面に出てはならない slug。
UNPUBLISHED_SLUGS: tuple[str, ...] = ("mag-draft", "mag-scheduled", "mag-expired")
