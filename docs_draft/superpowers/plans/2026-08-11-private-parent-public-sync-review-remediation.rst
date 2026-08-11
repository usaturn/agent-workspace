====================================================================
Private Parent / Public Sync Review Remediation Implementation Plan
====================================================================

.. note::

   **For agentic workers:** REQUIRED SUB-SKILL: use
   ``superpowers:subagent-driven-development`` (recommended) or
   ``superpowers:executing-plans`` to apply this plan task-by-task. Use
   ``superpowers:writing-skills`` while changing either ``pr-review`` skill.
   Steps use checkbox (``- [ ]``) syntax for tracking.

**Goal:** 検証できたレビュー指摘だけを設計仕様と4フェーズ計画へ反映し、実装着手前に
同期エンジン、CI、移行・削除ゲートの実行不能箇所を除去する。

**Architecture:** High と実行阻害 Medium を先に P2 の interface 契約へ反映し、P1/P3/P4 は
その契約に依存する箇所だけを修正する。新しい運用機能は追加せず、既存の正本、allowlist、
人間ゲート、4フェーズ構成を維持する。

**Tech Stack:** reStructuredText、Git 2.55、Python 3.14、uv 0.12.2、pytest、GitHub Actions、
Git submodule/worktree、Gitleaks 8.30.1。

グローバル制約
==============

* この計画は設計・実装計画の修正だけを扱い、Phase 1 の実装を開始しない
* remote fetch 以外の外部変更、commit、push、PR、merge、公開を行わない
* ``public/`` submodule、private 親を正本とする判断、4操作の CLI は変更しない
* ``devenv`` は Phase 4 の証拠ゲート通過まで残す
* レビュー提案を一括採用せず、下記の採否と限定範囲を守る

レビュー入力
============

この計画は次の current content を全文再確認した結果を統合する。特に Opus 5 版は更新後の
584行を再読した。

.. list-table::
   :header-rows: 1
   :widths: 50 50

   * - Review
     - SHA-256
   * - ``2026-08-11-plans-review-deepseek-flash.rst``
     - ``9f7c10e2627e481c02fd30fcc09440ed6081848f22a09ac72d58ab851d116ec9``
   * - ``2026-08-11-private-parent-public-sync-review-grok-4.5.rst``
     - ``fbbd8b8de57a90e1efabd2140c67667ce1d7f2ae72ab8335a15f6f15dec884b3``
   * - ``2026-08-11-private-parent-public-sync-review-opus5.rst``
     - ``34f0f59794d49c5b545e4e8bd327c06a260cbdc09e3b7b6a05a65dcd02d0f7cc``

採否
====

.. list-table::
   :header-rows: 1
   :widths: 12 18 70

   * - ID
     - 判定
     - 対応範囲
   * - H1
     - 採用
     - worktree snapshot を Git index 列挙へ変更し、ignored 成果物を除外する
   * - H2
     - 採用
     - ``merge-file`` の 1〜127 を content conflict とし、2競合の回帰試験を追加する
   * - H3
     - 採用
     - mutating CLI の単一 JSON、固定キー、stdout/stderr、exit code を定義する
   * - M1
     - 一部採用
     - ``.superpowers`` を親専有にし、親の全追跡 path を分類する。``scripts`` 全体は親専有にせず、
       ``scripts/ci/verify.sh`` 以外の新規 path は意図どおり未分類で停止させる
   * - M2〜M6
     - 採用
     - 契約テスト、証拠手順、skill 依存、backup ignore、共有本文漏えいを局所修正する
   * - L1〜L5、L7
     - 採用
     - metadata、安全な既定値、file-root、Git runner、mode、cwd を既存タスクへ折り込む
   * - L6
     - 対応なし
     - ``Snapshot`` を hash key に使う consumer がなく、``digest()`` が同一性契約であるため
       hash API を追加・変更しない
   * - L8
     - 対応なし
     - SPEC は commit ``a08bab3`` で既に追跡済み。詳細 plan は意図どおり draft のままにする
   * - L9
     - 方針明記のみ
     - private 親は個人開発環境の正本なので、既に private ``devenv`` で追跡している
       ``.claude/settings.local.json`` をそのまま追跡する

追加レビューの採否
------------------

Grok の H1〜H3、M1〜M6、L1〜L6、I1 は既存 Task 1〜6 と重複する。Grok L7 は Opus L8、
Grok L8 は Opus L9 と同じ判断を適用する。DeepSeek P2-1 は H3 と重複する。以下は新しい作業、
部分採用、または重複の扱いを明示する必要がある項目だけを列挙する。

.. list-table::
   :header-rows: 1
   :widths: 18 16 18 48

   * - Source
     - ID
     - 判定
     - 対応範囲
   * - DeepSeek
     - Spec-1
     - 採用
     - Gitleaks は Dev Container lock ではなく、installer の version/checksum で固定すると訂正する
   * - DeepSeek
     - P1-1
     - 採用
     - ``cp -a`` 前に destination の symlink・既存 path を拒否する
   * - DeepSeek
     - P2-1
     - H3へ統合
     - mutating CLI の JSON key contract test で解消する
   * - DeepSeek
     - P2-2
     - 採用
     - temp fixture に parent bare remote と ``origin/main`` を明記する
   * - DeepSeek
     - P3-1
     - 採用
     - ``unborn_public`` と ``fake_scanner`` fixture を具体化する
   * - DeepSeek
     - P3-2
     - 方針明記のみ
     - community files は初回生成せず、将来 public 側だけで追加する
   * - DeepSeek
     - P4-1
     - 一部採用
     - 実remoteを人工的に進める smoke は行わず、temp-repository integration tests、
       Phase 3 export CI、real ``status`` を証拠として対応付ける
   * - DeepSeek
     - P4-2
     - 前提明記のみ
     - private remote の認証・network を復元試験の開始条件へ加える
   * - Grok
     - L9
     - 採用
     - worktree は自動削除せず、成功後と調査後の owner-repository 別 cleanup command を表示する
   * - Grok
     - I2
     - 新規修正なし
     - 本 remediation を先に適用し、その差分を再レビューしてから Phase 1 へ進む

Task 1: P2 の Git index snapshot と所有権契約を修正する
==========================================================

**Files:**

* Modify: ``docs_draft/superpowers/plans/2026-08-11-public-sync-engine.rst``
* Modify: ``docs_draft/superpowers/specs/2026-08-11-private-parent-public-sync-design.rst``

**Interfaces:**

* Produces: ``run_git_result``、index-based ``snapshot_worktree``、
  ``unclassified_parent_paths`` の実装契約
* Resolves: H1、M1、L2、L4、L5、DeepSeek P2-2

- [ ] **Step 1: Replace the Git runner interface contract**

  P2 Task 2 の Produces に次を追加する。

  .. code-block:: python

     def run_git_result(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
         return subprocess.run(
             ["git", *args],
             cwd=repo,
             check=False,
             capture_output=True,
             text=True,
         )

  ``run_git`` はこれを呼び、非0なら ``RepositoryError`` を送出する。
  ``git symbolic-ref -q HEAD``、unborn HEAD、``git config --get`` のように非0が正常分岐となる処理だけ
  ``run_git_result`` を直接使う。Task 2 のテストに detached=returncode 1 と実エラー=returncode 128 の
  区別を追加する。

- [ ] **Step 2: Give the integration fixture a real parent origin/main**

  P2 Task 2 の ``RepoPair`` に ``parent_remote: Path`` を追加する。fixture は public 側の初期 commit と
  parent gitlink commit を作った後、次の順で parent bare remote を作る。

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

  以後の import/export integration tests は local parent bare remote だけを使う。fixture 作成中に
  GitHub remote を fetch しない。

- [ ] **Step 3: Replace filesystem enumeration with index enumeration**

  P2 Task 3 の signature を次に固定する。

  Exact signature は
  ``snapshot_worktree(repo: Path, shared_roots: tuple[PurePosixPath, ...]) -> Snapshot`` とする。

  列挙は ``git ls-files -s -z --cached --`` と shared root 引数で行い、各 record の
  ``mode oid stage\tpath`` を NUL 区切りで parse する。stage は ``0``、mode は ``100644`` または
  ``100755`` のみ許可する。列挙された各 path は ``lstat`` で regular file か確認し、bytes は
  worktree から読む。symlink mode ``120000``、gitlink mode ``160000``、欠落 file は
  ``UnsafeEntryError`` とする。ignored/untracked path は snapshot entry にしない。

- [ ] **Step 4: Add the ignored-artifact and file-root tests**

  P2 Task 3 Step 1 に次の契約を追加する。

  .. code-block:: python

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

  同じ file-root が snapshot から消えた場合、materialize が destination のその exact file だけを
  削除するケースも追加する。

- [ ] **Step 5: Make materialized mode derivation explicit**

  P2 Task 3 Step 3 を次の exact rule に置換する。

  .. code-block:: python

     permissions = 0o755 if blob.mode == 0o100755 else 0o644
     destination_path.chmod(permissions)

  ``blob.mode`` が2つの許可値以外なら materialize 前に ``UnsafeEntryError`` とする。

- [ ] **Step 6: Add parent-side unclassified path detection**

  manifest の ``parent`` に ``.superpowers`` を追加する。``scripts`` root は追加せず、共有 entry は
  ``scripts/ci/verify.sh`` のまま維持する。

  ``state.py`` に次の interface を定義し、``classify_state`` の remote 状態判定前に呼ぶ契約を加える。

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

  ``git ls-files -z --cached`` の全 path を ``RepositorySide.PARENT`` で分類し、``None`` の path を
  sort 済み tuple で返す。空でなければ ``SyncState.UNSAFE`` と exact path list を reason に含める。
  テストでは ``.superpowers/config`` が親専有、``scripts/ci/verify.sh`` が共有、
  ``scripts/release-private.sh`` が未分類で unsafe になることを固定する。

- [ ] **Step 7: Align the SPEC ownership and snapshot wording**

  SPEC の snapshot を「共有 root の filesystem 全走査」ではなく「Git index に追跡された regular file
  の worktree 内容」と書き換える。未分類 path 節に、親 index と ``P0..P1`` の public 差分の両方を
  検査することを明記する。

Task 2: P2 の merge と CLI 出力契約を修正する
================================================

**Files:**

* Modify: ``docs_draft/superpowers/plans/2026-08-11-public-sync-engine.rst``
* Modify: ``docs_draft/superpowers/plans/2026-08-11-public-bootstrap-and-ci.rst``

**Interfaces:**

* Produces: correct ``git merge-file`` mapping and a stable JSON contract for all four operations
* Resolves: H2、H3、P3 bootstrap/output inconsistency、Grok L9

- [ ] **Step 1: Correct the merge-file return-code contract**

  P2 Task 4 Step 3 を次に置換する。

  * returncode ``0``: marker のない merged bytes を採用
  * returncode ``1``〜``127``: conflict count。output は破棄し reason ``content`` を記録
  * returncode ``128``〜``255`` または signal による負値: ``RepositoryError``

  2箇所競合する test file を追加し、runner の returncode が ``2`` でも
  ``MergeConflict(PurePosixPath("README.rst"), "content")`` になることを assert する。

- [ ] **Step 2: Define one mutating-command JSON schema**

  P2 Task 7 の CLI contract を次の単一 JSON object に固定する。stdout は JSON と末尾 newline だけ、
  人向け補足は stderr に出す。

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

  ``import`` と ``export`` は7 key をすべて非 null で返す。``ack`` は ``worktree`` に親 path、
  ``branch`` に現在 branch または null、``base_oid=P0``、``target_oid=P1`` を返す。
  bootstrap は ``worktree`` に destination、``branch=main``、``base_oid=null``、
  ``target_oid=parent HEAD`` を返す。bootstrap 固有の ``destination`` key は作らない。

- [ ] **Step 3: Fix mutating-command exit codes and next actions**

  準備成功は常に exit ``0``。safe な別操作要求は ``2``、merge/secret/unsafe は ``3``、
  manifest/Git/scanner 前提違反は ``4`` と明記する。``AckRequired`` は exit ``2`` で
  ``ack`` を next action にする。ack 成功時は「gitlink を commit してから status/export を再実行」
  と返す。

- [ ] **Step 4: Add CLI contract tests before P3 parsing**

  P2 ``test_cli.py`` に stdout を ``json.loads`` し exact key set を比較する parameterized test を追加する。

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
         report = json.loads(captured.out)
         assert set(report) == EXPECTED_OPERATION_KEYS
         assert report["command"] == command
         assert exit_code is ExitCode.OK

  P3 の CI JSON parser はこの ``worktree`` key をそのまま利用し、bootstrap tests も同じ key set を
  assert する。

- [ ] **Step 5: Add explicit owner-repository cleanup guidance**

  worktree は成功・失敗時とも自動削除しない。``next_action`` または expected-error stderr に、review、
  commit、push、調査が終わった後だけ実行する command を absolute path 付きで出す。

  .. code-block:: text

     import: git worktree remove /absolute/path/to/public-import-worktree
     export: git -C public worktree remove /absolute/path/to/public-export-worktree

  bootstrap destination は独立 clone なので同期 CLI の cleanup 対象にしない。``ack`` は新規 worktree を
  作らない。deterministic path が既に存在する場合は再利用・削除せず、owner repository と上記
  cleanup command を含む ``RepositoryError`` で停止する。test は失敗後に worktree が残ることと、
  stderr の command が正しい owner repository を使うことを固定する。

Task 3: P1 の private 環境移行と public-safe metadata を補強する
==================================================================

**Files:**

* Modify: ``docs_draft/superpowers/plans/2026-08-11-devenv-root-migration.rst``
* Modify: ``docs_draft/superpowers/plans/2026-08-11-public-bootstrap-and-ci.rst``

**Interfaces:**

* Produces: legacy-submodule-free ``pr-review`` contract、portable backup ignore、PEP 639 metadata
* Resolves: M4、M5、M6、L1、L9、DeepSeek P1-1

- [ ] **Step 1: Guard every copy destination against symlink traversal**

  P1 Task 2 Step 3 の ``cp -a`` 群の直前に次を置く。dangling symlink は ``-e`` だけでは検出できないため
  ``-L`` も別に検査する。

  .. code-block:: bash

     for entry in .agents .claude .codex .devcontainer .mcp.json CLAUDE.md opencode.json; do
       test ! -L "$entry"
       test ! -e "$entry"
     done

  いずれかが失敗したら copy を一件も実行せず、正しい
  ``/workspaces/maatlog/.worktrees/devenv-root-migration`` であることを確認する。既存 path を
  remove、dereference、上書きする fallback は追加しない。

- [ ] **Step 2: Make the backup directory portable**

  P1 Task 2 の ``.gitignore`` edit に anchored rule ``/.restructure-backup/`` を追加し、次を contract test
  に加える。

  .. code-block:: python

     def test_restructure_backup_is_ignored_by_tracked_rules() -> None:
         completed = subprocess.run(
             ["git", "check-ignore", "-q", ".restructure-backup/probe.bundle"],
             cwd=ROOT,
             check=False,
         )
         assert completed.returncode == 0
         assert "/.restructure-backup/" in (ROOT / ".gitignore").read_text()

- [ ] **Step 3: Replace the pr-review devenv resolver**

  P1 Task 3 の Files に両 ``pr-review/SKILL.md`` と contract test を追加する。実装時は
  ``superpowers:writing-skills`` を使用する。

  resolver は PR URL から GitHub ``owner/repository`` を抽出し、現在 repository の exact origin と
  一致すれば current toplevel、``usaturn/maatlog`` なら登録済み ``public`` submodule を選ぶ。
  それ以外は path を推測せず停止する。``$TOPLEVEL/devenv`` と
  ``submodule status -- devenv`` は削除する。public を選ぶ場合は次をすべて検証する。

  .. code-block:: bash

     test "$(git config -f "$TOPLEVEL/.gitmodules" --get submodule.public.url)" = \
       "https://github.com/usaturn/maatlog.git"
     git -C "$TOPLEVEL" submodule status -- public
     test "$(git -C "$TOPLEVEL/public" remote get-url origin)" = \
       "https://github.com/usaturn/maatlog.git"

  両 skill の contract test は parent PR=current root、public PR = ``public/`` 、unknown repository=停止の
  3ケースを固定し、旧2文字列が存在しないことを assert する。

- [ ] **Step 4: Add public license metadata and remove private Ruff wording**

  P1 Task 4 で ``pyproject.toml`` の ``[project]`` に次を追加する。

  .. code-block:: toml

     license = "MIT"
     license-files = ["LICENSE"]

  ``[tool.ruff].extend-exclude`` から ``"devenv"`` と private submodule comment を削除する。
  lint 対象はコマンド引数で ``src tests tools`` に限定済みなので、移行期間中も除外規則は不要である。

  distribution test は wheel の ``METADATA`` を読み、``License-Expression: MIT`` と
  ``License-File: LICENSE`` を assert する。

- [ ] **Step 5: Expand the public-safe content scan without scanning private roots**

  P3 Task 1 の leak test は shared ``tests/acceptance/test_distribution.py`` ではなく親専有の
  ``tools/public_sync/tests/test_shared_quality_entrypoint.py`` に置く。manifest の shared root を
  ``git ls-files -z --`` に渡し、追跡 regular file の UTF-8 decode 成功分だけを検査する。
  禁止文字列は次に限定する。

  .. code-block:: python

     FORBIDDEN_SHARED_TEXT = (
         "maatlog-devenv",
         "./devenv/",
         "/workspaces/maatlog/devenv/",
         "private Git submodule",
         "私有 Git サブモジュール",
         '"devenv",  # private サブモジュール',
     )

  binary asset は allowlist と Gitleaks の既存 gate に任せる。parent-only root はこの content scan に
  入れない。shared acceptance module は ``sync`` または ``tools.public_sync`` を import せず、public
  単独 checkout の full verifier で実行可能に保つ。

- [ ] **Step 6: Record the settings.local and nested gitignore decisions**

  P1 の global constraints に次を追記する。

  * ``.claude/settings.local.json`` は個人 private 設定として意図的に追跡する
  * ``devenv/.gitignore`` 自体はコピーせず、root の既存 ``__pycache__/`` 規則で copy 対象内の
    ignored Python cache を除外する

Task 4: P3 の repository/CI 契約を修正する
===========================================

**Files:**

* Modify: ``docs_draft/superpowers/plans/2026-08-11-public-bootstrap-and-ci.rst``

**Interfaces:**

* Produces: gitlink-based detached checkout test、clean bootstrap fixture、least-privilege public CI、
  job-aware parent CI、cwd-independent verifier、cross-file Gitleaks pin contract
* Resolves: M2、L3、L7、DeepSeek P3-1/P3-2

- [ ] **Step 1: Define the bootstrap fixtures used by P3 tests**

  P3 Task 2 の test file に次の fixtures を定義する。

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

  fixture manifest の ``public_remote`` は同じ local bare remote URI とする。``unborn_public`` は commit を
  作らず、HEAD は symbolic ``refs/heads/main``、``git rev-list --all`` は空であることを fixture test で
  固定する。bootstrap 成功 test は preflight 前に public-owned file を作らず、empty porcelain を assert
  する。public-owned file の非上書きは P2 ``test_materialize_replaces_only_shared_roots`` で固定し、
  bootstrap の clean-destination preflight を緩和しない。

- [ ] **Step 2: Compare the public checkout to the parent gitlink**

  P3 Task 4 の test を ``origin/main`` 比較から次へ置換する。

  .. code-block:: python

     def test_public_checkout_is_detached_at_parent_gitlink() -> None:
         fields = git(ROOT, "ls-tree", "HEAD", "public").split()
         assert fields[:2] == ["160000", "commit"]
         assert git(ROOT / "public", "rev-parse", "HEAD") == fields[2]
         assert git(ROOT / "public", "branch", "--show-current") == ""

  ``origin/main`` との比較は ``status`` tests だけに残す。

- [ ] **Step 3: Anchor the shared verifier to its repository root**

  ``scripts/ci/verify.sh`` の ``set -euo pipefail`` 直後へ次を追加する。

  .. code-block:: bash

     repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
     cd "$repo_root"

  shared entrypoint test は別 directory から absolute script path を使って ``full`` profile を実行し、
  parent では ``tools`` が quality target に含まれることを fake ``uv`` runner で assert する。

- [ ] **Step 4: Add explicit public workflow permissions**

  public workflow の ``on`` と ``jobs`` の間に次を追加し、workflow contract で exact value を固定する。

  .. code-block:: yaml

     permissions:
       contents: read

- [ ] **Step 5: Record the intentionally absent public community files**

  P3 Task 3 に、初回 public commit で生成する public-owned files は ``.github/workflows/ci.yml`` と
  ``.gitignore`` だけであると明記する。次は将来必要になった時に public repository 側だけで追加し、
  bootstrap では空 file を作らない。

  .. code-block:: python

     OPTIONAL_PUBLIC_FILES = (
         ".gitattributes",
         "CODE_OF_CONDUCT.md",
         "CONTRIBUTING.md",
         "SECURITY.md",
     )


     def test_bootstrap_does_not_invent_optional_public_files(unborn_public: Path) -> None:
         for relative in OPTIONAL_PUBLIC_FILES:
             assert not (unborn_public / relative).exists()

- [ ] **Step 6: Initialize public in every quality matrix run and compare Gitleaks pins**

  P3 Task 5 の ``quality`` job に checkout 後、verifier 前の
  ``git submodule update --init public`` step を追加する。job-aware contract helper で ``quality`` block
  だけを抽出し、全 matrix expansion に共通するこの順序と ``devenv`` 非初期化を assert する。

  同じ親専有 ``test_parent_workflow_contract.py`` で installer の exact assignments
  ``GITLEAKS_VERSION`` / ``GITLEAKS_ARCHIVE_SHA256`` と ``public-candidate`` の named install step の
  exact environment values を抽出する。両 pair が相互に一致し、さらに approved pair
  ``8.30.1`` / ``551f6fc83ea457d62a0d98237cbad105af8d557003051f41f3e7ca7b3f2470eb`` と一致することを
  assert する。public checkout から親専有 test/tool を import しない。

Task 5: P4 の証拠作成順序と削除ゲートを修正する
==================================================

**Files:**

* Modify: ``docs_draft/superpowers/plans/2026-08-11-devenv-retirement.rst``

**Interfaces:**

* Produces: 実行可能な evidence/approval two-commit handshake と legacy operational reference gate
* Resolves: M3、M4 の retirement 側再検査、DeepSeek P4-1/P4-2

- [ ] **Step 1: Create the retirement worktree before the measured evidence file**

  P4 Task 1 Step 5 の順序を次に固定する。

  1. ``origin/main`` から ``.worktrees/retire-legacy-devenv`` を作る
  2. evidence directory を作る
  3. Steps 1〜4 で実測した内容を RST へ書く
  4. ``test -s`` と docutils parse を実行する
  5. add、diff check、commit の順に行う

  evidence RST は次の heading を必須とし、各節へ実際の timestamp、source commit の40桁 OID、command、
  exit code、output をそのまま記録する。まだ存在しない evidence commit 自身の OID や reviewer approval
  は書かない。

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

  検証 command は ``uv run python -m docutils --halt=2`` を使う。

  measured evidence を first commit にした後、その exact OID を reviewer へ提示して停止する。承認後だけ
  別 ``devenv-retirement-approval.rst`` を作り、evidence OID、reviewer identity、``APPROVED`` decision、
  UTC timestamp、durable approval artifact を記録して second commit にする。approval record は自身の
  future OID を記録しない。

  deletion 前に approval の recorded OID が ``HEAD^`` と一致すること、evidence OID が approval commit の
  ancestor であること、両 commit 間で evidence blob が不変であること、全 approval field と clean status
  を検証する。どれかが失敗すれば Task 2 を開始しない。

- [ ] **Step 2: Add exact legacy-reference gates before deletion**

  P4 Task 1 に次を追加し、いずれかが見つかれば evidence worktree を作る前に停止する。

  .. code-block:: bash

     ! rg -n -F '$TOPLEVEL/devenv' .agents .claude .codex .devcontainer \
       .mcp.json CLAUDE.md opencode.json
     ! rg -n -F 'submodule status -- devenv' .agents .claude .codex .devcontainer \
       .mcp.json CLAUDE.md opencode.json
     ! rg -n -F '/workspaces/maatlog/devenv/' .agents .claude .codex .devcontainer \
       .mcp.json CLAUDE.md opencode.json

  ``.devcontainer/README.md`` の「旧 ``devenv`` を使わない」という説明文は許可し、単語全体の禁止には
  拡張しない。

- [ ] **Step 3: Map every synchronization operation to non-devenv evidence**

  P4 Task 1 Step 2 の各 normal session で、既存の全 suite に加えて次を focused evidence として記録する。

  .. code-block:: bash

     uv run pytest \
       tools/public_sync/tests/test_import.py \
       tools/public_sync/tests/test_export.py \
       tools/public_sync/tests/test_ack.py -v
     uv run python -m tools.public_sync status --ci

  import/export/ack tests は local bare remotes のみを使い、実 public remote を進めない。real checkout の
  export 証拠には、Phase 3 の同じ親 OIDで成功した ``public-candidate`` job の run URL と結果を evidence
  RSTへ記録する。これにより import/ack 用の人工的な実remote変更を追加しない。focused tests、real
  status、Phase 3 export job のいずれかが欠ければ retirement gate は通さない。

- [ ] **Step 4: Make private-remote authentication a restore precondition**

  P4 Task 1 Step 4 の disposable restore より前に次を実行する。

  .. code-block:: bash

     restore="$(mktemp -d /tmp/maatlog-devenv-restore.XXXXXX)"
     git ls-remote https://github.com/usaturn/maatlog-devenv.git refs/heads/main \
       >"$restore/maatlog-devenv-ls-remote.txt"
     test -s "$restore/maatlog-devenv-ls-remote.txt"

  認証またはnetwork failureなら削除不可として停止する。credential 自体は evidence に書かず、command、
  exit code、取得した remote OIDだけを記録する。offline restore を新規実装するために bundle URLへ
  ``.gitmodules`` を書き換える処理は追加しない。

- [ ] **Step 5: Let git rm remove the legacy module section exactly once**

  P4 Task 2 は ``git submodule deinit -- devenv`` の後に ``git rm devenv`` を一度だけ実行する。
  post-``git rm`` の ``git config -f .gitmodules --remove-section submodule.devenv`` は削除し、代わりに
  ``git config --get-regexp '^submodule\.devenv\.'`` が非0であることを assert する。absence contract と
  staged diff は gitlink と registration の両方が消え、``public`` section が残ることを検証する。

Task 6: SPEC と4計画の最終整合を検証する
=========================================

**Files:**

* Modify: ``docs_draft/superpowers/specs/2026-08-11-private-parent-public-sync-design.rst``
* Modify: ``docs_draft/superpowers/plans/2026-08-11-private-parent-public-sync-roadmap.rst``
* Verify: P1、P2、P3、P4 の全 plan

**Interfaces:**

* Produces: reviewer findings と実装計画の追跡可能な終端状態

- [ ] **Step 1: Align quality-gate responsibility without moving it into operations**

  SPEC の import/export 手順を、operation が worktree を生成して Gitleaks を通し、その後に人または
  CI が生成 worktree で品質検査を実行する表現へ修正する。``prepare_import`` と ``prepare_export``
  自体に ``verify.sh full`` 実行責務は追加しない。CLI ``next_action`` と P3 parent CI がこの責務を
  持つことを明記する。

- [ ] **Step 2: Align phase-base and ack wording**

  P2 global constraint を「Phase 1 が merge 済みの ``origin/main``」へ統一する。SPEC の ack 節には、
  成功後は staged gitlink を topic branch で commit するまで status/export が dirty preflight で停止する
  ことを追記する。

- [ ] **Step 3: Name the actual Gitleaks pinning mechanism**

  SPEC の「Dev Container の lock 情報で固定」を、次の実装境界へ置換する。

  * ``.devcontainer/install_beforehand.bash`` に exact named assignments として version ``8.30.1`` と
    archive SHA-256 ``551f6fc83ea457d62a0d98237cbad105af8d557003051f41f3e7ca7b3f2470eb`` を固定する
  * parent-only workflow contract test は installer と named parent CI install step から両値を抽出し、
    相互一致と approved pair への一致を検証する
  * ``devcontainer-lock.json`` に Gitleaks feature があるとは記述しない
  * upgrade は version、checksum、両 contract test を同一 change で明示更新する

- [ ] **Step 4: Run document and placeholder verification**

  Run:

  .. code-block:: bash

     plans=(docs_draft/superpowers/plans/*.rst)
     for file in docs_draft/superpowers/specs/2026-08-11-private-parent-public-sync-design.rst \
       "${plans[@]}"; do
       uv run python -m docutils --halt=2 "$file" >/dev/null
     done
     git diff --check

  Expected: all RST documents parse and diff check exits 0.

- [ ] **Step 5: Verify every accepted finding has one owning task**

  Run:

  .. code-block:: bash

     rg -n 'parent bare|git ls-files -s -z|returncode.*127|EXPECTED_OPERATION_KEYS|\.superpowers' \
       docs_draft/superpowers/plans/2026-08-11-public-sync-engine.rst
     rg -n 'test ! -L|restructure-backup|license-files|settings.local.json|pr-review' \
       docs_draft/superpowers/plans/2026-08-11-devenv-root-migration.rst
     rg -n 'unborn_public|fake_scanner|parent gitlink|permissions:|BASH_SOURCE|FORBIDDEN_SHARED_TEXT|quality.count|test_gitleaks_installer' \
       docs_draft/superpowers/plans/2026-08-11-public-bootstrap-and-ci.rst
     rg -n 'test_import.py|public-candidate|ls-remote.*maatlog-devenv|approval-record|Evidence commit|git rm' \
       docs_draft/superpowers/plans/2026-08-11-devenv-retirement.rst
     rg -n 'install_beforehand.bash.*8.30.1|checksum' \
       docs_draft/superpowers/specs/2026-08-11-private-parent-public-sync-design.rst

  Expected: every command prints the corrected owning section. Review the diff against the review document;
  no new command, repository, daemon, auto-push, or state file is introduced.
