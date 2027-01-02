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

終了コード 0 は残りなし、1 は残した worktree あり。どちらも標準出力の `removed_worktrees`・`retained`（`path`・`reason`）・`preserved_commits`（`path`・`commit`・`ref`）を読む。終了コード 2 は入力・実行エラーで `status: error` と `reason` を返す。1・2 では、標準出力の `rejection.target` で対象 run、`errors` 全件で失敗した検査・場所・理由、`preserved` で保全先を確認し、`next_operations` の `when` を満たす操作だけを選ぶ。2 の `scope: operation` は事前検査で拒否し、何も外していない。`scope: recovery_required` なら途中まで処理した可能性があるので、登録・worktree・保全した成果の実体を照合する。

- **終了コード 2:** `run_dir`（相対パス・symlink・`artifact_dir` 不一致など）なら、元の `run_roles.py` に渡した絶対の `--output-dir` を確かめて `--run-dir` に渡し直す。相対パスは helper が絶対パスに直すのではなく拒否する。`roles.json` が無いか読めないなら、出力を消さず完全パスを報告し、標準出力や runner の出力など別の根拠で結果を受け取れるかを確かめる。Git の起動・登録読み取りだけが失敗したなら、間をおいて同じコマンドを 1 回実行する。試行の `work_dir` が所有パスの外、symlink 経由、別の Git に属するなど記録と合わないときは、登録を外さない。`roles.json` が読めれば、試行の事前検査は全件行ってから拒否する。
- **終了コード 1:** `retained` の全件と `preserved` の worktree・commit の ref を確認する。停止を待つか確かめ、秘密の疑いを解消し、未 commit・未追跡の成果を差分の保存や commit で保全してから、同じ `--run-dir` で実行し直す。登録解除を強制しない。取り込み・accept など成果の受け取りが済んでおり、補助の後片付けだけが残る場合は、1・2 とも本来の作業を続けてよい。残したパスを最終報告に書く。後片付けの拒否を、成果の受理や停止を確認した根拠にはしない。
- **停止の再確認:** helper は `roles.json` に `stop_confirmed: false` があると runner の `RunStamp` を照合し、`check_stopped` が `stopped` で `run_id` が `batch.run_id` に一致するときだけ、今回の後片付けで停止済みとして扱う。`roles.json` は書き換えない。実行中・不明・run ID の不一致は停止未確認として理由を `retained` に残す。プロセスの印を捨てた子孫は `check_stopped` では見えない。生存を示す別の根拠がある場合は外さない。停止を確かめても `sensitive_paths` のある試行は外さない。もともと停止確認済みの試行を含め、未 commit・未追跡・ignore されたファイルが残る worktree も外さない（`git worktree remove` は force なしでも ignore されたファイルを消すので、helper が外す前に `git status --ignored` で確かめる）。担当の実行が作ったキャッシュだけの worktree も `retained` に残る。受け取りが済んでいれば、終了コード 1 でも本来の作業を続けてよい。
- helper はこの run の出力と試行の所有を確認してから `implement_task.py` の `remove_attempts` を使う。どの ref からも辿れない試行の commit は worktree を外す前に `refs/agent-attempts/...` に残し、ref を残せなければ `retained` にする。`failed`・`response_failed` の試行も結果または失敗内容を記録した後に片付ける。self のみで worktree を作らなければ `removed_worktrees` は空でよい。
- 1・2 では worktree の親、`ROUND_DIR`、`LAND_ROOT`、出力を含む scratch を消さない。他 run・他セッション・主 checkout の worktree や既存残骸を含め、force・prune・手作業の登録解除に切り替えない。`LAND_ROOT/clone` と role 出力を含む scratch は全 role-run の後片付けが終わるまで残す。0 でも `roles.json`・ログ・fix-check receipt・run ディレクトリは loop の `cycle-end --role-run` や再開の根拠として残す。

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

template・割り当てを指定できる。例えば `--assign implement=self`。両 phase とも、起動前の拒否は次の手順で扱う。

**起動前の拒否の読み方。** 終了コード 2 では stderr の要約だけでなく、標準出力の `state: refused`、`stage`（拒否した段階）、`launched`（`true` なら runner を呼び、担当を起動した可能性がある）、`reservation`（`untouched` は今回未消費、`consumed` は予約済み、`recovery_recorded` は復旧の記録済み、`unknown` は不明）を見る。`rejection` の `target`、`errors` 全件の `check`・`location`・`cause`・`message`、`preserved` と `next_operations` の条件・効果を確認する。`untouched` と `launched: false` は今回の呼び出しで予約・起動を行っていない根拠であって、以前の予約や lock が無い証拠ではない。`scope` が `recovery_required` なら、退避した lock など今回残した記録も確認する。予約・復旧の記録があるか不明、または起動の可能性がある場合は、通常起動を重ねず、2 節の復旧手順で判断する。

今回未予約・未起動の入力の誤りは、`.agents/recoverable-failures.md` の `(a)` として、次のとおり全件を直して同じコマンドを実行し直す。訂正が影響する前段の検査もやり直す。

| `cause` と検査 | 司令塔の操作 |
| --- | --- |
| `assign` / `config` | `assign` は書式・役割・重複の誤り、または同じ雛形で `--assign` なしなら設定検査が通る場合。`config` は設定か指定かを断定できない拒否で、`config.without_assign` があれば補助診断として読む。実際の `--template`・`--assign` を loop の `cycle-begin` が返す保存済みの `planning.run_roles_options`（単独起動では利用者の引数）と照合し、写し違いだけを直す。一致するなら雛形や指定を書き換えず、既定の担当にも差し替えない。指定を守る手段が残らなければ最終停止の条件 4。 |
| `request`（JSON） | この節の 5 項目だけで依頼 JSON を作り直す。 |
| `request`（`revision.*`） | issue-to-pr の run では上の `isolate` で照合し、出力の `worktree` と採用した SHA で依頼を作り直す。単独起動では修正を commit した worktree とその HEAD を使う。 |
| `request`（`prompt.required`） | 選んだ各役割の完全な prompt を入れる。診断に prompt の中身を転記しない。 |
| `request`（`owner`・`release_stale_lock`） | `--owner` の写し違いなら、自分の記録で確認した `ROUND_DIR` を空でない 1 行（512 文字以内）で渡す。`--release-stale-lock` と `--recover-from` は self-review 専用。implement の引数に混入したなら外す（後者の `cause` は `recovery_input`）。 |
| `output_dir` | 未使用の `<role>-<n+1>` を指定する。既存の出力は消さず、`roles.json` があれば先に前の結果を扱う（所有と停止を確認した後の cleanup を含む）。 |
| `environment` | 親の main worktree とその Git データを確かめ、実行環境を正してワークスペースの checkout から実行し直す。段階が `fix_context` や `planning` でも、非入力の例外を入力の訂正で通そうとしない。 |

起動前の checkout 監査の拒否は終了コード 1 で、`state: failed`・`category: environment`・`checkout_audit` と `rejection` を返す。`cause: checkout` の所見ごとにパスの所有を確認する。この `ROUND_DIR` の先行 run の試行なら上の手順で後片付けして監査をやり直す。他セッションの登録が動いている途中と確認できるなら、間をおいて 1 回だけ再実行する。所有・監査を確かめられなければ、登録を外さず最終停止の条件 3 を確認する。

selfなら外部process/worktreeを起動せず、roles.jsonのself_prompts.implementを司令塔が実行する。外部成果は実Request/Resultのrole/agent/commit/work_dirと照合し、停止確認後に対象差分だけを確認して既存PR branchへ統合する。応答successをテスト合格/commit成功とみなさない。既存PR以外のbranch/PRを作ってpushしない。結果の転記と対象差分の取込後に、`$IMPLEMENT_RUN` を cleanup する。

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

Requestはそのattemptの実request.json、source_rootはcommitを持ちoriginがPR repoと一致するcheckout。未push commitのobjectはlinked worktreeと共有されるので、`--source-root` にはlinked worktreeではなくmain checkoutを渡す（linked worktreeからは `git worktree list` の先頭等の既存main確認手順で特定する）。外部担当はrunner worktreeを対象codeのrootにし、旧別attemptを探さない。外部担当の正確なmodel指定はpr-reviewのruntime手順どおり（Piの実PI_PROVIDER/PI_MODEL、Codexは省略、agy・Muse は `--request` が必須で `--model-name` は通常省略し、helper が同じ試行の開始情報からモデル・セッションを観測する）。prepareのdiff_command/base/HEAD、destination/state/draftをそのまま使い、live gh pr diffを混ぜない。prepareだけのprepared objectを「指摘なし」にしない。

**担当が `self` の自己レビュー（PR 修正ループまたは単独実行）。** 司令塔が自分で行い、runtime を問わず（agy を含む）次の形で呼ぶ。`--request` は渡さない。単独実行では、`ROUND_DIR` の作成の記録が単独（`run` が `ROUND_DIR` と同じ、`cycle` が null）を示すときだけ、この経路をループ無しで使える。

```bash
uv run --project "$TOPLEVEL/tools/devenv" --locked python \
  "$TOPLEVEL/.agents/skills/pr-review/scripts/review_run.py" prepare \
  --pr "$PR_URL" --runtime "$RUNTIME" [--model-name "$CURRENT_MODEL"] \
  --self-review-planning "$PLANNING_JSON" --self-review-owner "$ROUND_DIR" \
  --review-commit "$LOCAL_HEAD" --source-root "$SOURCE_ROOT" \
  --records-comments "$COMMENTS_JSON"
```

- `--self-review-planning` には下の `run_roles.py` に渡した `--planning-file` を、`--self-review-owner` には `--owner` に渡した `ROUND_DIR` をそのまま渡す。helper は、`run_roles.py` が残した 1 回枠の証跡（`.recovery` があればそれ、無ければ `.reservation`）とその `owner_id`、証跡の出力先の `roles.json`（`rejection` が null で、self-review が `self` に割り当てられている）を読み取りだけで照合する。`ROUND_DIR` の作成の記録が単独実行を示すときは、この共通の照合で受け付けるが、runner の試行の中なら拒否する。記録が無い・読めないときは従来どおり現在のループの run（ロック・`running`・計画中のサイクル・司令塔の runtime）を照合する。記録がループの run を指すときは、それに加えてロックの `run_dir` と最新の計画中のサイクルの番号が記録の `run`・`cycle` と一致することを求める。lock が消えていても単独実行に切り替えない。合わなければ `prepare.self_review` で拒否する。
- `--model-name` は `.agents/review-records.md` 3章の「司令塔のモデル」の表のとおりにする。レビュー時点の値を得られなければ省き（`<runtime>-unobserved` で保存する）、Codex は渡さない。`run.json` の `controller.model` や planning の `planner.model`（開始時の記録キー）を観測値として渡さない。
- `run_roles.py` が終了コード 1 を返した batch では、この `prepare` を実行しない（下の「回数と受け取り」）。
- `complete` が実行記録を確定できなかったときは、公開を取り消して `check: complete.run_record` の `stop` を返す。やり直しは無く、下の「失敗した run からの復旧（1 回だけ）」の規則で続けられなければ止まる（pr-review の `references/noninteractive.md` の「complete」）。

自己レビュー担当にはpr-reviewの本体と `.agents/skills/pr-review/references/noninteractive.md` を読み、complete/fail/cleanupを通常入口で行うことまで明示する。出力はcompleteの実payload。`run_roles.py` はランタイムを問わず外部 self-review を返却前に照合する。agy・Muse では同じ試行の開始時のモデル・セッションを保存成果と停止後の runner の観測に照合する。Muse の停止後のモデルは `run.usage` で確かめる。司令塔は実試行の state/exit/stop、`self_review` の判定と payload、依頼への帰属、PR/local commit、成果 2 件の組とハッシュ、active 数、cleanup と残存パスを照合する。補い・再回収・拒否の読み方は「担当の結果の受け取りと形式の不備」に従う。保存後の成果を直接修正せず、担当が観測できなかった値を設定から補わない。

### 修正確認の固定入力

`FIX_INPUT` は #562 の7項目だけ。repositoryはrequestと同じ修正のworktree（HEADがto）、from=source_head、to=local revision、fix_idsは採用した元ID、fix_sectionsは採用変更/検証を含むSpec Fix節の全文。issue-to-pr の run では、fix-check の依頼の前にも 1 節の照合（`isolate`）を行い、出力の `worktree` を repository にする（`--adopted` は to）。verified_fileは確認済み一覧の絶対パス、review_dirは専用保存先の絶対パス。既存parserでv1/v2を検査し、一覧のpr/source HEADをrequestと照合してから1回枠を予約する。終了コード 2 の読み方と通常の入力・設定・環境の直し方は 1 節の「起動前の拒否の読み方」に従う。今回未予約・未起動で `cause: fix_input` なら、`FIX_INPUT` を上の 7 項目で作り直す。`repository`・`from`・`to` は依頼に合わせ、`verified_file` は同じ PR・`source_head` の確認済み一覧にする。`cause: staging` なら独立した staging を作り直し、planning・`--output-dir` を resolve 後も `review_dir` の外に置く（#891）。`cause: planning` は下の「planning の照合と訂正」へ、予約・lock の拒否は下の原因別の手順へ進む。出力先の親や入れ子の起動が安全かを helper の事前検査だけに任せず、出力先は既存の作業ディレクトリの中に新しく作る。自己レビューの範囲（baseからrevisionまでのPR全体。採用した修正だけに狭めない）は `run_roles.py` が依頼文の末尾に入れるので、司令塔は依頼文で範囲を狭めない。修正の確認（source_head → revision）は fix-check が行う。

PR再レビューの保存とfix-check監査が混ざらないよう、司令塔が自分の一意なscratch内に **独立したfix-check stagingレビュー領域**を作る。必要な確認済み入力だけをコピーし、input/保存先のsymlinkを使わない。stagingはreview_dirとして渡す正式な保存先で、外部担当はそこへ直接書かない。変更が観測されたら消去せず、acceptedに見せない。accept/validator後に、司令塔が成果2件を同じ内容でREVIEW_DIR/verifiedへ取り込み、要約mdを作る。既存成果と同名で異なる内容なら無断上書きせず止める。

`REVIEW_RUN="$ROUND_DIR/self-review-1"` とし、再依頼では番号を増やす。`--owner` には通常入口で自分が作った一意の `ROUND_DIR` の絶対パスを渡す。出力先の親や依頼の一致だけでは所有を証明できないので、helper は lock・`.reservation`・`.recovery` に `owner_id` を記録し、lock と予約の証跡を調べるときは `--owner` と完全一致で照合する。`self` が self-review の割り当て（一次担当・fallback）にあるときは、ループ・単独実行にかかわらず `--owner` と `--controller-runtime` を必ず渡す。どちらかを省いたとき、`--controller-runtime` が未登録または `self_review` が偽のときも、`run_roles.py` が予約を書く前に拒否する（`owner_id: null` の予約は、枠を使った後で担当が `self` の自己レビューの `prepare --self-review-planning` にも拒否される）。`self` が割り当てに無い場合だけ、`--owner` を省略して新しく起動することはできるが、`owner_id: null` の記録を復旧・退避には使えない。

再開時の新しい `ROUND_DIR` は前の所有 ID とは別である。前の `ROUND_DIR` を `--owner` に渡してよいのは、下の「失敗した run からの復旧（1 回だけ）」の「再開時の所有」にある 2 つの条件がそろうときだけ。会話に残した作成結果、`LOOP_CHAIN` が指す run の `cycle-<n>.json`・`role_runs`、停止時に報告した完全パスは、その (2) の再開元の run を特定する手段として使う。これらの根拠だけでは渡せない。拒否の `actual` や証跡から読んだ `owner_id` をそのまま渡さない。証明できなければ他者の記録と同じく保全する。

```bash
uv run --project "$TOPLEVEL/tools/devenv" --locked python \
  "$TOPLEVEL/tools/agent_runner/with_keys.py" -- \
  python "$TOPLEVEL/.agents/skills/review-fix-planning/scripts/run_roles.py" \
  --phase self-review --request "$ROLE_INPUT" --output-dir "$REVIEW_RUN" \
  --planning-file "$PLANNING_JSON" --fix-input "$FIX_INPUT" --owner "$ROUND_DIR" \
  --controller-runtime "$RUNTIME"
```

`with_keys.py` は、ランチャー起動セッションでも runner に key を届ける wrapper である（`.devcontainer/README.md` の「API トークン」節）。

任意: `--template <path>`、`--assign self-review=<agent|self>`、`--assign fix-check=<agent|self>`。役割は各1担当で明示fallbackだけ。review rolesのwrites=False/result_shape=jsonは必須。境界を保って投影できない設定はエラーで、同モデル除外を捨てたりfallbackを追加したりしない。accept/validatorと成果の取込み後に、`$REVIEW_RUN` を cleanup する。

外部の担当（self以外）に割り当てた役割には、その役割の書き込みをrunnerの作業範囲の指示の例外（Caller-authorized exceptions）として渡す。self-reviewはpr-reviewのhelperの書き込み先（`pr-review/scripts/review_run.py` の `helper_write_exceptions`。保存先はブランチ名を使わず `#<PR>-*`、Gitの書き込み先はrequestの `repository` の共有ディレクトリ）、fix-checkは `review-verify/scripts/dispatch.py` の `fix_check_write_exceptions` に、fix-check を外部に割り当てたときだけ `fix-check-result.json`（作業 worktree の親ディレクトリ、`<output_dir>/<request id>/attempt-<n>/fix-check-result.json`）を 1 回だけ書く例外を 1 件足す。runnerは全役割に同じ一覧を付けるので、各行の末尾に `(self-review role only)` / `(fix-check role only)` を付ける。selfの役割には何も求めず渡さない。self-reviewの一覧を作れない（親のmain worktreeを解決できない）ときは、1回枠を予約する前にexit 2で止まる。

fix-check を外部に割り当てたときだけ、`run_roles.py` は run ごとの token（`uuid4().hex`）を作り、fix-check の依頼文に「最終応答と同じ JSON object に `"token": "<token>"` と `"request_sha256": "<作業 worktree の親ディレクトリの request.json の SHA-256>"` を加えたものを、同じ親ディレクトリの `fix-check-result.json` に 1 回だけ書いてから最終応答を返す」を足す。一次担当と fallback は `request_id` を共有するので、保存内容は試行ごとの `request.json` の SHA-256 で試行に結び付ける。

起動の後、元の batch の全試行が停止確認済みで `outside_changes` が空で、fix-check の結果がちょうど 1 件でその `state` が `failed`（最終応答を失った）ときだけ、fix-check の試行を新しい順に調べ、候補ごとの受け取り条件をすべて満たす最初の試行を選ぶ。最終応答が `success` のときは保存候補を読まない・検査しない（使わないファイルの内容で run の記録が残らなくなるのを避ける）。候補ごとの条件は `review-verify/scripts/dispatch.py` の `evaluate_saved_candidate` に 1 か所で定義し、起動側の候補選びと `accept` の `saved_result_payload` がこの同じ評価を使う。試行の条件: 停止確認済み・終了コード 0・`state` が `response_failed`・`invalid_result`・`missing_result` のいずれか・隣の `request.json` が読め、binding（`run_id` = batch の `run_id`・`request_id`・`agent_id`・`role: fix-check`）と `work_dir` が記録と一致する。ファイルの条件: `request.json` の隣に `fix-check-result.json` があり、`O_NOFOLLOW` で開いて通常ファイルであることを確かめて 1 MiB を上限に 1 回だけ読め、UTF-8 の JSON object で、`token` が今回の依頼の token と一致し、`request_sha256` がその試行の `request.json` の SHA-256 と一致し、照合用メタデータを除いた本文を `json.dumps(..., ensure_ascii=False)` で UTF-8 にし直せる。本文の条件: メタデータを除いた object が、その試行の実測 identity から作った verifier を適用した publish と同じ `inspect_payload`（依頼の `fix_ids`・`from`/`to` の inventory の再生成・PR・形式・判定・`skill` と `verifier.provenance.skills` の照合）を errors なしで通る。実測の verifier は試行ごとに先に作り、作れない試行（担当が今の設定に無い）は落とす。検査が送出する例外（FindingsError・OSError・CalledProcessError）は `make_payload_check` と同じく保留として accept に判断を任せる。それ以外の検査の例外は固定の理由で候補を落とす。一次担当が保存した後に fallback が起動した場合も使える: 条件を満たさない後続の試行（終了コードが非 0・断片 JSON・token の不一致・本文が別の HEAD や形式の不備・本文の `skill` が実測の verifier と一致しないなど）は、条件を満たす先行の試行の候補を隠さない。ファイルがあるが条件を満たさない試行は `skipped: [{"attempt", "reason"}]` に短い理由だけを残して次へ進む（ファイルの無い試行は記録しない）。理由はコードで定義した固定の短い文だけで、本文由来の文字列（キー名・値・場所）は含めない。秘密の検査は、選んだ試行の本文（照合用メタデータ `token`・`request_sha256` を除く）だけを対象にする: 起動した process の環境と各試行の `LaunchSpec.env` に `tools.agent_runner.environ.secret_values` を適用して起動側のメモリにだけ集めた実値が本文の文字列に含まれないことと、本文を UTF-8 にしたものの `.agents/scripts/secret_scan.py` の gitleaks の検査。メタデータは起動側が生成した値なので、誤検出の原因にしない。選んだ本文に秘密の実値や gitleaks の検出があれば、先行へ戻らず保存結果を使わない（`sensitive_paths` と同じ batch 全体の停止）。`sha256` は本文だけでなく、読んだファイル全体のバイト列で計算する。`fix-check-receipt/dispatch.json` に `saved_result` を足す。形は `{"token", "file_name": "fix-check-result.json", "path", "sha256", "checked": ["runner_secrets", "gitleaks"], "unavailable": null, "attempt"（選んだ試行の番号。1 始まり）, "verifier", "skipped"}`。`verifier` は `observed_verifier` と同じ変換を、batch の状態によらず選んだ試行の実測 identity に適用したもの。どの試行も選べなければ `unavailable` に理由（ファイルが無ければ `no saved result`、あるが条件を満たさなければ `no eligible saved result`）を、選んだ試行の本文が秘密の検査に通らなければ `runner secret value found`・`gitleaks` だけを残し、内容と秘密の値は記録しない。`accept` はファイルを 1 回読んだバイト列を同じ評価に渡し、SHA-256 の照合と本文の検査をその同じバイト列に対して行う（読み直さない）。`accept` が保存結果を使う条件は「回数と受け取り」を参照。

self-review・fix-checkには、runtimeが `codex` の担当も、一次担当にもfallbackにも割り当てられない（#731）。codexは `writes=false` の役割を `-s read-only` のsandboxで起動し、uvのキャッシュ・一時ディレクトリ・保存先のどこにも書けないので、pr-review・review-verifyのhelperを起動できず、1回枠だけを消費する。run_rolesは設定を確認した段階で止まる。判定は `review-verify/scripts/dispatch.py` の `assigned_read_only_sandbox`（loopのinspectとdispatchのfix-checkも同じ判定を使う）。implementは対象外（`workspace-write` で起動する）。これとは独立に、inspect・外部self-reviewはpr-reviewのprepare対応（`review_run.py` の `PREPARE_RUNTIMES`）外のruntimeの担当を、一次担当・fallback（selfの後ろも含む）とも起動・予約の前に拒否する（#971）。fix-checkはこの検査の対象外。入口は `run_roles.py` の `reject_review_agents` で、loopのstart・check-optionsも同じ入口を使う。

### 失敗した run からの復旧（1 回だけ）

終了コード 1 では `pending_self` を実行しない。終了コード 1・2 とも `rejection` と保全した実体を読み、今回未予約・未起動で入力だけが違うなら上の手順で訂正する。以前の予約があるか、今回消費した可能性があるなら通常起動を重ねず、下の条件で `--recover-from` を選ぶ。予約後の planning は復旧前に更新しない（予約時のハッシュが合わなくなる）。元の repository・PR・`source_head`・`revision`・担当を維持し、新しい staging の `--fix-input` と未使用の `--output-dir` を使う。`PREVIOUS_REVIEW_RUN` は予約の証跡に対応する失敗 run の `--output-dir` にする。

**planning の照合と訂正（`cause: planning`）。** 通常起動・復旧とも予約の分類より先に planning を照合する。元のサイクルの記録と SKILL.md 5 節の手順 5 から `REVIEW_DIR/verified/<source HEAD12>.planning.json` を特定し、`pr`・`reviewed_head` と、隣の `.reservation`・`.recovery`・`.review-lock` を確かめる。パスの写し違いなら参照先だけを直す。別のファイルで 2 つ目の枠を作らない。所定のパスに planning も予約・復旧・lock の記録も無いときだけ新規に仮の planning を作る。

所定のパスの自分の仮の planning の `pr`・`reviewed_head` を訂正するには、helper と同じ、名前を変えないガードを使う。`PLANNING_JSON` は特定した絶対パスを指す。planning とガードは、存在する場合にそれぞれ symlink でない通常ファイルであることを確認し、確認できなければ操作しない。次の `<照合と訂正のコマンド>` は、後述の照合・バックアップ・訂正をまとめて実行するコマンドに置き換える。

```bash
flock -n "$PLANNING_JSON.review-guard" <照合と訂正のコマンド>
```

ガードを取れなければ変更しない。取得したまま、所定のパス・所有を確かめ直し、`.reservation`・`.recovery`・`.review-lock` が無く、planning が自分の仮の v2 文書（`outcome: stopped`、`comment_id: null`、`activities` に `pre_push_review` なし）である場合だけ、元の内容を `<planning>.bak-<unix 秒>` に上書きせず保存し、同じパスの `pr`・`reviewed_head` を依頼に合わせる。新規作成のときもガード内で何も無いことを確認する。所有や未予約が不明なら変更しない。ガードを外してから helper を再実行する。ガードのファイルそのものは消したり動かしたりしない。

**通常起動が lock・予約で拒否されたとき。** 所有 ID、依頼の一致、helper の停止は別々に確かめる。依頼は PR・`source_head`・`revision`、予約の証跡では担当も照合する。成果が見当たらないことや経過時間は停止の証拠ではない。同じ process も実行中として扱う。

| `cause` と観測 | 条件を満たす操作 |
| --- | --- |
| `lock_active`（ガードの競合、または lock の helper が実行中） | 先行の helper が終わるのを待ち、同じコマンドを 1 回だけ実行する。予約が残ったらその診断で判断する。 |
| `lock_stale_own`（同じ所有・依頼、停止済み、未予約） | 同じ self-review のコマンドに `--release-stale-lock` を付ける。helper がガード内で所有・依頼・停止・予約の有無・inode を照合し直し、lock を `<lock>.stale-<unix 秒>-<乱数>` に退避してから通常の予約を行う。lock がなければ退避は行わない。既に予約等があれば退避せず、予約の診断を読む。 |
| `lock_stale_own` / `reservation_own`（`--owner` を省略し所有を未照合） | 上の再開時の所有の規則に従い、自分の記録と一致する `ROUND_DIR` を証明できる場合だけ `--owner` を付けて実行し直す。 |
| `lock_stale_other` / `lock_unknown` | 不一致・所有 ID が null、あるいは旧形式（空の lock を含む）・停止不明は保全し、退避しない。 |
| `reservation_own`（自分の予約、依頼一致、停止済み、`.recovery` なし） | `next_operations` に示された証跡の出力先で、下の `--recover-from` を使う。証跡や出力先を確認できなければ進まない。 |
| `reservation_own`（証跡の helper が実行中・不明） | 実行中なら停止を待って同じコマンドを 1 回だけ実行する。不明・process の識別が無い旧形式なら保全し、復旧しない。 |
| `reservation_own`（停止済みだが復旧の案内が無い） | 証跡だけがあって予約が無い、または証跡の出力先が不正なら、記録を保全して元のサイクルと照合する。通常起動・復旧は重ねない。 |
| `reservation_other` / `reservation_unrecorded` / `recovery_limit` | 所有・依頼が異なる、証跡が読めない・無い、または復旧の記録がある場合、保全する。別の枠を作らず、記録を上書きしたり手で外したりしない。 |

**`--recover-from` を使うとき。** 次は例。`REVIEW_RUN` には今のセッションの `ROUND_DIR` の下の次の未使用番号を使う。復旧では lock は退避しない。`--owner` には予約を作った run の `ROUND_DIR` を渡す。同じセッションでの復旧なら通常入口で作った同じ `ROUND_DIR`（`--owner "$ROUND_DIR"`）、セッションをまたいだ再開なら下の「再開時の所有」で照合した前の `ROUND_DIR`（`--owner "$PREVIOUS_ROUND_DIR"`）にする。再開のセッションで新しく作った `ROUND_DIR` は渡さない。`RUNTIME` は通常例と同じ司令塔の runtime（ループでは `run.json` の `controller.runtime`、単独では開始時の値）である。

```bash
REVIEW_RUN="$ROUND_DIR/self-review-2"
uv run --project "$TOPLEVEL/tools/devenv" --locked python \
  "$TOPLEVEL/tools/agent_runner/with_keys.py" -- \
  python "$TOPLEVEL/.agents/skills/review-fix-planning/scripts/run_roles.py" \
  --phase self-review --request "$ROLE_INPUT" --output-dir "$REVIEW_RUN" \
  --planning-file "$PLANNING_JSON" --fix-input "$FIX_INPUT" \
  --owner "$PREVIOUS_ROUND_DIR" --recover-from "$PREVIOUS_REVIEW_RUN" \
  --controller-runtime "$RUNTIME"
```

**再開時の所有。** 前の `ROUND_DIR` を `--owner` に渡してよいのは、次の 2 つがそろうときだけとする。(1) `$REVIEW_DIR/verified/round-dirs/<その ROUND_DIR の名前>.json` があり、その `round_dir` が完全パスと完全一致し、`pr` が同じ（通常入口の作成の記録）。(2) その記録の `run` が、再開元として独立に特定した run と一致する。ループではロック・`LOOP_CHAIN`・`status --run` で特定した引き継ぐ run の `run_dir`、単独実行では停止の報告に書いた `ROUND_DIR` の完全パス。拒否の `actual`、証跡・出力の `owner_id` は作成の記録や再開元の代わりにしない。どちらかが欠ける `ROUND_DIR` には `--owner` を付けず、他者の記録と同じく保全する。「PR全体の自己レビュー」の節の再開時の所有の規則にある根拠（会話に残した作成結果、`LOOP_CHAIN` が指す `cycle-<n>.json`・`role_runs`、停止時に報告した完全パス）は (2) の再開元を特定する手段として使い、記録の無い `ROUND_DIR` にはそれらの根拠があっても `--owner` を付けない（この節の規則を優先する）。

復旧してよいかは helper が判定する（`.agents/recoverable-failures.md`）。予約の証跡 `<planning_file>.reservation` と前回の出力先から未実施と判定したときだけ、復旧の記録 `<planning_file>.recovery` を planning の隣に残して起動する。planning は書き換えず予約は 1 件のまま。証跡と復旧の記録は中身が JSON でも名前に `.json` を付けない（`review_findings.py stats` は `verified/*.json` をすべて検査する）。復旧の記録を残したら起動に失敗しても復旧を重ねない。

| `--recover-from` の拒否の原因・観測 | 条件を満たす操作 |
| --- | --- |
| `recovery_input`: 新旧の出力先が同じ | 新しい `--output-dir` に替える。 |
| `recovery_input`: 所定の planning に `pre_push_review` がなく、前回の出力先に `roles.json` も `*/attempt-*` も無いと確認できた | `--recover-from` を外して通常起動へ。helper が予約を照合し直す。 |
| `planning`: 所定の planning と照合できない、または予約がないのに前回の出力先に記録・試行があるか、それらの不在を確認できない | 通常起動には戻さず、上の「planning の照合と訂正」の手順で所定の planning と予約・復旧の記録を確認する。 |
| `recovery_input`: 前回の出力先だけが証跡と違う | 証跡と元の依頼を照合し、`--recover-from` の値を証跡の出力先に直す。 |
| `recovery_input`: 証跡の PR・両 SHA・担当が依頼と違う | 所定の planning を確認した後、写し違いと確認できた値だけを予約時の依頼・`--assign` に戻す。意図して変えた値は戻さない。 |
| `recovery_input`: 証跡・lock の所有を未照合（`--owner` の省略） | 自分が作ったことを記録で示せる前の `ROUND_DIR` を `--owner` に付ける。 |
| `reservation_other`: 証跡・lock の所有が違うか null、または lock の依頼が違う | 保全し、復旧も退避もしない。 |
| `lock_active`（ガードの競合）または `recovery_unavailable`（lock・証跡の helper が実行中） | 停止を待ち、同じコマンドを 1 回だけ実行して照合し直す。停止不明・旧形式なら保全する。 |
| `recovery_unavailable`: 複数の予約、証跡が無い・読めない、証跡の出力先が不正、予約後に planning が変わった、前回の出力を調べられない、または前回の `roles.json` が読めない・未実施の記録でない・停止未確認 | 保全する。予約後の内容を戻したり、成果の不在だけで未起動と決めたりして復旧しない。保存済みの成果は受け取りの手順で扱えるか確認する。 |
| `recovery_limit`: `.recovery` がある、または前回の `*/attempt-*` があり、下の準備だけの失敗の例外に当たらない | 復旧を重ねない。`expected: preparation_failed_only` と `actual: launch_evidence`（試行のディレクトリに起動の形跡がある）・`launch_unverified`（記録に無い試行がある、読めないなど確かめられない）は、記録の上では準備だけの失敗だがディスクで未起動を確かめられなかったという診断で、復旧の許可ではない。試行と記録を残す。 |

**準備だけで止まった試行の例外（C-18c）。** 前回の出力先に `*/attempt-*` があっても、helper は次をすべて確かめたときだけ、試行の無い run と同じく 1 回だけ復旧する。(1) 前回の `roles.json` の全試行が停止確認済みで、CLI を起動する前の準備でだけ付く `preparation_diagnostic` を持つ（状態は `launch_failed` に限らない。`git worktree add` の非 0 終了は `response_failed` で記録される）。(2) ディスクの試行のディレクトリがすべて記録の試行に含まれ、中身が準備のファイル（`worktree`・`worktree.stdout.log`・`worktree.stderr.log`・`worktree.stdout.try-<n>.log`・`worktree.stderr.try-<n>.log`）だけで、`request.json`・`stdout.log`・`stderr.log` など担当の起動の形跡が無い。(3) 予約がちょうど 1 件、証跡の所有・依頼・停止・planning のハッシュ・出力先が一致し、復旧の記録が無い（試行の無い run と同じ検査）。どれかを確かめられなければ `recovery_limit` で拒否する。司令塔は試行を消したり記録を書き換えたりして例外に当てはめない。

`--recover-from` が終了コード 2 で拒否されたら、`rejection` の `cause` と `next_operations` を確かめ、使える正規の手段が残らないときだけ止まり、`stop_reason` に拒否の理由と復旧を試みたことを書く。終了条件の番号と、停止・所有・監査を確保できない、指定内で続けられない、方法を変えても同じ失敗が続き別の是正を尽くしたなどの具体的な根拠も記録する。

### 回数と受け取り

- PLANNING_JSONは司令塔が起動前に作る仮のv2 planning（SKILL.md 5節の手順5）。形は `.agents/review-findings.md` 6章のv2例と同じで、`outcome` は仮の `stopped`、`comment_id` はnull、`activities` に `pre_push_review` を入れない。共有定義の「サイクルの最後に書く」は、最後に同じファイルを更新することで満たす（共有定義は変えない）。
- run_roles.pyがpr/source_headを照合し、起動前に排他lockと一括置換で `activities.stage=pre_push_review` を1枠予約する。司令塔は手で予約しない。**この件数が自己レビュー呼出数**。同時/2回目は拒否。失敗/中断でも枠を戻さず、時間は未計測nullから始める。最後の更新でも予約の行を消さない。`--recover-from` の復旧は予約を足さない（件数は 1 のまま）。復旧の記録も件数に足さない。報告の出し直し（`--reemit-report-from`）も予約を足さない（件数は 1 のまま）。
- `roles.json`: `request`、実 `batch`、`self_prompts`、`review_changes`、`recovery`（復旧の記録の絶対パス。復旧でなければ null）、`reemission`（出し直しの記録の絶対パス。出し直しでなければ null）、`review_identity`、`self_review`（外部 self-review の照合結果。出し直しで受理した記録は `reemitted` に `kind: reemitted` の `record()` を持つ）、`saved_fix_check`（保存結果から回収した fix-check の request_id。無ければ null）、`rejection`（回収の拒否。該当しなければ null）、`runner_attachment`（追記の結果と診断）。通常の標準出力は `state`・`artifact_dir`・`pending_self`・`outside_changes`・`unprotected_changes`・`checkout_audit`・`review_changes` に加え、`rejection`・`supplemented`（補った欄と再回収の有無の要約）・`runner_attachment`（追記の状態。該当しなければ null）を返す。exit 0 は依頼の回収（self を含む）、1 は失敗/未停止/領域変更、2 は入力/設定/起動失敗（stderr に要約、標準出力に `state: refused`・`stage`・`launched`・`reservation`・`rejection`。今回の `roles.json` が無いこともあるので、まず 1 節の「起動前の拒否の読み方」に従う）。保存結果が下の受け取り条件 (1)〜(5) をすべて満たす（候補ごとの条件を `accept` と同じ `evaluate_saved_candidate` で評価し、秘密の検査も通って `saved_result_payload` が payload を返す）fix-check は回収済み（`saved_fix_check`）として扱い、その runner の失敗は終了コードと `rejection` に数えない。終了コードと `rejection` はほかの失敗だけで決まり、runner の記録（`batch` の state）は書き換えない。保存結果が条件を満たさなければ、その fix-check の失敗は従来どおり数える。本文の検査（条件 (5)）は起動側でも `accept` と同じ `evaluate_saved_candidate` で実測の verifier を適用して行い（publish と同じ検査）、`accept` が同じ関数で評価し直してから公開する。起動前の checkout 監査の拒否は 1 で、`checkout_audit` と `rejection` を読み、`roles.json` の保存や担当の起動を前提にしない。exit 0 はレビュー合格ではない。出し直しの run の終了コードは staging の監査の条件（`review_changes == []`）を求めない（修正の確認を起動しないので `review_changes` は null）。領域変更は runner が保護する checkout（request の `repository` の checkout と main worktree）の変化（条件を満たす clean な detached main HEAD の移動を除く）と監査できない登録（`outside_changes`）で、fix-check の staging は別途 `review_changes` で監査する。`unprotected_changes` はほかの checkout の変化・回収（多くは他セッションの worktree）とこの main HEAD の移動を含む観測で、終了コードに影響しない。
- all-self/混合のself_promptsは司令塔が実行（失敗した run の終了コード 1 のときは実行しない。上の復旧の手順）。実行していないものを完了にしない。レビューと修正確認の両方を回収する。
- 報告の出し直し（`--reemit-report-from`）は、通常の self-review の run が終了コード 1 で、`rejection.next_operations` が `--reemit-report-from` の操作を提示し、`<planning>.reemission` が無いときだけ使う。出し直しは 1 回だけで、記録があれば helper は起動前に `reemission_limit` で拒否する。予約は 1 件のまま。helper は予約の（元の run が復旧の run だった場合は復旧の記録の）出力先が前回の run であること、予約の各役割の担当一覧が前回の run と一致すること、planning の `pre_push_review` がちょうど 1 件であることを照合する。`--owner` は元の run と同じ `ROUND_DIR` を渡す。`--fix-input` は受け付けない（修正の確認を起動しない。渡されたら起動前に拒否）。`--recover-from`・`--release-stale-lock` との併用も拒否する。修正の確認の受け取り（元の run の `fix-check-receipt` の `accept`）は出し直しと独立に行う。出し直しの run は `fix-check-receipt` を作らない。`PREVIOUS_REVIEW_RUN` は失敗した run の `--output-dir`、`REVIEW_RUN` は次の未使用の番号にする。`RUNTIME` は通常例と同じ司令塔の runtime（ループでは `run.json` の `controller.runtime`、単独では開始時の値）である。

```bash
REVIEW_RUN="$ROUND_DIR/self-review-2"
uv run --project "$TOPLEVEL/tools/devenv" --locked python \
  "$TOPLEVEL/tools/agent_runner/with_keys.py" -- \
  python "$TOPLEVEL/.agents/skills/review-fix-planning/scripts/run_roles.py" \
  --phase self-review --request "$ROLE_INPUT" --output-dir "$REVIEW_RUN" \
  --planning-file "$PLANNING_JSON" --owner "$ROUND_DIR" \
  --reemit-report-from "$PREVIOUS_REVIEW_RUN" \
  --controller-runtime "$RUNTIME"
```

起動前に helper が照合するのは: 前回の `roles.json` の依頼が今回の依頼と一致すること、外部 self-review の結果がちょうど 1 件で `self_review` の照合結果が `rejected` であること、元の試行（その結果の最後の試行）が停止確認済み・終了コード 0 で `state` が出し直しの対象であること（Muse は `success`、ほかのランタイムは `success`・`response_failed`・`invalid_result`・`missing_result`）、元の試行の payload が `status: failed` を明示していないこと、元の `request.json` の binding が batch の記録と一致すること、成果 2 件の保存が終わっていること（実行記録で照合）、未照合の成果が残っていないこと、batch の全試行が停止確認済みで `outside_changes` が無く、どの試行にも `sensitive_paths` が無いこと。1 つでも満たさなければ何も起動・記録せず終了コード 2、`stage: reemission`、`rejection.errors` に全件。通れば同じガードの中で `<planning>.reemission` を排他作成してから、元の試行の実担当・fallback 空の設定で self-review だけを起動する。記録を作った後に起動が失敗しても、出し直しを重ねない。担当はレビューをやり直さず、保存済みの成果を変えず、読み取りだけの helper を 1 回実行して標準出力の JSON をそのまま最終応答として返す。

```bash
uv run --project <tool_root>/tools/devenv --locked python \
  <tool_root>/.agents/skills/review-fix-planning/scripts/run_roles.py reemit-report \
  --record <planning>.reemission --work-dir <この試行の worktree>
```

受け取りは、出し直した結果の最後の試行に `match_reemitted_report`（元の試行・元の `request.json` の SHA-256・binding・保存先・PR・両 HEAD）を適用し、続けて `validate_accepted` を通す。agy は元の試行の init、Muse は元の試行の開始情報と停止確認済みの成功時の観測で照合する。元の Muse の実行記録に runner 欄があれば一致も確かめる。出し直した batch の `sensitive_paths` と未照合の成果を再検査し、成果の SHA-256 が `.reemission` の記録と一致することを確かめる。受理した Muse の実行記録には元の試行の観測を追記する。受理は `self_review[].verdict: accepted` と `reemitted`、拒否は `problems` 全件で、成果を変えず `preserved` に残す。`pending_self` は空、`review_changes` は null。

- `fix-check-receipt/dispatch.json` は既存dispatcherの固定request/verified/skill/time_limits/snapshot/verifierと、同じbatchからfix-checkだけを抽出した実結果と、`saved_result`（起動側で検査した保存結果の記録。「修正確認の固定入力」）。誰かが停止未確認ならaccept可能なsuccessを作らない。外部結果は次で受け取る。

```bash
uv run --project "$TOPLEVEL/tools/devenv" --locked python \
  "$TOPLEVEL/.agents/skills/review-verify/scripts/dispatch.py" accept \
  --run-dir "$REVIEW_ARTIFACT_DIR/fix-check-receipt"
```

acceptはstate/全attempt stop/outside changes/保存先監査、payloadがverified/inventoryだけ、道具の全候補/claims/termsの保持、fix_ids、schema/judgmentを確かめて成果2件を保存する。担当の「passed」だけを取り込まない。receipt に `saved_result` があり batch が `success` でないときに限り、次の条件をすべて満たす保存結果を payload として最終応答と同じ検査に通す（満たさなければ従来の拒否に、保存結果を使えなかった理由を全件足す）: (1) 結果がちょうど 1 件で、`saved_result.attempt` が指す保存した試行が停止確認済み・終了コード 0・`state` が `response_failed`・`invalid_result`・`missing_result` のいずれか。その結果の全試行（先行・fallback を含む）が停止確認済みで `sensitive_paths` が無い。(2) 保存した試行の `request.json` が読め、binding（`run_id` = batch の `run_id`・`request_id`・`agent_id`・`role: fix-check`）と `work_dir` が記録と一致し、保存内容の `request_sha256` がその `request.json` の実ファイルの SHA-256 と一致する。(3) ファイルが `request.json` と同じディレクトリの `file_name` にあり、symlink でない通常ファイルで、1 MiB 以下、UTF-8 の JSON object で、`token` が `saved_result.token` と一致する。(4) `saved_result.unavailable` が `null` で、ファイルの今の内容の SHA-256 が `saved_result.sha256`（`run_roles.py` が記録したファイル全体のハッシュ。起動側の秘密の実値と gitleaks の検査は `token`・`request_sha256` を除いた本文を対象にしたもの）と一致する。(5) `token`・`request_sha256` を除いた object が、`saved_result.verifier` を実測の verifier として適用した publish と同じ `inspect_payload`（依頼の `fix_ids`・`from`/`to` の inventory の再生成・PR・形式・判定・`skill` と `verifier.provenance.skills` の照合）に通る。候補ごとの条件（保存した試行の停止・終了コード・state・binding・`work_dir`・ファイル・`token`・`request_sha256`・本文の `inspect_payload`）は起動側の候補選びと同じ `evaluate_saved_candidate` で評価し直し、本文の検査はどちらでも実測の verifier を適用する。batch 全体の条件（結果がちょうど 1 件・全試行の停止確認・`sensitive_paths` の不在）と record との照合（`attempt`・`path`・`sha256`・`unavailable`・`verifier`）は従来どおり。使う場合、`batch.state` の拒否と `recorded_payload_issues` は行わず（停止・監査・`outside_changes`・保存先の変化の検査は従来どおり）、publish は保存結果と `saved_result.verifier` を使い、`accept.json` に `source: saved_result` とファイルのパス・SHA-256 を残す。`accept` の再実行（予定の照合）も同じ選び方で同じ payload を作る。完了を名乗る定型文だけでファイルが無い場合、別の依頼（token・場所・binding が違う）・別の HEAD（inventory の `from`/`to` が違う）の結果は受け付けない。selfのdispatchはacceptへsuccessに変換せず、司令塔がpromptを実行し、既存review_findings.pyのvalidate（verified-fileとstatement-candidates）を通して保存する。自分のmodel/runtime/provenance、実時間を記録し、外部担当のidentityを捏造しない。

fix-check自身の指摘（sources空）は `fix-check#V-<n>@<to HEAD12>` として判断する。全候補をH/D1/N/Hold/Unverified/Skipで扱う。Skipだけならpushを妨げないが必要確認不足は成功にならない。必須Fixは司令塔が修正する。修正でpushするHEADが `to` と変わるときは、SKILL.md 5章の7の3つの条件をすべて満たす場合だけ追加のレビューなしでpushし、満たさなければ同じ項の `stop_reason` でstoppedにする。2回目のfix-check/別model/別名phaseで上限を回避しない。

### 担当の結果の受け取りと形式の不備

**helper が行うこと。** `run_roles.py` は `--phase self-review` の外部担当にだけ、役割ごとの最小の形を確かめる `payload_check` を runner に渡す。self-review は object で `status` が `success` / `failed`、または `status` が無く `cleanup` が文字列。fix-check は `verified` が object の報告。この検査は余分なキーだけでは拒否しない。役割の形でなければ、runner は `invalid_result` として割り当て済みの `fallback` を試せる。最小の形を満たしても、内容の受理は self-review の照合または fix-check の `accept` で決める。

外部 self-review は、報告の `review_file` の親がこの PR の保存先ならそこを使い、そうでなければ planning の親の親がこの PR の保存先と確認できる場合だけそこを `REVIEW_DIR` とする。試行の依頼と成果の組を照合し、写し違いは成功した実行記録が裏付ける値だけ補って再検査する。agy・Muse は `status` の補いだけを必須照合（`review_identity.validate_result`）の入力に渡し、同じ試行の成功・停止・終了コード 0、試行の worktree と `request.json`、開始時のモデル・セッションと保存時・runner の観測の一致を要求する。保存済みの成果や元の報告を書き換えない。

agy・Muse 以外で最終報告だけを回収できなかった場合、最後の試行が `response_failed`・`invalid_result`・`missing_result` のいずれか（役割の結果もこのいずれか）で終了コード 0、全試行が停止確認済み、`outside_changes` が無く、実 `request.json` が読めて `status` の明示が無いときに限り、実行記録から再回収を試す。成功した実行記録と依頼・成果の組が照合でき、`status` を補えることが必要。先行の試行は再回収しない。ランタイムを問わず、失敗した試行が残した未照合の成果も調べ、照合した試行の成果の組だけをその試行の検出分から除く。未照合の成果が残るか、batch のいずれかの試行に `sensitive_paths` があれば、補い・再回収ができても外部 self-review を受け付けない。

`roles.json` の `self_review` は、`request_id`・`actual_agent` ごとの `verdict`（`accepted` / `rejected`）、受理した `payload`、`supplemented`・`recovered` の根拠、`review_file`・`findings_file` とそれぞれの SHA-256（`review_sha256`・`findings_sha256`）、`problems`・`preserved`・`supplementable`・`warnings` を持つ。後片付けが `success` ではないという警告があれば、残存パスを確かめる。拒否した外部 self-review は runner が `success` とした場合だけ結果を `invalid_result` にし、runner が既に失敗にした `state` は変えない。再回収して受理した場合も runner の失敗は記録に残るが、他の回収・停止・監査の条件を満たせば終了コードは 0 になる。

**司令塔の読み方。** 終了コード 1 では標準出力の `rejection`（`scope`・`target`・`errors` 全件・`preserved`・条件付きの `next_operations`）と `roles.json` の `self_review` を読み、終了コードだけで `stopped` にしない。回収の記録が無い監査エラーでは `checkout_audit` などの診断と実体から状態を確かめる。`.agents/recoverable-failures.md` の「拒否と run の終了の区別」に従い、拒否した操作と対象を控え、停止・保存・対象/版/帰属・監査を照合し、原因に合う正規の操作を選ぶ。実行後は拒否した検査と影響する前段の検査をやり直し、元の工程に戻る。`next_operations` に載っていても、利用者の指定や操作の条件を満たさずに実行しない。`pending_self` と planning の扱いは、上の「失敗した run からの復旧（1 回だけ）」に従う。

| 原因 | 復旧の主体と手順 | 終える根拠（手段が残らないときの「最終停止の条件」） |
| --- | --- | --- |
| 外部 implement の `response_failed`・`invalid_result`・`missing_result` | 司令塔: 1 節の A で差分を確かめて取り込む。commit が無い・不足なら B で同じ担当に再依頼する。上限後は方法を変え、固定していない場合だけ条件付きで引き取る | 1（方法を変えても無進捗）・4（固定した担当で解消できない） |
| 外部 self-review・fix-check の報告が役割の形でない | runner: `invalid_result` として割り当て済みの `fallback` へ。無い・尽きた場合は次の各役割の扱いに進む | なし（回収できれば続く）。できなければ次の各役割の行 |
| 外部 self-review の `response_failed`・`invalid_result`・`missing_result`（JSON の代わりの作業報告を含む） | `run_roles.py`: agy・Muse 以外の最後の試行で条件を満たせば、保存済みの実行記録から報告を再回収し照合する。司令塔は `self_review` の `recovered` を記録する。Muse 以外では再回収できず成果 2 件が保存済みなら、司令塔が `--reemit-report-from` で同じ担当に報告だけを 1 回出し直させる（「回数と受け取り」）。Muse は未照合の成果を保全する | 4（成果が未保存で再起動が禁止）、3（成功と帰属を確認できない） |
| 一次担当がレビューを保存したが報告を回収できず、`fallback` も成果を残さずに失敗 | `run_roles.py`: 先行の試行は再回収せず、未照合の成果を保全して拒否する。報告の出し直し（`--reemit-report-from`）は成果 2 件の保存が終わった最後の試行が対象で、この行のように最後の試行が保存を終えていなければ起動前に拒否し、今の復旧の規則に従う | 4（最後の試行の成果が未保存）、3（先行試行の帰属を確認できない） |
| 外部 fix-check の報告が最終応答に載らない | `run_roles.py`: 試行の隣に保存された `fix-check-result.json` を起動側で検査し、receipt に `saved_result` を記録する。`accept`: batch が `success` でなく `saved_result` があるときだけ、「回数と受け取り」の条件で保存結果を最終応答と同じ検査に通して受け取る。報告が届いた場合の形式の不備は `accept` の補正が扱う | 4（保存結果が無い・検査に通らない場合の確認のやり直し） |
| self-review phase の試行の停止が未確認 | 司令塔: 再依頼・引き取り・worktree の登録解除をせず、`cleanup_roles.py` の `retained` で保全し、停止を確かめ直す | 3 |
| `timed_out`・`interrupted`（ホストの停止） | 司令塔: 停止を確かめ、成果が保存済みなら下記の第 2 段、無ければ第 3 段。利用者が中止した場合は再開しない | 3（照合不能）、4（再起動の禁止・利用者の中止） |
| `launch_failed`（準備だけで止まった `response_failed` を含む） | 司令塔: 担当を起動していなければ上の復旧手順へ。`--recover-from` の可否は helper が判断する。試行があっても、準備だけで止まったと記録とディスクで確かめられれば 1 回だけ復旧する（「失敗した run からの復旧（1 回だけ）」の準備だけで止まった試行の例外） | 1（上限と無進捗）、4（再起動の禁止） |
| `awaiting_authentication`・`awaiting_approval` | 司令塔: 人の操作が済んだかを再観測。済んでいても再起動の可否は `launch_failed` と同じ | 2（人の操作）、4（再起動の禁止） |
| `outside_changes` が空でない | 司令塔: 採用せず保全し、所有と変更元を確かめる。自分の操作の取り違えなら訂正する。監査できない変更は採用しない | 3 |
| fix-check の staging が起動前の snapshot から変化 | 司令塔: 消さずに保全し、`accept` に渡さず書き手を確かめる。自分の担当が書いた場合、確認の作り直しは 2 回目に当たる | 3・4 |
| agy・Muse 以外の self-review の binding・PR・HEAD・成果のパス・`active_findings` の写し違い | `run_roles.py`: 実行記録で裏付けられる欄を補い、再検査する | なし（補えれば続く）。写し違いでなければ次の行 |
| 実際に別の依頼・試行・HEAD の成果 | `run_roles.py`・司令塔: 採用せず、`preserved` の成果を保全する | 4（やり直しが必要） |
| agy・Muse の self-review の `status` 以外の写し違い | `run_roles.py`: `status` の補いだけを必須照合に渡す。ほかの欄で照合に失敗したら保全し記録する。成果が保存済みで条件を満たせば、司令塔が `--reemit-report-from` で報告だけを出し直す（agy は元の試行の init を、Muse は元の試行の開始と成功時の観測を使う）。受理した Muse の成果は元の試行の観測を追記して後段に渡す | 4（再起動の禁止）、3（後段で元の成功を確認できない） |
| agy・Muse の必須照合（開始時の観測・試行の worktree・`request.json`）の失敗 | `run_roles.py`・司令塔: 観測を補正で作らず、保全し記録する | 3 |
| `review_file` が無い・保存先の外 | `run_roles.py`: この PR の `REVIEW_DIR` を確定できれば実行記録で補う。ただし agy・Muse の必須照合にはパスの補いを渡さない。保存先を確定できなければ拒否して保全する | 3（保存先・帰属が不明） |
| 失敗した試行が残した未照合の成果 | `run_roles.py`: 照合済みの組以外を保全する。補い・再回収が通っても、未照合の成果が残れば受け付けない | 3（成功・帰属を確認できない） |
| `status` が無い | `run_roles.py`: `cleanup: success` で `reason` が無い場合だけ、実行記録から補う | なし（補えれば続く） |
| `status: failed`（`complete` の拒否・後片付けの失敗など） | `run_roles.py`: 成功に補わない。後片付けだけ失敗して成果が保存済みなら下記の第 2 段、成果が無ければ第 3 段 | 3（照合不能）、4（再起動の禁止） |
| batch の試行に `sensitive_paths` がある | `run_roles.py` は外部 self-review を受け付けず、パスを保全する。司令塔は隔離し、公開せずに再検査する | 3（漏えいの疑いを解消できない） |
| 受理した外部 self-review の runner 観測を実行記録へ追記できない | 司令塔: 下の追記手順で 1 回だけ再実行する。それでも失敗なら記録して続ける | なし |

**結果の出し直しは 3 段で扱う。** 同じ依頼に結び付くレビュー・確認の報告を取り直すことと、レビュー・確認そのものをやり直すことは区別する。

1. **今の版で 1 回の枠内で続けられる:** runner が成功とした self-review の写しの補い、agy・Muse 以外の self-review の保存済みレビューからの報告の再回収、保存済みの self-review の報告の出し直し（「回数と受け取り」の試行状態と保存の条件を満たすときに `--reemit-report-from` を 1 回だけ。予約は 1 件のまま、同じ実担当・phase 名・`revision`）、fix-check の保存結果の受け取り（receipt の `saved_result` と `accept` の検査）、runner の割り当て済み `fallback`、担当を起動していないと helper が判定した run の `--recover-from`。fix-check の報告の形式の補正は `accept` の担当であり、司令塔は確認結果を補わない。
2. **保存済みの報告を照合できない:** 自動的に採用したり担当を再起動したりしない。元の成果と観測を保全し、共通規則で予約・担当・版を維持したまま不足を解消する方法を立案して実行する。受け取りと後段の検査を再実行し、通れば元の工程へ戻る。
   - 外部 Muse の元の試行が非成功の場合は、成果が保存されていても報告の出し直しの対象にしない。元の試行の成功と観測を照合できる場合に出し直しを案内する。
   - 外部 agy の後段の照合: 外部担当の agy の自己レビューの出し直しは `run_roles.py` の受理（終了コード 0、`self_review[].reemitted`）までが完了条件で、その成果は次の計画・ループの入口の `review_source_identity.py`（runner の停止確認済み success を必須）で再度照合する。出し直しを元の試行の成功観測に代用しない。照合できない間は計画に使わない。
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

全コメントを照合して Fix/Hold/Unverified が無いことを確かめ、`projects.toml` の登録に従って検証を記録する。

- `required_checks` が無い場合: リポジトリの規則に従い、同じ HEAD で正式検証を実行する。issue-to-pr の `--merge` では、同じ run が PR の作成前に実行した正式検証の記録を使ってよい。条件は、PR の HEAD が記録の HEAD と同じ、検証時に作業ツリーに未コミットの変更が無い、終了コードが 0、ログが親の `tmp/agents/` にある、のすべて。どれかを確かめられなければ、ここで実行し直す。
- `required_checks` がある登録先: 全件の正式検証は実行せず、CI の必須チェックで確かめる。`local_verify` があれば、それだけを同じ HEAD で `env -u BASH_ENV bash -c '<local_verify>'` として実行し、argv `["env", "-u", "BASH_ENV", "bash", "-c", "<local_verify>"]` と終了コードを記録する（`sh -c` や分割した argv の記録は受け付けない）。`local_verify` が無ければ `{"head":"<HEAD>","commands":[]}` を渡す。

実証ファイルの形:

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

`--wait-seconds` は 0 以上の整数で、既定の 0 はマージ可否・CI を待たない。司令塔は 1800 を渡し、`monitoring-long-tasks` で監視する。待機するのは投稿の前とマージの直前で、`wait_for: mergeable`（GitHub がマージ可否を計算中）は 10 秒、`wait_for: ci`（CI が実行中・待機中）は 30 秒を間隔の目安とし、残り時間で切り詰める。待機中は同じ工程の PR 状態を照合し直し、投稿済みなら `comment` を保持する。待機中に HEAD が動くか `blocked_by` が付いたら待ち続けない。CI の状態は全項目を確認する。`required_checks` が無い場合は、失敗 → 不明 → 未完了 → 成功なしの順で判定する。失敗や不明があれば CI 待ちには入らない。

`required_checks` がある登録先では、全項目の判定に加えて、一覧の各名前（check run の `name`、commit status の `context`）を完全一致で照合し、登録の必須チェックがすべて成功していることを求める。同じ名前の項目はすべて確認し、最も悪い結果を採る。必須チェックの `SKIPPED`・`NEUTRAL`・形の不明は失敗として扱う。未完了の項目や一覧に現れていない必須チェック（空の一覧を含む）があれば `wait_for: ci` で `--wait-seconds` の上限まで読み直し、上限に達すればマージしない。停止の優先順は、一覧に失敗あり → 一覧に不明な項目あり → 必須チェックの失敗（`required_checks`）→ 未完了 → 成功なし。必須チェックの判定は `tools/workspace/checks.py` の `evaluate_required_checks` が行う。

この呼び出しで投稿・更新した場合は、履歴が投稿時と同じコメント ID を指し、その記録が入力と一致することを確かめてから、PR 状態・HEAD・CI を再確認する。一覧の読み直しで待った場合も、その後に PR を再確認する。PR の再確認でマージ可否や CI を待ち、まだ未マージなら、記録の照合からやり直す。記録が変わったか、一致を確認できなければマージを要求せずに止まる。手動マージを含めマージ済みを確認した場合は、マージを要求せず、Issue の更新に進む前に同じ記録の検査を行う。投稿時の ID と同サイクルの自分の記録がどちらも一覧に無い場合だけ、`--wait-seconds` とは別に 5 秒・10 秒おいて一覧を最大 2 回読み直す。起動時から同じ HEAD でマージ済みの場合は、同サイクルの自分の記録が無い場合だけ同じ読み直しを行う。読み直し中は書き込まず、別の ID や不一致を確認した場合は待たずに止まる。停止時の `rejection.history` には読み直しの結果を `reconcile:record` として残す。

`wait` は上限 `limit_seconds`、経過時間 `elapsed_seconds`、照合回数 `checks`（最初の照合と待機後の読み直し。工程間の通常の確認は足さない）、待った理由を順に並べた `history`、上限で打ち切ったかを示す `exhausted` を持つ。打ち切りでは `stopped` と最後の `wait_for`、投稿済みなら `comment` が残る。マージには進まず、実行予算が残り、`ci` なら `gh pr checks <PR> --repo <repo>` で実行中・待機中の検査が前回より減った場合、`mergeable` なら間をおいた場合だけ、同じ記録・本文・実証で 1 回再実行できる。投稿済みなら同じサイクルのコメントの更新になる。CI が進んでいない、または再試行できないときは最終停止の条件 1 で止まる。

`finalize.py` は `--result-file` の隣に `<result-file>.attempts.json` を書く。新規の POST を送る直前に `post`、マージを要求する直前とマージ済みを観測したときに `merge` を記録する。記録は書き込みの前に残し、消さない。`post` の記録がある再実行は POST を重ねず、一覧で照合だけを行う。`merge` の記録がある再実行は、投稿・マージの要求を送らず読み取りで照合する。同じ PR・round・HEAD の記録だけを使う。試行の記録・マージ済みの観測を保存できなければ、その場で止まる（`attempt_save`）。`merged: true` で止まった場合は、再実行の前に `gh pr view` で同じ HEAD の MERGED を確かめる。やり直しでは同じ `--result-file` を渡す。

### 待機を打ち切る停止と復旧

| `blocked_by` | 原因 | 次の操作 |
| --- | --- | --- |
| `head_moved` | OPEN の PR の HEAD が検証済みの HEAD と違う | 新しい HEAD のレビューからやり直す。ループでは新しいサイクルまたは run に進む |
| `merged_head_mismatch` | MERGED だが検証済みの HEAD と違う | `rejection.target.observed` の `state`・`headRefOid` を報告し、この run の成功にせず止まる。再マージしない |
| `draft` | PR が draft | ready に戻さず、利用者の意図として止まる（条件 4） |
| `not_open` | PR が OPEN でもマージ済みでもない | PR を開き直さず止まる（条件 4） |
| `ci_failed` | CI に失敗した検査がある | この PR の変更に原因があれば `.agents/recoverable-failures.md` の (e) に従って直し、新しい commit をレビューに回す |
| `ci_unknown` | 取得結果の形や状態が不明、または `required_checks` が無い場合に CI 一覧が空 | `gh pr checks` で CI の登録と検査の形・結果を確かめ、報告して止まる。結果が無くても待たない |
| `ci_no_success` | 失敗も未完了も無いが、成功が 1 件も無い（`NEUTRAL`・`SKIPPED` だけ） | `ci_unknown` と同じ |
| `required_checks` | 登録の必須チェックのどれかが成功していない（失敗・`SKIPPED`・`NEUTRAL`・形の不明） | `gh pr checks` で名前と結果を確かめる。この PR の変更が原因なら `.agents/recoverable-failures.md` の (e) に従って直し、新しい commit をレビューに回す。登録の名前に誤りがあれば別の変更で直す |
| `record_changed` | 投稿・更新した呼び出しで、マージ前または Issue 更新前の照合で別のコメント ID を指す、または記録や履歴が食い違う | コメント ID と不一致を報告して止まる。マージ済みなら `merged: true` も保持する。再投稿・再マージ・Issue の更新は行わない |
| `record_unconfirmed` | 書き込みを送った後・送ったかもしれない記録がある・マージ済みを確かめた後の gh の読み取り（PR・コメント一覧・関連 Issue）の失敗。または投稿・更新した呼び出しで、マージ前または後に一覧を読み直しても投稿した ID と同サイクルの自分の記録がどちらも無い。または POST の応答を失い一覧に無い、または前回の投稿の試行の記録（`<result-file>.attempts.json`）があるのに一覧に無い（投稿の成否が不明） | 結果に `comment` があればそのコメント ID を保持する。未マージなら、一時的な読み取り失敗と同様に、間をおいて、同じ round・HEAD の自分の記録（保持した ID があればその ID）が入力と一致することを読み取りで確認できた場合だけ、同じ入力で `finalize.py` を 1 回再実行する（同じサイクルのコメントの更新）。マージ済みなら `merged: true` も保持し、さらに同じ HEAD のマージを読み取りで確認する。確認できた場合だけ同じ入力で 1 回再実行し、記録と履歴を照合して Issue の更新だけを行う。確認できなければ止まり、投稿・マージは重ねない。投稿の成否が不明なら、60 秒以上おいて同じ入力・同じ `--result-file` で再実行する。試行の記録があるので投稿せず照合だけを行う。読み直しは 2 回まで。見つからないまま上限に達したら止まり（条件 3）、ループでは `finish --abort` で根拠を記録して閉じる |
| `base_conflict` | `mergeable: CONFLICTING` で base と競合 | 同じ入力で再実行しない。ループに返して `pr-review-fix-loop/references/base-conflict.md` の手順へ進む。単独なら `stopped` とし、次の操作にその手順を示す |
| `merge_unconfirmed` | マージを要求した後、または開始時にマージ済みだった PR の最後の読み直しで、同じ HEAD のマージを確認できない | 下の読み取り専用の照合に従う。マージを再送しない。再実行は試行の記録（`merge`）により確認専用の経路に入り、投稿・マージの要求を送らない |

`merge_requested: true` はマージ要求の直前に立つフラグで、成功の証拠ではない。マージ済みを確認できない場合は通常のマージ経路へ戻らず、間をおいて `gh pr view <PR> --repo <repo> --json state,mergedAt,headRefOid` で読み取る。`state: MERGED`、`mergedAt` あり、`headRefOid` が実証の HEAD と一致する場合に限り、必要なら同じ入力で `finalize.py` のマージ済みの経路に入り、Issue 更新だけを復旧する。それ以外は観測した state・HEAD と未確認の結果を分けて報告し、止まる。Issue 更新に失敗しても `merged: true` を隠さず、マージ済みと未完了の Issue を分けて報告する。

守る範囲（対象にする失敗・変更と、対象にしない挙動）は、`.agents/skills/issue-to-pr/evals/stop-recovery-1242/fix-finalize.md` の「守る範囲」に定義する。最後の照会からマージの要求までの間に起きた記録の変更は、マージの前には検出できない。マージの後の照合で見つけ、Issue の更新を止める。

### 終了コードと `rejection`

結果ファイルの `outcome` が `no_fix_needed` で終了コード 0 のときだけ最終化完了。終了コード 1 は `stopped` で、`stop_reason`・`merged`・更新済みの `issues` を確認する。`gh`/API の失敗の補足は秘密を除いた `stop_detail`（500 文字以内の 1 行）に残る。終了コード 2 の入力・結果ファイル障害では、外部操作前の失敗か結果保存の失敗かを区別する。結果の一時保存先は外部操作前に確保され、ディレクトリ・symlink は拒否される。入力の障害なら作り直し、保存先の障害なら置き場所を直して同じ `--result-file` を指定する（隣の試行の記録を引き継ぐため、記録がある間は別のパスにしない）。外部操作後の保存失敗なら stdout の結果を別の通常ファイルに保存し直し、その結果の `blocked_by`・`stop_reason` に従う。`finalize.py` を再実行するときは同じ `--result-file` を使う。終了コードだけで未操作と推測せず、`merge_requested` が真なら再実行で結果を作り直さず、上の照合に従う。

`rejection.scope` の `operation` は投稿・マージを行っておらず、結果パスの隣に試行の記録のファイル（`<result-file>.attempts.json`）も無く、マージ済みも確かめていない場合、`recovery_required` は投稿済み・投稿や更新の成否不明・マージ要求後、または試行の記録のファイルがある・マージ済みを確かめた後を示す（finalize.py の不確かさの判定と同じ）。`target` で PR と対象 HEAD、または入力・結果ファイルを特定し、`errors` の `check`・`location`・`message`（あれば `expected`・`actual`）を全件読む。`preserved` は確認済みのコメントやマージ、`history` はこの呼び出し内の待機・照合の履歴である。`preserved` や `comment` が無くても、成否不明なら未実施とは判断しない。呼び出しをまたぐ失敗の回数は実行記録（issue-to-pr の `LEDGER` など）で数える。

- `next_operations` の `operation`・`when`・`effect` を確認し、条件を満たす操作だけを行う。`finalize.py` の停止は必ず 1 件以上を返す。報告して止まるだけの停止（`not_open`・`draft`・`record_changed`・関連 Issue の閉鎖指定の不正など）も、報告する内容を `operation`、止まることを `effect` に持つ操作として返す。この場合は同じ入力を機械的に再実行しない。
- `evidence` の形や HEAD の写しが違うだけなら、元のログが記録の `reviewed_head` と終了コード 0 を示す場合だけ、そのログから実証ファイルを作り直す。ログが別の HEAD の検証だったり、必要な実行記録が無かったりする場合は、`reviewed_head` でこの章の冒頭に従って検証し、実証を作る。`required_checks` がある登録先では `local_verify` だけを実行し、`local_verify` が無ければ実行せず `commands` を空にする。実際に `exit_code` が 0 でない場合はファイルだけを作り直さない。一時的な環境の失敗なら同じ HEAD でこの章の冒頭に従って再検証し、コード・テストの失敗なら修正して新しい commit をレビューに回す。`exit_code` は書き換えない。
- `record`・`body` は自分の記録・本文を直し、`review_records.py validate` を通す。`against_history` で今回の記録の欄に問題があるなら `fold` で最新の履歴を読み直して記録を作り、`validate --comments-file` で照合する。ほかのエージェントの記録・番号の大きいサイクルを指すなら上書きせず止まる（条件 3）。`history` は壊れた過去の記録を保全して利用者に修復・削除を求め、`duplicate_round` は重複するコメント ID を示して止まる。`finalize.py` や `upsert_pr_comment.py` に除外する ID は渡せない。
- PR の状態・HEAD・CI、コメント一覧、関連 Issue の状態の読み取りだけを行う工程で、`gh` の失敗や JSON の読み取り失敗が一時的に起きた場合、**書き込み前だけが `read_failed`** になり、間をおいて同じ入力で `finalize.py` を 1 回だけ再実行できる。書き込んでいないことを確認してから再実行する。書き込みを送った後・送ったかもしれない試行の記録がある・マージ済みを確かめた後の読み取りの失敗は `read_failed` ではなく `record_unconfirmed`（待ち）になるので、下の `record_unconfirmed` の手順に従う。投稿済みなら、同じ round・HEAD の自分の記録（結果に `comment` があればそのコメント ID）が入力と一致することを読み取りで確認してから再実行する（同じサイクルのコメントの更新になる）。`merged: true` なら、マージ済みの経路で記録と履歴を照合し、Issue の更新だけを行う。投稿・マージは重ねない。記録が食い違う場合は再実行しない（一覧を読めず記録が見つからないだけなら `record_unconfirmed` の手順で読み直す）。状況コメントの投稿 helper が書き込みの前に拒否した場合（helper の中の読み取りの失敗、直前の検査の後に HEAD が動いた・PR が閉じられた）も、`kind` は `rejected` で書き込み前と同じ操作を返す。何も書き込んでいないので、再実行の最初の検査が原因（`head_moved`・`not_open` など）を確定する。マージ要求後にマージを確認できない場合は `merge_unconfirmed` の手順に従う。
- 投稿の `kind`・`cause` は `round-records.md` 6 章の手順に従う。`finalize.py` の結果の `post_unknown` のうち `not_found`・`read_failed` は `blocked_by: record_unconfirmed` の手順に従う（`round-records.md` 6 章の単独の CLI の手順は使わない）。`post_unknown` は読み取り専用で照合し、`patch_unknown` は重ねて書き込まない。`no_fix_needed` 以外の記録の投稿には `upsert_pr_comment.py` を使う。

## 4. 既存PRだけに反映・後片付け

`TARGET_REPO_ROOT=null`なら実装の直前に一意cloneを作る。入力は通常review-targetを再解決し、old approval waitのシェル変数を信用しない。

```bash
LAND_ROOT="$(mktemp -d "${TMPDIR:-/tmp}/review-fix-planning.XXXXXX")"
printf 'LAND_ROOT=%s\n' "$LAND_ROOT"
uv run --no-project python "$TOPLEVEL/.agents/scripts/review_target.py" clone \
  --target "$TARGET_JSON" --dest "$LAND_ROOT/clone" --checkout-branch
```

fork拒否（exit12）を別のpush先で回避しない。修正を commit する。構造修正なら、1 回枠の前に確認表を一度実行し、`references/decisions.md` の「構造修正の push の前の確認」に従って後段の確認の結果を待つ。結果の受け取りか未完了の記録を済ませてから、1 回の自己レビュー・修正確認と関連/必須検証に進む。構造修正とそれに影響する後続の修正では、最終 HEAD で確認表の該当行を実行する。後段の確認を依頼し直した場合は、待機と記録を済ませる。その上で、同節の「push を止める条件」に当たらないことを確かめる。

修正 commit の clean HEAD で、AGENTS.md「PR の検証」に従い必要なローカル工程を実行する。`required_checks` がなければ登録の `verify`、あれば指定された `local_verify` だけを実行して成功を記録する。`VERIFIED_SHA` にはその HEAD、必須チェックだけなら対象・branch と照合した clean HEAD を使う。`TARGET_JSON` の PR の `head_ref` へ push し、公開後に同じ HEAD の CI を確認する（3 章）。

```bash
HEAD_BRANCH="$(jq -er '.head_ref' <<<"$TARGET_JSON")" \
  && uv run --project "$TOPLEVEL/tools/devenv" --locked python "$TOPLEVEL/.agents/scripts/push_verified_sha.py" \
    --checkout "$LAND_ROOT/clone" --sha "$VERIFIED_SHA" --branch "$HEAD_BRANCH"
```

remote の head branch が検証した SHA を指すことを読み戻し、同じ PR に状況を投稿して読み戻す。LAND_ROOT はエージェントが消さず、保持して報告する。push が成功しても、clone には push した `HEAD` から辿れない試行の commit が `preserved_commits` に載らない形（既存のローカル branch から辿れる commit）で残り得るためである。role-run の `cleanup_roles.py` は従来どおり実行し、報告には LAND_ROOT・clone の完全パスと、role cleanup の `retained`・`preserved_commits`（SHA と ref）を書く。保持した LAND_ROOT は、後で `.devcontainer/cleanup-workspace.bash` が調べる。片付けスクリプトは、最後の書き込みから 1 日以上たち、ローカルにしか無い commit・未コミットの変更・locked な worktree・LAND_ROOT の外に登録した worktree などが無いと確かめられたときだけ、ディレクトリごと消す。確かめられなければ理由をログに出して残す。利用者が担当の停止・未送信の成果（push していない commit や branch）・worktree の登録を確かめて個別に判断するのは、片付けスクリプトが理由を出して残したものだけである。ループ caller では `ROUND_DIR` と role 出力を残して返し、LAND_ROOT と残存 scratch の完全パスを報告する。失敗時はlocal commit/worktree/cloneの完全パスを残す。review-fix用の第2PR、main直push、force push、勝手なbranch削除はしない。

全結果でSpec/Plan/planning/コメント/runner artifacts/未削除のscratchの絶対パスと実時間を報告する。第三者の資源を片付けず、消してよいと確認した自分のscratchだけ削除する。`tmp/agents` のセッション部分（`ROUND_DIR` と配下の role 出力）は AGENTS.md「一時ファイル・ディレクトリの削除」のガード手順（`agent_tmp.py rm`）で削除する。`REPRO_ROOT` など自分で `mktemp -d` で作った `/tmp` の一時ディレクトリは、review-verify の [隔離した worktree での再現](../../review-verify/SKILL.md#隔離した-worktree-での再現) の後片付けの手順で消す。LAND_ROOT は上のとおり消さない。
