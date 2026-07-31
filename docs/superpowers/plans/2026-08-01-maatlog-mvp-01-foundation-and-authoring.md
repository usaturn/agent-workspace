# MaatLog MVP 01: Foundation and Authoring Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `extensions = ["maatlog"]` だけで reStructuredText／MyST 投稿を同じ不変モデルへ正規化し、設定・日時・画像を位置付きで検証できる基盤を作る。

**Architecture:** `extension.py` は Sphinx 登録だけ、`config.py` は設定、`metadata.py` は doctree adapter、`model.py` は純粋な値と正規化、`clock.py` はビルド時刻、`images.py` は画像解決へ分離する。段階1では最小の `MaatlogDomain` に投稿を保存し、段階2が同じ storage schema を索引と参照へ拡張する。

**Tech Stack:** Python 3.14、Sphinx 9.1+、MyST Parser 5.1+、Docutils、pytest、Sphinx testing、Ruff、mypy

## Global Constraints

- Python は `>=3.14`、Sphinx は `>=9.1`、MyST Parser は `>=5.1` とする。
- runtime dependency の上限を固定しない。
- distribution、extension、top-level package はすべて `maatlog` とする。
- 公開 metadata key、設定名、診断 code は Spec の綴りを変更しない。
- 同義の reST と MyST は同値の `Post` を生成する。
- build time は1回だけ取得し、`SOURCE_DATE_EPOCH` を優先する。
- 実装はテスト先行とし、各 task を独立 commit にする。

## File Map

- `pyproject.toml`: package metadata、runtime／dev dependencies、pytest、mypy、package data
- `README.rst`: package metadata が参照する最小概要。Plan 06 で利用者向け内容を完成させる
- `src/maatlog/__init__.py`: `setup` と version の公開
- `src/maatlog/extension.py`: Sphinx API 登録と event wiring
- `src/maatlog/errors.py`: diagnostic value と aggregate build error
- `src/maatlog/config.py`: typed settings と validation
- `src/maatlog/clock.py`: build instant の決定
- `src/maatlog/model.py`: `PublicationStatus`、`Post`、純粋 validation／normalization
- `src/maatlog/metadata.py`: doctree metadata 抽出と `Post` 生成
- `src/maatlog/images.py`: source-relative image validation と dependency 登録
- `src/maatlog/domain.py`: 段階1用の最小 Domain storage
- `tests/conftest.py`: Sphinx project fixture helpers
- `tests/unit/`: 純粋関数のテスト
- `tests/integration/test_authoring.py`: reST／MyST の Sphinx 統合テスト

---

### Task 1: Package と extension entry point

**Files:**
- Modify: `pyproject.toml`
- Create: `README.rst`
- Create: `src/maatlog/__init__.py`
- Create: `src/maatlog/extension.py`
- Create: `src/maatlog/domain.py`
- Create: `tests/test_extension.py`

**Interfaces:**
- Consumes: Sphinx `Sphinx` application と MyST Parser extension。
- Produces: `maatlog.setup(app: Sphinx) -> ExtensionMetadata`、`MaatlogDomain`、extension version。

- [ ] **Step 1: extension 登録の失敗テストを書く**

```python
from unittest.mock import create_autospec

from sphinx.application import Sphinx

import maatlog


def test_setup_registers_domain_and_myst(monkeypatch):
    calls: list[str] = []
    app = create_autospec(Sphinx, instance=True)
    app.setup_extension.side_effect = calls.append

    metadata = maatlog.setup(app)

    app.add_domain.assert_called_once()
    assert calls == ["myst_parser"]
    assert metadata["parallel_read_safe"] is False
    assert metadata["parallel_write_safe"] is False
```

- [ ] **Step 2: test が import error で失敗することを確認する**

Run: `uv run pytest tests/test_extension.py -v`

Expected: FAIL with `ModuleNotFoundError: No module named 'maatlog'`。

- [ ] **Step 3: package metadata と最小 extension を実装する**

```toml
[project]
name = "maatlog"
version = "0.1.0"
requires-python = ">=3.14"
dependencies = ["Sphinx>=9.1", "myst-parser>=5.1"]

[dependency-groups]
dev = ["mypy", "pytest", "ruff"]

[tool.pytest.ini_options]
testpaths = ["tests"]

[tool.mypy]
python_version = "3.14"
strict = true
packages = ["maatlog"]
```

```python
# src/maatlog/extension.py
from sphinx.application import Sphinx
from sphinx.util.typing import ExtensionMetadata

from .domain import MaatlogDomain


def setup(app: Sphinx) -> ExtensionMetadata:
    app.require_sphinx("9.1")
    app.setup_extension("myst_parser")
    app.add_domain(MaatlogDomain)
    return {
        "version": "0.1.0",
        "env_version": 1,
        "parallel_read_safe": False,
        "parallel_write_safe": False,
    }
```

`MaatlogDomain` は `name = "maatlog"`、`label = "MaatLog"`、`initial_data = {"posts_by_docname": {}}` だけを持つ最小実装にする。`__init__.py` は `setup` を再公開する。

`README.rst` は package build を成立させるため、製品名、Sphinxブログ拡張であること、実装中であることだけを記載する。公開 API の説明は Plan 06 で同じファイルへ追記する。

- [ ] **Step 4: extension test と静的検査を通す**

Run: `uv run pytest tests/test_extension.py -v && uv run ruff check src tests && uv run mypy`

Expected: 全 command が exit 0。

- [ ] **Step 5: package 基盤を commit する**

```bash
git add pyproject.toml README.rst src/maatlog tests/test_extension.py
git commit -m "feat: add MaatLog extension foundation"
```

### Task 2: 設定 schema と aggregate diagnostics

**Files:**
- Create: `src/maatlog/errors.py`
- Create: `src/maatlog/config.py`
- Modify: `src/maatlog/extension.py`
- Create: `tests/unit/test_config.py`
- Create: `tests/unit/test_errors.py`

**Interfaces:**
- Consumes: Sphinx config values。
- Produces: `MaatlogConfig.from_sphinx(config: Config) -> MaatlogConfig`、`Diagnostic`、`MaatlogBuildError`、`validate_config(app, config)`。

- [ ] **Step 1: 設定既定値と複数エラー集約の失敗テストを書く**

```python
def test_config_defaults():
    config = MaatlogConfig.from_values({})
    assert config.timezone.key == "UTC"
    assert config.archive_docname == "blog"
    assert config.page_size == 10
    assert config.generate_feeds is True
    assert config.feed_taxonomies == ("tag", "category", "author", "month")
    assert config.feed_limit == 20


def test_invalid_values_are_aggregated():
    with pytest.raises(MaatlogBuildError) as error:
        MaatlogConfig.from_values({
            "maatlog_page_size": 0,
            "maatlog_archive_docname": "../blog/",
        })
    assert [item.code for item in error.value.diagnostics] == [
        "maatlog.config.invalid",
        "maatlog.config.invalid",
    ]
```

- [ ] **Step 2: 設定テストが未実装で失敗することを確認する**

Run: `uv run pytest tests/unit/test_config.py tests/unit/test_errors.py -v`

Expected: FAIL because `maatlog.config` and `maatlog.errors` do not exist。

- [ ] **Step 3: immutable config と diagnostic を実装する**

```python
@dataclass(frozen=True, slots=True)
class Diagnostic:
    code: str
    message: str
    source: str | None = None
    line: int | None = None
    field: str | None = None
    value: str | None = None
    expected: str | None = None


class MaatlogBuildError(SphinxError):
    category = "MaatLog build error"

    def __init__(self, diagnostics: Sequence[Diagnostic]) -> None:
        self.diagnostics = tuple(sorted(diagnostics, key=diagnostic_sort_key))
        super().__init__("\n".join(format_diagnostic(item) for item in self.diagnostics))
```

```python
@dataclass(frozen=True, slots=True)
class MaatlogConfig:
    timezone: ZoneInfo
    tags: Mapping[str, str] | None
    categories: Mapping[str, str] | None
    authors: Mapping[str, str] | None
    archive_docname: str
    page_size: int
    generate_feeds: bool
    feed_taxonomies: tuple[TaxonomyAxis, ...]
    feed_limit: int
```

`TaxonomyAxis(StrEnum)` は同じ `config.py` に `TAG = "tag"`、`CATEGORY = "category"`、`AUTHOR = "author"`、`MONTH = "month"` として定義し、後続計画もこの型を import する。

`register_config(app)` は Spec の9設定を `app.add_config_value()` で登録し、rebuild scope を `env` または `html` に設定する。`config-inited` で全値を集約検証する。

登録名と既定値は次のとおり固定する。

```python
CONFIG_VALUES = {
    "maatlog_timezone": ("UTC", "env"),
    "maatlog_tags": (None, "env"),
    "maatlog_categories": (None, "env"),
    "maatlog_authors": (None, "env"),
    "maatlog_archive_docname": ("blog", "env"),
    "maatlog_page_size": (10, "env"),
    "maatlog_generate_feeds": (True, "html"),
    "maatlog_feed_taxonomies": (("tag", "category", "author", "month"), "html"),
    "maatlog_feed_limit": (20, "html"),
}
```

- [ ] **Step 4: 設定 test と extension test を通す**

Run: `uv run pytest tests/unit/test_config.py tests/unit/test_errors.py tests/test_extension.py -v`

Expected: PASS。診断順は source、line、code の順で安定する。

- [ ] **Step 5: 設定と診断を commit する**

```bash
git add src/maatlog/config.py src/maatlog/errors.py src/maatlog/extension.py tests/unit
git commit -m "feat: validate MaatLog configuration"
```

### Task 3: 投稿モデル、日時、公開状態

**Files:**
- Create: `src/maatlog/model.py`
- Create: `src/maatlog/clock.py`
- Modify: `src/maatlog/extension.py`
- Create: `tests/unit/test_model.py`
- Create: `tests/unit/test_clock.py`

**Interfaces:**
- Consumes: raw field mapping、`MaatlogConfig.timezone`、environment mapping。
- Produces: `PublicationStatus`、`Post`、`parse_datetime()`、`publication_status()`、`resolve_build_time()`。

- [ ] **Step 1: 4状態と境界の parameterized failing test を書く**

```python
@pytest.mark.parametrize(
    ("published", "expires", "expected"),
    [
        (None, None, PublicationStatus.DRAFT),
        ("2026-08-02T00:00:00Z", None, PublicationStatus.SCHEDULED),
        ("2026-08-01T00:00:00Z", None, PublicationStatus.PUBLISHED),
        ("2026-07-01T00:00:00Z", "2026-08-01T00:00:00Z", PublicationStatus.EXPIRED),
    ],
)
def test_publication_status(published, expires, expected):
    now = datetime(2026, 8, 1, tzinfo=UTC)
    published_at = parse_optional_datetime(published, ZoneInfo("UTC"))
    expires_at = parse_optional_datetime(expires, ZoneInfo("UTC"))
    assert publication_status(published_at, expires_at, now) is expected
```

`SOURCE_DATE_EPOCH`、offset なし日時、DST fold／gap、expires without published、expires <= published も個別 test にする。

- [ ] **Step 2: model／clock test が未実装で失敗することを確認する**

Run: `uv run pytest tests/unit/test_model.py tests/unit/test_clock.py -v`

Expected: FAIL because model symbols are missing。

- [ ] **Step 3: pure model と clock を実装する**

```python
class PublicationStatus(StrEnum):
    DRAFT = "draft"
    SCHEDULED = "scheduled"
    PUBLISHED = "published"
    EXPIRED = "expired"


@dataclass(frozen=True, slots=True)
class Post:
    docname: str
    source_path: str
    title: str
    slug: str
    published_at: datetime | None
    expires_at: datetime | None
    tags: tuple[str, ...]
    categories: tuple[str, ...]
    authors: tuple[str, ...]
    excerpt: str | None
    image_uri: str | None
    canonical_url: str | None
    external_url: str | None
    status: PublicationStatus
```

`parse_optional_datetime(value, timezone)` は `None` を保持し、offset ありをそのまま、offset なしを `ZoneInfo` へ割り当て、UTC round-trip が一意でない fold／gap を `maatlog.datetime.invalid` とする。`resolve_build_time(environ, clock)` は `SOURCE_DATE_EPOCH` を優先し、system clock を高々1回呼ぶ。`extension.py` の `config-inited` handler は設定検証と同じ event で build time を application の build-local state へ保存し、後続 handler は再取得しない。

- [ ] **Step 4: model／clock test を通す**

Run: `uv run pytest tests/unit/test_model.py tests/unit/test_clock.py -v`

Expected: PASS with all four statuses and boundary cases。

- [ ] **Step 5: model と clock を commit する**

```bash
git add src/maatlog/model.py src/maatlog/clock.py src/maatlog/extension.py tests/unit/test_model.py tests/unit/test_clock.py
git commit -m "feat: model MaatLog publication state"
```

### Task 4: reST／MyST metadata normalization

**Files:**
- Create: `src/maatlog/metadata.py`
- Modify: `src/maatlog/domain.py`
- Modify: `src/maatlog/extension.py`
- Create: `tests/unit/test_metadata.py`
- Create: `tests/integration/test_authoring.py`
- Create: `tests/conftest.py`

**Interfaces:**
- Consumes: `nodes.document`、docname、source path、`MaatlogConfig`、build time。
- Produces: `extract_post(document, context) -> Post | None`、`MaatlogDomain.data["posts_by_docname"]`。

- [ ] **Step 1: parser parity の failing integration test を書く**

```python
def test_rst_and_myst_produce_equal_posts(make_sphinx):
    app = make_sphinx(
        files={
            "rst-post.rst": RST_POST,
            "md-post.md": MYST_POST,
        },
        source_date_epoch="1785542400",
    )
    app.build()
    posts = app.env.get_domain("maatlog").data["posts_by_docname"]
    assert replace(posts["rst-post"], docname="same", source_path="same") == replace(
        posts["md-post"], docname="same", source_path="same"
    )
```

別 test で unknown key、metadata without post、missing title／slug、list normalization、invalid URL、external without excerpt、全診断位置を確認する。

- [ ] **Step 2: parity test が投稿未収集で失敗することを確認する**

Run: `uv run pytest tests/unit/test_metadata.py tests/integration/test_authoring.py -v`

Expected: FAIL because `posts_by_docname` is empty。

- [ ] **Step 3: doctree adapter と event handler を実装する**

```python
KNOWN_KEYS = frozenset({
    "maatlog-post", "maatlog-published-at", "maatlog-expires-at",
    "maatlog-slug", "maatlog-tags", "maatlog-categories",
    "maatlog-authors", "maatlog-excerpt", "maatlog-image",
    "maatlog-canonical-url", "maatlog-external-url",
})


def extract_post(document: nodes.document, context: CollectionContext) -> Post | None:
    fields = extract_leading_metadata(document)
    validate_known_keys(fields, KNOWN_KEYS)
    marker = normalize_post_marker(fields.get("maatlog-post"))
    if marker is not True:
        validate_no_post_only_fields(fields)
        return None
    return normalize_post(fields, document_title(document), context)
```

同じ module に次の内部 input types を定義する。

```python
@dataclass(frozen=True, slots=True)
class RawMetadataValue:
    value: object
    source: str
    line: int


@dataclass(frozen=True, slots=True)
class CollectionContext:
    docname: str
    source_path: str
    config: MaatlogConfig
    build_time: datetime
    note_dependency: Callable[[Path], None]
```

`normalize_post_marker()` は MyST boolean と reST の case-insensitive `true`／`false` だけを受理し、その他を `maatlog.metadata.type` とする。`doctree-read` handler は現在 docname を取得し、既存 entry を置換する。field value と source line は `RawMetadataValue` に保持し、YAML sequence と comma-separated scalar を同じ tuple にする。数値は文字列化しない。

- [ ] **Step 4: parity、schema、通常文書共存 test を通す**

Run: `uv run pytest tests/unit/test_metadata.py tests/integration/test_authoring.py -v`

Expected: PASS。`.rst` と `.md` の `Post` は source identity 以外同値。

- [ ] **Step 5: metadata collector を commit する**

```bash
git add src/maatlog/metadata.py src/maatlog/domain.py src/maatlog/extension.py tests/conftest.py tests/unit/test_metadata.py tests/integration/test_authoring.py
git commit -m "feat: normalize reST and MyST posts"
```

### Task 5: 代表画像依存と段階1品質 gate

**Files:**
- Create: `src/maatlog/images.py`
- Modify: `src/maatlog/metadata.py`
- Modify: `tests/integration/test_authoring.py`
- Create: `tests/integration/test_images.py`

**Interfaces:**
- Consumes: source document path、raw `maatlog-image`、Sphinx environment。
- Produces: validated source-relative URI、`env.note_dependency()` registration。

- [ ] **Step 1: missing／escape／dependency の failing test を書く**

```python
def test_image_is_validated_and_registered(make_sphinx):
    app = make_sphinx(files={"post.rst": POST_WITH_IMAGE, "cover.png": b"png"})
    app.build()
    assert app.env.dependencies["post"] == {app.srcdir / "cover.png"}


@pytest.mark.parametrize("uri", ["missing.png", "../../outside.png", "https://example.com/a.png"])
def test_invalid_image_fails(make_sphinx, uri):
    app = make_sphinx(files={"post.rst": post_with_image(uri)})
    with pytest.raises(MaatlogBuildError, match="maatlog.image"):
        app.build()
```

- [ ] **Step 2: image test が依存未登録で失敗することを確認する**

Run: `uv run pytest tests/integration/test_images.py -v`

Expected: FAIL on missing dependency and validation。

- [ ] **Step 3: safe image resolver を実装する**

```python
def validate_image_uri(uri: str, *, source: Path, srcdir: Path) -> Path:
    parsed = urlsplit(uri)
    if parsed.scheme or parsed.netloc or parsed.query or parsed.fragment:
        raise image_invalid(uri)
    candidate = (source.parent / unquote(parsed.path)).resolve()
    if not candidate.is_relative_to(srcdir.resolve()) or not candidate.is_file():
        raise image_missing_or_unsafe(uri)
    return candidate
```

resolver 成功後だけ `env.note_dependency(candidate)` を呼ぶ。symlink 解決後に source directory 外なら拒否する。

- [ ] **Step 4: 段階1の全 test と品質 command を実行する**

Run: `uv run pytest -v && uv run ruff format --check src tests && uv run ruff check src tests && uv run mypy`

Expected: 全 command exit 0、unexpected warning なし。

- [ ] **Step 5: 画像統合を commit する**

```bash
git add src/maatlog/images.py src/maatlog/metadata.py tests/integration
git commit -m "feat: validate MaatLog representative images"
```
