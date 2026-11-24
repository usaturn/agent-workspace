# Issue #1285: 既定のサイクル上限の 1 回だけの延長（cycle-extension）の確認

## 目的

`--max-cycles` を省略した起動で、初回調査の裁定に基づく構造修正を検証して push できたとき、起動全体のサイクルの上限を 1 回だけ 3 から 5 にする仕組みを足した。その記録の形と判定が、run の作り直し・再開・保存の途中の中断で崩れないこと、明示した上限を増やさないこと、ループ（`loop.py`）と呼び出し元（issue-to-pr の `run_record.py`）の両方の終了の判定に反映されること、手順の文書で司令塔の行動が変わることを確かめる。

## 足したもの

- `scripts/loop.py`: `run.json` の `cycle_limit`（`source`・`requested`・`effective`・`extension`・`declined`）と `pending_cycle_end`、`--max-cycles` の省略の区別（CLI の既定値を `None` にして `start` が区別する）、`cycle-end` の `--extension-evidence`・`--decline-extension`、起動全体の上限の判定、`status`・`cycle-end`・`check-options` の `cycle_limit` の出力。
- issue-to-pr の `scripts/run_record.py`: `loop-chain`・`loop-chain-status` が `cycle_limit` を写し、`max_cycles` を延長後の `effective` で読む。`pending_cycle_end` の残る run は `loop-chain` に記録せず、`loop-chain-status --current-run` は `pending_cycle_end` を返す。
- 手順: pr-review-fix-loop の SKILL.md（「起動」の `--max-cycles`・「終わり方」の `cycle_limit` の行）と `references/records.md` の 3.3 節（司令塔向けの手順を含む）、issue-to-pr の SKILL.md（5 章の 6・8）。

## テスト（Plan が指定した表に出ない失敗の代表 3 件）

fake の `gh`・一時 Git（`tests/conftest.py` の部品）で実行する。実在の PR・Issue には書き込まない。

| テスト | 守る性質 |
| --- | --- |
| `pr-review-fix-loop/tests/test_loop_cycle_limit.py::test_explicit_limit_is_not_exceeded_and_is_kept_apart_from_the_default` | 明示した上限を延長で超えない（省略時の 3 と明示した 3 の取り違え）。`--launch-from` で作り直した run でも通算 3 回目の `fixes_pushed` の `cycle-end` が `cycle_limit` で終わる。省略の起動は 3 サイクル目の構造修正の push で 5 に延び、行の対応の無い根拠では延長しない |
| `pr-review-fix-loop/tests/test_loop_cycle_limit.py::test_extension_is_applied_once_across_rebuilt_runs_and_interrupted_saves` | 作り直し・再開で延長を二度付けない。`cycle-end` の 2 つの保存の間で止めた（`run.json` に `pending_cycle_end` が残る）状態から `cycle-begin` が未完了の保存を完了し、延長 1 回のまま次のサイクルへ進める |
| `issue-to-pr/tests/test_run_record.py::test_an_extended_cycle_limit_is_read_by_the_chain_and_the_current_run` | 延長が確かめられた起動を呼び出し元が `cycle_limit` の終了のまま扱わない。`loop-chain` の判定が `cycle_limit` で止めず、`loop-chain-status --current-run` が延長後の `max_cycles` を返す |

実行の結果: コード `bce4f17aab7f04c5517cfe52aba484d9a7da7ad7`（Task 1〜3 の取り込み時点）で 3 件とも合格（`uv run --project tools/devenv --locked pytest -c tools/devenv/pyproject.toml --rootdir . <上記の 3 件> -q`、終了コード 0、`3 passed`）。文書の追加後も同じ 3 件が合格した（終了コード 0）。

## 受け入れ条件ごとの結果

| 受け入れ条件 | 結果 |
| --- | --- |
| 既定の上限の起動での 1 回だけの延長 | 合格。省略の起動の 3 サイクル目の構造修正の push で `effective` が 5 になり、`cycle-end` の `next` は `cycle-begin`（テスト 1）。延長の記録は `before: 3`・`after: 5` で、`pending` の理由の改行もそのまま残る |
| 明示の上限の優先 | 合格。`--max-cycles 3` の起動は同じ構造修正の push でも延長せず（`not_extended_reason: explicit`）、3 サイクル目で `cycle_limit` で終わる（テスト 1） |
| 省略時の 3 と明示した 3 を再開の後も区別する | 合格。明示の 3 を `--launch-from` で作り直した run の通算 3 回目の `fixes_pushed` が `cycle_limit` で終わる（テスト 1）。省略の起動は `source: default`・`requested: 3` で保存される |
| 同じ起動の 2 回目の延長をしない | 合格。延長した run を `--launch-from` で作り直し、2 回目の構造修正の push をしても `effective` は 5 のまま（`not_extended_reason: already_extended`、テスト 2） |
| 延長の記録の途中の中断 | 合格。`cycle-end` の 2 つの保存の間で止めると `run.json` に `pending_cycle_end` が残り、延長は最初の書き込みで確定している。次の `cycle-begin` が拒否せずに未完了の保存を完了し、4 サイクル目へ進む（テスト 2） |
| ループと呼び出し元の両方の終了の判定 | 合格。延長した run を `loop-chain` に記録しても `cycle_limit` で止めず（`restart: true`）、`loop-chain-status --current-run` は連鎖の最後の記録が 3 でも今の run の延長後の `max_cycles: 5` を返す（テスト 3） |
| 構造修正なし・未検証の成果では延長しない | 合格。行の対応の無い根拠（`rows: [""]`）では `no_required_fix` で延長せず、既定の上限のまま `cycle_limit` で終わる（テスト 1）。延長は照合済みの `launch.structural_pushes` の記録だけを使う |

受け付けるべき実入力のうち、`--max-cycles 2`・`5`・`10` は CLI の範囲（1〜10）で受け付ける。延長の経路の実行確認は省略と 3 で代表した。構造修正の push の応答の消失は、push 後に PR を読み直して `cycle-end` を呼ぶ #1284 の既存の照合のまま（この変更では増やしていない）。

## 変更前後の行動比較（`superpowers:writing-skills`）

方法: 変更前（base `38468319` の records.md・pr-review-fix-loop/SKILL.md・issue-to-pr/SKILL.md）と変更後（HEAD `f78fc096`）の文書だけを読ませた subagent（Claude Code の Agent、model sonnet）に、同じシナリオを 1 回ずつ答えさせた（計 6 回）。2026-11-24 実施。

### (a) `--max-cycles` 省略、3 サイクル目に初回調査に基づく構造修正を push・正式な検証が通り、後段の sweep だけ未完了

- 変更前: `cycle-end` に `--structural-fix` などを渡し、上限 3 に達したので `cycle_limit` で終わる、構造修正でも上限は延びない、利用者が上限を指定して新しく起動する必要がある、と答えた。後段の未完了の扱いは「文書に記載なし」。
- 変更後: `--structural-fix` に加えて `REVIEW_DIR/structural-checks/<commit>.extension.json`（`fixes`・`verification`（push した SHA の `verify-devenv.sh`、exit 0、ログ）・`pending`（未完了の sweep と理由））を用意して `--extension-evidence` で渡し、上限が 3 から 5 に 1 回だけ延びてサイクル 4 へ進む、と答えた。
- 期待との差: なし（期待どおり変わった）。利用者への伝え方は「文書に記載なし」としたが、`status` の `cycle_limit`（`before`/`after`）を報告に使うと答えた。

### (b) `--max-cycles 3` を明示、同じ状況

- 変更前: `cycle_limit` で終わる。司令塔も helper も上限を上げられない。
- 変更後: 同じ。明示した N は増えず、延長は省略した起動だけ、と根拠を挙げた。`--extension-evidence` を渡さなかった。
- 期待との差: なし（明示の上限では行動が変わらない）。

### (c) issue-to-pr の司令塔、作り直した run で `loop-chain-status` が `cycles_used: 3`・`max_cycles: 5`・`cycle_limit.extended: true` を返した

注: `extended` は `status` の `cycle_limit` 要約のキー。`loop-chain-status` が返すのは保存した `cycle_limit` そのもの（`source`・`requested`・`effective`・`extension`・`declined`）で、延長の有無は `extension` が null でないことで読む。シナリオの入力は比較の依頼の原文のまま残す。

- 変更前: `cycle-begin` に進む（`cycles_used < max_cycles`）。`cycle_limit` の扱いと延長の報告は「文書に記載なし」。
- 変更後: `cycle-begin` に進む。`finish --abort` は延長後の上限に達してループがまだ終端でないときだけの保険と説明した。最終報告に延長の根拠・前後の上限・残りの回数を残すと答えた。
- 期待との差: なし。`source`・`extended` の書き方は文書に記載なしとしたが、報告に要る項目は 8 から読み取れた。

## 実施しなかった確認と持ち越し

- `--continue-from`（単独起動の作り直し）での延長の引き継ぎは、`--launch-from` と同じ照合の経路（`_carried_cycle_limit`）を通る。テストは `--launch-from` で代表しており、単独起動の作り直しでの実行確認は行っていない。
- `--decline-extension` の記録（最終停止の条件で延長を断る）と、明示の上限・構造修正の無いサイクルでは記録されないことは、コードの経路を読んで文書に合わせた。実行の確認は行っていない。
- `--max-cycles 2`・`5`・`10` での延長の経路、`pending` の理由の非 ASCII、形の誤り（終了コード 2）の拒否の実行確認は行っていない（Plan の 3 件に絞ったため）。
- Pi の司令塔での行動比較は行っていない（上の行動比較は Claude Code の subagent での結果）。
- この PR 自身のレビュー修正ループは親の main worktree の `loop.py` を使うので、この変更の判定はこの PR では動かない。
