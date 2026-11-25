# fix-roles-setup-followup: 準備だけの失敗の復旧・回収の候補・ROUND_DIR の所有の記録・後片付けの保持

- 対象の版: PR の head（PR の作成後に記入する）
- 作業の起点（`origin/main`）: `819148555f538b5ca30ec53341f4e00a035041bb`
- [付録](https://github.com/usaturn/agent-workspace/issues/1242#issuecomment-7074184076)の版: `8d5276e81b1ce3dc39eb9bdb317804bd504a8c77`
- 担当する ID: C-18c（C-18、`fix-roles-setup` からの申し送り）、C-28（C-28c の停止確認済みの試行・C-28 の準備段階の停止未確認）、M-2（#1257 の持ち越し）。`ROUND_DIR` の所有は追加の箇所（`fix-roles-setup-followup-1`）。

## 対応表

行番号は Task 4 の後の版 `477ae16bbd05e6752deeb3ec922805695e76c959` を指す。`run_roles.py`・`cleanup_roles.py`・`test_run_roles.py`・`execution.md`・`SKILL.md` は review-fix-planning の [`scripts/run_roles.py`](../../../review-fix-planning/scripts/run_roles.py)・[`scripts/cleanup_roles.py`](../../../review-fix-planning/scripts/cleanup_roles.py)・[`tests/test_run_roles.py`](../../../review-fix-planning/tests/test_run_roles.py)・[`references/execution.md`](../../../review-fix-planning/references/execution.md)・[`SKILL.md`](../../../review-fix-planning/SKILL.md)、`implement_task.py` は issue-to-pr の [`scripts/implement_task.py`](../../scripts/implement_task.py)、`loop.py` は pr-review-fix-loop の [`scripts/loop.py`](../../../pr-review-fix-loop/scripts/loop.py)、`review_identity.py` は pr-review の [`scripts/review_identity.py`](../../../pr-review/scripts/review_identity.py)、`runner.py`・`workspace.py`・`test_runner.py` は `tools/agent_runner/` のファイルを指す。変更後の文書への参照には節名を使う。枝番の括弧内は元の付録の ID。

- **診断と再検証:** `recovery_limit` の拒否は今回の復旧操作の拒否であり、run の終了ではない。`rejection.errors` の `expected`・`actual` を読み、試行と記録を保全して、受け取り・報告の出し直しの条件を評価する。記録を書き換えて例外に当てはめない。表の終了理由の番号は[最終停止の条件](../../../../recoverable-failures.md#最終停止の条件)。
- **復旧と所有:** 復旧は `--recover-from` でだけ行い、helper がガード内で所有・停止・未実施を再検証する。`--owner` に渡す前の `ROUND_DIR` は、作成の記録と再開元の run の 2 つがそろったときだけ使う（`execution.md` の「失敗した run からの復旧（1 回だけ）」の「再開時の所有」）。

| ID | 起きた事実 | 原因 | 確定に要る証拠 | 復旧の主体と手順 | 再検証 | 続けられる条件 | 実際に終了する具体的な理由 | 変更した helper・文書 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| C-18c（C-18） | `run_roles.py:1037-1048`（`_previous_run`）は、`_preparation_failures_only`（`run_roles.py:981-987`）が真で `_launch_evidence`（`run_roles.py:995-1020`）が起動の形跡無しと確かめたとき、`*/attempt-*` があっても `recovery.attempts` を拒否せず既存の `roles.json` の照合に進む。変更前は一律に `actual: preparation_failed_only` で拒否（再現 `repro-before.log`・`repro-c18c.log`） | `git worktree add` が非 0 で終わった実際の準備失敗は `response_failed` で記録される（`runner.py:724-730`、`test_runner.py:965-989`）。試行ありを一律にレビュー実施済みと扱う旧規則には、準備だけの失敗を復旧する経路が無かった | 3 点。(1) 記録: 全試行が `stop_confirmed: true` で `preparation_diagnostic` を持つ（状態は問わない）。(2) ディスク: 試行のディレクトリが記録の `work_dir` の親の部分集合で、中身が準備のファイル（`worktree`・`worktree.stdout.log`・`worktree.stderr.log`・`worktree.stdout.try-<n>.log`・`worktree.stderr.try-<n>.log`）だけ（`_PREPARATION_FILES`、`run_roles.py:992`。退避の命名は `workspace.py:194-195`。記録にあってディスクに無い試行は、ディレクトリの作成に失敗した試行。`runner.py:694-708` は `work_dir` を記録してから作成する）。(3) 既存の所有と予約: 予約がちょうど 1 件、証跡の `owner_id` が `--owner` と一致、証跡の helper の停止確認、`.recovery` が無い、planning のハッシュ一致、証跡の出力先が `--recover-from`（`_recovery_evidence`、`run_roles.py:882-941`） | 司令塔が新しい staging と未使用の出力先で `--recover-from` を使う。helper がガード内で 3 点を確かめ、`.recovery`（`reason: not_launched`）を 1 回だけ置く（`run_roles.py:1099-1184`）。試行を消したり記録を書き換えたりして例外に当てはめない | 復旧した run の通常の検査（予約・起動・receipt）。同じ planning でもう一度 `--recover-from` を実行すると `recovery.record`・`recovery_limit` で拒否（再現 `repro-c18c.log`） | 3 点がすべて成り立ち、helper が元の 1 枠での復旧を認めた場合だけ、新しい出力先で 1 回起動する | 3: 未起動・停止・所有のどれかを確かめられなければ `recovery_limit` で拒否され、復旧できない。別の正規の手段が残らなければ止まる | `run_roles.py:981-1075`、`.agents/recoverable-failures.md:166`、`execution.md` 復旧の節（227・229）・`launch_failed` の行（294）。確認: Task 1 のテスト（`test_run_roles.py:689-722`）、司令塔の再現（下の「行動比較・確認の結果」） |
| C-18c-b（C-18c） | `run_roles.py:1039-1048` が `recovery_limit` で拒否し、`expected: preparation_failed_only`・`actual: launch_evidence`（確かめられないときは `launch_unverified`）を付ける（`run_roles.py:1044-1045`）。担当を起動しない | 記録の上では準備だけの失敗でも、試行のディレクトリに準備のファイル以外のエントリ（`request.json`・`stdout.log`・`stderr.log` など）がある、記録に無い試行のディレクトリがある、またはディレクトリを読めない（`_launch_evidence`、`run_roles.py:995-1020`） | 試行のディレクトリの全エントリと `_PREPARATION_FILES`（`run_roles.py:992`）、記録の `work_dir` の親の集合、ディレクトリの読み取り可否。runner は CLI 起動の直前に `request.json` を書き、CLI の出力を `stdout.log`・`stderr.log` に書く（`runner.py:694-708`） | 司令塔は試行と記録を保全し、記録を書き換えて例外に当てはめず、`--recover-from` を重ねない。既存の成果の受け取りと報告の出し直しの条件を評価する | 受け取りの検査（`execution.md`「担当の結果の受け取りと形式の不備」）、報告の出し直しの条件（`execution.md:239`） | 既存の成果を正規の経路で受け取れるか、報告の出し直しの条件を満たす場合だけ | 4: 新しい起動は 2 回目になり、成果も受理できない | `run_roles.py:995-1020,1039-1048`、`execution.md:227`。確認: Task 1 のテスト（`test_run_roles.py:689-722`） |
| M-2（#1257 の持ち越し） | `run_roles.py:1426-1443`（`_recovery_target`）は、`invalid_result` を `attempt_run_evidence` が成果 2 件を裏付けたときだけ回収の候補に残す。変更前は payload を `{"cleanup": "success", "reason": null}` と仮定して照合した（再現 `repro-m2-after.log`、下の M-2 の表） | `invalid_result` は最終応答を受け取ったが役割の形に合わなかった試行で、受け取った応答の内容（失敗の申告を含みうる）や既定値に成功の根拠を置けない。`response_failed`・`missing_result`（最終応答を失った試行）は今までどおり候補 | 試行の `request.json`（ハッシュ）と binding（`run_id` は今回の batch の値、`request_id` は結果の値、`agent_id` は試行の値、`role: self-review`）で元の依頼を特定し、その実行記録が成果の対とハッシュを裏付ける（`verified_outputs` が空でない。`review_identity.py:1010-1034`）。引数は既存の照合（`run_roles.py:2568-2577`）と同じく `review_dir` はその PR の self-review の保存先、`pr_head=data.source_head`・`reviewed_head=data.revision` | `run_roles.py` が照合できた成果を回収し、`fix-check: self` の修正確認を続ける（Spec の決定 D3。元の run が終了コード 1 になると `pending_self` を実行せず（`SKILL.md:150,153`）、報告の出し直しは self-review だけを起動する（`run_roles.py:2695-2701`）ため）。ループ側（`loop.py:5836-5882` の `_rerun_feedback`）は同じ関数を使うが、出し直し（`reemit`、`loop.py:5875`）に回す。成果を照合できない試行は報告の出し直しの条件で扱う（`execution.md:289`）。`owner_id: null` の既存の run は出し直せない（`run_roles.py:2613-2616`、`execution.md:149`） | 補いの照合と実行記録からの status の回収の検査（`run_roles.py:1529-1531`）、未照合の成果の検査。応答に成功を仮定しない | 成果 2 件を裏付けられたときだけ回収して受け取り・修正確認へ。裏付けられなければ `rejected`（「self-review を照合できる試行が無い（runner: invalid_result）」、`run_roles.py:1508`） | 4: 成果が未保存・照合できず、報告の出し直しの経路も無い（`owner_id: null` の既存の run を含む） | `run_roles.py:1393-1444,1503-1505`。`execution.md`「担当の結果の受け取りと形式の不備」の外部 self-review の行（289）は照合の条件が加わるだけで記述と矛盾しないため変更なし。確認: 司令塔の再現（下の M-2 の表） |
| C-28-1（C-28） | `cleanup_roles.py:297-315` が `stop_confirmed: false` の試行の `RunStamp` を再確認する（`stop_failure`、`cleanup_roles.py:236-244`）。実測 (1a)〜(1d): clean は終了コード 0 で登録を外し、未追跡・ignore されたファイルは 1 で保持、登録されていない実体だけは 1 で保持（`result.jsonl`・`result-after.jsonl`） | `prepare_worktree` の段階で停止未確認になった試行には `sensitive_paths` の印が無いため、再確認の結果と成果の検査で外せるかが決まる | `check_stopped` の `stopped` と `batch.run_id` の一致、`leftover_reason`（`cleanup_roles.py:269-278`）の未追跡・ignore の検査（`git status --ignored`。`rechecked_worktree_failure`、`cleanup_roles.py:247-266`）、登録と実体（`preflight`、`cleanup_roles.py:196-233`） | 司令塔は停止と成果の保全を確かめ、同じ `--run-dir` で再実行する。保持されたものは残存パスを報告し、手で外さない。既存の再確認の経路で足りる（実測は変更前後で同じ） | 外す前に `leftover_reason` で検査する。`roles.json` は書き換えない | 停止・所有・保全が通れば外せる。受け取り済みなら終了コード 1 でも本来の作業を続けてよい（`execution.md:26`） | 後片付けだけが残るならなし。3: 停止を確かめられず、それが継続の前提のとき | `cleanup_roles.py:269-278,309-310`（検査を `leftover_reason` に抽出。挙動は変更なし）、`execution.md:26`。保持の挙動自体は修正不要（実測で確認） |
| C-28-2（C-28） | 変更前は、停止確認済みで ignore されたファイルだけの試行を終了コード 0 で登録を外し、ignore されたファイルも消えた（実測 (2b)、`result.jsonl`）。変更後は `cleanup_roles.py:286-296` が外す前に検査し、理由を `retained` に付けて保持する（終了コード 1。`result-after.jsonl`） | force なしの `git worktree remove` は ignore されたファイルも消す。従来の未追跡・ignore の検査は、停止の再確認で新たに停止確認済みになった試行（`stop_reason is None` のとき）にだけ適用していた | 実測 (2a)〜(2c)（`result.jsonl`・`result-after.jsonl`）。`leftover_reason`（`cleanup_roles.py:269-278`）と `rechecked_worktree_failure`（`cleanup_roles.py:247-266`）の検査。`sensitive_paths` のある試行は今までどおり `remove_attempts` が保持し（`implement_task.py:3215-3217`）、この検査の対象にしない | helper が `retained` に理由を付けて保持し、終了コード 1 を返す。司令塔は残存パスを確かめ、受け取り済みなら本来の作業を続ける（`execution.md:26`）。手で外さない | 成果を保全してから同じ `--run-dir` で再実行する。停止未確認から再確認した試行と同じ関数を使い、新しい検査は足さない | 安全に外せるものだけ外す。受け取り済みなら保持は継続の妨げにならない。担当の実行が作るキャッシュ（`__pycache__` など）だけの worktree も保持されるが、`retained` と終了コード 1 で分かる | 後片付けだけが残るならなし（受け取り済みなら継続可）。3: 成果を保全できず、継続に必要な境界を確保できないとき | `cleanup_roles.py:269-278,286-296`、`execution.md:26` |

## 追加の箇所

位置は同じ Task 4 の後の版 `477ae16bbd05e6752deeb3ec922805695e76c959` を指す。

| ID | 起きた事実 | 原因 | 確定に要る証拠 | 復旧の主体と手順 | 再検証 | 続けられる条件 | 実際に終了する具体的な理由 | 変更した helper・文書 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| fix-roles-setup-followup-1 | `SKILL.md:42-53`（通常入口）が `ROUND_DIR` の作成直後に作成の記録を 1 ファイルとして公開する。`execution.md:212`（「失敗した run からの復旧（1 回だけ）」の「再開時の所有」）が、前の `ROUND_DIR` を `--owner` に渡せる条件を 2 つに絞る | 従来の再開時の所有は会話に残した作成結果・`LOOP_CHAIN` の記録・停止時に報告した完全パス（`execution.md:151`）に頼り、セッションから独立した永続の作成の記録が無かった。拒否の `actual` や証跡の `owner_id` を代わりに使えた | `$REVIEW_DIR/verified/round-dirs/<その ROUND_DIR の名前>.json` があり、その `round_dir` が完全パスと完全一致し、`pr` が同じ（形: `schema: review-fix-planning/round-dir/v1`、`round_dir`・`pr`・`run`・`cycle`・`created_at`）。その記録の `run` が、再開元として独立に特定した run と一致する（ループではロック・`LOOP_CHAIN`・`status --run` で特定した引き継ぐ run の `run_dir`、単独実行では停止の報告に書いた `ROUND_DIR` の完全パス） | 司令塔が通常入口で完全な JSON を同じディレクトリの一時ファイルに書いて `mv -n` で 1 ファイルとして公開する（`SKILL.md:44-51`。ループの run を確かめられたらその `run_dir` とサイクル番号、単独実行は `ROUND_DIR` 自身・`cycle: null`）。再開では 2 条件を照合した前の `ROUND_DIR` を `--owner` に渡す（`execution.md:200,209,212`）。拒否の `actual`、証跡・出力の `owner_id` を作成の記録や再開元の代わりにしない | `verified/` か `round-dirs/` が symlink なら作らずに失敗する。コマンド全体の終了コードが 0 でなければ通常入口を進めず、原因を直してから同じ `ROUND_DIR` でこのブロックだけをやり直す（`SKILL.md:53`） | 作成の記録と再開元の 2 つがそろうときだけ `--owner` を付けて復旧・退避できる。どちらかが欠ける `ROUND_DIR` には `--owner` を付けず、他者の記録と同じく保全する | 3: 記録か再開元が欠ければ所有を証明できない | `SKILL.md:36-53`、`execution.md:200,209,212`。helper のコードは変更なし（手順の変更だけ）。確認: 司令塔の再現（`round-dir-record.log`） |

## 行動比較・確認の結果

司令塔が変更前（`81914855`）と変更後（`477ae16b`）の版で確かめた。再現のスクリプトとログは親の main worktree の `tmp/agents/issue-1354-c28.w36sf1uz/`（commit しない）。以下のパスは同じディレクトリからの相対パス。再現のスクリプト: `test_repro_1354.py`（テストの fake の担当を外から使う。リポジトリに入れない）、`measure_c28.py`。ログ: `repro-c18c.log`、`repro-m2-after.log`、`repro-before.log`、`result.jsonl`（変更前）、`result-after.jsonl`（変更後）、`round-dir-record.log`。

### C-18c（空白・日本語を含む出力先 `空白 と 日本語/前回 の run`）

- 前回の run: post-checkout hook が 128 で終わり `git worktree add` が失敗。試行は `state: response_failed`、`exit_code: 128`、`stop_confirmed: true`、`preparation_diagnostic: {"stage": "worktree", "reason": "unknown"}`。試行のディレクトリの中身は `worktree`・`worktree.stderr.log`・`worktree.stdout.log` だけ。
- 変更前: `--recover-from` は `recovery.attempts`・`recovery_limit` で拒否（`actual: preparation_failed_only`）。
- 変更後: `--recover-from` で 1 回だけ復旧した（`.recovery` の `reason: not_launched`）。新しい出力先で担当が 1 回起動（`request.json`・`stdout.log`・`receipt.json` ができた）。同じ planning でもう一度 `--recover-from` を実行すると `recovery.record`・`recovery_limit`（`A recovery record already exists`）で拒否され、出力先は作られなかった。
- 起動の形跡のある試行（`request.json`・`stdout.log` がある）を記録だけ準備だけの失敗に書き換えた場合は、拒否され（`expected: preparation_failed_only`・`actual: launch_evidence`）、担当は起動しない（Task 1 のテスト `test_recover_from_does_not_relaunch_when_attempts_show_a_launch`。`_launch_evidence` が常に None を返す退行で DID NOT RAISE で失敗することを確かめた）。

### M-2（`_recovery_target`）

| 条件 | 変更前 | 変更後 |
| --- | --- | --- |
| 最終応答を失った（`response_failed`）、成果と成功の実行記録を保存 | `accepted`、`recovered.runner_state: response_failed` | 同じ |
| 作業報告（文字列の payload）で `invalid_result`、成果と成功の実行記録を保存 | `accepted`、`recovered.runner_state: invalid_result` | 同じ（`attempt_run_evidence` が成果 2 件を裏付けた） |
| 作業報告で `invalid_result`、成果も実行記録も無い | 回収の候補になり、補いの検査で `rejected`（「payload に status が無い（…実行記録が 1 件ではない（0 件））」など） | 回収の候補にならず `rejected`（「self-review を照合できる試行が無い（runner: invalid_result）」）。応答に成功を仮定しない |

### C-28（`cleanup_roles.py`。fake の roles.json と一時 Git リポジトリ。パスに空白・日本語）

| 条件 | 変更前 | 変更後 |
| --- | --- | --- |
| (1a) 準備段階の停止未確認（RunStamp で停止を確認）、clean | 0、登録を外した | 0、同じ |
| (1b) 同、未追跡のファイル | 1、保持（`untracked or ignored files remain`） | 1、同じ |
| (1c) 同、ignore されたファイル | 1、保持（同上） | 1、同じ |
| (1d) 同、登録されていない実体だけ | 1、保持（`not a registered linked worktree`） | 1、同じ |
| (2a) 停止確認済み、未追跡のファイル | 1、保持（`git worktree remove refused`） | 1、保持（`untracked or ignored files remain`） |
| (2b) 停止確認済み、ignore されたファイルだけ | **0、登録を外し ignore されたファイルも消えた** | **1、保持（`untracked or ignored files remain`）、ファイルと登録が残る** |
| (2c) 停止確認済み、未追跡 + ignore | 1、保持（`git worktree remove refused`） | 1、保持（`untracked or ignored files remain`） |

### ROUND_DIR の作成の記録（SKILL.md の通常入口のコマンド）

- 空白・日本語を含む `REVIEW_DIR`（`#900-レビュー 先`）と `ROUND_DIR`（`tmp agents/review-fix-planning-pr900.日本語 x`）で、`verified/` が無い状態から終了コード 0 で 1 行の JSON を追記した。単独実行は `run` が `ROUND_DIR` 自身・`cycle: null`、ループは `run` がループの run の `run_dir`・`cycle: 3`。
- `verified/` が symlink のときは終了コード 1 で止まり、リンク先に何も書かなかった。

### 文書の行動比較（`superpowers:writing-skills`。別々のサブエージェントに変更前・変更後の 3 ファイルだけを読ませ、同じ 3 つの状況を聞いた）

| 状況 | 変更前 | 変更後 |
| --- | --- | --- |
| 1. 準備だけで止まった試行（`response_failed` + 準備の診断、準備のファイルだけ、自分の予約、`.recovery` なし） | `--recover-from` を 1 回試すが `recovery_limit` で拒否されると予想し、手段が残らなければ `stopped` | C-18c の例外の 3 条件を満たすと判断し、`--recover-from`（新しい staging・未使用の出力先・同じセッションの `--owner "$ROUND_DIR"`）で 1 回だけ復旧する |
| 2. 同じだが `request.json`・`stdout.log` がある、`recovery_limit` で拒否 | 復旧を重ねず保全し、受け取りを評価、残らなければ `stopped` | `actual: launch_evidence` による拒否と読み、記録を書き換えて例外に当てはめず、`--recover-from` を重ねない。保全して受け取り・出し直しの条件を評価し、残らなければ `stopped` |
| 3. 別のセッションの再開で、手がかりが拒否の `actual` の `ROUND_DIR` だけ | 渡さない（証明できない） | 渡さない。`verified/round-dirs/<ROUND_DIR の名前>.json` の記録と再開元の run の一致の 2 条件を満たさないため。記録の無い `ROUND_DIR` にはほかの根拠があっても付けない |

## 後続の担当への引き継ぎ

- **「PR全体の自己レビュー」節の再開時の所有の規則（`execution.md:151`）:** Issue の許可範囲外のため書き直していない。復旧の節の「再開時の所有」（`execution.md:212`）が優先する。151 行目の根拠は (2) の再開元の run を特定する手段として使い、作成の記録が無い `ROUND_DIR` にはそれらの根拠があっても `--owner` を付けない。行の書き直しは後続で行う。
- **`implement_task.py` の `remove_attempts`（`implement_task.py:3186-3252`）:** 停止確認済みの試行の ignore されたファイルを消しうる（implement の Task の後片付けでも同じ消失が起こりうる）。今回は `cleanup_roles.py` が外す前に検査するだけで、共有 helper の保全の方針は変えていない。共有 helper に要る変更は親 #1242 のコメントに書く。
- **`owner_id: null` の既存の run:** `invalid_result` の成果を照合できない場合に報告の出し直しを使えない（`run_roles.py:2613-2616` は証跡の `owner_id` と `--owner` の一致を求め、`execution.md:149` は `owner_id: null` の記録を復旧・退避に使えないとする）。

## レビュー修正

PR #1381 のレビュー修正（サイクル 1）の採否。

- V-1 Fix: 記録を 1 ファイルずつの公開にした（`verified/round-dirs/<ROUND_DIR の名前>.json`、一時ファイルからの `mv -n` の公開）。
- V-2 Skip: 停止未確認の準備だけの失敗の拒否に `actual` が付かない。持ち越し候補。
- V-3 Skip: `execution.md:151` は Issue の許可範囲外。引き継ぎ済み。