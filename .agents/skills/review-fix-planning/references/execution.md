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

自己レビュー担当にはpr-reviewの本体と `.agents/skills/pr-review/references/noninteractive.md` を読み、complete/fail/cleanupを通常入口で行うことまで明示する。出力はcompleteの実payload。司令塔がrunnerのstate/exit/stopとpayload.status、run/request/actual_agent/role、repo/PR/local commit、成果2件のschema/pair、active数、cleanup/残存pathを照合する。agyに割り当てた外部self-reviewは、run_rolesがcaller返却前に必須の照合を行う（`review_identity.validate_result`。runnerの成功・停止・exit0、bindingと成果の帰属、同じattemptのinit観測（model/session）と保存reviewer・runner事後Identityの一致）。照合の失敗は返却batch・roles.json・終了判定に反映し（invalid_result）、成功にしない。fallback 後の実担当が agy でなくても、同じ実行で失敗した agy 試行が未照合の成果を残していれば同じく invalid_result にする（全件収集に混ざるため）。agy が成果を保存した後に payload を出さず終了した場合も、PR のレビューディレクトリを走査し保存成果の provenance をその attempt の request と突き合わせて検出する。成果を残さない失敗からの fallback は引き続き受け入れる。受理した成果には同じattemptのrunner観測を実行記録の `runner` 欄へ追記する。追記の失敗で受理は覆らないが、観測の無い記録は再利用の照合で止まる。却下した成果には追記しない。保存後の成果を直接修正せず、worker未観測値を設定から補わない。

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
- roles.json: request、実batch、self_prompts、review_changes、recovery（復旧の記録の絶対パス。復旧でなければnull）。stdoutはstate/artifact_dir/pending_self/outside_changes/unprotected_changes/checkout_audit/review_changes。exit 0は依頼の回収（selfを含む）、1は失敗/未停止/領域変更、2は入力/設定/起動失敗（run_roles自身の入力の誤りはstderrに理由を出す）。exit 0はレビュー合格でない。領域変更はrunnerが保護するcheckout（requestの`repository`のcheckoutとmain worktree）の変化（条件を満たすcleanなdetached main HEADの移動を除く）と監査できない登録（`outside_changes`）だけ。`unprotected_changes`は非blockingな観測で、ほかのcheckoutの変化・回収（多くは他セッションのworktree）とこのmain HEADの移動を含み、exitに影響しない。
- all-self/混合のself_promptsは司令塔が実行（失敗した run の終了コード 1 のときは実行しない。上の復旧の手順）。実行していないものを完了にしない。レビューと修正確認の両方を回収する。
- `fix-check-receipt/dispatch.json` は既存dispatcherの固定request/verified/skill/time_limits/snapshot/verifierと、同じbatchからfix-checkだけを抽出した実結果。誰かが停止未確認ならaccept可能なsuccessを作らない。外部結果は次で受け取る。

```bash
uv run --project "$TOPLEVEL/tools/devenv" --locked python \
  "$TOPLEVEL/.agents/skills/review-verify/scripts/dispatch.py" accept \
  --run-dir "$REVIEW_ARTIFACT_DIR/fix-check-receipt"
```

acceptはstate/全attempt stop/outside changes/保存先監査、payloadがverified/inventoryだけ、道具の全候補/claims/termsの保持、fix_ids、schema/judgmentを確かめて成果2件を保存する。担当の「passed」だけを取り込まない。selfのdispatchはacceptへsuccessに変換せず、司令塔がpromptを実行し、既存review_findings.pyのvalidate（verified-fileとstatement-candidates）を通して保存する。自分のmodel/runtime/provenance、実時間を記録し、外部担当のidentityを捏造しない。

fix-check自身の指摘（sources空）は `fix-check#V-<n>@<to HEAD12>` として判断する。全候補をH/D1/N/Hold/Unverified/Skipで扱う。Skipだけならpushを妨げないが必要確認不足は成功にならない。必須Fixは司令塔が修正する。修正でpushするHEADが `to` と変わるときは、SKILL.md 5章の7の3つの条件をすべて満たす場合だけ追加のレビューなしでpushし、満たさなければ同じ項の `stop_reason` でstoppedにする。2回目のfix-check/別model/別名phaseで上限を回避しない。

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
