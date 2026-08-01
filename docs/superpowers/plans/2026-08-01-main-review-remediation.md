# Main Review Remediation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Preserve MaatLog's declared parallel-write contract while fixing missing Atom bodies, missing representative images, unsafe stale deletion, and the confirmed smaller review findings.

**Architecture:** Replace the process-local feed body cache with a build-local, docname-keyed file store shared by Sphinx writer processes, and register representative images on the master process at `write-started`. Keep output cleanup, Theme API, and metadata schemas backward compatible; address the remaining findings through focused template, ordering, version, and documentation changes.

**Tech Stack:** Python 3.14, Sphinx 9.1 events and HTML builders, Pydantic diagnostics, Jinja2 templates, pytest, Ruff, Pyright.

## Global Constraints

- Keep `parallel_read_safe=True` and `parallel_write_safe=True`.
- Keep Theme API version `1.0`; do not add or rename public context fields.
- Keep fragment-only URL absolutization, taxonomy ID fields, partial-HTML fallback, and empty-directory behavior unchanged.
- Do not add runtime dependencies.
- Use separate outdir and doctreedir trees when comparing serial and parallel artifacts.
- Every behavioral fix starts with a regression test and is committed independently.
- Preserve unrelated worktree changes if any appear during execution.

---

## File Map

- `src/maatlog/html_metadata.py`: build-local body-fragment store lifecycle and atomic record I/O.
- `src/maatlog/extension.py`: `write-started` wiring, ordered output finalization, fragment-store cleanup, and shared package version use.
- `src/maatlog/feeds.py`: read internal bodies from the shared store and enforce missing-body failure.
- `src/maatlog/views.py`: master-process registration of every representative image.
- `src/maatlog/outputs.py`: reject symlinks in every owned-path component.
- `src/maatlog/version.py`: single package-version source.
- `src/maatlog/themes/maatlog-base/maatlog/components/post-card.html`: decorative representative image markup.
- `src/maatlog/themes/maatlog-base/static/maatlog.css`: base card-image containment.
- `src/maatlog/themes/maatlog-default/static/maatlog.css`: default card-image layout.
- `docs/authoring.rst`: MyST YAML implicit-typing guidance.
- `tests/integration/test_atom.py`: independent serial/parallel Atom regression.
- `tests/integration/test_html_metadata.py`: feed-backed incremental body assertions and store cleanup.
- `tests/integration/test_images.py`: serial/parallel unpublished-image regression and official card rendering.
- `tests/integration/test_stale_outputs.py`: intermediate symlink cases.
- `tests/unit/test_feeds.py`: existing pure feed projection regression coverage.
- `tests/acceptance/test_distribution.py`: package-version consistency and authoring-doc contract.

### Task 1: Process-shared Atom body fragments

**Files:**
- Modify: `src/maatlog/html_metadata.py`
- Modify: `src/maatlog/extension.py`
- Modify: `src/maatlog/feeds.py`
- Modify: `tests/integration/test_atom.py`
- Modify: `tests/integration/test_html_metadata.py`
- Modify: `tests/test_extension.py`

**Interfaces:**
- Produces: `BODY_FRAGMENT_DIRNAME: Final[str]`, `prepare_body_fragment_store(app: Sphinx, builder: Builder) -> None`, `write_body_fragment(app: Sphinx, docname: str, body_html: str) -> None`, `read_body_fragment(app: Sphinx, docname: str) -> str`, `cleanup_body_fragment_store(app: Sphinx) -> None`, and `finalize_generated_outputs(app: Sphinx, exception: Exception | None) -> None`.
- Consumes: Sphinx `write-started`, `html-page-context`, and `build-finished` ordering; `MaatlogConfig.generate_feeds`; existing `maatlog.feed.render-failed` diagnostic boundary.
- Removes: `BodyFragmentCache`, `body_fragment_cache()`, `_BODY_CACHE_ATTR`, and their process-local assumptions.

- [ ] **Step 1: Replace the false-positive parallel test with independent builds**

Add a project containing multiple internal posts and all taxonomy axes to `tests/integration/test_atom.py`. Build it through two different `SphinxProject` instances so the results cannot point at the same output files:

```python
PARALLEL_FEED_PROJECT = {
    f"post-{i:02d}.rst": f""":maatlog-post: true
:maatlog-slug: parallel-{i:02d}
:maatlog-published-at: 2026-07-{i + 1:02d}T00:00:00Z
:maatlog-tags: shared
:maatlog-categories: engineering
:maatlog-authors: alice

Parallel {i}
==========

Parallel body marker {i}.
"""
    for i in range(8)
}


def test_parallel_atom_bytes_match_serial(make_project: ProjectFactory) -> None:
    config = {"html_baseurl": "https://example.com/docs/"}
    serial = make_project(files=PARALLEL_FEED_PROJECT, config=config).build(parallel=1)
    parallel = make_project(files=PARALLEL_FEED_PROJECT, config=config).build(parallel=4)

    relatives = (
        "blog/atom.xml",
        "blog/tag/shared/atom.xml",
        "blog/category/engineering/atom.xml",
        "blog/author/alice/atom.xml",
        "blog/month/2026-07/atom.xml",
    )
    for relative in relatives:
        assert serial.path(relative).read_bytes() == parallel.path(relative).read_bytes()

    parallel_xml = parallel.path("blog/atom.xml").read_text(encoding="utf-8")
    for i in range(8):
        assert f"Parallel body marker {i}." in parallel_xml
```

Update `tests/integration/test_html_metadata.py` to stop importing `body_fragment_cache` and delete the cache-only assertions from `test_internal_post_head()` and `test_external_post_only_renders_summary()`. Their page-level assertions remain unchanged. Change the incremental test to use a build time after both posts are published and prove both bodies are present after an unchanged rebuild:

```python
def test_feed_bodies_are_complete_on_unchanged_incremental_rebuild(
    make_project: ProjectFactory,
) -> None:
    project = make_project(
        files=TWO_INTERNAL_POSTS,
        source_date_epoch="1788307200",
        config={"html_baseurl": "https://example.com/", "maatlog_generate_feeds": True},
    )
    project.build(reuse_environment=False)
    second = project.build(reuse_environment=True)
    atom = second.path("blog/atom.xml").read_text(encoding="utf-8")
    assert "Alpha body fragment for feeds." in atom
    assert "Beta body fragment for feeds." in atom
```

- [ ] **Step 2: Run the focused tests and confirm the independent parallel build fails**

Run:

```bash
uv run pytest tests/integration/test_atom.py::test_parallel_atom_bytes_match_serial tests/integration/test_html_metadata.py -v
```

Expected: the parallel Atom comparison fails because parallel entries have empty content; the rewritten serial and incremental metadata assertions otherwise pass.

- [ ] **Step 3: Implement deterministic fragment record paths and diagnostics**

In `src/maatlog/html_metadata.py`, replace the in-memory cache with these concrete structures. Use compact JSON only as an internal record envelope; HTML remains an opaque UTF-8 string:

```python
import hashlib
import json
import os
import shutil
import tempfile
from pathlib import Path
from typing import Final

from sphinx.builders import Builder

BODY_FRAGMENT_DIRNAME: Final[str] = "maatlog_body_fragments"


def _body_fragment_dir(app: Sphinx) -> Path:
    return Path(app.doctreedir) / BODY_FRAGMENT_DIRNAME


def _body_fragment_digest(docname: str) -> str:
    return hashlib.sha256(docname.encode("utf-8")).hexdigest()


def _body_fragment_path(app: Sphinx, docname: str) -> Path:
    return _body_fragment_dir(app) / f"{_body_fragment_digest(docname)}.json"


def _body_fragment_error(message: str, docname: str, value: str) -> MaatlogBuildError:
    return MaatlogBuildError(
        [
            Diagnostic(
                code="maatlog.feed.render-failed",
                message=message,
                field="body_html",
                value=value,
                expected=f"one valid rendered body record for internal post {docname!r}",
            )
        ]
    )
```

Add the lifecycle and atomic I/O functions:

```python
def prepare_body_fragment_store(app: Sphinx, builder: Builder) -> None:
    del builder
    if not discovery_feeds_enabled(app):
        return
    root = _body_fragment_dir(app)
    try:
        shutil.rmtree(root)
    except FileNotFoundError:
        pass
    except OSError as exc:
        raise _body_fragment_error("Failed to reset rendered body store", "*", type(exc).__name__) from exc
    try:
        root.mkdir(parents=True, exist_ok=False)
    except OSError as exc:
        raise _body_fragment_error("Failed to create rendered body store", "*", type(exc).__name__) from exc


def write_body_fragment(app: Sphinx, docname: str, body_html: str) -> None:
    root = _body_fragment_dir(app)
    target = _body_fragment_path(app, docname)
    try:
        fd, temp_name = tempfile.mkstemp(dir=root, prefix=f".{target.stem}-", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                json.dump({"docname": docname, "body_html": body_html}, stream, ensure_ascii=False)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temp_name, target)
        except BaseException:
            Path(temp_name).unlink(missing_ok=True)
            raise
    except (OSError, TypeError, ValueError) as exc:
        raise _body_fragment_error("Failed to store rendered post body", docname, type(exc).__name__) from exc


def read_body_fragment(app: Sphinx, docname: str) -> str:
    target = _body_fragment_path(app, docname)
    try:
        record = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise _body_fragment_error("Rendered post body is missing or unreadable", docname, type(exc).__name__) from exc
    if (
        not isinstance(record, dict)
        or record.get("docname") != docname
        or not isinstance(record.get("body_html"), str)
    ):
        raise _body_fragment_error("Rendered post body record is invalid", docname, repr(record))
    return cast(str, record["body_html"])


def cleanup_body_fragment_store(app: Sphinx) -> None:
    try:
        shutil.rmtree(_body_fragment_dir(app))
    except FileNotFoundError:
        return
    except OSError as exc:
        raise _body_fragment_error("Failed to remove rendered body store", "*", type(exc).__name__) from exc
```

Keep imports sorted and reuse the existing `cast`, `Diagnostic`, and `MaatlogBuildError` imports rather than duplicating them.

- [ ] **Step 4: Wire body capture and feed reads to the store**

Change `capture_internal_body()` so only feed-enabled full HTML builds persist body records:

```python
if body_html is not None and discovery_feeds_enabled(app):
    write_body_fragment(app, pagename, body_html)
return body_html
```

Update `force_post_docs_outdated_for_feeds()` docstrings to refer to the build-local fragment store, not `BodyFragmentCache`. In `src/maatlog/extension.py`, import and connect the setup callback before page writes:

```python
from .html_metadata import prepare_body_fragment_store

# inside setup()
app.connect("write-started", prepare_body_fragment_store)
```

Remove `body_fragment_cache` from `_initialize_html_metadata()`; that handler should only call `ensure_feed_baseurl(app)` for full HTML builders.

In `project_feeds()` replace the cache lookup with a required read for internal posts:

```python
from .html_metadata import read_body_fragment

def entries_for(posts: Sequence[Post]) -> tuple[AtomEntry, ...]:
    return tuple(
        _atom_entry_for_post(
            app,
            post,
            tag_labels=tag_labels,
            category_labels=category_labels,
            author_labels=author_labels,
            body_html=None if post.external_url is not None else read_body_fragment(app, post.docname),
        )
        for post in posts
    )
```

Keep `write_feeds_after_success()` focused on feeds. In `src/maatlog/extension.py`, add a single finalizer that preserves the required page-then-feed order and guarantees cleanup even when page cleanup itself fails:

```python
def finalize_generated_outputs(app: Sphinx, exception: Exception | None) -> None:
    output_failed = False
    try:
        commit_page_outputs(app, exception)
        write_feeds_after_success(app, exception)
    except BaseException:
        output_failed = True
        raise
    finally:
        try:
            cleanup_body_fragment_store(app)
        except MaatlogBuildError as cleanup_error:
            if exception is not None or output_failed:
                logger.warning("%s", cleanup_error, type="maatlog", subtype="feed.cleanup-failed")
            else:
                raise
```

Add `logger = logging.getLogger(__name__)` using `sphinx.util.logging`. Replace the two current registrations:

```python
app.connect("build-finished", commit_page_outputs)
app.connect("build-finished", write_feeds_after_success)
```

with:

```python
app.connect("build-finished", finalize_generated_outputs)
```

This keeps page ownership current before feed ownership is persisted and makes the fragment-store `finally` cover both operations.

Update `tests/test_extension.py` to import `finalize_generated_outputs` and `prepare_body_fragment_store`, remove the now-unused direct handler imports, and expect this tail of the registration list:

```python
        "html-page-context",
        "write-started",
        "build-finished",
        "build-finished",
    ]
assert app.connect.call_args_list[14] == (("write-started", prepare_body_fragment_store), {})
assert app.connect.call_args_list[15] == (("build-finished", finalize_generated_outputs), {})
assert app.connect.call_args_list[16] == (("build-finished", cleanup_sources), {})
```

- [ ] **Step 5: Add store-removal assertions and run the focused suite**

After each serial and parallel build in the regression test, assert:

```python
from maatlog.html_metadata import BODY_FRAGMENT_DIRNAME

assert not (Path(serial.app.doctreedir) / BODY_FRAGMENT_DIRNAME).exists()
assert not (Path(parallel.app.doctreedir) / BODY_FRAGMENT_DIRNAME).exists()
```

Also add direct missing-record coverage to `tests/integration/test_html_metadata.py`:

```python
def test_missing_internal_body_record_is_fatal(make_sphinx: SphinxFactory) -> None:
    app = make_sphinx(
        files=INTERNAL_POST,
        config={"html_baseurl": "https://example.com/"},
    )
    prepare_body_fragment_store(app, app.builder)
    try:
        with pytest.raises(MaatlogBuildError) as error:
            read_body_fragment(app, "post")
        assert error.value.diagnostics[0].code == "maatlog.feed.render-failed"
    finally:
        cleanup_body_fragment_store(app)
```

Import `SphinxFactory`, `MaatlogBuildError`, and the four body-store names used by this test from their existing modules.

Run:

```bash
uv run pytest tests/integration/test_atom.py tests/integration/test_html_metadata.py -v
uv run ruff format --check src tests
uv run ruff check src tests
uv run pyright src tests
```

Expected: all commands pass; independent serial and parallel Atom bytes match and no fragment store remains.

- [ ] **Step 6: Commit the Atom body fix**

```bash
git add src/maatlog/html_metadata.py src/maatlog/extension.py src/maatlog/feeds.py tests/integration/test_atom.py tests/integration/test_html_metadata.py tests/test_extension.py
git commit -m "fix: share feed bodies across parallel writers"
```

### Task 2: Master-process representative image registration

**Files:**
- Modify: `src/maatlog/views.py`
- Modify: `src/maatlog/extension.py`
- Modify: `tests/integration/test_images.py`
- Modify: `tests/test_extension.py`

**Interfaces:**
- Produces: `register_representative_images(app: Sphinx, builder: Builder) -> None`.
- Consumes: merged `MaatlogDomain.data["posts_by_docname"]`, `env.images`, and the existing `_ensure_builder_image()` mapping behavior.

- [ ] **Step 1: Write a regression test for an unpublished worker-only image**

Append a parameterized test with enough earlier-sorting documents to keep `zz-draft` off the master warm-up document:

```python
@pytest.mark.parametrize("parallel", [1, 4])
def test_unpublished_representative_image_is_copied_in_parallel(
    make_project: ProjectFactory,
    parallel: int,
) -> None:
    files: dict[str, str | bytes] = {
        f"post-{i:02d}.rst": f""":maatlog-post: true
:maatlog-slug: post-{i:02d}
:maatlog-published-at: 2026-07-{i + 1:02d}T00:00:00Z

Post {i}
========
"""
        for i in range(8)
    }
    files["zz-draft.rst"] = """:maatlog-post: true
:maatlog-slug: image-draft
:maatlog-image: images/cover.png

Image Draft
===========
"""
    files["images/cover.png"] = b"parallel-image"

    result = make_project(files=files).build(parallel=parallel)
    post = result.app.env.get_domain("maatlog").data["posts_by_docname"]["zz-draft"]
    destination = result.app.env.images[post.image_uri][1]
    assert result.path(f"_images/{destination}").read_bytes() == b"parallel-image"
```

- [ ] **Step 2: Run the regression test and verify the parallel case fails**

Run:

```bash
uv run pytest tests/integration/test_images.py::test_unpublished_representative_image_is_copied_in_parallel -v
```

Expected: `parallel=1` passes and `parallel=4` fails because `_images/<destination>` is absent.

- [ ] **Step 3: Register all representative images at `write-started`**

Add to `src/maatlog/views.py`:

```python
def register_representative_images(app: Sphinx, builder: Builder) -> None:
    """Promote every MaatLog representative image on the master writer."""
    from .builders import is_full_html_builder

    if not is_full_html_builder(builder):
        return
    domain = app.env.get_domain("maatlog")
    posts = cast(dict[str, Post], domain.data.get("posts_by_docname", {}))
    for post in posts.values():
        if post.image_uri is not None:
            _ensure_builder_image(builder, post.image_uri)
```

Import and connect it in `src/maatlog/extension.py` after `prepare_body_fragment_store`:

```python
from .views import register_representative_images

app.connect("write-started", register_representative_images)
```

Update `tests/test_extension.py` to import `register_representative_images`. The registration tail now contains both master-process setup callbacks in this order:

```python
        "html-page-context",
        "write-started",
        "write-started",
        "build-finished",
        "build-finished",
    ]
assert app.connect.call_args_list[14] == (("write-started", prepare_body_fragment_store), {})
assert app.connect.call_args_list[15] == (("write-started", register_representative_images), {})
assert app.connect.call_args_list[16] == (("build-finished", finalize_generated_outputs), {})
assert app.connect.call_args_list[17] == (("build-finished", cleanup_sources), {})
```

- [ ] **Step 4: Run image, parallel, and type checks**

Run:

```bash
uv run pytest tests/integration/test_images.py tests/integration/test_parallel.py -v
uv run ruff format --check src tests
uv run ruff check src tests
uv run pyright src tests
```

Expected: all tests pass and both parallel modes copy the draft-only image.

- [ ] **Step 5: Commit the image registration fix**

```bash
git add src/maatlog/views.py src/maatlog/extension.py tests/integration/test_images.py tests/test_extension.py
git commit -m "fix: register representative images before parallel writes"
```

### Task 3: Reject intermediate output symlinks

**Files:**
- Modify: `src/maatlog/outputs.py`
- Modify: `tests/integration/test_stale_outputs.py`

**Interfaces:**
- Consumes and preserves: `safe_owned_path(outdir: Path, relative: PurePosixPath | str) -> Path`.
- Produces: the same `maatlog.archive.output-unsafe` error for leaf and intermediate symlinks.

- [ ] **Step 1: Add inside- and outside-outdir intermediate symlink tests**

Add:

```python
@pytest.mark.parametrize("points_outside", [False, True])
def test_commit_rejects_intermediate_directory_symlink(
    tmp_path: Path,
    points_outside: bool,
) -> None:
    outdir = tmp_path / "out"
    outdir.mkdir()
    target_dir = tmp_path / "outside" if points_outside else outdir / "real"
    target_dir.mkdir()
    victim = target_dir / "stale.html"
    victim.write_text("user-owned", encoding="utf-8")
    (outdir / "blog").symlink_to(target_dir, target_is_directory=True)

    with pytest.raises(MaatlogBuildError) as error:
        commit_generated_outputs(outdir, {"blog/stale.html"}, set())

    assert error.value.diagnostics[0].code == "maatlog.archive.output-unsafe"
    assert victim.read_text(encoding="utf-8") == "user-owned"
```

- [ ] **Step 2: Run the new test and verify the in-outdir target is deleted/fails**

Run:

```bash
uv run pytest tests/integration/test_stale_outputs.py::test_commit_rejects_intermediate_directory_symlink -v
```

Expected: the outdir-internal target case fails because no exception is raised and the victim is removed.

- [ ] **Step 3: Check every existing path component before resolution**

In `safe_owned_path()`, replace the leaf-only check with:

```python
candidate = outdir.joinpath(*rel.parts)
component = outdir
for part in rel.parts:
    component = component / part
    try:
        if component.is_symlink():
            raise output_unsafe(rel)
    except OSError as exc:
        raise output_unsafe(rel) from exc
```

Keep the existing `candidate.resolve(strict=False)` containment check after this loop. Do not delete empty parent directories or add platform-specific `dir_fd` behavior.

- [ ] **Step 4: Run stale-output and feed-output coverage**

Run:

```bash
uv run pytest tests/integration/test_stale_outputs.py tests/integration/test_atom.py -v
uv run ruff format --check src tests
uv run ruff check src tests
uv run pyright src tests
```

Expected: all commands pass; both intermediate symlink targets remain untouched.

- [ ] **Step 5: Commit the output safety fix**

```bash
git add src/maatlog/outputs.py tests/integration/test_stale_outputs.py
git commit -m "fix: reject intermediate output symlinks"
```

### Task 4: Render official decorative card images

**Files:**
- Modify: `src/maatlog/themes/maatlog-base/maatlog/components/post-card.html`
- Modify: `src/maatlog/themes/maatlog-base/static/maatlog.css`
- Modify: `src/maatlog/themes/maatlog-default/static/maatlog.css`
- Modify: `tests/integration/test_images.py`

**Interfaces:**
- Consumes: existing optional `PostCardView.image_url`.
- Produces: `.maatlog-post-card-image` with Builder-resolved `src` and `alt=""`.

- [ ] **Step 1: Add archive and embedded-list rendering assertions**

Add:

```python
def test_official_post_cards_render_decorative_image(make_project: ProjectFactory) -> None:
    files: dict[str, str | bytes] = {
        "index.rst": """Root
====

.. maatlog:post-list::

.. toctree::
   :hidden:

   post
""",
        "post.rst": """:maatlog-post: true
:maatlog-slug: pictured
:maatlog-published-at: 2026-07-01T00:00:00Z
:maatlog-image: images/cover.png

Pictured
========
""",
        "images/cover.png": b"card-image",
    }
    result = make_project(files=files).build()
    for relative in ("index.html", "blog.html"):
        image = result.html(relative).select_one("img.maatlog-post-card-image")
        assert image is not None
        assert image["alt"] == ""
        assert "_images/" in image["src"]
```

- [ ] **Step 2: Run the test and verify no card image exists**

Run:

```bash
uv run pytest tests/integration/test_images.py::test_official_post_cards_render_decorative_image -v
```

Expected: failure because `img.maatlog-post-card-image` is absent.

- [ ] **Step 3: Add conditional markup and bounded styles**

Insert immediately after the opening `<article>` in the shared card template:

```jinja2
{%- if card.image_url -%}
<img class="maatlog-post-card-image" src="{{ card.image_url|e }}" alt="" />
{%- endif -%}
```

Add to base CSS:

```css
.maatlog-post-card-image {
  display: block;
  max-width: 100%;
  height: auto;
}
```

Add to default CSS:

```css
.maatlog-post-card-image {
  width: 100%;
  height: auto;
  object-fit: contain;
}
```

Do not modify `maatlog/post.html` or add non-empty alt text inferred from metadata.

- [ ] **Step 4: Run image and theme contract suites**

Run:

```bash
uv run pytest tests/integration/test_images.py tests/integration/test_themes.py tests/acceptance/test_mvp.py -v
uv run ruff format --check src tests
uv run ruff check src tests
```

Expected: all commands pass; archive and post-list cards use empty-alt images.

- [ ] **Step 5: Commit the official-theme fix**

```bash
git add src/maatlog/themes/maatlog-base/maatlog/components/post-card.html src/maatlog/themes/maatlog-base/static/maatlog.css src/maatlog/themes/maatlog-default/static/maatlog.css tests/integration/test_images.py
git commit -m "fix: render representative images on official cards"
```

### Task 5: Remove redundant taxonomy feed sorting

**Files:**
- Modify: `src/maatlog/feeds.py`
- Modify: `tests/integration/test_atom.py`

**Interfaces:**
- Consumes: `DomainIndex.members` values in `index.published` order.
- Preserves: global and taxonomy entry ordering and `maatlog_feed_limit` behavior.

- [ ] **Step 1: Add an ordering characterization test**

Use the existing `MANY_POSTS`, whose `bulk` taxonomy includes every entry:

```python
def test_taxonomy_feed_preserves_global_published_order(make_project: ProjectFactory) -> None:
    result = make_project(
        files=MANY_POSTS,
        config={"html_baseurl": "https://example.com/", "maatlog_feed_limit": 20},
    ).build()
    global_titles = _entry_titles(_parse_atom(result.path("blog/atom.xml")))
    taxonomy_titles = _entry_titles(_parse_atom(result.path("blog/tag/bulk/atom.xml")))
    assert taxonomy_titles == global_titles
```

- [ ] **Step 2: Run the characterization test**

Run:

```bash
uv run pytest tests/integration/test_atom.py::test_taxonomy_feed_preserves_global_published_order -v
```

Expected: PASS before the refactor, proving that removal must preserve existing output.

- [ ] **Step 3: Remove the no-op sort**

Replace:

```python
ordered = tuple(posts_by_slug[slug] for slug in slugs if slug in posts_by_slug)
if not ordered:
    continue
# Members store published order as encountered; re-sort to published sequence.
ordered = tuple(sorted(ordered, key=lambda post: index.published.index(post)))
```

with:

```python
# DomainIndex.members preserves the order established by index.published.
ordered = tuple(posts_by_slug[slug] for slug in slugs if slug in posts_by_slug)
if not ordered:
    continue
```

- [ ] **Step 4: Run feed coverage and commit**

```bash
uv run pytest tests/unit/test_feeds.py tests/integration/test_atom.py -v
uv run ruff format --check src tests
uv run ruff check src tests
uv run pyright src tests
git add src/maatlog/feeds.py tests/integration/test_atom.py
git commit -m "perf: preserve taxonomy feed order without resorting"
```

Expected: all checks pass and serialized feed bytes remain unchanged.

### Task 6: Unify package version reporting

**Files:**
- Create: `src/maatlog/version.py`
- Modify: `src/maatlog/feeds.py`
- Modify: `src/maatlog/extension.py`
- Modify: `tests/acceptance/test_distribution.py`

**Interfaces:**
- Produces: `maatlog.version.PACKAGE_VERSION: str`.
- Consumes: installed distribution metadata for `maatlog`.
- Preserves: Atom generator text `MaatLog <version>` and Sphinx extension metadata shape.

- [ ] **Step 1: Write the version consistency test**

Add imports and test:

```python
from importlib.metadata import version as distribution_version

from maatlog.feeds import default_generator
from maatlog.version import PACKAGE_VERSION


def test_extension_and_atom_share_distribution_version() -> None:
    app = create_autospec(Sphinx, instance=True)
    metadata = maatlog.setup(app)
    expected = distribution_version("maatlog")
    assert PACKAGE_VERSION == expected
    assert metadata["version"] == expected
    assert default_generator() == f"MaatLog {expected}"
```

- [ ] **Step 2: Run the test and verify the module is missing**

Run:

```bash
uv run pytest tests/acceptance/test_distribution.py::test_extension_and_atom_share_distribution_version -v
```

Expected: collection fails with `ModuleNotFoundError: No module named 'maatlog.version'`.

- [ ] **Step 3: Add the shared version module and use it**

Create `src/maatlog/version.py`:

```python
"""Single package-version source for extension and generated metadata."""

from importlib.metadata import version as distribution_version

PACKAGE_VERSION: str = distribution_version("maatlog")
```

In `feeds.py`, remove the `importlib.metadata` alias and set:

```python
from .version import PACKAGE_VERSION

DEFAULT_GENERATOR = f"MaatLog {PACKAGE_VERSION}"
```

In `extension.py`, import `PACKAGE_VERSION` and return:

```python
return {
    "version": PACKAGE_VERSION,
    "env_version": 1,
    "parallel_read_safe": True,
    "parallel_write_safe": True,
}
```

- [ ] **Step 4: Run distribution metadata and feed tests**

Run:

```bash
uv run pytest tests/acceptance/test_distribution.py::test_extension_and_atom_share_distribution_version tests/unit/test_feeds.py tests/test_extension.py -v
uv run ruff format --check src tests
uv run ruff check src tests
uv run pyright src tests
```

Expected: all commands pass.

- [ ] **Step 5: Commit the version unification**

```bash
git add src/maatlog/version.py src/maatlog/feeds.py src/maatlog/extension.py tests/acceptance/test_distribution.py
git commit -m "refactor: unify package version reporting"
```

### Task 7: Document MyST YAML string typing

**Files:**
- Modify: `docs/authoring.rst`
- Modify: `tests/acceptance/test_distribution.py`

**Interfaces:**
- Preserves: strict metadata normalization; no parser or model behavior changes.
- Produces: quoted examples for ambiguous taxonomy IDs and full timestamps.

- [ ] **Step 1: Add a documentation contract test**

```python
def test_authoring_documents_myst_yaml_string_quoting(repo_root: Path) -> None:
    authoring = (repo_root / "docs" / "authoring.rst").read_text(encoding="utf-8")
    assert 'maatlog-tags: ["on", "1.2"]' in authoring
    assert 'maatlog-published-at: "2026-07-01T00:00:00Z"' in authoring
    assert "implicit YAML typing" in authoring
```

- [ ] **Step 2: Run the test and verify the guidance is absent**

Run:

```bash
uv run pytest tests/acceptance/test_distribution.py::test_authoring_documents_myst_yaml_string_quoting -v
```

Expected: failure on the first missing documentation string.

- [ ] **Step 3: Add exact author guidance**

After the MyST front-matter example in `docs/authoring.rst`, add:

```rst
MyST front matter follows implicit YAML typing. MaatLog does not coerce YAML
booleans, numbers, or date objects back into strings. Quote ambiguous taxonomy
IDs and use a timestamp containing both a time and an offset, for example::

    maatlog-tags: ["on", "1.2"]
    maatlog-published-at: "2026-07-01T00:00:00Z"

A date-only value such as ``2026-07-01`` is not a MaatLog datetime string.
```

- [ ] **Step 4: Run documentation/distribution checks and commit**

```bash
uv run pytest tests/acceptance/test_distribution.py::test_public_interfaces_are_documented tests/acceptance/test_distribution.py::test_authoring_documents_myst_yaml_string_quoting -v
uv run ruff format --check src tests
uv run ruff check src tests
git add docs/authoring.rst tests/acceptance/test_distribution.py
git commit -m "docs: explain MyST YAML string typing"
```

Expected: all commands pass.

### Task 8: Full regression and release-gate verification

**Files:**
- Verify only; no planned source changes.

**Interfaces:**
- Verifies every deliverable from Tasks 1–7 and the unchanged contracts listed under Global Constraints.

- [ ] **Step 1: Run focused review-regression suites**

```bash
uv run pytest tests/integration/test_atom.py tests/integration/test_html_metadata.py tests/integration/test_images.py tests/integration/test_parallel.py tests/integration/test_stale_outputs.py tests/integration/test_themes.py tests/unit/test_feeds.py tests/unit/test_urls.py tests/acceptance/test_mvp.py -v
```

Expected: all tests pass, including independent serial/parallel Atom equality and both intermediate symlink directions.

- [ ] **Step 2: Run the complete quality gate**

```bash
uv run pytest -q
uv run ruff format --check src tests
uv run ruff check src tests
uv run pyright src tests
```

Expected: 335 existing tests plus all new tests pass; Ruff and Pyright report no errors. The exact pytest count may increase only by the tests named in this plan.

- [ ] **Step 3: Build package artifacts and run isolated distribution acceptance**

```bash
uv build
uv run pytest tests/acceptance/test_distribution.py -v
```

Expected: wheel and sdist build successfully, both isolated-install builds pass, and packaged themes include the updated shared card template and CSS.

- [ ] **Step 4: Verify scope and history**

```bash
git status --short
git log --oneline --decorate -10
git diff HEAD~7..HEAD --check
```

Expected: the worktree is clean, Tasks 1–7 appear as seven focused commits after the design/plan commits, and no whitespace errors are reported.
