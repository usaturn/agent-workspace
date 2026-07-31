# MaatLog MVP 06: Builders, Diagnostics, and Acceptance Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Builder 契約、診断形式、A1〜A12、増分／並列／package／依存 version matrix を品質 gate として完成させる。

**Architecture:** `builders.py` が full／document-only support を1か所で判定し、全 HTML 固有 handler が同じ capability を参照する。acceptance fixture は1つの実サイトを Builder／入力形式／依存 version ごとに build し、各 Spec の出力を end-to-end で検証する。

**Tech Stack:** Sphinx builders、pytest、Ruff、mypy、uv build、GitHub Actions、reStructuredText documentation

## Global Constraints

- full support は `html` と `dirhtml` だけ。
- 非 HTML Builder は本文・通常参照・post role を処理し、HTML機能を要求しない。
- その他 HTML Builder は1 warningを出し、archive／theme validation／feed／metadataを全停止する。
- fatal 診断は `-W` に依存しない。missing reference と partial support だけ通常 warning。
- 最低依存版と最新安定版、serial と parallel、clean と incremental を通す。
- private Sphinx／MyST API へ依存しない。

## File Map

- `src/maatlog/builders.py`: capability 判定と1回 warning
- `src/maatlog/errors.py`: 最終 diagnostic formatting／redaction
- `tests/integration/test_builders.py`: html／dirhtml／text／latex／other HTML
- `tests/integration/test_diagnostics.py`:全 fatal code の位置・集約
- `tests/acceptance/project/`: A1〜A12 共通 Sphinx site、Python module、third-party theme
- `tests/acceptance/test_mvp.py`: 12受入シナリオ
- `tests/acceptance/test_distribution.py`: wheel／sdist隔離 install
- `.github/workflows/ci.yml`: minimum／latest matrix
- `README.rst`: install、quickstart、責任分界
- `docs/authoring.rst`: metadata schema と reST／MyST examples
- `docs/configuration.rst`: 9設定と defaults
- `docs/theme-api.rst`: API 1.0 contract
- `docs/builders.rst`: Builder matrix と静的サイト制約

---

### Task 1: Builder capability gate

**Files:**
- Create: `src/maatlog/builders.py`
- Modify: `src/maatlog/extension.py`
- Modify: `src/maatlog/references.py`
- Create: `tests/integration/test_builders.py`

**Interfaces:**
- Consumes: Sphinx Builder instance。
- Produces: `BuilderCapability`、`builder_capability()`、`warn_partial_support_once()`。

- [ ] **Step 1: 4 Builder class の failing test を書く**

```python
@pytest.mark.parametrize(
    ("builder", "capability"),
    [
        ("html", BuilderCapability.FULL_HTML),
        ("dirhtml", BuilderCapability.FULL_HTML),
        ("text", BuilderCapability.DOCUMENT_ONLY),
        ("singlehtml", BuilderCapability.PARTIAL_HTML),
    ],
)
def test_builder_capability(make_sphinx, builder, capability):
    app = make_sphinx(files=MIXED_PROJECT, builder=builder)
    assert builder_capability(app.builder) is capability
```

`text`／`latex` で feed／theme／CSS error がなく post role が解決する test、`singlehtml` warning が1件だけの test も書く。

- [ ] **Step 2: capability test が missing module で失敗することを確認する**

Run: `uv run pytest tests/integration/test_builders.py -v`

Expected: FAIL。

- [ ] **Step 3: capability を全 handler の共通 gate として実装する**

```python
class BuilderCapability(StrEnum):
    FULL_HTML = "full-html"
    DOCUMENT_ONLY = "document-only"
    PARTIAL_HTML = "partial-html"


def builder_capability(builder: Builder) -> BuilderCapability:
    if builder.name in {"html", "dirhtml"}:
        return BuilderCapability.FULL_HTML
    if builder.format != "html":
        return BuilderCapability.DOCUMENT_ONLY
    return BuilderCapability.PARTIAL_HTML
```

page collector、theme validator、body cache、feed writer は `FULL_HTML` 以外で即 return する。partial warning は application attribute の boolean で1回に制限する。

- [ ] **Step 4: Builder test を通す**

Run: `uv run pytest tests/integration/test_builders.py -v`

Expected: PASS with no unexpected warning。

- [ ] **Step 5: Builder gate を commit する**

```bash
git add src/maatlog/builders.py src/maatlog/extension.py src/maatlog/references.py tests/integration/test_builders.py
git commit -m "feat: enforce MaatLog builder support"
```

### Task 2: 診断 contract の完全 regression suite

**Files:**
- Modify: `src/maatlog/errors.py`
- Create: `tests/integration/test_diagnostics.py`

**Interfaces:**
- Consumes: 全子 system の `Diagnostic`。
- Produces: stable `<source>:<line>: ERROR: [code] <summary>; field=<name>; value=<repr>; expected=<condition>` formatting と aggregate ordering。

- [ ] **Step 1: fatal code table の failing parameterized test を書く**

```python
@pytest.mark.parametrize(
    ("fixture", "code", "field"),
    [
        ("unknown-key", "maatlog.metadata.unknown", "maatlog-publshed-at"),
        ("duplicate", "maatlog.slug.duplicate", "maatlog-slug"),
        ("undefined-tag", "maatlog.taxonomy.undefined", "maatlog-tags"),
        ("missing-image", "maatlog.image.missing", "maatlog-image"),
        ("bad-theme", "maatlog.theme.api-incompatible", "api"),
        ("bad-baseurl", "maatlog.feed.baseurl-required", "html_baseurl"),
    ],
)
def test_fatal_diagnostic_has_location_field_and_expected(make_sphinx, fixture, code, field):
    error = build_error(make_sphinx, DIAGNOSTIC_PROJECTS[fixture])
    assert f"[{code}]" in str(error)
    assert f"field={field}" in str(error)
    assert "expected=" in str(error)
```

全 fatal code は code inventory test で少なくとも1 fixtureへ対応させ、multi-error order、userinfo redaction、excerpt truncation、`-W` なし失敗も検証する。

- [ ] **Step 2: 診断 test を実行して不足属性を確認する**

Run: `uv run pytest tests/integration/test_diagnostics.py -v`

Expected: FAIL for any code without complete context。

- [ ] **Step 3: formatter／aggregation／redaction を統一する**

```python
def format_diagnostic(item: Diagnostic) -> str:
    location = format_location(item.source, item.line)
    parts = [f"{location}: ERROR: [{item.code}] {item.message}"]
    for name, value in (("field", item.field), ("value", safe_value(item)), ("expected", item.expected)):
        if value is not None:
            parts.append(f"{name}={value}")
    return "; ".join(parts)
```

全 factory は raw `SphinxError` を直接投げず、`Diagnostic` を返す。aggregation point で source、line、code 順に sort する。

- [ ] **Step 4: 診断 suite と warning-as-error build を通す**

Run: `uv run pytest tests/integration/test_diagnostics.py -v`

Expected: fixture の valid project は exit 0、diagnostic tests PASS。

- [ ] **Step 5: 診断 contract を commit する**

```bash
git add src/maatlog/errors.py tests/integration/test_diagnostics.py
git commit -m "test: enforce MaatLog diagnostic contracts"
```

### Task 3: A1〜A12 acceptance site

**Files:**
- Create: `tests/acceptance/conftest.py`
- Create: `tests/acceptance/project/conf.py`
- Create: `tests/acceptance/project/index.rst`
- Create: `tests/acceptance/project/guide.md`
- Create: `tests/acceptance/project/posts/`
- Create: `tests/acceptance/project/api.py`
- Create: `tests/acceptance/project/api.rst`
- Create: `tests/acceptance/project/_themes/contract_theme/`
- Create: `tests/acceptance/test_mvp.py`

**Interfaces:**
- Consumes: 完成した全公開 metadata、設定、role、directive、themes、feeds。
- Produces: test names `test_a01_*` から `test_a12_*` の12 scenario。

- [ ] **Step 1: 12 test を作成して現在の統合 gap を可視化する**

```python
def test_a01_parser_parity(site):
    result = site.build("html")
    assert site.semantic_post(result, "posts/rst-post") == site.semantic_post(result, "posts/md-post")


def test_a02_documents_coexist(site):
    result = site.build("html")
    assert result.exists("index.html") and result.exists("api.html") and result.exists("posts/rst-post.html")
    assert result.search_index_contains("reStructuredText post")
    assert result.config_value("html_search_language") == "ja"


def test_a03_unpublished_posts_are_excluded(site):
    result = site.build("html")
    for slug in ("draft", "scheduled", "expired"):
        assert not site.public_surfaces(result).contains_slug(slug)


def test_a04_invalid_metadata_is_actionable(site):
    error = site.build_invalid("duplicate-slug")
    assert "[maatlog.slug.duplicate]" in str(error) and "posts/duplicate.rst:" in str(error)


def test_a05_four_taxonomies_are_navigable(site):
    result = site.build("html")
    for path in ("blog/tag/sphinx.html", "blog/category/engineering.html", "blog/author/alice.html", "blog/month/2026-08.html"):
        assert result.exists(path) and result.links_are_resolvable(path)


def test_a06_global_and_taxonomy_atom(site):
    result = site.build("html")
    assert site.atom(result, "blog/atom.xml").slugs == ("rst-post", "md-post")
    assert site.atom(result, "blog/tag/sphinx/atom.xml").all_urls_absolute


def test_a07_cross_reference_integration(site):
    result = site.build("html")
    assert result.links_are_resolvable("guide.html") and result.links_are_resolvable("api.html")


@pytest.mark.parametrize("builder", ["html", "dirhtml"])
def test_a08_html_and_dirhtml(site, builder):
    result = site.build(builder)
    assert site.expected_blog_outputs(builder) <= result.relative_files


def test_a09_default_theme(site):
    page = site.build("html", theme="maatlog-default").html("posts/rst-post.html")
    assert page.select_one(".maatlog-sidebar") and page.select_one(".maatlog-post-navigation")


def test_a10_third_party_theme(site):
    page = site.build("html", theme="contract-theme").html("posts/rst-post.html")
    assert page.select_one(".contract-theme-marker")


def test_a11_theme_contract_errors(site):
    error = site.build_invalid("incompatible-theme")
    assert "[maatlog.theme.api-incompatible]" in str(error) and "1.0" in str(error)


@pytest.mark.parametrize("builder", ["text", "latex"])
def test_a12_non_html_builders(site, builder):
    result = site.build(builder)
    assert result.succeeded and not result.relative_files_with_suffix(".xml")
```

`tests/acceptance/conftest.py` は上記で使う `AcceptanceSite` と `BuildResult` を定義する。`semantic_post()` は docname／source path を除く全 `Post` field、`public_surfaces()` は archive／directive／sidebar／navigation／Atom、`links_are_resolvable()` は output 内部 link、`atom()` は namespace-aware parse 結果を返す。

各 test body は Spec 06 の A1〜A12 assertion を直接記述する。A3 は all／4 archive／directive／sidebar count／neighbors／Atom の全経路を確認し、A8 は builder別 expected outputとlinkを確認する。

- [ ] **Step 2: acceptance suite を全件実行する**

Run: `uv run pytest tests/acceptance/test_mvp.py -v --maxfail=12`

Expected: `12 passed` 以上（parameterization による追加 case を許可）、warning 0。失敗した場合は、その A番号が参照する先行 task を未完了として扱い、先行 task の test／実装 commit を修正してからこの command を再実行する。

- [ ] **Step 3: clean な別 process でも acceptance suite を通す**

Run: `env PYTHONHASHSEED=987654 uv run pytest tests/acceptance/test_mvp.py -v`

Expected: `12 passed` 以上（parameterization による追加 case を許可）、warning 0。

- [ ] **Step 4: acceptance site を commit する**

```bash
git add src/maatlog tests/acceptance
git commit -m "test: cover MaatLog MVP acceptance scenarios"
```

### Task 4: Documentation、distribution、CI、最終 parallel safety

**Files:**
- Modify: `README.rst`
- Create: `docs/authoring.rst`
- Create: `docs/configuration.rst`
- Create: `docs/theme-api.rst`
- Create: `docs/builders.rst`
- Create: `tests/acceptance/test_distribution.py`
- Create: `.github/workflows/ci.yml`
- Modify: `src/maatlog/extension.py`
- Modify: `pyproject.toml`

**Interfaces:**
- Consumes: 全公開 API と test suite。
- Produces: installable wheel／sdist、minimum／latest CI、`parallel_write_safe=True`。

- [ ] **Step 1: documentation/API coverage と isolated install の failing test を書く**

```python
def test_public_interfaces_are_documented(repo_root):
    text = "\n".join(path.read_text() for path in (repo_root / "docs").glob("*.rst"))
    for name in PUBLIC_METADATA_KEYS + PUBLIC_CONFIG_NAMES + PUBLIC_ROLE_NAMES:
        assert name in text


def test_wheel_builds_acceptance_site(tmp_path, built_wheel):
    env = create_isolated_venv(tmp_path)
    env.pip_install(built_wheel)
    result = env.run("sphinx-build", "-W", "-b", "html", ACCEPTANCE_SOURCE, tmp_path / "html")
    assert result.returncode == 0
```

- [ ] **Step 2: package／docs test が README または package data 不足で失敗することを確認する**

Run: `uv build && uv run pytest tests/acceptance/test_distribution.py -v`

Expected: FAIL until all docs and wheel data are present。

- [ ] **Step 3: user docs と CI matrix を実装する**

```yaml
strategy:
  matrix:
    dependencies: [minimum, latest]
steps:
  - uses: actions/checkout@v4
  - uses: astral-sh/setup-uv@v6
    with:
      python-version: "3.14"
  - run: uv sync --all-groups
  - if: matrix.dependencies == 'minimum'
    run: uv pip install 'Sphinx==9.1.0' 'myst-parser==5.1.0'
  - if: matrix.dependencies == 'latest'
    run: uv pip install --upgrade Sphinx myst-parser
  - run: uv run --no-sync pytest -v
  - run: uv run --no-sync ruff format --check src tests
  - run: uv run --no-sync ruff check src tests
  - run: uv run --no-sync mypy
  - run: uv build
```

README は install、`extensions`、theme、最小 reST／MyST 例、build command、再ビルドが必要な公開制約を含める。4 docs は Spec の公開値を表で完全記載する。

- [ ] **Step 4: 最終品質 gate を fresh run する**

Run: `uv run pytest -v && uv run ruff format --check src tests && uv run ruff check src tests && uv run mypy && uv build && uv run pytest tests/acceptance/test_distribution.py -v`

Expected: 全 command exit 0、A1〜A12 PASS、unexpected warning 0、wheel／sdist に両 theme と全 package data が存在する。

- [ ] **Step 5: 検証済み write safety を宣言する**

```python
return {
    "version": __version__,
    "env_version": DOMAIN_ENV_VERSION,
    "parallel_read_safe": True,
    "parallel_write_safe": True,
}
```

- [ ] **Step 6: write safety 宣言後の parallel test を通す**

Run: `uv run pytest tests/integration/test_parallel.py tests/integration/test_atom.py tests/integration/test_stale_outputs.py -v`

Expected: PASS、serial／parallel の archive DOM 意味と Atom bytes が一致する。

- [ ] **Step 7: MVP 品質 gate を commit する**

```bash
git add README.rst docs src/maatlog/extension.py pyproject.toml tests/acceptance .github/workflows/ci.yml
git commit -m "docs: complete MaatLog MVP release gate"
```
