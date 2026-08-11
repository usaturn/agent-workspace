================================================
Public Bootstrap and CI Implementation Plan
================================================

.. note::

   **For agentic workers:** REQUIRED SUB-SKILL: use
   ``superpowers:subagent-driven-development`` (recommended) or
   ``superpowers:executing-plans`` to implement this plan task-by-task. Steps
   use checkbox (``- [ ]``) syntax for tracking.

**Goal:** ``usaturn/maatlog`` を秘密情報のない新規 MIT 履歴として初期化し、親の
``public/`` submodule、共有品質入口、親上位互換 CI、public 単体 CI を運用可能にする。

**Architecture:** public-safe な共有ツリーを先に親で検証し、同期 engine の bootstrap
export で空 public clone へ生成する。初回 commit/push は人間ゲートとし、push 成功後だけ
親に gitlink を追加する。親 CI は public 候補を生成して public CI 相当以上を実行する。

**Tech Stack:** Git submodule/worktree、GitHub Actions、Python 3.14、uv 0.12.2、pytest、
Ruff、Pyright、uv_build、Gitleaks 8.30.1、Bash。

グローバル制約
==============

* Phase 2 の承認済み HEAD から ``feat/public-bootstrap-and-ci`` を作る
* ``usaturn/maatlog`` は空 remote であり、既存親履歴を移植しない
* public 初回 push 前に full CI、distribution、Gitleaks をローカルで通す
* 初回 commit、push、public ``main`` 作成はユーザー確認後に人が行う
* public 側 ``.github/`` と ``.gitignore`` は親側同名ファイルからコピーしない
* public に ``devenv``、private agent 設定、親同期 tool を含めない
* 親には旧 ``devenv`` gitlink を残し、新しい ``public`` gitlinkを追加する
* ``public`` submodule に ``ignore = all`` を設定しない
* public checkout は detached ``origin/main``、ローカル ``main`` なしを到達状態とする
* push、PR 作成、merge は明示されたユーザーゲート以外で行わない

ファイル構成
============

.. list-table::
   :header-rows: 1
   :widths: 40 60

   * - パス
     - 責務
   * - ``scripts/ci/verify.sh``
     - 親/public 共通の lock、test、lint、type、build、distribution entrypoint
   * - ``tests/acceptance/test_distribution.py``
     - public 単独 checkout でも動く wheel/sdist の license と private path gate
   * - ``tools/public_sync/tests/test_shared_quality_entrypoint.py``
     - 親専有 manifest を使う共有 root の本文漏えい gate と共通品質入口 contract
   * - ``README.rst``、``README.ja.rst``
     - public-safe な利用・開発案内
   * - 親 ``.github/workflows/ci.yml``
     - 通常品質、sync engine、public 候補、秘密検査を行う上位互換 CI
   * - public ``.github/workflows/ci.yml``
     - public 単独 clone の品質 CI
   * - public ``.gitignore``
     - product build/cache のみを除外し ``uv.lock`` を追跡
   * - 親 ``.gitmodules`` と ``public`` gitlink
     - ``usaturn/maatlog`` の確認済み commit を記録

Task 0: Phase 2 merge確認と隔離worktree
============================================================

**Files:** none

**Interfaces:**

* Consumes: Phase 2 がmerge済みの ``origin/main``
* Produces: ``/workspaces/maatlog/.worktrees/public-bootstrap-and-ci`` on
  ``feat/public-bootstrap-and-ci``

- [ ] **Step 1: Verify Phase 2 is present on origin/main**

  Run:

  .. code-block:: bash

     cd /workspaces/maatlog
     git fetch origin
     test -z "$(git status --porcelain)"
     git show origin/main:tools/public_sync/__main__.py >/dev/null
     git show origin/main:sync/public-files.toml >/dev/null
     test "$(gitleaks version | tr -cd '0-9.\n' | head -1)" = 8.30.1

  Expected: both files exist and Gitleaks reports 8.30.1. Otherwise stop until Phase 2 is merged and the
  Dev Container has been rebuilt from its pinned installation script.

- [ ] **Step 2: Create the Phase 3 worktree**

  Run:

  .. code-block:: bash

     git worktree add .worktrees/public-bootstrap-and-ci \
       -b feat/public-bootstrap-and-ci origin/main
     git -C .worktrees/public-bootstrap-and-ci status --short --branch

  Expected: clean branch ``feat/public-bootstrap-and-ci``.

Task 1: Public-safe README と共通品質入口
=========================================

**Files:**

* Create: ``scripts/ci/verify.sh``
* Modify: ``README.rst``
* Modify: ``README.ja.rst``
* Modify: ``tests/acceptance/test_distribution.py``
* Test: ``tools/public_sync/tests/test_shared_quality_entrypoint.py``

**Interfaces:**

* Produces: ``scripts/ci/verify.sh full|minimum|latest`` consumed by both workflow files

- [ ] **Step 1: Write failing shared-entrypoint tests**

  Add tests that assert the executable script exists, is in the manifest shared set, contains
  ``uv lock --check`` and ``uv sync --locked --all-groups``, and that shared README files contain none of
  ``maatlog-devenv``、``./devenv/setup.sh``、``private Git submodule``、``私有 Git サブモジュール``.

  .. code-block:: python

     import os
     import subprocess
     from pathlib import Path, PurePosixPath

     import pytest

     from tools.public_sync.manifest import load_manifest
     from tools.public_sync.model import Ownership, RepositorySide

     ROOT = Path(__file__).resolve().parents[3]


     def test_shared_quality_entrypoint_is_public_safe() -> None:
         script = ROOT / "scripts/ci/verify.sh"
         assert script.is_file()
         assert script.stat().st_mode & 0o111
         text = script.read_text()
         assert "uv lock --check" in text
         assert "uv sync --locked --all-groups" in text
         manifest = load_manifest(ROOT / "sync/public-files.toml")
         assert manifest.classify(
             PurePosixPath("scripts/ci/verify.sh"), RepositorySide.PUBLIC
         ) is Ownership.SHARED


     def test_shared_readmes_do_not_disclose_private_environment() -> None:
         text = (ROOT / "README.rst").read_text() + (ROOT / "README.ja.rst").read_text()
         for forbidden in (
             "maatlog-devenv",
             "./devenv/setup.sh",
             "private Git submodule",
             "私有 Git サブモジュール",
         ):
             assert forbidden not in text


     def test_shared_quality_entrypoint_is_cwd_independent(
         tmp_path: Path, monkeypatch: pytest.MonkeyPatch
     ) -> None:
         script = ROOT / "scripts/ci/verify.sh"
         fake_uv = tmp_path / "uv"
         calls = tmp_path / "uv.calls"
         fake_uv.write_text(
             "#!/usr/bin/env bash\n"
             "printf '%s\\t%s\\n' \"$PWD\" \"$*\" >> \"$UV_CALLS\"\n"
         )
         fake_uv.chmod(0o755)
         monkeypatch.setenv("PATH", f"{tmp_path}:{os.environ['PATH']}")
         monkeypatch.setenv("UV_CALLS", str(calls))

         subprocess.run([str(script), "full"], cwd=tmp_path, check=True)

         entries = [line.split("\t", 1) for line in calls.read_text().splitlines()]
         assert entries
         assert all(cwd == str(ROOT) for cwd, _argv in entries)
         argv = "\n".join(command for _cwd, command in entries)
         assert "run --no-sync ruff format --check src tests tools" in argv
         assert "run --no-sync ruff check src tests tools" in argv
         assert "run --no-sync pyright src tests tools" in argv

- [ ] **Step 2: Verify tests fail**

  Run:

  .. code-block:: bash

     uv run pytest tools/public_sync/tests/test_shared_quality_entrypoint.py -v

  Expected: FAIL because the script is absent and README files disclose the old private layout.

- [ ] **Step 3: Create the exact common quality dispatcher**

  ``scripts/ci/verify.sh`` must use ``set -euo pipefail`` and this case contract:

  .. code-block:: bash

     #!/usr/bin/env bash
     set -euo pipefail

     repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
     cd "$repo_root"

     profile="${1:-full}"
     quality_targets=(src tests)
     if [[ -d tools/public_sync ]]; then
       quality_targets+=(tools)
     fi
     uv lock --check
     uv sync --locked --all-groups

     case "$profile" in
       full)
         uv run --no-sync pytest -v
         uv run --no-sync ruff format --check "${quality_targets[@]}"
         uv run --no-sync ruff check "${quality_targets[@]}"
         uv run --no-sync pyright "${quality_targets[@]}"
         uv build
         uv run --no-sync pytest tests/acceptance/test_distribution.py -v
         ;;
       minimum)
         uv pip install 'Sphinx==9.1.0' 'myst-parser==5.1.0'
         uv run --no-sync pytest -v
         ;;
       latest)
         uv pip install --upgrade Sphinx myst-parser
         uv run --no-sync pytest -v
         ;;
       *)
         printf 'unknown verification profile: %s\n' "$profile" >&2
         exit 64
         ;;
     esac

  Mark it executable. The verifier resolves and enters its repository root before evaluating any paths, so
  callers may invoke an absolute script path from an arbitrary working directory. The Bash array keeps
  public targets at ``src tests`` and includes parent-only ``tools`` only when the directory exists. The
  fake-``uv`` runner in the shared-entrypoint test must assert that all three quality commands receive the
  parent ``tools`` target.

- [ ] **Step 4: Replace private maintainer sections with public contribution guidance**

  English replacement:

  .. code-block:: rst

     Development
     -----------

     Clone the repository, install the locked development environment, and run the
     shared verification entrypoint::

         uv sync --locked --all-groups
         ./scripts/ci/verify.sh full

  Japanese replacement:

  .. code-block:: rst

     開発
     ----

     リポジトリを clone し、lock 済みの開発環境を構築して共通検証を実行します::

         uv sync --locked --all-groups
         ./scripts/ci/verify.sh full

- [ ] **Step 5: Add distribution leak and license tests before changing build configuration**

  Extend ``test_distribution.py`` to inspect wheel and sdist members. Reject any member containing one of
  ``.agents/``、``.claude/``、``.codex/``、``.devcontainer/``、``devenv/``、``tools/public_sync/``、
  ``docs_draft/``、``reviews/``. Assert a ``LICENSE`` or ``licenses/LICENSE`` member exists in both
  artifacts. ``uv_build`` includes project license files by default; do not add include globs unless this
  test proves the documented default is insufficient.

  Add ``import tarfile`` and these helpers/tests to the existing module:

  .. code-block:: python

     _PRIVATE_DISTRIBUTION_PARTS = {
         ".agents",
         ".claude",
         ".codex",
         ".devcontainer",
         "devenv",
         "docs_draft",
         "reviews",
     }


     def _assert_public_distribution_members(names: set[str]) -> None:
         parts = {part for name in names for part in Path(name).parts}
         assert not parts.intersection(_PRIVATE_DISTRIBUTION_PARTS)
         assert not any("tools/public_sync" in name for name in names)
         assert any(name.endswith(("/LICENSE", "/licenses/LICENSE")) for name in names)


     def test_wheel_has_license_and_no_private_paths(built_wheel: Path) -> None:
         with zipfile.ZipFile(built_wheel) as archive:
             _assert_public_distribution_members(set(archive.namelist()))
             metadata_name = next(
                 name for name in archive.namelist()
                 if name.endswith(".dist-info/METADATA")
             )
             metadata = archive.read(metadata_name).decode("utf-8")
             assert "License-Expression: MIT\n" in metadata
             assert "License-File: LICENSE\n" in metadata


     def test_sdist_has_license_and_no_private_paths(built_wheel: Path) -> None:
         del built_wheel
         with tarfile.open(_latest_sdist(), "r:gz") as archive:
             _assert_public_distribution_members(set(archive.getnames()))

  Keep ``tests/acceptance/test_distribution.py`` independent of ``sync/`` and ``tools/public_sync/`` so it
  remains runnable in a standalone public checkout. Add the tracked shared-root content gate instead to the
  parent-only ``tools/public_sync/tests/test_shared_quality_entrypoint.py`` module, which already imports
  ``load_manifest``. It must pass only manifest shared roots to ``git ls-files -z --``; it must never
  enumerate parent-only roots. Inspect only tracked regular files whose bytes decode as UTF-8 and leave
  binary assets to the existing allowlist and Gitleaks gates:

  .. code-block:: python

     FORBIDDEN_SHARED_TEXT = (
         "maatlog-devenv",
         "./devenv/",
         "/workspaces/maatlog/devenv/",
         "private Git submodule",
         "私有 Git サブモジュール",
         '"devenv",  # private サブモジュール',
     )


     def test_tracked_shared_text_is_public_safe() -> None:
         manifest = load_manifest(ROOT / "sync/public-files.toml")
         roots = tuple(root.as_posix() for root in manifest.shared)
         completed = subprocess.run(
             ["git", "ls-files", "-z", "--", *roots],
             cwd=ROOT,
             check=True,
             capture_output=True,
         )
         for encoded in completed.stdout.split(b"\0"):
             if not encoded:
                 continue
             path = ROOT / encoded.decode("utf-8")
             if not path.is_file() or path.is_symlink():
                 continue
             try:
                 text = path.read_bytes().decode("utf-8")
             except UnicodeDecodeError:
                 continue
             for forbidden in FORBIDDEN_SHARED_TEXT:
                 assert forbidden not in text, path

- [ ] **Step 6: Run red/green verification and commit**

  Run:

  .. code-block:: bash

     uv run pytest \
       tools/public_sync/tests/test_shared_quality_entrypoint.py \
       tests/acceptance/test_distribution.py -v
     ./scripts/ci/verify.sh full
     ./scripts/ci/verify.sh minimum
     uv sync --locked --all-groups
     ./scripts/ci/verify.sh latest
     uv sync --locked --all-groups
     git add scripts/ci/verify.sh README.rst README.ja.rst \
       tests/acceptance/test_distribution.py tools/public_sync/tests
     git commit -m "test: add shared public release quality gate"

  Expected: all three profiles pass; final ``uv sync`` restores the locked environment.

Task 2: Bootstrap export contract for an empty public clone
===========================================================

**Files:**

* Modify: ``tools/public_sync/model.py``
* Modify: ``tools/public_sync/operations.py``
* Modify: ``tools/public_sync/cli.py``
* Test: ``tools/public_sync/tests/test_bootstrap_export.py``

**Interfaces:**

* Produces: ``BootstrapResult`` and
  ``prepare_bootstrap_export(parent: Path, destination: Path, manifest: Manifest) -> BootstrapResult``;
  exposed as ``export --bootstrap-to ABSOLUTE_PATH``; destination must be a clean unborn Git repository

- [ ] **Step 1: Write failing bootstrap tests**

  The success fixture is ``git init -b main`` with no commits and remote origin set to the exact public URL.
  Assert shared materialization, Gitleaks invocation, zero commits, zero remote refs, and JSON output. Reject
  destination with a commit, any dirty tracked or untracked path, wrong remote, non-absolute path, or a path
  inside the parent repository. Keep every success destination clean until ``prepare_bootstrap_export`` runs;
  public-owned preservation is tested below the bootstrap preflight by P2's
  ``test_materialize_replaces_only_shared_roots`` and must not weaken the clean-destination contract.

  Use a local bare remote in tests and replace ``manifest.public_remote`` with its ``as_uri()`` value.
  Define the concrete empty-repository and scanner fixtures used by every bootstrap test:

  .. code-block:: python

     import subprocess
     from dataclasses import dataclass, field
     from pathlib import Path

     import pytest

     import tools.public_sync.operations as operations


     @pytest.fixture
     def unborn_public(tmp_path: Path, repo_pair) -> Path:
         destination = tmp_path / "unborn-public"
         subprocess.run(
             ["git", "init", "--initial-branch=main", str(destination)],
             check=True,
         )
         repo_pair.git(
             destination,
             "remote",
             "add",
             "origin",
             repo_pair.public_remote.as_uri(),
         )
         return destination


     @dataclass
     class FakeScanner:
         paths: list[Path] = field(default_factory=list)

         def __call__(self, path: Path) -> None:
             self.paths.append(path.resolve())


     @pytest.fixture
     def fake_scanner(monkeypatch: pytest.MonkeyPatch) -> FakeScanner:
         scanner = FakeScanner()
         monkeypatch.setattr(operations, "scan_generated_tree", scanner)
         return scanner

  The ``manifest`` fixture must set ``public_remote`` to the same local bare remote URI as
  ``repo_pair.public_remote.as_uri()``. Add an invariant test that proves ``unborn_public`` creates no
  commit, keeps ``HEAD`` symbolic at ``refs/heads/main``, and has an empty ``git rev-list --all``:

  .. code-block:: python

     def test_unborn_public_fixture_is_unborn(repo_pair, unborn_public: Path) -> None:
         assert repo_pair.git(unborn_public, "symbolic-ref", "HEAD") == "refs/heads/main"
         assert repo_pair.git(unborn_public, "rev-list", "--all") == ""

  The primary success assertion is:

  .. code-block:: python

     def test_bootstrap_stages_shared_files_without_committing(
         repo_pair, manifest, unborn_public: Path, fake_scanner
     ) -> None:
         before_refs = repo_pair.remote_refs()
         assert repo_pair.git(unborn_public, "status", "--porcelain") == ""

         prepared = prepare_bootstrap_export(
             repo_pair.parent, unborn_public.resolve(), manifest
         )

         assert (unborn_public / "README.rst").is_file()
         assert repo_pair.git(unborn_public, "rev-list", "--all") == ""
         assert repo_pair.remote_refs() == before_refs
         assert fake_scanner.paths == [unborn_public.resolve()]
         assert PurePosixPath("README.rst") in prepared.staged_paths

     def test_bootstrap_cli_prints_contract(
         repo_pair, manifest, unborn_public: Path, fake_scanner, capsys
     ) -> None:
         before_refs = repo_pair.remote_refs()
         parent_head = repo_pair.parent_head()
         exit_code = run_cli(
             ["export", "--bootstrap-to", str(unborn_public.resolve())],
             parent=repo_pair.parent,
             manifest=manifest,
         )
         captured = capsys.readouterr()
         stdout = captured.out
         assert stdout.endswith("\n")
         payload = stdout[:-1]
         assert payload.startswith("{")
         assert payload.endswith("}")
         assert payload == payload.strip()
         report = json.loads(stdout)
         assert set(report) == {
             "command",
             "worktree",
             "branch",
             "staged_paths",
             "base_oid",
             "target_oid",
             "next_action",
         }
         assert report["command"] == "export"
         assert report["worktree"] == str(unborn_public.resolve())
         assert report["branch"] == "main"
         assert report["base_oid"] is None
         assert report["target_oid"] == parent_head
         assert exit_code is ExitCode.OK
         assert repo_pair.remote_refs() == before_refs
         assert fake_scanner.paths == [unborn_public.resolve()]

  The CLI test must not read a ``report["destination"]`` key; it verifies the CLI boundary's
  ``worktree`` field instead of treating the preparation function as a printer.

- [ ] **Step 2: Implement bootstrap as an export option, not a fifth command**

  Add this immutable result to ``model.py``:

  .. code-block:: python

     @dataclass(frozen=True)
     class BootstrapResult:
         destination: Path
         staged_paths: tuple[PurePosixPath, ...]

  Implement ``prepare_bootstrap_export(parent, destination, manifest)``. Verify
  ``git rev-parse --verify HEAD`` fails, porcelain is empty, exact remote matches, and destination is outside
  parent. Materialize the parent shared snapshot, stage shared roots, scan the whole destination with
  Gitleaks, and return ``BootstrapResult`` without printing. The ``export --bootstrap-to`` CLI handler
  serializes exactly one JSON object plus its trailing newline to stdout. Use the same seven keys as
  ``import``/``export``/``ack``: ``command="export"``, ``worktree`` equal to the absolute destination,
  ``branch="main"``, ``staged_paths``, ``base_oid=null``, ``target_oid`` equal to parent HEAD, and
  ``next_action``. Human-readable details belong on stderr. Do not commit or push, and never add a
  bootstrap-specific ``destination`` key.

- [ ] **Step 3: Run tests and commit**

  Run:

  .. code-block:: bash

     uv run pytest tools/public_sync/tests/test_bootstrap_export.py -v
     uv run pytest tools/public_sync/tests -v
     git add tools/public_sync
     git commit -m "feat: prepare an empty public repository for initial release"

Task 3: Generate and validate the public initial tree
================================================================================

**Files in temporary public clone:**

* Create: ``.github/workflows/ci.yml``
* Create: ``.gitignore``
* Generated from shared manifest: product source, tests, docs, README, pyproject, lock, license, CI script

**Interfaces:**

* Consumes: ``export --bootstrap-to``
* Produces: reviewed commit-ready public tree; no remote mutation until Step 6

- [ ] **Step 1: Clone the verified empty remote outside the parent**

  Run:

  .. code-block:: bash

     seed="$(mktemp -d /tmp/maatlog-public-seed.XXXXXX)"
     git clone https://github.com/usaturn/maatlog.git "$seed/repo"
     git -C "$seed/repo" symbolic-ref HEAD refs/heads/main
     git -C "$seed/repo" remote get-url origin
     test -z "$(git -C "$seed/repo" status --porcelain)"
     test -z "$(git -C "$seed/repo" rev-list --all)"

  Expected: clone warns that the repository is empty; no refs or files exist.

- [ ] **Step 2: Generate only shared files**

  Run:

  .. code-block:: bash

     cd /workspaces/maatlog/.worktrees/public-bootstrap-and-ci
     uv run python -m tools.public_sync export --bootstrap-to "$seed/repo"
     git -C "$seed/repo" diff --cached --name-status

  Expected: staged paths equal the manifest shared tree; no private path is listed.

  The first public commit deliberately creates only the public-owned
  ``.github/workflows/ci.yml`` and ``.gitignore`` files. Community files are intentionally absent; they may
  be added later in the public repository when needed, but bootstrap must not invent empty placeholders:

  .. code-block:: python

     OPTIONAL_PUBLIC_FILES = (
         ".gitattributes",
         "CODE_OF_CONDUCT.md",
         "CONTRIBUTING.md",
         "SECURITY.md",
     )


     def test_bootstrap_does_not_invent_optional_public_files(
         repo_pair, manifest, unborn_public: Path, fake_scanner
     ) -> None:
         prepared = prepare_bootstrap_export(
             repo_pair.parent, unborn_public.resolve(), manifest
         )
         assert (unborn_public / "README.rst").is_file()
         assert PurePosixPath("README.rst") in prepared.staged_paths
         assert fake_scanner.paths == [unborn_public.resolve()]
         for relative in OPTIONAL_PUBLIC_FILES:
             assert not (unborn_public / relative).exists()

- [ ] **Step 3: Add a public-owned product ``.gitignore``**

  Create this exact file; it does not ignore ``uv.lock``、``LICENSE``、``scripts``、``src``、``tests``、
  or source ``docs``:

  .. code-block:: text

     __pycache__/
     *.py[cod]
     .venv/
     .pytest_cache/
     .ruff_cache/
     .coverage
     .coverage.*
     htmlcov/
     coverage.xml
     dist/
     build/
     *.egg-info/
     docs/_build/
     .DS_Store
     .idea/
     .vscode/

- [ ] **Step 4: Add the independent public CI workflow**

  Create ``.github/workflows/ci.yml`` exactly as this independent wrapper; checkout does not request
  submodules:

  .. code-block:: yaml

     name: CI

     on:
       push:
         branches: [main]
       pull_request:
       workflow_dispatch:

     permissions:
       contents: read

     jobs:
       verify:
         name: verify (${{ matrix.profile }})
         runs-on: ubuntu-latest
         strategy:
           fail-fast: false
           matrix:
             profile: [full, minimum, latest]
         steps:
           - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1
           - uses: astral-sh/setup-uv@c771a70e6277c0a99b617c7a806ffedaca235ff9 # v9.0.0
             with:
               python-version: "3.14"
           - run: ./scripts/ci/verify.sh "${{ matrix.profile }}"

  The public workflow contract test must parse this file as text and assert the exact block
  ``permissions:\n  contents: read\n`` between ``on`` and ``jobs``; no broader or job-specific write permission is
  permitted.

- [ ] **Step 5: Run public standalone verification and inspect staged content**

  Run:

  .. code-block:: bash

     git -C "$seed/repo" add .gitignore .github
     (cd "$seed/repo" && ./scripts/ci/verify.sh full)
     (cd "$seed/repo" && gitleaks dir --redact .)
     git -C "$seed/repo" diff --cached --check
     git -C "$seed/repo" diff --cached --name-only | \
       rg '(^|/)(devenv|\.agents|\.claude|\.codex|\.devcontainer|docs_draft|reviews)(/|$)' \
       && exit 1 || true

  Expected: verification and Gitleaks exit 0; forbidden-path search finds nothing.

- [ ] **Step 6: USER GATE — review, commit, and push the first public commit**

  Stop automation and show ``git status``、``git diff --cached --stat``、the complete staged path list, and
  Gitleaks output. After the user explicitly approves this external change, a human runs:

  .. code-block:: bash

     git -C "$seed/repo" commit -m "feat: publish initial MaatLog source"
     git -C "$seed/repo" push -u origin main
     git -C "$seed/repo" rev-parse HEAD
     git ls-remote https://github.com/usaturn/maatlog.git refs/heads/main

  Expected: local HEAD equals remote ``refs/heads/main``. Record the 40-character OID for Task 4.

Task 4: Add the public submodule without removing ``devenv``
============================================================

**Files:**

* Modify: ``.gitmodules``
* Create gitlink: ``public``
* Test: ``tools/public_sync/tests/test_repository_contract.py``

**Interfaces:**

* Consumes: public ``origin/main`` created in Task 3
* Produces: detached ``public`` submodule and synchronized ``status``

- [ ] **Step 1: Write the failing repository contract**

  Assert ``.gitmodules`` retains ``devenv`` unchanged and adds ``public`` with path ``public``, exact URL,
  branch ``main``, and no ``ignore`` value. Assert both paths are mode 160000, public HEAD equals the
  parent repository's recorded gitlink, public has no local branch, and sync ``status`` is synchronized.

  Implement the persistent metadata checks without depending on an initialized ``devenv`` checkout:

  .. code-block:: python

     import subprocess
     from pathlib import Path

     ROOT = Path(__file__).resolve().parents[3]


     def git(repo: Path, *args: str) -> str:
         return subprocess.run(
             ["git", *args], cwd=repo, check=True, capture_output=True, text=True
         ).stdout.strip()


     def test_both_submodule_contracts_are_recorded() -> None:
         assert git(ROOT, "config", "-f", ".gitmodules", "--get", "submodule.devenv.path") \
             == "devenv"
         assert git(ROOT, "config", "-f", ".gitmodules", "--get", "submodule.public.path") \
             == "public"
         assert git(ROOT, "config", "-f", ".gitmodules", "--get", "submodule.public.url") \
             == "https://github.com/usaturn/maatlog.git"
         assert git(ROOT, "config", "-f", ".gitmodules", "--get", "submodule.public.branch") \
             == "main"
         ignored = subprocess.run(
             ["git", "config", "-f", ".gitmodules", "--get", "submodule.public.ignore"],
             cwd=ROOT,
             check=False,
             capture_output=True,
             text=True,
         )
         assert ignored.returncode == 1
         assert git(ROOT, "ls-tree", "HEAD", "devenv").startswith("160000 commit ")
         assert git(ROOT, "ls-tree", "HEAD", "public").startswith("160000 commit ")


     def test_public_checkout_is_detached_at_parent_gitlink() -> None:
         fields = git(ROOT, "ls-tree", "HEAD", "public").split()
         assert fields[:2] == ["160000", "commit"]
         assert git(ROOT / "public", "rev-parse", "HEAD") == fields[2]
         assert git(ROOT / "public", "branch", "--show-current") == ""

  The ``origin/main`` comparison is intentionally limited to synchronization ``status`` tests; the
  repository contract above proves that the parent records and checks out the exact gitlink OID.

- [ ] **Step 2: Run the test and verify failure**

  Run:

  .. code-block:: bash

     uv run pytest tools/public_sync/tests/test_repository_contract.py -v

  Expected: FAIL because ``public`` is not a submodule.

- [ ] **Step 3: Add, detach, and debranch the public submodule**

  Run:

  .. code-block:: bash

     git submodule add -b main https://github.com/usaturn/maatlog.git public
     git config -f .gitmodules submodule.public.branch main
     git config -f .gitmodules --unset-all submodule.public.ignore || true
     git -C public fetch origin main
     git -C public checkout --detach origin/main
     if git -C public show-ref --verify --quiet refs/heads/main; then
       git -C public branch -D main
     fi
     git add .gitmodules public

  Expected: existing ``devenv`` entry remains byte-for-byte except for the appended public entry.

- [ ] **Step 4: Run contract and sync status**

  Run:

  .. code-block:: bash

     uv run pytest tools/public_sync/tests/test_repository_contract.py -v
     uv run python -m tools.public_sync status
     git submodule status

  Expected: tests pass; status JSON says ``synchronized``; both submodules are listed.

- [ ] **Step 5: Commit**

  Run:

  .. code-block:: bash

     git add .gitmodules public tools/public_sync/tests/test_repository_contract.py
     git commit -m "feat: mount public MaatLog repository as synchronization target"

Task 5: Parent upper-superset CI
================================

**Files:**

* Modify: ``.github/workflows/ci.yml``
* Test: ``tools/public_sync/tests/test_parent_workflow_contract.py``
* Contract source: ``.devcontainer/install_beforehand.bash``

**Interfaces:**

* Consumes: shared verify script and initialized public submodule
* Produces: parent workflow that allows export-required but rejects import-required/unsafe

- [ ] **Step 1: Add failing job-aware workflow and Gitleaks pin contract tests**

  Assert parent workflow does not initialize ``devenv``; the ``quality`` matrix job initializes ``public``
  after checkout and before its verifier step for every matrix expansion; the other repository-aware jobs
  initialize only ``public``; all shared profiles run; root and sync-engine tests run; ``status --ci`` is
  invoked; a public candidate is prepared; and the shared full profile runs inside that candidate.

  The same parent-only test module must extract the Gitleaks version and archive SHA-256 from the exact
  installer assignments and from the ``public-candidate`` job's named install step. Compare the two pairs to
  each other and to the single approved pair ``8.30.1`` /
  ``551f6fc83ea457d62a0d98237cbad105af8d557003051f41f3e7ca7b3f2470eb``. This test reads parent files only;
  no public checkout imports parent-only tooling.

  Parse the workflow as text so PyYAML does not reinterpret the YAML ``on`` key:

  .. code-block:: python

     import re
     from pathlib import Path

     import pytest

     from tools.public_sync.cli import status_exit_code
     from tools.public_sync.model import ExitCode, SyncState

     ROOT = Path(__file__).resolve().parents[3]
     APPROVED_GITLEAKS_PIN = (
         "8.30.1",
         "551f6fc83ea457d62a0d98237cbad105af8d557003051f41f3e7ca7b3f2470eb",
     )


     def _job_body(workflow: str, name: str) -> str:
         match = re.search(
             rf"(?ms)^  {re.escape(name)}:\n(?P<body>.*?)(?=^  [a-z][a-z0-9-]*:\n|\Z)",
             workflow,
         )
         assert match is not None, name
         return match.group("body")


     def _named_step(job: str, name: str) -> str:
         match = re.search(
             rf"(?ms)^      - name: {re.escape(name)}\n(?P<body>.*?)(?=^      - |\Z)",
             job,
         )
         assert match is not None, name
         return match.group("body")


     def _one(pattern: str, text: str) -> str:
         matches = re.findall(pattern, text, flags=re.MULTILINE)
         assert len(matches) == 1, pattern
         return matches[0]


     def test_parent_workflow_is_a_private_superset() -> None:
         workflow = (ROOT / ".github/workflows/ci.yml").read_text()
         quality = _job_body(workflow, "quality")
         assert "profile: [full, minimum, latest]" in quality
         for profile in ("full", "minimum", "latest"):
             assert profile in quality
         assert quality.count("git submodule update --init public") == 1
         assert quality.index("actions/checkout@") < quality.index(
             "git submodule update --init public"
         ) < quality.index('./scripts/ci/verify.sh "${{ matrix.profile }}"')
         assert "git submodule update --init devenv" not in workflow
         assert "tools/devenv_migration/tests tools/public_sync/tests" in workflow
         assert "python -m tools.public_sync status --ci" in workflow
         assert "python -m tools.public_sync export" in workflow
         assert "./scripts/ci/verify.sh full" in workflow


     def test_gitleaks_installer_and_parent_ci_share_approved_pin() -> None:
         installer = (ROOT / ".devcontainer/install_beforehand.bash").read_text()
         workflow = (ROOT / ".github/workflows/ci.yml").read_text()
         install_step = _named_step(_job_body(workflow, "public-candidate"), "Install Gitleaks")
         installer_pin = (
             _one(r'^readonly GITLEAKS_VERSION="([^"]+)"$', installer),
             _one(r'^readonly GITLEAKS_ARCHIVE_SHA256="([0-9a-f]{64})"$', installer),
         )
         ci_pin = (
             _one(r'^\s+GITLEAKS_VERSION: "([^"]+)"$', install_step),
             _one(r'^\s+GITLEAKS_ARCHIVE_SHA256: "([0-9a-f]{64})"$', install_step),
         )
         assert installer_pin == ci_pin == APPROVED_GITLEAKS_PIN
         assert "v${GITLEAKS_VERSION}/gitleaks_${GITLEAKS_VERSION}_linux_x64.tar.gz" \
             in install_step
         assert '"$GITLEAKS_ARCHIVE_SHA256"' in install_step


     @pytest.mark.parametrize(
         ("state", "expected"),
         [
             (SyncState.SYNCHRONIZED, ExitCode.OK),
             (SyncState.EXPORT_REQUIRED, ExitCode.OK),
             (SyncState.IMPORT_REQUIRED, ExitCode.ACTION_REQUIRED),
             (SyncState.UNSAFE, ExitCode.UNSAFE),
         ],
     )
     def test_ci_status_exit_mapping(state: SyncState, expected: ExitCode) -> None:
         assert status_exit_code(state, ci=True) is expected

- [ ] **Step 2: Add ``status --ci`` behavior before editing workflow**

  Extend CLI tests and implementation so ``status --ci`` exits 0 for synchronized and export-required,
  exits 2 for import-required, and exits 3/4 for unsafe/environment errors. JSON state remains unchanged.
  Define ``status_exit_code(state: SyncState, *, ci: bool) -> ExitCode`` in ``cli.py`` and call it from the
  status handler; this is the function exercised by Step 1's parameterized contract.

- [ ] **Step 3: Replace parent CI with explicit jobs**

  Use pinned checkout/setup-uv SHAs from the public workflow. Checkout normally, then run only
  ``git submodule update --init public``. Jobs:

  * ``quality`` matrix: ``full/minimum/latest`` through the shared script
  * ``private-contract``: root migration tests plus all ``tools/public_sync/tests``
  * ``public-candidate``: install pinned Gitleaks, run ``status --ci``, run export, parse its JSON worktree
    path, then run ``./scripts/ci/verify.sh full`` in that generated worktree

  Implement the wrapper with this structure; do not push, create PRs, initialize, or fetch ``devenv``:

  .. code-block:: yaml

     name: CI

     on:
       push:
         branches: [main]
       pull_request:
       workflow_dispatch:

     permissions:
       contents: read

     jobs:
       quality:
         name: quality (${{ matrix.profile }})
         runs-on: ubuntu-latest
         strategy:
           fail-fast: false
           matrix:
             profile: [full, minimum, latest]
         steps:
           - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1
           - run: git submodule update --init public
           - uses: astral-sh/setup-uv@c771a70e6277c0a99b617c7a806ffedaca235ff9 # v9.0.0
             with:
               python-version: "3.14"
           - run: ./scripts/ci/verify.sh "${{ matrix.profile }}"

       private-contract:
         runs-on: ubuntu-latest
         steps:
           - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1
             with:
               fetch-depth: 0
           - uses: astral-sh/setup-uv@c771a70e6277c0a99b617c7a806ffedaca235ff9 # v9.0.0
             with:
               python-version: "3.14"
           - run: git submodule update --init public
           - run: uv sync --locked --all-groups
           - run: uv run --no-sync pytest tools/devenv_migration/tests tools/public_sync/tests -v

       public-candidate:
         runs-on: ubuntu-latest
         steps:
           - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1
             with:
               fetch-depth: 0
           - uses: astral-sh/setup-uv@c771a70e6277c0a99b617c7a806ffedaca235ff9 # v9.0.0
             with:
               python-version: "3.14"
           - run: git submodule update --init public
           - name: Install Gitleaks
             env:
               GITLEAKS_VERSION: "8.30.1"
               GITLEAKS_ARCHIVE_SHA256: "551f6fc83ea457d62a0d98237cbad105af8d557003051f41f3e7ca7b3f2470eb"
             run: |
               tmp="$(mktemp -d)"
               trap 'rm -rf "$tmp"' EXIT
               archive="$tmp/gitleaks.tar.gz"
               curl -fL -o "$archive" \
                 "https://github.com/gitleaks/gitleaks/releases/download/v${GITLEAKS_VERSION}/gitleaks_${GITLEAKS_VERSION}_linux_x64.tar.gz"
               printf '%s  %s\n' "$GITLEAKS_ARCHIVE_SHA256" "$archive" | sha256sum -c -
               tar -xzf "$archive" -C "$tmp" gitleaks
               sudo install -m 0755 "$tmp/gitleaks" /usr/local/bin/gitleaks
           - run: uv sync --locked --all-groups
           - run: uv run python -m tools.public_sync status --ci
           - id: export
             run: |
               result="$(uv run python -m tools.public_sync export)"
               path="$(printf '%s' "$result" | uv run python -c \
                 'import json,sys; print(json.load(sys.stdin)["worktree"])')"
               printf 'path=%s\n' "$path" >> "$GITHUB_OUTPUT"
           - run: ./scripts/ci/verify.sh full
             working-directory: ${{ steps.export.outputs.path }}

- [ ] **Step 4: Run local workflow contracts and candidate simulation**

  Run:

  .. code-block:: bash

     uv run pytest tools/public_sync/tests/test_parent_workflow_contract.py -v
     uv run pytest tools/public_sync/tests -v
     uv run python -m tools.public_sync status --ci
     export_json="$(uv run python -m tools.public_sync export)"
     candidate="$(printf '%s' "$export_json" | uv run python -c \
       'import json,sys; print(json.load(sys.stdin)["worktree"])')"
     (cd "$candidate" && ./scripts/ci/verify.sh full)

  Expected: all commands exit 0. Candidate may have an empty staged diff when synchronized.

- [ ] **Step 5: Commit**

  Run:

  .. code-block:: bash

     git add .github/workflows/ci.yml tools/public_sync
     git commit -m "ci: validate private source and generated public candidate"

Task 6: End-to-end phase verification and handoff
=================================================

**Files:** none

**Interfaces:**

* Produces: evidence that the public remote and parent gitlink are synchronized and independently healthy

- [ ] **Step 1: Run parent and public full gates**

  Run:

  .. code-block:: bash

     ./scripts/ci/verify.sh full
     uv run pytest tools/devenv_migration/tests tools/public_sync/tests -v
     uv run python -m tools.public_sync status
     (cd public && ./scripts/ci/verify.sh full)
     (cd public && gitleaks dir --redact .)

  Expected: all commands exit 0 and status is synchronized.

- [ ] **Step 2: Verify exact shared parity and repository independence**

  Run:

  .. code-block:: bash

     uv run python -m tools.public_sync status
     test "$(git -C public rev-parse HEAD)" = "$(git -C public rev-parse origin/main)"
     test -z "$(git -C public branch --format='%(refname:short)')"
     test "$(git config -f .gitmodules --get submodule.public.url)" = \
       "https://github.com/usaturn/maatlog.git"
     if git config -f .gitmodules --get submodule.public.ignore; then exit 1; fi
     git ls-tree HEAD devenv public

  Expected: public is detached and branchless; both gitlinks exist; public has no ignore setting.

- [ ] **Step 3: Perform a clean standalone clone of the public remote**

  Run:

  .. code-block:: bash

     probe="$(mktemp -d /tmp/maatlog-public-clone-probe.XXXXXX)"
     git clone https://github.com/usaturn/maatlog.git "$probe/repo"
     (cd "$probe/repo" && ./scripts/ci/verify.sh full)
     ! find "$probe/repo" -maxdepth 2 \
       \( -name devenv -o -name .agents -o -name .claude -o -name .devcontainer \) -print -quit | grep .

  Expected: full gate passes and no private environment path exists.

- [ ] **Step 4: Show handoff state without pushing the parent branch**

  Run:

  .. code-block:: bash

     git status --short --branch
     git log --oneline origin/main..HEAD
     git diff --stat origin/main...HEAD

  Expected: worktree is clean and only reviewed Phase 3 commits are ahead. Parent push/PR remains a human action.
