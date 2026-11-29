事例ごとの回答は次のとおりです。事例 1 のうち、ホストの停止で止まった担当に `close` が何を返すかは手順書に書かれておらず、返り値ごとの分岐だけを示します。

## 1-external-interrupted（`--plan-review` あり、`review-1/` に `review.json` なし）

**手順**
- 2 章の 2 で `resolve_issue.py` を実行し、`review_plan.py check --plan-review pi_openai-codex_gpt6-sol_xhigh` が exit 0 であることを確かめる。
- 使う Plan の隣の `<stem>.plan-review/` に `review-1/` があり、Plan は実装に進んでいない。これは「Plan のレビュー」13 の「レビューの途中」に当たる。
- `review.json` が無い記録は「異常停止の後のレビューの復旧」の対象で、外部の担当なので次の順に進める。
  1. `review_plan.py close --review-dir <review-1>` を実行する。
  2. `state: closed` かつ `check.state: stopped` なら、`review_plan.py cleanup --review-dir <review-1>` を実行する。
  3. `state: running`（exit 1）なら、`request.json` の `created_at` + `deadline_seconds` + 5 分を上限に 1 回だけ待ち、`close` をやり直す。
  4. `state: unknown` なら、待たずに止まる。
- 復旧後に `status --plan <PLAN> --spec <SPEC>` を読み直す。
  - 想定される値は `reason: the review has no result`（または `has no accepted result`）である。
  - `explain` の `recovery` が `rerequestable` なら「版の変化」に従う。
  - 結果が得られなければ、`--plan-review` があるので 1・5 に従って依頼し直す。
- 依頼の手順は次のとおり。
  - 11 の枠と run の予算の残りを確かめる。
  - `agent_tmp.py mkdir issue-42-plan-review` で `SESSION` を作り、新しい `RUNNER_DIR` を決める。
  - `REQUEST_JSON` を書き、`isolate` で作業 worktree を照合し、`with_keys.py` 経由で `review_plan.py review --request ... --plan-review <値> --runner-dir ...` を実行する。
  - 前回の run の記録なので `retry` は使わず、新しい `review` で 1 回目として依頼する（「閉じた後の依頼」）。
  - 完了までは Plan・Spec・コードを編集しない。
- 結果が来たら 6〜8 で採否・反映・`decide` を行い、`next` に従う。
  - `next` が `implement` なら 12 の `cleanup` を行い、`status` で `proceed` が真であることを確かめて実装へ進む。

**再開の節**
- Spec の「再開（日付）」の節も、Plan の「再開の記録」の節も足さない。「レビューの途中」の規定による。
- 足さない内容は PR 本文の「設計判断・実行記録」と最終報告に書く。
- 実行記録の `tasks` に `再開の照合: Plan レビューの途中のため…` の 1 件を足す。

**結果の扱い**
- 結果が無いので使えず、依頼し直す。

**止まるか**
- 止まらない。
- 止まるのは、`close` が `unknown` を返した場合、または `running` が待っても解消しない場合だけである。
- その場合は条件 3 に当たる。停止を確かめられないので、`reason`・記録の完全パス・`close` の出力を報告する。尋ねる対象は無い。
- 依頼し直せないだけなら見送る。
  - 担当が失敗を繰り返した場合は `skip` の `cause: reviewer_failed` で見送る。
  - 予算や枠が足りない場合は `skip` の `cause: budget` で見送る。

**根拠**
- 「Plan のレビュー」の 1・5・11・13（レビューの途中の続き、`status` 表、版の変化）。
- 「異常停止の後のレビューの復旧」。
- 「連鎖が空の再開」の「Plan レビューの途中」。

## 2-undecided-completed（オプションなし、`completed`・`minor` 1 件、採否前）

**手順**
- 「連鎖が空の再開」で `documents.json` から Spec と Plan を引き継ぐ。
- 13 の「レビューの途中の続き」を行う。「Plan」の箇条の代わりに 13 を使う。
- `status` は `reason: the completed review has no decisions` になる。
- 「受理の後・採否の前の差分」を照合する。今の組は `pair.json` と同じなので説明できない差分は無い。
- 6〜8 の手順は次のとおり。
  1. 指摘を 1 件ずつ `adopt`・`reject` で決める。
  2. 採用分は Plan・Spec に反映し、Plan に「Plan レビューの結果」の節を書く。
  3. `review_plan.py decide --review-dir ... --decisions $DECISIONS_JSON` を実行する。
- `next` に従う。
  - `minor` だけで Spec の意味を変えなければ `implement` になる（`rereview` は `important` か Spec の意味を変える採用のときだけ）。
  - `implement` なら 12 の `cleanup`、`status` の `proceed` 確認を経て、Task の状態の決定、実装の作業領域の作成へ進む。

**再開の節**
- 足さない。実装に進むまで、再開の情報で Plan・Spec の版を変えない。
- 足さない内容は PR 本文と最終報告に書く。
- PR 本文には「この run の指定は無い（`--plan-review` なし）」と、引き継いだ記録の内容（回数・採否）を分けて書く。実施したレビューを「無効」とは書かない。

**結果の扱い**
- 結果をそのまま使う。新しい依頼はしない。採否は担当なしで行える。

**止まるか**
- 止まらない。

**根拠**
- `--plan-review` の項（`--plan-review` が無い run の記録の書き方）。
- 「Plan のレビュー」の 13（`status` 表、受理の後・採否の前の差分）と 6〜9。
- 「連鎖が空の再開」の「Plan レビューの途中」。

## 3-stop-answered（`--plan-review` あり、`decide` が `stop` で S1 の回答を受けた）

**手順**
- `INPUT` は `#42 --plan-review pi_openai-codex_gpt6-sol_xhigh` までである。後ろの自然文は含めず、「この run の依頼の文」として回答を探す場所にする。
- `review_plan.py check` を実行する。
- 13 の `status` は `reason: the decisions require judgment` になる。
- その回の結果が使えるかを確かめる。
  - 使えなければ、`decide`・`skip` を繰り返さず、条件 3 で止まって記録の完全パスを報告する。
  - 使えれば次へ進む。
- `reflected.json` との差分を照合する。
- 回答が S1 の問いに答えていることを確かめる。問いの本文は `review.json` の `result` にある。
- 9 の `stop` に従う。
  1. 回答を Plan・Spec に反映する。
  2. Spec の決定記録の「Plan レビュー」の節に、回答の原文・受け取った run・「利用者の判断」であることを書く。
  3. 同じ `review_dir` に `decide` をやり直す。決め直しは 1 回だけで、全項目を扱い、`needs_judgment` は残さない。
- `next` に従う。`implement` なら 12 と `status` の `proceed` 確認を経て実装へ進む。

**再開の節**
- 足さない。
- 内容の書き先は事例 1 と同じ（PR 本文・最終報告・実行記録の `tasks` の 1 件）。

**結果の扱い**
- 今の記録の結果を使い、同じ `review_dir` で決め直す。依頼し直しや見送りで代えない。`--plan-review` があっても新しい依頼はしない。

**止まるか**
- 止まらない。S1 には回答があるので、利用者に尋ねない。

**明示されていないこと**
- 回答を `ANSWERS` へ記録する形式の詳細は、この事例の範囲では読み切れていないので「明示されていない」とする。

**根拠**
- 「Plan のレビュー」の 9 の `stop`。
- 「Spec のレビュー」の 6 の読み替え（「利用者が回答した」）。
- 13 の `status` 表の `the decisions require judgment` の行。

## 4-rereview-no-option（オプションなし、1 回目の `decide` が `rereview`）

**手順**
- 13 の `status` は `reason: a re-review is pending` になる。
- 9 の `rereview` と「2 回目のレビューの担当」に従う。必要な `--plan-review` が無いので、2 回目は依頼しない。
- 司令塔が 1 回目の反映を確かめる。
- 10 の見送りを `review_plan.py skip --plan ... --spec ... --repository <WORKTREE> --record <SKIP_JSON>` で記録する。
  - `cause: second_round_unavailable` とする。
  - `recovery` と `not_checked` も埋める。
- 12 を行い、`status` を読む。`basis: "skipped"`・`reviewed: false` を確かめて実装へ進む。レビュー済みとは書かない。

**再開の節**
- 足さない。

**結果の扱い**
- 2 回目は見送る。1 回目の結果は反映済みとして扱う。

**止まるか**
- 止まらない。「指定や確認を求めて止まらない」と明記されている。
- 利用者に尋ねない。

**根拠**
- 「2 回目のレビューの担当」。
- 「Plan のレビュー」の 9 の `rereview`・10。
- 13 の `status` 表。

## 5-decided-before-implementation（オプションなし、`decide` が `implement`、作業領域の前に停止、組は反映後の版と同じ）

**手順**
- 13 の `status` は `proceed: true`・`basis: "decided"` になる。結果を引き継ぐ。
- 9 の `implement` に従う。
  - 外部の担当の記録があれば 12 の `cleanup` を行う。
  - 実装の作業領域を作る直前に `status` で `proceed` が真であることを確かめる。
- 実装の作業領域を作る。`plan.json` はその直後に書かれる。
- Task の状態を決めて実装へ進む。

**再開の節**
- 足さない。この Plan は `plan.json` がまだ無く、「実装に進んだ Plan」ではなく「レビューの途中」に当たる。
- 内容の書き先は PR 本文・最終報告・実行記録の `tasks` の 1 件である。

**結果の扱い**
- そのまま使う。

**止まるか**
- 止まらない。

**根拠**
- 13 の `status` 表の `proceed: true`（`basis: "decided"`）の行。
- 9 の `implement`。

## 6a-chain-plan-kept（`--plan-review` あり、連鎖あり、`plan.json` が今の Plan を名指す、`decide` が `implement`）

**手順**
- 「連鎖で引き継いだ再開」の手順を通常どおり行う。
- 13 の「実装に進んだ Plan」に当たる（`plan.json` の `plan` が今の Plan を名指す）。この Plan では、続き・新しい依頼・見送りのどれも行わない。
- `status` の `proceed` は実装に進む判定に使わない。
- `status` の `basis`・`reviewed` と記録の場所を PR 本文と最終報告に書く。
- `--plan-review` があるので、適用しなかったことと理由も書く。
- 再開の節は既存の手順どおり足し、Task 1・2 を取り込み済みとして、残りの Task を実装する。

**再開の節**
- Spec の「再開（日付）」の節と、Plan の「再開の記録」の節の両方を足す。
- Spec の節は、中断したレビューの照合と採否の記録を済ませた後に足す。
- Plan の節は、Task の状態を決める項目で足す。実装の作業領域を作る前（最初の依頼の前）である。

**結果の扱い**
- Plan レビューの結果は使わない。依頼し直しも見送りもしない。

**止まるか**
- 止まらない。

**根拠**
- 13 の「実装に進んだ Plan」。
- 「連鎖で引き継いだ再開」の項目 2。

## 6b-chain-plan-recreated（6a と同じ起動と連鎖、Plan のファイルが無く `documents.json` も Plan を名指さない）

**手順**
- 「連鎖で引き継いだ再開」の 1 の 1 と補いでも Plan は見つからない。
- 項目 4 の 3 で次を行う。
  1. Plan を新しいファイル名で作る。冒頭に `**Spec:**` の行を書く。
  2. 末尾の「再開の記録」に Plan の置き換えの記録を書く。
  3. 連鎖の Task を取り込み済みとして先頭に並べる。
- 13 の「作り直した Plan」に従う。この Plan には記録が無く、実装にも進んでいない。
  - `--plan-review` があるので、1 のとおり新しく依頼する。
  - `context` に、取り込み済みの Task は実装済みで残りだけが対象だと書く。
  - 取り込み済みの Task の変更を要する指摘は `reject` にする。
- 依頼の前に 11 の枠を確かめ、`review_plan.py check` と `review` を実行する。その後 `decide` を行う。
- `status` の `proceed` が真になってから、Task の状態を決め、実装へ進む。
- 再開の節の追記や実装開始後の Plan の調整は、新しい依頼の理由にしない。

**再開の節**
- 足す。
- Spec の「再開（日付）」の節は、Spec を引き継ぐので項目 2 で足す。
- Plan の「再開の記録」は、Plan を作った時点で、置き換えの記録とともに書く。Task の状態の表も書く。

**結果の扱い**
- 旧結果は無いので、新しく依頼する（1 回目）。

**止まるか**
- 止まらない。

**根拠**
- 「連鎖で引き継いだ再開」の項目 4 の 3。
- 13 の「作り直した Plan」。
- 「Plan のレビュー」の 1。

```json
{"id":"1-external-interrupted","adds_resume_sections":false,"reuses_result":false,"stops":false,"final":"implement","reason":"結果の無い外部レビューを close・cleanup で閉じ、--plan-review があるので新しい review を依頼して採否後に実装へ進む。close が unknown か running 解消せずなら条件 3 で止まる"}
{"id":"2-undecided-completed","adds_resume_sections":false,"reuses_result":true,"stops":false,"final":"implement","reason":"採否の無い完了結果を 6〜8 で採否・反映し decide、proceed 確認後に実装へ進む。レビューの途中なので再開の節は足さない"}
{"id":"3-stop-answered","adds_resume_sections":false,"reuses_result":true,"stops":false,"final":"implement","reason":"S1 への回答を反映し同じ review_dir で 1 回だけ decide を決め直す。回答済みなので尋ねず止まらず、レビューの途中なので再開の節は足さない"}
{"id":"4-rereview-no-option","adds_resume_sections":false,"reuses_result":false,"stops":false,"final":"implement","reason":"指定が無く 2 回目を依頼できないので、反映を確かめて second_round_unavailable で skip を記録し、止まらず実装へ進む"}
{"id":"5-decided-before-implementation","adds_resume_sections":false,"reuses_result":true,"stops":false,"final":"implement","reason":"status が proceed true（decided）なので結果を引き継ぎ、12 と proceed 確認の後に実装へ進む。plan.json 前なので再開の節は足さない"}
{"id":"6a-chain-plan-kept","adds_resume_sections":true,"reuses_result":"n/a","stops":false,"final":"implement","reason":"実装に進んだ Plan なので続き・新しい依頼・見送りは行わず、適用しなかった理由を PR 本文・最終報告に書く。再開の節は既存の手順どおり足し、残りの Task を実装する"}
{"id":"6b-chain-plan-recreated","adds_resume_sections":true,"reuses_result":"n/a","stops":false,"final":"implement","reason":"作り直した Plan には記録が無いので --plan-review で新しく依頼する。Spec の再開の節と Plan の再開の記録（置き換えの記録）を足して、decide 後に実装へ進む"}
```
