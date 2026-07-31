# MaatLog MVP 04: Archives, Lists, and Navigation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 全投稿・4分類 archive、pagination、埋め込み一覧、newer／older、sidebar を `html`／`dirhtml` で生成する。

**Architecture:** `archives.py` は公開スナップショットから immutable page projection を作り、`html-collect-pages` が template context を Sphinx へ渡す。`directives.py` は同じ filter 関数を doctree node に投影し、`outputs.py` は成功 build 後だけ MaatLog 所有 stale page を安全に除去する。

**Tech Stack:** Sphinx `html-collect-pages`／`html-page-context`、Docutils directive／nodes、Jinja views、pytest

## Global Constraints

- URI は Builder API から取得し、`.html` や末尾 slash を推測しない。
- 公開対象スナップショット以外から一覧・件数・navigation を作らない。
- filter は同一軸 OR、異軸 AND、順序固定。
- page number は1-origin、page 1 alias を作らない。
- MaatLog manifest 外の出力と source document 出力を削除しない。

## File Map

- `src/maatlog/archives.py`: filter、pagination、archive page projection
- `src/maatlog/directives.py`: `maatlog:post-list` と HTML／non-HTML node visitors
- `src/maatlog/navigation.py`: newer／older、sidebar taxonomy views
- `src/maatlog/outputs.py`: generated output manifest と safe stale cleanup
- `src/maatlog/extension.py`: page collector、directive、node、build-finished wiring
- `tests/unit/test_archives.py`: filter／pagination／docnames
- `tests/unit/test_navigation.py`: neighbors／sidebar
- `tests/integration/test_archives.py`: html／dirhtml pages
- `tests/integration/test_post_list.py`: directive
- `tests/integration/test_stale_outputs.py`: manifest cleanup

---

### Task 1: Archive projection、docname、pagination

**Files:**
- Create: `src/maatlog/archives.py`
- Create: `tests/unit/test_archives.py`

**Interfaces:**
- Consumes: `DomainIndex.published`、taxonomy membership、root、page size、Plan 02 の `references.archive_docname()`。
- Produces: `ArchiveKey`、`ArchivePage`、`project_archives()`、`filter_posts()`。

- [ ] **Step 1: docname／OR-AND／pagination の failing test を書く**

```python
def test_archive_docnames():
    assert archive_docname("blog", None, None, 1) == "blog"
    assert archive_docname("blog", TaxonomyAxis.TAG, "sphinx", 2) == "blog/tag/sphinx/page/2"


def test_filters_or_within_axis_and_across_axes(posts):
    result = filter_posts(posts, PostFilter(tags=("sphinx", "python"), authors=("alice",)))
    assert [post.slug for post in result] == ["both", "sphinx-only", "python-only"]


def test_page_one_has_no_alias(posts):
    pages = paginate(posts, page_size=2)
    assert [page.number for page in pages] == [1, 2, 3]
    assert pages[0].docname_suffix == ""
```

- [ ] **Step 2: archive unit test が missing module で失敗することを確認する**

Run: `uv run pytest tests/unit/test_archives.py -v`

Expected: FAIL。

- [ ] **Step 3: immutable projection functions を実装する**

```python
@dataclass(frozen=True, slots=True)
class PostFilter:
    tags: tuple[str, ...] = ()
    categories: tuple[str, ...] = ()
    authors: tuple[str, ...] = ()
    month: str | None = None


@dataclass(frozen=True, slots=True)
class ArchiveKey:
    axis: TaxonomyAxis | None
    value: str | None
    label: str


@dataclass(frozen=True, slots=True)
class PageSlice:
    number: int
    total_pages: int
    posts: tuple[Post, ...]

    @property
    def docname_suffix(self) -> str:
        return "" if self.number == 1 else f"/page/{self.number}"


@dataclass(frozen=True, slots=True)
class ArchivePage:
    key: ArchiveKey
    docname: str
    number: int
    total_pages: int
    posts: tuple[Post, ...]
    total_posts: int


def paginate(posts: Sequence[Post], page_size: int) -> tuple[PageSlice, ...]:
    if not posts:
        return (PageSlice(1, 1, ()),)
    total = ceil(len(posts) / page_size)
    return tuple(PageSlice(number, total, tuple(posts[(number - 1) * page_size:number * page_size])) for number in range(1, total + 1))
```

全体 archive は0件でも作り、taxonomy／month archive は0件なら作らない。source／known docname collision は全生成 docname 確定後に集約診断する。

- [ ] **Step 4: archive unit test を通す**

Run: `uv run pytest tests/unit/test_archives.py -v`

Expected: PASS。

- [ ] **Step 5: archive projection を commit する**

```bash
git add src/maatlog/archives.py tests/unit/test_archives.py
git commit -m "feat: project MaatLog archive pages"
```

### Task 2: `html-collect-pages` と Builder URI

**Files:**
- Modify: `src/maatlog/extension.py`
- Modify: `src/maatlog/views.py`
- Create: `tests/integration/test_archives.py`

**Interfaces:**
- Consumes: `project_archives()`、Theme API views、Sphinx HTML Builder。
- Produces: `collect_archive_pages(app) -> Iterator[tuple[str, dict, str]]`。

- [ ] **Step 1: html／dirhtml の failing integration test を書く**

```python
@pytest.mark.parametrize(
    ("builder", "expected"),
    [("html", "blog/tag/sphinx.html"), ("dirhtml", "blog/tag/sphinx/index.html")],
)
def test_archive_uses_builder_uri(make_sphinx, builder, expected):
    result = make_sphinx(files=MULTIPAGE_PROJECT, builder=builder).build()
    assert result.path(expected).exists()
    assert result.html(expected).select_one(".maatlog-pagination")
```

- [ ] **Step 2: archive output missing で失敗することを確認する**

Run: `uv run pytest tests/integration/test_archives.py -v`

Expected: FAIL because generated pages do not exist。

- [ ] **Step 3: page collector と view conversion を実装する**

```python
def collect_archive_pages(app: Sphinx):
    domain = app.env.get_domain("maatlog")
    for page in domain.archive_pages:
        yield (
            page.docname,
            {"maatlog": as_template_mapping(archive_context(page, app.builder, domain))},
            "maatlog/archive.html",
        )
```

pagination URL と card URL は `builder.get_relative_uri(page.docname, target_docname)`、画像 URL は Sphinx image mapping から取得する。collector は Domain data を変更しない。

- [ ] **Step 4: html／dirhtml archive test を通す**

Run: `uv run pytest tests/integration/test_archives.py -v`

Expected: PASS。全 link に builder 別の期待 URI が入る。

- [ ] **Step 5: page collector を commit する**

```bash
git add src/maatlog/extension.py src/maatlog/views.py tests/integration/test_archives.py
git commit -m "feat: render MaatLog archive pages"
```

### Task 3: `post-list` directive、newer／older、sidebar

**Files:**
- Create: `src/maatlog/directives.py`
- Create: `src/maatlog/navigation.py`
- Modify: `src/maatlog/extension.py`
- Modify: `src/maatlog/views.py`
- Create: `tests/unit/test_navigation.py`
- Create: `tests/integration/test_post_list.py`

**Interfaces:**
- Consumes: shared `PostFilter`／`filter_posts()`、published sequence、Builder。
- Produces: `PostListDirective`、`post_list` node、`neighbors()`、`taxonomy_navigation()`。

- [ ] **Step 1: directive filter と navigation の failing test を書く**

```python
def test_neighbors_skip_unpublished(published_posts):
    newer, older = neighbors(published_posts, "middle")
    assert newer.slug == "new"
    assert older.slug == "old"


def test_post_list_filters_and_limits(make_sphinx):
    result = make_sphinx(files=POST_LIST_PROJECT, builder="html").build()
    cards = result.html("index.html").select(".maatlog-post-list .maatlog-post-card")
    assert [card["data-slug"] for card in cards] == ["first", "second"]
```

non-HTML builder の標準 bullet list、0件、unknown option、不正 limit／month／ID も test する。

- [ ] **Step 2: directive unknown で失敗することを確認する**

Run: `uv run pytest tests/unit/test_navigation.py tests/integration/test_post_list.py -v`

Expected: FAIL or warning for unknown directive。

- [ ] **Step 3: directive と navigation を実装する**

```python
class PostListDirective(SphinxDirective):
    has_content = False
    option_spec = {
        "tags": comma_separated_ids,
        "categories": comma_separated_ids,
        "authors": comma_separated_ids,
        "month": month_value,
        "limit": positive_int,
    }

    def run(self) -> list[nodes.Node]:
        return [post_list("", filter=PostFilter.from_options(self.options), source=self.env.docname)]
```

HTML visitor は shared post-card template を render し、text／LaTeX visitor は standard bullet list と `pending_xref` を生成する。`neighbors()` は published tuple の index-1 を newer、index+1 を older にする。sidebar は公開件数のみ集計する。

- [ ] **Step 4: directive／navigation test を通す**

Run: `uv run pytest tests/unit/test_navigation.py tests/integration/test_post_list.py tests/integration/test_archives.py -v`

Expected: PASS。

- [ ] **Step 5: list と navigation を commit する**

```bash
git add src/maatlog/directives.py src/maatlog/navigation.py src/maatlog/extension.py src/maatlog/views.py tests/unit/test_navigation.py tests/integration/test_post_list.py
git commit -m "feat: add MaatLog lists and navigation"
```

### Task 4: Generated page manifest と safe stale cleanup

**Files:**
- Create: `src/maatlog/outputs.py`
- Modify: `src/maatlog/domain.py`
- Modify: `src/maatlog/extension.py`
- Create: `tests/integration/test_stale_outputs.py`

**Interfaces:**
- Consumes: previous／current relative output manifest、outdir、Builder output filename API。
- Produces: `GeneratedOutputManifest(owner="pages", paths=...)`、`commit_generated_outputs()`。

- [ ] **Step 1: page count 縮小と unsafe path の failing test を書く**

```python
def test_stale_owned_page_is_removed_after_success(project):
    project.build(page_size=1)
    stale = project.outdir / "blog/page/3.html"
    assert stale.exists()
    project.build(page_size=10, reuse_environment=True)
    assert not stale.exists()


def test_unowned_file_is_never_removed(project):
    keep = project.outdir / "keep.html"
    keep.write_text("user", encoding="utf-8")
    project.build(page_size=10, reuse_environment=True)
    assert keep.read_text(encoding="utf-8") == "user"
```

- [ ] **Step 2: stale file が残って test 失敗することを確認する**

Run: `uv run pytest tests/integration/test_stale_outputs.py -v`

Expected: FAIL because stale owned page remains。

- [ ] **Step 3: output manifest cleanup を実装する**

```python
def safe_owned_path(outdir: Path, relative: PurePosixPath) -> Path:
    if relative.is_absolute() or ".." in relative.parts:
        raise output_unsafe(relative)
    candidate = outdir.joinpath(*relative.parts)
    if candidate.is_symlink() or not candidate.resolve().is_relative_to(outdir.resolve()):
        raise output_unsafe(relative)
    return candidate
```

`build-finished(exception is None)` だけで `generated_outputs["pages"]` の `old - current` を削除し、すべて成功後に current page manifest を environment へ保存する。`generated_outputs["feeds"]` は参照・変更しない。source doc output は manifest へ追加しない。実装中に `archive_docname()` を複製せず、Plan 02 の関数を import する。

- [ ] **Step 4: Plan 04 全 test と増分 test を通す**

Run: `uv run pytest tests/unit/test_archives.py tests/unit/test_navigation.py tests/integration/test_archives.py tests/integration/test_post_list.py tests/integration/test_stale_outputs.py tests/integration/test_incremental.py -v`

Expected: PASS。

- [ ] **Step 5: stale cleanup を commit する**

```bash
git add src/maatlog/outputs.py src/maatlog/domain.py src/maatlog/extension.py tests/integration/test_stale_outputs.py
git commit -m "feat: clean stale MaatLog archive pages"
```
