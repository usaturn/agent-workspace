==========================================
Public Sync Engine Implementation Plan
==========================================

.. note::

   **For agentic workers:** REQUIRED SUB-SKILL: use
   ``superpowers:subagent-driven-development`` (recommended) or
   ``superpowers:executing-plans`` to implement this plan task-by-task. Steps
   use checkbox (``- [ ]``) syntax for tracking.

**Goal:** private 親を正本とし、public gitlink を同期基点に ``status``、``import``、
``export``、``ack`` を fail-closed で準備する親専用 CLI を構築する。

**Architecture:** TOML manifest がパス所有権を定義し、Git adapter が ``P0``（gitlink）と
``P1``（public ``origin/main``）を取得する。snapshot/merge 層は Git 操作から独立し、
operation 層だけが隔離 worktree と index を変更する。remote commit・push は実装しない。

**Tech Stack:** Python 3.14 standard library、``tomllib``、Git CLI、pytest、uv 0.12.2、
Gitleaks 8.30.1。

グローバル制約
==============

* Phase 1 が merge 済みの ``origin/main`` から新しい隔離 worktree/branch を作る
* branch は ``feat/public-sync-engine``
* public remote は ``https://github.com/usaturn/maatlog.git`` 以外を拒否する
* ``public/`` は通常時 detached。ローカル ``main`` を作らない
* 同期ツールは commit、push、PR 作成、merge を行わない
* shared path では regular file と executable regular file だけを許可する
* path traversal、symlink、gitlink、special file、未分類 path は拒否する
* Python コマンドはすべて ``uv`` 経由で実行する
* 実 remote は Phase 3 まで変更しない。全 integration test は temp repository を使う

ファイル構成と公開 interface
=============================

.. list-table::
   :header-rows: 1
   :widths: 38 62

   * - パス
     - 単一責務
   * - ``sync/public-files.toml``
     - remote、submodule path、shared/parent/public path root の契約
   * - ``tools/public_sync/model.py``
     - immutable dataclass、enum、exit code
   * - ``tools/public_sync/manifest.py``
     - TOML parse、path normalization、所有権分類
   * - ``tools/public_sync/git.py``
     - subprocess 経由の read-only Git query と限定された worktree/index 操作
   * - ``tools/public_sync/snapshot.py``
     - worktree/commit の shared file snapshot と安全な materialize
   * - ``tools/public_sync/merge.py``
     - three-way content merge と conflict report
   * - ``tools/public_sync/state.py``
     - synchronized/export-required/import-required/unsafe 判定
   * - ``tools/public_sync/operations.py``
     - import/export/ack の隔離 worktree orchestration
   * - ``tools/public_sync/cli.py``、``__main__.py``
     - CLI parse、表示、exit code
   * - ``tools/public_sync/tests/``
     - unit/integration contract

外部 interface:

.. code-block:: bash

   uv run python -m tools.public_sync status
   uv run python -m tools.public_sync import
   uv run python -m tools.public_sync export
   uv run python -m tools.public_sync ack

exit code は ``0=成功/同期済み``、``2=安全な同期操作が必要``、
``3=競合またはunsafe``、``4=環境・Git前提違反`` とする。

Task 0: Phase 1 merge確認と隔離worktree
============================================================

**Files:** none

**Interfaces:**

* Consumes: Phase 1 がmerge済みの ``origin/main``
* Produces: ``/workspaces/maatlog/.worktrees/public-sync-engine`` on ``feat/public-sync-engine``

- [ ] **Step 1: Verify Phase 1 is present on origin/main**

  Run:

  .. code-block:: bash

     cd /workspaces/maatlog
     git fetch origin
     test -z "$(git status --porcelain)"
     git show origin/main:tools/devenv_migration/tests/test_root_contract.py >/dev/null
     git show origin/main:uv.lock >/dev/null
     git show origin/main:LICENSE >/dev/null

  Expected: all commands exit 0. Otherwise stop until Phase 1 is merged.

- [ ] **Step 2: Create the Phase 2 worktree**

  Run:

  .. code-block:: bash

     git worktree add .worktrees/public-sync-engine \
       -b feat/public-sync-engine origin/main
     git -C .worktrees/public-sync-engine status --short --branch

  Expected: clean branch ``feat/public-sync-engine`` based on current ``origin/main``.

Task 1: Manifest と domain model
=================================

**Files:**

* Create: ``sync/public-files.toml``
* Create: ``tools/__init__.py``
* Create: ``tools/public_sync/__init__.py``
* Create: ``tools/public_sync/model.py``
* Create: ``tools/public_sync/manifest.py``
* Test: ``tools/public_sync/tests/test_manifest.py``

**Interfaces:**

* Produces: ``Manifest``、``Ownership``、``SyncState``、``ExitCode``、
  ``load_manifest(path: Path) -> Manifest``、
  ``Manifest.classify(path: PurePosixPath, side: RepositorySide)``

- [ ] **Step 1: Write manifest parsing and rejection tests**

  Create tests covering exact classification and invalid overlap:

  .. code-block:: python

     from pathlib import Path, PurePosixPath

     import pytest

     from tools.public_sync.manifest import ManifestError, load_manifest
     from tools.public_sync.model import Ownership, RepositorySide


     def test_repository_manifest_classifies_exact_paths() -> None:
         manifest = load_manifest(Path("sync/public-files.toml"))
         assert manifest.public_remote == "https://github.com/usaturn/maatlog.git"
         assert manifest.public_path == PurePosixPath("public")
         assert manifest.classify(
             PurePosixPath("src/maatlog/config.py"), RepositorySide.PUBLIC
         ) is Ownership.SHARED
         assert manifest.classify(
             PurePosixPath(".github/workflows/ci.yml"), RepositorySide.PUBLIC
         ) is Ownership.PUBLIC
         assert manifest.classify(
             PurePosixPath(".github/workflows/ci.yml"), RepositorySide.PARENT
         ) is Ownership.PARENT
         assert manifest.classify(
             PurePosixPath(".agents/skills/x/SKILL.md"), RepositorySide.PARENT
         ) is Ownership.PARENT
         assert manifest.classify(PurePosixPath("unknown.txt"), RepositorySide.PUBLIC) is None


     @pytest.mark.parametrize("bad", ["../secret", "/absolute", "src/../secret", "."])
     def test_rejects_unsafe_path(tmp_path: Path, bad: str) -> None:
         config = tmp_path / "manifest.toml"
         config.write_text(
             'version = 1\npublic_remote = "https://github.com/usaturn/maatlog.git"\n'
             'public_path = "public"\n[paths]\nshared = ["' + bad + '"]\n'
             'parent = [".agents"]\npublic = [".github"]\n'
         )
         with pytest.raises(ManifestError):
             load_manifest(config)


     def test_rejects_cross_ownership_overlap(tmp_path: Path) -> None:
         config = tmp_path / "manifest.toml"
         config.write_text(
             'version = 1\npublic_remote = "https://github.com/usaturn/maatlog.git"\n'
             'public_path = "public"\n[paths]\nshared = ["docs"]\n'
             'parent = ["docs/private"]\npublic = [".github"]\n'
         )
         with pytest.raises(ManifestError, match="overlap"):
             load_manifest(config)

- [ ] **Step 2: Run tests and verify import failure**

  Run:

  .. code-block:: bash

     uv run pytest tools/public_sync/tests/test_manifest.py -v

  Expected: FAIL with ``ModuleNotFoundError: tools.public_sync``.

- [ ] **Step 3: Define immutable model types**

  Implement these exact public types in ``model.py``:

  .. code-block:: python

     from dataclasses import dataclass
     from enum import IntEnum, StrEnum
     from pathlib import Path, PurePosixPath


     class Ownership(StrEnum):
         SHARED = "shared"
         PARENT = "parent"
         PUBLIC = "public"


     class RepositorySide(StrEnum):
         PARENT = "parent"
         PUBLIC = "public"


     class SyncState(StrEnum):
         SYNCHRONIZED = "synchronized"
         EXPORT_REQUIRED = "export-required"
         IMPORT_REQUIRED = "import-required"
         UNSAFE = "unsafe"


     class ExitCode(IntEnum):
         OK = 0
         ACTION_REQUIRED = 2
         UNSAFE = 3
         ENVIRONMENT = 4


     @dataclass(frozen=True)
     class Manifest:
         version: int
         public_remote: str
         public_path: PurePosixPath
         shared: tuple[PurePosixPath, ...]
         parent: tuple[PurePosixPath, ...]
         public: tuple[PurePosixPath, ...]

         def classify(self, path: PurePosixPath, side: RepositorySide) -> Ownership | None:
             if any(path == root or root in path.parents for root in self.shared):
                 return Ownership.SHARED
             owner = Ownership.PARENT if side is RepositorySide.PARENT else Ownership.PUBLIC
             roots = self.parent if side is RepositorySide.PARENT else self.public
             if any(path == root or root in path.parents for root in roots):
                 return owner
             return None


     @dataclass(frozen=True)
     class PublicRefs:
         gitlink_oid: str
         checkout_oid: str
         remote_main_oid: str
         remote_url: str


     @dataclass(frozen=True)
     class StateReport:
         state: SyncState
         refs: PublicRefs | None
         parent_digest: str | None
         public_digest: str | None
         reason: str

     @dataclass(frozen=True)
     class PreparedWorktree:
         path: Path
         branch: str
         staged_paths: tuple[PurePosixPath, ...]
         base_oid: str
         target_oid: str


     @dataclass(frozen=True)
     class AckResult:
         public_oid: str
         staged_path: PurePosixPath

  ``classify_state`` must construct an unsafe report with ``refs=None``, ``parent_digest=None``, and
  ``public_digest=None`` when the parent-index ownership gate fails before remote preflight. These fields
  are unavailable rather than fabricated; the CLI serializes the corresponding ``gitlink`` and
  ``public_head`` values as JSON ``null``.

- [ ] **Step 4: Add the exact repository manifest**

  Create ``sync/public-files.toml``:

  .. code-block:: toml

     version = 1
     public_remote = "https://github.com/usaturn/maatlog.git"
     public_path = "public"

     [paths]
     shared = [
       "src",
       "tests",
       "docs",
       "README.rst",
       "README.ja.rst",
       "pyproject.toml",
       "uv.lock",
       "LICENSE",
       "scripts/ci/verify.sh",
     ]
     parent = [
       ".agents",
       ".claude",
       ".codex",
       ".devcontainer",
       ".github",
       ".gitignore",
       ".gitmodules",
       ".mcp.json",
       ".superpowers",
       "CLAUDE.md",
       "opencode.json",
       "devenv",
       "public",
       "docs_draft",
       "reviews",
       "sync",
       "tools",
     ]
     public = [
       ".github",
       ".gitignore",
       ".gitattributes",
       "CODE_OF_CONDUCT.md",
       "CONTRIBUTING.md",
       "SECURITY.md",
     ]

- [ ] **Step 5: Implement strict TOML parsing**

  In ``manifest.py``, use ``tomllib.loads`` and a helper that rejects absolute paths, ``.``/``..``
  components, duplicates, and any ancestor/descendant pair assigned to different owners. Require
  ``version == 1`` and exact keys ``version/public_remote/public_path/paths``; unknown keys raise
  ``ManifestError``. Reject shared-vs-parent and shared-vs-public overlap. Allow parent-vs-public overlap
  because ``.github`` and ``.gitignore`` have separate ownership in the two repositories.

  Core normalization:

  .. code-block:: python

     def _normalize(raw: str) -> PurePosixPath:
         path = PurePosixPath(raw)
         if (
             not raw
             or not path.parts
             or path.is_absolute()
             or any(part in {"", ".", ".."} for part in path.parts)
         ):
             raise ManifestError(f"unsafe path: {raw!r}")
         return path

  Define the public parse failure before ``load_manifest``:

  .. code-block:: python

     class ManifestError(ValueError):
         """The ownership manifest is malformed or unsafe."""

- [ ] **Step 6: Run tests and commit**

  Run:

  .. code-block:: bash

     uv run pytest tools/public_sync/tests/test_manifest.py -v
     git add sync tools
     git diff --cached --check
     git commit -m "feat: define public synchronization manifest"

Task 2: Git adapter と repository preflight
============================================

**Files:**

* Create: ``tools/public_sync/git.py``
* Test: ``tools/public_sync/tests/conftest.py``
* Test: ``tools/public_sync/tests/test_git.py``

**Interfaces:**

* Consumes: ``Manifest.public_remote`` and ``Manifest.public_path``
* Produces: ``run_git``、``run_git_bytes``、``read_public_refs``、``is_ancestor``、``ensure_clean``、
  ``add_worktree``、``stage_gitlink``、``run_git_result``

- [ ] **Step 1: Create temp parent/public repository fixtures**

  ``conftest.py`` must create two repositories with configured test identity, one public initial commit,
  and a parent gitlink inserted by passing
  ``f"160000,{public_oid},public"`` to ``git update-index --add --cacheinfo``. Return a dataclass containing
  ``parent``, ``parent_remote``, ``public_remote``, ``public_checkout``, and ``public_oid``. Use the local
  bare repository URL as the fixture's expected remote so fetch remains local; production obtains the exact
  HTTPS expectation from ``sync/public-files.toml``.

  Keep remote-writing activity in a separate author clone so the nested checkout remains detached at
  ``P0``. Define the fixture interface used by every later integration test:

  .. code-block:: python

     @dataclass
     class RepoPair:
         parent: Path
         parent_remote: Path
         public_remote: Path
         public_author: Path
         public_checkout: Path
         public_oid: str

         def git(self, repo: Path, *args: str) -> str:
             return subprocess.run(
                 ["git", *args], cwd=repo, check=True, text=True, capture_output=True
             ).stdout.strip()

         def parent_head(self) -> str:
             return self.git(self.parent, "rev-parse", "HEAD")

         def remote_refs(self) -> str:
             return self.git(self.public_remote, "show-ref")

         def commit_public(self, relative: str, text: str) -> str:
             path = self.public_author / relative
             path.parent.mkdir(parents=True, exist_ok=True)
             path.write_text(text)
             self.git(self.public_author, "add", relative)
             self.git(self.public_author, "commit", "-m", f"public: change {relative}")
             self.git(self.public_author, "push", "origin", "HEAD:main")
             return self.git(self.public_author, "rev-parse", "HEAD")

         def commit_parent(self, relative: str, text: str) -> str:
             path = self.parent / relative
             path.parent.mkdir(parents=True, exist_ok=True)
             path.write_text(text)
             self.git(self.parent, "add", relative)
             self.git(self.parent, "commit", "-m", f"parent: change {relative}")
             return self.parent_head()

  The fixture configures ``user.name`` and ``user.email`` in both writable repositories, creates
  ``public_author`` and the bare remote first, then clones the nested ``public_checkout`` and checks it out
  detached before inserting its OID into the parent index. After the public initial commit and parent
  gitlink commit, create a real parent ``origin/main`` with the local bare remote, without fetching any
  GitHub remote during fixture setup:

  .. code-block:: python

     parent_remote = tmp_path / "parent.git"
     subprocess.run(
         ["git", "init", "--bare", "--initial-branch=main", str(parent_remote)],
         check=True,
     )
     pair = RepoPair(
         parent=parent,
         parent_remote=parent_remote,
         public_remote=public_remote,
         public_author=public_author,
         public_checkout=public_checkout,
         public_oid=public_oid,
     )
     pair.git(parent, "remote", "add", "origin", parent_remote.as_uri())
     pair.git(parent, "push", "-u", "origin", "HEAD:main")
     assert pair.git(parent, "rev-parse", "HEAD") == pair.git(
         parent, "rev-parse", "origin/main"
     )
     return pair

  All later import/export integration tests use this local parent bare remote; fixture setup never fetches
  or contacts a GitHub remote.

- [ ] **Step 2: Write preflight tests**

  Cover exact remote acceptance, wrong remote rejection, dirty checkout rejection, gitlink parsing, and
  fast-forward ancestry:

  .. code-block:: python

     def test_reads_matching_gitlink_checkout_and_remote(repo_pair) -> None:
         refs = read_public_refs(
             repo_pair.parent, Path("public"), repo_pair.public_remote.as_uri()
         )
         assert refs.gitlink_oid == repo_pair.public_oid
         assert refs.checkout_oid == repo_pair.public_oid
         assert refs.remote_main_oid == repo_pair.public_oid


     def test_rejects_wrong_remote(repo_pair) -> None:
         repo_pair.git(
             repo_pair.public_checkout,
             "remote",
             "set-url",
             "origin",
             "https://example.invalid/x.git",
         )
         with pytest.raises(RepositoryError, match="remote URL"):
             read_public_refs(
                 repo_pair.parent, Path("public"), repo_pair.public_remote.as_uri()
             )


     def test_rejects_dirty_public_checkout(repo_pair) -> None:
         (repo_pair.public_checkout / "README.rst").write_text("dirty")
         with pytest.raises(RepositoryError, match="dirty"):
             read_public_refs(
                 repo_pair.parent, Path("public"), repo_pair.public_remote.as_uri()
             )

- [ ] **Step 3: Verify tests fail and implement the adapter**

  Run tests first and expect import failure. Implement the result-returning primitive exactly as follows:

  .. code-block:: python

     def run_git_result(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
         return subprocess.run(
             ["git", *args],
             cwd=repo,
             check=False,
             capture_output=True,
             text=True,
         )

  ``run_git`` must call ``run_git_result`` and raise ``RepositoryError`` for any non-zero return code.
  Use ``run_git_result`` directly only for operations where non-zero is a normal branch, such as
  ``git symbolic-ref -q HEAD``, unborn HEAD, and ``git config --get``. Add tests that distinguish detached
  HEAD (returncode 1) from a real Git error (returncode 128).

  ``run_git`` uses an argument list, captured UTF-8 output, and no shell. Parse gitlink using:

  .. code-block:: python

     def gitlink_oid(parent: Path, relative: PurePosixPath) -> str:
         output = run_git(parent, "ls-tree", "HEAD", "--", relative.as_posix())
         mode, kind, oid, name = output.split()
         if (mode, kind, name) != ("160000", "commit", relative.as_posix()):
             raise RepositoryError(f"not a gitlink: {relative}")
         return oid

  ``run_git_bytes`` uses the same no-shell subprocess contract without text decoding and is mandatory for
  ``-z`` output and blob content. ``read_public_refs`` must fetch ``origin main`` before resolving
  ``origin/main``, require detached HEAD
  via ``git symbolic-ref -q HEAD`` returning 1, require clean porcelain output, and compare remote URL
  byte-for-byte.

  All preflight failures use this module-owned exception, so the CLI can map them without swallowing
  unrelated programming errors:

  .. code-block:: python

     class RepositoryError(RuntimeError):
         """A repository does not satisfy the synchronization contract."""

- [ ] **Step 4: Run tests and commit**

  Run:

  .. code-block:: bash

     uv run pytest tools/public_sync/tests/test_git.py -v
     git add tools/public_sync
     git commit -m "feat: validate public repository git state"

Task 3: Shared snapshot と危険ファイル拒否
==========================================

**Files:**

* Create: ``tools/public_sync/snapshot.py``
* Test: ``tools/public_sync/tests/test_snapshot.py``

**Interfaces:**

* Produces: ``Blob(mode: int, data: bytes)``、``Snapshot``、
  ``snapshot_worktree(repo: Path, shared_roots: tuple[PurePosixPath, ...]) -> Snapshot``、
  ``snapshot_commit``、``materialize``、``digest``

- [ ] **Step 1: Write snapshot parity and rejection tests**

  Tests must prove that regular/executable modes and bytes survive a round trip, deleted shared files are
  removed from the destination, public-only files remain, and symlink/FIFO/gitlink entries raise
  ``UnsafeEntryError``. Create FIFO only on platforms with ``os.mkfifo`` and mark that case with
  ``pytest.mark.skipif`` on unsupported platforms.

  Include this concrete deletion/public-preservation case:

  .. code-block:: python

     def test_materialize_replaces_only_shared_roots(tmp_path: Path) -> None:
         destination = tmp_path / "public"
         (destination / "src").mkdir(parents=True)
         (destination / "src/stale.py").write_text("stale")
         (destination / ".github").mkdir()
         (destination / ".github/workflows.yml").write_text("public-only")
         snapshot = Snapshot(
             {PurePosixPath("src/new.py"): Blob(0o100755, b"print('ok')\n")}
         )

         materialize(snapshot, destination, (PurePosixPath("src"),))

         assert not (destination / "src/stale.py").exists()
         assert (destination / "src/new.py").read_bytes() == b"print('ok')\n"
         assert (destination / "src/new.py").stat().st_mode & 0o111
         assert (destination / ".github/workflows.yml").read_text() == "public-only"


     def test_snapshot_rejects_a_tracked_symlink(repo_pair) -> None:
         repo = repo_pair.parent
         (repo / "src").mkdir()
         (repo / "src/link").symlink_to("outside")
         repo_pair.git(repo, "add", "src/link")
         with pytest.raises(UnsafeEntryError, match="src/link"):
             snapshot_worktree(repo, (PurePosixPath("src"),))


     def test_snapshot_uses_only_tracked_files(repo_pair) -> None:
         repo = repo_pair.parent
         repo_pair.commit_parent("src/app.py", "print('tracked')\n")
         (repo / ".gitignore").write_text("__pycache__/\n")
         (repo / "src/__pycache__").mkdir()
         (repo / "src/__pycache__/app.pyc").write_bytes(b"ignored")

         snapshot = snapshot_worktree(repo, (PurePosixPath("src"),))

         assert tuple(snapshot.entries) == (PurePosixPath("src/app.py"),)


     def test_file_root_round_trip_preserves_executable_mode(repo_pair, tmp_path: Path) -> None:
         repo = repo_pair.parent
         script = repo / "scripts/ci/verify.sh"
         script.parent.mkdir(parents=True)
         script.write_text("#!/usr/bin/env bash\nexit 0\n")
         script.chmod(0o755)
         repo_pair.git(repo, "add", "scripts/ci/verify.sh")
         repo_pair.git(repo, "commit", "-m", "add verifier")

         snapshot = snapshot_worktree(
             repo, (PurePosixPath("scripts/ci/verify.sh"),)
         )
         materialize(
             snapshot,
             tmp_path,
             (PurePosixPath("scripts/ci/verify.sh"),),
         )

         assert (tmp_path / "scripts/ci/verify.sh").stat().st_mode & 0o111


     def test_materialize_deletes_missing_file_root_only(tmp_path: Path) -> None:
         destination = tmp_path / "public"
         destination.mkdir()
         (destination / "scripts/ci").mkdir(parents=True)
         (destination / "scripts/ci/verify.sh").write_text("stale\n")
         (destination / "scripts/ci/other.sh").write_text("keep\n")

         materialize(
             Snapshot({}),
             destination,
             (PurePosixPath("scripts/ci/verify.sh"),),
         )

         assert not (destination / "scripts/ci/verify.sh").exists()
         assert (destination / "scripts/ci/other.sh").read_text() == "keep\n"

- [ ] **Step 2: Implement immutable snapshots**

  Use these types:

  .. code-block:: python

     @dataclass(frozen=True)
     class Blob:
         mode: int
         data: bytes


     @dataclass(frozen=True)
     class Snapshot:
         entries: Mapping[PurePosixPath, Blob]

         def __post_init__(self) -> None:
             object.__setattr__(self, "entries", MappingProxyType(dict(self.entries)))

         def digest(self) -> str:
             value = hashlib.sha256()
             for path, blob in sorted(self.entries.items()):
                 value.update(path.as_posix().encode() + b"\0")
                 value.update(f"{blob.mode:o}".encode() + b"\0")
                 value.update(blob.data + b"\0")
             return value.hexdigest()


     class UnsafeEntryError(RuntimeError):
         """A shared path contains a type that must not be copied."""

  Import ``MappingProxyType`` from ``types``; this prevents callers from mutating a snapshot after its
  digest or merge result has been calculated.

  ``snapshot_worktree`` must enumerate only the Git index with
  ``run_git_bytes(repo, "ls-files", "-s", "-z", "--cached", "--", *shared_root_strings)``. Parse each
  NUL-delimited record as ``mode oid stage\tpath``; require stage ``0`` and mode ``100644`` or ``100755``.
  For every enumerated path, use ``Path.lstat`` to require a regular file and read its bytes from the
  worktree. Reject symlink mode ``120000``, gitlink mode ``160000``, and a missing file with
  ``UnsafeEntryError``. Ignored and untracked paths must not become snapshot entries. File roots are valid
  shared roots, and their exact path is included in the snapshot when tracked. ``snapshot_commit`` must
  call ``run_git_bytes(repo, "ls-tree", "-rz", commit_oid, "--", *shared_root_strings)`` and accept only
  modes ``100644`` and ``100755`` with kind ``blob``; retrieve each object with
  ``run_git_bytes(repo, "cat-file", "blob", blob_oid)``.

- [ ] **Step 3: Implement bounded materialization**

  ``materialize`` receives only a validated manifest and a destination known to be an isolated worktree.
  For each shared root, resolve ``destination / root`` and require it to remain under ``destination``;
  remove only that exact root, recreate parent directories, write bytes, and derive the mode explicitly:

  .. code-block:: python

     permissions = 0o755 if blob.mode == 0o100755 else 0o644
     destination_path.chmod(permissions)

  Reject any other ``blob.mode`` with ``UnsafeEntryError`` before materialization. Never touch public-only
  roots.

- [ ] **Step 4: Run tests and commit**

  Run:

  .. code-block:: bash

     uv run pytest tools/public_sync/tests/test_snapshot.py -v
     git add tools/public_sync
     git commit -m "feat: snapshot and materialize shared repository files"

Task 4: Three-way merge engine
==============================

**Files:**

* Create: ``tools/public_sync/merge.py``
* Test: ``tools/public_sync/tests/test_merge.py``

**Interfaces:**

* Consumes: three ``Snapshot`` values
* Produces: ``merge_snapshots(base, ours, theirs) -> MergeResult`` where result contains merged snapshot
  and an immutable tuple of ``MergeConflict``

- [ ] **Step 1: Write the complete merge matrix as parameterized tests**

  Cover unchanged/theirs-changed, ours-changed/unchanged, identical result, disjoint UTF-8 text edits,
  same-line conflict, delete-vs-modify, add/add same, add/add different, executable-mode conflict, and
  binary conflict. Assert exact conflict path and reason.

  Encode the single-path matrix explicitly; ``B`` creates regular blobs and ``None`` means deletion:

  .. code-block:: python

     def B(text: str, mode: int = 0o100644) -> Blob:
         return Blob(mode, text.encode())


     @pytest.mark.parametrize(
         ("base", "ours", "theirs", "expected", "reason"),
         [
             (B("a\n"), B("a\n"), B("b\n"), B("b\n"), None),
             (B("a\n"), B("b\n"), B("a\n"), B("b\n"), None),
             (B("a\n"), B("b\n"), B("b\n"), B("b\n"), None),
             (B("a\n"), None, B("b\n"), None, "delete-modify"),
             (None, B("a\n"), B("a\n"), B("a\n"), None),
             (None, B("a\n"), B("b\n"), None, "add-add"),
             (B("a\n"), B("x\n", 0o100755), B("x\n"), None, "mode"),
             (B("a\x00"), B("b\x00"), B("c\x00"), None, "binary"),
         ],
     )
     def test_single_path_merge_matrix(base, ours, theirs, expected, reason) -> None:
         result = merge_snapshots(
             snapshot_for(base), snapshot_for(ours), snapshot_for(theirs)
         )
         assert result.snapshot.entries.get(PurePosixPath("README.rst")) == expected
         assert tuple(conflict.reason for conflict in result.conflicts) == (
             () if reason is None else (reason,)
         )

  Define ``snapshot_for(blob)`` in the test as a ``Snapshot`` containing ``README.rst`` when ``blob`` is
  not ``None``. Add one separate test with base ``"one\ntwo\n"``, an edit to line one on ours, and an
  edit to line two on theirs; assert the merged bytes contain both edits. Add a same-line edit test that
  asserts reason ``content``.

- [ ] **Step 2: Implement deterministic fast paths**

  Define the result types before implementing the loop:

  .. code-block:: python

     @dataclass(frozen=True)
     class MergeConflict:
         path: PurePosixPath
         reason: str


     @dataclass(frozen=True)
     class MergeResult:
         snapshot: Snapshot
         conflicts: tuple[MergeConflict, ...]

  For each union path, apply in this order:

  .. code-block:: python

     if ours == theirs:
         merged = ours
     elif ours == base:
         merged = theirs
     elif theirs == base:
         merged = ours
     else:
         merged = _merge_changed_on_both_sides(path, base, ours, theirs)

  ``None`` represents absence. Any delete-vs-modify, mode disagreement, or non-UTF-8/NUL-containing
  changed-on-both content returns a conflict without writing markers.

- [ ] **Step 3: Implement text merge through ``git merge-file``**

  Write base/ours/theirs bytes to a ``TemporaryDirectory`` and run
  ``git merge-file -p --diff3 ours base theirs``. Apply this exact return-code contract:

  * returncode ``0``: adopt the merged bytes, after asserting that they contain no conflict markers;
  * returncode ``1`` through ``127``: treat the value as the conflict count, discard stdout (including
    any marker-bearing output), and record ``MergeConflict(path, "content")``;
  * returncode ``128`` through ``255``: raise ``RepositoryError``;
  * a negative returncode (the process was terminated by a signal): raise ``RepositoryError``.

  Add a fake-runner test to ``tools/public_sync/tests/test_merge.py`` that returns ``returncode == 2``
  for ``README.rst`` and assert the exact result
  ``MergeConflict(PurePosixPath("README.rst"), "content")``. The test must also assert that the
  runner's marker-bearing output is not returned as a merged blob.

- [ ] **Step 4: Run tests and commit**

  Run:

  .. code-block:: bash

     uv run pytest tools/public_sync/tests/test_merge.py -v
     git add tools/public_sync
     git commit -m "feat: merge parent and public shared changes"

Task 5: State classifier と ``status`` CLI
==========================================

**Files:**

* Create: ``tools/public_sync/state.py``
* Create: ``tools/public_sync/cli.py``
* Create: ``tools/public_sync/__main__.py``
* Test: ``tools/public_sync/tests/test_state.py``
* Test: ``tools/public_sync/tests/test_cli.py``

**Interfaces:**

* Produces: ``unclassified_parent_paths(parent: Path, manifest: Manifest) -> tuple[PurePosixPath, ...]``、
  ``classify_state(parent, manifest) -> StateReport`` and CLI exit-code contract

- [ ] **Step 1: Write four-state repository tests**

  Build fixture histories for synchronized, parent-only shared change, public fast-forward, and public
  rewritten/diverged history. Assert state, reason, and exit code. Add a case where public advances only
  under ``.github``; state remains ``IMPORT_REQUIRED`` and reason says ``ack allowed``.

  Use named assertions rather than snapshotting human output:

  .. code-block:: python

     def test_public_only_fast_forward_requires_ack(repo_pair, manifest) -> None:
         repo_pair.commit_public(".github/workflows/ci.yml", "name: public\n")
         report = classify_state(repo_pair.parent, manifest)
         assert report.state is SyncState.IMPORT_REQUIRED
         assert "ack allowed" in report.reason


     def test_parent_shared_edit_requires_export(repo_pair, manifest) -> None:
         repo_pair.commit_parent("README.rst", "parent edit\n")
         report = classify_state(repo_pair.parent, manifest)
         assert report.state is SyncState.EXPORT_REQUIRED


     def test_unclassified_parent_path_is_unsafe(repo_pair, manifest) -> None:
         repo_pair.commit_parent(".superpowers/config", "private\n")
         repo_pair.commit_parent("scripts/ci/verify.sh", "#!/bin/sh\n")
         repo_pair.commit_parent("scripts/release-private.sh", "private release\n")

         report = classify_state(repo_pair.parent, manifest)

         assert report.state is SyncState.UNSAFE
         assert report.refs is None
         assert report.parent_digest is None
         assert report.public_digest is None
         assert "scripts/release-private.sh" in report.reason

  ``.superpowers/config`` is parent-owned, ``scripts/ci/verify.sh`` is shared, and
  ``scripts/release-private.sh`` is intentionally unclassified in this test.

- [ ] **Step 2: Implement classification in the mandated order**

  Define this interface in ``state.py`` and call it before any remote-state classification:

  .. code-block:: python

     def unclassified_parent_paths(parent: Path, manifest: Manifest) -> tuple[PurePosixPath, ...]:
         raw = run_git_bytes(parent, "ls-files", "-z", "--cached")
         try:
             paths = tuple(
                 PurePosixPath(item.decode("utf-8"))
                 for item in raw.split(b"\0")
                 if item
             )
         except UnicodeDecodeError as error:
             raise RepositoryError("tracked path is not UTF-8") from error
         return tuple(
             sorted(
                 path
                 for path in paths
                 if manifest.classify(path, RepositorySide.PARENT) is None
             )
         )

  It must classify every path from ``git ls-files -z --cached`` as ``RepositorySide.PARENT`` and return
  the ``None`` results as a sorted tuple. If the tuple is non-empty, return ``SyncState.UNSAFE`` with the
  exact path list in the reason before checking remote state. Then preflight remote/clean/detached. If
  ``P0 == P1``, compare parent worktree snapshot with public ``P1`` snapshot: equal is synchronized, unequal
  is export-required. If ``P0 != P1`` and ``is_ancestor(P0, P1)`` is true, classify changed paths from
  ``git diff --name-only -z P0 P1``; unclassified or parent-owned paths are unsafe, otherwise import-required.
  Non-fast-forward is unsafe.

- [ ] **Step 3: Implement CLI output and exit mapping**

  ``status`` prints one JSON object with keys ``state``, ``gitlink``, ``public_head``, ``reason``, and
  ``next_action``. For an unsafe result returned before remote preflight, ``gitlink`` and ``public_head``
  are JSON ``null`` because no remote data was read. Map synchronized to 0, safe import/export requirement
  to 2, unsafe to 3, and caught manifest/repository/environment errors to 4. Do not print a Python
  traceback for expected errors.

  Before the Phase 3 parser is added, extend ``tools/public_sync/tests/test_cli.py`` with the mutating
  operation contract test. It parses stdout with ``json.loads`` and compares the exact seven-key set;
  stdout must contain no human-readable prefix or suffix:

  .. code-block:: python

     EXPECTED_OPERATION_KEYS = {
         "command",
         "worktree",
         "branch",
         "staged_paths",
         "base_oid",
         "target_oid",
         "next_action",
     }


     @pytest.mark.parametrize("command", ["import", "export", "ack"])
     def test_successful_operation_prints_one_json_object(command, cli_repo, capsys) -> None:
         exit_code = run_cli([command], parent=cli_repo.parent)
         captured = capsys.readouterr()
         stdout = captured.out
         assert stdout.endswith("\n")
         payload = stdout[:-1]
         assert payload.startswith("{")
         assert payload.endswith("}")
         assert payload == payload.strip()
         report = json.loads(stdout)
         assert set(report) == EXPECTED_OPERATION_KEYS
         assert report["command"] == command
         assert exit_code is ExitCode.OK

  Add equivalent bootstrap assertions in the Phase 3 bootstrap tests: parse its stdout as JSON and assert
  the same key set, using ``report["worktree"]`` for the destination. Do not introduce a
  ``report["destination"]`` parser branch.

- [ ] **Step 4: Run tests and commit**

  Run:

  .. code-block:: bash

     uv run pytest tools/public_sync/tests/test_state.py tools/public_sync/tests/test_cli.py -v
     git add tools/public_sync
     git commit -m "feat: report public synchronization state"

Task 6: ``import`` operation
============================

**Files:**

* Create: ``tools/public_sync/operations.py``
* Test: ``tools/public_sync/tests/test_import.py``

**Interfaces:**

* Produces: ``prepare_import(parent, manifest) -> PreparedWorktree``

- [ ] **Step 1: Write import integration tests**

  Prove that a public shared fast-forward creates
  ``.worktrees/public-import-{refs.remote_main_oid[:12]}`` on branch
  ``sync/import-public-{refs.remote_main_oid[:12]}`` based on
  parent ``origin/main``; stages merged shared files and gitlink ``P1``; preserves parent-only files;
  creates no commit; and leaves existing parent/public worktrees unchanged. Add conflict and public-only
  tests; conflicts must create no branch/worktree.

  The success test records every mutation boundary:

  .. code-block:: python

     def test_import_prepares_only_a_local_parent_worktree(repo_pair, manifest) -> None:
         before_parent = repo_pair.parent_head()
         before_remote = repo_pair.remote_refs()
         public_oid = repo_pair.commit_public("README.rst", "from public\n")

         prepared = prepare_import(repo_pair.parent, manifest)

         assert prepared.branch == f"sync/import-public-{public_oid[:12]}"
         assert prepared.base_oid == before_parent
         assert prepared.target_oid == public_oid
         assert PurePosixPath("README.rst") in prepared.staged_paths
         assert PurePosixPath("public") in prepared.staged_paths
         assert repo_pair.git(
             prepared.path, "diff", "--cached", "--name-only"
         ).splitlines() == ["README.rst", "public"]
         assert repo_pair.parent_head() == before_parent
         assert repo_pair.remote_refs() == before_remote

- [ ] **Step 2: Implement preflight and merge before mutation**

  ``prepare_import`` must calculate all snapshots and ``MergeResult`` before calling ``git worktree add``.
  If conflicts exist, raise ``MergeConflictError`` with every path/reason. Public-only changes raise an
  ``AckRequired`` error directing the caller to ``ack``.

  Define both operation failures in ``operations.py``:

  .. code-block:: python

     class MergeConflictError(RuntimeError):
         def __init__(self, conflicts: tuple[MergeConflict, ...]) -> None:
             self.conflicts = conflicts
             super().__init__("; ".join(f"{c.path}: {c.reason}" for c in conflicts))


     class AckRequired(RuntimeError):
         """The public advance changes only public-owned paths."""

  Before calculating snapshots, require both the parent worktree and nested public checkout to have empty
  ``git status --porcelain`` output.

- [ ] **Step 3: Create and stage the isolated parent worktree**

  After a conflict-free result, create the exact branch/worktree, materialize shared files, stage only
  manifest shared roots, then stage the public gitlink without initializing the submodule:

  .. code-block:: python

     run_git(
         import_worktree,
         "update-index",
         "--add",
         "--cacheinfo",
         f"160000,{refs.remote_main_oid},public",
     )

  Require ``refs.remote_main_oid`` to match ``[0-9a-f]{40}`` before the call. Return path, branch, staged
  paths, base OID, and public OID; do not commit.

- [ ] **Step 4: Run tests and commit**

  Run:

  .. code-block:: bash

     uv run pytest tools/public_sync/tests/test_import.py -v
     git add tools/public_sync
     git commit -m "feat: prepare public changes for parent import"

Task 7: ``export`` and ``ack`` operations
=========================================

**Files:**

* Modify: ``tools/public_sync/operations.py``
* Modify: ``tools/public_sync/cli.py``
* Test: ``tools/public_sync/tests/test_export.py``
* Test: ``tools/public_sync/tests/test_ack.py``

**Interfaces:**

* Produces: ``prepare_export(parent, manifest) -> PreparedWorktree`` and
  ``prepare_ack(parent, manifest) -> AckResult``

- [ ] **Step 1: Write export safety tests**

  Prove export refuses when ``P1 != P0``; otherwise creates a public-repository worktree at
  ``.worktrees/public-export-{parent_head_oid[:12]}`` on branch
  ``sync/export-parent-{parent_head_oid[:12]}``;
  exactly mirrors shared paths; preserves public ``.github``/``.gitignore``; stages only shared paths;
  and creates no commit. Include shared-file deletion.

  The main success test must also prove that no existing checkout or remote ref changes:

  .. code-block:: python

     def test_export_preserves_public_owned_files_and_remote(repo_pair, manifest) -> None:
         before_remote = repo_pair.remote_refs()
         public_ci = (repo_pair.public_checkout / ".github/workflows/ci.yml").read_bytes()
         repo_pair.commit_parent("README.rst", "from parent\n")

         prepared = prepare_export(repo_pair.parent, manifest)

         assert (prepared.path / "README.rst").read_text() == "from parent\n"
         assert (prepared.path / ".github/workflows/ci.yml").read_bytes() == public_ci
         assert PurePosixPath(".github/workflows/ci.yml") not in prepared.staged_paths
         assert repo_pair.remote_refs() == before_remote

- [ ] **Step 2: Implement export**

  Require the entire parent worktree and nested public checkout clean and ``P0 == P1``. Snapshot parent,
  create the public worktree from ``P0`` through ``git -C public worktree add``, materialize shared paths,
  run snapshot parity, and stage shared roots. Return the worktree path and staged diff summary; do not
  commit or push.

- [ ] **Step 3: Write and implement ack tests**

  ``ack`` accepts exactly two cases: (a) ``P0..P1`` contains public-owned changes only, or (b) parent
  shared snapshot byte/mode digest equals public ``P1``. It updates the submodule checkout to detached
  ``P1`` and stages only the parent gitlink. It rejects unimported shared differences, dirty worktrees,
  and non-fast-forward history. It creates no commit.

  Include the public-only case explicitly:

  .. code-block:: python

     def test_ack_stages_only_the_new_public_gitlink(repo_pair, manifest) -> None:
         public_oid = repo_pair.commit_public(".github/workflows/ci.yml", "name: changed\n")
         result = prepare_ack(repo_pair.parent, manifest)
         assert result == AckResult(public_oid, PurePosixPath("public"))
         assert repo_pair.git(
             repo_pair.parent, "diff", "--cached", "--name-only"
         ) == "public"
         assert repo_pair.git(repo_pair.public_checkout, "branch", "--show-current") == ""

- [ ] **Step 4: Wire CLI commands and run the no-remote-mutation contract**

  Fix the mutating-command CLI contract to one JSON object. The four operation responses (``import``,
  ``export``, ``ack``, and bootstrap through ``export --bootstrap-to``) use this contract. ``import``,
  ``export``, and ``ack`` stdout must contain exactly this object followed by one newline; human-readable
  detail belongs on stderr:

  .. code-block:: json

     {
       "command": "export",
       "worktree": "/absolute/path/to/prepared-worktree",
       "branch": "sync/export-parent-0123456789ab",
       "staged_paths": ["README.rst", "src"],
       "base_oid": "0123456789abcdef0123456789abcdef01234567",
       "target_oid": "89abcdef0123456789abcdef0123456789abcdef",
       "next_action": "Run ./scripts/ci/verify.sh full in the prepared worktree, review, commit, and push manually."
     }

  This is the stable seven-key schema: ``command``, ``worktree``, ``branch``, ``staged_paths``,
  ``base_oid``, ``target_oid``, and ``next_action``. Successful ``import`` and ``export`` responses
  populate all seven keys with non-null values. ``ack`` uses the parent repository path in ``worktree``,
  the current branch (or JSON ``null`` when detached) in ``branch``, ``base_oid=P0``, and
  ``target_oid=P1``; it creates no new worktree. ``export --bootstrap-to`` is still the bootstrap
  handling path rather than a fifth command: its response uses ``command="export"``, the destination in
  ``worktree``, ``branch="main"``, ``base_oid=null``, and the parent HEAD in ``target_oid``. Its
  ``staged_paths`` and ``next_action`` remain part of the same seven-key object. Never create a
  bootstrap-specific ``destination`` key.

  Preparation success always exits ``0``. A safe alternative operation request exits ``2``; merge,
  secret-scan, or other unsafe failures exit ``3``; manifest, Git, scanner, or other environment
  precondition failures exit ``4``. In particular, ``AckRequired`` exits ``2`` and sets ``next_action``
  to ``ack``. Successful ``ack`` sets ``next_action`` to ``gitlink を commit してから status/export を再実行``
  (commit the gitlink, then rerun ``status``/``export``). These mutating-command rules do not change the
  separate ``status`` state/exit mapping in Task 5.

  Worktrees are never removed automatically, on either success or failure. The JSON ``next_action`` or
  expected-error stderr must include an absolute-path cleanup command after review, commit, push, or
  investigation is complete:

  .. code-block:: text

     import: git worktree remove /absolute/path/to/public-import-worktree
     export: git -C public worktree remove /absolute/path/to/public-export-worktree

  The import command is run from the parent owner repository; the export command addresses the nested
  ``public`` owner repository. Bootstrap's destination is an independent clone and is not a sync CLI
  cleanup target; ``ack`` creates no worktree. If a deterministic path already exists, do not reuse or
  delete it: stop with ``RepositoryError`` that names the owner repository and includes the corresponding
  absolute cleanup command. Add integration tests that assert a failure after worktree creation leaves the
  already-created worktree in place and that stderr names the correct owner repository and cleanup command.
  Record remote refs before and after every command and assert equality.

  Run:

  .. code-block:: bash

     uv run pytest tools/public_sync/tests/test_export.py tools/public_sync/tests/test_ack.py -v
     uv run pytest tools/public_sync/tests -v

  Expected: all tests pass; no fixture remote gains a new ref.

- [ ] **Step 5: Commit**

  Run:

  .. code-block:: bash

     git add tools/public_sync
     git commit -m "feat: prepare public exports and acknowledge merged changes"

Task 8: Pinned Gitleaks safety gate and phase verification
================================================================================

**Files:**

* Modify: ``.devcontainer/install_beforehand.bash``
* Create: ``tools/public_sync/safety.py``
* Modify: ``tools/public_sync/operations.py``
* Test: ``tools/public_sync/tests/test_safety.py``

**Interfaces:**

* Produces: ``scan_generated_tree(path: Path, runner: Runner = subprocess_runner) -> None`` called before
  an export reports commit-ready and against a shared-only temporary tree before an import reports
  commit-ready

- [ ] **Step 1: Write scanner invocation tests with an injected runner**

  Assert the runner receives exactly ``("gitleaks", "dir", "--redact", str(worktree.resolve()))``;
  exit 0 succeeds; exit 1 raises ``SecretLeakError``; missing executable raises
  ``ScannerUnavailableError``. The test must use a fake runner and must not scan developer credentials.

  Use the injectable boundary directly:

  .. code-block:: python

     def test_scan_uses_redacted_directory_mode(tmp_path: Path) -> None:
         calls: list[tuple[str, ...]] = []

         def runner(args: tuple[str, ...]) -> int:
             calls.append(args)
             return 0

         scan_generated_tree(tmp_path, runner=runner)
         assert calls == [("gitleaks", "dir", "--redact", str(tmp_path.resolve()))]


     def test_scan_rejects_a_secret_result(tmp_path: Path) -> None:
         with pytest.raises(SecretLeakError):
             scan_generated_tree(tmp_path, runner=lambda _args: 1)

  Define both errors in ``safety.py`` so CLI mapping never relies on the built-in ``EnvironmentError``
  alias:

  .. code-block:: python

     Runner = Callable[[tuple[str, ...]], int]


     class SecretLeakError(RuntimeError):
         """Gitleaks found a secret in a generated tree."""


     class ScannerUnavailableError(RuntimeError):
         """The pinned Gitleaks executable cannot be run."""

- [ ] **Step 2: Pin Gitleaks 8.30.1 in Dev Container installation**

  Define the approved pin once at the top of ``.devcontainer/install_beforehand.bash`` using these exact
  assignments so Phase 3's parent-only cross-file contract can extract it without executing the installer:

  .. code-block:: bash

     readonly GITLEAKS_VERSION="8.30.1"
     readonly GITLEAKS_ARCHIVE_SHA256="551f6fc83ea457d62a0d98237cbad105af8d557003051f41f3e7ca7b3f2470eb"

  Add a function that downloads
  ``gitleaks_${GITLEAKS_VERSION}_linux_x64.tar.gz`` to a ``mktemp -d`` directory, verifies
  ``$GITLEAKS_ARCHIVE_SHA256``, extracts only the ``gitleaks`` binary, and installs it to
  ``${HOME}/.local/bin/gitleaks``. It must use ``trap 'rm -rf "$gitleaks_tmp"' EXIT`` with the validated
  ``mktemp`` path and finish with ``gitleaks version``. Do not duplicate a literal version or checksum inside
  the installer function; the Phase 3 workflow contract compares these assignments with its install step.

- [ ] **Step 3: Call the scanner after materialization and before success output**

  ``prepare_export`` scans its generated public worktree after snapshot parity. ``prepare_import`` first
  materializes only the merged shared snapshot into a ``TemporaryDirectory`` and scans that directory;
  it never scans parent-only configuration. On failure, retain any already-created isolated worktree,
  report its path, and do not alter the original worktree or any remote ref.

- [ ] **Step 4: Run focused and full verification**

  Run:

  .. code-block:: bash

     uv run pytest tools/public_sync/tests/test_safety.py -v
     uv run pytest tools/public_sync/tests -v
     uv run ruff format --check tools
     uv run ruff check tools
     uv run pyright tools
     bash -n .devcontainer/install_beforehand.bash
     git diff --check origin/main...HEAD

  Expected: every command exits 0.

- [ ] **Step 5: Commit and show the phase handoff**

  Run:

  .. code-block:: bash

     git add .devcontainer/install_beforehand.bash tools/public_sync
     git commit -m "feat: reject secrets in generated public trees"
     git status --short --branch
     git log --oneline origin/main..HEAD

  Expected: clean worktree; only Phase 2 commits are ahead of its chosen base.
