# MaatLog MVP 05: Atom and HTML Metadata Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 全体・4分類 Atom、canonical／external URL、HTML head、feed discovery を公開対象だけから生成する。

**Architecture:** `urls.py` が Builder URI と `html_baseurl` からURL modelを作り、`feeds.py` が immutable feed projection を標準ライブラリ XML へ直列化する。`html-page-context` は内部投稿の描画済み body fragment を build-local cache へ集め、`build-finished` は全 feed を一時 file へ検証後に置換する。

**Tech Stack:** Sphinx HTML events、`urllib.parse`、`xml.etree.ElementTree`、RFC 3339 datetime、pytest

## Global Constraints

- feed 有効時は valid absolute `html_baseurl` を必須にする。
- feed ID／entry ID／canonical／external／page URL を混同しない。
- 外部掲載投稿は excerpt と外部 link だけを MaatLog page／feedへ出す。
- Atom本文は Sphinx HTML writer の出力を再利用し、別 parser を持たない。
- XML は UTF-8、決定論的、MaatLog 所有 path だけへ atomic replace する。

## File Map

- `src/maatlog/urls.py`: base URL validation、page／canonical／external model、URL absolute化
- `src/maatlog/feeds.py`: feed／entry projection、XML serialization
- `src/maatlog/html_metadata.py`: body cache、post head context、feed links
- `src/maatlog/outputs.py`: feed staging／manifest cleanup の拡張
- `src/maatlog/extension.py`: HTML lifecycle wiring
- `tests/unit/test_urls.py`: URL validation／join／absolute化
- `tests/unit/test_feeds.py`: Atom semantics／determinism
- `tests/integration/test_atom.py`: html／dirhtml／classification feeds
- `tests/integration/test_html_metadata.py`: canonical／external／discovery

---

### Task 1: Base URL と投稿 URL model

**Files:**
- Create: `src/maatlog/urls.py`
- Create: `tests/unit/test_urls.py`

**Interfaces:**
- Consumes: `html_baseurl`、Builder target URI、Post metadata。
- Produces: `PostUrls`、`validate_baseurl()`、`absolute_page_url()`、`absolutize_fragment_urls()`。

- [ ] **Step 1: URL rule の failing test を書く**

```python
@pytest.mark.parametrize("url", ["", "/docs", "ftp://example.com", "https://u:p@example.com", "https://example.com/#x"])
def test_invalid_feed_baseurl(url):
    with pytest.raises(MaatlogBuildError, match="maatlog.feed.baseurl-required"):
        validate_baseurl(url)


def test_post_url_roles():
    urls = post_urls(
        page_url="https://example.com/blog/post/",
        canonical=None,
        external="https://publisher.example/article",
    )
    assert urls.canonical_url == "https://example.com/blog/post/"
    assert urls.primary_url == "https://publisher.example/article"
```

fragment-only、relative `href`／`src`、`mailto`／`tel`／`data` passthrough も test する。

- [ ] **Step 2: URL test が missing module で失敗することを確認する**

Run: `uv run pytest tests/unit/test_urls.py -v`

Expected: FAIL。

- [ ] **Step 3: typed URL model と absolute化を実装する**

```python
@dataclass(frozen=True, slots=True)
class PostUrls:
    page_url: str
    canonical_url: str
    external_url: str | None
    primary_url: str


def post_urls(page_url: str, canonical: str | None, external: str | None) -> PostUrls:
    return PostUrls(page_url, canonical or page_url, external, external or page_url)
```

HTML fragment absolute化は parser で element の `href`／`src` 属性だけを書き換え、string replacement を使わない。userinfo を診断前に redact する。

- [ ] **Step 4: URL test を通す**

Run: `uv run pytest tests/unit/test_urls.py -v`

Expected: PASS。

- [ ] **Step 5: URL model を commit する**

```bash
git add src/maatlog/urls.py tests/unit/test_urls.py
git commit -m "feat: resolve MaatLog public URLs"
```

### Task 2: Atom projection と deterministic XML

**Files:**
- Create: `src/maatlog/feeds.py`
- Create: `tests/unit/test_feeds.py`

**Interfaces:**
- Consumes: project metadata、`PostView`、`PostUrls`、body fragments、feed URL、archive URL。
- Produces: `AtomFeed`、`AtomEntry`、`serialize_atom(feed) -> bytes`。

- [ ] **Step 1: empty／internal／external feed の failing test を書く**

```python
def test_external_entry_uses_excerpt_not_source_body():
    entry = atom_entry(external_post(), urls=external_urls(), body_html="private body")
    xml = serialize_atom(atom_feed(entries=(entry,)))
    assert b"Summary" in xml
    assert b"private body" not in xml
    assert b'rel="related"' in xml


def test_atom_is_byte_deterministic(feed):
    assert serialize_atom(feed) == serialize_atom(feed)
```

namespace、feed id、self／alternate、updated、author fallback、分類 category、limit、0件の build time も test する。

- [ ] **Step 2: Atom test が missing types で失敗することを確認する**

Run: `uv run pytest tests/unit/test_feeds.py -v`

Expected: FAIL。

- [ ] **Step 3: feed value と serializer を実装する**

```python
ATOM = "http://www.w3.org/2005/Atom"


@dataclass(frozen=True, slots=True)
class AtomCategory:
    term: str
    label: str
    scheme: str


@dataclass(frozen=True, slots=True)
class AtomEntry:
    identifier: str
    title: str
    published: datetime
    alternate_url: str
    related_url: str | None
    authors: tuple[str, ...]
    categories: tuple[AtomCategory, ...]
    summary: str | None
    content_html: str


@dataclass(frozen=True, slots=True)
class AtomFeed:
    identifier: str
    title: str
    updated: datetime
    self_url: str
    alternate_url: str
    author: str
    generator: str
    entries: tuple[AtomEntry, ...]
```

`ElementTree.register_namespace("", ATOM)` を使い、sequence は published order、attribute insertion order は固定する。datetime はUTCへ正規化せず元 offset を保持した RFC 3339、microseconds は入力にある場合だけ保持する。

- [ ] **Step 4: Atom unit test を通す**

Run: `uv run pytest tests/unit/test_feeds.py -v`

Expected: PASS and XML parses with namespace-aware parser。

- [ ] **Step 5: Atom projection を commit する**

```bash
git add src/maatlog/feeds.py tests/unit/test_feeds.py
git commit -m "feat: serialize MaatLog Atom feeds"
```

### Task 3: HTML body capture、canonical、feed discovery

**Files:**
- Create: `src/maatlog/html_metadata.py`
- Modify: `src/maatlog/views.py`
- Modify: `src/maatlog/extension.py`
- Modify: `src/maatlog/themes/maatlog-base/maatlog/post.html`
- Modify: `src/maatlog/themes/maatlog-base/maatlog/components/feed-links.html`
- Create: `tests/integration/test_html_metadata.py`

**Interfaces:**
- Consumes: `html-page-context` pagename／templatename／context／doctree。
- Produces: build-local `BodyFragmentCache`、`FeedLinkView`、canonical／discovery context。

- [ ] **Step 1: internal／external HTML metadata の failing test を書く**

```python
def test_internal_post_head(make_sphinx):
    page = make_sphinx(files=INTERNAL_POST, builder="html", html_baseurl="https://example.com/").build().html("post.html")
    assert page.select_one('link[rel="canonical"]')["href"] == "https://example.com/post.html"
    assert page.select_one('link[type="application/atom+xml"]')
    assert not page.select('meta[property^="og:"]')
    assert not page.select('meta[name^="twitter:"]')


def test_external_post_only_renders_summary(make_sphinx):
    page = make_sphinx(files=EXTERNAL_POST, builder="html", html_baseurl="https://example.com/").build().html("post.html")
    assert "Summary" in page.text
    assert "Hidden local body" not in page.text
```

- [ ] **Step 2: canonical／external assertion が失敗することを確認する**

Run: `uv run pytest tests/integration/test_html_metadata.py -v`

Expected: FAIL because head／external behavior is not wired。

- [ ] **Step 3: build-local cache と template head を実装する**

```python
@dataclass(slots=True)
class BodyFragmentCache:
    by_docname: dict[str, str] = field(default_factory=dict)


def on_html_page_context(app, pagename, templatename, context, doctree):
    post = app.env.get_domain("maatlog").post_for_docname(pagename)
    if post is None:
        return None
    if post.external_url is None:
        app._maatlog_body_cache.by_docname[pagename] = context["body"]
    context["maatlog"] = as_template_mapping(build_post_context(post, app))
    return "maatlog/post.html"
```

cache は application instance の build-local state とし environment pickle へ入れない。base template は canonical と `FeedLinkView` を `<link rel="alternate">` で出力する。

- [ ] **Step 4: HTML metadata test を通す**

Run: `uv run pytest tests/integration/test_html_metadata.py tests/integration/test_themes.py -v`

Expected: PASS。

- [ ] **Step 5: HTML metadata を commit する**

```bash
git add src/maatlog/html_metadata.py src/maatlog/views.py src/maatlog/extension.py src/maatlog/themes/maatlog-base tests/integration/test_html_metadata.py
git commit -m "feat: expose MaatLog HTML metadata"
```

### Task 4: 全体／分類 feed writer と stale cleanup

**Files:**
- Modify: `src/maatlog/feeds.py`
- Modify: `src/maatlog/outputs.py`
- Modify: `src/maatlog/extension.py`
- Create: `tests/integration/test_atom.py`
- Modify: `tests/integration/test_stale_outputs.py`

**Interfaces:**
- Consumes: Domain archives、body cache、`html_baseurl`、feed config、output manifest。
- Produces: `project_feeds()`、`write_feeds_after_success()`、全体／4分類 XML。

- [ ] **Step 1: html／dirhtml、limit、disabled、stale feed の failing test を書く**

```python
@pytest.mark.parametrize("builder", ["html", "dirhtml"])
def test_global_and_taxonomy_feeds(make_sphinx, builder):
    result = make_sphinx(files=FEED_PROJECT, builder=builder, html_baseurl="https://example.com/docs/").build()
    for path in ("blog/atom.xml", "blog/tag/sphinx/atom.xml", "blog/month/2026-08/atom.xml"):
        assert result.path(path).exists()
        assert parse_atom(result.path(path)).entries_only_published


def test_disabled_feeds_write_nothing(make_sphinx):
    result = make_sphinx(files=FEED_PROJECT, maatlog_generate_feeds=False).build()
    assert not list(result.outdir.rglob("atom.xml"))
```

- [ ] **Step 2: feed files missing で失敗することを確認する**

Run: `uv run pytest tests/integration/test_atom.py -v`

Expected: FAIL。

- [ ] **Step 3: projection、staging、atomic replace を実装する**

```python
def write_feeds_after_success(app: Sphinx, exception: Exception | None) -> None:
    if exception is not None or not feeds_enabled(app):
        return
    projections = project_feeds(app.env.get_domain("maatlog"), app)
    staged = stage_all_xml(app.outdir, projections)
    validate_all_xml(staged)
    replace_all(staged)
    cleanup_stale_owned_outputs(app.outdir, old_manifest(app, owner="feeds"), current_paths(projections))
    store_manifest(app, owner="feeds", paths=current_paths(projections))
```

全体 feed は0件でも作る。分類 feed は公開投稿1件以上かつ configured axis のみ。すべての stage と XML parse が成功するまで既存 feed／manifest を変更しない。feed writer は `generated_outputs["feeds"]` だけを更新し、`generated_outputs["pages"]` を参照・変更しない。

- [ ] **Step 4: Atom、incremental、parallel test と品質 gate を通す**

Run: `uv run pytest tests/unit/test_urls.py tests/unit/test_feeds.py tests/integration/test_atom.py tests/integration/test_html_metadata.py tests/integration/test_stale_outputs.py tests/integration/test_parallel.py -v && uv run ruff check src tests && uv run mypy`

Expected: PASS。serial／parallel XML bytes が一致する。

- [ ] **Step 5: feed generation を commit する**

```bash
git add src/maatlog/feeds.py src/maatlog/outputs.py src/maatlog/extension.py tests/integration/test_atom.py tests/integration/test_stale_outputs.py
git commit -m "feat: generate MaatLog Atom feeds"
```
