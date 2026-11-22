# 通常requestによる役割実行と最終化

`TOPLEVEL` は読んだskillのsource checkout root、`TARGET_REPO_ROOT` は対象commitを持つcheckout。helperをpublicや外部repoから探さない。Python 3.14+、既存tools/devenv projectを使う。設定loaderの優先順はtemplate→明示assign、fallbackは維持する。存在しないagentや投影できない同モデル制約をselfへ黙って変更しない。

## 出力先と役割 worktree の後片付け

`ROUND_DIR` は SKILL.md の通常入口で一度だけ作り、`run_roles.py` の `--output-dir` は依頼ごとにその配下の新しいディレクトリにする。役割を起動しないサイクルでも、記録と最終化のために同じ `ROUND_DIR` を使う。既存の出力先を使い回さず、作り直さない。`<n>` は依頼ごとに増やし、失敗後の再依頼も新しい番号にする。

| 依頼 | 変数 | 出力先 |
| --- | --- | --- |
| implement | `IMPLEMENT_RUN` | `$ROUND_DIR/implement-<n>` |
| self-review（fix-checkを含む） | `REVIEW_RUN` | `$ROUND_DIR/self-review-<n>` |

各依頼の結果を受け取ったら、`IMPLEMENT_RUN` または `REVIEW_RUN` を `RUN_DIR` にして次を実行する。順序は、結果（失敗なら失敗内容）を Spec/planning へ転記し、外部実装は対象差分を既存PR branchへ取り込み、self-review/fix-check は成果を確認して fix-check の accept/validator と REVIEW_DIR/verified への取込みを終えた後である。`RUN_DIR` はその依頼の絶対 `--output-dir` にする。

```bash
uv run --project "$TOPLEVEL/tools/devenv" --locked python \
  "$TOPLEVEL/.agents/skills/review-fix-planning/scripts/cleanup_roles.py" \
  --run-dir "$RUN_DIR"
```

出力は `removed_worktrees`・`retained`（`path`・`reason`）・`preserved_commits`（`path`・`commit`・`ref`）の JSON。exit 0 は残りなし、1 は停止未確認・sensitive path・未commit/未追跡・commit を ref に残せないなどで残した worktree あり、2 は入力/実行エラー。helper はこの run の出力と所有 attempt を検証してから、`implement_task.py` の `remove_attempts` を force なしで使う。`remove_attempts` は worktree を外す前に、どの ref からも辿れない試行の commit を `refs/agent-attempts/...` に残し、ref を残せなければ worktree を `retained` にする。`roles.json`・ログ・fix-check receipt・run ディレクトリは消さない。記録と合わない work_dir・symlink 経由のパス・別 Git の worktree は外さず、入力エラーとして exit 2 で止める。他 run・他セッション・主 checkout の worktree、既存残骸は prune せず、force も使わない。

- `failed`・`response_failed` の試行も、結果または失敗内容を記録した後に cleanup する。停止確認済みの worktree だけが外れ、未確認は `retained` になる。
- self のみの依頼は worktree を作らないので `removed_worktrees` は空でよい。出力と `roles.json` は cycle-end と再開の根拠として残す。
- 停止時（未停止・領域変更など）は cleanup の `retained` を確認し、親領域を消さない。`roles.json` が無い出力は run_roles が記録を保存できていないので cleanup も exit 2 になり、消さずに完全パスを報告する。
- exit 1（retained あり）・exit 2 では worktree の親、`ROUND_DIR`、`LAND_ROOT`、出力を含む scratch を消さない。force・prune・手作業の登録解除に切り替えない。
- `LAND_ROOT/clone` と role 出力を含む scratch は、全 role-run の cleanup が終わるまで消さない。cleanup が exit 0 でも、run ディレクトリとログは loop の `cycle-end --role-run` が読むまで残す。

## 1. 修正の依頼

採否は司令塔が決め、通常JSONを作る。以下の5項目以外は拒否される。

```json
{
  "repository": "/absolute/target-checkout",
  "source_head": "1111111111111111111111111111111111111111",
  "revision": "1111111111111111111111111111111111111111",
  "pr": {"repository": "usaturn/maatlog-poc", "number": 900},
  "prompt": {
    "implement": "採用したFixの全文、守る性質、Spec/Plan、担当ファイル、受け入れコマンド、境界、結果をここに置く",
    "self-review": "同じPRのローカルcommitを通常pr-reviewで全体再レビューし、保存/cleanupまで確認する完全依頼",
    "fix-check": "この修正の主張・全文ファイル・関連経路/テストを確認する完全依頼"
  }
}
```

`repository` は絶対パス、両SHAは完全なコミット。実装時のrevisionは着手するcommit。自己レビュー時は全ローカル修正をcommit済みにしてrevisionをそのHEADにする。`repository` は修正をcommitするcheckout（既存PRのhead branchのworktree）で、HEADがrevisionと同じでなければrun_rolesは起動・予約の前にexit 2で止まる。runnerはこのcheckout（対象）を保護する（親のmain worktreeを渡すと、修正のworktreeを保護できない。#756）。`TARGET_REPO_ROOT` が親のmain worktreeでも、ここには修正のworktreeを渡す。source_headは元のpush済みHEADで、途中で別HEADへ置き換えて呼出回数をリセットしない。promptは選択するroleだけが必須。各依頼を自己完結させる:

- 原指摘の参照/全文、妥当性と採用の根拠、守る性質と具体的な不具合入力。
- Spec/Planの採用Fix節、同原因範囲/検索結果、violates/holds/inconsistent、変更対象としない対象。
- 実行する関連/正式検証コマンドと、Taskごとのテスト要否/理由。AGENTS.mdを定義元として参照する。
- Request.work_dir内だけの対象編集、他worktree/未commitの使用禁止、nested agent/予約ref/Issue/PR更新/push/merge禁止。
- 結果JSONに実行した操作、実commit、検証argv/HEAD/exit、未完了、残存パスを返す。実測できないidentityはunknown。実装者が司令塔の成功receiptを自作しない。`result_shape = "json"` の役割では、adapterがrequest promptの末尾に `Answer with a single JSON object as your final message.` を付ける。

**issue-to-pr の run のときだけ、role-run・fix-check の依頼を作る前と、PR の worktree に取り込む前と、push の前に、採用した SHA との照合を行う。**次のコマンドで照合し、出力の `worktree` を依頼の `repository`・取り込み先・検証と push の作業 worktree に使う（ずれが無ければ今の worktree のまま。外部の変更は隔離して残す）。

```bash
uv run --project "$TOPLEVEL/tools/devenv" --locked python \
  "$TOPLEVEL/.agents/skills/issue-to-pr/scripts/implement_task.py" isolate \
  --repository <PR の worktree> --adopted <採用した SHA> --branch <head branch> \
  --git-root "$TARGET_REPO_ROOT"
```

`--adopted` には、その依頼・取り込み・照合の基準にする採用した SHA を渡す。`PUSHED_SHA` と一致することを確かめた PR の HEAD（`headRefOid`）は、implement の依頼と取り込み前の照合だけである。修正 commit を作った後（自己レビュー・fix-check の依頼の前、push の前）は、この run が作った最後の commit を渡す。自己レビューの依頼では依頼の `revision`、fix-check の依頼では `to`（`FIX_INPUT` の `to` と同じ。どちらも修正 commit 後の local HEAD）、push の前の照合では検証した SHA である（PR の HEAD を渡すと、この run が取り込んだ修正 commit を外部の commit として branch から外してしまう）。exit 0 はずれ無し・隔離できた、1 は隔離の失敗（安全境界として止まる）、2 は入力の誤り。単独起動（pr-review-fix-loop から呼ばれていない review-fix-planning）ではこの照合を行わず、既存の手順のまま。

`IMPLEMENT_RUN="$ROUND_DIR/implement-1"` とし、再依頼では番号を増やす。

```bash
uv run --project "$TOPLEVEL/tools/devenv" --locked python \
  "$TOPLEVEL/tools/agent_runner/with_keys.py" -- \
  python "$TOPLEVEL/.agents/skills/review-fix-planning/scripts/run_roles.py" \
  --phase implement --request "$ROLE_INPUT" --output-dir "$IMPLEMENT_RUN"
```

`with_keys.py` は、ランチャー起動セッションでも runner に key を届ける wrapper である（`.devcontainer/README.md` の「API トークン」節）。

template・割り当てを指定できる。例えば `--assign implement=self`。selfなら外部process/worktreeを起動せず、roles.jsonのself_prompts.implementを司令塔が実行する。外部成果は実Request/Resultのrole/agent/commit/work_dirと照合し、停止確認後に対象差分だけを確認して既存PR branchへ統合する。応答successをテスト合格/commit成功とみなさない。既存PR以外のbranch/PRを作ってpushしない。結果の転記と対象差分の取込後に、`$IMPLEMENT_RUN` を cleanup する。

implement では役割固有の `payload_check` を渡さず、報告の形ではなく試行の commit と差分で取り込みを決める。外部担当の報告が無い・形が違うなどの失敗では、「担当の結果の受け取りと形式の不備」で原因を確認する。

A・B に進む前に、すべての試行の停止、成果の所有、変更を監査できることを確認し、漏えいの疑いを解消する。安全に進むための正規の手段が無ければ、A・B は行わず、`.agents/recoverable-failures.md` の「最終停止の条件」3 に従って根拠を記録する。

- **A. 保存済みの commit を取り込む:** 停止確認済みの試行の HEAD が `revision` から進んでいれば、`rejection.preserved` の `attempt_commit` を手掛かりに、実 Request/Result との照合、対象差分の確認、関連検証を行う。採用した Fix を満たすと確かめられれば、報告の JSON が無くても取り込む。報告の欄を推測で作らない。
- **B. 原因を伝えて再依頼する:** 取り込める commit が無いか、作業が残る場合は、新しい `implement-<n>` で同じ担当に依頼する。`rejection.errors` の全件、この節の結果 JSON に求める項目、試行の原文の保存先、再利用してよい commit（`rejection.preserved` のうち確認済みのもの）、残る作業を依頼に書く。原文・診断の受け渡しには秘匿の境界を適用する。
- **上限:** 同じ `signature`（`d:fix-implement:<state>`）の機械的な再依頼は 1 回まで。その後は文脈の追加・Fix の分割・範囲の縮小など、原因を変える是正を評価する。issue-to-pr の run では `.agents/recoverable-failures.md` の「上限」に従い `issue_budget.py mark` で `LEDGER` に記録する。ほかの run では同じ `ROUND_DIR` の各 `implement-<n>/roles.json` の状態から同じ失敗を数える。
- **引き取り:** その run の `--assign implement=...`（loop の `run.json` の `options.assign`、単独起動では利用者の引数）で担当を固定していない場合だけ、`.agents/recoverable-failures.md` の「引き取りと担当の切り替え」の条件をすべて満たせば `--assign implement=self` に替える。固定していれば引き取らない。

## 2. 一度だけのレビュー・修正確認

実装と関連検証・ローカルcommit後、2役割を1回のrun_workflowへ渡す（concurrency=2）。個別のfix-check dispatcherを追加起動しない。JSONに自己レビューの完全依頼とfix-checkの完全依頼を入れる。

### PR全体の自己レビュー

pr-reviewの `prepare` → 固定差分/全変更ファイル全文/関連コード・テスト → `complete` を使う。現在のPRのmerge-base→local revisionの全体差分であり、source_head..revisionの修正だけのレビューではない。`--review-commit` と必要な `--source-root` で未pushオブジェクトを指定する。`--from` / `--to` というpr-review引数を作らない。

```bash
uv run --project "$TOPLEVEL/tools/devenv" --locked python \
  "$TOPLEVEL/.agents/skills/pr-review/scripts/review_run.py" prepare \
  --pr "$PR_URL" --runtime "$RUNTIME" \
  --request "$REQUEST" --review-commit "$LOCAL_HEAD" --source-root "$SOURCE_ROOT" \
  --records-comments "$COMMENTS_JSON"
```

Requestはそのattemptの実request.json、source_rootはcommitを持ちoriginがPR repoと一致するcheckout。未push commitのobjectはlinked worktreeと共有されるので、`--source-root` にはlinked worktreeではなくmain checkoutを渡す（linked worktreeからは `git worktree list` の先頭等の既存main確認手順で特定する）。外部担当はrunner worktreeを対象codeのrootにし、旧別attemptを探さない。正確なmodel指定はpr-reviewのruntime手順どおり（Piの実PI_PROVIDER/PI_MODEL、Codexは省略、agyは通常 `--model-name` を省略し `--request` が必須で、helperが同じattemptのinitからmodel/sessionを観測する）。agyは同じattemptの観測が必要なので外部担当に割り当てる。selfではrequestを省略し、取得不能をunknownにする。prepareのdiff_command/base/HEAD、destination/state/draftをそのまま使い、live gh pr diffを混ぜない。prepareだけのprepared objectを「指摘なし」にしない。

自己レビュー担当にはpr-reviewの本体と `.agents/skills/pr-review/references/noninteractive.md` を読み、complete/fail/cleanupを通常入口で行うことまで明示する。出力はcompleteの実payload。`run_roles.py` はランタイムを問わず外部 self-review を返却前に照合する。agy では同じ試行の init で観測した model/session などの必須照合も行う。司令塔は実試行の state/exit/stop、`self_review` の判定と payload、依頼への帰属、PR/local commit、成果 2 件の組とハッシュ、active 数、cleanup と残存パスを照合する。補い・再回収・拒否の読み方は「担当の結果の受け取りと形式の不備」に従う。保存後の成果を直接修正せず、担当が観測できなかった値を設定から補わない。

### 修正確認の固定入力

`FIX_INPUT` は #562 の7項目だけ。repositoryはrequestと同じ修正のworktree（HEADがto）、from=source_head、to=local revision、fix_idsは採用した元ID、fix_sectionsは採用変更/検証を含むSpec Fix節の全文。issue-to-pr の run では、fix-check の依頼の前にも 1 節の照合（`isolate`）を行い、出力の `worktree` を repository にする（`--adopted` は to）。verified_fileは確認済み一覧の絶対パス、review_dirは専用保存先の絶対パス。既存parserでv1/v2を検査し、一覧のpr/source HEADをrequestと照合してから1回枠を予約する。request・fix_input・確認済み一覧・planningの取り違えや不正では、起動も枠の消費もしない。予約の前に、planning・`--output-dir` が fix-check の `review_dir` の中にある（resolveした後）場合も終了コード 2 で止まり、planningも出力先も変えない（#891）。review_dirのほかの状態、`--output-dir` の親、入れ子の起動は予約前に確かめないので、下の独立stagingの手順に従い、出力先は既存の作業ディレクトリの中に新しく作る。自己レビューの範囲（baseからrevisionまでのPR全体。採用した修正だけに狭めない）は `run_roles.py` が依頼文の末尾に入れるので、司令塔は依頼文で範囲を狭めない。修正の確認（source_head → revision）は fix-check が行う。

PR再レビューの保存とfix-check監査が混ざらないよう、司令塔が自分の一意なscratch内に **独立したfix-check stagingレビュー領域**を作る。必要な確認済み入力だけをコピーし、input/保存先のsymlinkを使わない。stagingはreview_dirとして渡す正式な保存先で、外部担当はそこへ直接書かない。変更が観測されたら消去せず、acceptedに見せない。accept/validator後に、司令塔が成果2件を同じ内容でREVIEW_DIR/verifiedへ取り込み、要約mdを作る。既存成果と同名で異なる内容なら無断上書きせず止める。

`REVIEW_RUN="$ROUND_DIR/self-review-1"` とし、再依頼では番号を増やす。

```bash
uv run --project "$TOPLEVEL/tools/devenv" --locked python \
  "$TOPLEVEL/tools/agent_runner/with_keys.py" -- \
  python "$TOPLEVEL/.agents/skills/review-fix-planning/scripts/run_roles.py" \
  --phase self-review --request "$ROLE_INPUT" --output-dir "$REVIEW_RUN" \
  --planning-file "$PLANNING_JSON" --fix-input "$FIX_INPUT"
```

`with_keys.py` は、ランチャー起動セッションでも runner に key を届ける wrapper である（`.devcontainer/README.md` の「API トークン」節）。

任意: `--template <path>`、`--assign self-review=<agent|self>`、`--assign fix-check=<agent|self>`。役割は各1担当で明示fallbackだけ。review rolesのwrites=False/result_shape=jsonは必須。境界を保って投影できない設定はエラーで、同モデル除外を捨てたりfallbackを追加したりしない。accept/validatorと成果の取込み後に、`$REVIEW_RUN` を cleanup する。

外部の担当（self以外）に割り当てた役割には、その役割の書き込みをrunnerの作業範囲の指示の例外（Caller-authorized exceptions）として渡す。self-reviewはpr-reviewのhelperの書き込み先（`pr-review/scripts/review_run.py` の `helper_write_exceptions`。保存先はブランチ名を使わず `#<PR>-*`、Gitの書き込み先はrequestの `repository` の共有ディレクトリ）、fix-checkは `review-verify/scripts/dispatch.py` の `fix_check_write_exceptions`。runnerは全役割に同じ一覧を付けるので、各行の末尾に `(self-review role only)` / `(fix-check role only)` を付ける。selfの役割には何も求めず渡さない。self-reviewの一覧を作れない（親のmain worktreeを解決できない）ときは、1回枠を予約する前にexit 2で止まる。

self-review・fix-checkには、runtimeが `codex` の担当も、一次担当にもfallbackにも割り当てられない（#731）。codexは `writes=false` の役割を `-s read-only` のsandboxで起動し、uvのキャッシュ・一時ディレクトリ・保存先のどこにも書けないので、pr-review・review-verifyのhelperを起動できず、1回枠だけを消費する。run_rolesは設定を確認した段階で止まる。判定は `review-verify/scripts/dispatch.py` の `assigned_read_only_sandbox`（loopのinspectとdispatchのfix-checkも同じ判定を使う）。implementは対象外（`workspace-write` で起動する）。これとは独立に、inspect・外部self-reviewはpr-reviewのprepare対応（`review_run.py` の `PREPARE_RUNTIMES`）外のruntimeの担当を、一次担当・fallback（selfの後ろも含む）とも起動・予約の前に拒否する（#971）。fix-checkはこの検査の対象外。入口は `run_roles.py` の `reject_review_agents` で、loopのstart・check-optionsも同じ入口を使う。

### 失敗した run からの復旧（1 回だけ）

`run_roles.py` が失敗したら（終了コード 1 または 2）、終了コード 1 のときは `pending_self` を実行せず、復旧を試す前にplanningを更新しない（予約の後のハッシュが合わなくなる）。予約を消費した可能性があるなら、入力（新しいstagingの `--fix-input`・新しい `--output-dir`）を直して `--recover-from` に失敗した run の出力先を指定し、1 回だけ再実行する（利用者に尋ねない）。`PREVIOUS_REVIEW_RUN` は失敗した run の `--output-dir` とし、`--output-dir` に同じパスを渡さない。requestのrepository・source_head・revisionと担当は変えない。予約の前に止まった場合は、`--recover-from` を付けず入力を直して通常どおり再実行する。

```bash
REVIEW_RUN="$ROUND_DIR/self-review-2"
uv run --project "$TOPLEVEL/tools/devenv" --locked python \
  "$TOPLEVEL/tools/agent_runner/with_keys.py" -- \
  python "$TOPLEVEL/.agents/skills/review-fix-planning/scripts/run_roles.py" \
  --phase self-review --request "$ROLE_INPUT" --output-dir "$REVIEW_RUN" \
  --planning-file "$PLANNING_JSON" --fix-input "$FIX_INPUT" \
  --recover-from "$PREVIOUS_REVIEW_RUN"
```

復旧してよいかはhelperが判定する（`.agents/recoverable-failures.md`）。予約の証跡 `<planning_file>.reservation` と前回の出力先から未実施と判定したときだけ、予約の代わりに復旧の記録 `<planning_file>.recovery` をplanningの隣に残して起動する。planningは書き換えず、予約は 1 件のまま。証跡と復旧の記録は中身がJSONでも名前に `.json` を付けない（`review_findings.py stats` は `verified/*.json` をすべて検査し、`kind` の無いJSONで止まる）。`--recover-from` が終了コード 2 で拒否したら、従来どおり止まり、`stop_reason` に拒否の理由と復旧を試みたことを書く。

### 回数と受け取り

- PLANNING_JSONは司令塔が起動前に作る仮のv2 planning（SKILL.md 5節の手順5）。形は `.agents/review-findings.md` 6章のv2例と同じで、`outcome` は仮の `stopped`、`comment_id` はnull、`activities` に `pre_push_review` を入れない。共有定義の「サイクルの最後に書く」は、最後に同じファイルを更新することで満たす（共有定義は変えない）。
- run_roles.pyがpr/source_headを照合し、起動前に排他lockと一括置換で `activities.stage=pre_push_review` を1枠予約する。司令塔は手で予約しない。**この件数が自己レビュー呼出数**。同時/2回目は拒否。失敗/中断でも枠を戻さず、時間は未計測nullから始める。最後の更新でも予約の行を消さない。`--recover-from` の復旧は予約を足さない（件数は 1 のまま）。復旧の記録も件数に足さない。
- `roles.json`: `request`、実 `batch`、`self_prompts`、`review_changes`、`recovery`（復旧の記録の絶対パス。復旧でなければ null）、`review_identity`、`self_review`（外部 self-review の照合結果）、`rejection`（回収の拒否。該当しなければ null）、`runner_attachment`（追記の結果と診断）。通常の標準出力は `state`・`artifact_dir`・`pending_self`・`outside_changes`・`unprotected_changes`・`checkout_audit`・`review_changes` に加え、`rejection`・`supplemented`（補った欄と再回収の有無の要約）・`runner_attachment`（追記の状態。該当しなければ null）を返す。exit 0 は依頼の回収（self を含む）、1 は失敗/未停止/領域変更、2 は入力/設定/起動失敗（run_roles 自身の入力の誤りは stderr に理由を出す）。exit 0 はレビュー合格ではない。領域変更は runner が保護する checkout（request の `repository` の checkout と main worktree）の変化（条件を満たす clean な detached main HEAD の移動を除く）と監査できない登録（`outside_changes`）で、fix-check の staging は別途 `review_changes` で監査する。`unprotected_changes` はほかの checkout の変化・回収（多くは他セッションの worktree）とこの main HEAD の移動を含む観測で、終了コードに影響しない。
- all-self/混合のself_promptsは司令塔が実行（失敗した run の終了コード 1 のときは実行しない。上の復旧の手順）。実行していないものを完了にしない。レビューと修正確認の両方を回収する。
- `fix-check-receipt/dispatch.json` は既存dispatcherの固定request/verified/skill/time_limits/snapshot/verifierと、同じbatchからfix-checkだけを抽出した実結果。誰かが停止未確認ならaccept可能なsuccessを作らない。外部結果は次で受け取る。

```bash
uv run --project "$TOPLEVEL/tools/devenv" --locked python \
  "$TOPLEVEL/.agents/skills/review-verify/scripts/dispatch.py" accept \
  --run-dir "$REVIEW_ARTIFACT_DIR/fix-check-receipt"
```

acceptはstate/全attempt stop/outside changes/保存先監査、payloadがverified/inventoryだけ、道具の全候補/claims/termsの保持、fix_ids、schema/judgmentを確かめて成果2件を保存する。担当の「passed」だけを取り込まない。selfのdispatchはacceptへsuccessに変換せず、司令塔がpromptを実行し、既存review_findings.pyのvalidate（verified-fileとstatement-candidates）を通して保存する。自分のmodel/runtime/provenance、実時間を記録し、外部担当のidentityを捏造しない。

fix-check自身の指摘（sources空）は `fix-check#V-<n>@<to HEAD12>` として判断する。全候補をH/D1/N/Hold/Unverified/Skipで扱う。Skipだけならpushを妨げないが必要確認不足は成功にならない。必須Fixは司令塔が修正する。修正でpushするHEADが `to` と変わるときは、SKILL.md 5章の7の3つの条件をすべて満たす場合だけ追加のレビューなしでpushし、満たさなければ同じ項の `stop_reason` でstoppedにする。2回目のfix-check/別model/別名phaseで上限を回避しない。

### 担当の結果の受け取りと形式の不備

**helper が行うこと。** `run_roles.py` は `--phase self-review` の外部担当にだけ、役割ごとの最小の形を確かめる `payload_check` を runner に渡す。self-review は object で `status` が `success` / `failed`、または `status` が無く `cleanup` が文字列。fix-check は `verified` が object の報告。この検査は余分なキーだけでは拒否しない。役割の形でなければ、runner は `invalid_result` として割り当て済みの `fallback` を試せる。最小の形を満たしても、内容の受理は self-review の照合または fix-check の `accept` で決める。

外部 self-review は、報告の `review_file` の親がこの PR の保存先ならそこを使い、そうでなければ planning の親の親がこの PR の保存先と確認できる場合だけそこを `REVIEW_DIR` とする。試行の依頼と成果の組を照合し、写し違いは成功した実行記録が裏付ける値だけ補って再検査する。agy は `status` の補いだけを必須照合（`review_identity.validate_result`）の入力に渡し、同じ試行の成功・停止・終了コード 0、試行の worktree と `request.json`、init の model/session と保存時・runner の観測の一致を要求する。保存済みの成果や元の報告を書き換えない。

agy 以外で最終報告だけを回収できなかった場合、最後の試行が `response_failed`・`invalid_result`・`missing_result` のいずれか（役割の結果もこのいずれか）で終了コード 0、全試行が停止確認済み、`outside_changes` が無く、実 `request.json` が読めて `status` の明示が無いときに限り、実行記録から再回収を試す。成功した実行記録と依頼・成果の組が照合でき、`status` を補えることが必要。先行の試行は再回収しない。ランタイムを問わず、失敗した試行が残した未照合の成果も調べ、照合した試行の成果の組だけをその試行の検出分から除く。未照合の成果が残るか、batch のいずれかの試行に `sensitive_paths` があれば、補い・再回収ができても外部 self-review を受け付けない。

`roles.json` の `self_review` は、`request_id`・`actual_agent` ごとの `verdict`（`accepted` / `rejected`）、受理した `payload`、`supplemented`・`recovered` の根拠、`review_file`・`findings_file` とそれぞれの SHA-256（`review_sha256`・`findings_sha256`）、`problems`・`preserved`・`supplementable`・`warnings` を持つ。後片付けが `success` ではないという警告があれば、残存パスを確かめる。拒否した外部 self-review は runner が `success` とした場合だけ結果を `invalid_result` にし、runner が既に失敗にした `state` は変えない。再回収して受理した場合も runner の失敗は記録に残るが、他の回収・停止・監査の条件を満たせば終了コードは 0 になる。

**司令塔の読み方。** 終了コード 1 では標準出力の `rejection`（`scope`・`target`・`errors` 全件・`preserved`・条件付きの `next_operations`）と `roles.json` の `self_review` を読み、終了コードだけで `stopped` にしない。回収の記録が無い監査エラーでは `checkout_audit` などの診断と実体から状態を確かめる。`.agents/recoverable-failures.md` の「拒否と run の終了の区別」に従い、拒否した操作と対象を控え、停止・保存・対象/版/帰属・監査を照合し、原因に合う正規の操作を選ぶ。実行後は拒否した検査と影響する前段の検査をやり直し、元の工程に戻る。`next_operations` に載っていても、利用者の指定や操作の条件を満たさずに実行しない。`pending_self` と planning の扱いは、上の「失敗した run からの復旧（1 回だけ）」に従う。

| 原因 | 復旧の主体と手順 | 終える根拠（手段が残らないときの「最終停止の条件」） |
| --- | --- | --- |
| 外部 implement の `response_failed`・`invalid_result`・`missing_result` | 司令塔: 1 節の A で差分を確かめて取り込む。commit が無い・不足なら B で同じ担当に再依頼する。上限後は方法を変え、固定していない場合だけ条件付きで引き取る | 1（方法を変えても無進捗）・4（固定した担当で解消できない） |
| 外部 self-review・fix-check の報告が役割の形でない | runner: `invalid_result` として割り当て済みの `fallback` へ。無い・尽きた場合は次の各役割の扱いに進む | なし（回収できれば続く）。できなければ次の各役割の行 |
| 外部 self-review の `response_failed`・`invalid_result`・`missing_result`（JSON の代わりの作業報告を含む） | `run_roles.py`: agy 以外の最後の試行で条件を満たせば、保存済みの実行記録から報告を再回収し照合する。司令塔は `self_review` の `recovered` を記録する | なし（再回収できれば続く）・5（保存済みだが照合・再提出の経路が無い）・4（未保存） |
| 一次担当がレビューを保存したが報告を回収できず、`fallback` も成果を残さずに失敗 | `run_roles.py`: 先行の試行は再回収せず、未照合の成果を保全して拒否する | 5 |
| 外部 fix-check の報告が最終応答に載らない | 最終応答の外に結果が無く再回収できない。報告が届いた場合の形式の不備は `accept` が扱う（全件の返却と補正は verify-accept #1259） | 5（結果の保存・再回収の経路が無い）・4（確認のやり直し） |
| self-review phase の試行の停止が未確認 | 司令塔: 再依頼・引き取り・worktree の登録解除をせず、`cleanup_roles.py` の `retained` で保全し、停止を確かめ直す | 3 |
| `timed_out`・`interrupted`（ホストの停止） | 司令塔: 停止を確かめ、成果が保存済みなら下記の第 2 段、無ければ第 3 段。利用者が中止した場合は再開しない | 5・4 |
| `launch_failed` | 司令塔: 担当を起動していなければ上の復旧手順へ。`--recover-from` の可否は helper が判断する。起動の有無を区別する経路の追加は fix-roles-setup #1257 | 5 |
| `awaiting_authentication`・`awaiting_approval` | 司令塔: 人の操作が済んだかを再観測。済んでいても再起動の可否は `launch_failed` と同じ | 2・5 |
| `outside_changes` が空でない | 司令塔: 採用せず保全し、所有と変更元を確かめる。自分の操作の取り違えなら訂正する。監査できない変更は採用しない | 3 |
| fix-check の staging が起動前の snapshot から変化 | 司令塔: 消さずに保全し、`accept` に渡さず書き手を確かめる。自分の担当が書いた場合、確認の作り直しは 2 回目に当たる | 3・4 |
| agy 以外の self-review の binding・PR・HEAD・成果のパス・`active_findings` の写し違い | `run_roles.py`: 実行記録で裏付けられる欄を補い、再検査する | なし（補えれば続く）。写し違いでなければ次の行 |
| 実際に別の依頼・試行・HEAD の成果 | `run_roles.py`・司令塔: 採用せず、`preserved` の成果を保全する | 4（やり直しが必要） |
| agy の self-review の `status` 以外の写し違い | `run_roles.py`: `status` の補いだけを必須照合に渡す。ほかの欄で照合に失敗したら保全し記録する | 5 |
| agy の必須照合（init の観測・試行の worktree・`request.json`）の失敗 | `run_roles.py`・司令塔: 観測を補正で作らず、保全し記録する | 3 |
| `review_file` が無い・保存先の外 | `run_roles.py`: この PR の `REVIEW_DIR` を確定できれば実行記録で補う。ただし agy の必須照合にはパスの補いを渡さない。保存先を確定できなければ拒否して保全する | なし（補えれば続く）・5（経路が無い） |
| 失敗した試行が残した未照合の成果 | `run_roles.py`: 照合済みの組以外を保全する。補い・再回収が通っても、未照合の成果が残れば受け付けない | 5（その成果の照合・全件収集からの除外の経路が無い） |
| `status` が無い | `run_roles.py`: `cleanup: success` で `reason` が無い場合だけ、実行記録から補う | なし（補えれば続く） |
| `status: failed`（`complete` の拒否・後片付けの失敗など） | `run_roles.py`: 成功に補わない。後片付けだけ失敗して成果が保存済みなら下記の第 2 段、成果が無ければ第 3 段 | 5・4 |
| batch の試行に `sensitive_paths` がある | `run_roles.py` は外部 self-review を受け付けず、パスを保全する。司令塔は隔離し、公開せずに再検査する | 3（漏えいの疑いを解消できない） |
| 受理した外部 self-review の runner 観測を実行記録へ追記できない | 司令塔: 下の追記手順で 1 回だけ再実行する。それでも失敗なら記録して続ける | なし |

**結果の出し直しは 3 段で扱う。** 同じ依頼に結び付くレビュー・確認の報告を取り直すことと、レビュー・確認そのものをやり直すことは区別する。

1. **今の版で 1 回の枠内で続けられる:** runner が成功とした self-review の写しの補い、agy 以外の self-review の保存済みレビューからの報告の再回収、runner の割り当て済み `fallback`、担当を起動していないと helper が判定した run の `--recover-from`。fix-check の報告の形式の補正は `accept` の担当（verify-accept #1259）であり、司令塔は確認結果を補わない。
2. **報告だけの再回収・再提出は認めるが、今の版に経路が無い（最終停止の条件 5）:** 次は保存済みでも、そのまま採用したり再起動したりしない。不足する経路と必要な再検証を記録する。
   - agy で報告が欠けた・壊れたか、binding や成果のパスなどを写し違えた場合: 同じ試行の成功の観測が必須で、`status` 以外の補いは必須照合に渡らない。同じ実担当・phase 名・`revision` と予約 1 件を保ち、保存済み成果を指定して報告だけ出し直す経路（fix-roles-setup #1257）と、元の依頼・実行記録・成果の組で照合する経路（loop-review-recover #1252）が必要。
   - fix-check が確認を終えたが `verified`・`inventory` が最終応答に載らなかった場合: 元の依頼に結び付く結果を最終応答の外にも保存する依頼と書き込みの例外（fix-roles-setup #1257）、それを `accept` で検査する経路（verify-accept #1259）が必要。
   - self-review を保存したが helper の後片付けだけが失敗し、実行記録・payload が `failed` の場合: `status` は補わない。残存パスを確認した後に保存済みレビューを照合する経路（loop-review-recover #1252）と、`complete` の後片付けの扱い（pr-review-complete #1260）が必要。
3. **認めない（最終停止の条件 4）:** レビューが保存されていない失敗や保存前の期限切れ・中断・起動失敗の後、担当を起動済みなのにレビュー・確認をやり直すこと。新しい過程には元の確認結果が無いので、fix-check のやり直しは 2 回目になる。別モデル・別 HEAD・別 phase 名で枠を回避する起動も行わない。担当を起動していない run は第 1 段の手順で扱う。

**`self` と外部の担当に適用する原則は同じ。** 一意な写しだけ補い、判断や確認の内容は書いた担当が正規の検査に通す。#1197 の不備は次のように扱う。外部担当の失敗を、司令塔が `self` として同じ役割をやり直して成功にしない。

| 不備と原則 | `self` | 外部の担当 |
| --- | --- | --- |
| `result_kind.value: "docs"` — A: 一意に `documentation` へ補正できる | 司令塔が直し、正式な validator を通す | pr-review の `complete` の拒否を受け、担当が同じ過程で draft を直して `complete` を呼び直す（pr-review-complete #1260）。`run_roles.py` や司令塔は保存済みの成果を書き換えない |
| 文字列の `failure_scenario` — B: object の欄は原文から一意に決まらない | 司令塔が書き直し、正式な validator を通す | 担当が同じ過程で draft を書き直して `complete` を通す。過程の終了後は、成果が保存済みなら第 2 段、未保存なら第 3 段 |
| `verdict` と `missing_checks` の食い違い — B: 補正で判定は作らない | fix-check の担当である司令塔が根拠を確認して判定を直し、正式な validator を通す | `accept` が拒否する（verify-accept #1259）。補正できず確認を作り直す必要があれば第 3 段 |
| `safety_path: null` — B: 補正で確認結果は作らない | fix-check の担当である司令塔が根拠を確認して報告を直し、正式な validator を通す | `accept` が拒否する（verify-accept #1259）。補正できず確認を作り直す必要があれば第 3 段 |

**runner 観測の追記。** 受理した外部 self-review にだけ追記する。追記に失敗しても、それだけでは終了コードは変わらない。終了コード 0 でも標準出力の `runner_attachment` を確かめる。`null` は追記対象なし。`success` のときは `roles.json` の `runner_attachment` に、今回追記したパスが `attached`、同じ値がすでに記録されていたパスが `unchanged` として残る。

標準出力の `runner_attachment` が `failed` なら、`roles.json` の `runner_attachment` で原因を確かめ、同じ `self-review-result.json` が残っていれば次を 1 回だけ実行し直す。`REVIEW_ARTIFACT_DIR` には標準出力の `artifact_dir` を使う。再実行しても同じ値は書き直さず、違う値がすでにあれば書き込まない。

```bash
uv run --project "$TOPLEVEL/tools/devenv" --locked python \
  "$TOPLEVEL/.agents/skills/pr-review/scripts/review_run.py" attach-runner \
  --result "$REVIEW_ARTIFACT_DIR/self-review-result.json"
```

ファイルが無ければ作り直さない。再実行できない、または再実行しても追記できないときは、受理を覆さず、追記の失敗と観測を要する再利用の照合では止まることを記録して続ける。

**記録。** 状況コメントと planning の最終更新には、補った欄と根拠、再回収した事実、`rejection` の要点、取った手段と再検査の結果を既存の記録欄に残す。失敗や未実施を成功にせず、原文と全診断は秘匿の境界を守って保全し、秘密や権限外の情報をコメントに載せない。

## 3. 修正不要の最終化

Fix/Hold/Unverified無しを全コメントに照合し、repository規則の正式検証を同じheadで実行する。issue-to-pr の `--merge` の run では、同じ run がPRの作成前に実行した正式検証の記録を使ってよい。条件は、PRのHEADが記録のheadと同じ、検証のときに作業ツリーに未commitの変更が無い、終了コード0、ログを親の `tmp/agents/` に残してある、のすべて。どれかを確かめられなければ、ここで実行し直す。実証ファイルの形:

```json
{"head":"1111111111111111111111111111111111111111","commands":[{"argv":["./scripts/ci/verify-devenv.sh"],"exit_code":0}]}
```

commandsは実行したargv/exitをそのまま記録する。helperはhead/形式/成功を照合するだけで、ファイルを作れば検証したことになるわけではない。既存no_fix_neededの記録JSONと、**マージ前の採否/検証状況**の日本語3見出し本文を用意する。マージ済み/Issue完了を先に書かない。

```bash
uv run --project "$TOPLEVEL/tools/devenv" --locked python \
  "$TOPLEVEL/.agents/skills/review-fix-planning/scripts/finalize.py" \
  --record-file "$ROUND_JSON" --body-file "$STATUS_BODY" --checks-file "$CHECKS_JSON" \
  --result-file "$FINAL_RESULT" --wait-seconds 1800
```

helper の順序: 入力・正式検証の実証と PR 状態/HEAD/CI の検査 → 全コメントの照合 → 既存投稿 helper → コメント一覧を再取得して投稿したコメント ID・記録・履歴を照合 → PR 状態/HEAD/draft/mergeable/CI 再確認（未マージで待機した場合はコメント一覧の照合に戻る）→ 待機なしで PR の再確認を通った場合だけ、最新の PR 情報で関連 Issue の閉鎖指定を再検査 → match-head-commit 付きの通常の merge commit（`--merge`。squash/rebase は使わない）→ `MERGED`・`mergedAt`・同じ HEAD の確認（要求の失敗や直後の確認で決まらなければ、5 秒・10 秒おいて PR を最大 2 回読み直す。マージの要求は再送しない）→ この呼び出しで投稿・更新した場合は、コメント一覧を再取得して投稿したコメント ID・記録・履歴を照合 → 関連 Issue の閉鎖指定を再検査し、同 repo の Issue だけ close/読戻し（close の失敗後も 1 回読み戻し、`CLOSED` なら更新済み）。別 repo や URL と番号が不一致の閉鎖指定をマージ前に検出した場合は、投稿済みのコメントを保持してマージせずに止まる。CI 免除は `projects.toml` で `ci_required = false` の登録先だけ。admin/auto/delete-branch は使わない。既に同じ HEAD でマージ済みなら、自分の同サイクルのコメントの記録が渡した `no_fix_needed` 記録と一致するときだけ、投稿・マージを重ねず Issue 更新を復旧する。自分の同サイクルのコメントが無ければ一覧を読み直す。それでも無い、または記録が食い違う（`stopped` に置き換えた等）場合は、`merged: true` と記録の不一致を報告して止まる。再実行しない。

### 待機と打ち切り

`--wait-seconds` は 0 以上の整数で、既定の 0 はマージ可否・CI を待たない。司令塔は 1800 を渡し、`monitoring-long-tasks` で監視する。待機するのは投稿の前とマージの直前で、`wait_for: mergeable`（GitHub がマージ可否を計算中）は 10 秒、`wait_for: ci`（CI が実行中・待機中）は 30 秒を間隔の目安とし、残り時間で切り詰める。待機中は同じ工程の PR 状態を照合し直し、投稿済みなら `comment` を保持する。待機中に HEAD が動くか `blocked_by` が付いたら待ち続けない。CI の状態は全項目を確認し、失敗 → 不明 → 未完了 → 成功なしの順で判定するので、失敗や不明が混ざっていれば CI 待ちには入らない。

この呼び出しで投稿・更新した場合は、履歴が投稿時と同じコメント ID を指し、その記録が入力と一致することを確かめてから、PR 状態・HEAD・CI を再確認する。一覧の読み直しで待った場合も、その後に PR を再確認する。PR の再確認でマージ可否や CI を待ち、まだ未マージなら、記録の照合からやり直す。記録が変わったか、一致を確認できなければマージを要求せずに止まる。手動マージを含めマージ済みを確認した場合は、マージを要求せず、Issue の更新に進む前に同じ記録の検査を行う。投稿時の ID と同サイクルの自分の記録がどちらも一覧に無い場合だけ、`--wait-seconds` とは別に 5 秒・10 秒おいて一覧を最大 2 回読み直す。起動時から同じ HEAD でマージ済みの場合は、同サイクルの自分の記録が無い場合だけ同じ読み直しを行う。読み直し中は書き込まず、別の ID や不一致を確認した場合は待たずに止まる。停止時の `rejection.history` には読み直しの結果を `reconcile:record` として残す。

`wait` は上限 `limit_seconds`、経過時間 `elapsed_seconds`、照合回数 `checks`（最初の照合と待機後の読み直し。工程間の通常の確認は足さない）、待った理由を順に並べた `history`、上限で打ち切ったかを示す `exhausted` を持つ。打ち切りでは `stopped` と最後の `wait_for`、投稿済みなら `comment` が残る。マージには進まず、実行予算が残り、`ci` なら `gh pr checks <PR> --repo <repo>` で実行中・待機中の検査が前回より減った場合、`mergeable` なら間をおいた場合だけ、同じ記録・本文・実証で 1 回再実行できる。投稿済みなら同じサイクルのコメントの更新になる。CI が進んでいない、または再試行できないときは最終停止の条件 1 で止まる。

### 待機を打ち切る停止と復旧

| `blocked_by` | 原因 | 次の操作 |
| --- | --- | --- |
| `head_moved` | OPEN の PR の HEAD が検証済みの HEAD と違う | 新しい HEAD のレビューからやり直す。ループでは新しいサイクルまたは run に進む |
| `merged_head_mismatch` | MERGED だが検証済みの HEAD と違う | `rejection.target.observed` の `state`・`headRefOid` を報告し、この run の成功にせず止まる。再マージしない |
| `draft` | PR が draft | ready に戻さず、利用者の意図として止まる（条件 4） |
| `not_open` | PR が OPEN でもマージ済みでもない | PR を開き直さず止まる（条件 4） |
| `ci_failed` | CI に失敗した検査がある | この PR の変更に原因があれば `.agents/recoverable-failures.md` の (e) に従って直し、新しい commit をレビューに回す |
| `ci_unknown` | CI 一覧が空、取得結果の形や状態が不明などで判定できない | `gh pr checks` で CI の登録と検査の形・結果を確かめ、報告して止まる。結果が無くても待たない |
| `ci_no_success` | 失敗も未完了も無いが、成功が 1 件も無い（`NEUTRAL`・`SKIPPED` だけ） | `ci_unknown` と同じ |
| `record_changed` | 投稿・更新した呼び出しで、マージ前または Issue 更新前の照合で別のコメント ID を指す、または記録や履歴が食い違う | コメント ID と不一致を報告して止まる。マージ済みなら `merged: true` も保持する。再投稿・再マージ・Issue の更新は行わない |
| `record_unconfirmed` | 投稿・更新した呼び出しで、マージ前または後に一覧を読み直しても投稿した ID と同サイクルの自分の記録がどちらも無い。またはマージ確認後にコメント一覧を取得できない | コメント ID を保持する。未マージなら、一時的な読み取り失敗と同様に、間をおいて保持した ID の記録が入力と一致することを読み取りで確認できた場合だけ、同じ入力で `finalize.py` を 1 回再実行する（同じサイクルのコメントの更新）。マージ済みなら `merged: true` も保持し、さらに同じ HEAD のマージを読み取りで確認する。確認できた場合だけ同じ入力で 1 回再実行し、記録と履歴を照合して Issue の更新だけを行う。確認できなければ止まり、投稿・マージは重ねない |
| `base_conflict` | `mergeable: CONFLICTING` で base と競合 | 同じ入力で再実行しない。ループに返して `pr-review-fix-loop/references/base-conflict.md` の手順へ進む。単独なら `stopped` とし、次の操作にその手順を示す |
| `merge_unconfirmed` | マージを要求した後、同じ HEAD のマージを確認できない | 下の読み取り専用の照合に従う。マージを再送しない |

`merge_requested: true` はマージ要求の直前に立つフラグで、成功の証拠ではない。マージ済みを確認できない場合は通常のマージ経路へ戻らず、間をおいて `gh pr view <PR> --repo <repo> --json state,mergedAt,headRefOid` で読み取る。`state: MERGED`、`mergedAt` あり、`headRefOid` が実証の HEAD と一致する場合に限り、必要なら同じ入力で `finalize.py` のマージ済みの経路に入り、Issue 更新だけを復旧する。それ以外は観測した state・HEAD と未確認の結果を分けて報告し、止まる。Issue 更新に失敗しても `merged: true` を隠さず、マージ済みと未完了の Issue を分けて報告する。

守る範囲（対象にする失敗・変更と、対象にしない挙動）は、`.agents/skills/issue-to-pr/evals/stop-recovery-1242/fix-finalize.md` の「守る範囲」に定義する。最後の照会からマージの要求までの間に起きた記録の変更は、マージの前には検出できない。マージの後の照合で見つけ、Issue の更新を止める。

### 終了コードと `rejection`

結果ファイルの `outcome` が `no_fix_needed` で終了コード 0 のときだけ最終化完了。終了コード 1 は `stopped` で、`stop_reason`・`merged`・更新済みの `issues` を確認する。`gh`/API の失敗の補足は秘密を除いた `stop_detail`（500 文字以内の 1 行）に残る。終了コード 2 の入力・結果ファイル障害では、外部操作前の失敗か結果保存の失敗かを区別する。結果の一時保存先は外部操作前に確保され、ディレクトリ・symlink は拒否される。入力の障害なら作り直し、保存先の障害なら別の通常ファイルを指定する。外部操作後の保存失敗なら stdout の結果を別の通常ファイルに保存し直す。終了コードだけで未操作と推測せず、`merge_requested` が真なら再実行で結果を作り直さず、上の照合に従う。

`rejection.scope` の `operation` はその操作で投稿・マージを行っていない場合、`recovery_required` は投稿済み・投稿や更新の成否不明・マージ要求後を示す。`target` で PR と対象 HEAD、または入力・結果ファイルを特定し、`errors` の `check`・`location`・`message`（あれば `expected`・`actual`）を全件読む。`preserved` は確認済みのコメントやマージ、`history` はこの呼び出し内の待機・照合の履歴である。`preserved` や `comment` が無くても、成否不明なら未実施とは判断しない。呼び出しをまたぐ失敗の回数は実行記録（issue-to-pr の `LEDGER` など）で数える。

- `next_operations` の `operation`・`when`・`effect` を確認し、条件を満たす操作だけを行う。`finalize.py` の停止は必ず 1 件以上を返す。報告して止まるだけの停止（`not_open`・`draft`・`record_changed`・関連 Issue の閉鎖指定の不正など）も、報告する内容を `operation`、止まることを `effect` に持つ操作として返す。この場合は同じ入力を機械的に再実行しない。
- `evidence` の形や HEAD の写しが違うだけなら、元のログが記録の `reviewed_head` と終了コード 0 を示す場合だけ、そのログから実証ファイルを作り直す。ログが別の HEAD の検証なら、`reviewed_head` で正式検証を実行し直して実証を作る。実際に `exit_code` が 0 でない場合はファイルだけを作り直さない。一時的な環境の失敗なら同じ HEAD で正式検証を再実行し、コード・テストの失敗なら修正して新しい commit をレビューに回す。`exit_code` は書き換えない。
- `record`・`body` は自分の記録・本文を直し、`review_records.py validate` を通す。`against_history` で今回の記録の欄に問題があるなら `fold` で最新の履歴を読み直して記録を作り、`validate --comments-file` で照合する。ほかのエージェントの記録・番号の大きいサイクルを指すなら上書きせず止まる（条件 3）。`history` は壊れた過去の記録を保全して利用者に修復・削除を求め、`duplicate_round` は重複するコメント ID を示して止まる。`finalize.py` や `upsert_pr_comment.py` に除外する ID は渡せない。
- PR の状態・HEAD・CI、コメント一覧、関連 Issue の状態の読み取りだけを行う工程で、`gh` の失敗や JSON の読み取り失敗が一時的に起きた場合は、間をおいて同じ入力で `finalize.py` を 1 回だけ再実行できる。未マージで書き込み前なら、書き込んでいないことを確認してから再実行する。投稿済みなら、保持したコメント ID の記録が入力と一致することを読み取りで確認してから再実行する（同じサイクルのコメントの更新になる）。`merged: true` なら、マージ済みの経路で記録と履歴を照合し、Issue の更新だけを行う。投稿・マージは重ねない。記録が無い・食い違う場合は再実行しない。状況コメントの投稿 helper が書き込みの前に拒否した場合（helper の中の読み取りの失敗、直前の検査の後に HEAD が動いた・PR が閉じられた）も、`kind` は `rejected` で同じ操作を返す。何も書き込んでいないので、再実行の最初の検査が原因（`head_moved`・`not_open` など）を確定する。マージ要求後にマージを確認できない場合は `merge_unconfirmed`、投稿・更新した呼び出しでマージ確認後にコメント一覧を取得できない場合は `record_unconfirmed` の手順に従う。
- 投稿の `kind`・`cause` は `round-records.md` 6 章の手順に従う。`post_unknown` は読み取り専用で照合し、`patch_unknown` は重ねて書き込まない。`no_fix_needed` 以外の記録の投稿には `upsert_pr_comment.py` を使う。

## 4. 既存PRだけに反映・後片付け

`TARGET_REPO_ROOT=null`なら実装の直前に一意cloneを作る。入力は通常review-targetを再解決し、old approval waitのシェル変数を信用しない。

```bash
LAND_ROOT="$(mktemp -d "${TMPDIR:-/tmp}/review-fix-planning.XXXXXX")"
uv run --no-project python "$TOPLEVEL/.agents/scripts/review_target.py" clone \
  --target "$TARGET_JSON" --dest "$LAND_ROOT/clone" --checkout-branch
```

fork拒否（exit12）を別のpush先で回避しない。修正commit→1回レビュー/修正確認→関連/必須検証→ `git -C "$LAND_ROOT/clone" push origin HEAD`、同じPRの状況投稿/読戻し。成功後だけ `rm -rf -- "${LAND_ROOT:?}"`。ただし全 role-run の cleanup が終わるまでは `LAND_ROOT/clone` を消さない。ループ caller では `ROUND_DIR` と role 出力を残して返し、`LAND_ROOT` を消したかと残存 scratch の完全パスを報告する。失敗時はlocal commit/worktree/cloneの完全パスを残す。review-fix用の第2PR、main直push、force push、勝手なbranch削除はしない。

全結果でSpec/Plan/planning/コメント/runner artifacts/未削除のscratchの絶対パスと実時間を報告する。第三者の資源を片付けず、消してよいと確認した自分のscratchだけ削除する。`tmp/agents` のセッション部分（`ROUND_DIR` と配下の role 出力）は AGENTS.md「一時ファイル・ディレクトリの削除」のガード手順（`agent_tmp.py rm`）で削除する。`LAND_ROOT` など `/tmp` mktemp の分は従来の空値ガードの規則のまま。
