# Final Fix Report — Whole-Branch Review Findings

**Branch:** `feature/maatlog-mvp`  
**Base HEAD before fixes:** `5fd82aa`  
**Date:** 2026-08-01  
**Scope:** Critical / important findings only (no push, no merge)

## Summary

Three pre-merge findings were fixed with TDD-style tests and production changes:

1. **Critical** — `maatlog.generated-docname.conflict` before archive yield / cleanup
2. **Important** — recompute publication status at finalize with current build time
3. **Important** — representative images enter Sphinx image pipeline so `image_url` is real

## 1. Generated docname conflict

### Problem
Projected MaatLog archive docnames could collide with Sphinx source docnames (e.g. `blog.rst` vs archive root `blog`) or with other projected MaatLog pages. Without detection, archive HTML could overwrite user source HTML, and stale cleanup could treat user pages as MaatLog-owned.

### Fix
- Added `check_generated_docnames()` in `src/maatlog/archives.py`
- Called from `MaatlogDomain.finalize()` after projecting archives (on `env-updated`, before write)
- Re-checked in `collect_archive_pages()` before yielding any page
- Stores `generated_docnames` on domain data
- Diagnostic: `maatlog.generated-docname.conflict`, `field=docname`, `value=<docname>`, `expected=unused relative docname`

### Tests
- Unit: source collision, internal duplicate, clean names
- Integration: archive root collides with `blog.rst` → build fails
- Integration: user `blog.html` survives when archive root is later switched to `blog`
- Diagnostics inventory includes the new fatal code
- Reference fixtures no longer plant source stubs under archive docnames (those stubs were legacy stand-ins for generated pages and now correctly fail)

## 2. Publication status recompute at finalize

### Problem
Post `status` was fixed at `doctree-read` collect time. Incremental rebuilds with a later `SOURCE_DATE_EPOCH` and unchanged sources left scheduled posts unpublished when feeds were disabled (no force-outdated re-read).

### Fix
- `MaatlogDomain.rebuild_index(..., build_time=...)` recomputes each post via `publication_status(published_at, expires_at, build_time)` and stores updated frozen `Post`s
- `finalize_domain` always passes `app._maatlog_build_time`
- Index / archives / inventory then use the refreshed status snapshot

### Tests
- Unit/domain: scheduled → published when `build_time` advances without re-noting posts
- Integration: `maatlog_generate_feeds=False`, first epoch before scheduled post, rebuild with later epoch → post appears in archives

## 3. Representative images in Sphinx image pipeline

### Problem
Validated `maatlog-image` only called `env.note_dependency`. Images never entered `env.images` / `builder.images`, so they were not copied to `_images` and `image_url_for` fell back to the raw source-relative path.

### Fix
- After `validate_image_uri`, compute srcdir-relative path, `note_dependency`, and `env.images.add_file(docname, path)`
- Store the srcdir-relative path as `Post.image_uri` (Sphinx image map key)
- `image_url_for` promotes `env.images` entries into `builder.images` so `copy_image_files` includes them and returns a real `_images/...` URI

### Tests
- Existing image registration test asserts `env.images`, `builder.images`, and `_images` file
- New integration test: post with image → file under `_images`, `image_url_for` returns non-raw URL

## Quality gate

| Check | Result |
|-------|--------|
| `uv run pytest` | **335 passed** |
| `uv run ruff check src tests` | All checks passed |
| `uv run ruff format --check src tests` | 62 files already formatted |
| `uv run pyright src tests` | 0 errors |
| `uv build` | sdist + wheel built |

## Files touched

**Production:** `archives.py`, `domain.py`, `extension.py`, `images.py`, `metadata.py`, `views.py`  
**Tests:** `test_archives` (unit + integration), `test_domain`, `test_images`, `test_incremental`, `test_diagnostics`, `test_references`

## Concerns / residual risk

1. **Conflict timing:** Primary gate is `env-updated` (before write). `html-collect-pages` re-checks before yield. Sphinx does not roll back partial HTML if some other failure occurs after write; owned-page cleanup still only runs on successful `build-finished`.
2. **Image path identity:** `Post.image_uri` is now the srcdir-relative Sphinx path after validation (usually identical to the author URI when the post lives at the source root). Nested document-relative author URIs are normalized to srcdir-relative form.
3. **Reference tests:** Archive path stubs were removed; roles now resolve purely via Domain + generated pages. This matches Spec 04 virtual page generation.
4. **No push / no merge** as requested.

## Commits

- `fix: resolve final branch-review findings before merge` (branch HEAD on `feature/maatlog-mvp`)
