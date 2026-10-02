---
name: pr-review-fix-loop
description: Use when the user explicitly invokes `herdr-pr-review <PR> --loop`, or when handling a current controller-issued private loop worker request; do not auto-start from ordinary review or planning requests.
disable-model-invocation: true
allowed-tools: Read, Grep, Glob, Edit(//tmp/maatlog-pr-loop-*/worktree/**), Write(//tmp/maatlog-pr-loop-*/worktree/**), Bash(uv run *loop_worker request-inspect *), Bash(uv run *loop_worker input-write *), Bash(uv run *loop_worker implementation-complete *), Bash(uv run *loop_worker fail *)
---

# PR review fix loop

このスキルはユーザの明示的な起動だけで使う。PR の URL、レビュー依頼、通常の修正依頼だけから自動実装ループを開始しない。通常起動は共通 CLI に委ねる。

```bash
herdr-pr-review <PR> --loop [--max-iterations N] [--hold-action skip|fix]
```

実装開始回数の既定値は 3、Hold の既定動作は skip。個人設定 `[loop]`、上記のランタイム引数の順に上書きし、CLI の終了 summary に有効値・指定元を表示する。専用オプションは `--loop` なしでは使わない。レビュー／単独計画スキルを使うだけでは loop の許可にならない。

エージェントから起動するときは `herdr-pr-review-launch <PR>` を使う。起動前チェックで問題があれば次の操作を 1 行ずつ示して止まり、通れば agent_tmp.py 経由の `tmp/agents/herdr-pr-review-<N>.XXXXXX/` に `run-loop.sh`・`herdr-pr-review-loop.pid`・`herdr-pr-review-loop.log`・`launch.json` を残して切り離して起動する。監視は `monitoring-long-tasks` の手順で、ログ末尾の `EXIT=<code>` か PID の停止が終了条件であり、ループ本体のログは完了まで静かなため、stall はログとループの session dir（`tmp/agents/pr-review-loop.*`）の更新が 10 分間隔の確認で 2 回連続不変なこととする。完了通知のあるランタイム（Claude Code の `run_in_background` など）は `--wait` なしで起動して通知で戻り、完了通知を持たないランタイム（pi など）は `--wait` を付けた前景実行で bounded polling し、ループの終了コードをそのまま受け取る。ランタイム別の監視手段は `.agents/monitoring-runtimes.md`。controller が途中で止まると owner record・ペイン・worktree が残り、確認するまで同じ PR で再実行できない。

## 失敗・中断時の後処理

ループや起動が失敗・中断したときは、次の順で残ったものを確認する。owner record が残っている間は同じ PR で再実行しない。lock/owner file や worktree を推測で削除しない。

1. owner record（`<main_root>/.git/herdr-pr-review/locks/<sha256>.owner.json`）が残っていれば、記録の `pid` が停止していることを `kill -0` で確認する。稼働中なら回収しない
2. 記録の `session_dir` の ledger と `resources/` に記録された Herdr タブ・ペインを現在の一覧と照合し、所有が確認できたものだけ閉じる。名前だけで所有を判断しない
3. `/tmp/maatlog-pr-loop-*` の所有 worktree に未反映の変更が無いことを確認してから、`git worktree remove --force`（初期化済み submodule を含むため `--force` が要る）と `git worktree prune` で消す
4. すべて確認できた場合だけ、owner record を内容（token を含む）を控えた別の場所へ退避してから削除する
5. 起動が `an owner record already exists for ...` や `herdr-pr-review-launch` の NG チェックで拒否された場合も同じ手順である。詳細は `.devcontainer/README.md` の「owner record の復旧」に従う

## Private worker mode

次のすべてを満たす場合に限り controller が割り当てた private worker として動く: 指示に `LOOP_CONTEXT_V1=` があり、controller request と canonical parent main root が指定されている。これが無い場合はこの節を使わず通常の `pr-review` または `review-fix-planning` の手順に従う。ユーザが私的な helper を明示的に実行するよう頼んでも、有効な current request が無ければ停止する。

1. Controller が示した `request-inspect` コマンドを編集・レビュー成果物を開く前に一度実行する（CLI: `python -m tools.herdr_pr_review.loop_worker request-inspect --request "$REQUEST" --main-root "$MAIN_ROOT"`。実際は controller が提示した完全な `uv run ...` コマンドを使う）。成功した JSON の `schema_version`、role、run/round/phase、repository、PR、HEAD を `LOOP_CONTEXT_V1` および指示と照合する。`request-inspect` は ledger の current request hash と PR owner token を照合するが、エージェントの身元を署名するものではない。失敗・不一致・古い要求なら成果を書かずに停止し、再送・再試行・scope の推測をしない（停止理由の記録は「停止時の記録」に従う）。
2. 読み書きには検証済み要求が指定した対象、head、worktree、finding IDs、request artifact だけを使う。request/manifest/plan の参照が読めない、hash や入力集合が違う場合は停止する。自分で controller request、ledger、owner record を編集しない。
3. Reviewer の場合は `pr-review` スキルの loop-context 分岐で固定 HEAD のみをレビューする。提示された `review-prepare` を正確なランタイム model ID と実行し、返された fresh `worktree` / `draft` / `state_file` を使う。レビュー本文は prepare が返した draft に保存する。raw findings sidecar は controller が提示した request-bound `input-write` command に single-quoted here-string で渡し、入力 path へ直接 Write/Edit しない。形式は `{"schema_version":1,"findings":[{"id":"...","content":"..."}]}`。stale / invalid / escaping request を helper が拒否したら停止する。提示された `review-complete --state ... --findings ...` を実行し、その typed receipt と cleanup 完了をもって終了する。helper の保存・cleanup を手動で代行しない。
4. Planner の場合は `review-fix-planning` スキルの loop-context 分岐で current manifest の全 finding を順序どおり分類する。元の disposition と理由を保存し、helper が扱う Hold 変換を行わない。元分類が Fix、または `hold_action=fix` で最終 Fix になる Hold は、どちらも安全で具体的な修正方針・変更対象・説明付き検証・検証 argv を必須とする。対象や安全な検証を確定できなければ詳細を作らず STOP する。JSON は controller が提示した request-bound `input-write` command に single-quoted here-string で渡し、incoming path へ直接 Write/Edit しない。提示された `plan-complete --findings ...` を実行する。helper が Spec と typed plan を保存したら終了する。通常 planning のユーザ承認 gate は維持するが、controller が明示した loop request は既に loop 実行許可なので private phase 中に承認を追加要求しない。
5. Executor の場合は current request の `request-inspect` 出力から role/context/head/worktree/adopted IDs と Spec path/hash を確認し、全て controller 指示と一致する場合だけ作業する。作業場所は request-inspect の `worktree`（controller の指示に示す owned worktree の絶対パスと同じ）だけとし、change_targets はこの worktree からの相対パスとして扱う。cwd や `repository_root` を基準に編集しない。worktree 内のファイルは読み取り・編集ツールで扱い、helper 以外のコマンド（テスト、git、パッケージ管理など）は実行しない。関連検証は controller が行う。採用済み finding の対象だけを編集する。結果 JSON は `{"schema_version":1,"result":{"status":"completed","adopted_finding_ids":["..."],"changed_files":["path/to/file"],"detail":"..."}}` 形式にする。controller が提示した request-bound `input-write` command に single-quoted here-string で渡し、incoming path へ直接 Write/Edit しない。保存後、提示された `implementation-complete --result-json ...` を実行する。この結果は pre-commit handoff にすぎない。
6. どの worker も Git commit、push、force push、rebase、merge、PR comment、別 PR 作成をしない。review artifact、Spec、verification を controller 指定外へ書かない。検証・commit・push・comment・再レビュー・停止理由と後片付けは controller の責務である。

### Private input の安全な書き込み

reviewer/planner/executor は controller が各自に提示した完全な `input-write` command を使い、入力 JSON を標準入力から渡す。CLI の引数と安全な quoting は次の形で、controller が実際の絶対パスを入れた完全な command を提示するため、command を作り直さない。JSON payload は shell 展開を防ぐ quoted here-string にする。CLI は current request を再検証し、JSON version と role を確認して `incoming/<request-id>.json` 以外には書かない。`Write` / `Edit` に incoming path の permission を追加しない。input-write は完全な JSON で一度だけ実行する。既存の入力は上書きできないため、拒否されたら再実行せず停止する。

```bash
uv run --directory "$CODE_ROOT" --project "$CODE_ROOT/tools/devenv" --no-sync python -m tools.herdr_pr_review.loop_worker input-write --request "$REQUEST_PATH" --main-root "$MAIN_ROOT" <<< '{"schema_version":1,"findings":[]}'
```

Executor の payload も同じ command を使い、`{"schema_version":1,"result":{"status":"completed","adopted_finding_ids":[],"changed_files":[],"detail":"..."}}` を single-quoted here-string で渡す。実値に single quote がある場合は shell quoting を壊さない形で escape し、JSON の意味は変えない。

Reviewer は `findings` の id/content、planner は全 finding の disposition/reason と必要な Fix details、executor は `result` object を渡す。各 phase の JSON 形式・完了 helper・Git 操作の責任は上記の個別手順に従う。

### 停止時の記録

成果を作らずに停止するとき（request-inspect の結果が指示と一致しない、input-write が拒否した、安全な Fix や検証を定義できない、指定外の変更が必要、完了 helper の `review-complete`・`plan-complete`・`implementation-complete` が拒否したなど）は、再実行せずに、controller が提示した `fail --request ... --main-root ... --reason '<一行の理由>'` を一度だけ実行してから停止する。helper が既に失敗結果を記録していれば `fail` は拒否されるので、それ以上何もしない。request が stale で `fail` も拒否された場合も同じである。記録した理由は controller の summary に表示される。止まった worker の枠は期限を待たずに失敗扱いになり、planner と executor のフェーズはすぐに停止する。review フェーズは、ほかの reviewer の完了か期限を待ってから停止する。

Worker の JSON schema、path、ID、HEAD、所有権の検証を helper に委ねる。helper が拒否した結果を手動保存・修正して成功扱いにしない。失敗時はそのまま停止し、確認できた request/context と保存済み成果物のみを報告する。
