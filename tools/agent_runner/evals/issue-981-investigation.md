# Issue #981: worktree 準備失敗の有限診断と隔離 Git 実験の記録

この文書は、CLI 起動前の準備境界（`attempt-<n>` ディレクトリ作成と `prepare_worktree`）の失敗について、
有限分類の導入内容と、実モデル・実 API を使わない隔離 Git 実験の実測結果・未再現範囲・限界を残す。
原試行の生 `worktree.stderr.log` は取得不能であり、原原因は未確定のままである。

## 結論

- 原試行の `worktree.stderr.log` が残っていないため、原原因は未確定である（旧記録・終了コード 128・ログ名から推測しない）。
  前 run の Spec レビュー失敗についても同一原因と断定しない。
- `Attempt.preparation_diagnostic` と loop 診断の `AttemptDiagnostic.preparation_diagnostic`（および `cause = "preparation"`）を
  追加した。loop の通常 cleanup で runner 出力ディレクトリ（`worktree.stderr.log` 等）を削除した後も、
  `cycle-<n>/diagnostics/<request_id>.json` に有限分類が残る。
- 共有の安全読み取り（`tools.agent_runner.diagnostics.read_log_tail`）は従来の停止確認・出力範囲内・
  `sensitive_paths`・各要素 `O_NOFOLLOW`・通常ファイル検査・末尾 64 MiB 上限を維持したまま共通化し、
  `prepare_worktree` 失敗時は `worktree.stderr.log` だけを有限分類する。
- 準備由来の失敗ではモデル用の `CAUSE_PATTERNS` を照合しないため、パスに含まれる認証風語句（`authentication`・`HTTP 401 Unauthorized` 等）を
  モデル認証失敗へ誤分類せず、秘密カナリア・パス・生 stderr を診断へ保存しない。

## 新規フィールド・有限分類・旧記録互換

| 項目 | 定義先 | 内容 |
| --- | --- | --- |
| `PreparationDiagnostic` | `tools/agent_runner/models.py` | `stage` と `reason` のみを持つ厳格モデル（`revalidate_instances="always"`） |
| `stage` | `PreparationStage` | `"attempt_directory"` / `"worktree"` |
| `reason` | `PreparationReason` | `"destination_exists"` / `"destination_invalid"` / `"already_registered"` / `"lock_held"` / `"permission_denied"` / `"revision_invalid"` / `"launch_failed"` / `"unknown"` |
| `Attempt.preparation_diagnostic` | `tools/agent_runner/models.py` | 省略可能（既定 `None`）。旧 JSON は `None` として読む |
| `AttemptDiagnostic.preparation_diagnostic` | `.agents/skills/pr-review-fix-loop/scripts/diagnostics.py` | 省略可能（既定 `None`）。旧 JSON は `None` として読む。不正インスタンスは破棄し採否を変えない |
| `Cause` の `"preparation"` | `.agents/skills/pr-review-fix-loop/scripts/diagnostics.py` | `preparation_diagnostic` がある場合の分類。モデル用パターンを照合しない |

- 正常準備後に `adapter.prepare` や CLI が終了コード 128 等で失敗した場合は、`preparation_diagnostic` を付けない。
- `Result.state`、`Attempt.state`、`ReviewerDiagnostic.stage`、fallback、期限、`stop_confirmed`、採否、cleanup 条件は変更しない。

## 隔離 Git 実験（`tools/agent_runner/evals/issue_981_probe.py`）

`git version 2.56.1`、Python 3.14、`tools/devenv` の固定依存を用い、`tools.test_support.repos` の
`create_workspace` / `create_owned_worktree`（`origin/main` detached HEAD + linked worktree）上で、
実 `prepare_worktree`・実 `run_workflow`・監督プロセス（`_supervisor.py`）を通した実測結果は以下のとおり。

| シナリオ | 実行経路 | state | exit_code | stage | reason | 備考 |
| --- | --- | --- | --- | --- | --- | --- |
| `serial_success_control` | `run_workflow`（直列） | `success` | `0` | ― | ― | `preparation_diagnostic = null` |
| `parallel_same_basename` | `run_workflow`（`concurrency=4`） | `success` | `[0, 0, 0, 0]` | ― | ― | Git 2.56.1 では `worktree1` 等へ自動退避し全件成功 |
| `parallel_different_basename` | `prepare_worktree`（4 並列） | `success` | `[0, 0, 0, 0]` | ― | ― | 対照 |
| `stale_registration_missing_dir` | `prepare_worktree` | `response_failed` | `128` | `worktree` | `already_registered` | ディレクトリ削除後の残存登録 |
| `stale_registration_locked` | `prepare_worktree` | `response_failed` | `128` | `worktree` | `already_registered` | lock 付きの残存登録 |
| `lockfile_packed_refs` | `prepare_worktree` | `success` | `0` | ― | ― | `Unable to create '...packed-refs.lock': File exists` を出力しつつ終了 0 |
| `git_worktrees_readonly` | `run_workflow` | `response_failed` | `128` | `worktree` | `permission_denied` | `.git/worktrees` が書込不可 |
| `destination_exists_preflight` | `prepare_worktree` | `launch_failed` | `null` | `worktree` | `destination_exists` | preflight の `WorkspaceError` |
| `attempt_directory_permission_denied` | `run_workflow` | `launch_failed` | `null` | `attempt_directory` | `permission_denied` | 2 回目試行前に出力親ディレクトリを `0o555` 化 |
| `revision_invalid_tree_sha` | `prepare_worktree` | `response_failed` | `128` | `worktree` | `revision_invalid` | commit でない tree SHA 指定 |
| `missing_git_executable` | `prepare_worktree` | `launch_failed` | `null` | `worktree` | `launch_failed` | `PATH` 空による起動失敗 |
| `unknown_hook_with_auth_path_and_canary` | `run_workflow` | `response_failed` | `128` | `worktree` | `unknown` | 非 ASCII・改行・認証風パス・秘密カナリアを含む未知 stderr。カナリア非残存 |
| `cli_exit_128_control` | `run_workflow` | `response_failed` | `128` | ― | ― | 正常準備後の CLI 終了 128 対照（`preparation_diagnostic = null`） |

## 未再現範囲・環境差・限界

- **原 stderr の未取得**: 原試行の生 `worktree.stderr.log` は失われており、原失敗が上記いずれかに該当したか、
  あるいは一時的競合・別原因だったかは確定できない。
- **再現しなかった条件**:
  - `concurrency=4` の同名並列（`parallel_same_basename`）は本実験環境（Git 2.56.1・単一ホスト低負荷）では全件成功し、
    競合失敗は再現しなかった。
  - `.git/packed-refs.lock`・`.git/index.lock`・`.git/config.lock`・`.git/HEAD.lock` の静的配置では、
    `git worktree add --detach` が非ゼロ終了せず、`lock_held` の実 Git 非ゼロ失敗は本実験では再現しなかった
    （`packed-refs.lock` は stderr に lock 警告を出した後に終了 0）。`lock_held` 分類は `Unable to create '...lock': File exists`
    等の既知 Git ロックメッセージへの防御的対応として実装している。
- **対象外**: バッチ `artifact_dir.mkdir`・`resolve_revision`・事前 `snapshot_checkouts` など Attempt 生成前の失敗、
  実モデル / 実 API を使った再実行、他セッション領域や共有リポジトリの登録操作・自動 prune・リトライ。

## 非 ASCII・改行・未知・複数解釈・秘密の扱い

- **非 ASCII・改行を含むパス**: Git は `fatal: '<path>' ...` の引用内にパスをそのまま改行付きで出力する。
  分類器は照合前に平衡した単一・二重引用区間を単一行プレースホルダ（`.lock` 末尾のみ保持）へ畳み込むため、
  パス内の非 ASCII・改行・`fatal: invalid reference:`・`authentication`・`HTTP 401 Unauthorized` 等を診断行として誤分類しない。
  未閉じ引用・語やパス区切り・他引用に直結した引用・行頭引用に加え、一致した準備分類行および既知の付随行（`Preparing worktree (checking out ...)` / `use '...' to override...` / `an editor opened by '...'`）以外の行に引用が残る場合も安全に分離できないとみなし、推測せず `"unknown"` を返す。
  あわせて全準備分類行（`cannot lock ref` の `Unable to create '...lock': File exists` 確認、`Another git process...`・`revision_invalid` の行末固定および引用拒否を含む）で末尾の未知エラー文や余剰引用を許容せず、引用境界の曖昧な複数行が同一分類へ誤一致しないようにしている。
- **未知・複数解釈・長大行の stderr**: いずれの既知パターンにも一致しない場合、または複数の異なる分類に同時一致した場合は推測せず
  `"unknown"` を返す。終了コード 128 や `worktree.stderr.log` というファイル名だけから原因を決めない。
  `permission_denied` は重複する任意長量指定子を使わず線形の前後端照合で行い、他のパターンも単一行照合かつ空白反復を所有量指定子（possessive）に限定して、64 MiB 上限までの長い未知 stderr（空白・タブ反復を含む）でも二次時間のバックトラッキングで停止しない。
- **秘密・停止未確認**: `prepare_worktree` は秘密環境変数を redact してログへ書き、診断読み取りは `read_log_tail` を通すため、
  `stop_confirmed=False`・出力外・symlink・特殊ファイル・`sensitive_paths` のファイルは読まず `"unknown"` とする。
  診断オブジェクトはパスや stderr 本文のフィールドを持たない。

## 再発時の読み方

1. `cycle-<n>/diagnostics/<request_id>.json` の `attempts[]` で `cause` を確認する。
2. `cause == "preparation"` なら `preparation_diagnostic.stage` と `preparation_diagnostic.reason` を読む。
   - `stage: "attempt_directory"` なら出力ディレクトリ（`artifact_dir` 配下）の作成権限・既存パス不整合を確認する。
   - `stage: "worktree"` かつ `reason: "already_registered"` / `"permission_denied"` / `"lock_held"` / `"destination_exists"` / `"revision_invalid"` / `"launch_failed"` なら、
     それぞれ登録残存・権限・ロック・作成先競合・リビジョン・`git` 起動の問題として切り分ける（自動 prune や強制削除は行わない）。
   - `reason: "unknown"` かつ資源が保持されている場合のみ、停止確認後に `worktree.stderr.log` を人手で確認する。
3. `cause != "preparation"` かつ `preparation_diagnostic == null` なら、準備は成功しており CLI 実行または後段の失敗として扱う。
