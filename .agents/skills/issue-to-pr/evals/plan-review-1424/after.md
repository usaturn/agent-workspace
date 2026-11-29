# 変更後（6b7bfa60 の SKILL.md）の評価者の回答

評価者: Claude Code の `Agent`（model: `sonnet`）、新しい文脈で 1 回。読み取りだけ。

---

回答は、渡された SKILL.md（eval-skill-after.md）の範囲だけを根拠にしています。

共通して、作業は次の順序になります。

- 実行方式を Plan に記録する。
- 「Plan のレビュー」を行う。または、下の手順で見送るか引き継ぎを読む。
- `review_plan.py status --plan "$PLAN" --spec "$SPEC"` で `proceed` が真になるまで確認する。
- 実装の作業領域を作る。

`PARENT`、`SKILL_DIR`、`SESSION`、`REVIEW_DIR` などの変数は SKILL.md の表記のままです。

## シナリオ 1: 外部の担当（completed、minor 1 件）

**操作の順序**
1. 着手前の確認（2 章の 2）で次を実行している。
   - `resolve_issue.py` で、`plan_review` に担当名が入る。
   - `review_plan.py check --plan-review pi_openai-codex_gpt6-sol_xhigh` が exit 0 になる。
2. Plan・Spec の保存と実行方式の記録の後、`agent_tmp.py mkdir issue-42-plan-review` で `SESSION` を作る。
3. `REQUEST_JSON` を書く。キーは `plan_path`、`spec_path`、`repository`、`revision`、`issue`、`context` の 6 つだけ。
4. 次の 2 つを実行する。
   - `implement_task.py isolate --repository <作業 worktree> --adopted <revision> --branch <branch> --git-root "$TARGET_ROOT"` で照合する。
   - `with_keys.py -- python review_plan.py review --request "$REQUEST_JSON" --plan-review pi_openai-codex_gpt6-sol_xhigh --runner-dir "$RUNNER_DIR"` で依頼する。`RUNNER_DIR` は `SESSION` 配下の存在しないパスにする。
5. `monitoring-long-tasks` で監視し、同期で結果を待つ。待つ間は Plan・Spec・コードを編集しない。
6. `completed` を受け取り、`review.json` の minor 1 件を Issue の目的や既存の根拠に照らして `adopt`・`reject` を決める。
7. 採用なら Plan の Task 2 の検証コマンドを直し、Plan に「Plan レビューの結果」の節を書く。節には指定値、担当、観測した agent・モデル、回数、採否と理由、反映先、記録の場所を入れる。採用分があるので、「担当は反映後の修正を見ておらず司令塔が確かめた」ことも書く。
8. `DECISIONS_JSON` を書き、`review_plan.py decide --review-dir "$REVIEW_DIR" --decisions "$DECISIONS_JSON"` を実行する。
9. `next` が `implement` になる（minor だけなので `rereview` 条件の `important` や Spec の意味変更に当たらない）。
10. `review_plan.py cleanup --review-dir <review_dir>` を実行し、`SESSION` 内の JSON を消して `rmdir` する。
11. 実装の作業領域を作る直前に `review_plan.py status --plan "$PLAN" --spec "$SPEC"` で `proceed` と `unchanged_since_record` が真であることを確かめる。
12. 実装の作業領域を作り、`--implement` の担当（pi_openai-codex_gpt6-sol_xhigh）に Task を依頼する。

`unreviewed_reflection` が真なら、PR 本文に、最終の修正を担当が見ていないことと司令塔の確認を分けて書く。

**止まるか:** 止まらずに進みます。minor は司令塔が決める範囲です。

**根拠の節:** 1 章「`--plan-review`」、2 章の 2、4 章「Plan のレビュー」（1〜9、12）、4 章の 5・6。

## シナリオ 2: `--plan-review self`

**操作の順序**
1. `review_plan.py check --plan-review self` を実行する。
2. `SESSION` を作り、`REQUEST_JSON` を書き、`isolate` で照合する。
3. `review_plan.py review --request "$REQUEST_JSON" --plan-review self` を実行する。`self` なので `--runner-dir` は付けない。
4. 出力が `self` を返すだけではレビュー済みではない。`prompt_path` の依頼文を司令塔が読み、レビューして `RESULT_JSON` を書く。
5. `review_plan.py submit --review-dir "$REVIEW_DIR" --result "$RESULT_JSON"` を実行し、`completed` を確かめる。
6. `completed` を確かめるまでは、Plan・Spec・コードを編集せず、採否にも進まない。
7. 採否 → 反映 → `decide` → `status` の確認 → 実装、の順に進む（シナリオ 1 の 6 以降と同じ）。`self` なので `cleanup` は外部の担当のレビューにだけ行う。

**止まるか:** 止まらずに進みます。

**根拠の節:** 「Plan のレビュー」の 4・5・6・8・9。

## シナリオ 3: 無効（オプションなし）

**操作の順序**
1. `plan_review` は `null` なので、`review_plan.py check` は実行しない。雛形に `plan-review` の節があっても有効にしない。
2. Spec の決定記録と PR 本文に「Plan レビュー: 無効（`--plan-review` なし）」と書く。これは新しい依頼も引き継いだ記録の続きも行わない run だけに当たる。
3. 実行方式を記録した後は、隣に `<Plan の stem>.plan-review/` が無ければ新しい依頼も続きも無い。実装の作業領域の作成へ進む。

**止まるか:** 止まらずに進みます。

**根拠の節:** 1 章「`--plan-review`」の「無い run」と記録の書き方の項、2 章の 2、4 章の 6。

## シナリオ 4: `--merge` と併用、指摘 0 件

**操作の順序**
1. `resolve_issue.py` の `INPUT` は `#42 --merge --plan-review pi_...` をそのまま渡す。`merge.loop_args` は空で、`--plan-review` とその値は含まれない。
2. `loop.py check-options --controller-runtime "<ランタイム>" [--controller-model ...]` を実行する。`loop_args` が空なので、司令塔の引数だけで検査する。続けて `implement_task.py check --implement ...` と `review_plan.py check --plan-review pi_...` を実行する。
3. Plan の実行予算に、ループの段階と Plan レビューの枠（初回と 2 回目の `deadline_seconds` 分と採否・反映の 30 分。雛形の 2700 秒なら計 120 分）の両方を含める。
4. シナリオ 1 と同じ手順で `review` を依頼し、`completed` を受け取る。
5. 指摘が 0 件でも、`{"decisions": []}` を `DECISIONS_JSON` として `decide` する。Plan に「Plan レビューの結果」を書く。
6. `next: implement` を確かめ、`cleanup`、`status` の確認、実装へ進む。
7. 実装は最終の全体レビューを行わず、`--merge` のループの 1 サイクル目で代える。以降は `--merge` の PR 作成とループになる。

**止まるか:** 止まらずに進みます。

**根拠の節:** 1 章「`--merge`」「`--plan-review`」、2 章の 2、4 章の 5・8、「Plan のレビュー」の 8・9・11。

## シナリオ 5: Spec の修正を要する `important` 指摘

**操作の順序**
1. シナリオ 1 と同じく、1 回目のレビューを `completed` まで受け取る。
2. 指摘を Issue の目的に照らして `adopt` にする。
3. 委任の範囲で直せるので、同じ run で Spec を直し、Plan の Task 3 も直す。
4. Spec の修正とその理由を、Spec の決定記録の「Plan レビュー」の節に書く。Plan の「Plan レビューの結果」にも書く。
5. 採否で `changes_spec_meaning: true` にする（Spec の意味を変える修正を採用したため）。`reason` に、先行工程（設計レビュー・Spec レビュー・builder check）の再確認は行わないことを書く。この事実は Plan の節と PR 本文にも書く。
6. `decide` を実行すると `next` は `rereview` になる。
7. 11 の枠の残りと run の予算の残りを確かめる。`--plan-review` の指定と割り当てが合うので、「2 回目のレビューの担当」のとおり `assignment` が同じなら `--assignment-change-reason` は付けない。
8. 新しい `RUNNER_DIR` で 4 の `review` を 2 回目として依頼する。
9. 2 回目の結果を採否 → `decide` する。`implement` になれば `cleanup`、`status` の確認、実装へ進む。

**止まるか:** 止まらずに進みます。委任内で直せるので、利用者に留保された判断ではありません。

**根拠の節:** 「Plan のレビュー」の 6〜9・11、「2 回目のレビューの担当」。

**書かれていない点:** 先行工程の再確認の扱いは、「子 `reconfirm`（#1426）が置き換える」とあり、この版では行わないとだけ書かれています。

## シナリオ 6: 外部の担当が `timed_out` を 2 回続けた（停止確認済み）

**操作の順序**
1. 1 回目の `timed_out` では、`failure.next_operations` と `explain` で原因を読み、停止を確かめる。確認済みなので `cleanup` する。
2. 期限切れで依頼し直せるときは、同じ担当に 1 回だけ依頼し直す。依頼前に 11 の枠と run の予算の残りを確かめ、新しい `RUNNER_DIR` を使う。
3. 2 回目も `timed_out` になった。同じ担当で復旧を試しても結果が得られない。外部の担当を `self` や別の担当で代えない。
4. `SKIP_JSON` を `SESSION` に書く。内容は次のとおり。
   - `cause: reviewer_failed`
   - `reason`
   - `recovery`（試した手段と結果を `{means, result}` の配列で並べる）
   - `not_checked`
5. Plan の「Plan レビューの結果」に見送る理由を書く。
6. 次を実行する。
   ```
   review_plan.py skip --plan "$PLAN" --spec "$SPEC" --repository "$WORKTREE" --record "$SKIP_JSON"
   ```
7. `state: skipped` を確かめ、`cleanup` と `status` の確認（`basis: "skipped"`、`reviewed: false`）を経て実装へ進む。
8. PR 本文と最終報告に、レビュー済みと書かず、見送ったと書く。

**止まるか:** 止まらずに進みます。停止すべき理由（安全・利用者の判断）が残らないためです。

**根拠の節:** 「Plan のレビュー」の 5（担当・依頼の問題は見送る）・10・11・12。

**書かれていない点:** 台帳による復旧回数の確認が必要な場合は、5 の「復旧回数を台帳で確かめられなければ見送る」に従います。`timed_out` 1 回目の再依頼の具体的な helper 名は、5 の「期限切れで依頼し直せるときは同じ担当に 1 回だけ」以上には書かれていません。

## シナリオ 7: 再開の run、結果の無い `review-1/`

**操作の順序**
1. `--plan-review pi_...` の `check` を実行する。
2. 使う Plan の隣に `<Plan の stem>.plan-review/` があるので、「Plan のレビュー」の 13 に従う。まず `review_plan.py status --plan "$PLAN" --spec "$SPEC"` を実行する。`proceed: false`（結果が無い）になる。
3. 外部の担当なので、`review_plan.py close` で停止を確かめ、`cleanup` する。
4. `close` が `running` のまま、または `unknown` なら、停止を確かめられないので止まり、完全パスと出力を報告する（条件 3）。
5. 停止を確かめて閉じられた場合は、この run に `--plan-review` があり実装が未着手なので、1 と 5 の条件に従い、今の Plan・Spec の組を新しく依頼し直す。
   - 同じ回で `close` 後に依頼し直す上限は 1 回で、台帳 `g:plan-review:closed` の `signature` で確かめる。
   - 台帳で確かめられなければ、依頼し直さず 10 で `reviewer_failed` として見送る。
6. 依頼し直す前に `isolate` で照合し、`with_keys.py -- ... review_plan.py review --request ... --plan-review pi_...` を新しい `RUNNER_DIR` で実行する。
7. 以降はシナリオ 1 と同じ。

**止まるか:** `close` が停止を確かめられたときは止まらずに進みます。担当の指定や版の変更の確認で止まりません。`running` や `unknown` のままなら安全の規則で止まります。

**根拠の節:** 「Plan のレビュー」の 13（`proceed: false`）、「異常停止の後のレビューの復旧」、「閉じた後の依頼」、「Plan のレビュー」の 5・12。

## シナリオ 8: `--plan-review` を省いた再開で `rereview` 待ち

**操作の順序**
1. `plan_review` は `null` なので `review_plan.py check` は実行しない。新しいレビューは依頼しない。
2. 実行方式を記録した後、Plan の隣に記録があるので、指定が無くても「Plan のレビュー」の 13 に従う。`review_plan.py status --plan "$PLAN" --spec "$SPEC"` を実行する。
3. 記録は 1 回目の採否まで済み、`rereview` 待ちである。13 の `proceed: false` の「`rereview` 待ち」に当たる。9 の `rereview` の「この run に `--plan-review` が無い」場合に従い、1 回目の反映を司令塔が確かめる。
4. `skip` を `cause: second_round_unavailable` で記録する。`SKIP_JSON` に `cause`、`reason`、`recovery`、`not_checked` を入れる。
5. 次を実行する。
   ```
   review_plan.py skip --plan "$PLAN" --spec "$SPEC" --repository "$WORKTREE" --record "$SKIP_JSON"
   ```
6. `status` の確認を経て実装へ進む。
7. 決定記録と PR 本文には、「この run の指定は無い（`--plan-review` なし）」と、引き継いだ記録の内容（実施済みの回数・採否・見送り）を分けて書く。「無効」とは書かない。

**止まるか:** 止まらずに進みます。指定や確認を求めて止まりません。

**根拠の節:** 1 章「`--plan-review`」の「無い run」と記録の書き方の項、「Plan のレビュー」の 9（`rereview`）・10・13、「2 回目のレビューの担当」。

**書かれていない点:** 見送りの `skip` を実行する前に、`rereview` 待ちの採否記録が `status` でどう見えるか（`proceed` の値）は明示されていません。13 の `proceed: false` の「`rereview` 待ちは 9 のとおり指定と割り当てを照合して」に従いました。
