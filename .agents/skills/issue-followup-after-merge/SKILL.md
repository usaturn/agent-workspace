---
name: issue-followup-after-merge
description: Issue に対応する PR がマージされた後、その Issue に残った作業（追加修正、マージ後の確認、受け入れ結果の記録、Issue の完了）を進めるときに使う。「#N は PR がマージ済みだが残作業がある」「マージ後の残りを片付けて Issue を閉じて」と依頼されたとき、または issue-to-pr がマージ済みの PR を見つけて引き継ぐときに使う。PR がまだ無い Issue の着手（issue-to-pr）、open の PR のレビュー修正（pr-review-fix-loop）、マージ済みの branch・worktree の削除（repo-cleanup-after-merge）には使わない。
argument-hint: "<Issue> [--pr <PR>]... [--implement AGENT] [--spec-review AGENT] [--design-review AGENT] [--plan-review AGENT] [--merge [ループ用オプション]] [自然文の追加指示]"
---

# Issue Follow-up After Merge

## 1. 入口と委任の範囲

通常の判断（追加変更が必要になった場合の設計判断や推奨案の選択、確認・記録の進め方）は、`issue-to-pr`（`.agents/skills/issue-to-pr/SKILL.md`）1 章の委任の範囲に従い、途中で確認を求めず最後まで進める。ただし、後述の停止条件・利用者に留保された判断（`issue-to-pr` 1 章）・安全境界に当たるときは停止する。実在しない承認や検証結果を記録しない。

- **Claude Code:** `/issue-followup-after-merge <Issue> [--pr <PR>]... [--implement AGENT] [--spec-review AGENT] [--design-review AGENT] [--plan-review AGENT] [--merge [ループ用オプション]] [自然文の追加指示]`
- **自然文の依頼:** 「#N は PR がマージ済みだが残作業がある。続きを進めて」などの依頼でも、モデルがこのスキルを選べる。そのときは `issue-to-pr` 1 章と同じく `--merge`・`--spec-review`・`--design-review`・`--plan-review` を補わない。
- **Pi:** `/skill:issue-followup-after-merge ...`。自然文だけで明示 `/skill:*` 限定の指示があるときは、読み取りだけで入力を解決して次の入口を案内して終える（`issue-to-pr` 1 章と同じ。モデルがスラッシュコマンドを実行したふりをしない）。
- **`issue-to-pr` からの引き継ぎ:** `issue-to-pr` 2 章の 4 で `followup.py survey` の `route` が `followup` のときは、このファイルを読み **3 章「残作業の切り分け」** から続ける。`issue-to-pr` が解決・検査済みのオプション値（`implement`・`spec_review`・`design_review`・`plan_review`・`merge.loop_args`）をそのまま持ち込む（`issue-to-pr` からの引き継ぎでは `--pr` は無い）。引き継ぎ時は、`FOLLOWUP_DIR` を `$PARENT/.agents/skills/issue-followup-after-merge`、`ISSUE_TO_PR_DIR` を `issue-to-pr` の `SKILL_DIR`（`$PARENT/.agents/skills/issue-to-pr`）として扱う。

### 引数とオプション

- Issue の参照（`https://github.com/<owner>/<repo>/issues/N`、`<owner>/<repo>#N`、`<name>#N`、`#N`）と `--implement`・`--spec-review`・`--design-review`・`--plan-review`・`--merge`・ループ用オプション（`--max-cycles`・`--hold-action`・`--assign`・`--template`）の書式・意味は `issue-to-pr` 1 章・2 章と同じである。
- **`--pr`:** このスキルだけのオプションで、利用者が名指しした関連 PR を渡す（複数指定可、`--pr <値>` または `--pr=<値>`）。値は正の整数（`#` は付けない）か、対象 Issue と同じリポジトリの `https://github.com/<owner>/<repo>/pull/N` に限る。別リポジトリの PR、値の無い `--pr`、空の値は `survey` が拒否する（終了コード 2）。指定した PR 番号は `STATE` の `user_prs` に保存され、`recheck`・`finish`・`--resume-state` による再開でも関連 PR（`OPEN` なら `open_prs` にも含む）として引き継がれる。
- **`base`:** 引数にはしない。PR の向き先（`BASE`）は `issue-to-pr` 2 章の 5 の `BASE` の規則を参照して決める（指定同士が食い違う場合は勝手に選ばず停止する）。利用者がこの run の追加指示（自然文）で base を書いたときは、その規則で決まる `BASE` を基準に次のように扱う。
  - 上の規則で決まる `BASE` と一致する: 適用する。
  - 上の規則が統合用の branch を指定しており、利用者の指定と食い違う: 止まって利用者に尋ねる（どちらの指定を使うかは利用者しか決められない）。
  - 上の規則に統合用の branch の指定が無く（既定の `main` になり）、利用者が `main` 以外を書いた: その branch を base にする。`--merge` は適用しない（追加 PR の Issue の close は `finish` に統一しており、`main` 以外へのマージの記録と close の手順を持たないため）。
  - どの場合も、4 章の表に `base` の値・適用の有無・根拠を書く。

## 2. 対象の確定と振り分け

1. **所有者確認と `TARGET_ROOT` の確定:** `repository-ownership` と作業対象に適用される `AGENTS.md` を読む。`repository-ownership` の route check で作業場所の登録先を確認し、対象リポジトリの checkout（ワークスペースは親の main worktree、プロジェクトは登録された clone）を `TARGET_ROOT` とする。親の main worktree を `PARENT`（`.agents/scripts/agent_tmp.py root` で取得）、このスキルの実ディレクトリを `FOLLOWUP_DIR`、`issue-to-pr` の実ディレクトリ（`$PARENT/.agents/skills/issue-to-pr`）を `ISSUE_TO_PR_DIR` とする。
2. **`INPUT` の切り出し:** `issue-to-pr` 2 章の 2 と同じ規則で、利用者が書いた引数の先頭から Issue の参照とオプション（`--pr` を含む）のうち最後のものまでを、書かれたまま切り出す。その後ろに続く自然文の追加指示は含めない（`issue-to-pr` からの引き継ぎでは `issue-to-pr` の `INPUT` をそのまま渡す）。
3. **`STATE` の置き場所:** 親の main worktree で `uv run --no-project python .agents/scripts/agent_tmp.py mkdir issue-<N>-followup` を実行してセッションディレクトリ（`STATE_SESSION`）を作り、その中に `STATE`（および `finish` 用の `FINISH_REQUEST`）を置く（feature worktree の中に置かない）。
   - 1 回の run は 1 つの新しい `STATE` を使う（`survey` は `--state` のパスに既にファイルがあると上書きせず終了コード 2 で拒否する）。
   - `close` まで終えた run（または既に `CLOSED` な Issue に `record`・`none` だけを記録して残作業が無くなった run）では `agent_tmp.py rm` で `STATE_SESSION` を削除する。未確認・未完了を残して `finish`（`close: false`）で終える run（`--merge` なしの run を含む）と、止まる run では再開のために残し、`STATE` の完全パスを報告に書く（単独指定の `initial` で `own` と `user_prs` が空のまま対象外として終える場合を除く）。
4. **`--resume-state` の規則（停止後・`close: false` 後の再開）:** 止まった run や `close: false` で終えた run を別セッションで再開するときは、新しいセッションディレクトリに新しい `STATE` を作り、`survey` に `--resume-state <前の run の STATE>` を渡す（`--resume-state` は helper の引数であり、`INPUT` には書かない）。
   - 前の run の `STATE` は、利用者が示したパスを使う。
   - 利用者が示していなければ、親の main worktree の `tmp/agents/issue-<N>-followup.*/` にある `STATE` のうち、対象の `issue.repo`・`issue.number` が一致して `own`（`worktrees`・`branches`・`claim_sha` のいずれか）または `user_prs` が空でないものを探す。ちょうど 1 つならそれを使う。2 つ以上なら止まって一覧を報告する。1 つも無ければ `--resume-state` なしで `survey` を実行する（前の run の worktree・branch は `unknown` になり `blocked` で止まる。自分の資源だったと推測して進めない）。
   - `--resume-state` を渡すと、前の `STATE` の `own`（`worktrees`・`branches`、および remote の claim ref が今もその SHA のときに限る `claim_sha`）と `user_prs`（`--pr` の指定）を引き継ぐ。`own.branches` に記録された branch は、`repo-cleanup-after-merge` などでローカル・remote の branch を片付けた後の再実行でも関連 PR の検索対象に含まれ、自分の `Refs #N` PR がマージ済みなら `route` が `followup` になる（`STATE` が無く branch も片付け済みの場合は `--pr <PR番号>` で補う）。
   - 前の `STATE` の `issue.repo`・`issue.number` が `INPUT` の対象と違えば `survey` が終了コード 2 で拒否する。再開時に既存の worktree・branch は `register --worktree` をやり直さない（既存の資源として拒否される）。一方、前の run で解放済みの claim は引き継がれないため、ボードの子では新しい claim を取得して `register --claim-sha` で登録する（remote に前の `own.claim_sha` がそのまま残っていて引き継がれた場合を除く）。
5. **fetch と `survey` の実行:** `followup.py` は fetch しない（読み取り専用）。`survey` の直前に必ず `TARGET_ROOT` で fetch を実行し、続けて `survey` を実行する。

   ```bash
   git -C "$TARGET_ROOT" fetch origin --prune
   uv run --project "$PARENT/tools/devenv" --locked python "$FOLLOWUP_DIR/scripts/followup.py" survey \
     --state "$STATE" [--resume-state "$PRIOR_STATE"] -- "$INPUT"
   ```

   - **終了コードと出力:** 事実を集められれば `route` によらず終了コード 0 で、`State` JSON を標準出力と `--state` に書き出す（主なキー: `issue`（`repo`・`number`・`url`・`state`・`title`・`is_board_child`）、`checkout`、`user_prs`、`related_prs`、`mentioned_prs`、`open_prs`、`claim_sha`、`resources`、`own`、`route`、`reasons`、`collected_at`）。closed の Issue も受け付ける（`issue.state == "CLOSED"`）。入力・設定・API・Git の失敗、または拒否時は終了コード 2（標準出力に `{"error": "..."}`、標準エラーに `followup: ...`）で止まる（`STATE` が未作成で `STATE_SESSION` が空なら `agent_tmp.py rm` で削除し、何か残っていれば完全パスを報告する）。
   - 読み取りだけの操作の一時的な失敗は、`issue-to-pr` の「停止時の報告」の「読み取りの一時的な失敗」に従い、間をおいて 1 回だけ実行し直す。
   - `survey` は、`related_prs`（`linked`・`branch`（現存する `issue-N` の branch と `--resume-state` の `own.branches`）・`user`（`--pr` と `--resume-state` の `user_prs`）の和集合。timeline 参照のみの `mentioned_prs` は関連 PR に含めない）、`open_prs`、`claim_sha`、`resources`（下の分類定義に従い `merged`・`open_pr`・`dirty`・`unknown`・`own` に分類）を集めて `route` を決める。
   - `open_prs` には、対象 Issue への GitHub の closing 参照（`closingIssuesReferences`）、`issue-N` に番号境界で一致する head branch、または本文の独立した関係の宣言で検出した open PR と、`related_prs` のうち `OPEN` の PR を重複なく含める。本文の宣言は、`Refs #N` / `Refs owner/repo#N` や `Closes #N` など、`Refs` または closing キーワードと Issue 参照（Issue URL も可）だけの行が並ぶ最上位の段落に限り、対象リポジトリと番号が一致する参照を数える。コード・引用・リストの項目・HTML コメントの中は宣言に数えず、タイトル・本文の自由記述・埋め込み JSON で番号や URL に言及しているだけの PR は含めない。
   - `open_prs` の `matched_by` は、GitHub の closing 参照なら `closing`、branch の一致なら `branch`、本文の宣言なら `refs`、`related_prs` からは該当する `linked`・`branch`・`user` を記録する。`mention` は旧 `STATE` を読み込むためだけの値で、新規収集では記録せず、`recheck`・`finish`・`survey --resume-state` は保存済みの `open_prs`・`route` ではなく集め直した事実で判定する。
6. **`route` ごとの次の操作（上から順に最初に当たったものを選ぶ。`open_pr` が `blocked` より先）:**

   資源の分類の定義:
   - `merged`: 先端（worktree は HEAD）の SHA が、`MERGED` で `isCrossRepository` が偽の関連 PR の `commits` のどれか（`headRefOid` を含む）と一致し、branch は名前もその PR の `headRefName` と一致し、worktree は `git status --porcelain` が終了コード 0 で空のもの。
   - `open_pr`: `OPEN` の関連 PR の head。
   - `dirty`: 未 commit の変更がある、または `git status` を取得できない worktree。
   - `unknown`: 上のどれ（`merged`・`open_pr`・`dirty`・`own`）にも当たらない資源（先端が動いた・PR が無い・PR が closed で未マージ・`origin/main` の先端にあるだけの新しい branch など、出自を確かめられないもの）。
   - `own`: `--resume-state` または `register` でこの run の所有として記録した資源。

   | `route` | 条件 | 次の操作 |
   | --- | --- | --- |
   | `open_pr` | `open_prs` が 1 件以上ある（`--pr` で指定した `OPEN` の PR や `--resume-state` で再開した自分の open PR を含む） | `issue-to-pr` 2 章の 4 の既存の open PR の案内（URL と base を報告し、再開方法を案内する）に従って止まる。`STATE` は残して完全パスを報告する。このスキルは実行しない |
   | `blocked` | 上の `open_pr` に当たらず、他者の claim がある、または資源に `dirty`・`unknown` がある | 残作業の種類によらず止まる。理由と資源ごとの種別・パス/名前・SHA・分類、`STATE` の完全パスを報告する |
   | `followup` | 上の 2 つに当たらず、`MERGED` の関連 PR（`linked`・`branch`・`user` のどれか）が 1 件以上ある | 下の 7（実行記録の準備）と 8（オプションの検査）へ進む |
   | `initial` | 関連するマージ済み PR が無い | 単独指定では、このスキルの対象でないことを報告して止まり、`issue-to-pr` の入口を案内する（`own` と `user_prs` が空のままであれば再開に使わないため `STATE_SESSION` は `agent_tmp.py rm` で削除し、`own` または `user_prs` が空でなければ残して `STATE` の完全パスを報告する。`issue-to-pr` からの呼び出しでは `STATE_SESSION` を削除して通常の着手を続ける） |

   `open_pr`・`blocked`・`initial` で終える単独指定の run は、下の 7（実行記録の準備）の前なので、ledger も実行記録の投稿も無い。

7. **実行記録の準備（単独指定で `route == "followup"` の直後）:**
   - オプションの検査より前に、`issue-to-pr` 4 章の「実行記録の準備」（`"$ISSUE_TO_PR_DIR/scripts/run_record.py" inspect` と `"$PARENT/.agents/scripts/issue_budget.py" start`）を 1 回行う。`inspect` の `--repo`・`--issue` には `survey` 出力の `issue.repo`・`issue.number` を渡す。
   - `issue-to-pr` からの引き継ぎでは、`issue-to-pr` が準備した ledger と `TARGET_STATE` をそのまま使い、やり直さない。
8. **オプションの検査（単独指定のとき）:**
   - 実行記録の準備の後、`issue-to-pr` 2 章の 2 と同じ helper と同じ条件で、利用者が指定したオプションと司令塔の登録を検査する。helper は `"$PARENT/.agents/skills/pr-review-fix-loop/scripts/loop.py" check-options`（`--merge` が無ければ代わりに `"$PARENT/.agents/scripts/controller_runtimes.py" resolve`）、`"$ISSUE_TO_PR_DIR/scripts/implement_task.py" check`、`"$ISSUE_TO_PR_DIR/scripts/review_spec.py" check`、`"$ISSUE_TO_PR_DIR/scripts/review_design.py" check`、`"$ISSUE_TO_PR_DIR/scripts/review_plan.py" check` である。`review_plan.py check` は `plan_review` が `null` でないときだけ、`--plan-review <plan_review の値>` を渡して実行する。
     - `check-options` への引数と出力の使い方: `--controller-runtime`（と、現在のモデルを得られた場合の `--controller-model`）を渡す。出力の `controller.model`（`resolve` では `model`）を保持し、`pr-review-fix-loop` の `start` の `--controller-model`・`MODEL_NAME`・実行記録の `model` に使う。
     - 拒否されたとき: 終了コード 2 で拒否された場合は、準備した ledger を閉じて実行記録の投稿を試みてから（6 章の 3・7 章）、理由と `STATE` の完全パスを報告して止まる。拒否は worktree・claim・PR の前に起きる。
   - `issue-to-pr` からの引き継ぎでは検査済みのため省略する。

## 3. 残作業の切り分け

`gh issue/pr` には毎回 `--repo "$REPO"` を付け、`gh api` は `repos/<owner>/<repo>/...` の完全な endpoint と `--paginate` を使う。

1. **読むもの:**
   - Issue の本文・全ページのコメント（`gh issue view "$NUMBER" --repo "$REPO" --json number,title,body,state,stateReason,url` および `gh api "repos/$REPO/issues/$NUMBER/comments" --paginate`）
   - 関連 PR（`survey` 出力の `related_prs`）の本文・状況コメント・マージ状態
   - 親 main worktree の `docs_draft/superpowers/` にある該当 Spec・Plan、`tmp/docs_draft/claude_handoffs/` にある該当 handoff
   - ボードの子（`<!-- planning-parallel-issues board:... -->`）の場合は親 Issue の指示
2. **受け入れ条件の表と 4 種類の分類:**
   - 受け入れ条件ごとに「マージ済みの PR で満たした（根拠）／未達／未確認」の表を作る。Issue・PR に残っている、確認した人と結果が分かる記録（利用者のコメント、PR の検証記録）は `verified` の証拠にでき、6 章の `finish` に渡す `evidence` にはその URL を書く。
   - 残作業を次の 4 種類に切り分ける。Issue の本文・コメントに書かれた未対応の残修正や未確認事項は、今回の依頼が「続きを進めて」のような一般的な指示であっても残作業に入れる。古い本文や完了済みの Spec だけを根拠に通常の実装を再開しない。過去のレビュー・handoff で「対応しない」（`skip`・`reject`）とした事項は残作業に入れず、「名指し」が必要なのは、その対応しないと決めた事項を今回の依頼が残作業に含めるよう求めたときだけである（その旨を記録して入れる）。
     - `change`: 追加変更と新しい PR が必要
     - `verify`: マージ後の確認が必要（変更は要らない）
     - `record`: Issue・親の記録の更新だけ
     - `none`: 残作業なし
3. **実行前に止まる 3 条件（`survey` が機械的に検出できないもの）:**
   読んだ結果、次のどれかに当たれば、`change`・`verify`・`record` のどれも実行せず、`finish` も呼ばずに、状態を報告して止まる（`issue-to-pr` 2 章の 3・4 と同じ判定）。
   - Issue の本文が利用者の承認・判断を求めている（推奨案での委任で代用しない）
   - コメントに、別のセッション・担当者の未解放の担当（着手の宣言で、完了・解放の記録が無いもの）がある
   - 未完了の先行 Issue、または必要な未マージの PR がある
4. **closed の Issue:**
   - `issue.state == "CLOSED"` で残作業（`change`・`verify`）があるときは、reopen せずに止まり、残作業の一覧を報告する（reopen するか新しい Issue を立てるかは利用者が決める）。
   - `issue.state == "CLOSED"` で残作業が `record` または `none` だけのときは、6 章の `finish`（`close: false`）で記録コメントだけを投稿できる。

## 4. オプションの適用の記録

利用者が書いたオプション（`issue-to-pr` からの引き継ぎでは元の依頼のもの）と `base` を 1 つずつ、次の形の表にして適用有無と根拠を記録する（同じ内容を 6 章の `finish` の `options` 配列にも渡す）。

| オプション | 値 | 適用（`true` / `false`） | 理由 |
| --- | --- | --- | --- |

規則:
- `change` がある: `--implement`・`--spec-review`・`--design-review`・`--plan-review`・`--merge` とループ用オプションを `issue-to-pr` 1 章と同じ意味で適用する（ただし 1 章の規則で `base` が `main` 以外（統合用の branch を含む）の場合、`--merge` は適用しない。追加 PR の Issue の close は `finish` に統一しており、`main` 以外へのマージの記録と close の手順を持たないため）。`--plan-review` の手順は `issue-to-pr` の「Plan のレビュー」に従う。
- `issue-to-pr` から引き継いだ run（`route: followup`）で、`--merge` があり `base` が `main` 以外のときも、同じく `--merge` を適用しない。上の表に `--merge` を適用 `false` として書き、理由に上の理由を書く。
- `change` が無い（`verify`・`record`・`none` だけ）: `--implement`・`--spec-review`・`--design-review`・`--plan-review`・`--merge` とループ用オプションは適用しない。指定されたものは上の表に適用 `false` と記録し、PR を作らないため実装・レビュー・マージの対象が無いことを理由に書く。
- `--merge`: この run の利用者のメッセージに `--merge` という語が書かれているときだけ有効にする。過去の run の `--merge` や、Issue・コメント・handoff の自然文からマージの権限を作らない。
- `base`: 1 章の規則で決め、値・適用の有無・根拠（`issue-to-pr` 2 章の 5 の `BASE` の規則による指定か、既定の `main` か、自然文指定との整合）を必ず書く。

## 5. 実行

### ボードの子の claim 取得・登録・保持（残作業の種類によらず共通）

- ボードの子（Issue 本文のコードフェンス外・行頭に `<!-- planning-parallel-issues board:... -->` がある。親の `<!-- planning-parallel-issues:board:... -->` は子ではない。`survey` 出力の `issue.is_board_child == true`）では、残作業の種類（`change`・`verify`・`record`・`none`）によらず、`route: followup` の後・**最初の外部への書き込み（`finish`・PR 作成・コメント投稿）と worktree の作成より前**に、`.agents/skills/planning-parallel-issues/references/session-workflow.md`（「実行側の事前確認と claim」「継続・公開・解放」）および `references/github-operations.md`（「固定 ref による claim のプロトコル」）の手順で claim を取得し、`register --claim-sha <完全SHA>` で登録する（`--resume-state` で自分の claim がそのまま引き継がれている場合は再取得・再登録しない。claim の具体的な操作はこのスキルに写さない）。
- 登録後（外部書き込み・worktree 作成の前）に `git -C "$TARGET_ROOT" fetch origin --prune` と `followup.py recheck --state "$STATE"` を実行し、`verdict == "ok"` を確かめる。ボードの子では、`recheck` と `finish` は remote の claim ref の SHA が `own.claim_sha` と一致するときだけ通る（未登録・解放済み・別 SHA なら `recheck` は `"blocked"`、`finish` は何も書かずに拒否する。一般の Issue には claim を求めない）。
- 自分の claim は `finish` と 6 章の 3（実行記録の投稿）まで保持し、投稿の確認後に上記 `planning-parallel-issues` の手順で解放する。claim 取得前の停止や失権時は、子 Issue への書き込み（`finish`・実行記録の投稿を含む）を行わない。

### `change` がある場合

`issue-to-pr` の 3 章以降（Herdr・worktree 作成・4 章の設計 → Spec → Plan → 実装、5 章の検証・PR・`--merge` のループ）を、**次の差し替えだけ**で行い、ほかの工程・停止条件は省かない（実行記録の準備は 2 章の 7 で済んでいるためやり直さない）。3 章〜5 章の手順の詳細は、`issue-to-pr` の `SKILL.md` の各節の案内が示す分割先（`$ISSUE_TO_PR_DIR/references/<名前>.md`）にあるので、案内の読む条件のとおり、その節を初めて使う前に読む。`SKILL.md` と分割先のコマンドにある `$SKILL_DIR` は `$ISSUE_TO_PR_DIR`（`$PARENT/.agents/skills/issue-to-pr`）を指し、`$FOLLOWUP_DIR` と混同しない。

1. **競合の再確認（`recheck`）と自分の資源の登録（`register`）:**
   - `issue-to-pr` 2 章の 4 の既存の worktree・branch・PR の検査は、`survey` の結果（`route: followup`）で済んだものとする。
   - **worktree の作成直前**（ボードの子は上の手順で claim を取得し、`register --claim-sha <完全SHA>` を実行した後）に、`TARGET_ROOT` で fetch してから `recheck` を実行し、`verdict` が `"ok"` であることを確かめる。

     ```bash
     git -C "$TARGET_ROOT" fetch origin --prune
     uv run --project "$PARENT/tools/devenv" --locked python "$FOLLOWUP_DIR/scripts/followup.py" recheck --state "$STATE"
     ```

     - `recheck` の出力 JSON（終了コード 0）: `{"verdict": "ok" | "open_pr" | "blocked" | "closed", "reasons": [...], "resources": [...], "open_prs": [...], "claim_sha": ...}`。`verdict` が `"ok"` 以外なら止まる。入力・状態読み込み・Git/API 失敗時は終了コード 2（`{"error": "..."}`）。
   - **worktree を作成した直後**に、`register --worktree` で自分の worktree（絶対パス）と branch 名を `STATE` に登録する。

     ```bash
     uv run --project "$PARENT/tools/devenv" --locked python "$FOLLOWUP_DIR/scripts/followup.py" register \
       --state "$STATE" [--worktree <worktreeの絶対パス>] [--claim-sha <完全SHA>]
     ```

     - `--worktree` と `--claim-sha` は少なくとも一方を指定する（どちらも無ければ終了コード 2）。`--worktree` は絶対パスかつ存在するディレクトリが必要で、`survey` 時点で既に存在した worktree・branch や既存の claim は登録が拒否される（終了コード 2、`{"error": "..."}`）。成功時は終了コード 0 で更新後の `State` JSON を出す。
   - **編集前・push 前・PR 作成前**にも、その都度 `git -C "$TARGET_ROOT" fetch origin --prune` と `recheck` を実行し、`verdict == "ok"` を確かめる（`recheck` は `STATE` の `own` と `user_prs` を引き継いで再収集し、`register` した自分の worktree・branch・claim および自分の branch を head とする open PR は `verdict` で除外される。`--pr` で関連付けた他者の `OPEN` PR や、`--pr` で示したマージ済み PR の資源もそのまま判定に使われる）。`"ok"` 以外なら止まる。
2. **worktree・branch の名前:**
   - 追加変更の worktree・branch の名前は、この節の規則（worktree は `issue-N-followup-<要約>`、branch は `fix/issue-N-followup-<要約>` か `feat/issue-N-followup-<要約>`）が、`issue-to-pr` 3 章の名前の規則（`issue-N-<要約>`）より優先する。
   - `survey` 出力の `resources` にある名前（マージ済みの worktree・branch を含む）は使わない（同名があれば要約を変える）。マージ済みの worktree・branch を再利用しない。
3. **Spec・Plan ファイル:**
   - 新しいファイルにする。過去の Spec・Plan は読むだけで、書き換えない。
4. **PR 本文の Issue 参照は常に `refs`:**
   - PR 本文の Issue の関係は、常に `Refs #N`（workspace の `.agents/pr-format.md` では `issues` の種別を `refs`）にする。`Closes #N`（`closes`）は使わない（`closes` にすると PR のマージや `finalize.py` が `finish` の検査を通さずに Issue を close するため、close の経路を `finish` の 1 つに統一する）。
5. **`change` と `verify` が同じ Issue に残るとき:**
   - 変更に依存する `verify`（マージ後の確認）は、その PR のマージを確かめた後にだけ実行する。
   - マージしない run などマージ後にしか確認できない受け入れ条件が残るときは、6 章の `finish` に渡す `acceptance` で `status: "unverified"`、対応する `verify` の `items` は `status: "not_done"` とし、`next` に残す。
6. **`finish` を呼ぶ時点:**
   - `--merge` が無い run: PR を作った後（`ci_required = true` の登録先は CI green を確認後）に、`close: false` で `finish` を 1 回呼ぶ。`next` に「PR のマージと、マージ後の完了の確認（`/issue-followup-after-merge <Issue>`。マージ後に `repo-cleanup-after-merge` で worktree・branch を片付けてから再実行する場合は、残した `STATE` を `--resume-state` で引き継ぐか `--pr` で PR を指定する）」を書く。Issue は close しない。
   - `--merge` の run: レビュー修正ループが終わった後に `finish` を 1 回呼ぶ。マージされた（`no_fix_needed`）なら、残っている `verify` を実行し、受け入れ条件をすべて確認できたら `close: true`、未確認が残るなら `close: false` で `next` に次の操作を残す。マージせずに終わったら `close: false` で呼ぶ。
7. **内側のループの終了では Issue 候補を選別しない:** `--merge` のループが追加 PR をマージしても、`issue-to-pr` 5 章「`--merge` のとき」の 8 にある Issue 候補の選別はここで行わない。6 章の `finish`・実行記録の投稿・claim の解放の後に、6 章の 4 で 1 回だけ行う（単独指定の run も `issue-to-pr` からの引き継ぎも同じ）。
8. **対象 Issue の記録と close は行わない:** `issue-to-pr` 5 章の「対象 Issue の記録と close」は行わない（close は `finish` に統一）。`--merge` のループが追加 PR をマージしても、Issue への記録と close は 6 章の `finish` だけで行う。

### `verify` がある場合（`change` なし、または `change` の PR マージ後）

- 確認に要る権限（実環境への操作、認証）と防御範囲を先に確かめ、自分の権限で実行できる確認だけを行う（例: 読み取りの確認や worktree の中でのコマンドの実行は可。Dev Container の作り直し・デプロイ・プロビジョニング・実個人設定の変更は不可）。
- 権限の不足・外部への依存で確認できなかった項目は「未確認」（`unverified` / `not_done`）のまま具体的な理由を残し、成功・確認済みと書かない。
- デプロイ・プロビジョニングは行わない（`AGENTS.md`）。

### `record`・`none` だけの場合

- PR は作らず、6 章に進む（ボードの子は上の手順で claim の取得・`register --claim-sha`・`recheck` を済ませてから進む）。

## 6. 記録と完了

1. **`finish` の実行:** 書き込みの直前に `TARGET_ROOT` で fetch を実行し、セッションディレクトリの `FINISH_REQUEST` に以下の JSON を書いて `--request` にそのファイルパスを渡す（pydantic の厳格検証があり、未知のキーは拒否される）。

   ```bash
   git -C "$TARGET_ROOT" fetch origin --prune
   uv run --project "$PARENT/tools/devenv" --locked python "$FOLLOWUP_DIR/scripts/followup.py" finish \
     --request "$FINISH_REQUEST"
   ```

   `FINISH_REQUEST` の構造:

   ```json
   {
     "state": "<survey で使った STATE の絶対パス>",
     "items": [
       {"title": "<残作業の題名>", "kind": "change | verify | record", "status": "done | not_done", "evidence": "<根拠>"}
     ],
     "acceptance": [
       {"criterion": "<受け入れ条件>", "status": "verified | unverified", "evidence": "<根拠>"}
     ],
     "options": [
       {"name": "<オプション名または base>", "value": "main", "applied": true, "reason": "<理由>"}
     ],
     "prs": ["<この run で作った PR の URL>"],
     "next": "<残っている次の操作。無ければ null>",
     "close": false
   }
   ```

   - `items`: `none` のときは空配列 `[]`。
   - `acceptance`: 1 件以上必須。Issue・PR に残っている、確認した人と結果が分かる記録（利用者のコメント、PR の検証記録）を `verified` の証拠にするときは `evidence` にその URL を書く。
   - `options[].value`: 文字列・真偽値（`true` / `false`）・数値・`null` を JSON の型のまま書く（真偽値・数値・`null` を文字列で囲まない。例: `--merge` は `true`、`--max-cycles` は `2`、指定なしは `null`、`base` は `"main"`）。
   - `prs`: この run で作った同リポジトリの PR URL（`https://github.com/<owner>/<repo>/pull/N`）の配列（作っていなければ `[]`）。
   - `next`: 残っている次の操作が無ければ文字列ではなく `null` にする。
   - **`close` を `true` にしてよい条件**（すべて満たすときは、利用者に尋ねずに `close: true` で `finish` を実行する。このスキルの依頼は残作業を終えることであり、完了の条件を満たした close はその範囲に入る。逆に、利用者が「Issue を閉じて」と求めていても下の条件を 1 つでも満たさないときは `close: false` で実行し、誤って `close: true` を渡しても helper が終了コード 2 で拒否する）:
     - `acceptance` に `unverified` が無く、すべての `verified` 項目の `evidence` が空でない
     - `items` に `not_done` が無い
     - `next` が `null`
     - Issue が `OPEN`
     - 対象 Issue に対応する `OPEN` の PR（この run で作った `Refs #N` だけの PR を含む）が無い、かつ `prs` に含めたすべての PR が `MERGED`
   - **`finish` の動作と終了コード:**
     - `state` の `issue.repo`・`issue.number` だけから書き込み先を決め、`gh issue view` の URL が `state` の `url` と一致しなければ何も書かずに拒否する。
     - `close` の値によらず、書き込み前に `state` の `own` と `user_prs`（`--pr`）を引き継いで `recheck` と同じ収集を行い、他者の open PR（自分の branch の PR は除く。`--pr` で関連付けた `OPEN` の PR を含む）・他者の claim・ボードの子での自分の claim の未登録または不一致・`dirty`（`own` 以外）・`unknown` のどれかがあればコメントも close もせずに拒否する。
     - 見出し `## マージ後の残作業の記録` のコメントを投稿し（内容から計算した HTML コメント識別子が既にコメント一覧にあれば重複投稿しない）、`close: true` なら `gh issue close --reason completed` を実行して `CLOSED` を確認する。
     - 成功時（終了コード 0）の標準出力 JSON: `{"status": "posted" | "already_posted", "comment_url": "<URL>", "closed": true | false, "reason": null}`。
     - 拒否時（終了コード 2）の標準出力 JSON: `{"status": "refused", "comment_url": null, "closed": false, "reason": "<理由>"}`（入力検証・Git/gh の失敗時は `{"error": "<理由>"}` で終了コード 2）。
   - **Issue 候補の選別のための控え:** `finish` が終了コード 0 を返したら、下の 3 で `STATE_SESSION` を消す前に、実行記録の準備で作った `RECORD_SESSION`（引き継ぎでは `issue-to-pr` が作ったもの）の直下へ次の 3 つを置く。6 章の 4 の起票で helper が照合する。`RECORD_SESSION` が無ければ置かず、6 章の 4 では起票しない（案まで）。

     ```bash
     cp -- "${STATE:?}" "${RECORD_SESSION:?}/followup-survey.json"
     cp -- "${FINISH_REQUEST:?}" "${RECORD_SESSION:?}/followup-finish-request.json"  # バイト単位の写し（helper が marker を計算し直す）
     # followup-finish.json には、finish の標準出力の JSON を書き換えずに保存する
     ```
2. **ボードの子（`<!-- planning-parallel-issues board:... -->`）:**
   - `finish` と下の 3（実行記録の投稿）まで自分の claim を保持してから、`.agents/skills/planning-parallel-issues/references/session-workflow.md`（「継続・公開・解放」）および `references/github-operations.md`（「固定 ref による claim のプロトコル」）の手順と調整役の権限に従って親への反映と claim の解放を行う（このスキルに具体的な操作手順を写さない）。親 Issue を自分の判断で close・書き換えしない。
3. **実行記録の投稿（`run_record.py post`）:**
   - `post` はどの経路でも原則 1 回とし、`issue-to-pr` 5 章「実行記録の投稿」の 3 の実行し直しの例外（秘密の検査・`stop_stage`）に従う。
   - `change` のある run は、`issue-to-pr` 5 章「実行記録の投稿」（`"$ISSUE_TO_PR_DIR/scripts/run_record.py" post`）の終端の規則に従って投稿する（`pr_created`・`merged`・`stopped`）。
   - `change` の無い run（`verify`・`record`・`none` だけ）と、`change` の前に止まった run も、準備した `LEDGER` を `end` で閉じて `"$ISSUE_TO_PR_DIR/scripts/run_record.py" post` で投稿する（`outcome` は `"stopped"`、`pr` は `null`）。`finish` のコメントは残作業の記録であり、実行記録とは別である。
   - `stops` の各停止に `stage` を書く。値は `.agents/issue-format.md` の 6 章「停止の段階」の表から、止まった工程に対応するものを選ぶ。
   - この `stopped` の記録の `stops` には、run を終えた理由を 1 件以上書く（`outcome` が `stopped` の記録は `stops` が空だと作れない。`issue-to-pr` 5 章の「停止が無ければ空」は、この記録には当てはめない）。
     - `finish` まで終えて追加 PR が無い run: `kind: "expected"` の 1 件にする。この正常終了の 1 件の `stage` は、表の「マージ後の残作業」の行の値にする。`reason` には、実際に済ませた確認・記録（`verify` の項目と結果、`record` の内容、または残作業なし。未確認を `next` に残したときはその旨も）と、追加の変更が要らないため PR を作る工程に進まずに終えたことを書く。正常に済んだ作業を、失敗・中断・障害として書かない。
     - 実際の停止の理由がある run（2 章の 8 のオプション検査の拒否、`finish` の拒否を含む 7 章の停止）: その理由を書き、`kind` は `issue-to-pr` 3 章の停止の分類で決める。上の正常な終了の 1 件に置き換えない。
   - `close` まで終えた run（または既に `CLOSED` な Issue に `record`・`none` だけを記録して残作業が無くなった run）では、`STATE` と `FINISH_REQUEST` を置いたセッションディレクトリ（`STATE_SESSION`）を `agent_tmp.py rm` で削除する。未確認・未完了を残して `finish`（`close: false`）で終える run（`--merge` なしの run を含む）と、7 章の止まる run では、再開のためにセッションディレクトリを残し、`STATE` の完全パスを報告する。
4. **Issue 候補の選別:** 1〜3（`finish`、実行記録の投稿、ボードの子では claim の解放）を終えた後、5 の報告の前に、下の「Issue 候補の選別」を 1 回だけ行う。
5. **報告:**
   - 残作業の一覧と結果、受け入れ条件ごとの確認結果、オプションと `base` の適用結果
   - 作った PR の URL（あれば）、Issue の状態（`OPEN` / `CLOSED`）と `finish` コメントの URL、実行記録の投稿結果
   - Issue 候補の選別の結果（下の「Issue 候補の選別」の 6）
   - 利用者が close を求めたが条件を満たさず close しなかった場合は、close しないこと・満たしていない受け入れ条件・次の操作
   - 触らなかったマージ済みの資源（`merged`）がある場合はその一覧と、`repo-cleanup-after-merge` で片付けられること（`--merge` なしの run で作成した自分の PR の資源をマージ後に片付けてから再実行する場合も、残した `STATE` を引き継げば自分の `Refs #N` PR を関連 PR として見つけられる）
   - 未確認の項目と次の操作、実在する Spec・Plan・残存ログ・残した `STATE` の完全パス、所要時間・Herdr ペイン名の更新結果（該当時）

### Issue 候補の選別

マージ済みの PR の記録に残った範囲外の不具合のうち、実際に通常の作業を壊したものだけを、根拠の付いた Issue にする。この節は、このスキルの 6 章の 4 と、`issue-to-pr` 5 章「`--merge` のとき」の 8（`issue-to-pr` が自分の PR をマージした run）から参照する。手順はこの節にだけ定める。

#### 1. 行う時点と回数

- **このスキルの run（単独指定・引き継ぎ）:** `finish` が `posted`・`already_posted` を返し、実行記録の投稿と、ボードの子では claim の解放を終えた後、報告の前に 1 回だけ行う。元の関連 PR はマージ済みなので、`change` の有無、追加 PR の状態（`OPEN`・`cycle_limit`・`main` 以外へ向けて `--merge` を適用しなかった PR・マージ済み）、`STATE_SESSION` を消したかどうかによらず行う。5 章の差し替えで回した内側のループの終了では行わない（5 章の `change` の 7）。
- **`issue-to-pr` の `--merge` の run:** finalize が `merged: true` を返したときだけ、同じ順（実行記録の投稿と claim の解放の後、最終報告の前）で 1 回行う。
- **行わない run:** `finish` の前に止まった run（7 章）、`finish` が拒否された run、通常の `issue-to-pr` の run で未マージのもの、`main` 以外へ向けて `--merge` を適用しなかった PR。
- このために新しい run・`survey`・`finish`・親 Issue への追記・実行記録の投稿を行わない。選別と起票の失敗は補助の失敗として報告し、元の run の結果（outcome・close の条件・停止の理由）を変えない。選別のために本来の run を止めない。

マージ後に後続の処理が失敗したときは、既存の結果を保ったまま次のように扱う。

| マージ後の状態 | 選別と報告 | 起票 |
| --- | --- | --- |
| finalize の Issue の更新が失敗し、`merged: true` | 行う。元の失敗は実行記録の `stops` に残す | 実行記録の投稿と、必要な claim の解放を確かめられれば可 |
| 実行記録の投稿が失敗した | 禁止されていない読み取りで選別し、元の失敗と案を報告する | 起票に必要な公開記録が無いので見送る |
| claim を解放できない、失権した、秘密情報の検査（Gitleaks）が拒否した | 既存の停止・記録の規則を守り、既に読んだ記録とローカルの記録で示せる範囲の候補と、保留の理由を報告する | 書き込まない |
| 通常の `issue-to-pr` の run で未マージ、`main` 以外へ向けて `--merge` を適用しなかった PR | 通常の終了の結果を報告する | 選別を始めない |

#### 2. 経路と環境の判定（司令塔）

今回の利用者の入力と、実際に進んだ経路から `route` を 1 つ決める。入口をモデルの推測で補わない。

| 経路（`route`） | 司令塔が確かめる条件 | agent-runner の担当・CI | Claude Code の無人実行・SDK の印がある | その他 |
| --- | --- | --- | --- | --- |
| `merge` | この run の利用者のメッセージに `--merge` があり（`issue-to-pr` 1 章）、finalize が `merged: true` を返した | 案を保存 | マージの証拠があれば可 | 同左 |
| `handoff` | 利用者が依頼した `issue-to-pr` の `survey` が `route: followup` を返し、このスキルに引き継いだ | 案を保存 | 引き継ぎと `finish` の証拠があれば可 | 同左 |
| `standalone` | 利用者がこの run のメッセージで `/issue-followup-after-merge`（Pi は `/skill:issue-followup-after-merge`）を指定した | 案を保存 | 案を保存 | 返答を受け取れると確かめたときだけ可 |
| （例外なし） | モデルが自分でこのスキルを選んだ、起動元が分からない、利用者のメッセージから入口を確定できない | 例外を使わない | 例外を使わない | 例外を使わない |

- Claude Code の無人実行・SDK の印は、`CLAUDE_CODE_SESSION_ATTENDED=0`、または `CLAUDE_CODE_ENTRYPOINT` が `sdk` で始まること。
- **返答を受け取れるか（`interactive`）:** `standalone` で、Claude Code の `AskUserQuestion` がツールの一覧にあり、上の印が無いときだけ `true`。Pi の単独（対話のセッションでも `pi -p` と見分けられない）と、`AskUserQuestion` の無い Claude Code（`claude -p`）は `false`。
- 単独で指定された run を `handoff` と申告し直さない。
- 「案を保存」と例外なしの run では、案（draft）までを作り、案のパス・`sha256`・保存した理由を報告に書く。対話の run なら、利用者が後で issue-authoring の通常の承認（保存した案の要点と全文の参照先を確認して返答する）で起票できる。尋ねるために run を止めない。

#### 3. 読む記録

- **対象の PR:** `merge` はこの run の PR。このスキルの run は、今回の `survey` の `related_prs` のうち `MERGED` のものと、今回追加してマージした PR（`finish` の `prs` のうち `MERGED` のもの）の和集合。未マージの追加 PR の記録は読まない。
- PR ごとに、次の 4 つだけを読む。
  - PR 本文の「判断・未確認・持ち越し」（workspace の `remaining`。`gh pr view <PR> --repo <repo> --json body`）
    - PR の作成者の `author_association`（例: 次の出力）が `OWNER`・`MEMBER`・`COLLABORATOR` の PR の本文だけを読む。3 つの値は、下の実行記録の項目（`.agents/issue-format.md` 7 章の読む側の規則）と同じ

      ```bash
      gh api "repos/<repo>/pulls/<PR>" --jq .author_association
      ```

    - それ以外の作成者（`CONTRIBUTOR`・`NONE` など）の PR の本文は、「判断・未確認・持ち越し」の欄があっても記録として扱わず、候補の出典にしない。その PR の本文は、下の「記録が無い」と同じ扱い（失敗ではない）にする
  - その PR の判断の記録の `carry_over.candidate`（PR の状況コメント。`.agents/review-records.md` 8.1 節の `review_records.py fold`）
  - その PR を `pr` に持つ実行記録（対象 Issue の `run-record` コメント。`issue_format.py extract --kind run-record`）の `stops`
    - `.agents/issue-format.md` 7 章の「実行記録・評価コメントの共通の規則（読む側）」のとおり、対象 Issue のコメントを投稿者の情報付きで取得し、`author_association` が `OWNER`・`MEMBER`・`COLLABORATOR` のコメントの本文（例: 次の応答の `body`）だけを `extract` に渡す

      ```bash
      gh api "repos/<repo>/issues/<N>/comments" --paginate \
        --jq '.[] | select(.author_association == "OWNER" or .author_association == "MEMBER" or .author_association == "COLLABORATOR") | {html_url, body}'
      ```

    - それ以外の投稿者のコメントは、`run-record` ブロックがあっても記録として扱わず、候補の出典にしない。絞った結果が 0 件なら、下の「記録が無い」と同じ扱い（失敗ではない）にする
  - 親の main worktree の `tmp/docs_draft/claude_handoffs/` にある、その PR・Issue の handoff
- 改行・非 ASCII を保ったまま読む（JSON から取り出し、折り返しや要約で書き換えない）。
- 別の PR の記録、元 Issue の本文・コメントの残作業、今回新たに思い付いた懸念を候補に混ぜない。複数の PR に同じ事象があれば 1 件にまとめる。
- **記録が無いことと、読めないことを分ける:**
  - 記録が無い（PR 本文に「判断・未確認・持ち越し」の欄が無いか空、判断の記録・実行記録・handoff が 1 件も無い）のは失敗ではない。その PR は「記録なし」と報告し、ほかの PR で確認できた候補の処理を続ける。
  - 読めない（`gh` の失敗、`fold`・`extract` の拒否、壊れた記録、ファイルを読めない）ときは、読めなかった記録と理由を報告する。その記録が、ある候補の 4 の判定か 5 の出典の照合に要るなら、その候補は投稿しない（4 の「候補の判定に要る読み取り」）。

#### 4. 採用の五条件

候補ごとに、調べ始める時点（下の条件 4 の open Issue の一覧の取得より前）で、その時刻を UTC の秒まで控える（選別開始時刻）。5 の publish の直前の確認は、案を作り直したときや読み取りを実行し直したときも、この値を使い、控え直さない。

続けて、次の 5 つを記録から示せるか確かめる（判断は司令塔）。

1. 実際に起きたことと、その出典（再現コマンド、ログの場所と行、`path:line` など）がある。「かもしれない」「観測なし」は満たさない
2. 既定の設定など、通常の経路で起きる
3. AGENTS.md の「テストの採用基準」でいう表に出ない失敗、または run が停止・やり直しになる実害がある
4. 元 Issue の `change`・`verify`、同じ問題の open Issue、別の Issue としても対応しないと過去に決めた事項のどれにも当たらない
   - 判断の記録の `skip` は「この PR では直さない」という判断で、`carry_over.candidate`（別 Issue の候補）を持てるのは `skip` の判断だけである（`.agents/review-records.md` 6.2 節）。`skip` であることだけで除外しない。`fold` の結果（判断ごとの今の状態）で、その候補の判断と、同じ事象を扱うほかの判断の `reason`・`revisit_when`・`carry_over` を読み、別の Issue でも扱わないと決めたことが記録から読めるときだけ除外する（例: 同じ事象の `carry_over` の無い `skip` が、対応が要らない理由を書いている）。同じ事象の判断が `carry_over.issue` を持つなら、その Issue を同じ問題の Issue として確かめる。元 Issue の本文・コメントと handoff の「対応しない」という決定（3 章の 2）も同じように確かめる
   - 起票先は、候補が属するファイルの checkout で `repository-ownership` の route check（`which`）を実行して決める。その repo の open Issue は、検索ではなく一覧を最後のページまで読み、PR を除いた全件のタイトルと本文を候補と比べる

     ```bash
     gh api "repos/<起票先>/issues?state=open&per_page=100" --paginate \
       --jq '.[] | select(.pull_request == null) | {number, title, body, html_url}'
     ```

     - この一覧は open の PR も返すので、`pull_request` のあるものを除く。除いた後に 0 件なら、同じ問題の open Issue は無い
     - 終了コード 0 で最後のページまで読めたときだけ、同じ問題の open Issue が無いと判断する。途中で失敗したときに出力された分は使わず、下の「候補の判定に要る読み取り」の失敗として扱う
     - `gh issue list --search` の既定の 30 件や `--limit` で広げた件数、検索 API の 1,000 件までの結果は、一覧の一部でしかない。要点の語で絞るときは、取得した全件の中で絞る。検索の結果だけで重複なしと判断しない
5. 停止条件・確認待ち・新しい状態やオプションを増やさずに直せる。既存のルールの整理や自律での復旧でどう直せるかを書ける

すべて満たした候補だけを採用する。数の上限は設けない。起票先が登録されていなければ起票せず、パスと origin を報告する。

**候補の判定に要る読み取り:** 次のどれかが読めなければ、その候補は採否を決めずに「未確認」とし、投稿しない。一時的な失敗は間をおいて 1 回だけ実行し直してよい。

- 候補の出典の PR の、3 の 4 つの記録（出典の記録と、条件 4 の過去の決定を確かめる判断の記録・実行記録・handoff）
- 条件 4 の open Issue の一覧（最後のページまで）
- 5 の publish の直前の最新 10 件

**未確認の候補の案:**

- 読めた記録で五条件に反するものが無く、候補の内容と起票先（条件 4 の route check）が分かっていれば、読み取りの失敗が案の作成より前でも、5 の手順で案を作って保存する（`publish` は実行しない）。本文には、確かめられなかった条件と読めなかった記録を書き、個別の承認なしに起票したとは書かない。
- 起票先が決まらない、候補の内容を読めない、`draft create` が `draft_saved` を返さず issue-authoring の「helper の出力ごとの次の操作」でも直せない、のどれかで案を作れなければ、作らずにその理由を報告する。
- どちらも 6 の「未確認の候補」の 1 行で報告する。

別の PR の記録が無いこと、または別の PR の記録が読めないことは、この候補の判定を止めない（その PR の候補が確かめられないことを報告する）。

#### 5. 起票

採用した候補ごとに、issue-authoring の「投稿の流れ」の 1・2（`agent_tmp.py mkdir issue-src`・`issue-draft`、`publish_issue.py draft create`）で案を作る。書式・ラベル・Gitleaks の検査・SHA の照合・journal は既存のものをそのまま使う。

- 本文には、出典の PR の URL、候補の出典（どの記録か。公開されている URL）、今回の公開実行記録コメントの URL（`result.json` の `url`）、この選別で利用者の個別の承認なしに起票したこと（2 の表で「可」の行で送る案だけ。案の保存までの案には書かない）、五条件の根拠を書く。秘密情報、検査していないログの中身、ローカルの記録・handoff の本文を転載しない（場所と要点だけ）。
- `--parent`・`--blocked-by` を付けない（helper が `relations` で拒否する）。
- 個別の承認を省いて送れるのは、2 の表で「可」の行だけ。

**helper に渡す資料:** 候補ごとに、その案を作った司令塔が JSON を 1 つ書き、手順 1 の入力用のディレクトリに置く。権限の証明ではなく、照合する記録の場所である。未知のキー・壊れた JSON・相対パスは終了コード 2 で拒否される。

```json
{"version": 1, "route": "merge", "interactive": false, "pr": "https://github.com/<owner>/<repo>/pull/<N>", "checkout": "<候補のファイルの checkout の絶対パス>", "run_record": "<RECORD_SESSION>/record/attempt-<n>/result.json"}
```

| キー | 値と取得元 |
| --- | --- |
| `route`・`interactive` | 2 の判定（`merge`・`handoff`・`standalone`）。`interactive` は `standalone` でだけ使われ、確かめたときだけ `true` |
| `pr` | 候補の出典の PR。対象 Issue と同じ repo |
| `checkout` | 4 の route check に使った checkout（ワークスペースは `$PARENT`、プロジェクトは登録された clone） |
| `run_record` | 今回の run で最後に実行した `run_record.py post` の出力先にある `result.json` の絶対パス（`$RECORD_OUT/attempt-<n>/result.json` の `<n>` は最後の実行の番号）。起票には `status` が `posted` または `already_posted` の記録が必要 |

`handoff`・`standalone` では、6 章の 1 で控えた `followup-survey.json`・`followup-finish-request.json`・`followup-finish.json` が、`run_record` と同じ `RECORD_SESSION` の直下に要る。

**publish の直前の確認（候補ごと）:**

1. 4 で控えたその候補の選別開始時刻を使う（ここで控え直さない）
2. `publish` の直前に、起票先の Issue を作成の新しい順に、状態によらず読み直す。PR を除いて最新の 10 件を見る（PR を除いて 10 件に満たず次のページがあれば、続きも読む）

   ```bash
   gh api "repos/<起票先>/issues?state=all&sort=created&direction=desc&per_page=100" \
     --jq '[.[] | select(.pull_request == null)] | .[:10]'
   ```

3. そのうち選別開始時刻と同じ秒以降に作られたもの（新着）を、タイトルと本文で候補と比べる。タイトルが違っても同じ問題なら、その候補の投稿を見送り、既存 Issue の URL を報告に書く。別個の残件があり五条件をすべて満たすときだけ、その範囲で案を作り直し（新しい空のディレクトリ・新しい `sha256`）、2 からやり直す
4. 読み取りに失敗したら（一時的な失敗は間をおいて 1 回だけ実行し直す）、投稿せずに案を残し、その候補を未確認として 6 で報告する

`publish` を実行し直すときは、案を作り直した場合も資料を直した場合も、毎回この確認を 2 から、同じ選別開始時刻でやり直してから送る。検索と送信の間の完全な排他は求めない。確認を通ったら送る。

```bash
uv run --project "$PARENT/tools/devenv" --locked python "$PARENT/.agents/skills/issue-authoring/scripts/publish_issue.py" publish \
  --draft <案のディレクトリ> --sha256 <draft_saved の sha256> --post-merge-context <資料の JSON のパス>
```

**照合の分担:** helper は利用者の意図を見つけられない。経路の申告と五条件の判断は司令塔の責任であり、実在しない入力・承認・実行を資料に書かない。

| 司令塔が判断する | helper が最初の書き込みの前に確かめる |
| --- | --- |
| 五条件と採否、新着が同じ問題か | 操作が `create` で、関係（`parent`・`blocked_by`）が無い。案の `sha256` |
| 今回の利用者の入力・入口と `route`、返答を受け取れるか | agent-runner の担当（`AGENT_RUNNER_DEPTH`）と CI を経路によらず最初に拒否する。`standalone` は Claude Code の印か `interactive: false` でも拒否する（`interactive_not_confirmed`） |
| 起票先（route check） | `checkout` の登録先と案の宛先が一致する |
| 本文に書く出典と根拠 | 本文が `pr` と実行記録コメントの URL を含む。今回の `result.json`・`request.json`・ledger が、公開された実行記録（信頼できる作者、対象 Issue、`session`、開始・終了の時刻、`outcome`、`pr`）と対応する |
| 出典の PR の選び方（3 の対象の PR） | `merge`: 実行記録が `outcome: merged` で `pr` が出典の PR、出典の PR が `main` にマージ済み。`handoff`・`standalone`: 控えた `survey`・`finish` と `finish` のコメント（信頼できる作者・見出し・marker）、追加 PR が無ければ実行記録が `stopped`・`pr: null`、あれば `pr` が追加 PR のどれか、出典の PR が survey の `MERGED` の関連 PR か追加 PR で、マージ済み |

**出力ごとの扱い:**

- `published`・`already_published`: URL を報告に書き、その候補の案と入力用のディレクトリを `agent_tmp.py rm` で消す
- `non_interactive`・`origin_unverified`（`reason` 付き）: 送らずに案を残し、理由を報告する。`--post-merge-context` を外した通常の `publish` で送り直さない
- 終了コード 2: 資料か引数の誤り。この run が書いたものなら直し、publish の直前の確認を同じ選別開始時刻でやり直してから 1 回だけ実行し直す。なお拒否されれば案を残す
- `uncertain`: 送り直さず、案と journal（案のディレクトリの `result.json`）を残して報告する
- そのほか: issue-authoring の「helper の出力ごとの次の操作」に従う。案を作り直したら publish の直前の確認を同じ選別開始時刻でやり直す。「改めて承認を得る」は、この節の確認のやり直しと読み替える。止まる出力（`scan_failed`・`gh_failed`）は案を残して報告する

#### 6. 報告

選別を終えたら 7 の PR への投稿の手順に従い、その後で次を報告する。

- 採用した候補: 1 件につき 1 行で、五条件の根拠と、作った Issue の URL、または起票しなかった理由（案のパス・`sha256`）
- 採用しなかった候補: 1 件につき 1 行で理由。既存 Issue があればその URL
- 未確認の候補（4 の「候補の判定に要る読み取り」が失敗した）: 1 件につき 1 行で、読めなかった記録、確かめられなかった条件と、残した案のパス・`sha256`、または案を作れなかった理由
- 採用した候補が 1 件も無ければ「Issue 候補なし」の 1 行を書く。未確認の候補が残るときもこの 1 行を書き、続けて上の未確認の候補の行（読めなかった記録と理由）を併記する
- 記録の無い PR、読めなかった記録、選別・起票の失敗と残したパス
- PR に投稿したコメントの URL（PR ごと。同じ識別子のコメントがあればその URL）、または投稿しなかった理由

#### 7. PR への投稿

選別を行った run では、候補の有無や採否によらず、3 の「対象の PR」それぞれにコメントを 1 件投稿する（経路 `merge` はこの run の PR だけ）。

- 見出しは `## マージ後の Issue 候補の選別`。
- その PR を出典に持つ候補を 1 件につき 1 行で書く。採用した候補は起票した Issue の URL、または起票しなかった理由を書く。採用しなかった候補は理由と、既存 Issue があればその URL を書く。未確認の候補は未確認の理由を書く。
- その PR に候補が無いとき、または採用した候補が無いときは「Issue 候補なし」の 1 行を書く。採用しなかった候補や未確認の候補があれば、その行も併記する。
- 末尾に識別子 `<!-- issue-candidate-selection: <RECORD_SESSION のディレクトリ名> -->` を付ける。
- 秘密情報、検査していないログの中身、ローカルの記録・handoff の本文やローカルのパスが指すファイルの中身は転載しない。起票と同じく、場所と要点だけを書く。

PR ごとに次の順で行う。

1. コメント本文を `RECORD_SESSION` の下のファイルに書く。
2. `gh api "repos/<repo>/issues/<PR>/comments" --paginate` で対象の PR のコメントを読み、本文に同じ識別子があるコメントが見つかれば投稿せず、そのコメントの `html_url` を使う。
3. 手順 1 の本文ファイルを、親の main worktree を cwd にして、マージ済みの `secret_scan.py body-scan` で検査する。`--body` には本文ファイルの絶対パス、`--cwd` には自分が作った `RECORD_SESSION`（`body-scan` がその下に一時ディレクトリを作り、所有者を確かめる）を渡す。`body-scan` は空の除外ファイルを使い、`GITLEAKS_CONFIG`・`GITLEAKS_CONFIG_TOML` を外し、本文中の `gitleaks:allow` を無視して検査する。一時ディレクトリの作成と後片付けは `body-scan` が行うので、自分では作らず消さない。

   ```bash
   cd -P -- "$PARENT" && uv run --project "$PARENT/tools/devenv" --locked python "$PARENT/.agents/scripts/secret_scan.py" \
     body-scan --body "<本文ファイルの絶対パス>" --cwd "$RECORD_SESSION"
   ```

   検査が終了コード 0 のときだけ、`gh pr comment <PR の URL> --body-file <本文>` で投稿する。投稿先は「3. 読む記録」で決めた対象の PR の URL で指定し、PR 番号を渡さない。

次の場合は投稿せず、補助の失敗として 6 で理由を報告する。元の run は止めない。

- この節の 1 の表で「書き込まない」としたとき（claim を解放できない、失権した、Gitleaks が拒否した）。
- `RECORD_SESSION` が無く、識別子を作れないとき。
- 手順 2 の読み取り、手順 3 の検査または投稿が失敗したとき。Gitleaks が秘密情報を検出したとき、または検査を実行できなかったときは投稿しない。読み取り・投稿の一時的な失敗は、間をおいて 1 回だけ実行し直す。投稿の成否が分からない場合は、再投稿する前に手順 2 で同じ識別子の有無を確かめる。読み取りに失敗して有無を確認できなければ再投稿しない。

## 7. 停止時の報告

次のどれかに当たったら作業を止め、再開や状況確認に必要な情報を省略せずに報告する。

- 入力・オプション検査の拒否（終了コード 2）
- `survey` の終了コード 2、`open_pr`・`blocked`・`initial`、`--resume-state` 候補の複数一致
- 3 章の実行前に止まる 3 条件（利用者の承認・判断要求、コメントの未解放の担当、未完了の先行 Issue・未マージ PR）、closed の Issue に `change`・`verify` がある
- `recheck` の `verdict` が `"ok"` 以外（`"open_pr"`・`"blocked"`・`"closed"`）、`register`・`finish` の拒否（終了コード 2）
- `change` 工程中の `issue-to-pr` の停止条件

この章の停止（`finish` の前の停止と `finish` の拒否）では、6 章の「Issue 候補の選別」を行わない（照合する `finish` の結果が無い）。停止の報告に、選別をしなかったことを書く。

停止時は次を必ず行う。

- 実行記録の準備（2 章の 7。引き継ぎでは `issue-to-pr` 2 章）が済んでいれば、`issue-to-pr`「停止時の報告」に従い `LEDGER` を `end` で閉じて `"$ISSUE_TO_PR_DIR/scripts/run_record.py" post` を原則 1 回試みる（未マージなら `outcome: "stopped"`、マージ済みなら後続処理の失敗を `stops` に残した `outcome: "merged"`）。各停止の `stage` は 6 章の 3 に従い、実行し直しは `issue-to-pr` 5 章「実行記録の投稿」の 3 の例外（秘密の検査・`stop_stage`）に従う。**単独指定で `survey` 失敗、または `route` が `open_pr`・`blocked`・`initial` で止まる場合は実行記録の準備の前なので、ledger も実行記録の投稿も無い。** Herdr ペイン名の更新規則も `issue-to-pr` 3 章に従う。
- **`STATE` を削除せずに残し**（単独指定の `initial` で `own` と `user_prs` が空のまま終える場合、および `STATE` 未作成で空のセッションディレクトリを削除した場合を除く）、停止報告に次をすべて書く。
  - 停止した理由
  - `STATE` の完全パス（入力確定前に止まった場合や削除した場合はその旨）
  - 観測した資源ごとの種別・パスまたは branch 名・SHA・分類（`merged` / `open_pr` / `dirty` / `unknown` / `own`）、および open PR・claim の状態
  - 触らなかったマージ済みの資源（`merged`。片付けは `repo-cleanup-after-merge`）
  - 実施済みの作業・検証結果、実行記録の投稿結果（または実行記録の準備前のため投稿なし）
  - 次の操作（`open_pr` なら `issue-to-pr` 2 章の 4 の案内、再開なら `STATE` のパスを引き継いだ `/issue-followup-after-merge` の再実行など）

## 8. ランタイムごとの違い

- **Claude Code:** `/issue-followup-after-merge <Issue> [--pr <PR>]... [--implement AGENT] [--spec-review AGENT] [--design-review AGENT] [--plan-review AGENT] [--merge [ループ用オプション]] [自然文の追加指示]`。引数から 2 章の規則で `INPUT` を切り出す。モデルが Skill ツールでこのスキルを呼ぶときや自然文から選んだときは、`--merge`・`--spec-review`・`--design-review`・`--plan-review` を補わない。`change` で `pr-review-fix-loop`・`--spec-review`・`--design-review`・`--plan-review` を使う場合や `issue-to-pr` から引き継ぐ場合も、`issue-to-pr` の「ランタイムごとの違い」と同じ規則に従う。
- **Pi:** `/skill:issue-followup-after-merge ...` から起動する。自然文だけで明示 `/skill:*` 限定の指示があるときは、読み取りだけで入力を解決して次の入口を案内して終える（`issue-to-pr` 1 章と同じ）。`--controller-runtime`・`--controller-model` の指定も `issue-to-pr` の「ランタイムごとの違い」に従う。
- **司令塔の登録と自己レビュー:** `issue-to-pr` から引き継いだ run は、`issue-to-pr` の 2 章の 2 で確かめ済みで、保持した `controller.model`（`resolve` では `model`）をそのまま使う。単独起動では 2 章の 8 の検査が、未登録の司令塔と、自己レビューに対応していない司令塔への `self-review` の `self` の割り当てを終了コード 2 で拒否する。扱いは `pr-review-fix-loop` の「ランタイムごとの違い」の「司令塔の登録と自己レビュー」に従い、拒否が claim の取得の前なので、ボードの子へは投稿せず、このスキルの 7 章「停止時の報告」に従う。agy の司令塔も、モデルの slug が無いことや既定の `self-review = self` を理由に止まらない（モデルは `issue-to-pr` の「ランタイムごとの違い」の `--controller-model` のとおり）。
