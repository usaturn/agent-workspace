=============================================
Devenv Root Migration Implementation Plan
=============================================

.. note::

   **For agentic workers:** REQUIRED SUB-SKILL: use
   ``superpowers:subagent-driven-development`` (recommended) or
   ``superpowers:executing-plans`` to implement this plan task-by-task. Steps
   use checkbox (``- [ ]``) syntax for tracking.

**Goal:** ``devenv`` にある個人開発環境を private 親ルートの追跡実体へ移し、旧
submodule を初期化しない fresh clone でも開発・テストできる状態を作る。

**Architecture:** 現在の gitlink を固定したまま、ルート定位置へ設定を機械コピーし、
旧パス依存だけを小さな修正で除去する。親専用 contract test が、実体追跡、旧 hook 除去、
``uv.lock`` と MIT License の追跡を固定する。

**Tech Stack:** Git worktree/submodule/bundle、Python 3.14、uv 0.12.2、pytest、Bash、
JSON/JSONC 設定。

グローバル制約
==============

* 開始点は ``origin/main``。ローカル ``main`` は作らない
* 実装 worktree は ``/workspaces/maatlog/.worktrees/devenv-root-migration``
* branch は ``feat/devenv-root-migration``
* 旧 ``devenv`` gitlink、``.gitmodules`` エントリ、remote は変更・削除しない
* root-required names は ``.agents``、``.claude``、``.codex``、``.devcontainer``、
  ``.mcp.json``、``CLAUDE.md``、``opencode.json`` の7件
* ``.claude/settings.local.json`` は個人 private 設定として意図的に追跡する
* ``devenv/.gitignore`` 自体はコピーせず、root の既存 ``__pycache__/`` 規則で copy 対象内の
  ignored Python cache を除外する
* Python tool はすべて ``uv`` 経由で実行する
* push、PR 作成、merge は行わない

ファイル構成
============

.. list-table::
   :header-rows: 1
   :widths: 38 62

   * - パス
     - 責務
   * - ``tools/devenv_migration/tests/test_root_contract.py``
     - root names の実体追跡、旧パス非依存、lock/license の回帰契約
   * - ``.agents/``、``.claude/``、``.codex/``
     - 親専有の coding-agent 設定と skill
   * - ``.devcontainer/``
     - 親専有の Dev Container 定義、install script、運用文書
   * - ``.devcontainer/docs/herdr-session-cwd-restore.md``
     - 現行 Herdr 復元文書の新しい定位置
   * - ``.mcp.json``、``CLAUDE.md``、``opencode.json``
     - 親専有のルート定位置設定
   * - ``.gitignore``
     - 上記7件と ``uv.lock`` を追跡可能にする
   * - ``uv.lock``
     - 共有する再現可能依存 lock
   * - ``LICENSE``
     - ``Copyright (c) 2026 usaturn`` の MIT License

Task 1: 実行 worktree と復元可能バックアップ
==============================================

**Files:**

* Create outside Git: ``/workspaces/maatlog/.restructure-backup/private-parent-public-sync/parent-all.bundle``
* Create outside Git: ``/workspaces/maatlog/.restructure-backup/private-parent-public-sync/devenv-all.bundle``
* Create outside Git: ``/workspaces/maatlog/.restructure-backup/private-parent-public-sync/baseline.txt``

**Interfaces:**

* Consumes: current parent ``origin/main`` and current ``devenv`` gitlink
* Produces: isolated implementation worktree and two verified Git bundles

- [ ] **Step 1: Confirm the source worktree is clean and resolve exact refs**

  Run:

  .. code-block:: bash

     cd /workspaces/maatlog
     test -z "$(git status --porcelain)"
     git fetch origin
     git rev-parse --verify origin/main
     git submodule status devenv
     git -C devenv rev-parse --verify HEAD
     git -C devenv fsck --no-dangling

  Expected: all commands exit 0; parent status is empty; ``devenv`` prints one gitlink.

- [ ] **Step 2: Create and verify persistent bundles**

  Run:

  .. code-block:: bash

     backup=/workspaces/maatlog/.restructure-backup/private-parent-public-sync
     mkdir -p "$backup"
     git bundle create "$backup/parent-all.bundle" --all
     git -C devenv bundle create "$backup/devenv-all.bundle" --all
     git bundle verify "$backup/parent-all.bundle"
     git bundle verify "$backup/devenv-all.bundle"
     {
       git rev-parse origin/main
       git ls-tree HEAD devenv
       git -C devenv rev-parse HEAD
       git -C devenv remote get-url origin
     } > "$backup/baseline.txt"

  Expected: both ``bundle verify`` commands report a complete bundle and exit 0.

- [ ] **Step 3: Create the implementation worktree without a local main branch**

  Run:

  .. code-block:: bash

     cd /workspaces/maatlog
     git worktree add .worktrees/devenv-root-migration \
       -b feat/devenv-root-migration origin/main
     git -C .worktrees/devenv-root-migration submodule update --init devenv
     git -C .worktrees/devenv-root-migration status --short --branch
     git -C .worktrees/devenv-root-migration/devenv status --short --branch

  Expected: parent is on ``feat/devenv-root-migration``; submodule is detached; both are clean.

Task 2: Root-required names を追跡実体へ移す
=============================================

**Files:**

* Create: ``tools/devenv_migration/tests/test_root_contract.py``
* Create by exact copy: ``.agents/``、``.claude/``、``.codex/``、``.devcontainer/``
* Create by exact copy: ``.mcp.json``、``CLAUDE.md``、``opencode.json``
* Modify: ``.gitignore``

**Interfaces:**

* Consumes: initialized ``devenv`` at the pinned gitlink
* Produces: seven root entries as ordinary tracked files/directories; ``root_entries()`` contract fixture

- [ ] **Step 1: Write the failing root tracking contract**

  Create ``tools/devenv_migration/tests/test_root_contract.py`` with:

  .. code-block:: python

     from __future__ import annotations

     import json
     import subprocess
     from pathlib import Path

     ROOT = Path(__file__).resolve().parents[3]
     ROOT_ENTRIES = (
         ".agents",
         ".claude",
         ".codex",
         ".devcontainer",
         ".mcp.json",
         "CLAUDE.md",
         "opencode.json",
     )


     def git(*args: str) -> str:
         return subprocess.run(
             ["git", *args], cwd=ROOT, check=True, text=True, capture_output=True
         ).stdout.strip()


     def test_root_entries_are_tracked_real_files() -> None:
         for relative in ROOT_ENTRIES:
             path = ROOT / relative
             assert path.exists(), relative
             assert not path.is_symlink(), relative
             git("ls-files", "--error-unmatch", relative)


     def test_devenv_submodule_remains_pinned() -> None:
         mode, kind, oid, name = git("ls-tree", "HEAD", "devenv").split()
         assert (mode, kind, name) == ("160000", "commit", "devenv")
         assert len(oid) == 40


     def test_old_devenv_drift_hook_is_absent() -> None:
         settings = json.loads((ROOT / ".claude/settings.json").read_text())
         assert "check-gitlink-drift.sh" not in json.dumps(settings)

  The final test intentionally fails until Task 3; keep it in the same contract file.

- [ ] **Step 2: Run the contract and verify the expected initial failure**

  Run:

  .. code-block:: bash

     cd /workspaces/maatlog/.worktrees/devenv-root-migration
     uv run pytest tools/devenv_migration/tests/test_root_contract.py -v

  Expected: ``test_root_entries_are_tracked_real_files`` fails because root entries are absent.

- [ ] **Step 3: Copy the pinned submodule content to root**

  Run:

  .. code-block:: bash

     set -euo pipefail
     cd /workspaces/maatlog/.worktrees/devenv-root-migration
     test "$(pwd -P)" = \
       "/workspaces/maatlog/.worktrees/devenv-root-migration"
     for entry in .agents .claude .codex .devcontainer .mcp.json CLAUDE.md opencode.json; do
       test ! -L "$entry"
       test ! -e "$entry"
     done
     test -d devenv/.devcontainer
     test ! -L devenv/.devcontainer
     test -d devenv/docs
     test ! -L devenv/docs
     test -f devenv/docs/herdr-session-cwd-restore.md
     test ! -L devenv/docs/herdr-session-cwd-restore.md
     if [[ -e devenv/.devcontainer/docs || -L devenv/.devcontainer/docs ]]; then
       test ! -L devenv/.devcontainer/docs
       test -d devenv/.devcontainer/docs
       test ! -L devenv/.devcontainer/docs/herdr-session-cwd-restore.md
       test ! -e devenv/.devcontainer/docs/herdr-session-cwd-restore.md
     fi
     test ! -L .devcontainer/docs
     test ! -e .devcontainer/docs
     test ! -L .devcontainer/docs/herdr-session-cwd-restore.md
     test ! -e .devcontainer/docs/herdr-session-cwd-restore.md
     cp -a devenv/.agents .agents
     cp -a devenv/.claude .claude
     cp -a devenv/.codex .codex
     cp -a devenv/.devcontainer .devcontainer
     cp -a devenv/.mcp.json .mcp.json
     cp -a devenv/CLAUDE.md CLAUDE.md
     cp -a devenv/opencode.json opencode.json
     test -d .devcontainer
     test ! -L .devcontainer
     if [[ -e .devcontainer/docs || -L .devcontainer/docs ]]; then
       test ! -L .devcontainer/docs
       test -d .devcontainer/docs
     else
       mkdir -p .devcontainer/docs
     fi
     test ! -L .devcontainer/docs/herdr-session-cwd-restore.md
     test ! -e .devcontainer/docs/herdr-session-cwd-restore.md
     test -d .devcontainer/docs
     test ! -L .devcontainer/docs
     cp -a devenv/docs/herdr-session-cwd-restore.md \
       .devcontainer/docs/herdr-session-cwd-restore.md
     test -f .devcontainer/docs/herdr-session-cwd-restore.md
     test ! -L .devcontainer/docs/herdr-session-cwd-restore.md

  Expected: the exact worktree path is confirmed; all seven root destinations, the
  source container/docs components, the source document, and the nested destination pass
  their no-symlink (including dangling symlink) and no-existing-path/type checks before
  any copy runs. After the container copy, the nested destination is rechecked as a real,
  non-symlink directory before it is created and populated. If any preflight or post-copy
  check fails, stop without removing, dereferencing, or overwriting a path. The seven
  root entries and nested document then exist as ordinary files/directories.

- [ ] **Step 4: Stop ignoring the copied entries**

  Modify ``.gitignore`` by removing exactly these existing rules:

  .. code-block:: text

     .agents
     .claude
     .codex
     .devcontainer
     .mcp.json
     CLAUDE.md
     opencode.json

  Add the anchored backup rule ``/.restructure-backup/``. Keep ``devenv`` unignored and
  keep cache/draft/worktree exclusions.

  Add this contract test to the same contract file:

  .. code-block:: python

     def test_restructure_backup_is_ignored_by_tracked_rules() -> None:
         completed = subprocess.run(
             ["git", "check-ignore", "-q", ".restructure-backup/probe.bundle"],
             cwd=ROOT,
             check=False,
         )
         assert completed.returncode == 0
         assert "/.restructure-backup/" in (ROOT / ".gitignore").read_text()

- [ ] **Step 5: Stage copies and run the partial contract**

  Run:

  .. code-block:: bash

     git add .gitignore .agents .claude .codex .devcontainer \
       .mcp.json CLAUDE.md opencode.json tools/devenv_migration
     uv run pytest \
       tools/devenv_migration/tests/test_root_contract.py::test_root_entries_are_tracked_real_files \
       tools/devenv_migration/tests/test_root_contract.py::test_devenv_submodule_remains_pinned -v

  Expected: 2 tests pass.

Task 3: 旧 ``devenv/`` 運用依存を除去する
==========================================

**Files:**

* Modify: ``.claude/settings.json``
* Modify: ``.devcontainer/README.md``
* Modify: tracked text files under ``.agents/`` that contain absolute old paths
* Modify: ``.agents/skills/pr-review/SKILL.md``
* Modify: ``.claude/skills/pr-review/SKILL.md``
* Test: ``.agents/skills/pr-review/tests/test_pr_review_skill_contract.py``
* Test: ``tools/devenv_migration/tests/test_root_contract.py``

**Interfaces:**

* Consumes: copied root configuration from Task 2
* Produces: root-owned settings with no executable dependency on ``devenv/``

- [ ] **Step 1: Add a failing legacy-reference test**

  Append to the contract file:

  .. code-block:: python

     OPERATIONAL_ROOTS = (
         ".agents",
         ".claude",
         ".codex",
         ".devcontainer",
         ".mcp.json",
         "CLAUDE.md",
         "opencode.json",
     )


     def test_operational_config_has_no_legacy_devenv_path() -> None:
         forbidden = (
             "./devenv/",
             "/workspaces/maatlog/devenv/",
             "devenv/scripts/check-gitlink-drift.sh",
         )
         findings: list[str] = []
         for relative in OPERATIONAL_ROOTS:
             path = ROOT / relative
             candidates = [path] if path.is_file() else path.rglob("*")
             for candidate in candidates:
                 if not candidate.is_file():
                     continue
                 try:
                     text = candidate.read_text()
                 except UnicodeDecodeError:
                     continue
                 for needle in forbidden:
                     if needle in text:
                         findings.append(f"{candidate.relative_to(ROOT)}: {needle}")
         assert findings == []

  Run:

  .. code-block:: bash

     uv run pytest \
       tools/devenv_migration/tests/test_root_contract.py::test_operational_config_has_no_legacy_devenv_path -v

  Expected: FAIL and list ``.claude/settings.json``、``.devcontainer/README.md`` and the tracked eval report.

- [ ] **Step 2: Remove the obsolete SessionStart hook**

  Replace ``.claude/settings.json`` with:

  .. code-block:: json

     {
       "$schema": "https://json.schemastore.org/claude-code-settings.json",
       "env": {
         "CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS": "0"
       }
     }

- [ ] **Step 3: Rewrite the Dev Container operations README**

  Replace the old submodule/symlink sections with these exact operational statements:

  .. code-block:: markdown

     # 個人開発環境

     このディレクトリとルートのエージェント設定は、private な親リポジトリで
     実ファイルとして管理する。環境構築に旧 `devenv` サブモジュールや
     `setup.sh` は使用しない。

     公開用リポジトリは `public/` サブモジュールに置く。日常開発は親で行い、
     `public/` の通常チェックアウトを開発作業ツリーにしない。同期操作は
     `uv run python -m tools.public_sync status|import|export|ack` を使う。

     `postCreateCommand` は `/bin/bash .devcontainer/install_beforehand.bash` である。
     `.devcontainer/` を変更した場合は Dev Containers: Rebuild Container を実行する。
     Herdr の復元手順は `.devcontainer/docs/herdr-session-cwd-restore.md` を参照する。

- [ ] **Step 4: Rewrite generated absolute paths and verify no legacy reference remains**

  In ``.agents/skills/main-review/evals/trigger_eval_report.json``, replace only ``skill_dir`` with:

  .. code-block:: json

     "skill_dir": "/workspaces/maatlog/.agents/skills/main-review"

  Then inspect the diff and run the contract:

  .. code-block:: bash

     test "$(rg -l -F '/workspaces/maatlog/devenv/' .agents | wc -l)" -eq 0
     git diff -- .agents .claude .devcontainer
     uv run pytest tools/devenv_migration/tests/test_root_contract.py -v

  Expected: all contract tests pass; the diff contains no unrelated generated-data changes.

- [ ] **Step 4a: Replace the PR review repository resolver**

  実装時は ``superpowers:writing-skills`` を使用する。

  In both ``pr-review/SKILL.md`` files, replace the repository selection block with this
  fail-closed resolver. It extracts the GitHub ``owner/repository`` from the PR URL and
  compares it with the repository identity obtained from the current repository's exact
  ``origin`` URL. A matching parent PR uses the current toplevel; the exact public
  repository uses the registered ``public`` submodule; every other repository stops
  without a guessed path.

  .. code-block:: bash

     PR_URL=$(printf '%s' "$PR_JSON" | jq -r .url)
     TOPLEVEL=$(git rev-parse --show-toplevel)
     github_repository() {
       printf '%s\n' "$1" | sed -nE \
         -e 's#^https://github[.]com/([^/]+/[^/#?]+)(/.*)?$#\1#p' \
         -e 's#^git@github[.]com:([^/]+/[^/#?]+)([.]git)?$#\1#p' | \
         sed 's/[.]git$//'
     }
     pr_repository="$(github_repository "$PR_URL")"
     origin_repository="$(github_repository \
       "$(git -C "$TOPLEVEL" remote get-url origin)")"
     test -n "$pr_repository"
     test -n "$origin_repository"
     if [[ "$pr_repository" == "$origin_repository" ]]; then
       MAIN_ROOT="$TOPLEVEL"
     elif [[ "$pr_repository" == "usaturn/maatlog" ]]; then
       test "$(git config -f "$TOPLEVEL/.gitmodules" \
         --get submodule.public.url)" = \
         "https://github.com/usaturn/maatlog.git"
       git -C "$TOPLEVEL" submodule status -- public
       test "$(git -C "$TOPLEVEL/public" remote get-url origin)" = \
         "https://github.com/usaturn/maatlog.git"
       MAIN_ROOT="$TOPLEVEL/public"
     else
       printf 'unsupported PR repository: %s\n' "$pr_repository" >&2
       exit 64
     fi

  The resolver must not mention or invoke the legacy submodule path. Add a contract test
  to ``.agents/skills/pr-review/tests/test_pr_review_skill_contract.py`` and run the same
  assertions against both skill files. Its isolated Git fixtures must fix these cases:
  parent PR repository = current root, result ``TOPLEVEL``; public PR repository =
  ``usaturn/maatlog``, result ``public/``; unknown repository, non-zero stop. Assert the
  old path-selection strings ``$TOPLEVEL/devenv`` and ``submodule status -- devenv`` are
  absent from both skills. The public case must also assert the exact ``.gitmodules`` URL,
  registered submodule status, and public checkout ``origin`` URL checks above.

  The fixed case table and negative assertions are:

  .. code-block:: python

     @pytest.mark.parametrize("skill_path", [AGENTS_SKILL, CLAUDE_SKILL])
     @pytest.mark.parametrize(
         ("pr_url", "expected_root"),
         [
             ("https://github.com/owner/repository/pull/1", TOPLEVEL),
             ("https://github.com/usaturn/maatlog/pull/2", TOPLEVEL / "public"),
         ],
     )
     def test_pr_review_resolver_selects_only_registered_repositories(
         skill_path: Path,
         pr_url: str,
         expected_root: Path,
         resolver_fixture: ResolverFixture,
     ) -> None:
         assert resolver_fixture.resolve(pr_url, skill_path=skill_path) == expected_root


     @pytest.mark.parametrize("skill_path", [AGENTS_SKILL, CLAUDE_SKILL])
     def test_pr_review_resolver_stops_for_unknown_repository(
         skill_path: Path, resolver_fixture: ResolverFixture
     ) -> None:
         with pytest.raises(ResolverStopped):
             resolver_fixture.resolve(
                 "https://github.com/other/repository/pull/3",
                 skill_path=skill_path,
             )


     @pytest.mark.parametrize(
         "forbidden", ["$TOPLEVEL/devenv", "submodule status -- devenv"]
     )
     def test_pr_review_skills_have_no_legacy_path_selection(forbidden: str) -> None:
         for skill in (AGENTS_SKILL, CLAUDE_SKILL):
             assert forbidden not in skill.read_text(encoding="utf-8")

- [ ] **Step 5: Run existing migrated skill and Dev Container tests**

  Run:

  .. code-block:: bash

     uv run pytest .agents/skills/pr-review/tests -v
     bash .devcontainer/test-herdr-migration.bash
     bash .devcontainer/test-herdr-status.bash
     bash -n .devcontainer/*.bash .devcontainer/install_beforehand.bash

  Expected: all pytest and Bash tests pass; ``bash -n`` exits 0.

- [ ] **Step 6: Commit the root environment migration**

  Run:

  .. code-block:: bash

     git add .gitignore .agents .claude .codex .devcontainer \
       .mcp.json CLAUDE.md opencode.json tools/devenv_migration
     git add .agents/skills/pr-review/SKILL.md \
       .claude/skills/pr-review/SKILL.md \
       .agents/skills/pr-review/tests/test_pr_review_skill_contract.py
     git diff --cached --check
     git commit -m "refactor: move private development environment to repository root"

Task 4: ``uv.lock`` と MIT License を共有基盤として追跡する
===============================================================

**Files:**

* Create: ``LICENSE``
* Modify: ``.gitignore``
* Modify: ``pyproject.toml``
* Add existing ignored file: ``uv.lock``
* Test: ``tools/devenv_migration/tests/test_root_contract.py``
* Test: ``tests/acceptance/test_distribution.py``

**Interfaces:**

* Consumes: current valid ``uv.lock`` and approved license decision
* Produces: tracked shared files consumed by the public sync manifest in Phase 2

- [ ] **Step 1: Add failing lock/license tracking tests**

  Append:

  .. code-block:: python

     def test_lock_and_license_are_tracked() -> None:
         for relative in ("uv.lock", "LICENSE"):
             assert (ROOT / relative).is_file()
             git("ls-files", "--error-unmatch", relative)


     def test_license_is_approved_mit_text() -> None:
         text = (ROOT / "LICENSE").read_text()
         assert text.startswith("MIT License\n\nCopyright (c) 2026 usaturn\n")
         assert 'THE SOFTWARE IS PROVIDED "AS IS"' in text

  Run:

  .. code-block:: bash

     uv run pytest \
       tools/devenv_migration/tests/test_root_contract.py::test_lock_and_license_are_tracked \
       tools/devenv_migration/tests/test_root_contract.py::test_license_is_approved_mit_text -v

  Expected: FAIL because ``LICENSE`` is absent and ``uv.lock`` is ignored/untracked.

- [ ] **Step 2: Add the approved MIT License verbatim**

  Create ``LICENSE`` with the canonical MIT text headed by:

  .. code-block:: text

     MIT License

     Copyright (c) 2026 usaturn

     Permission is hereby granted, free of charge, to any person obtaining a copy
     of this software and associated documentation files (the "Software"), to deal
     in the Software without restriction, including without limitation the rights
     to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
     copies of the Software, and to permit persons to whom the Software is
     furnished to do so, subject to the following conditions:

     The above copyright notice and this permission notice shall be included in all
     copies or substantial portions of the Software.

     THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
     IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
     FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
     AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
     LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
     OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
     SOFTWARE.

- [ ] **Step 3: Track the existing lock without updating dependencies**

  Remove the ``uv.lock`` rule from ``.gitignore``, then run:

  .. code-block:: bash

     uv lock --check
     git add .gitignore uv.lock LICENSE tools/devenv_migration/tests/test_root_contract.py
     if git check-ignore -q uv.lock; then exit 1; fi
     git ls-files --error-unmatch uv.lock LICENSE

  Expected: ``uv lock --check`` exits 0; both files are staged and not ignored.

- [ ] **Step 3a: Declare public PEP 639 metadata and remove private Ruff wording**

  In ``pyproject.toml`` under ``[project]``, add exactly:

  .. code-block:: toml

     license = "MIT"
     license-files = ["LICENSE"]

  In ``[tool.ruff].extend-exclude``, remove ``"devenv"`` and the private-submodule
  comment. The lint commands already pass explicit ``src tests tools`` targets, so do not
  replace the removed exclusion with another migration-period path.

  Extend the distribution contract in ``tests/acceptance/test_distribution.py`` to read
  the wheel ``*.dist-info/METADATA`` and assert both exact lines:

  .. code-block:: python

     assert "License-Expression: MIT\n" in metadata
     assert "License-File: LICENSE\n" in metadata

- [ ] **Step 4: Run the tests and commit**

  Run:

  .. code-block:: bash

     uv run pytest tools/devenv_migration/tests/test_root_contract.py -v
     uv run pytest tests/acceptance/test_distribution.py -v
     git add .gitignore uv.lock LICENSE pyproject.toml \
       tests/acceptance/test_distribution.py \
       tools/devenv_migration/tests/test_root_contract.py
     git diff --cached --check
     git commit -m "chore: track reproducible dependencies and MIT license"

  Expected: all contract tests pass and the commit succeeds.

Task 5: ``devenv`` 未初期化 fresh clone のフェーズゲート
==========================================================

**Files:** none

**Interfaces:**

* Consumes: committed Phase 1 branch
* Produces: evidence that Phase 2 may start without relying on ``devenv``

- [ ] **Step 1: Run the complete parent quality suite in the implementation worktree**

  Run:

  .. code-block:: bash

     uv lock --check
     uv sync --locked --all-groups
     uv run --no-sync pytest -v
     uv run --no-sync pytest tools/devenv_migration/tests -v
     uv run --no-sync ruff format --check src tests tools
     uv run --no-sync ruff check src tests tools
     uv run --no-sync pyright
     uv build
     uv run --no-sync pytest tests/acceptance/test_distribution.py -v

  Expected: every command exits 0.

- [ ] **Step 2: Clone the branch without recursing into submodules**

  Run:

  .. code-block:: bash

     probe="$(mktemp -d /tmp/maatlog-root-migration-probe.XXXXXX)"
     git clone --no-local --branch feat/devenv-root-migration \
       /workspaces/maatlog "$probe/repo"
     test ! -e "$probe/repo/devenv/.git"
     for entry in .agents .claude .codex .devcontainer .mcp.json CLAUDE.md opencode.json; do
       test -e "$probe/repo/$entry"
       test ! -L "$probe/repo/$entry"
     done
     git -C "$probe/repo" submodule status devenv

  Expected: root entries exist as ordinary files; ``devenv`` remains uninitialized.

- [ ] **Step 3: Run tests from the fresh clone without initializing ``devenv``**

  Run:

  .. code-block:: bash

     cd "$probe/repo"
     uv lock --check
     uv sync --locked --all-groups
     uv run --no-sync pytest -q
     uv run --no-sync pytest tools/devenv_migration/tests -q
     bash -n .devcontainer/*.bash .devcontainer/install_beforehand.bash

  Expected: all commands exit 0 and no command fetches ``maatlog-devenv``.

- [ ] **Step 4: Record the phase handoff without deleting the probe or backup automatically**

  Run:

  .. code-block:: bash

     git -C /workspaces/maatlog/.worktrees/devenv-root-migration status --short --branch
     git -C /workspaces/maatlog/.worktrees/devenv-root-migration log --oneline origin/main..HEAD
     printf 'Fresh-clone probe retained at %s\n' "$probe"

  Expected: implementation worktree is clean; exactly the Phase 1 commits are listed. Retain the probe path
  until reviewer approval, then remove it manually.
