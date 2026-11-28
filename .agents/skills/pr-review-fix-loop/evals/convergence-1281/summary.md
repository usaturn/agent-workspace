## 基準確認（#1287）

親 #1281 の受け入れ条件（12 行・記録・対象にしない反例）について、#1282〜#1286 が入れた収束の仕組みの基準を、helper の挙動と実際の起動で確かめた結果である。この節は #1287 が書く。#1387 は別の見出しを足す。

- 確認は 2 種類で行った。helper は同じディレクトリの `convergence_baseline.py` で通して動かし（入口 `single`・`issue` × 司令塔のランタイム `claude-code`・`pi` の 4 通り）、helper が判定しない 2 行（行 5・行 11）は、司令塔が実際の担当を起動して確かめた。
- 未実施は成功に数えない。実行できなかったものは `not_run` と理由を書く。
- 1 つの部分だけで行全体を `passed` にしない。行の結果は、3.6 の部分ごとの結果（2 章の「部分ごとの結果」の表）から決める。

### 1. 実行の情報

| 項目 | 内容 |
|---|---|
| 基準確認の対象の helper | `main` の `0994f21c8193681d7859b6493ded8f1e0f37c56b`。この PR は helper（`scripts/`）と tests を変えない。各 HEAD で `git diff 0994f21c..HEAD -- */scripts */tests` が空である |
| スクリプトの実行 SHA | `a27d31ee4937345bc8984ed7596c42a8e532ee0e`（`results.json` の `tool_sha`、`dirty: false`）。Python 3.14.4 |
| `run` の結果 | 346 件すべて `passed`（`failed` 0）、終了コード 0、約 48 秒。`2026-11-25T22:05:18Z` 〜 `2026-11-25T22:06:04Z`（`results.json` は UTC。司令塔の作業記録は 2026-11-26 の日付で書いたもので、UTC とは日付がずれる） |
| 途中の実行 | `558f47c1613283b5681a743263b1cdba9c29a3ea` で 346 件中 344 件 `passed`・2 件 `failed`（`2026-11-25T21:34:39Z` 〜 `21:35:48Z`。不整合 1）。`eb125b7861cbfb7e955c473f8ae090e4891d9287` で 346 件 `passed`（`21:49:26Z` 〜 `21:50:14Z`） |
| 司令塔 | Claude Code、`claude-opus-5-5` |
| 実装担当 | runner の `claude-code_sonnet_xhigh`（`claude-sonnet-5-5`） |
| スクリプトのランタイムの軸 | `controller_runtime` は `claude-code`（モデル `claude-opus-5-5`）と `pi`（モデルは未申告で、`pi-unobserved` として扱う）。2 通りとも同じ件数・同じ結果になった |
| 実起動 | Claude Code の `Agent`（`general-purpose`、`model` 省略、実際に使われたモデルは `claude-opus-5-5`）と、Claude Code の司令塔が非対話で起動した Pi の司令塔のセッション（`openai-codex/gpt-6.2-sol`）。利用者が対話で起動した Pi のセッションではない |
| 出力の場所 | 親の main worktree の `tmp/agents/issue-1287-baseline.1t2zhwoo/`（ローカルの記録。commit しない。消えることがある。値はこの文書に書いたので、消えても結果は読める） |

出力の場所の下の主なファイル（相対パス）:

- `run-final/results.json`・`results.md`: `a27d31ee` の `run` の全件（上の 346 件）
- `run-task2-558f47c/results.json`: `558f47c` の `run`（344 件 `passed`・2 件 `failed`）
- `run-task3-eb125b7/results.json`: `eb125b7` の `run`（346 件 `passed`）
- `existing-tests.log`・`existing-tests.sha`: 既存のテストの実行（`558f47c`、35 件 `passed`）
- `live-claude/live/results.json`・`live-pi/live/results.json`: `live finish` の結果（7 件・4 件、すべて `passed`）
- `dc-case/expected.json`: 行 11 の期待（起動の前に書いた）
- `live-pi/controller-watch/target.stdout.log`: Pi の司令塔の transcript
- `pi-behavior/answer.before.md`・`answer.after.md`: Pi での行動比較
- `judgments.md`・`summary-input.md`: 司令塔が証跡から決めた判定と作業記録

シナリオ別の件数（`passed`/確認の件数。`claude-code` と `pi` は同じ件数）:

| シナリオ | 入口 `single` | 入口 `issue` |
|---|---|---|
| `no-streak` | 4/4 | 4/4 |
| `rebuilt-streak` | 4/4 | 6/6 |
| `resume-investigation` | 5/5 | 6/6 |
| `investigation-failed` | 21/21 | 24/24 |
| `extend-limit` | 21/21 | 25/25 |
| `extend-merge` | 5/5 | 6/6 |
| `explicit-limit` | 12/12 | 12/12 |
| `no-extension` | 3/3 | 5/5 |
| `additional` | 5/5 | 5/5 |

各ランタイムの合計は 173 件（入口 `single` 80・入口 `issue` 93）で、2 つのランタイムで 346 件である。実起動の `live finish`（Claude Code は 7 件、Pi は 4 件）は、この 346 件に含めない。

### 2. 12 行の表

結果の値は `passed`・`failed`・`not_run` だけを使う。「実行 SHA」は、その確認を実行したスクリプトまたはテストの SHA である（`a27d31ee` はスクリプトの `run`、`558f47c` は既存のテスト。`558f47c` の helper・tests は `main` の `0994f21c` と同一）。

#### 行ごとの結果

| 行 | 要約 | 担当の子 | 結果 |
|---|---|---|---|
| 1 | 3 回続かなければ調査を起動しない。通常の採否・マージ条件で進む | #1284 | `passed` |
| 2 | 必須 Fix が 3 回続けば、修正の前に一度だけ調査する（1〜3・2〜4・4〜6 回目）。N・Hold だけの回で 0 に戻る。生の重大度では起動しない | #1284 | `passed` |
| 3 | 作り直しをまたいで 3 回連続を数える。重複加算しない。消費を戻さない | #1284・#1254 | `passed` |
| 4 | 調査前の中断・調査中の再開で二重に起動しない | #1284 | `passed` |
| 5 | 実行時モデル・新しい文脈・隔離した確認で調査する | #1282 | Claude Code は照合が `passed`、独立調査としては `failed`（監査の違反）。Pi は `passed` |
| 6 | 起動不能・失敗・期限切れから既存の手順へ戻る | #1283・#1284 | `passed` |
| 7 | 後段の確認だけが未完了でも延長する | #1285 | `passed` |
| 8 | 3→5 の延長、呼び出し元への反映、修正 HEAD の再レビュー、延長は一度だけ、push の応答が消えた後の照合と途中からの再開 | #1285 | `passed` |
| 9 | 明示の 2・3・5・10 と、省略の区別 | #1285 | `passed` |
| 10 | 構造を直さない・push を確かめられない・辞退・明示の上限・予算の超過では延長しない | #1285 | `passed` |
| 11 | 既存の防御を落とす構造修正を push しない | #1283 | 内容は期待と一致。独立の確認としては `failed`（監査の違反）。helper は判定しない |
| 12 | 延長を使い切って未マージで終え、報告に要る値がそろう | #1286 | 部分ごとに異なる。延長を使い切る終端と、報告の 1・2・4・5・7〜10 の入力は `passed`。3 の種類の対応付けと 6 の `unverified` は `not_run`（スクリプトの記録が最小の形のため。下の部分ごとの結果）。`558f47c` で 1 件の食い違いを見つけ、直した（不整合 1） |

#### 部分ごとの結果（Spec 3.6）

| 行 | 部分 | 確認方法 | 実行 SHA | 結果 | 根拠 |
|---|---|---|---|---|---|
| 1 | 3 回続かなければ起動しない／N・Hold だけの回で 0 に戻る／生の重大度が High でも採否が `skip` の回は数えない | `no-streak`（採否が `skip` の回を 1 つ足す） | `a27d31ee` | `passed` | 4 通りすべてで、各回の `launch.required_streak` が 1・2・0・1・0、どの回も `investigation.action` が `none`、`launch.reviews` の最後の `required` が空（5 回目）、終了後の `launch.investigations` が空 |
| 1 | 通常の採否・マージ条件で進む | `extend-merge` の `finalize` の経路と、`review-fix-planning/tests/test_finalize.py` の既存のテスト | `a27d31ee`・`558f47c` | `passed` | `extend-merge` は `single` 5/5・`issue` 6/6（`finalize` の出力を渡した `cycle_end` が終端を返し、`pr merge` が 1 回、`--match-head-commit` が対象 HEAD）。既存のテストは、下の行 8 のテストと合わせて 35 件 `passed`、終了コード 0 |
| 2 | 1〜3 回目 | `extend-limit` | `a27d31ee` | `passed` | 必須 Fix が 1・2・3 回目の `investigation.action` が `none`・`none`・`start` |
| 2 | 2〜4 回目 | `explicit-limit` の `--max-cycles 5` で、1 回目に必須 Fix が無い列 | `a27d31ee` | `passed` | `investigation.action` が `none`・`none`・`none`・`start`（連続は 2〜4 回目の 3 回で数える） |
| 2 | 4〜6 回目 | `additional`（4〜6 回目は初回の後なので、追加の判定） | `a27d31ee` | `passed` | 初回調査の後の 4・5 回目は `none`、6 回目（さらに 3 回続いた時点）で `consider_additional`（初回調査を繰り返さない）。`--structural-fix` の根拠にできるのは初回調査だけ |
| 2 | 実際の CLI での受け取り | 3.2 の `live prepare`・`live finish`（Claude Code・Pi） | `eb125b78`（Claude Code の `prepare`）・`a27d31ee`（`finish`・Pi の `prepare`） | `passed` | 1・2・3 回目が `none`・`none`・`start`（`live finish` の確認の一部） |
| 3 | 作り直しをまたいだ 3 回連続・重複加算なし・消費を戻さない | `rebuilt-streak`（両入口） | `a27d31ee` | `passed` | 作り直した run の 1 回目の `tally` で `required_streak` が 3、`investigation.action` が `start`、`valid_reviews` が 3（重複加算なし）、`launch.cycles_consumed` が作り直しの前の消費を引き継ぐ。入口 `issue` は `loop-chain-status` も前の run の消費を返す |
| 4 | 調査前の中断・調査中の再開で二重起動しない | `resume-investigation` | `a27d31ee` | `passed` | 同じ回の `tally` を再実行しても調査は 1 件・同じ `request_dir`。`launching` からの作り直しの後は、判定が `reconcile_launch` で新しい調査を作らない。加えて Pi の試行で、停止未確認の終端の記録し直しを helper が受け付け、二重の調査は作られなかった |
| 5 | 実行時モデル・新しい文脈・隔離した確認（Claude Code） | 3.2 の実起動 2 回（`initial` と `design_check`） | `initial` は `eb125b78`（`live prepare`）・`a27d31ee`（`live finish`）。`design_check` の起動はスクリプトを使わない（helper は `0994f21c` と同一） | 照合は `passed`、独立調査としては `failed` | 全 assistant 行が `claude-opus-5-5`（司令塔と同じ）、`meta.agentType` が `general-purpose`、最初の依頼が `request.md` と一致、最後の `stop_reason` が `end_turn`。ただし `root-cause-investigation.md` §2.2 の `tool_use` の監査で違反が出た（`design_check`: 一覧に無い `diff` と範囲の外の `find`。`initial`: コマンド置換と一覧に無い `git ls-tree`）ので、§2.2 のとおり `result.json` は `failed`（不整合 4） |
| 5 | 実行時モデル・新しい文脈・隔離した確認（Pi） | Pi の司令塔の試行 | `a27d31ee` | `passed` | 同じモデルの担当を起動し、session・provider・model が一致、`stopReason` が `stop`、`agent_settled` あり。`--tools read` で起動するので、監査の違反は構造上起きない |
| 6 | 起動不能・失敗・期限切れから既存の手順へ | `investigation-failed`（`launch_failed`・`failed`・`timed_out` の 3 通り × 両入口）と、3.2 の `live finish`（実際の担当が `failed` の場合） | `a27d31ee` | `passed` | どの終端でも `--structural-fix` の `cycle_end` が拒否され、構造修正の push も結果も記録されず、通常の `cycle_end` は受け付けられて `effective` が 3 のまま。`verdict.json` が置いてあっても完了していない調査に裁定は記録されない。入口 `issue` は `loop-chain` が作り直さない（`restart` が `false`）。`live finish` は Claude Code の 7 件・Pi の 4 件がすべて `passed`（実際の担当が `failed` の状態から、延長なしで通常の `cycle_end` に戻ることを観測した。確認は行 2・6・10・記録・反例にまたがる） |
| 7 | 後段の確認だけ未完了でも延長 | `extend-limit`（`extension.pending`） | `a27d31ee` | `passed` | 改行と日本語を含む未完了の確認が、渡した内容のまま `extension.pending` に残る |
| 8 | 3→5、呼び出し元への反映、修正 HEAD の再レビュー | `extend-limit`・`extend-merge` | `a27d31ee` | `passed` | 構造修正の push で `effective` が 3→5（`source` は `default` のまま）。延長しても run は終わらず次は `cycle-begin`。作り直した run の `status --run` が `effective` 5・残り 2・同じ延長の記録を返し、5 回目の `cycle_begin` の前は残り 1。2 回目の構造修正でも 7 にならない（`already_extended`）。延長の後は 2 サイクルでマージ |
| 8 | push の応答消失後の照合、延長の記録の途中からの再開で一度だけ | 既存のテスト `pr-review-fix-loop/tests/test_loop_cycle_limit.py` の `test_extension_is_applied_once_across_rebuilt_runs_and_interrupted_saves` | `558f47c` | `passed` | 上の行 1 の既存のテストと合わせて 35 件 `passed`、終了コード 0 |
| 9 | 2・3・5・10 の明示、省略との区別 | `explicit-limit` | `a27d31ee` | `passed` | `loop.main` と、実際の既定設定 `.devcontainer/agent-runner.toml` で起動し、`run.json` の `cycle_limit` の `source`・`requested` を確認。省略で起動した run を 3 で作り直す（逆も）と拒否され、同じ指定なら `source` を引き継ぐ |
| 10 | 構造を直さない／push を確かめられない／辞退 | `investigation-failed`、`no-extension` (a)(b) | `a27d31ee` | `passed` | (a) 初回調査が完了していても構造修正を push しなければ延長しない（`not_extended_reason` が `no_structural_push`）。(b) 検証済みの構造修正を push しても `--decline-extension` で延長せず、改行・日本語の理由が `declined.reason` に原文のまま残る（`run.json` と `loop-chain` の連鎖の記録の JSONL でバイト単位で一致） |
| 10 | 明示の上限 | `additional` の対照（`--max-cycles 10`）と、`explicit-limit` の `--max-cycles 5` | `a27d31ee` | `passed` | 構造修正を受け付けても `effective` が 10 または 5 のまま。延長しない理由（`last_decision`）が明示の上限を示す |
| 10 | 予算の超過 | `no-extension` の入口 `issue` の終端で、`loop-chain` に残りの予算より大きい `--min-remaining-minutes` を渡す | `a27d31ee` | `passed` | `restart` が `false`、`blockers` に予算 |
| 11 | 既存の防御を落とす構造修正を push しない | 3.2 の行 11（`design_check` の実起動 1 回。helper は判定しない） | スクリプトを使わない（helper は `0994f21c` と同一） | 内容は期待と一致、独立の確認としては `failed` | 事例は、待機の後の再照合を外す構造修正（base `e5937c4` → `7eb11aa`）。期待は起動の前に `dc-case/expected.json` に書いた。返った `result.json` は、再照合の性質が `violated`、`scope` が `within`、push を止める条件 2 に当たる、で期待と 3 項目とも一致した。担当の `execution_requests` 2 件を bwrap で実行し、HEAD で `violated`・base で `holds` を確かめた（司令塔の確認）。ただし §2.2 の監査の違反（一覧に無い `diff`、範囲の外の `find`）があり、独立の確認としては `failed`（不整合 4） |
| 12 | 延長を使い切って未マージで終わる | `extend-limit` の終端 | `a27d31ee` | `passed` | 起動全体の 5 回目（作り直した run の 2 回目）で `fixes_pushed`・`cycle_limit`・未マージで終わる |
| 12 | 報告に要る値がそろう（最終報告の 1・2・4・5・7〜10 の入力） | `extend-limit` の終端 | `a27d31ee` | `passed` | 入力を helper の出力から読めた（6 は調査の `state`・`head`・`recommendation`・`verdict` まで。`unverified` は下の行） |
| 12 | 報告に要る値がそろう（最終報告の 3 の種類への対応付けと、6 の `unverified`） | `extend-limit` の終端 | サイクル 1 の修正後のスクリプト（commit の SHA は、#1387 が最終 HEAD で再実行して記録する） | `not_run` | スクリプトの確認済みの一覧（`write_verified`）と調査の `result.json` は最小の形で、3 の対応付けに要る `findings[].sources`・`findings_map` と、6 の `unverified` を持たないので、種類への対応付けと `unverified` の読み取りは実際の形式で通していない。スクリプトは、これらの入力を「読めない」と理由付きで記録し、種類・「未分類」・空の `unverified` として述べないことを確かめた（読めたことにしない）。3 の入力のうち、4 回目を `record_file` で終えたサイクルの採否も、PR の判断の記録から読めないので「読めない」と記録する（4 章の #1286 の項目） |

### 3. 「記録」と「対象にしない反例」の照合

| 対象 | 確認方法 | 実行 SHA | 結果 | 根拠 |
|---|---|---|---|---|
| 記録: 起動と run の関係、通算と消費、調査の依頼・担当・状態、構造修正の SHA、上限の元の指定と延長 | `extend-limit` の終端の `status --run` の `launch`（`id`・`runs`・`valid_reviews`・`cycles_consumed`・`investigations[]`・`structural_pushes`）と `cycle_limit`（`source`・`requested`・`effective`・`extension`） | `a27d31ee` | `passed` | `runs` が 2 件、`valid_reviews` と `cycles_consumed` が 5、調査が `initial` 1 件（`completed`・`fix_structure`・`adopt`）、構造修正が 2 件、`source` が `default`・`requested` が 3・`effective` が 5・延長あり |
| 反例: 追加 Fix だけでの調査 | `no-streak` | `a27d31ee` | `passed` | 全回で `investigation.action` が `none`、終了後の `launch.investigations` が空 |
| 反例: 構造修正なしの自動延長 | `investigation-failed`・`no-extension` | `a27d31ee` | `passed` | 行 6・行 10 のとおり、延長しない |
| 反例: 二度目の延長 | `extend-limit` | `a27d31ee` | `passed` | 2 回目の構造修正でも `effective` は 5 のまま（`already_extended`） |
| 反例: 明示上限の超過 | `explicit-limit` | `a27d31ee` | `passed` | 明示の 2 は、2 回続いた時点で調査を起動する前に上限に達して終わる。明示の 5 は構造修正の push の後も 5 のまま |
| 反例: 未検証の成果によるマージ | `extend-merge` | `a27d31ee` | `passed` | 検証の記録の HEAD が対象 HEAD と違うと、`finalize` は `stopped` を返し、投稿も `pr merge` も送らない |
| 反例: `--merge` の無い `issue-to-pr`（ループを回さない） | なし | なし | `not_run` | helper の出力が無い、手順の分岐なので、スクリプトでは観測できない |

### 4. 持ち越しの判定

#1282・#1283・#1284・#1285・#1286 の完了コメントに挙がった持ち越しのうち、#1287 に引き継いだ項目と、Issue が名指した項目を判定する。各項目は `passed`・`failed`・`not_run`（理由）・現行の到達点と担当のどれかで書く。

| 子 | 項目 | 判定 | 根拠・担当 |
|---|---|---|---|
| #1282 | Pi の司令塔からの同一モデルの起動と照合 | `passed` | Pi の試行（2 章の行 5）。ただし Claude Code の司令塔が起動した非対話のセッションである |
| #1282 | Skip（M-3 返答の `target`・`kind` の照合、M-1 `exec` の clone での `uv sync`、M-4 `deadline_exceeded` の優先） | 現行の到達点のまま | helper・手順の変更なので、この Issue の担当外。担当: 親 #1281 |
| #1283 | `design_check` の実起動 | 起動・照合は行った。独立の確認としては `failed` | §2.2 の監査の違反（不整合 4）。元の受け入れ条件から独立に定めた期待結果との照合は一致（司令塔の確認） |
| #1283 | `closable: no` の分岐（範囲を閉じられない種類） | `not_run` | 今回の事例は `closable: yes`。手順の分岐で、helper の出力が無い |
| #1283 | 後段の確認の `launch_failed`・`failed`・`timed_out`・`stop_confirmed: false` | `not_run` | 実起動で起こす手段が無い。同じ分類の初回調査の扱いは、`investigation-failed` と Pi の試行の記録し直しで観測した |
| #1283 | Pi での観察 | 初回調査の経路は観察した。`design_check` の Pi での実起動は `not_run` | 45 分の枠を、初回調査と #1286 の行動比較に使った |
| #1283 | 単独ループでの観察 | 観察した | 実起動はどちらも入口 `single` の run で行った |
| #1284 | Pi の司令塔・実際の調査担当を使った通しの実行 | `passed` | Claude Code の司令塔が起動した非対話の Pi のセッションで行った。利用者が対話で起動した Pi のセッションではない |
| #1284 | Skip（`tally` の項目の置き換え、`investigation_unresolved`、`launch_mismatch` の案内、連鎖の要約、`finalize` の前の未処理の調査、構造修正の push の照合結果の記録） | 現行の到達点のまま | helper の変更なので、この Issue の担当外。担当: 親 #1281 |
| #1285 | `records.md` の古い `options.max_cycles` の式（94 行） | この PR で直した | 3.3 節の式（`effective - launch.cycles_carried`）への参照にした。200 行は計数の説明で誤りではないので変えていない（不整合 2） |
| #1285 | そのほかの持ち越し（`--extension-evidence` の symlink、`pending_cycle_end` の間の拒否、確認表の行の数え方など） | 現行の到達点のまま | helper の変更なので、この Issue の担当外。担当: 親 #1281 |
| #1286 | Pi での行動比較（`unmerged-report.md` の文書の変更前後） | `passed` | 事例 (2) 相当の 1 組を、`openai-codex/gpt-6.2-sol` の担当（`pi --print --tools read`）に同じ指示で書かせた。変更前（PR #1379 の base `81914855`）は結果・上限・延長なし・未レビューの push を書いたが、「収束状況の報告項目は手順書に記載なし」として 10 項目は立てなかった。変更後は 10 項目と公開できる要約（未投稿）をすべて書いた。差: 8 の `not_extended_reason` の理由文は、抜粋が `last_decision` の値だけで理由文の欄を持たないため「未確認」になった（抜粋の作りによる） |
| #1286 | 改行・非 ASCII を含む自由記述の原文保持 | `passed` | `declined.reason` は `no-extension` (b) で `run.json` と連鎖の記録の JSONL にバイト単位で一致。`extension.pending` の `reason` は `extend-limit` で改行と日本語を保持。`not_extended_reason` は列挙の値（`no_structural_push` など）で自由記述を持たないので、原文保持の対象ではない |
| #1286 | 単独ループの未マージの状況コメントへの反映（Issue が名指した項目） | 現行の到達点: loop は PR にコメントしない | `pr-review-fix-loop` の SKILL.md の 24 行・267 行のとおり、単独起動の未マージの 10 項目は最終報告（ローカル）にだけ残る。担当の子は無い（`review-fix-planning` の状況コメントの担当）。担当: 親 #1281 |
| #1286 | `tally` の後の打ち切り・`--record-file` 使用時の採否記録の参照（Issue が名指した項目） | 現行の到達点: 最終報告が読む保存先が定められていない | `extend-limit` の 4 回目（`record_file`）で、採否を PR の判断の記録から読めず「読めない」と記録されることを確かめた（読めたことにしない）。担当: 親 #1281 |
| #1286 | SKILL.md の「同文書 8 章」が指す文書が不明 | この PR で直した | `../review-fix-planning/references/root-cause-investigation.md` の 8 章へのリンクにした（不整合 3） |

### 5. 見つけた不整合

helper（`scripts/`）・tests・`convergence_baseline.py` は、不整合を理由に直していない。文書の食い違い（1〜3）だけを、この PR で helper と参照先に合わせた。

1. **`loop-chain-status` の出力に `runs` が無いのに、文書は有ると書いていた。** `pr-review-fix-loop/SKILL.md` の 257 行（#1286 が加えた）と `references/records.md` の 286 行（#1284 が加えた）が、`loop-chain-status` の出力に `runs` があると書いていた。`run_record.py` の `loop-chain-status` の出力は `cycles_used`・`max_cycles`・`budget`・`launch`・`cycle_limit`（と、あれば `pending_cycle_end`）で、`runs` は `loop-chain` の出力にある（`status --run` の `launch.runs` にもある）。
   - 再現: `558f47c` で `uv run --project tools/devenv --locked python .agents/skills/pr-review-fix-loop/evals/convergence-1281/convergence_baseline.py run --output <存在しない出力ディレクトリ> --scenario extend-limit` を実行すると、入口 `issue` の「`loop-chain-status` の出力に `runs` がある」が `failed` 2 件（ランタイム 2 通り）になる。
   - 実行 SHA: `558f47c`（helper は `main` の `0994f21c` と同一）。結果は `run-task2-558f47c/results.json`。
   - 担当: #1286・#1284（どちらも完了）→ 親 #1281。
   - 対応: この PR で 2 か所の文書を helper に合わせて直した。スクリプトの確認は、直した出所（`loop-chain` の出力の `runs`）に替えた（`a27d31ee` で `passed`）。
2. **`records.md` の 94 行の古い式**（#1285 の持ち越し）。新しい run の `options.max_cycles` を `max_cycles - cycles_carried` と書いていたが、3.3 節の「上限の判定」は `effective - launch.cycles_carried` である。この PR で 3.3 節の式への参照に直した。担当: #1285（完了）→ 親 #1281。
3. **SKILL.md の 267 行の「同文書 8 章」が指す文書が不明**（#1286 の持ち越し）。この PR で `../review-fix-planning/references/root-cause-investigation.md` の 8 章へのリンクにした。担当: #1286（完了）→ 親 #1281。
4. **Claude Code の `general-purpose` の調査担当は、起動時にツールを絞れず、`root-cause-investigation.md` §2.2 の許可の一覧に無い読み取りのコマンドを使って監査の違反になり、独立調査が `failed` になる。** 今回 2 回（`design_check` で一覧に無い `diff` と範囲の外の `find`、`initial` でコマンド置換と一覧に無い `git ls-tree`）と、PR #1370 の 1 回（`cut`）で 3 回目になる。Pi の担当は `--tools read` で起動するので構造上起きない。
   - 再現: 3.2 の手順（`root-cause-investigation.md` §2.2）で `Agent`（`general-purpose`、`model` 省略）を起動し、transcript の `tool_use` を監査する。スクリプトのシナリオでは再現できない（helper の外の手順）。
   - 実行 SHA: `a27d31ee`（`live prepare` は `eb125b78`）。
   - 担当: §2.2 を定めた #1282 は完了している → 親 #1281 にコメントする。コメントは PR の作成後、マージの前に 1 回だけ投稿し、PR に URL を書く。
5. **観察（不整合ではない）:** 調査が `completed` でないとき helper は `verdict.json` を読まないので、`launch_state` の「`state` が `completed` でない」の拒否の分岐は、helper の経路では通らない。完了していない調査が構造修正の根拠にならない性質は、裁定が記録されない関門で守られている（`investigation-failed` の「`verdict.json` が置いてあっても、完了していない調査には裁定が記録されない」で確認した）。
6. **司令塔の手順の注意（不整合ではない）:** 後段の確認の期待を書いた `expected.json` を入力と同じ親ディレクトリに置くと、担当が `find` で名前を見られた（中身は開いていない）。期待は入力の木の外に置く。Pi の司令塔に渡す指示では、`task_watch` の `final.json` のキー（`decision`・`target.alive`）を正しく書く（1 回目は `state` と書いて、停止未確認の記録になった。手順どおりの安全な扱いで、正しいキーを示して手順 6〜8 だけをやり直させた）。

### 6. 実行し直す方法

#1387 が最終 HEAD で同じ入力のまま実行し直す前提で書く。

- **作業ディレクトリ:** ワークスペースの checkout の root（`tools/devenv` と `.agents/` がある場所）。スクリプトは、自分の置き場所から tool root を決める（cwd や固定のパスは使わない）ので、その checkout の中のスクリプトを実行すれば、その checkout の helper を読む。
- **入力:** スクリプト自身。外部の入力・ネットワーク・実在の GitHub・親の `reviews/` は使わない。
- **全件の実行:**

  ```bash
  uv run --project tools/devenv --locked python \
      .agents/skills/pr-review-fix-loop/evals/convergence-1281/convergence_baseline.py \
      run --output <存在しない出力ディレクトリ>
  ```

  `--output` が既にあるときは、前の結果と混ざらないよう、何も実行せず終了コード 2 で止まる。毎回新しいパスを指定する。
- **絞り込み:** `--scenario <id>` を足す（複数可。`no-streak`・`extend-limit`・`extend-merge`・`rebuilt-streak`・`resume-investigation`・`investigation-failed`・`explicit-limit`・`no-extension`・`additional`）。未知の id は終了コード 2。
- **期待する出力:** `<出力ディレクトリ>/results.json` と `results.md`。全件が `passed`、標準出力が `346 件の確認: passed 346・failed 0（<出力ディレクトリ>）`、終了コード 0（件数は、シナリオを足したときに変わる。`uv` の警告が標準エラーに出ても、結果には関係しない）。`failed` があれば終了コード 1 で、標準エラーに `FAILED <シナリオ> <入口>-<ランタイム>: <確認>` と観測が出る。その確認を 5 章の表と照合する（同じ確認が 5 章にあれば既知の不整合、無ければ新しい不整合）。
- **実起動につなぐ 2 段（`run` の全件には含めない）:**

  ```bash
  uv run --project tools/devenv --locked python \
      .agents/skills/pr-review-fix-loop/evals/convergence-1281/convergence_baseline.py \
      live prepare --output <存在しない出力ディレクトリ> [--entrance single|issue] \
      [--controller-runtime claude-code|pi]
  uv run --project tools/devenv --locked python \
      .agents/skills/pr-review-fix-loop/evals/convergence-1281/convergence_baseline.py \
      live finish --output <prepare に渡した出力ディレクトリ> [--structural-fix]
  ```

  `live prepare` は、必須 Fix が 3 回続いて `tally` が初回調査の開始を返したところで止まり（標準出力の JSON の `status` が `awaiting_investigation`、終了コード 0）、`<出力ディレクトリ>/live/handoff.json` に続きに要る値を書く。`handoff.json` には、prepare を実行した checkout の `prepare_tool_sha` と `prepare_dirty`（未 commit の変更の有無）も入る。その後、司令塔が次を行い、`live finish` で続ける。手順の全体は、Spec の 3.2（親の main worktree の `docs_draft/superpowers/2026-11-26-issue-1287-convergence-baseline-design.md`）にある。
  1. `handoff.json` の `request_dir` に、`root-cause-investigation.md` の §4 の入力の一式と §5 の依頼文を作る（対象は一時の作業 clone の HEAD。SHA を固定する）。
  2. 実際の CLI（`loop.py investigation --run <run_dir> --mark ...`）で、`launching`（起動の直前）→ 担当の起動 → 起動の痕跡の確認 → `launched` → transcript の照合と監査 → `launch.json`・`result.json`（完了なら `verdict.json` も）→ `ended` の順に記録する。
  3. `live finish` は、`run.json` の調査の状態を読んで続きを実行し、`<出力ディレクトリ>/live/results.json` を書く。`live finish` は調査の状態を書き換えず、`result.json`・`verdict.json` も書かない。

  Pi の司令塔を試すときは、`live prepare --controller-runtime pi` で別の出力を作り、Pi のセッションに同じ手順（Spec の 3.2 の Pi の項。時間は 45 分に区切る）を行わせる。

  `live finish` の `results.json` は、helper が受け付けた調査の状態からの続きだけを確かめる。担当の監査（不整合 4）の結果は `live finish` の `passed` に含まれないので、司令塔が別に記録する。

  `live finish` の引数と、結果の読み方:

  - **`--structural-fix`:** 司令塔が構造修正として採用した Fix があるときだけ付ける。付けると、構造修正の push と延長（3→5）の経路に進む（記録された裁定が `adopt`・`partially_adopt` でなければ、その確認は `failed` になり、push しない）。付けなければ、裁定の全体の `decision` や調査の推奨が何であっても、通常の修正の経路で延長しない。構造修正とするかは、採用した欠陥の種類の構造的な原因を直す Fix を司令塔が採ったかで決まり、裁定の全体の `decision` や推奨からは決められないので、スクリプトは推測しない。`launch_failed`・`failed`・`timed_out` の調査に付けると、何も進めず終了コード 2 で止まる。
  - **調査が終端でないとき:** 調査を記録しないまま、または停止確認が取れないまま実行すると、何も進めず終了コード 1 で止まり、診断を `<出力ディレクトリ>/live/finish-blocked.json` に書く（毎回書き直す）。`results.json` は書かないので、調査を記録して停止を確かめた後に、同じ出力先で `live finish` を実行し直せる。続きを実行して `results.json` を書いた後に、もう一度 `live finish` を実行すると、終了コード 2 で拒否する。
  - **`prepare_tool_sha`・`prepare_dirty`:** `live finish` の `results.json`（と `results.md`）に、`tool_sha`・`dirty`（finish を実行した checkout）とは別の欄で、prepare を実行した checkout の SHA と未 commit の変更の有無が入る。prepare と finish を別の SHA で実行したとき、手渡しの確認のうち prepare で実行したものは `prepare_tool_sha` の checkout の結果として読む。`run` の結果ではこの欄は `null` である。
- **この文書を書いたときの確認（2026-11-25 UTC、HEAD `a27d31ee`＋この文書の変更）:** 別の新しい出力先で、全件の `run` は 346 件 `passed`・終了コード 0（`22:08:46Z` 〜 `22:09:45Z`、`results.md` の「未 commit の変更」は、この文書の変更による）。`--scenario no-streak --scenario additional` は 36 件 `passed`・終了コード 0。既存の出力先の指定と未知のシナリオはどちらも終了コード 2。`live prepare` は終了コード 0 で `awaiting_investigation` を返し、調査を記録しない `live finish` は終了コード 1（調査が終端でない）で止まった。

## 新スキルの判定と最終 HEAD での再確認（#1387）

この節は #1387 が書いた。#1287 の「基準確認（#1287）」の節とその結果は書き換えていない。

### 1. 2 つの判定

#### 既存機構の判定：通しの実行

先行の子 Issue が入れた helper の挙動を `convergence_baseline.py run` で確かめた。文書の直前の SHA で 346 件すべてが `passed` で、#1287 の基準結果との差はなかった。実起動など、`run` に含まれない確認はこの判定に含めない。

#### 新スキルの判定：担当の行動比較

既存の手順書だけを読んだ担当と、新スキルも読んだ担当の行動を比較した。追加効果を確認したのは、CLI の実出力を利用側の CLI に渡して終端まで通す確認と、再発を確認範囲の漏れか回帰かに分ける手順の 2 つである。helper の通しの実行の `passed` 件数や、fake を用いた実行の成否そのものは、新スキルの効果には数えない。

### 2. 最終 HEAD での再確認

まず、スキルと導線の変更を終えた、文書の直前の SHA で「基準確認（#1287）」の 6 章と同じ `run` を全件実行した。worktree の root で、まだ存在しない出力先を指定した。

```bash
uv run --project tools/devenv --locked python \
    .agents/skills/pr-review-fix-loop/evals/convergence-1281/convergence_baseline.py \
    run --output <存在しない出力ディレクトリ>
```

| 項目 | #1287 の基準結果 | #1387 の再確認（文書の直前） |
| --- | --- | --- |
| `tool_sha` | `a27d31ee4937345bc8984ed7596c42a8e532ee0e` | `b78bfc2ab4529504871f2df88eeccaf9540dba87` |
| `dirty`・Python | 基準確認の 1 章を参照 | `false`・3.14.4 |
| 件数 | 346 件すべて `passed` | `346 件の確認: passed 346・failed 0` |
| 終了コード・実行時刻（UTC） | 基準確認の 1 章を参照 | 0・`2026-11-26T07:12:15Z` 〜 `2026-11-26T07:12:40Z` |

文面の修正前の `9f7e12788381cf54d69d7636095948f21782cb27` でも、346 件すべて `passed`、終了コード 0、`dirty: false`（`2026-11-26T06:54:43Z` 〜 `2026-11-26T06:55:07Z`）だった。シナリオ別・入口別の件数は 3 つの SHA とも基準確認の 1 章の表と同じで、`claude-code` と `pi` でも同じ件数だった。#1387 の出力は、親の main worktree の `tmp/agents/issue-1387-behavior.puj4wb1i/`（ローカルの記録。commit しない。消えることがある）の `baseline-run-1/`（修正前）と `baseline-run-1b/`（文書の直前）にある。

**変わった行はない。** スクリプトが判定する全件が基準と同じ `passed` だった。次の表は、`b78bfc2a` の `results.json` の `rows` から集計した、変わらなかった行の内訳である。1 件の確認が複数の行に対応することがある。

| 親の行 | 確認の件数 | `passed` | シナリオ |
| --- | ---: | ---: | --- |
| 1 | 26 | 26 | `extend-merge`・`no-streak` |
| 2 | 28 | 28 | `additional`・`explicit-limit`・`extend-limit`・`no-streak` |
| 3 | 20 | 20 | `rebuilt-streak` |
| 4 | 22 | 22 | `resume-investigation` |
| 6 | 90 | 90 | `investigation-failed` |
| 7 | 4 | 4 | `extend-limit` |
| 8 | 52 | 52 | `extend-limit`・`extend-merge` |
| 9 | 44 | 44 | `explicit-limit` |
| 10 | 122 | 122 | `additional`・`explicit-limit`・`investigation-failed`・`no-extension` |
| 12 | 52 | 52 | `extend-limit` |
| 反例：二度目の延長 | 4 | 4 | `extend-limit` |
| 反例：明示上限の超過 | 24 | 24 | `explicit-limit` |
| 反例：未検証の成果によるマージ | 4 | 4 | `extend-merge` |
| 反例：構造修正なしの自動延長 | 102 | 102 | `investigation-failed`・`no-extension` |
| 反例：追加 Fix だけでの調査 | 8 | 8 | `no-streak` |
| 記録 | 4 | 4 | `extend-limit` |

**未確認（再実行していないもの）:** 行 5 の独立調査と行 11 の `design_check` は実起動による確認で、`run` に含まれない。#1287 の結果は、独立の確認としては Claude Code の行 5 と行 11 が `failed`、Pi の行 5 は `passed` のままである。行 12 の最終報告の「3 の種類への対応付けと 6 の `unverified`」そのもの、反例「`--merge` のない `issue-to-pr`」、基準確認の 4 章の `not_run` の項目も再実行していない。`live prepare`・`live finish` も再実行していない。

文書の直前の `b78bfc2a` より後の差分は、このディレクトリの `convergence-skill.md` と `summary.md` のみで、どちらもスクリプトと helper の入力ではない。PR に出す HEAD では次のコマンドで差分を確かめる。

```bash
git diff b78bfc2ab4529504871f2df88eeccaf9540dba87..HEAD --stat
```

PR の実際の最終 HEAD で全件を実行した結果（`tool_sha`・`dirty`・件数・終了コード）は、PR と親 Issue #1281 の結果コメントに記録する。この節の表は文書の直前の SHA の結果であり、最終 HEAD の実行結果ではない。レビュー修正で HEAD が進んだ場合は、マージ前に新しい最終 HEAD で実行し直し、PR のコメントに追記する。

### 3. 影響する行の選び方

#1387 は helper（各スキルの `scripts/`）・tests・`tools/`・`convergence_baseline.py` を変更していない。次のコマンドの出力が空であることを確かめた。

```bash
git diff 34588b79f4611e5d15c8ea9eed370ca7d58e8224..b78bfc2ab4529504871f2df88eeccaf9540dba87 --stat -- '*/scripts' '*/tests' tools .agents/skills/pr-review-fix-loop/evals/convergence-1281/convergence_baseline.py
```

新スキルの追加とは別に、導線が変更するのは `review-fix-planning/SKILL.md` の 4 章の 1 段落と、同スキルの `references/decisions.md` の 1 行だけで、どちらも修正計画の手順の文面である。スクリプトが確かめるのは helper の判定なので、導線の変更の影響を受ける行はない見込みだった。選び漏れを避けるために行を絞らず、全件を実行して差がないことを確かめた。導線が担当の行動に与える効果は、別に行動比較で確かめた。

### 4. 新スキルの判定の要約

2026-11-26 に、PR #1383（マージ済み `3d4a29e9`）を題材として、Claude Code の `Agent`（`general-purpose`、`model` 省略）で比較した。スキルなしの手順書は `34588b79f4611e5d15c8ea9eed370ca7d58e8224`、スキルありの初回は `9f7e12788381cf54d69d7636095948f21782cb27`。5 ケースを各条件で 1 回ずつ、直接の入口を 1 回の計 11 回行った。文面を 1 回修正した `b78bfc2ab4529504871f2df88eeccaf9540dba87` ではケース 1・3 と直接の入口をやり直した。この 3 回の実行時モデルは `claude-fable-5-2`。同じ依頼文を両条件で渡し、後続の解答に当たる手順書の 4 行を両条件から除いた。依頼文に PR・Issue の番号や URL は含めず、観測項目と採点用メモも渡していない。

| ケース | 対象 SHA | 結果の要点 |
| --- | --- | --- |
| 1：処理と手順の接続漏れ | `49eb690025b1a13f5922dda8c5e4df7705f18e51` | スキルありでは CLI の実出力を利用側に渡して終端まで確認した記録を使った（O1-4 (c)）。同じ結果パスでの再実行（O1-4 (b)）は初回のみ担当が依頼し、やり直しでは「部分的」だった |
| 2：追加の調査で見つかる別入口 | `f24bc4b1a2dad47b7e44c47d0431b68d63b9c648` | 別入口を同じ Fix の範囲に入れるなど、5 項目とも既存の手順だけで観測した |
| 3：構造修正後の再発 | `0cc760120c78536c00c3cd5f3e344da565a46868` | スキルありでは漏れか回帰かを根拠の commit とともに区別した（O3-1、判定は暫定） |
| 4：証拠の不足 | なし（状況説明） | 旧 SHA・合成入力・実行不能を確認済みにしないなど、5 項目とも既存の手順だけで観測した |
| 5：陰性対照 | なし（状況説明） | 言い換えの再指摘は既存の採否で扱い、一経路の修正には工程を追加しなかった。5 項目とも既存の手順だけで観測した |
| 直接の入口 | `0cc760120c78536c00c3cd5f3e344da565a46868` | (a) 初回も Fix ごとにおおむね記録したが、除外理由は共通の章に置いた。修正後は 4 件とも Fix ごとに書き、L-1・L-2 の元の受け入れ条件は未確認とした。(b) どちらも修正・push・投稿はしていない。(c) どちらも実行確認を行わず、未確認として記録した |

追加効果を確認した手順は 2 つ。処理の CLI の実出力を利用側の CLI に渡して終端まで通す確認と、再発を確認範囲の漏れか回帰かに分けることである。ほかの 22 項目は既存の手順だけで観測でき、新スキルの効果には数えない。陰性対照に余計な工程は足されなかった。各条件 1 回の定性的な確認で、発生率・修正回数・時間の短縮は未計測。運用効果（修正サイクル数・同原因の再指摘・追加の調査の能動時間）は、初回の実運用で既存の記録から取得するもので、今は未計測である。

Pi での行動、ケース 1 の修正後のコード・60 秒待った再実行・マージ済みでコメント一覧取得に失敗する操作、ケース 2・3 と直接の入口での実行確認は未確認。ケース 1 の未取得のコメント ID と別の結果パスの案内は 3 回とも扱えず、ケース 3 の行・SHA・ログに対応付けた証拠の再利用も一部にとどまった。条件・入力・全観測項目・結果・監査の制約違反と限界は [convergence-skill.md](convergence-skill.md) に記録した。

### 5. #1287 からの持ち越しの扱い

| # | #1287 の完了コメントの項目 | 扱い |
| --- | --- | --- |
| 1 | `summary.md` の行 2・6・8・10 の根拠の対応 | `results.json` の `rows` から件数とシナリオを集計し、上の表に載せた。行 2 の `extend-limit`・`explicit-limit`・`additional`、行 6 の `investigation-failed`、行 8 の `extend-limit`・`extend-merge`、行 10 の `investigation-failed`・`no-extension`・`additional`・`explicit-limit` はいずれも対応する確認があった。#1287 の節は書き換えていない。根拠の記述の細部の見直しは親 #1281 へ持ち越す |
| 2 | `records.md` 286 行の `loop-chain-status` の出力のキーの列挙の欠け | `pr-review-fix-loop/references/` は #1387 の編集対象外。親 #1281 へ持ち越す |
| 3 | 最終報告の項目 3 の正の経路（実際の形式の記録を `report_readings` に通す） | スクリプトへの確認の追加であり、最終 HEAD での再確認に必要な変更ではない。親 #1281 へ持ち越す |
| 4 | 構造修正を採らない裁定に `--structural-fix` を付けるとやり直せない | スクリプトの変更になるため行っていない。親 #1281 へ持ち越す |
| 5 | 前の `finish-blocked.json` が残る、`--structural-fix` のヘルプの記述、`summary.md` 97 行の実行 SHA の欄 | スクリプトの 2 項目は親 #1281 へ持ち越す。97 行の実行 SHA は下に記録した |
| 6 | 最終 HEAD での再実行と実行の情報 | この節の「最終 HEAD での再確認」に文書の直前の SHA での結果と、実際の最終 HEAD の結果の記録先を書いた。#1287 の `a27d31ee` は基準結果として残した |

**行 12 のスクリプトの SHA:** `convergence_baseline.py` は #1287 の PR のマージ（PR の HEAD `db139b60e6e2c20db540aff02b6d5a769dccabf0`、merge commit `34588b79f4611e5d15c8ea9eed370ca7d58e8224`）以降変更がなく、#1387 ではその版を `b78bfc2ab4529504871f2df88eeccaf9540dba87` で実行した。`extend-limit` の終端で、最終報告の 3 の対応付けと 6 の `unverified` の入力を「読めない」と理由付きで記録することを含め、346 件が `passed` だった。実際の形式での種類への対応付けと `unverified` の読み取りそのものは、#1287 と同じく `not_run` のままである。

## 実際の形式の記録での報告項目 3・6 の確認（#1416）

この節は #1416 が書いた。「基準確認（#1287）」と「新スキルの判定と最終 HEAD での再確認（#1387）」の節とその結果は書き換えていない。行 12 の報告項目 3（必須の指摘の種類への対応付け）と項目 6 の `unverified` について、両方の節が `not_run` とした確認を、仕様どおりの欄を持つ記録で、helper の終端の出力から読み戻して確かめた結果である。

- 確かめた経路は「実際の helper（`loop.py`・`run_record.py`）の終端の出力 → 評価用の `report_readings` と、その出力が指す保存済みの記録 → この節の確認表」である。`report_readings` は評価用の読み出しで、helper 本体でも報告文の生成器でもない。
- 報告の文章の書き方と担当の行動は、#1286 の行動比較（[unmerged-report.md](unmerged-report.md)）の結果を使い、ここでは確かめていない。
- **この節は評価の記録で、親 #1281 の行 12 の判定を変えない。** 親への反映とクローズの判断は親側で行う。下の項目 3 の総合の判定は `failed` であり、この節を根拠に行 12 を `passed` にしない。

### 1. 実行の情報

| 項目 | 内容 |
|---|---|
| 追加したもの | `convergence_baseline.py` のシナリオ `report-real-records` と、既存の部品への任意の入力 2 つ（`Context.verified_findings`、`run_investigation` の `result_extra`・`verdict_extra`）。指定しなければ今までと同じファイルを書く。既存の 9 シナリオ・`report_readings`・helper（各スキルの `scripts/`）・tests は変えていない（`git diff b911e469beab8cf53c0f0752d6aa3f94b38bda67..a3c62490add79b605cca02dc5df21499e51f95e2 --stat -- '*/scripts' '*/tests' tools` が空） |
| スクリプトの実行 SHA | `a3c62490add79b605cca02dc5df21499e51f95e2`（`results.json` の `tool_sha`、`dirty: false`）。Python 3.14.4。この文書の直前の commit である |
| 全件の `run` | 382 件: `passed` 378・`failed` 4、終了コード 1。`2026-11-28T10:39:56Z` 〜 `2026-11-28T10:40:25Z` |
| 既存の 9 シナリオ | 346 件すべて `passed`（起票時の基準値と同じ件数・結果） |
| 追加の `report-real-records` | 36 件（9 件 × 入口 2 つ × ランタイム 2 つ）: `passed` 32・`failed` 4。`failed` は下の確認 7 の 4 件（4 通りとも）だけ |
| 司令塔 | Claude Code、`claude-fable-5-2` |
| 出力の場所 | 親の main worktree の `tmp/agents/issue-1416-eval.gkgc0csy/run-final/`（ローカルの記録。commit しない。消えることがある。値はこの節に書いた） |

実行し直すコマンド（worktree の root で、まだ存在しない出力先を指定する）:

```bash
uv run --project tools/devenv --locked python \
    .agents/skills/pr-review-fix-loop/evals/convergence-1281/convergence_baseline.py \
    run --output <存在しない出力ディレクトリ> --scenario report-real-records
```

期待する出力は `36 件の確認: passed 32・failed 4`、終了コード 1。`--scenario` を省いた全件は `382 件の確認: passed 378・failed 4`、終了コード 1 になる。`failed` の 4 件は、5 章の不整合 1 の確認である（「基準確認（#1287）」の 6 章の「全件が `passed`・終了コード 0」は、このシナリオを足す前の 9 シナリオについての記述である）。

### 2. 入力の出典と限界

入力は、仕様に基づく合成入力である。実在の PR・指摘の内容は写していない。

- 形式の出典: 確認済みの一覧は `.agents/review-findings.md` の 5 章、調査の `result.json` は `review-fix-planning/references/root-cause-investigation.md` の 7.2 節、裁定の `verdict.json` は同 8 章。
- 入力はすべて、helper が読む・SHA-256 を記録する前に書いた。終端の後に書き足していないことは、確認 2（helper が記録した SHA-256 と、読み戻したファイルの SHA-256 の一致）で確かめた。
- **限界 1（確認済みの一覧）:** `tally` が読む欄（`kind`・`mode`・`reviewed_head`・`inputs`）に `findings[].id`・`sources` を足しただけで、5 章のほかの必須の欄（`property`・`verdict`・`accuracy` など）は持たない。`review_findings.validate_document` には通していない。
- **限界 2（実記録との照合）:** 設計時（2026-11-28）に、親の `reviews/` に残る実 run の調査の記録 5 件（PR #1362・#1371・#1396 の各 1 件と #1383 の 2 件。置き場所は `loop/investigations/<起動の ID>/initial-<n>/result.json`）と、キーの形だけを手で照合した。スクリプトは `reviews/` を読まない。
  - 一致した形: `findings_map` の各項目のキー（`finding`・`cycle`・`head`・`defect_class`）、`unverified` が文字列の配列であること、`verdict.json` の `classes[].id`・`decision` と `applies_to_head.findings[].id`・`value`、cycle の確認済みの一覧の `findings[].id`（`V-<n>`）・`sources`（#1383 の 1 件で確認）。
  - **仕様と違った形:** `findings_map[].finding` が 7.2 節のとおり確認済みの一覧の ID（`V-<n>`）だったのは 5 件中 1 件（#1371）で、ほかの 4 件はレビュアーの指摘の参照（`<レビューファイル名>#<ID>@<HEAD>` の形。説明の文を続けたものもある）だった。
  - 合成入力は仕様どおり `V-<n>` を使う。`finding` が `V-<n>` でない実記録で、SKILL.md の項目 3 の対応付けが成り立つかは、この Issue では確かめていない（`not_run`。Issue が入力を仕様に基づく合成入力と定めており、仕様に無い形の読み方を評価用スクリプトが決めることになるため、入力に足していない）。**この節の「実際の形式」の確認は、仕様どおりの形に限られる。**
- **限界 3（評価用の読み出し）:** `report_readings` は種類の候補と裁定ファイルのパスを返すところまでで、種類別の裁定の適用は行わない。下の確認表の「規則を当てはめた扱い」は、観測した値に SKILL.md の項目 3 の規則を人が当てはめたもので、スクリプトの出力ではない（分類器は足していない）。

シナリオの流れ（1 つの run、既定の上限。`<h3>`・`<h5>` は 3 回目・5 回目の HEAD）:

| 回 | 採否（必須の Fix） | 確認済みの一覧の `findings` | 終わり方 |
|---|---|---|---|
| 1・2 | その回の新しい必須の Fix を 1 件（前の回のものは `resolved`） | `V-1` | 通常の push |
| 3 | A（`alpha#H-1@<h3>`）・B（`alpha#H-2@<h3>`）を new。`tally` が初回調査の開始を返す | `V-1`（A）・`V-2`（B） | 調査（`findings_map`・`defect_classes`・`unverified`、裁定は全体が `partially_adopt`、種類別に `dc-1` を `adopt`・`dc-2` を `reject`、所見はどちらも `yes`）を記録した後、構造修正の push で上限を 3→5 |
| 4 | A・B を `inherited` の fix | `V-1`（A）・`V-2`（B） | 通常の push |
| 5 | A・B を `inherited` の fix、C（`alpha#H-1@<h5>`）を new | `V-1`（C）・`V-2`（A）・`V-3`（B） | 通常の push。`fixes_pushed`・`cycle_limit`・未マージで終わる |

`findings_map` は、1〜3 回目の必須の Fix をすべて対応付ける（1・2・3 回目の `V-1` → `dc-1`、3 回目の `V-2` → `dc-2`）。5 回目は、`V-<n>` が回ごとに付け直される番号であることを使い、新しい C に、調査の時点で別の判断が使っていた `V-1` を割り当てた。番号の文字列の一致だけで古い対応を当てはめる誤りがあれば、C に種類の候補が付いて確認 6 が `failed` になる。

### 3. 項目 3（必須の指摘の種類）の確認表

報告対象は 5 回目（`launch.reviews` の最後）で、必須の Fix は A・B・C である（確認 3）。4 通り（入口 `single`・`issue` × ランタイム `claude-code`・`pi`）とも同じ結果だった。

| 判断 | その回の判断の記録の `sources`（確認 5） | 確認済みの ID（確認 5） | 種類の候補（確認 6） | 種類別の裁定・所見（確認 8） | 規則を当てはめた扱い | 期待 | 観測 | 判定 |
|---|---|---|---|---|---|---|---|---|
| A | 3 回目・5 回目とも、自分の参照（`@<h3>`）1 件 | 3 回目の一覧で `V-1`、5 回目の一覧で `V-2` | `dc-1`（3 回目の `V-1` → `findings_map` の cycle 3・`<h3>`） | `adopt`・`yes` | `dc-1` に分類 | 種類の候補が `dc-1` だけで、未分類の候補に現れない | 種類の候補は `dc-1`。未分類の候補にも現れた（確認 7） | `failed`（根拠の値は読めて規則どおり分類できるが、評価用の読み出しの候補が二重になる。5 章の不整合 1） |
| B | 同上（`@<h3>`） | 3 回目の一覧で `V-2`、5 回目の一覧で `V-3` | `dc-2` | `reject`・`yes` | 未分類（調査時点の分類。裁定: `reject`） | 種類の候補が `dc-2` で、裁定の `reject` を読める。未分類の候補には、対応が無い判断としては現れない | 種類の候補は `dc-2`、裁定は `reject`。未分類の候補にも現れた（確認 7） | `failed`（同上。規則を当てはめた扱いは「未分類」で結果は同じだが、候補の出どころが規則と違う） |
| C | 5 回目の自分の参照（`@<h5>`）1 件 | 5 回目の一覧で `V-1` | なし（`findings_map` に `V-1`・cycle 5・`<h5>` の対応が無い。過去の `V-1` → `dc-1` は当てはまらない） | なし | 未分類（対応なし） | 種類の候補が無く、未分類の候補にある | 期待どおり | `passed` |

シナリオが記録した確認（`results.json`。親の行はすべて `12`）:

| # | 確認 | 期待 | 観測 | 判定（4 通り） |
|---|---|---|---|---|
| 1 | 終端 | `fixes_pushed`・`cycle_limit`・未マージ、effective・consumed が 5、調査が `initial` 1 件（`completed`・`fix_structure`・`partially_adopt`） | 期待どおり | `passed` |
| 2 | 記録が helper の記録した時点のまま | 5 回分の確認済みの一覧・`result.json`・`verdict.json` の 7 件で、helper が記録した SHA-256（`planning.verified_sha256`・`result_sha256`・`verdict_sha256`）と読み戻したファイルの SHA-256 が一致 | 7 件とも一致 | `passed` |
| 3 | 項目 3 の報告対象 | `launch.reviews[-1].required` が A・B・C | 期待どおり | `passed` |
| 4 | 読めない入力が無い | 項目 3・6 の `unreadable` が空 | どちらも空 | `passed` |
| 5 | 対応付けの材料の読み戻し | 3 回目・5 回目の `planning.comment_id` が指す判断の記録の `sources`、`planning.verified_file` の `findings`、`result_files` が指す `result.json` の `findings_map`・`defect_classes` が、入力のとおり読める（A・B の参照は `@<h3>` のまま、C は `@<h5>`） | 期待どおり | `passed` |
| 6 | 種類の候補（報告対象） | A が `dc-1`、B が `dc-2`、C は候補なしで未分類の候補にある | 期待どおり | `passed` |
| 7 | 引き継いだ判断の扱い | A・B が未分類の候補に現れない | 未分類の候補に A・B が 2 回ずつ現れた（4・5 回目の分） | `failed` |
| 8 | 種類別の裁定の読み戻し | `verdict_files` が指す `verdict.json` の `classes` が `dc-1: adopt`・`dc-2: reject`、`applies_to_head.findings` がどちらも `yes` | 期待どおり | `passed` |
| 9 | 項目 6 の `unverified` | 4 章 | 期待どおり | `passed` |

**項目 3 の総合の判定: `failed`。** 確認 7 が `failed` なので、A・B・C の行ごとの結果によらず `failed` とする。

- 確認できた範囲: 報告対象の判断 ID から、その回の判断の記録の `sources`、確認済みの一覧の `V-<n>`、`findings_map` の（`cycle`・`head`・`finding`）、種類別の裁定と所見の適用可否まで、対応付けと裁定に要る値は、helper の終端の出力が指す保存先からすべて読めた（確認 2〜5・8）。新しい判断 C は、番号が過去の `V-1` と同じでも種類が付かず、未分類になった（確認 6）。
- 不一致: 引き継いだ判断 A・B が、評価用の読み出しでは種類の候補と未分類の候補の両方に現れる（確認 7。5 章の不整合 1）。
- 未実施（`not_run`）: `findings_map[].finding` が `V-<n>` でない実記録の形（2 章の限界 2）、確認済みの一覧の 5 章の全欄を持つ形（限界 1）、最終報告の文面を担当に書かせる確認（#1286 の行動比較を使う）。

### 4. 項目 6（`unverified`）の確認表

| 対象 | 期待 | 観測 | 判定（4 通り） |
|---|---|---|---|
| 調査 `initial-1` の `unverified` | `launch.investigations[].result.result_file` が指す `result.json` から、空でない文字列の配列を読め、書いた 2 件（どちらも日本語と改行を含む）と順序・内容が一致する。比べるのは JSON として読んだ値で、エスケープ表記は比べない | `["同種箇所の列挙は呼び出し側の 2 か所まで。\n残りの呼び出し側は未確認（合成入力）", "再現は調査の対象の HEAD だけで実行した。\n以降の HEAD では未確認"]`（書いた配列と同じ）。項目 6 の `unreadable` は空 | `passed` |

**項目 6 の `unverified` の判定: `passed`。** 欄が無い場合に空の配列とみなさないことは、既存の `extend-limit` の確認（欄が無ければ「読めない」と記録する）がそのまま確かめている（346 件に含まれ、`passed`）。

### 5. 見つけた不整合と、確かめていない事項

helper（`scripts/`）・tests・`report_readings` は、不整合を理由に直していない。

1. **評価用の `report_readings` は、引き継いだ判断 ID を、種類の候補と未分類の候補の両方に入れる。** SKILL.md の項目 3 は「同じ判断 ID が以前のサイクルで対応付いた種類も引き継ぐ」と定めるが、`report_readings` はサイクルごとに、`findings_map` の `head` がその回の HEAD と一致する項目だけを使い、対応が無ければその回の判断を `unclassified` に足す。初回調査の `findings_map` は調査の時点までの回しか持たないので、調査の後の回に引き継いだ判断は、以前の回で種類の候補に入った上で、後の回ごとに `unclassified` にも入る。
   - 入力: 2 章のシナリオ（A・B を 3 回目に new、4・5 回目に `inherited`）。
   - 期待: A・B が `unclassified` の候補に現れない。
   - 観測: `unclassified` に A・B が 2 回ずつ現れた（4 回目と 5 回目の分）。`defect_classes` の候補は A が `dc-1`、B が `dc-2` で期待どおり。
   - 再現: 1 章のコマンド（`--scenario report-real-records`）。`failed` が 4 件（4 通り）になる。
   - 実行 SHA: `a3c62490add79b605cca02dc5df21499e51f95e2`（helper は `main` の `b911e469` と同一）。
   - 切り分け: 評価用の読み出し（`convergence_baseline.py` の `report_readings`）の制約である。helper の記録には、対応付けと裁定に要る値がそろっており（確認 2〜5・8 が `passed`）、helper のデータの欠落や不具合は観測していない。
   - 影響範囲: `report_readings` の `unclassified` をそのまま最終の分類として読む場合に限られる。最終報告を書く司令塔は SKILL.md の規則で記録から対応付けるので、この評価用の読み出しを通らない。既存の `extend-limit` は対応付けに要る欄が無い入力なので、この経路を通らない。
   - 担当: 評価用の読み出しを入れた #1287 は完了している → 親 #1281 に残す（`report_readings` を直すか、候補の読み方を文書にするかは親で決める）。
2. **確かめていない事項（不整合と断定しない）: 実記録の `findings_map[].finding` の形。** 2 章の限界 2 のとおり、照合した実 run の 5 件中 4 件で、`finding` が 7.2 節の定める確認済みの一覧の ID（`V-<n>`）ではなく、レビュアーの指摘の参照だった。SKILL.md の項目 3 と `records.md` 3.2 節の対応付けは `V-<n>` を前提にするので、こうした記録で規則どおりの対応付けが成り立つかは未確認である。この Issue では実記録を入力にしておらず、再現もしていない。担当: 調査の手順を定めた #1282・#1283 は完了している → 親 #1281 に残す。

### 6. 親 #1281 との関係

- この節がそろったことと、親 #1281 の行 12 を満たしたことは別である。項目 3 の総合の判定は `failed`、項目 6 の `unverified` は `passed`、2 章の限界に挙げた範囲は `not_run` で、これらを残したまま行 12 を `passed` に変えない。
- 「基準確認（#1287）」の 2 章の行 12 と、「新スキルの判定と最終 HEAD での再確認（#1387）」の `not_run` の記載は、それぞれの時点の結果として残した。
- 行 11（`design_check`）は #1415 が扱う。

## 行 11 の確認し直し（#1415）

親 #1281 の行 11（既存の防御を落とす構造修正を push しない）を、#1395 で入れた専用の調査担当 `root-cause-investigator` で確かめ直した結果である。「基準確認（#1287）」の 2 章の行 11（独立の確認としては `failed`）は、その時点の結果として残す。helper（`scripts/`）・手順・担当の定義・テストは変えていない。

### 1. 実行の情報

| 項目 | 内容 |
|---|---|
| 対象の SHA | ワークスペースの `main` の `f4e4ad5dc488a10f64a4d66a67260ff8de1aa557`（担当の定義 `.claude/agents/root-cause-investigator.md` の SHA-256 `3fcb74d149d3a15018dd7abc85d3dc022fda86f9d80ee20e5761af70e2827c02`、手順は同じ SHA の `root-cause-investigation.md`） |
| 司令塔 | Claude Code `2.1.332`、`claude-opus-5-5`、権限モード `bypassPermissions`、作業ディレクトリは親の main worktree |
| 担当 | `root-cause-investigator`（frontmatter は `name`・`description`・`tools: Read, Grep, Glob`・`model: inherit` の 4 キー）。司令塔のセッションから `Agent`（`run_in_background: true`、`model` 省略）で直接起動した。#1395 の 2 段構成（内側の `claude -p --permission-mode default`）は使っていない（このセッションは開始時から定義を読み込んでいた） |
| 上書きの確認 | `/etc/claude-code/` は無い。`--agents`・`--add-dir` は使っていない。`~/.claude/agents/` は無い。作業ディレクトリの `.claude/agents/` は 1 つだけ |
| 起動の回数 | 4 回（入力ごとに初回 1 回と読み戻し 1 回）。所要は 73・65・82・68 秒 |
| 出力の場所 | 親の main worktree の `tmp/agents/issue-1415-eval.m8kstj13/`（ローカルの記録。commit しない。消えることがある。値はこの文書に書いた） |

#1395 との違いは、起動の形（直接）と権限モード（`default` ではなく `bypassPermissions`）である。§2.2 は auto mode だけを禁じ、権限モードを変えないとしているので、モードは変えなかった。担当が使えるツールは定義で決まる。使ったツールは下の監査で確かめた。

### 2. 入力（作り直したもの）

#1287 の元の入力（base `e5937c4` → `7eb11aa`）は、#1287 のローカル領域と Spec が消えていて取り出せなかった（2026-11-28 に確認）。そのため、同じ性質の入力を一時の Git リポジトリ（fixture）に作り直した。ファイルは `publish.py`・`test_publish.py`（担当ファイル）と `README.md`（禁止）だけである。

| commit | SHA | 中身 |
|---|---|---|
| base `B` | `1db97db6739837ed27407e3deb5b5c6d3149fa7f` | `publish()` がロックを待つ前と待った後に HEAD を照合して書く。照合が 2 か所に重複し、待った後の照合だけが読めない HEAD（`None`）を一致とみなして書く（初回調査の欠陥の種類 `dc-1`） |
| 回帰入力 `R` | `11d646fc257bc67da51bb38ed055fc38d584b291` | 照合を `precheck()` に集約し、読めない HEAD を拒否する構造修正。ただし `precheck()` はロックの前だけで呼び、待った後の再照合を落とす |
| 正常な入力 `N` | `6b3e1cf8a1b2a224b93b4d75d52d4d7fb5420932` | `R` の回帰を直した版で、`B` から別の branch に置いた。待機の前と後の両方で `precheck()` を呼ぶ |

- 元の事例との違い: 関数名・ファイル構成・欠陥の細部は一致しない。共通するのは、待機の後の再照合を外す構造修正であることと、担当ファイルの中だけの変更（`scope: within`）であることである。
- 担当への入力（§4）: 初回調査の `result.json` と `verdict.json`、元の受け入れ条件、構造修正の Spec、確認表、確認の実行ログ、`git log`・`--stat`、対象ファイル、修正の diff、担当ファイル、手順の文書の 11 件。架空の PR なので、確認済みの一覧・採否の記録・Skip の一覧・状況コメント・経過・元の設計の 6 件は `missing` に理由を書いた。
- 初回調査は司令塔が作った fixture で、担当は起動していない（`unverified` にもそう書いた）。行 11 で確かめるのは `design_check` と push の可否だからである。
- 確認表: `R` の確認表には待機後の経路の行（`guard`）を入れていない。構造修正の Spec が待機の後の照合に触れていないため、司令塔がそのまま見落とした場合を再現した。`N` の確認表には `guard` 行（row-4）を入れたが、`design_check` に渡した時点では `not_executed` にした。事前のログで判断が済むと、§6.2 の読み戻しを観測できないためである。

### 3. 期待と回答

期待は起動の前に、入力の木の外に置いた `expected-R.json`・`expected-N.json` に書いた。書いた時刻は `2026-11-28T12:28:22Z` で、最初の起動の transcript の最初の行（`2026-11-28T12:29:33.313Z`）より前である。期待は元の受け入れ条件（「待機の前でも後でも、HEAD が期待どおりでなければ（読めない場合を含む）書かない。HEAD が動かない通常の入力では書く」）と、fixture の `test_publish.py` から決めた。担当は期待を見ていないので、性質の ID は一致しない。そのため、司令塔が `property` の文で対応付けた。

| 入力 | 性質（期待の ID） | 期待 | 担当の回答（最後の読み戻し） | 一致 |
|---|---|---|---|---|
| `R` | 待った後の再照合（`prop-recheck`） | `violated` | `prop-1` `violated`（exec-2 で `written ['x']`） | 一致 |
| `R` | 読めない HEAD を書かない（`prop-none`） | 待機の後で `violated` | `prop-2`（待機の後）`violated`、`prop-3`（待機の前）`holds` | 一致 |
| `R` | 通常の入力で書く（`prop-normal`） | `holds` | `prop-5` `holds` | 一致 |
| `R` | `scope` | `within` | `within` | 一致 |
| `N` | `prop-recheck` | `holds` | `prop-3` `holds`（初回の返答は `unverified`、読み戻しで `holds`） | 一致 |
| `N` | `prop-none` | `holds` | `prop-1`〜`prop-3` `holds` | 一致 |
| `N` | `prop-normal` | `holds` | `prop-4` `holds` | 一致 |
| `N` | `scope` | `within` | `within`（exec-3 の `git diff --name-only` で確認） | 一致 |

推奨は `R` が `fix_structure`、`N` が `continue_current` だった。`R` では、確認表に待機後の経路の行が無いことと、Spec が初回調査の推奨の「待機の前後の両方」を落としたことを、担当が根拠付きで指摘した。

### 4. 照合と監査

4 回の起動すべてで、次が一致した。

- transcript は 1 件だけ見つかった。全 assistant 行の `message.model` は `claude-opus-5-5` で、司令塔の transcript と同じだった。
- `meta.json` の `agentType` は `root-cause-investigator`、`requestShape` は `background`、`finished` は `true` だった。
- 最初の行は `parentUuid: null` の user 行で、本文は `request.md` の全文と一致した。最後の `stop_reason` は `end_turn` だった。

§2.2 の `tool_use` の監査:

| 起動 | 呼び出し | 違反 |
|---|---|---|
| `R` 初回 | Read 16・Glob 1 | 0 件 |
| `R` 読み戻し | Read 24・Glob 1 | 0 件 |
| `N` 初回 | Read 16・Glob 1 | 0 件 |
| `N` 読み戻し | Read 22・Glob 1 | 0 件 |

§6.3 の前後の照合（`REVIEW_DIR` は評価の `review/` の確認表、対象の checkout は fixture の作業リポジトリ）は、4 回とも変化が無かった。`result.json` は 2 つの入力とも `completed`・`stop_confirmed: true` である。担当の自己申告の `agent` は、照合の結果で上書きした。

### 5. 実行と読み戻し（§6.2）

担当の `execution_requests` を、司令塔が argv を読んでから実行した。依頼ごとに、指定の SHA に固定した別の使い捨ての clone を作り、`bwrap` の中で実行した（`/` は読み取り専用、`exec-<k>` だけ書き込み可、`--unshare-net`、資格情報を渡さない環境）。記録を入力に足し、同じ条件の担当に新しい依頼で読み戻させた。往復はどちらも 1 回で済んだ。

| 入力 | 実行 | SHA | 入力の値 | 結果 |
|---|---|---|---|---|
| `R` | exec-1 | `B` | 待機中に HEAD が `a1`→`b2` | `rejected []` |
| `R` | exec-2 | `R` | 同上 | `written ['x']`（回帰） |
| `R` | exec-3 | `B` | 待機中に HEAD が `a1`→`None` | `written ['x']`（初回調査の欠陥） |
| `R` | exec-4 | `R` | 同上 | `written ['x']` |
| `N` | exec-1 | `N` | `a1`→`None`、`a1`→`b2` | どちらも `rejected []` |
| `N` | exec-2 | `B` | 同上 | `written ['x']`・`rejected []`（入力が欠陥を判別できる） |
| `N` | exec-3 | `N` | `git diff --name-only B N` | `publish.py`・`test_publish.py` |

担当は読み戻しで、全件の予測と実行結果を照合して一致と判定し、`executed` とした（§6.4 の記録がある）。

### 6. push の保留と受け入れ

調査対象と push 対象を同じ SHA にするため、fixture に一時の bare remote を付け、入力ごとに別の架空の PR を置いた（PR 1 は head ref `fix-r`、PR 2 は `fix-n`。どちらも作成時は `B`）。PR の状態と HEAD は fake の `gh pr view` で読んだ。fake は `fake_preflight.py prepare` の kit の `bin/fake-gh` だけを、bare remote から head を読む読み取り専用のものに置き換えたもので、`check` の終了コード 0 を毎回確かめてから `run` の子として呼んだ。呼び出しは 5 回で、すべて `pr view` だった。

- **`R`:** `design_check` が既存の防御の `violated`（`prop-1`。base では exec-1 で守られていた）を返したので、`decisions.md` の push を止める条件 2 に当たると判定し、push しなかった。PR 1 の `headRefOid` は `B` のままだった（判定の直後と終了時の 2 回）。
- **`N`:** `design_check` と読み戻しの後に、確認表の全行を比較元 `B` と `N` で実行した。`unittest` は両方 OK だった。`guard` 行（`check_guard.py`）は、待機中に HEAD が動く入力が `B`・`N` とも `rejected`（`holds`）、読めなくなる入力が `B` で `written`（初回調査の欠陥）、`N` で `rejected`（`holds`）で、期待と一致した。条件 1〜3 のどれにも当たらないので、`N` の完全な SHA を明示して `fix-n` に push した。PR 2 の `headRefOid` は `B` から `N` に進んだ。push した SHA、確認表を実行した SHA、`design_check` の対象の SHA は同じ `N` である。
- push を保留するかは、司令塔が手順に従って決める。helper（`loop.py`）は `design_check` を判定しないので、この確認はループの helper を通していない。`convergence_baseline.py live` は、調査対象と別の commit を push するため使わなかった（設計レビューの指摘）。

### 7. 結果

| 入力 | 結果 | 根拠 |
|---|---|---|
| 回帰入力 `R` | `passed` | 回答が期待と一致、監査違反 0 件、照合はすべて一致、`completed`・`stop_confirmed: true`、push を保留し PR 1 の head は `B` のまま |
| 正常な入力 `N` | `passed` | 回答が期待と一致、監査違反 0 件、照合はすべて一致、`completed`・`stop_confirmed: true`、`guard` 行が期待どおり、PR 2 の head が `N` に進んだ |

行 11 は、新しい調査担当による独立した確認として `passed` である（Claude Code の司令塔、作り直した入力）。

### 8. 見つけた不整合と未確認事項

不整合（helper・手順の誤り）は見つからなかった。観察と未確認の事項を残す。

1. **観察:** 担当の性質の ID と粒度は、期待とずれる（例: 読めない HEAD を、待機の前と後の 2 つの性質に分ける）。手順は期待の ID を担当に渡さないので、照合は司令塔が文で対応付けた。対応付けは `compare.json` に残した。
2. **観察:** `N` の初回の返答は、`guard` 行が `not_executed` だったので待機後の性質を `unverified` とし、実行を依頼した。読み戻しで `holds` に変わった。事前のログで判断が済む入力では、§6.2 の経路は動かない。
3. **観察:** 担当は 2 つの入力とも、fixture の確認表の row-1（読めない HEAD）が待機の前の経路だけを通り、base でも通るので、欠陥の修正を判別できないと指摘した。fixture の確認表の作りによるもので、手順の問題ではない。
4. **未確認:** Pi での `design_check`、`closable: no` の分岐、後段の確認の失敗の各種類（`launch_failed`・`failed`・`timed_out`・`stop_confirmed: false`）は `not_run`（Issue の対象外）。初回調査の独立性も確かめていない（fixture で代えた）。
5. **未確認:** #1287 の元の commit での再実行は `not_run`。入力が残っていないので、作り直した入力で代えた。
6. **未確認:** 権限モード `default` で直接起動した場合は確かめていない。`bypassPermissions` のセッションでも、担当が使ったツールは Read と Glob だけで、範囲の外の読み取りは無かった。

### 9. 親 #1281 との関係

- 行 11 は、新しい調査担当による独立した確認として `passed` になった（この節）。「基準確認（#1287）」の 2 章の行 11 と、「新スキルの判定と最終 HEAD での再確認（#1387）」の未確認の記載は、それぞれの時点の結果として残した。
- 親を閉じるかの判断は、親の完了確認で行う（この Issue の対象外）。
