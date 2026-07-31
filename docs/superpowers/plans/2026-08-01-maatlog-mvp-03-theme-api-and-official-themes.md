# MaatLog MVP 03: Theme API and Official Themes Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Theme API 1.0、`maatlog-base`、`maatlog-default`、第三者 theme の事前互換検証を実装する。

**Architecture:** `theme_api.py` が manifest と Jinja contract を検証し、`views.py` が Domain model を template 専用の不変 view へ変換する。公式 theme は package data として同梱し、Sphinx の theme loader、inheritance、asset copy だけを利用する。

**Tech Stack:** Sphinx HTML theme API、Jinja2 parse tree、TOML `tomllib`、HTML/CSS、pytest

## Global Constraints

- Theme API version は `1.0`。
- 必須 context は top-level `maatlog` namespace 一つに集約する。
- Jinja、theme discovery、inheritance、static asset copy を再実装しない。
- `maatlog-base` は Sphinx `basic`、`maatlog-default` は `maatlog-base` を継承する。
- 必須 JavaScript、外部 CDN、icon framework を導入しない。
- 選択された最終 theme 自身に `maatlog-theme.toml` を要求する。

## File Map

- `src/maatlog/theme_api.py`: manifest、version、inheritance、template／block validation
- `src/maatlog/views.py`: `PostView`、`PostCardView`、`ArchiveView`、`PaginationView`、`NavigationView`、namespace
- `src/maatlog/themes/maatlog-base/`: base `theme.conf`、manifest、templates、CSS
- `src/maatlog/themes/maatlog-default/`: default `theme.conf`、manifest、CSS overrides
- `src/maatlog/extension.py`: bundled theme registration、HTML-only validation
- `tests/unit/test_theme_api.py`: manifest と version
- `tests/unit/test_views.py`: context shape
- `tests/integration/test_themes.py`: official／third-party fixture

---

### Task 1: Theme manifest と compatibility validator

**Files:**
- Create: `src/maatlog/theme_api.py`
- Modify: `src/maatlog/extension.py`
- Create: `tests/unit/test_theme_api.py`

**Interfaces:**
- Consumes: selected Sphinx `HTMLTheme` と loader。
- Produces: `ThemeManifest`、`validate_selected_theme(app) -> None`。

- [ ] **Step 1: manifest version と implementation の failing test を書く**

```python
@pytest.mark.parametrize(
    ("manifest", "code"),
    [
        ({}, "maatlog.theme.manifest-invalid"),
        ({"api": "2.0", "implementation": "standalone"}, "maatlog.theme.api-incompatible"),
        ({"api": "1.1", "implementation": "standalone"}, "maatlog.theme.api-incompatible"),
        ({"api": "1.0", "implementation": "unknown"}, "maatlog.theme.manifest-invalid"),
    ],
)
def test_invalid_manifest(manifest, code):
    with pytest.raises(MaatlogBuildError, match=code):
        parse_and_validate_manifest(manifest, core_api=ThemeApiVersion(1, 0))
```

- [ ] **Step 2: validator test が module missing で失敗することを確認する**

Run: `uv run pytest tests/unit/test_theme_api.py -v`

Expected: FAIL because `theme_api` is missing。

- [ ] **Step 3: manifest parser と version check を実装する**

```python
@dataclass(frozen=True, slots=True)
class ThemeApiVersion:
    major: int
    minor: int


@dataclass(frozen=True, slots=True)
class ThemeManifest:
    api: ThemeApiVersion
    implementation: Literal["inherits-base", "standalone"]


def is_compatible(core: ThemeApiVersion, theme: ThemeApiVersion) -> bool:
    return core.major == theme.major and theme.minor <= core.minor
```

`tomllib.loads()` で `[maatlog]` を読み、選択 theme、resolved chain、core／theme version を診断へ入れる。非 HTML Builder では validator を呼ばない。

- [ ] **Step 4: manifest test を通す**

Run: `uv run pytest tests/unit/test_theme_api.py -v`

Expected: PASS。

- [ ] **Step 5: manifest validator を commit する**

```bash
git add src/maatlog/theme_api.py src/maatlog/extension.py tests/unit/test_theme_api.py
git commit -m "feat: validate MaatLog Theme API manifests"
```

### Task 2: Stable view models と page context

**Files:**
- Create: `src/maatlog/views.py`
- Modify: `src/maatlog/extension.py`
- Create: `tests/unit/test_views.py`

**Interfaces:**
- Consumes: `Post`、Domain index、Builder URI helper。
- Produces: Spec の6 view types、`MaatlogTemplateContext`、`build_post_context()`、`empty_context()`。

- [ ] **Step 1: context key stability と external post の failing test を書く**

```python
def test_empty_context_has_all_public_keys():
    context = empty_context()
    assert tuple(asdict(context)) == (
        "api_version", "page_kind", "post", "posts", "archive",
        "pagination", "navigation", "feeds", "taxonomies",
    )


def test_external_post_does_not_expose_body_html(post):
    view = post_view(post(external_url="https://outside.example/x", excerpt="Summary"), body_html="secret")
    assert view.body_html is None
    assert view.excerpt == "Summary"
```

- [ ] **Step 2: view test が missing symbols で失敗することを確認する**

Run: `uv run pytest tests/unit/test_views.py -v`

Expected: FAIL。

- [ ] **Step 3: frozen view types と context factory を実装する**

```python
@dataclass(frozen=True, slots=True)
class FeedLinkView:
    title: str
    url: str


@dataclass(frozen=True, slots=True)
class TaxonomyItemView:
    id: str
    label: str
    count: int
    url: str


@dataclass(frozen=True, slots=True)
class TaxonomyNavigationView:
    tags: tuple[TaxonomyItemView, ...]
    categories: tuple[TaxonomyItemView, ...]
    authors: tuple[TaxonomyItemView, ...]
    months: tuple[TaxonomyItemView, ...]

    @classmethod
    def empty(cls) -> Self:
        return cls((), (), (), ())


@dataclass(frozen=True, slots=True)
class NavigationView:
    newer_post: PostCardView | None
    older_post: PostCardView | None


@dataclass(frozen=True, slots=True)
class MaatlogTemplateContext:
    api_version: str = "1.0"
    page_kind: Literal["normal", "post", "archive"] = "normal"
    post: PostView | None = None
    posts: tuple[PostCardView, ...] = ()
    archive: ArchiveView | None = None
    pagination: PaginationView | None = None
    navigation: NavigationView = NavigationView(None, None)
    feeds: tuple[FeedLinkView, ...] = ()
    taxonomies: TaxonomyNavigationView = TaxonomyNavigationView.empty()
```

同じ module に Spec 03 の field をそのまま持つ `PostView`、`PostCardView`、`ArchiveView`、`PaginationView` を frozen dataclass として定義する。`PostView.body_html` だけが `str | None`、全 collection field は tuple とし、template へ mutable model を渡さない。

`html-page-context` handler は通常 page にも `maatlog=as_template_mapping(empty_context())` を必ず設定し、投稿 page だけ `PostView` を差し替える。投稿 page では event handler の戻り値を `"maatlog/post.html"` として template を上書きし、通常 page では `None` を返して選択 theme の既定 template を維持する。

- [ ] **Step 4: view test と既存 authoring test を通す**

Run: `uv run pytest tests/unit/test_views.py tests/integration/test_authoring.py -v`

Expected: PASS。

- [ ] **Step 5: view model を commit する**

```bash
git add src/maatlog/views.py src/maatlog/extension.py tests/unit/test_views.py
git commit -m "feat: expose stable MaatLog theme context"
```

### Task 3: `maatlog-base` templates と CSS contract

**Files:**
- Modify: `pyproject.toml`
- Create: `src/maatlog/themes/maatlog-base/theme.conf`
- Create: `src/maatlog/themes/maatlog-base/maatlog-theme.toml`
- Create: `src/maatlog/themes/maatlog-base/static/maatlog.css`
- Create: `src/maatlog/themes/maatlog-base/maatlog/post.html`
- Create: `src/maatlog/themes/maatlog-base/maatlog/archive.html`
- Create: `src/maatlog/themes/maatlog-base/maatlog/components/post-card.html`
- Create: `src/maatlog/themes/maatlog-base/maatlog/components/pagination.html`
- Create: `src/maatlog/themes/maatlog-base/maatlog/components/sidebar.html`
- Create: `src/maatlog/themes/maatlog-base/maatlog/components/feed-links.html`
- Modify: `src/maatlog/extension.py`
- Create: `tests/integration/test_themes.py`

**Interfaces:**
- Consumes: `maatlog` template context。
- Produces: 全必須 template、9 blocks、semantic classes、CSS custom properties。

- [ ] **Step 1: template／block／class contract の failing test を書く**

```python
def test_base_theme_contract(make_sphinx):
    result = make_sphinx(files=POST_PROJECT, theme="maatlog-base").build()
    page = result.html("post.html")
    assert page.select_one(".maatlog-post[data-maatlog-component='post']")
    assert page.select_one(".maatlog-post-body")
    assert result.asset("_static/maatlog.css").exists()
```

別 test で required template と block name を `validate_selected_theme()` が全件認識することを確認する。

- [ ] **Step 2: theme not found で失敗することを確認する**

Run: `uv run pytest tests/integration/test_themes.py::test_base_theme_contract -v`

Expected: FAIL because `maatlog-base` is not registered。

- [ ] **Step 3: base theme と package data を実装する**

```ini
# theme.conf
[theme]
inherit = basic
stylesheet = maatlog.css
```

```toml
[maatlog]
api = "1.0"
implementation = "standalone"
```

`post.html` は9 block を宣言し、内部投稿では safe な `body_html`、外部投稿では excerpt と `.maatlog-external-link` を描画する。全 component root に required class と `data-maatlog-component` を付ける。CSS は Spec の11 custom properties を `:root` へ定義する。

- [ ] **Step 4: base theme contract test を通す**

Run: `uv run pytest tests/integration/test_themes.py::test_base_theme_contract tests/unit/test_theme_api.py -v`

Expected: PASS。

- [ ] **Step 5: base theme を commit する**

```bash
git add pyproject.toml src/maatlog/themes/maatlog-base src/maatlog/extension.py tests/integration/test_themes.py
git commit -m "feat: add MaatLog base theme"
```

### Task 4: `maatlog-default` と第三者 theme validation

**Files:**
- Create: `src/maatlog/themes/maatlog-default/theme.conf`
- Create: `src/maatlog/themes/maatlog-default/maatlog-theme.toml`
- Create: `src/maatlog/themes/maatlog-default/static/maatlog.css`
- Create: `tests/fixtures/themes/inherits_base/`
- Create: `tests/fixtures/themes/standalone/`
- Create: `tests/fixtures/themes/incompatible/`
- Modify: `tests/integration/test_themes.py`

**Interfaces:**
- Consumes: base theme contract と Sphinx standard theme registration。
- Produces: responsive default theme、compliant／invalid third-party fixtures。

- [ ] **Step 1: default rendering と各 incompatibility の failing test を書く**

```python
def test_default_theme_is_usable_without_options(make_sphinx):
    result = make_sphinx(files=POST_PROJECT, theme="maatlog-default").build()
    assert result.html("post.html").select_one(".maatlog-sidebar")


@pytest.mark.parametrize(
    ("theme", "code"),
    [
        ("missing-manifest", "maatlog.theme.manifest-missing"),
        ("incompatible", "maatlog.theme.api-incompatible"),
        ("missing-block", "maatlog.theme.block-missing"),
    ],
)
def test_invalid_third_party_theme_fails(make_sphinx, theme, code):
    with pytest.raises(MaatlogBuildError, match=code):
        make_sphinx(files=POST_PROJECT, theme=theme).build()
```

- [ ] **Step 2: default theme missing で失敗することを確認する**

Run: `uv run pytest tests/integration/test_themes.py -v`

Expected: FAIL for absent theme／fixtures。

- [ ] **Step 3: default theme と third-party fixture を実装する**

```ini
# maatlog-default/theme.conf
[theme]
inherit = maatlog-base
stylesheet = maatlog.css
```

```toml
[maatlog]
api = "1.0"
implementation = "inherits-base"
```

default CSS は grid、responsive sidebar、focus-visible、overflow wrapping を実装する。fixture registration は test extension の `app.add_html_theme()` を使い、MaatLog private module を import しない。

- [ ] **Step 4: theme suite と package build を検証する**

Run: `uv run pytest tests/unit/test_theme_api.py tests/unit/test_views.py tests/integration/test_themes.py -v && uv build && unzip -l dist/*.whl | rg 'maatlog-(base|default)'`

Expected: test PASS、wheel に両 theme の manifest／templates／CSS が存在する。

- [ ] **Step 5: default／third-party contract を commit する**

```bash
git add src/maatlog/themes/maatlog-default tests/fixtures/themes tests/integration/test_themes.py
git commit -m "feat: add MaatLog default theme contract"
```
