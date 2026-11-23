# Issue #995: 実装 Task の失敗診断が cleanup 後に残らなかった件の調査

この文書は、#994 の実装 Task が agy で `response_failed` になった失敗について、保存済みの
記録から言えることと、不足している証拠、診断が記録に残らなかった経路、次回の切り分け手順を残す。
元試行の stdout/stderr・`task.json`・runner の出力先は cleanup で削除済みであり、拒否の起点は
未特定である。今回の修正は診断を記録へ残すだけで、元の失敗の原因を特定するものではない。

## 結論

- #994 の元失敗は、agy が終了 0・停止確認済みで終わったのに runner が `response_failed` と
  判定した失敗である。拒否の起点（正常応答の誤拒否・形式不正・モデル不一致など）は、保存済みの
  記録からは区別できず、未特定のままである。
- 区別できなかった理由は、`implement_task.py` の `summarize` が `Attempt.collection_diagnostic` と
  `reported_state` を要約へ写さず、cleanup が要約だけを `TASK_RECORD` へ保存して `RUN_DIR`
  （生ログと `task.json`）を消したことにある。#984・#990 で追加した診断が、この保存経路では
  残らなかった。
- 今回の修正（commit `be63b10`）で、`summarize` の `attempts[]` の各要素に `reported_state` と
  `collection_diagnostic` が加わる。次回以降の同種の失敗では、cleanup 後の `TASK_RECORD` から
  診断を読める。
- 本変更は記録の項目追加だけで、`verdict`・取り込みの採否・担当・fallback・期限・停止規則・
  cleanup の保持条件は変えない。

## 元試行の観測（保存済みの記録から言えること）

記録元（ローカル。PR には含めない）: `/workspaces/agent-workspace/tmp/agents/issue-994-implement.o4s5jroo/task-1-attempt-3.record.json`、
および #994 の停止コメント https://github.com/usaturn/agent-workspace/issues/994#issuecomment-6878039295。
発生時の run は Pi（gpt-6.1-sol）の `issue-to-pr`（2026-11-14）で、停止の分類は予期しない失敗、
PR の作成・修正ループ・マージは未実施だった。

- Task: 「Task 1 再レビュー残件のモデル保存名の照合を修正」、revision =
  `e176bb1b886701a2271c52601248957a4cd11ea0`。
- 要約: verdict = failed、reasons = `["runner: response_failed"]`。assignment の agents =
  `agy_gemini4-hydrogen_high`、fallback は空。requested / actual の agent はどちらも
  `agy_gemini4-hydrogen_high`。
- identity: model = `gemini-4-hydrogen-high`、session_id =
  `3b5fb2fd-d822-4211-8fc1-67053a15f542`、cli_version = null。
- 試行: state = response_failed、exit_code = 0、stop_confirmed = true。試行の所要は
  461.34 秒、batch 全体は 462.83 秒。
- 結果: work_dir = null、commit = null、changed_files は空、result = null（有効な `TaskResult`
  が無い）、outside_changes は空、accept = null。
- cleanup: `removed_worktrees` に試行の worktree が 1 件、retained は空で、`RUN_DIR` は削除された。
  `implement_task.py run` の終了は 1、cleanup の終了は 0。
- 記録の `attempts[]` には `reported_state` と `collection_diagnostic` の項目が無い。当時の
  `summarize` が落としていたためで、これらが null だったのか、値があって落ちたのかは
  記録から区別できない。

## 不足している証拠

| 知りたいこと | 必要な証拠 | 現状 |
| --- | --- | --- |
| collector が最初に拒否した検査（`reason`） | 元試行の `collection_diagnostic` | 未特定。`summarize` が落とし、`task.json` も削除済み |
| 生出力の result が宣言した status（`terminal`） | 同上 | 未特定。同上 |
| `state` が置き換わる前の観測値 | 元試行の `reported_state` | 未特定。同上 |
| 拒否の起点が、正常応答の誤拒否・形式不正・モデル不一致のどれか | 元 stdout の stream と `reason` | 未特定。元 stdout/stderr は削除済み |
| 失敗試行の worktree に commit があったか | 試行の worktree の HEAD と `revision` の比較 | 未確認。worktree は削除済みで、commit = null は `TaskResult` が無いことの表れにすぎない |
| 要求 model と観測 model の一致、認証・承認の有無 | 元 request と init イベント | 未検証。identity の model は観測値だが、要求値との照合結果は残っていない |

元の失敗の原因は、上の証拠が無いため特定できない。観測できたのは、子が終了 0・停止確認済みで
終わり、runner が `response_failed` と判定し、有効な `TaskResult` が無かったことまでである。

## 診断が記録に残らなかった経路と今回の修正

1. runner の `Attempt` は、有限型の `collection_diagnostic`（`reason`・`terminal`）と、`state`
   が置き換わる前の観測値 `reported_state` を持つ（#984・#990）。
2. `implement_task.py run` は `summarize` の結果を `task.json` とともに `RUN_DIR` へ書く。
   `summarize` は試行ごとに `agent_id`・`state`・`elapsed_seconds`・`stop_confirmed`・
   `exit_code` などだけを写し、診断と `reported_state` を写していなかった。
3. cleanup は `summarize` の結果だけを `TASK_RECORD`（`<RUN_DIR 名>.record.json`）へ保存し、
   `RUN_DIR`（生ログと `task.json`）を消す。診断は `RUN_DIR` の中にしか無かったため、cleanup の
   後で失われた。
4. 修正は `summarize` の試行ごとの要約に `reported_state` と `collection_diagnostic`
   （`model_dump(mode="json")`、無ければ null）を足す 1 関数の変更である。`run` の表示と
   `TASK_RECORD` が同じ要約を共有するので、同じ項目が両方に出る。有限型の値だけなので、生 stream・
   モデル本文・入力・stderr・自由形式の例外文・秘密値は記録に入らない。

### Issue 起票時の再現

main `a3f886b`（#990 の PR #993 を含む）の実際の `summarize` → cleanup に、異なる診断
（`invalid_response` と `model_mismatch`）を持つ構築済みの `BatchResult` を 2 件通した。回収後の
要約は 2 件とも同一になり、診断は両方とも欠落した。実 CLI・実 API は使っていない。これは
診断の喪失の再現であり、元の agy の失敗の再現ではない。

修正後は、代表テスト `test_failed_attempt_diagnostic_survives_cleanup` が同じ経路を通し、cleanup の
後の `TASK_RECORD` に診断と `reported_state` が残り、`reason` の異なる 2 件が同じ要約に潰れない
ことを確かめる。

## 次の同種失敗での切り分け手順

失敗した依頼の `TASK_RECORD` を開き、`summary.attempts[]` の試行ごとに次を読む。

1. `state`・`exit_code`・`stop_confirmed`: runner の最終判定。`exit_code` が 0 で
   `stop_confirmed` が true なのに `state` が `response_failed` のときは、2 から先を見る。
2. `collection_diagnostic` が null でないとき:
   - `reason` が null でない: collector が最初に拒否した検査の分類。値の一覧と意味は
     `tools/agent_runner/runtimes/agy.rst` の「拒否理由と終端の診断」にあり、分類ごとの対象
     ファイルと次の操作は `issue-984-investigation.md` の表と `issue-990-investigation.md` の
     step 検査の表を使う。
   - `reason` が null: collector の検査はどれも拒否していない。`state` と `reported_state` の
     食い違いから、収集時の判定と後段の runner の優先順判定のどこで `state` が決まったかを
     分けて見る。
     - 収集時（adapter・`_collect`）: `runner.py` の `_collect` では `payload_check` の拒否、および
       別 adapter が `reason: null` の診断を付けた場合の receipt 識別子不一致・payload の形や空が
       `invalid_result` になる（現行 `agy` は自身の receipt を request の識別子と検証済み payload から
       作り、receipt ファイルがあると `reason: "receipt_present"` にするため、`reason: null` のまま
       `invalid_result` になるのは `payload_check` 拒否に限る）。また agy で stderr に認証・承認待ちの
       診断がある場合は `awaiting_authentication`・`awaiting_approval` になる（`reason` が null のときは
       `result.error` が空のため、`result.error` からの検出は起きない）。
     - 後段の runner の最終判定（上位が優先）: 期限切れは `timed_out`、起動失敗は `launch_failed`、
       中断は `interrupted` となり（いずれも `response_failed` にならず収集時の状態に優先）、
       収集時 `success` で receipt の redact に失敗した（`sensitive_paths` がある）場合は
       `response_failed` になる。さらに非 0 の `exit_code`、または終了 0 でも起こりうるプロセス
       監視の失敗（上記以外の `process.state`）があると、収集時の状態が `awaiting_authentication`・
       `awaiting_approval`・`interrupted` でない限り `response_failed` に上書きされる
       （`invalid_result` 等も上書き）。なお停止を確認できない試行は収集を実行しないため、
       4 のとおり診断自体が null になる。
     - `TASK_RECORD` で確認・絞り込みできる範囲:
       - 記録から直接確認できる事実: `summary.attempts[]` の `exit_code`・`stop_confirmed`・`sensitive_paths` から、非 0 終了・停止未確認・redact 失敗の有無を直接確認できる。
       - 現行 `agy` の実装から絞り込める箇所: 現行 `agy`（`adapters/agy.py`）は `reason: null` で `response_failed` を返さないため、`exit_code` が 0・`stop_confirmed` が true・`sensitive_paths` が空のまま `state` が `response_failed` になった場合は、`runner.py` の `process.state` 側（プロセス監視の失敗）の分岐に絞れる（対象リビジョンの `agy` 実装に基づく絞り込み）。
       - 記録だけでは確定できない範囲: `process.state` や `result_diagnostic` は cleanup 後の `TASK_RECORD` に残らないため、プロセス監視のどの処理（stdout/stderr の読み取り・ログ I/O・監督結果の取得など）がなぜ失敗したかという具体的な原因の内訳までは `TASK_RECORD` だけでは確定できない（推測で原因を断定しない）。
   - `terminal`: 生出力の result が宣言した status の分類（success / error / other /
     ambiguous / absent / unreadable）。検証済みの成功ではなく、成功の根拠にしない。
3. `reported_state`: `tools/agent_runner/interfaces.rst` の定義どおり、`state` が置き換わる前の
   観測値である。agy の `success` は「生出力の result が SUCCESS を宣言した」という未検証の宣言で、
   受理を意味しない。`state` と `reported_state` が食い違うときは、`reported_state` の後に runner や
   adapter の検査が `state` を置き換えている。
4. `collection_diagnostic` が null のとき: 診断が無い。診断を付けない runtime（agy 以外）、収集が
   中断した試行、停止未確認や Devin の export を redact できないなどで収集を実行しなかった試行
   （このとき `reported_state` も null）、項目の無い旧記録のどれかである。上の元試行の記録は
   最後の旧記録に当たる。

診断が無い（null）失敗では、元の生ログが消えているため、この手順では原因に届かない。その場合は
`TASK_RECORD` の `state`・`exit_code`・`stop_confirmed`・identity から読み取れる範囲に限って報告し、
推測で原因を確定しない。

## 旧記録の互換

`TaskRecord.schema_version` は 1 のままで、`summary` は自由形式の辞書なので、項目の無い旧記録
（#994 の元の記録を含む）も、項目のある新しい記録も `TaskRecord` の検証を通る。旧 `task.json`
（`collection_diagnostic` が無い `Attempt`）は pydantic の既定で null として読める。

## 未確定と対象外・限界

- 未確定: #994 の元失敗で collector が最初に拒否した検査、`terminal` の値、`reported_state`、
  拒否の起点が正常応答の誤拒否・形式不正・モデル不一致のどれか（またはそのほか）か、失敗試行の
  worktree に commit があったか。
- 対象外: #994 の再開、過去の失敗の成功化、担当・fallback・期限・停止規則の変更、`TaskResult` の
  復旧・再提出、agy の受理条件の変更、消えたログの復元、他の run の記録・worktree の変更。
  review_spec・review_design・pr-review-fix-loop の記録（batch を既に保持する）、`denied_tools`
  （有限型ではない）、生ログの恒久保存、失敗試行の commit の有無の記録（#902 の領域）も対象外とする。
- 限界: 今回の修正で分かるのは、次回以降の失敗の診断だけである。失敗試行の worktree に commit が
  あったかは、cleanup の保持条件と記録の意味を広げるため、今回は記録しない。
- 実機の agy・実モデル・実 API は調査のために呼んでいない。#994 は再開していない。
