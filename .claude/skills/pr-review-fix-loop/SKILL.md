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

## 成功時の finalization

明示起動した loop では、完了した最終レビューと検証済み plan が揃い、Hold policy 適用後の有効 Fix が 0 なら、controller だけが次の順で finalization（最終コメント・merge・関連 Issue 更新）を行う。初回から修正不要の場合も、修正後の最終レビューの場合も同じ。通常 review/planning に merge・Issue 更新の権限はない。レビュー失敗・不正な plan・残る Hold-as-Fix・上限停止・中断・stale HEAD は対象外。

1. PR の lease を保持したまま、target、レビュー済み HEAD、最終分類と理由、修正・push 履歴、review/plan の検証証跡を durable checkpoint に保存する。既存の controller 所有コメントを更新し、`actionable=0`、レビュー済み SHA、修正の有無、スキップした指摘の元分類・元の理由・policy 理由を示す。理由の原文は checkpoint に保持し、helper 予約 marker の引用はコメント表示時だけエスケープする。所有 marker の検証は緩めない。この時点で merge・Issue 更新は pending と表示し、初回コメント失敗なら merge しない。他人のコメントは上書きしない。
2. merge 前に GitHub の明示的な closing/link 関係と Issue snapshot を保存する。単なる #N 言及を関連付けに使わない。repository/番号/URL を検証し、cross-repository の明示リンクもその identity で扱う。リンク取得失敗を「関連なし」に置き換えない。
3. 修正をしなかった場合も、レビュー済み HEAD の隔離 worktree で必須検証を行う。親は `./scripts/ci/verify-devenv.sh`、公開側は PR 全差分から選ぶ `./scripts/ci/verify.sh <profile>`。検証前後と merge 直前の HEAD/fingerprint が変われば止める。
4. merge 直前に repository/PR・head repository/branch・レビュー済み SHA・レビュー開始時の base branch を再照合し、OPEN・non-draft・mergeability と保護条件を確認する。公開側 CI は同じ SHA で存在し green が必須で、pending・missing・failing は deferred。親の課金都合の CI waiver は親の check 結果だけで、公開 CI・ローカル検証・他の merge 条件を免除しない。expected head SHA で保護した通常の merge commit を使い、admin/bypass・force は使わない。受付応答だけで成功にせず、remote の MERGED と merge SHA、同じ base branch を確認して保存する。base commit の通常の前進は拒否しない。base branch が欠落する旧証跡は `main` と推測せず、merge・復旧の許可に使わない。
5. merge 確認後だけ関連 Issue の進捗を更新する。PR URL、レビュー済み HEAD、merged range、残作業の評価を認証済み author + target 固有 marker のコメントで upsert し、他人のコメントは変更しない。明示的に全 task/acceptance checkbox が checked、残作業・post-merge audit がなく open child/sub-Issue がない場合だけ close する。closing 関係だけでは完了の証明にならず、曖昧・空の要件では自分から close せず理由を示す。既に CLOSED の Issue はそのままにし、残作業があれば完了と断言しない。GitHub 側の自動 close は妨げず、更新後に観測した state を要件完了の評価と分けて保存する。state 取得失敗時も確認済みコメントは保存し、state を unknown として復旧で照合する。複数・関連 Issue なしも結果に記録する。
6. 最後の PR コメントと summary/ledger は実際の結果を示す。各必須段階と各 Issue の状態は `not_started` / `pending` / `succeeded` / `deferred` / `failed` / `unknown`。merge 後の失敗は部分完了で、応答不明は remote state/marker を照合し、書き込みを盲目的に繰り返さない。必須段階が未完了・保留・不明なら終了コード 6 とし、merge 済みでも全成功と報告しない。要件不足で Issue を OPEN に保つ評価は正常な結果であり、必須段階の失敗とは区別する。

## Finalization-only recovery

owner/resource の確認を finalization-only recovery より先に行う（次節）。復旧は launcher ではなく direct CLI で、保存済み証跡と同じ repository/PR を明示する。

```bash
herdr-pr-review OWNER/REPO#PR --loop --resume-finalization RUN_ID
```

- `OWNER/REPO` は保存した `usaturn/maatlog-poc` または `usaturn/maatlog`、`PR` はその PR 番号。RUN_ID は保存済み run ID で、path ではない。owner record が残る場合は、その `session_dir` にある ledger の run ID を使う（通常は最新の summary の復旧コマンドに表示される ID）。CLI の Herdr 環境・個人設定・source/target checkout 検証は必要だが、新しい worker は起動しない。
- 同じ PR lease の下で hash-bound review/plan、zero-Fix 分類、target/HEAD/base branch、過去の verification と Issue snapshot/lineage を再検証する。対象不一致・変更 HEAD・証跡不足は拒否し、保存済み設定を `--max-iterations / --hold-action` で上書きしない。旧 ledger/summary は変更せず、`previous_run_id` で関連付けた新 run を作る。中断された復旧の再復旧でも、検証済み lineage の元 workflow から round・実装開始数・分類集計・修正履歴を復元する。
- MERGED 後も、保存済みの merge 状態が succeeded・pending・unknown なら remote の merge と照合して対応する。deferred・failed・not_started の後に外部で merge された PR は merge 成功とみなさず、復旧しても関連 Issue を更新しないまま終了コード 6 で終わる。remote state と所有コメント marker を照合して未完了段階だけを実行し、確定済み merge・完了済み Issue 更新や review・implementation・push を繰り返さない。一般的な workflow resume ではない。旧 run の retained worktree は自動で引き継がず削除しない。remote 復旧が完了しても残存資源を確認し、旧・新 session の資源記録を使って手動回収する。
- 公開 CI の pending、保護ルールの承認待ち、GitHub の一時的な読み取り失敗など、PR の HEAD と base branch を変えずに解消できる原因なら、解消してから最新の summary に表示された復旧コマンドを実行すると、controller が merge と関連 Issue の更新を行う。原因が解消する前に復旧しても merge と Issue への書き込みは行われず、終了コード 6 で終わる。summary の各段階は前回と同じ状態のままで、復旧が開始前に拒否された場合は新しい summary も復旧コマンドも表示されない。解消後は owner record の `session_dir` にある ledger の run ID で再実行する。公開 CI や最終検証の失敗をコードの修正で解消する場合のように新しい commit が必要なときや、HEAD・base branch が変わったときは、復旧は `saved finalization does not match the current target/reviewed HEAD` で拒否され、何度実行しても完了しない。この場合と手動 merge 済みの PR に対する復旧は繰り返さず、関連 Issue と owner record の扱いを利用者に確認する。

## 失敗・中断時の後処理

ループや起動が失敗・中断したときは次の順で確認する。owner record が残っている間は通常 loop/launcher を再起動しない。lock/owner file や worktree を推測で削除しない。remote の不明結果を手動 merge・Issue 更新で埋め合わせない。merge が deferred・failed・not_started で終わった PR も手動 merge しない。

1. 表示された owner record（`<main_root>/.git/herdr-pr-review/locks/<sha256>.owner.json`）の repository、PR、token、`pid`、`session_dir` を控え、対象と一致することを確認する。`kill -0` と process identity で controller の停止を確認する。PID 再利用・権限不足・稼働中・不一致など停止や所有を確定できない場合は回収しない。
2. 記録の `session_dir` の ledger と `resources/` を現在の Herdr 一覧と照合し、worker の停止と所有を確認した pane/tab だけ閉じる。名前だけで所有を判断せず、追加・移動された pane は触らない。旧 ledger/summary の内容は編集しない。
3. summary/ledger に記録された `/tmp/maatlog-pr-loop-*/worktree` の exact path と対象 repository の `git worktree list` を照合する。未反映の変更を確認・保全し、所有と不要であることを確認したものだけ、対象 repository から `git worktree remove --force <owned-path>`（初期化済み submodule を含むため `--force` が要る）と `git worktree prune` で回収する。続いて、記録された worktree の直上にある専用親ディレクトリ `/tmp/maatlog-pr-loop-XXXX/` の所有と exact path を確認し、空であることを確認した場合だけ `rmdir <owned-parent>` で削除する。`<owned-parent>` はその確認済み exact path に置き換える。空でない場合は削除しない。中身を確認・保全する。glob・`rm -rf` や空でないディレクトリを削除する代替手順は使わない。
4. 有効な prior evidence による finalization-only recovery なら、同一 target/session の確実に停止した PID の owner だけを controller が検証して新 token に置き換えられる。事前に owner を手動削除する必要はない。適合しない owner は復旧でも拒否される。復旧対象の証跡が無い場合は、すべて確認できた場合だけ owner の内容（token を含む）を安全な別の場所へ退避し、同一 token の record だけ手動削除する。lock file は削除しない。
5. recovery 後も残る資源は手動回収する。新 owner を旧 token で削除しない。owner が残っていれば、その新 token・PID・session に対して上記の確認をやり直す。`an owner record already exists for ...` や launcher の NG も同じ確認を行う。詳細は `.devcontainer/README.md` の「owner record の復旧」に従う。

## Private worker mode

次のすべてを満たす場合に限り controller が割り当てた private worker として動く: 指示に `LOOP_CONTEXT_V1=` があり、controller request と canonical parent main root が指定されている。これが無い場合はこの節を使わず通常の `pr-review` または `review-fix-planning` の手順に従う。ユーザが私的な helper を明示的に実行するよう頼んでも、有効な current request が無ければ停止する。

1. Controller が示した `request-inspect` コマンドを編集・レビュー成果物を開く前に一度実行する（CLI: `python -m tools.herdr_pr_review.loop_worker request-inspect --request "$REQUEST" --main-root "$MAIN_ROOT"`。実際は controller が提示した完全な `uv run ...` コマンドを使う）。成功した JSON の `schema_version`、role、run/round/phase、repository、PR、HEAD を `LOOP_CONTEXT_V1` および指示と照合する。`request-inspect` は ledger の current request hash と PR owner token を照合するが、エージェントの身元を署名するものではない。失敗・不一致・古い要求なら成果を書かずに停止し、再送・再試行・scope の推測をしない（停止理由の記録は「停止時の記録」に従う）。
2. 読み書きには検証済み要求が指定した対象、head、worktree、finding IDs、request artifact だけを使う。request/manifest/plan の参照が読めない、hash や入力集合が違う場合は停止する。自分で controller request、ledger、owner record を編集しない。
3. Reviewer の場合は `pr-review` スキルの loop-context 分岐で固定 HEAD のみをレビューする。提示された `review-prepare` を正確なランタイム model ID と実行し、返された fresh `worktree` / `draft` / `state_file` を使う。レビュー本文は prepare が返した draft に保存する。raw findings sidecar は controller が提示した request-bound `input-write` command に single-quoted here-string で渡し、入力 path へ直接 Write/Edit しない。形式は `{"schema_version":1,"findings":[{"id":"...","content":"..."}]}`。stale / invalid / escaping request を helper が拒否したら停止する。提示された `review-complete --state ... --findings ...` を実行し、その typed receipt と cleanup 完了をもって終了する。helper の保存・cleanup を手動で代行しない。
4. Planner の場合は `review-fix-planning` スキルの loop-context 分岐で current manifest の全 finding を順序どおり分類する。元の disposition と理由を保存し、helper が扱う Hold 変換を行わない。元分類が Fix、または `hold_action=fix` で最終 Fix になる Hold は、どちらも安全で具体的な修正方針・変更対象・説明付き検証・検証 argv を必須とする。対象や安全な検証を確定できなければ詳細を作らず STOP する。JSON は controller が提示した request-bound `input-write` command に single-quoted here-string で渡し、incoming path へ直接 Write/Edit しない。提示された `plan-complete --findings ...` を実行する。helper が Spec と typed plan を保存したら終了する。通常 planning のユーザ承認 gate は維持するが、controller が明示した loop request は既に loop 実行許可なので private phase 中に承認を追加要求しない。
5. Executor の場合は current request の `request-inspect` 出力から role/context/head/worktree/adopted IDs と Spec path/hash を確認し、全て controller 指示と一致する場合だけ作業する。作業場所は request-inspect の `worktree`（controller の指示に示す owned worktree の絶対パスと同じ）だけとし、change_targets はこの worktree からの相対パスとして扱う。cwd や `repository_root` を基準に編集しない。worktree 内のファイルは読み取り・編集ツールで扱い、helper 以外のコマンド（テスト、git、パッケージ管理など）は実行しない。関連検証は controller が行う。採用済み finding の対象だけを編集する。結果 JSON は `{"schema_version":1,"result":{"status":"completed","adopted_finding_ids":["..."],"changed_files":["path/to/file"],"detail":"..."}}` 形式にする。controller が提示した request-bound `input-write` command に single-quoted here-string で渡し、incoming path へ直接 Write/Edit しない。保存後、提示された `implementation-complete --result-json ...` を実行する。この結果は pre-commit handoff にすぎない。
6. どの worker も Git commit、push、force push、rebase、merge、PR comment、別 PR 作成をしない。Issue comment・Issue state 更新・finalization/recovery をしない。review artifact、Spec、verification を controller 指定外へ書かない。検証・commit・push・comment・再レビュー・停止理由と後片付けは controller の責務である。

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
