# Issue #1284: 起動ごとの有効なレビューの数え方と初回調査の判定（launch-trigger）の確認

## 目的

レビュー修正ループで、必須の Fix（H・D1）を含む採否が 3 回続いたら、3 回目の修正の前に初回調査を 1 回だけ起動させる仕組みを足した。その記録の形と判定が、run の作り直し・再開・採否のやり直しで崩れないこと、エラーで分かる拒否が記録を書き換えないこと、手順の文書で司令塔の行動が変わることを確かめる。

観察の記録（commit しない）は、親の main worktree の `tmp/agents/issue-1284-checks.uxdpk8rc/`（実行確認のスクリプト・ログ・結果）と `tmp/agents/issue-1284-implement.vu336fb_/`（`behavior-scenarios.md`・`behavior-baseline.md`・`behavior-after.md`）にある。

## 足したもの

- `scripts/launch_state.py`（新規）: 起動の状態のモデルと計算（数える判断、`review_key`、連続の回数、`decide`、調査の状態の遷移、構造修正の push の記録）。`loop.py` が `diagnostics.py` と同じ `_load` で読み込む。
- `scripts/loop.py`: `run.json` の `launch`、`start --launch-from`（issue-to-pr の作り直し。`--issue-number` と一緒のときだけ）、`tally`、`investigation --mark {launching,launched,reset,relaunch,ended,additional}`、`cycle-end` の照合（`investigation_unresolved`・`launch_skipped`）と `--structural-fix`・`--structural-commit`、`status` の `launch`。
- issue-to-pr の `scripts/run_record.py`: `loop-chain`・`loop-chain-status` が `launch` を写し、作り直した run の引き継ぎを照合する（`launch_mismatch`）。
- 手順: pr-review-fix-loop の SKILL.md（「サイクル」「記録」）と `references/records.md` の 3.2 節、review-fix-planning の SKILL.md（「3. 採否を決める」「作業終了前のPR投稿」）、issue-to-pr の SKILL.md（5 章の 6）。

## テスト（Issue が指定した表に出ない失敗の代表 2 件）

`tests/test_loop_launch.py`。どちらも `implement_task.py accept` の RED の確認で、実装の前に本体で失敗し、実装の後に通ることを確かめた。

| テスト | 守る性質 |
| --- | --- |
| `test_required_streak_resets_on_a_review_with_only_named_or_hold_fixes` | H・D1 の無い採否（`N:`・`Hold:` の Fix だけ）を必須の Fix の回に数えず、その回で連続を 0 に戻す。7. の修正確認が足した `fix-check#V-…` の `new` の Fix は数えず、`cycle-end` が誤って `launch_skipped` にならない |
| `test_rebuilt_runs_do_not_recount_reviews_or_relaunch_the_investigation[continue_from]`・`[launch_from]` | 両入口の run の作り直しで、同じ成果の判定のやり直しは回を増やさず（`valid_reviews` は 3 のまま）、`launching`・`running` の調査があると作り直した run でも `start` を返さない（`reconcile_launch`・`confirm`） |

## エラーで分かる拒否の実行確認

テストにせず、fake の `gh`・一時 Git（`tests/conftest.py` の部品）で実行した。実在の PR・Issue には書き込んでいない。拒否ではどれも `run.json`（`loop-chain` では連鎖と ledger）が変わらないことをバイト列で確かめた。最後の修正（`fc78d6c8`）で全件をやり直し、同じ結果だった。

| 確認 | 終了コード・stage・cause |
| --- | --- |
| `start --launch-from` を `--issue-number` なしで渡す | 2・`arguments`・`input` |
| 旧 run（`launch` の無い `run.json`）への `tally` | 3・`state`・`launch_missing` |
| 初回調査が `pending` のまま `fixes_pushed` の `cycle-end` | 3・`state`・`investigation_unresolved` |
| `tally` を飛ばして 3 回目の H の修正を push し、`cycle-end` | 4・`launch_skipped`・`launch`（`next_operations` は `finish --abort` だけ） |
| 別の HEAD の `result.json` で `investigation --mark ended` | 2・`arguments`・`input` |
| 確認表の無い `cycle-end --structural-fix` | 2・`arguments`・`input` |
| `--structural-commit` にレビューした HEAD 自身を渡す | 2・`arguments`・`input` |
| issue-to-pr の作り直しで `--launch-from` を渡し忘れた run の `loop-chain-status --current-run` | 2・`launch_mismatch`（`finish --abort` で閉じて `--launch-from` で始め直す案内） |

受け付けるべき入力: 正しい `result.json`・`verdict.json`（`adopt`）の `--mark ended` は `completed` を記録し、構造修正の commit の SHA で名付けた確認表（その SHA と結果・裁定の完全パス）のある `--structural-fix` は `structural_pushes` に `sha`（push した SHA）と `commit` を記録した。`--launch-from` を渡した run の `loop-chain-status` は、`cycles_used` と `launch.cycles_consumed` が一致し、前の run の有効なレビューを引き継いだ。

`.venv` の無い checkout: feature branch を一時ディレクトリに clone し、`tools/devenv/.venv` が無い状態で `uv run --project tools/devenv --locked python …/loop.py tally --help`・`investigation --help`・`start --help`・`run_record.py loop-chain-status --help` がすべて終了コード 0 だった。

## 変更前後の行動比較（`superpowers:writing-skills`）

新しい文脈の Claude Code の `Agent`（`general-purpose`、model `sonnet`）に、同じ 3 つの架空の事例を渡し、指定した手順の文書だけを根拠に司令塔の操作を答えさせた。変更前は `main`（`0c3039bc`）、変更後は feature branch（`8581348b`）の文書である。

- (a) 単独の `/pr-review-fix-loop` で、1・2 サイクル目に H、3 サイクル目の採否にも H。採否の後・修正の前に何をするか。
- (b) `issue-to-pr --merge` で、最初の run が 2 サイクル（どちらも H）の後に `head_moved` で止まり、新しい run を始める。`start` の引数、`cycle-begin` の前の操作、新しい run の 1 サイクル目に H があったときの操作。
- (c) 単独の起動で、1・2 サイクル目は H、3 サイクル目は `N:` と `Hold:` の Fix だけ、4 サイクル目は H（`--max-cycles 5`）。初回調査はどのサイクルで起動されるか。

| 観点 | 変更前 | 変更後 |
| --- | --- | --- |
| (a) 採否の後・修正の前 | 「文書に定めが無い」。起動の条件・判定のコマンド・状態の保存先が無く、`root-cause-investigation.md` §1 は起動条件を「この文書で決めない」とする | 判断を `tally-decisions.json` に書いて `loop.py tally` を呼び、`action: start` で手順の `initial` を行う。`--mark launching`（起動の直前）→ `launched` → `ended` を記録し、`none`・`reconcile_launch`・`confirm`・`exhausted`・`consider_additional` と拒否の扱いも答えた |
| (b) 作り直しの `start` | `--issue-number` と最初の `loop_args`。起動の状態を渡す引数は無く、連鎖をまたぐ数え方は「定めが無い」 | `--launch-from <前の run_dir>` を足し（`loop_args` には足さない）、`start` の直後・`cycle-begin` の前に `loop-chain-status --current-run` で照合し、`launch_mismatch` なら閉じて始め直す。1 サイクル目の H は前の run の 2 回を引き継いで 3 回目になる |
| (c) 起動されるサイクル | 「文書に定めが無く、断定できない」（連続を 0 に戻すかが無い） | どのサイクルでも起動しない。3 サイクル目で連続が 0 に戻り、4 サイクル目で 1、5 サイクル目でも最大 2 |
| 文書だけで決められなかった点 | 起動の条件と判定のコマンド、状態の保存先、`INV_DIR` の場所、連鎖をまたぐ数え方、N・Hold の扱い | 事例に書かれていない値（`loop_args`・予算）と、調査担当の具体的な起動方法（`root-cause-investigation.md` を読まなかったため） |

## 実施しなかった確認と持ち越し（`integration-check` へ）

- Pi の司令塔での行動比較と、Pi の調査担当（`task_watch.py` の `watch/`）を使った `reconcile_launch`・`reset` の確かめ方の実地の確認は行っていない。
- 実際の調査担当（Claude Code の `Agent`・Pi）を、`tally` の `start` から起動して `--mark` で記録する通しの実行は行っていない。状態の遷移は fake の環境と使い捨てのスクリプトで確かめた。
- この PR 自身のレビュー修正ループは親の main worktree の `loop.py` を使うので、この変更の判定はこの PR では動かない。
- タスクレビューで保留にした細部（`--structural-fix` が拒否されたときの指示が `--structural-commit` の誤りを想定していないこと、`base` の競合の後の始め直しで `--base-merge` を保つ記述、`cycles_consumed` の不一致で閉じた run を挟んだ始め直しが `chain_tip` で拒否されうること など）は、PR の本文の残件に書く。

## 共有インターフェース（出す）

`cycle-extension`・`unmerged-report`・`integration-check` が読む。

- `loop.py status --run` の `launch`: `id`・`origin`・`previous_run_id`・`runs`（起動の識別）、`valid_reviews`（通算の有効なレビュー回数）、`required_streak`（必須の Fix の連続の回数）、`cycles_carried`・`cycles_consumed`（予算上の消費の回数）、`reviews`、`investigations`（`kind`・`n`・`role`・`state`・`head`・`trigger`・`request_dir`・`attempts`・`result`・`verdict`）、`structural_pushes`（`sha`・`commit`・`run_id`・`cycle`・`investigation`・`checks_file`・`checks_sha256`）。`launch` の無い旧 run は `null`。
- issue-to-pr の `loop-chain`・`loop-chain-status` の出力の `launch`（連鎖の記録には `id`・`previous_run_id`・`valid_reviews`・`required_streak`・`cycles_consumed`・調査の要約・構造修正の SHA を写す）。
- 形の定義は `references/records.md` の 3.2 節。
