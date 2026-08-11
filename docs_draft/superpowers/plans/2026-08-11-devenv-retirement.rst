============================================================
Legacy Devenv Retirement Implementation Plan
============================================================

.. note::

   **For agentic workers:** REQUIRED SUB-SKILL: use
   ``superpowers:subagent-driven-development`` (recommended) or
   ``superpowers:executing-plans`` to implement this plan task-by-task. Steps
   use checkbox (``- [ ]``) syntax for tracking.

   **Do not execute this plan immediately after Phase 3.** Task 1 is a hard gate.
   If any required observation or restoration proof is absent, stop without changing Git state.

**Goal:** root-owned private environment and public synchronization have proven independent of the old
``devenv`` submodule, so remove only the parent gitlink/``.gitmodules`` entry while retaining the private
remote and verified bundles for rollback.

**Architecture:** evidence collection is separated from deletion. A failing post-retirement contract is
written only after the evidence gate passes; the deletion commit removes one gitlink and one config section,
then clean-clone and revert probes prove both forward operation and recovery.

**Tech Stack:** Git submodule/worktree/bundle/revert、Python 3.14、uv、pytest、Dev Containers、
public sync CLI。

グローバル制約
==============

* Phase 3 の branch ではなく、Phase 3 が merge 済みの最新 ``origin/main`` から開始する
* branch は ``chore/retire-legacy-devenv``
* ``usaturn/maatlog-devenv`` remote repository は削除・変更・archive 操作しない
* ``.restructure-backup/private-parent-public-sync`` の bundles は削除しない
* ``public`` submodule、sync manifest、sync CLI、親/public CI は変更しない
* dirty/unpushed ``devenv`` worktree を検出したら削除操作を中止する
* push、PR 作成、merge は行わない

Task 1: 削除可能性の証拠ゲート
==============================

**Files:**

* Create only after successful observations:
  ``tools/devenv_migration/evidence/devenv-retirement.rst``

**Interfaces:**

* Consumes: merged Phase 3 ``origin/main``、two Git bundles、three normal sessions
* Produces: reviewer-readable evidence; otherwise no Git change

- [ ] **Step 1: Verify Phase 3 is merged and the source worktree is clean**

  Run:

  .. code-block:: bash

     cd /workspaces/maatlog
     git fetch origin
     test -z "$(git status --porcelain)"
     test "$(git ls-tree origin/main public | awk '{print $1}')" = 160000
     git show origin/main:tools/public_sync/__main__.py >/dev/null
     test "$(git ls-tree -d origin/main .agents | awk '{print $2}')" = tree
     git bundle verify .restructure-backup/private-parent-public-sync/parent-all.bundle
     git bundle verify .restructure-backup/private-parent-public-sync/devenv-all.bundle

  Expected: all commands exit 0. If ``origin/main`` lacks any path, stop this plan.

- [ ] **Step 2: Collect three independent normal-session results**

  Across three separate development sessions, run this exact set from a clean ``origin/main`` checkout:

  .. code-block:: bash

     ./scripts/ci/verify.sh full
     uv run pytest tools/devenv_migration/tests tools/public_sync/tests -v
     uv run pytest \
       tools/public_sync/tests/test_import.py \
       tools/public_sync/tests/test_export.py \
       tools/public_sync/tests/test_ack.py -v
     uv run python -m tools.public_sync status --ci
     bash .devcontainer/test-herdr-migration.bash
     bash .devcontainer/test-herdr-status.bash

  The focused import/export/ack tests must use local bare remotes only; they must not advance a real public
  remote. For the real-checkout export in each session, record the Phase 3 ``public-candidate`` job run URL and
  result for the same parent commit OID. Do not add artificial real-remote changes to create import or ack
  evidence. Record three distinct timestamps and parent commit OIDs, every command and its exit code, the
  complete output, the local bare remote paths used by focused tests, the real ``status --ci`` output, and the
  Phase 3 export job URL/result. Fewer than three successful sessions, or a missing focused test, real status,
  or Phase 3 export result, blocks deletion. No command may read a path below ``devenv/``.

- [ ] **Step 3: Rebuild the Dev Container twice without initializing ``devenv``**

  For each rebuild, start from a clone made without ``--recurse-submodules``; initialize only ``public``;
  use **Dev Containers: Rebuild Container**; then run:

  .. code-block:: bash

     test ! -e devenv/.git
     git submodule update --init public
     ./scripts/ci/verify.sh full
     uv run python -m tools.public_sync status

  Required evidence: two independent container creation logs and successful command output. A single reopen
  does not count as a rebuild.

- [ ] **Step 4: Prove the old layout is recoverable in a disposable clone**

  Read the first parent OID from ``baseline.txt``, clone the parent bundle to a ``mktemp -d`` directory,
  checkout that exact OID detached, initialize ``devenv`` from its configured URL, run ``devenv/setup.sh``,
  and assert all seven root names are symlinks into ``devenv``. Do not run this test in the active worktree.
  Private-remote authentication and network access are a precondition and must be checked before this
  disposable restore.

  .. code-block:: bash

     backup=/workspaces/maatlog/.restructure-backup/private-parent-public-sync
     restore="$(mktemp -d /tmp/maatlog-devenv-restore.XXXXXX)"
     git ls-remote https://github.com/usaturn/maatlog-devenv.git refs/heads/main \
       >"$restore/maatlog-devenv-ls-remote.txt"
     test -s "$restore/maatlog-devenv-ls-remote.txt"
     old_parent="$(sed -n '1p' "$backup/baseline.txt")"
     git clone "$backup/parent-all.bundle" "$restore/repo"
     git -C "$restore/repo" checkout --detach "$old_parent"
     git -C "$restore/repo" submodule update --init devenv
     "$restore/repo/devenv/setup.sh"
     for entry in .agents .claude .codex .devcontainer .mcp.json CLAUDE.md opencode.json; do
       test -L "$restore/repo/$entry"
     done

  Expected: authentication and network access succeed, the ls-remote output contains the real remote OID,
  and all seven symlink assertions pass. Record only the command, exit code, and 40-digit remote OID in the
  evidence; never record credentials or tokens. If authentication or network access fails, stop: deletion is
  not permitted. Retain the disposable path through review. Do not add offline-restore logic or rewrite any
  bundle URL in ``.gitmodules``.

- [ ] **Step 5: Write and commit the evidence record**

  Before creating the evidence worktree, run the exact legacy operational-reference gates below. If any gate
  finds a match, stop and resolve it before creating the worktree. The explanatory text in
  ``.devcontainer/README.md`` that says not to use the old ``devenv`` is allowed; do not broaden these gates
  into a whole-word ban on ``devenv``.

  .. code-block:: bash

     ! rg -n -F '$TOPLEVEL/devenv' .agents .claude .codex .devcontainer \
       .mcp.json CLAUDE.md opencode.json
     ! rg -n -F 'submodule status -- devenv' .agents .claude .codex .devcontainer \
       .mcp.json CLAUDE.md opencode.json
     ! rg -n -F '/workspaces/maatlog/devenv/' .agents .claude .codex .devcontainer \
       .mcp.json CLAUDE.md opencode.json

  Only after all three gates exit 0, create the retirement worktree from ``origin/main``. Then create its
  evidence directory, write the measurements from Steps 2--4 to the evidence RST, validate it, and commit it
  in this order:

  Run:

  .. code-block:: bash

     git worktree add .worktrees/retire-legacy-devenv \
       -b chore/retire-legacy-devenv origin/main
     mkdir -p .worktrees/retire-legacy-devenv/tools/devenv_migration/evidence
     test -s .worktrees/retire-legacy-devenv/tools/devenv_migration/evidence/devenv-retirement.rst
     uv run python -m docutils --halt=2 \
       .worktrees/retire-legacy-devenv/tools/devenv_migration/evidence/devenv-retirement.rst
     git -C .worktrees/retire-legacy-devenv add \
       tools/devenv_migration/evidence/devenv-retirement.rst
     git -C .worktrees/retire-legacy-devenv diff --cached --check
     git -C .worktrees/retire-legacy-devenv commit \
       -m "docs: record legacy devenv retirement evidence"

  The evidence file must contain exactly these top-level headings and, in every section, actual (not
  placeholder) UTC timestamp, 40-digit commit OID, complete command, numeric exit code, and unabridged output:

  .. code-block:: rst

     ==========================
     Devenv Retirement Evidence
     ==========================

     Normal Sessions
     ===============

     Dev Container Rebuilds
     ======================

     Bundle Verification
     ===================

     Disposable Restore
     ==================

     Review Approval
     ===============

  Include the three normal-session records, two rebuild records, bundle verification records, the
  disposable-restore record (including the credential-safe private-remote ls-remote result), and reviewer
  identity/date. ``Review Approval`` must identify the approving reviewer and evidence commit. Do not use
  prose-only assertions. The evidence directory is created only after the worktree exists, and the evidence
  file is written only after Steps 2--4 are measured. The evidence commit is a hard gate: a reviewer must
  approve it before Task 2; missing, incomplete, or invalid evidence means stop.

  The worktree-before-evidence ordering is mandatory: create worktree, create directory, write evidence,
  run ``test -s`` and ``uv run python -m docutils --halt=2``, then add, cached diff-check, and commit.

Task 2: Remove only the legacy gitlink and module entry
=======================================================

**Files:**

* Modify: ``.gitmodules``
* Delete gitlink/worktree: ``devenv``
* Modify: ``tools/devenv_migration/tests/test_root_contract.py``

**Interfaces:**

* Consumes: approved Task 1 evidence
* Produces: parent with only the ``public`` submodule and a post-retirement contract

- [ ] **Step 1: Replace the pinned-submodule test with a failing absence contract**

  Replace ``test_devenv_submodule_remains_pinned`` with:

  .. code-block:: python

     def test_legacy_devenv_gitlink_is_absent() -> None:
         completed = subprocess.run(
             ["git", "ls-files", "--error-unmatch", "devenv"],
             cwd=ROOT,
             check=False,
             text=True,
             capture_output=True,
         )
         assert completed.returncode != 0
         modules = (ROOT / ".gitmodules").read_text()
         assert 'submodule "devenv"' not in modules
         assert 'submodule "public"' in modules

  Run the test and expect failure because ``devenv`` remains tracked.

- [ ] **Step 2: Resolve and inspect the exact destructive target**

  Run:

  .. code-block:: bash

     cd /workspaces/maatlog/.worktrees/retire-legacy-devenv
     git submodule update --init devenv
     test "$(git ls-files --stage devenv | awk '{print $1}')" = 160000
     test -z "$(git -C devenv status --porcelain)"
     test "$(git -C devenv rev-parse HEAD)" = "$(git ls-files --stage devenv | awk '{print $2}')"
     git config -f .gitmodules --get-regexp '^submodule\.devenv\.'
     git config -f .gitmodules --get-regexp '^submodule\.public\.'

  Expected: exact clean gitlink and both config sections are printed. Any mismatch stops deletion.

- [ ] **Step 3: Deinitialize and remove only ``devenv``**

  Run:

  .. code-block:: bash

     git submodule deinit -- devenv
     git rm devenv
     git config -f .gitmodules --remove-section submodule.devenv
     git add .gitmodules tools/devenv_migration/tests/test_root_contract.py

  Do not remove ``.git/modules/devenv`` manually; local metadata is recoverable and irrelevant to fresh clones.
  Do not alter the ``public`` section.

- [ ] **Step 4: Run focused contracts and inspect deletion scope**

  Run:

  .. code-block:: bash

     uv run pytest tools/devenv_migration/tests/test_root_contract.py -v
     git diff --cached --check
     git diff --cached --name-status
     git diff --cached -- .gitmodules
     git ls-tree HEAD public

  Expected: only ``devenv`` gitlink deletion, its module section removal, and contract update are staged;
  ``public`` remains mode 160000.

- [ ] **Step 5: Commit the isolated retirement**

  Run:

  .. code-block:: bash

     git commit -m "chore: retire legacy devenv submodule"

Task 3: Forward and rollback proof after deletion
=================================================

**Files:** none

**Interfaces:**

* Consumes: retirement commit
* Produces: evidence for human PR review; no push

- [ ] **Step 1: Run all forward gates**

  Run:

  .. code-block:: bash

     ./scripts/ci/verify.sh full
     uv run pytest tools/devenv_migration/tests tools/public_sync/tests -v
     uv run python -m tools.public_sync status
     git submodule status

  Expected: all pass; submodule status lists only ``public``.

- [ ] **Step 2: Verify a fresh clone has no legacy submodule**

  Run:

  .. code-block:: bash

     probe="$(mktemp -d /tmp/maatlog-retired-probe.XXXXXX)"
     git clone --no-local --branch chore/retire-legacy-devenv \
       /workspaces/maatlog "$probe/repo"
     git -C "$probe/repo" submodule update --init public
     test ! -e "$probe/repo/devenv"
     (cd "$probe/repo" && ./scripts/ci/verify.sh full)
     (cd "$probe/repo" && uv run python -m tools.public_sync status)

  Expected: no ``devenv`` path; public initializes and all gates pass.

- [ ] **Step 3: Prove one-commit rollback in a second disposable worktree**

  Create a new worktree from retirement HEAD, revert only the retirement commit without pushing, initialize
  ``devenv``, and verify the gitlink returns. Do not revert the evidence commit.

  .. code-block:: bash

     rollback="$(mktemp -d /tmp/maatlog-retirement-revert.XXXXXX)"
     git worktree add --detach "$rollback/repo" HEAD
     git -C "$rollback/repo" revert --no-edit HEAD
     git -C "$rollback/repo" submodule update --init devenv
     test "$(git -C "$rollback/repo" ls-files --stage devenv | awk '{print $1}')" = 160000
     git -C "$rollback/repo" submodule status devenv public

  Expected: both submodules are present in the rollback probe. Remove the disposable worktree only after
  reviewer inspection with ``git worktree remove "$rollback/repo"``.

- [ ] **Step 4: Present the branch for human review**

  Run:

  .. code-block:: bash

     git status --short --branch
     git log --oneline origin/main..HEAD
     git diff --stat origin/main...HEAD

  Expected: clean branch with evidence and retirement commits only. Push/PR/merge remains a human action;
  ``usaturn/maatlog-devenv`` remains untouched.
