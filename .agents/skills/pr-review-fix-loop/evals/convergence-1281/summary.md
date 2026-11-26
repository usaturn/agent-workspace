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
