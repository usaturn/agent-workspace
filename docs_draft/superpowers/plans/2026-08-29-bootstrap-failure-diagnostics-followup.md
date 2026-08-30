# Bootstrap 失敗診断の積み残し解消 実装計画

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Issue #17 が列挙する `prepare_bootstrap_export` / bootstrap CLI 経路の診断欠陥 4 件を修正し、未テストだった失敗 arm をテストで固定する。

**Architecture:** 全て `tools/public_sync` 内の局所修正。(1) `prepare_bootstrap_export` の mutation 後 `try` block に `UnsafeEntryError` / `OSError` の注釈 arm を追加、(2) destination の事前検証を `rev-parse --git-dir` 単独から `--show-toplevel` のルート一致確認 + `stderr` 表示へ強化、(3) `bootstrap_failure_suffix()` ヘルパを新設して `operations.py` と `cli.py` で文言を共有、(4) 未カバーの `SecretLeakError` / `RepositoryError` / 新規 arm を parametrize テストで固定する。

**Tech Stack:** Python 3.14, pytest, Pyright (strict), ruff, uv / uv_build

**Spec:** GitHub Issue #17「bootstrap の失敗診断の積み残し（未 suffix の例外経路、--git-dir 判定、SecretLeakError arm の未テスト）」 https://github.com/usaturn/maatlog-poc/issues/17 （出典: PR #15 全体コードレビュー `404ce5d..f4f47d3` の Minor 2 / 3 / 4 / 5）

## Global Constraints

- 実行は `origin/main` (`889d54f`) から作成した worktree + feature ブランチ `fix/bootstrap-failure-diagnostics-followup` のみ。ローカル `main` は作らず、`main` 上では commit しない。
- 全 Python ツールの実行は `uv` 経由（`uv run ...`）。
- Pyright strict / ruff (line-length 119, select F,B,I,E,W) / pytest (`--import-mode=importlib`) を通す。
- エラーメッセージは既存の文体（英語・小文・末尾句点なし・`{文}; {文}` の連結）に揃える。
- `docs_draft/` の既存ファイルは読まない・変更しない（本計画ファイルの追加のみ）。
- 親リポジトリの full verification の前に `git submodule update --init public` を実行する。
- push / PR 作成は Task 5 まで行わない。マージは人間が実施する。

## File Structure

- 変更: `tools/public_sync/operations.py`
  - `bootstrap_failure_suffix()` ヘルパ新設（Task 4）
  - `prepare_bootstrap_export()`: git-dir 判定の強化（Task 3）、例外 arm 追加（Task 2）、suffix 生成をヘルパへ置換（Task 4）
- 変更: `tools/public_sync/cli.py`
  - `_cmd_export()` の bootstrap 分岐: `run_git(..., "rev-parse", "HEAD")` 失敗時に suffix 注釈（Task 4）
- 変更: `tools/public_sync/tests/test_bootstrap_export.py`
  - 全タスクのテスト追加・更新
- 追加: `docs_draft/superpowers/plans/2026-08-29-bootstrap-failure-diagnostics-followup.md`（本ファイル）

---

### Task 1: worktree 準備 + 既存失敗 arm のテスト固定（Issue #17 項目 4）

`prepare_bootstrap_export` の既存 `except` arm（scanner 系・`RepositoryError`）は本タスク以降の実装変更で壊れ得るため、まず現状の挙動をテストで固定する。`SecretLeakError` arm はセキュリティ上重要な経路だが未テスト（Issue 項目 4）。`RepositoryError` arm は parity 失敗経路で固定する。生産コード変更なしで全テストが通る（regression guard）。

**Files:**
- Modify: `tools/public_sync/tests/test_bootstrap_export.py`
- Create (commit only): `docs_draft/superpowers/plans/2026-08-29-bootstrap-failure-diagnostics-followup.md`

**Interfaces:**
- Consumes: `tools.public_sync.operations.prepare_bootstrap_export(parent, destination, manifest) -> BootstrapResult`、fixture `repo_pair` / `manifest` / `unborn_public` / `fake_scanner`（`tests/conftest.py`・同テストファイル定義）
- Produces: 以降のタスクが頼るテストベースライン（緑）。`operations.scan_generated_tree` / `operations._stage_shared_roots` を monkeypatch で差し替えるパターン

- [ ] **Step 1: worktree を作成し、依存関係を同期する**

superpowers:using-git-worktrees に従い、`origin/main` からブランチ `fix/bootstrap-failure-diagnostics-followup` で worktree を作成する（リポジトリ外の新規作業ディレクトリ）。以降の全ステップはこの worktree で実行する。

```bash
uv sync --locked --all-groups
```

- [ ] **Step 2: 本計画ファイルを worktree へ複製して commit する**

メインチェックアウトの `docs_draft/superpowers/plans/2026-08-29-bootstrap-failure-diagnostics-followup.md` を worktree の同パスへコピーする。

```bash
git add docs_draft/superpowers/plans/2026-08-29-bootstrap-failure-diagnostics-followup.md
git commit -m "docs: bootstrap 失敗診断フォローアップの実装計画を追加"
```

- [ ] **Step 3: scanner 失敗テストを `SecretLeakError` 込みで parametrize 化する**

`tools/public_sync/tests/test_bootstrap_export.py` の import 1 行を以下へ置き換え（14 行目付近）:

```python
from tools.public_sync.safety import ScannerUnavailableError, SecretLeakError
```

既存の `test_bootstrap_reports_modified_destination_after_scanner_failure`（275-292 行）を以下へ置き換える:

```python
@pytest.mark.parametrize("error_type", [ScannerUnavailableError, SecretLeakError])
def test_bootstrap_reports_modified_destination_after_scanner_failure(
    repo_pair: RepoPair,
    manifest: Manifest,
    unborn_public: Path,
    monkeypatch: pytest.MonkeyPatch,
    error_type: type[RuntimeError],
) -> None:
    _seed_parent_shared(repo_pair)

    def failing_scan(*_args: object, **_kwargs: object) -> None:
        raise error_type("gitleaks reported a problem")

    monkeypatch.setattr(operations, "scan_generated_tree", failing_scan)

    with pytest.raises(error_type, match="destination left modified.*clean unborn"):
        prepare_bootstrap_export(repo_pair.parent, unborn_public.resolve(), manifest)

    assert repo_pair.git(unborn_public, "status", "--porcelain")
    assert repo_pair.git(unborn_public, "rev-list", "--all") == ""
```

- [ ] **Step 4: `RepositoryError` arm を parity 失敗で固定するテストを追加する**

同ファイル末尾へ追加する。`_stage_shared_roots` の後にファイルを壊して digest 不一致を能動的に作り、`except RepositoryError` arm の注釈を検証する:

```python
def test_bootstrap_reports_modified_destination_on_parity_failure(
    repo_pair: RepoPair,
    manifest: Manifest,
    unborn_public: Path,
    fake_scanner: FakeScanner,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _seed_parent_shared(repo_pair)
    stage_shared_roots = operations._stage_shared_roots

    def corrupt_after_stage(worktree: Path, shared_roots: tuple[PurePosixPath, ...]) -> None:
        stage_shared_roots(worktree, shared_roots)
        (worktree / "README.rst").write_text("corrupted after staging\n")

    monkeypatch.setattr(operations, "_stage_shared_roots", corrupt_after_stage)

    with pytest.raises(RepositoryError, match="parity failed.*destination left modified.*clean unborn"):
        prepare_bootstrap_export(repo_pair.parent, unborn_public.resolve(), manifest)

    assert fake_scanner.paths == []
```

- [ ] **Step 5: テストを実行して全緑を確認する**

Run: `uv run pytest tools/public_sync/tests/test_bootstrap_export.py -v`
Expected: 新規・更新テスト（parametrize 2 件 + parity 1 件）を含む全テストが PASS。

- [ ] **Step 6: 品質ゲートを通す**

Run: `uv run ruff format --check tools/public_sync && uv run ruff check tools/public_sync && uv run pyright tools/public_sync`
Expected: 全てクリーン。`ruff format`（`--check` なし）で整形してから再チェックしてよい。

- [ ] **Step 7: Commit**

```bash
git add tools/public_sync/tests/test_bootstrap_export.py
git commit -m "test: bootstrap の scanner/parity 失敗 arm を SecretLeakError 込みで固定"
```

---

### Task 2: `UnsafeEntryError` / `OSError` への `failure_suffix` 注釈（Issue #17 項目 1）

`prepare_bootstrap_export` の `try` 内で `materialize()` 等から発生し得る `UnsafeEntryError` / `OSError` は現状どの `except` にも掛からず、復旧案内なしで escape する。`prepare_import` / `prepare_export` と同じ方針で注釈 arm を追加する。

**Files:**
- Modify: `tools/public_sync/operations.py:33`（snapshot import 行）, `tools/public_sync/operations.py:302-316`（try/except 塊）
- Test: `tools/public_sync/tests/test_bootstrap_export.py`

**Interfaces:**
- Consumes: Task 1 のテストベースライン。`operations.materialize` はモジュール属性参照で呼ばれるため monkeypatch 可能
- Produces: `prepare_bootstrap_export` が `try` 内で発生した `UnsafeEntryError` / `OSError` を「原文 + `; ` + `failure_suffix`」で再送出する契約（型は保存する）

- [ ] **Step 1: 失敗テストを書く**

`test_bootstrap_export.py` に import を追加（`safety` import の次、`tests.conftest` import の前）:

```python
from tools.public_sync.snapshot import UnsafeEntryError
```

ファイル末尾へ追加:

```python
@pytest.mark.parametrize("error_type", [UnsafeEntryError, OSError])
def test_bootstrap_reports_modified_destination_after_materialize_failure(
    repo_pair: RepoPair,
    manifest: Manifest,
    unborn_public: Path,
    fake_scanner: FakeScanner,
    monkeypatch: pytest.MonkeyPatch,
    error_type: type[Exception],
) -> None:
    _seed_parent_shared(repo_pair)

    def failing_materialize(*_args: object, **_kwargs: object) -> None:
        raise error_type("materialize failed mid-write")

    monkeypatch.setattr(operations, "materialize", failing_materialize)

    with pytest.raises(error_type, match="destination left modified.*clean unborn"):
        prepare_bootstrap_export(repo_pair.parent, unborn_public.resolve(), manifest)

    assert fake_scanner.paths == []
```

- [ ] **Step 2: テストを実行して失敗を確認する**

Run: `uv run pytest tools/public_sync/tests/test_bootstrap_export.py::test_bootstrap_reports_modified_destination_after_materialize_failure -v`
Expected: 2 件とも FAIL（例外は suffix なしで escape するため `match` が不一致）。

- [ ] **Step 3: 実装する**

`operations.py` 33 行目の import を以下へ置き換え:

```python
from tools.public_sync.snapshot import Snapshot, UnsafeEntryError, materialize, snapshot_commit, snapshot_worktree
```

`prepare_bootstrap_export` の `except` 塊（302-316 行の `try` の後ろ）を以下へ置き換え（`RepositoryError` arm の後に 1 行 arm を追加）:

```python
    except (SecretLeakError, ScannerUnavailableError) as error:
        raise type(error)(f"{error}; {failure_suffix}") from error
    except RepositoryError as error:
        raise RepositoryError(f"{error}; {failure_suffix}") from error
    except (UnsafeEntryError, OSError) as error:
        raise type(error)(f"{error}; {failure_suffix}") from error
```

- [ ] **Step 4: テストを実行して成功を確認する**

Run: `uv run pytest tools/public_sync/tests/test_bootstrap_export.py -v`
Expected: 全テスト PASS（新規 2 件 + Task 1 までの既存全て）。

- [ ] **Step 5: 品質ゲートを通す**

Run: `uv run ruff format --check tools/public_sync && uv run ruff check tools/public_sync && uv run pyright tools/public_sync`
Expected: クリーン。

- [ ] **Step 6: Commit**

```bash
git add tools/public_sync/operations.py tools/public_sync/tests/test_bootstrap_export.py
git commit -m "fix: bootstrap materialize 中の UnsafeEntryError/OSError に復旧案内を付与"
```

---

### Task 3: destination をリポジトリルートに限定し、`stderr` を報告する（Issue #17 項目 2）

現状の `rev-parse --git-dir` 判定は (a) 親リポジトリの subdirectory を受理してしまう（最悪ケース: unborn clone 配下の subdirectory へ materialize/stage する）、(b) `stderr` を破棄するため `dubious ownership`（exit 128）等を「not a Git repository」と誤報する。`--show-toplevel` の一致確認と `stderr` の表示で両方を塞ぐ。副次効果として bare リポジトリも `--show-toplevel` 失敗（exit 128）で早期に拒否される。

**Files:**
- Modify: `tools/public_sync/operations.py:253-258`（docstring）, `tools/public_sync/operations.py:276-278`（git-dir 判定）
- Test: `tools/public_sync/tests/test_bootstrap_export.py`

**Interfaces:**
- Consumes: `tools.public_sync.git.run_git_result(dest_abs, *args) -> subprocess.CompletedProcess[str]`
- Produces: destination がリポジトリの作業ツリールートそのものでない限り `prepare_bootstrap_export` は `RepositoryError`（メッセージに `not the repository root` / `not a Git work tree` / git 由来の `fatal:` 詳細を含む）で失敗する契約

- [ ] **Step 1: 失敗テストを書く**

`test_bootstrap_export.py` の `test_bootstrap_rejects_non_git_directory`（259-272 行）の `pytest.raises` 行を、`stderr` 詳細の表示を検証する形へ強化する:

```python
    with pytest.raises(RepositoryError, match=r"not a Git repository: .* \(fatal: not a Git repository"):
```

ファイル末尾へ 2 件追加:

```python
def test_bootstrap_rejects_subdirectory_of_repository(
    repo_pair: RepoPair,
    manifest: Manifest,
    tmp_path: Path,
    fake_scanner: FakeScanner,
) -> None:
    _seed_parent_shared(repo_pair)
    outer = tmp_path / "outer"
    subprocess.run(
        ["git", "init", "--initial-branch=main", str(outer)],
        check=True,
        capture_output=True,
    )
    destination = outer / "subdir"
    destination.mkdir()

    with pytest.raises(RepositoryError, match="not the repository root"):
        prepare_bootstrap_export(repo_pair.parent, destination.resolve(), manifest)

    assert fake_scanner.paths == []


def test_bootstrap_rejects_bare_repository(
    repo_pair: RepoPair,
    manifest: Manifest,
    tmp_path: Path,
    fake_scanner: FakeScanner,
) -> None:
    _seed_parent_shared(repo_pair)
    destination = tmp_path / "bare.git"
    subprocess.run(
        ["git", "init", "--bare", "--initial-branch=main", str(destination)],
        check=True,
        capture_output=True,
    )

    with pytest.raises(RepositoryError, match="not a Git work tree"):
        prepare_bootstrap_export(repo_pair.parent, destination.resolve(), manifest)

    assert fake_scanner.paths == []
```

- [ ] **Step 2: テストを実行して失敗を確認する**

Run: `uv run pytest tools/public_sync/tests/test_bootstrap_export.py -v`
Expected: `test_bootstrap_rejects_subdirectory_of_repository`（subdirectory が受理されてしまう）と `test_bootstrap_rejects_bare_repository`（`--git-dir` を通過してしまう）、強化した `test_bootstrap_rejects_non_git_directory`（`fatal:` 詳細がメッセージに出ない）が FAIL。

- [ ] **Step 3: 実装する**

`operations.py` の `prepare_bootstrap_export` の docstring（253-258 行）の第 1 文を以下へ置き換え:

```python
    """Materialize shared files into a clean unborn public clone for the first release.

    Destination must be an absolute path to the root of a Git repository with no
    commits, an empty porcelain status, and ``origin`` set to
    ``manifest.public_remote``. Does not commit or push. Scans the whole
    destination after staging.
    """
```

git-dir 判定（276-278 行）を以下へ置き換え:

```python
    git_dir = run_git_result(dest_abs, "rev-parse", "--git-dir")
    if git_dir.returncode != 0:
        detail = (git_dir.stderr or git_dir.stdout or "").strip()
        raise RepositoryError(f"bootstrap destination is not a Git repository: {dest_abs} ({detail})")

    toplevel = run_git_result(dest_abs, "rev-parse", "--show-toplevel")
    if toplevel.returncode != 0:
        detail = (toplevel.stderr or toplevel.stdout or "").strip()
        raise RepositoryError(f"bootstrap destination is not a Git work tree: {dest_abs} ({detail})")
    if Path(toplevel.stdout.strip()).resolve() != dest_abs:
        raise RepositoryError(
            f"bootstrap destination is not the repository root: {dest_abs} "
            f"(repository root: {toplevel.stdout.strip()})"
        )
```

（`Path` は import 済み。`dest_abs` は関数冒頭で `resolve()` 済みのため比較は正規化済み同士になる。）

- [ ] **Step 4: テストを実行して成功を確認する**

Run: `uv run pytest tools/public_sync/tests/test_bootstrap_export.py -v`
Expected: 全テスト PASS（`unborn_public` fixture は実ディレクトリがルートなので新チェックを通過し続ける）。

- [ ] **Step 5: 品質ゲートを通す**

Run: `uv run ruff format --check tools/public_sync && uv run ruff check tools/public_sync && uv run pyright tools/public_sync`
Expected: クリーン。

- [ ] **Step 6: Commit**

```bash
git add tools/public_sync/operations.py tools/public_sync/tests/test_bootstrap_export.py
git commit -m "fix: bootstrap destination をリポジトリルートに限定し git の stderr を報告"
```

---

### Task 4: bootstrap 成功後の親 HEAD 取得失敗に状態ヒントを付ける（Issue #17 項目 3）

`cli.py` の `_cmd_export` bootstrap 分岐は、`prepare_bootstrap_export` が destination を populate/stage した**後**に `run_git(parent, "rev-parse", "HEAD")` を呼ぶ。ここで失敗すると `git rev-parse HEAD failed in ...` しか出ず、リトライも `ensure_clean` の `dirty worktree at ...` で落ちる。`operations.py` と同じ「destination left modified」文言を `bootstrap_failure_suffix()` ヘルパとして共有し、両所で使う。

**Files:**
- Modify: `tools/public_sync/operations.py`（ヘルパ新設 + `failure_suffix` 生成の置換）, `tools/public_sync/cli.py:22-26`（import）, `tools/public_sync/cli.py:206-210`（bootstrap 分岐）
- Test: `tools/public_sync/tests/test_bootstrap_export.py`

**Interfaces:**
- Consumes: `tools.public_sync.model.BootstrapResult.destination: Path`
- Produces: `operations.bootstrap_failure_suffix(destination: Path) -> str`。文言は `bootstrap destination left modified at {destination}; inspect `git status --short` and restore it to a clean unborn state before retrying`（現行の `failure_suffix` リテラルと同一）

- [ ] **Step 1: CLI テストにヒントの検証を追加する（失敗テスト）**

`test_bootstrap_export.py` の `test_bootstrap_cli_maps_parent_head_failure_to_environment`（295-324 行）末尾の検証を以下へ置き換え:

```python
    captured = capsys.readouterr()
    assert exit_code is ExitCode.ENVIRONMENT
    assert captured.out == ""
    assert "git rev-parse HEAD failed" in captured.err
    assert "bootstrap destination left modified" in captured.err
```

- [ ] **Step 2: テストを実行して失敗を確認する**

Run: `uv run pytest tools/public_sync/tests/test_bootstrap_export.py::test_bootstrap_cli_maps_parent_head_failure_to_environment -v`
Expected: FAIL（`bootstrap destination left modified` が stderr に出ない）。

- [ ] **Step 3: `operations.py` にヘルパを新設し `failure_suffix` を置換する**

`_destination_is_inside_parent` の直後・`prepare_bootstrap_export` の直前に追加:

```python
def bootstrap_failure_suffix(destination: Path) -> str:
    """Recovery guidance appended to failures that fire after bootstrap mutates *destination*."""
    return (
        f"bootstrap destination left modified at {destination}; "
        "inspect `git status --short` and restore it to a clean unborn state before retrying"
    )
```

`prepare_bootstrap_export` 内の `failure_suffix = (...)` 代入（297-300 行）を以下へ置き換え:

```python
    failure_suffix = bootstrap_failure_suffix(dest_abs)
```

- [ ] **Step 4: `cli.py` の bootstrap 分岐を注釈する**

`cli.py` 22-26 行の import を以下へ置き換え:

```python
from tools.public_sync.operations import (
    AckRequired,
    MergeConflictError,
    UnsafeSyncError,
    bootstrap_failure_suffix,
)
```

`_cmd_export` の bootstrap 分岐（206-210 行）を以下へ置き換え:

```python
    if bootstrap_to is not None:
        prepared = prepare_bootstrap_export(parent, bootstrap_to, loaded)
        try:
            target_oid = run_git(parent, "rev-parse", "HEAD")
        except RepositoryError as error:
            raise RepositoryError(f"{error}; {bootstrap_failure_suffix(prepared.destination)}") from error
        _print_json(_operation_payload_from_bootstrap(prepared, target_oid=target_oid))
        return ExitCode.OK
```

- [ ] **Step 5: テストを実行して成功を確認する**

Run: `uv run pytest tools/public_sync/tests/test_bootstrap_export.py tools/public_sync/tests/test_cli.py -v`
Expected: 全テスト PASS（exit code は従来どおり `ENVIRONMENT`。`RepositoryError` → ENVIRONMENT の対応は不変）。

- [ ] **Step 6: 品質ゲートを通す**

Run: `uv run ruff format --check tools/public_sync && uv run ruff check tools/public_sync && uv run pyright tools/public_sync`
Expected: クリーン。

- [ ] **Step 7: Commit**

```bash
git add tools/public_sync/operations.py tools/public_sync/cli.py tools/public_sync/tests/test_bootstrap_export.py
git commit -m "fix: bootstrap 後の親 HEAD 取得失敗で destination の変更状態を報告"
```

---

### Task 5: full verification と PR 作成

**Files:**
- なし（検証のみ）

**Interfaces:**
- Consumes: Task 1-4 の全 commit
- Produces: `origin/main` へ取り込み可能な PR

- [ ] **Step 1: submodule を初期化する**

```bash
git submodule update --init public
```

- [ ] **Step 2: full verification を実行する**

Run: `./scripts/ci/verify.sh full`
Expected: pytest 全件・`ruff format --check`・`ruff check`・`pyright`・`uv build`・`twine check`・acceptance が全て成功。

- [ ] **Step 3: ブランチを push して PR を作成する**

```bash
git push -u origin fix/bootstrap-failure-diagnostics-followup
gh pr create \
  --title "fix: bootstrap の失敗診断の積み残しを解消 (#17)" \
  --body "Closes #17

PR #15 レビュー（\`404ce5d..f4f47d3\`）Minor 2-5 の follow-up。

- \`UnsafeEntryError\` / \`OSError\` が \`failure_suffix\` を受け取らず escape する経路を注釈（項目 1）
- \`rev-parse --git-dir\` 判定を \`--show-toplevel\` のルート一致確認へ強化し、\`stderr\` を報告（項目 2）
- bootstrap 成功後の \`rev-parse HEAD\` 失敗に destination の変更状態ヒントを付与（項目 3）
- 未テストだった \`SecretLeakError\` / parity \`RepositoryError\` の arm をテストで固定（項目 4）"
```

- [ ] **Step 4: 結果を報告して終了する**

PR URL を報告する。マージは実施しない（人間が実行する）。
