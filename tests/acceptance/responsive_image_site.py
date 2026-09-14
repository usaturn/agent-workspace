"""Scroll fixture for responsive-image Infinite Scroll tests (issue #216, Task 3).

Builds a minimal three-page archive that reproduces the DOM shape
``maatlog.js`` expects (see ``tests/acceptance/test_infinite_scroll.py`` and
``maatlog-base/maatlog/components/pagination.html``). The pages load the real
``maatlog-base`` runtime so append behaviour is exercised, not mocked.
"""

from __future__ import annotations

import html
from pathlib import Path
from urllib.parse import unquote

from fixtures.responsive_image_fixtures import make_test_png

_BASE_STATIC = Path(__file__).resolve().parents[2] / "src" / "maatlog" / "themes" / "maatlog-base" / "static"


def _tall_excerpt(repeat: int = 28) -> str:
    sentence = "Filler copy that pads this card past the fold so the sentinel starts out of view. "
    return (sentence * repeat).strip()


TALL_EXCERPT = _tall_excerpt()


def _img_html(srcset: str, marker: str | None, src: str | None) -> str:
    attrs = 'class="maatlog-post-card-image"'
    if src is not None:
        attrs += f' src="{html.escape(src, quote=True)}"'
    attrs += f' srcset="{html.escape(srcset, quote=True)}"'
    attrs += ' sizes="100vw" width="1600" height="900" alt="" loading="eager"'
    attrs += ' fetchpriority="high" decoding="async"'
    if marker is not None:
        attrs += f' data-maatlog-srcset="{html.escape(marker, quote=True)}"'
    return f"<img {attrs}>"


def _source_html(srcset: str, marker: str | None) -> str:
    # A managed-looking source sibling: the runtime must leave <source>
    # untouched even when the grammar would be valid for an <img>.
    attrs = f'srcset="{html.escape(srcset, quote=True)}"'
    if marker is not None:
        attrs += f' data-maatlog-srcset="{html.escape(marker, quote=True)}"'
    return f"<source {attrs}>"


def _card_html(slug: str, title: str, srcset: str, marker: str | None, src: str | None) -> str:
    return (
        '<article class="maatlog-post-card" data-maatlog-component="post-card"'
        f' data-slug="{html.escape(slug, quote=True)}">'
        f"<picture>{_source_html(srcset, marker)}{_img_html(srcset, marker, src)}</picture>"
        f'<h2 class="maatlog-post-card-title"><a href="#{html.escape(slug, quote=True)}">'
        f"{html.escape(title)}</a></h2>"
        f'<p class="maatlog-post-card-excerpt">{html.escape(TALL_EXCERPT)}</p>'
        "</article>"
    )


def _nav_html(
    *,
    prev_href: str | None,
    pages: list[tuple[int, str | None]],
    next_href: str | None,
    root_img: str | None = None,
) -> str:
    parts = ['<nav class="maatlog-pagination" data-maatlog-component="pagination" aria-label="Pagination">']
    if prev_href is not None:
        parts.append(
            f'<a class="maatlog-pagination-prev" href="{html.escape(prev_href, quote=True)}" rel="prev">Previous</a>'
        )
    for number, href in pages:
        if href is None:
            parts.append(f'<span class="maatlog-pagination-current" aria-current="page">{number}</span>')
        else:
            parts.append(f'<a class="maatlog-pagination-page" href="{html.escape(href, quote=True)}">{number}</a>')
    if next_href is not None:
        escaped = html.escape(next_href, quote=True)
        parts.append(f'<a class="maatlog-pagination-next" href="{escaped}" rel="next">Next</a>')
        parts.append(f'<a class="maatlog-pagination-more" href="{escaped}" rel="next">Older posts</a>')
    if root_img is not None:
        parts.append(root_img)
    parts.append("</nav>")
    return "".join(parts)


def _page_html(title: str, cards: str, nav: str) -> str:
    return (
        "<!doctype html>"
        '<html lang="en"><head><meta charset="utf-8">'
        f"<title>{html.escape(title)}</title>"
        '<link rel="stylesheet" href="/_static/maatlog.css">'
        '<script src="/_static/maatlog.js"></script>'
        "</head><body>"
        '<section class="maatlog-archive" data-maatlog-component="archive">'
        '<div class="maatlog-post-list"><div class="maatlog-post-grid">'
        f"{cards}</div></div>{nav}</section></body></html>"
    )


def _candidate_urls(srcset: str, src: str | None) -> list[str]:
    urls: list[str] = []
    for part in srcset.split(","):
        tokens = part.strip().split()
        if tokens:
            urls.append(tokens[0])
    if src is not None:
        urls.append(src)
    return urls


def _is_local(url: str) -> bool:
    if url == "":
        return False
    if url.startswith(("#", "/", "data:", "blob:", "javascript:", "mailto:", "tel:")):
        # Root-absolute ("/...") images are out of scope for this fixture;
        # every case in the table uses document-relative URLs or absolute http(s).
        return False
    if "://" in url:
        return False
    lower = url.lower()
    for scheme in ("http:", "https:", "data:", "blob:", "javascript:", "mailto:", "tel:"):
        if lower.startswith(scheme):
            return False
    return True


def _write_local_images(root: Path, page_dirs: list[Path], srcset: str, src: str | None) -> None:
    payload = make_test_png(64, 36)
    seen: set[str] = set()
    for raw_url in _candidate_urls(srcset, src):
        if not _is_local(raw_url):
            continue
        path_part = raw_url.split("#", 1)[0].split("?", 1)[0]
        if path_part == "":
            continue
        decoded = unquote(path_part)
        if decoded == "":
            continue
        for page_dir in page_dirs:
            target = (page_dir / decoded).resolve()
            try:
                target.relative_to(root.resolve())
            except ValueError:
                continue
            key = str(target)
            if key in seen:
                continue
            seen.add(key)
            # Stay inside the served tree; escapes above the root are skipped.
            target.parent.mkdir(parents=True, exist_ok=True)
            if not target.is_file():
                target.write_bytes(payload)


def write_scroll_site(
    root: Path,
    *,
    builder: str,
    srcset: str,
    marker: str | None = "w-v1",
    src: str | None = "../images/hero.png",
) -> str:
    """Write a three-page scroll fixture under *root* and return the entry URL.

    *builder* selects the on-disk layout (``"html"`` or ``"dirhtml"``).
    Page two and page three carry a managed image built from *srcset*,
    *marker* and *src*; the entry page carries a text-only card so the
    sentinel starts out of view. Images are valid PNG bytes placed where the
    relative URLs resolve after URL-decoding.
    """
    if builder not in ("html", "dirhtml"):
        msg = f"unknown builder: {builder!r}"
        raise ValueError(msg)
    static_dir = root / "_static"
    static_dir.mkdir(parents=True, exist_ok=True)
    (static_dir / "maatlog.js").write_bytes((_BASE_STATIC / "maatlog.js").read_bytes())
    (static_dir / "maatlog.css").write_bytes((_BASE_STATIC / "maatlog.css").read_bytes())

    if builder == "html":
        entry_path = root / "nested" / "blog.html"
        page2_path = root / "nested" / "blog" / "page" / "2.html"
        page3_path = root / "nested" / "blog" / "page" / "3.html"
        entry_url = "nested/blog.html"
        entry_nav = _nav_html(
            prev_href=None,
            pages=[(1, None), (2, "blog/page/2.html"), (3, "blog/page/3.html")],
            next_href="blog/page/2.html",
        )
        page2_nav = _nav_html(
            prev_href="../../blog.html",
            pages=[(1, "../../blog.html"), (2, None), (3, "3.html")],
            next_href="3.html",
            root_img=_img_html(srcset, marker, src),
        )
        page3_nav = _nav_html(
            prev_href="2.html",
            pages=[(1, "../../blog.html"), (2, "2.html"), (3, None)],
            next_href=None,
        )
    else:
        entry_path = root / "nested" / "blog" / "index.html"
        page2_path = root / "nested" / "blog" / "page" / "2" / "index.html"
        page3_path = root / "nested" / "blog" / "page" / "3" / "index.html"
        entry_url = "nested/blog/"
        entry_nav = _nav_html(
            prev_href=None,
            pages=[(1, None), (2, "page/2/"), (3, "page/3/")],
            next_href="page/2/",
        )
        page2_nav = _nav_html(
            prev_href="../../",
            pages=[(1, "../../"), (2, None), (3, "../3/")],
            next_href="../3/",
            root_img=_img_html(srcset, marker, src),
        )
        page3_nav = _nav_html(
            prev_href="../2/",
            pages=[(1, "../../"), (2, "../2/"), (3, None)],
            next_href=None,
        )

    entry_cards = (
        '<article class="maatlog-post-card" data-maatlog-component="post-card"'
        ' data-slug="page-one">'
        '<h2 class="maatlog-post-card-title"><a href="#page-one">Page one</a></h2>'
        f'<p class="maatlog-post-card-excerpt">{html.escape(TALL_EXCERPT)}</p>'
        "</article>"
    )
    page2_cards = _card_html("page-two", "Page two", srcset, marker, src)
    page3_cards = _card_html("page-three", "Page three", srcset, marker, src)

    for path, title, cards, nav in (
        (entry_path, "Blog", entry_cards, entry_nav),
        (page2_path, "Blog page 2", page2_cards, page2_nav),
        (page3_path, "Blog page 3", page3_cards, page3_nav),
    ):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(_page_html(title, cards, nav), encoding="utf-8")

    _write_local_images(root, [page2_path.parent, page3_path.parent], srcset, src)
    return entry_url
