# MaatLog MVP 02: Domain, Taxonomy, and References Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 投稿・分類索引を増分／並列安全に永続化し、5種類の MaatLog role と Sphinx inventory を提供する。

**Architecture:** `MaatlogDomain` が docname 単位の投稿を永続化し、master process の `env-updated` で slug、分類、公開スナップショットを決定論的に再構築する。role は Domain resolver を使い、HTML 対応 Builder と非 HTML Builder で target 表現だけを切り替える。

**Tech Stack:** Python 3.14、Sphinx Domain/ObjectDescription/XRefRole API、pytest、Sphinx testing

## Global Constraints

- Plan 01 の `Post`、`MaatlogConfig`、`Diagnostic` の型名と意味を変更しない。
- slug 重複は全公開状態を対象にする。
- 公開年月は `maatlog_timezone` の暦年月から導出する。
- 全体索引は source 読込順、worker、hash seed に依存させない。
- post role は source docname、分類 role は公開 archive docname を参照する。
- 各 task をテスト先行かつ独立 commit にする。

## File Map

- `src/maatlog/domain.py`: Domain data、purge、merge、index、resolver、inventory
- `src/maatlog/taxonomy.py`: 分類 label、membership、month derivation
- `src/maatlog/references.py`: role と non-HTML inline fallback
- `src/maatlog/extension.py`: lifecycle wiring と安全性 metadata
- `tests/unit/test_taxonomy.py`: allowlist、month、公開順
- `tests/integration/test_domain.py`: purge／merge／duplicate
- `tests/integration/test_references.py`: role、Python domain、inventory
- `tests/integration/test_incremental.py`: add/change/delete／parallel equivalence

---

### Task 1: 決定論的な分類索引と公開スナップショット

**Files:**
- Create: `src/maatlog/taxonomy.py`
- Modify: `src/maatlog/domain.py`
- Create: `tests/unit/test_taxonomy.py`
- Create: `tests/integration/test_domain.py`

**Interfaces:**
- Consumes: `Mapping[str, Post]`、`MaatlogConfig`。
- Produces: `DomainIndex`、`build_domain_index(posts, config) -> DomainIndex`、`MaatlogDomain.published_posts()`。

- [ ] **Step 1: 順序・month・allowlist・duplicate の failing test を書く**

```python
def test_domain_index_is_stable_and_uses_site_timezone(posts, config):
    index = build_domain_index(dict(reversed(list(posts.items()))), config)
    assert [post.slug for post in index.published] == ["new", "same-a", "same-b", "old"]
    assert index.members[TaxonomyAxis.MONTH]["2026-08"] == ("late-utc",)


def test_duplicate_slug_reports_all_locations(posts, config):
    with pytest.raises(MaatlogBuildError) as error:
        build_domain_index(posts_with_duplicate_draft_and_public(), config)
    assert error.value.diagnostics[0].code == "maatlog.slug.duplicate"
    assert "draft.rst" in error.value.diagnostics[0].message
    assert "public.md" in error.value.diagnostics[0].message
```

- [ ] **Step 2: test が `DomainIndex` 未定義で失敗することを確認する**

Run: `uv run pytest tests/unit/test_taxonomy.py tests/integration/test_domain.py -v`

Expected: FAIL on missing index symbols。

- [ ] **Step 3: taxonomy projection と index rebuild を実装する**

```python
@dataclass(frozen=True, slots=True)
class DomainIndex:
    docname_by_slug: Mapping[str, str]
    members: Mapping[TaxonomyAxis, Mapping[str, tuple[str, ...]]]
    labels: Mapping[TaxonomyAxis, Mapping[str, str]]
    published: tuple[Post, ...]


def published_sort_key(post: Post) -> tuple[float, str, str]:
    assert post.published_at is not None
    return (-post.published_at.timestamp(), post.slug, post.docname)
```

`build_domain_index()` は全投稿を slug 検査し、設定辞書が `None` の軸だけ自動登録する。`published_at.astimezone(config.timezone).strftime("%Y-%m")` で month を作り、公開投稿だけを membership sequence に含める。

- [ ] **Step 4: index test を通す**

Run: `uv run pytest tests/unit/test_taxonomy.py tests/integration/test_domain.py -v`

Expected: PASS。入力辞書順を変えた result が同値。

- [ ] **Step 5: taxonomy index を commit する**

```bash
git add src/maatlog/taxonomy.py src/maatlog/domain.py tests/unit/test_taxonomy.py tests/integration/test_domain.py
git commit -m "feat: index MaatLog posts and taxonomies"
```

### Task 2: purge、parallel merge、env-updated

**Files:**
- Modify: `src/maatlog/domain.py`
- Modify: `src/maatlog/extension.py`
- Modify: `tests/integration/test_domain.py`

**Interfaces:**
- Consumes: Sphinx `env-purge-doc`、`env-merge-info`、`env-updated` events。
- Produces: `purge_doc()`、`merge_domain_data()`、`finalize_domain()`。

- [ ] **Step 1: purge と merge conflict の failing test を追加する**

```python
def test_purge_removes_post_before_reindex(domain, post):
    domain.note_post(post)
    domain.clear_doc(post.docname)
    domain.finalize(config)
    assert post.docname not in domain.data["posts_by_docname"]


def test_merge_rejects_different_values_for_same_docname(domain, worker_domain):
    domain.note_post(post(slug="one"))
    worker_domain.note_post(post(slug="two"))
    with pytest.raises(MaatlogBuildError, match="maatlog.domain.merge-conflict"):
        domain.merge(worker_domain.data, {"post"})
```

- [ ] **Step 2: lifecycle test が古い entry 残存で失敗することを確認する**

Run: `uv run pytest tests/integration/test_domain.py -v`

Expected: FAIL on purge／merge assertions。

- [ ] **Step 3: lifecycle handler を実装する**

```python
def purge_doc(app: Sphinx, env: BuildEnvironment, docname: str) -> None:
    env.get_domain("maatlog").clear_doc(docname)


def merge_info(app: Sphinx, env: BuildEnvironment, docnames: set[str], other: BuildEnvironment) -> None:
    env.get_domain("maatlog").merge(other.get_domain("maatlog").data, docnames)


def finalize_domain(app: Sphinx, env: BuildEnvironment) -> None:
    env.get_domain("maatlog").finalize(MaatlogConfig.from_sphinx(app.config))
```

`extension.py` で3 event を登録する。merge は担当 docname だけを読み、同値なら idempotent、異値なら conflict とする。

- [ ] **Step 4: lifecycle test を通す**

Run: `uv run pytest tests/integration/test_domain.py -v`

Expected: PASS。

- [ ] **Step 5: lifecycle を commit する**

```bash
git add src/maatlog/domain.py src/maatlog/extension.py tests/integration/test_domain.py
git commit -m "feat: maintain MaatLog domain state"
```

### Task 3: 5種類の role と inventory

**Files:**
- Create: `src/maatlog/references.py`
- Modify: `src/maatlog/domain.py`
- Create: `tests/integration/test_references.py`

**Interfaces:**
- Consumes: canonical key、explicit title、Builder、`DomainIndex`。
- Produces: `post`、`tag`、`category`、`author`、`month` roles、`resolve_xref()`、`get_objects()`。

公開 role 名は `:maatlog:post:`、`:maatlog:tag:`、`:maatlog:category:`、`:maatlog:author:`、`:maatlog:month:` とし、Domain の `roles` mapping key はそれぞれ `post`、`tag`、`category`、`author`、`month` とする。

- [ ] **Step 1: HTML／text role と inventory の failing test を書く**

```python
def test_post_and_taxonomy_roles_resolve(make_sphinx):
    html = make_sphinx(files=REFERENCE_PROJECT, builder="html").build()
    assert link_target(html, "post-link").endswith("post.html")
    assert link_target(html, "tag-link").endswith("blog/tag/sphinx.html")


def test_non_html_taxonomy_role_becomes_label(make_sphinx):
    text = make_sphinx(files=REFERENCE_PROJECT, builder="text").build()
    assert "Sphinx" in text.output("index.txt")
    assert "blog/tag" not in text.output("index.txt")
```

Python autodoc page から post role、投稿から `:py:obj:` が解決する test と、`get_objects()` の5 type も確認する。

- [ ] **Step 2: role が unknown domain で失敗することを確認する**

Run: `uv run pytest tests/integration/test_references.py -v`

Expected: FAIL or warning for missing role registration。

- [ ] **Step 3: resolver と roles を実装する**

```python
class MaatlogXRefRole(XRefRole):
    warn_dangling = True


class MaatlogDomain(Domain):
    roles = {name: MaatlogXRefRole() for name in ("post", "tag", "category", "author", "month")}

    def resolve_xref(self, env, fromdocname, builder, typ, target, node, contnode):
        resolved = self.lookup(typ, target)
        if resolved is None:
            return None
        if typ != "post" and builder.name not in {"html", "dirhtml"}:
            return nodes.inline("", resolved.label)
        return make_refnode(builder, fromdocname, resolved.docname, resolved.anchor, contnode, resolved.label)
```

archive docname helper は Plan 04 と同じ signature `archive_docname(root, axis, key, page=1)` として `references.py` に先行実装し、Plan 04 が再利用する。

- [ ] **Step 4: reference integration test を通す**

Run: `uv run pytest tests/integration/test_references.py -v`

Expected: PASS with no unexpected missing-reference warning。

- [ ] **Step 5: references を commit する**

```bash
git add src/maatlog/references.py src/maatlog/domain.py tests/integration/test_references.py
git commit -m "feat: add MaatLog cross references"
```

### Task 4: 増分・並列同値性と安全性 flag

**Files:**
- Modify: `src/maatlog/extension.py`
- Create: `tests/integration/test_incremental.py`
- Create: `tests/integration/test_parallel.py`

**Interfaces:**
- Consumes: 完成した Domain lifecycle と roles。
- Produces: 検証済み `parallel_read_safe=True`。`parallel_write_safe` は Plan 05 完了まで `False` を維持する。

- [ ] **Step 1: add/change/delete と serial／parallel 比較 test を書く**

```python
def test_incremental_delete_matches_clean_build(project):
    first = project.build(reuse_environment=True)
    project.remove("removed-post.rst")
    incremental = project.build(reuse_environment=True)
    clean = project.build(reuse_environment=False)
    assert incremental.domain_data("maatlog") == clean.domain_data("maatlog")


def test_parallel_read_matches_serial(project):
    assert project.build(parallel=4).domain_data("maatlog") == project.build(parallel=1).domain_data("maatlog")
```

- [ ] **Step 2: 並列 test を実行して現在の flag／data 差を確認する**

Run: `uv run pytest tests/integration/test_incremental.py tests/integration/test_parallel.py -v`

Expected: test が PASS するまで `parallel_read_safe` を変更しない。差があれば source docname 単位 merge を修正する。

- [ ] **Step 3: 検証済み read safety を宣言する**

```python
return {
    "version": __version__,
    "env_version": DOMAIN_ENV_VERSION,
    "parallel_read_safe": True,
    "parallel_write_safe": False,
}
```

- [ ] **Step 4: Plan 01／02 の全 test と品質 gate を通す**

Run: `uv run pytest -v && uv run ruff format --check src tests && uv run ruff check src tests && uv run mypy`

Expected: 全 command exit 0。

- [ ] **Step 5: 並列読込対応を commit する**

```bash
git add src/maatlog/extension.py tests/integration/test_incremental.py tests/integration/test_parallel.py
git commit -m "test: verify MaatLog incremental domain builds"
```
