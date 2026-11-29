以下は、手順書（before 版 `SKILL.md`）に書かれていることだけを根拠にした回答です。7 事例とも、起動の入口では次の共通手順を踏みます。

- `resolve_issue.py` に `#42` と、書かれたオプションだけを渡します。`INPUT` に後ろの自然文は含めません（2 章の 2）。
- 実行記録の準備、`base_info.py resolve` と `adopt`、`resume_check.py check`（`inherit`）、`implement_task.py check`、`survey` を順に行います（4 章「実行記録の準備」、2 章の 4）。
- 3 章で `fetch`、`base_info.py check`、`resume_check.py check` の再実行、`bind --verify-only` を行います。
- `selected.chain` が空なら `merge --ff-only` と `bind --start` に進み、空でなければ fast-forward も起点の更新もしません。

そのうえで、連鎖が空の事例（1〜5）は「連鎖が空の再開」、6a・6b は「連鎖で引き継いだ再開」に進みます。

「`status` の値の読み方」は、手順書に定義があるのは `proceed`・`basis`（`decided` / `skipped`）・`pair_matches`・`unchanged_since_record`・`unreviewed_reflection` までです。これらの意味は、「Plan のレビュー」の 9 と 13 から読み取りました。

## 1-external-interrupted

- 手順
  - `--plan-review` があるので `review_plan.py check --plan-review pi_openai-codex_gpt6-sol_xhigh` を通します。
  - 「連鎖が空の再開」の 1 の 1 で、前回の `documents.json` が一致すれば Spec と Plan をそのまま使います。
  - 使う Plan の隣に `<stem>.plan-review/` があるため、「Plan のレビュー」の 13 に従います。
  - `review.json` が無いので `status` は `proceed: false` と読みます（13「結果が無いか停止未確認」）。
  - 外部の担当なので `review_plan.py close` を実行します。結果は「異常停止の後のレビューの復旧」の 1〜3 で分かれます。
    - `closed` かつ `check.state: stopped` なら、`cleanup` したうえで進みます。
    - `running` なら、1 回だけ待って `close` をやり直します。
    - `unknown` なら、待たずに止まります。`reason`・記録の完全パス・`close` の出力を報告します。
  - `closed` になれば、13 の「結果が得られないまま」に当たります。この run には `--plan-review` があり、実装も未着手です（連鎖が空で `plan.json` も無い）。そのため「Plan のレビュー」の 1・5 の条件で、今の組を依頼し直します。
    - `REQUEST_JSON`（6 キー）を書き、`isolate --repository ...` で照合します。
    - `with_keys.py -- ... review_plan.py review --request ... --plan-review <値> --runner-dir <新しい RUNNER_DIR>` を実行します。
    - 依頼の前に 11 の枠（役割の `deadline_seconds` の 2 回分と採否・反映の 30 分）の残りを確かめます。
    - その後は 6〜9 で、採否、反映、`decide` の順に行います。`next: implement` なら 12 の `cleanup` を行い、実装の作業領域の直前に `status` で `proceed` と `unchanged_since_record` が真であることを確かめます。
- 記録
  - Spec の決定記録に「再開（日付）」の節を足します。
  - Plan に「再開の記録」の節を足します。
  - 手順書には、依頼の前後どちらで足すかは明示されていません。13 は「再開の節の追記の前後によらず」と書くだけです。ただし依頼後は結果が戻るまで Plan と Spec を編集できない（「Plan のレビュー」の 4）ので、足すなら依頼の前です。
- 結果の扱い: 依頼中の結果は存在しないので、使いません。依頼し直します。見送りにするのは、11 の枠が尽きたときや、`close` で停止を確かめられたあとに復旧の手段が尽きたときだけです（10）。
- 止まるか: `close` が `unknown` のとき、または `running` が解消しないときは止まります（条件 3）。利用者への質問は無く、報告だけです。ホスト停止の場合にどちらになるかは明示されていません。
- 根拠の節: 「連鎖が空の再開」、「Plan のレビュー」の 1・4・5・11・13、「異常停止の後のレビューの復旧」。

## 2-undecided-completed

- 手順
  - `--plan-review` が無いので `review_plan.py check` は実行しません（2 章の 2）。
  - 使う Plan の隣に記録があるため、13 に従います（1 章の `--plan-review` にも、再開では指定の有無によらず記録の続きを行うとあります）。
  - `status` は `proceed: false` です（完了して採否が無い）。
  - 13 に従い、6〜8 で、各指摘を `adopt` / `reject` / `needs_judgment` に分け、反映し、Plan に「Plan レビューの結果」を書き、`decide` を行います。
  - `minor` 1 件なら `next: implement` です。12 の `cleanup` のあと、作業領域の直前に `status` で `proceed` と `unchanged_since_record` を確かめ、実装へ進みます。
- 記録
  - Spec の「再開（日付）」と Plan の「再開の記録」は足します（「連鎖が空の再開」の 2）。
  - 足す時点と `decide` の前後は、手順書に明示されていません。
  - `decide` の前に Plan や Spec が変わると、依頼後の版の変更として結果が受理されない可能性があります（「Plan のレビュー」の 5、13）。この版の扱いは手順書に未確定で、子 `resume`（#1425）に持ち越すと書かれています。
- 結果の扱い: そのまま使います。新しい依頼も見送りもしません。`--plan-review` が無いので、新しい依頼はそもそも出せません。
- 決定記録・PR 本文には、「この run の指定は無い（`--plan-review` なし）」と、引き継いだ記録の内容（実施回数・採否）を分けて書きます（1 章の `--plan-review`）。
- 止まるか: 止まりません。`needs_judgment` に当たる指摘があれば、そのときだけ尋ねます。`minor` だけなら当たりません。
- 根拠の節: 「Plan のレビュー」の 6〜9・12・13、1 章「`--plan-review`」。

## 3-stop-answered

- 手順
  - `INPUT` は `#42 --plan-review pi_openai-codex_gpt6-sol_xhigh` です。S1 の回答は「この run の依頼の文」です。
  - `--plan-review` があるので `review_plan.py check` を通します。
  - 13 では、`proceed: false`（採否が `stop`）と読みます。「`stop` は決め直し」に従います。
  - 9 の `stop` の手順で、S1 への回答であることを確かめます。
  - Spec の決定記録の「Plan レビュー」の節に、回答の原文（理由を含む）を「利用者の判断」として書きます（7、「Spec のレビュー」の 6 の読み替え）。
  - 必要な反映を Plan と Spec に行います。
  - 同じ `review_dir` で `decide` をやり直します。決め直しは 1 回だけで、全項目を扱い、`needs_judgment` は残しません。
  - `next` が `implement` なら 12 の `cleanup` のあと `status` を確かめて実装へ進みます。`rereview` なら 2 回目の依頼です。`--plan-review` はあるので、割り当てが同じなら依頼できます。
  - 新しいレビューで代えることはしません（9）。
- 実装の担当: 今回の引数に `--implement` が無く、スラッシュコマンドでの再開は引数だけで決まります（1 章）。そのため `implement_task.py check` は付けずに実行され、雛形の既定の `self` になります。前回の `--implement pi_...` は引き継がれません。ただし、Plan に記録した実行方式との整合の扱いは、手順書に明示されていません。
- 記録
  - Spec の「再開（日付）」と Plan の「再開の記録」は足します。
  - 回答の反映との前後関係は明示されていません。
  - 回答は決定記録に書くので、止まる run ではないため `ANSWERS` は書きません。
- 結果の扱い: 依頼済みの結果と採否を使い、決め直します。依頼し直しも見送りもしません。
- 止まるか: 止まりません。回答が S1 に答えていれば進みます。答えが S1 の問いに答えていなければ、止まって S1 を尋ね直します。
- 根拠の節: 「Plan のレビュー」の 5・6・7・9・13、「Spec のレビュー」の 6（読み替え）、「連鎖が空の再開」。

## 4-rereview-no-option

- 手順
  - `--plan-review` が無いので `review_plan.py check` は実行しません。
  - 13 で記録を読みます（`rereview` 待ちなので `proceed: false`）。
  - 「2 回目のレビューの担当」により、指定が無い場合、司令塔は 1 回目の反映を確かめます。
  - その後、10 で `skip` を行い、`cause: second_round_unavailable` として 2 回目を見送ります。
    - `skip --plan --spec --repository <WORKTREE> --record <SKIP_JSON>` を実行します。
    - 先に、Plan の「Plan レビューの結果」へ見送りの理由を書きます。
    - `skip` は担当の停止と作業 worktree の監査を確かめ、許可されたときだけ `state: skipped` を返します。
  - 12 の `cleanup` と 9 の `status` の照合を経て、実装へ進みます。
  - 指定や確認を求めて止まりません（2 回目のレビューの担当）。
- 記録
  - Spec の「再開（日付）」と Plan の「再開の記録」は足します。
  - 足す時点は明示されていません。
  - 決定記録と PR 本文には、「この run の指定は無い（`--plan-review` なし）」と、引き継いだ記録の内容（1 回目の実施・採否・2 回目の見送り）を分けて書きます。
- 結果の扱い: 1 回目の結果と採否は使います。2 回目の依頼はしません。見送ります。
- 止まるか: 止まりません。`skip` が拒否されたとき（停止未確認、監査の失敗）は、`next_operations` に従います。解消できなければ条件 3 で止まります。
- 根拠の節: 「2 回目のレビューの担当」、「Plan のレビュー」の 9・10・12・13。

## 5-decided-before-implementation

- 手順
  - 13 の `proceed: true`、`basis: "decided"` に当たります。その結果を引き継いで進みます。
  - 記録は今の Plan と Spec の版と同じなので、`pair_matches` と `unchanged_since_record` は真です。
  - 12 の `cleanup` を行います。
  - 4 章の 6 のとおり実行方式を確かめます。
  - 作業領域を作る直前に `status` を確かめ、`proceed` と `unchanged_since_record` が真なら実装へ進みます。
  - `--plan-review` が無いので、新しい依頼も 2 回目も出しません。
- 記録
  - Spec の「再開（日付）」と Plan の「再開の記録」は足します。足す時点は、「連鎖が空の再開」の 2 の流れに沿い、実装の作業領域より前です。
  - 再開の節の追記だけの差分は、版の食い違いとしません（13、9 の `implement`）。
  - 決定記録と PR 本文には、1 章の `--plan-review` の書き方に従って書きます。
- 結果の扱い: そのまま使います。
- 止まるか: 止まりません。
- 根拠の節: 「Plan のレビュー」の 9・12・13、「連鎖が空の再開」、1 章「`--plan-review`」。

## 6a-chain-plan-kept

- 手順
  - 3 章で連鎖が空でないため、fast-forward も起点の更新もしません。
  - `plan.json` が今の Plan を名指す（`worktree` が一致）ので、Spec と Plan をそのまま使います。台帳は前回の `progress.md` です。
  - 設計・Spec レビューの記録は無いので、`builder check` もやり直しません。
  - 使う Plan の隣に記録があるので、13 の `proceed: true`、`basis: "decided"` で引き継ぎます。
  - `--plan-review` があっても、新しい依頼は出しません。この Plan は `decided` で、Task の実装も始まっているためです（「Plan のレビュー」の 1）。
  - `review_plan.py check` は通します。
  - 4 章の「連鎖で引き継いだ再開」の 2 で、Task の状態（取り込み済みは Task 1・2）を決めます。台帳に `complete` が無ければ、レビューから続けます。
  - 新しい実装セッションを作り、その `progress.md` の 1 行目で同じ Plan を名指します。
  - 作業領域の直前に `status` を確かめます。
  - 残りの Task を、4 章の 6 以降の手順で実装します。
- 記録
  - Spec の末尾に「再開（日付）」の節を足します。
  - Plan の末尾に「再開の記録」の節（予算と Task の状態の表）を足します。
  - 足す時点は、中断したレビューの照合と採否の記録のあと、最初の Task の依頼の前です。
- 結果の扱い: そのまま使います。依頼し直しも見送りもしません。
- 止まるか: 止まりません。
- 根拠の節: 「連鎖で引き継いだ再開」の項目 1 の 1・項目 2、「Plan のレビュー」の 1・13。

## 6b-chain-plan-recreated

- 手順
  - `plan.json` が名指す Plan のファイルが無く、`documents.json` も Plan を名指さないので、Plan は見つからなかったものとして項目 4 に進みます。
  - 作り直す前の照合として、使わない記録が名指す Spec の隣のレビューの記録（`<stem>.design-review/`・`<stem>.spec-review/`）を見ます。
  - 新しい Plan を writing-plans で作ります。冒頭の `**Spec:**` の行で使う Spec を名指し、`selected.chain` の Task を取り込み済みとして先頭に並べます。
  - 末尾の「再開の記録」に、置き換えの行（`置き換え: <前のパス> → <新しいパス>`）を書きます。
  - 新しい Plan を保存したら、`DOCUMENTS` を書き直します。
  - Task の状態を決め、新しい実装セッションを作ります。
  - 前の Plan の隣にある記録は、使う Plan の隣の記録ではないので、13 の対象になりません。
  - 新しい Plan に Plan レビューをかけるかは、明示されていません。
    - 「Plan のレビュー」の 1 は、「その Plan の Task の実装をまだ始めていない」ときだけ新しい依頼を出せるとします。
    - 連鎖で Task 1・2 を取り込み済みなので、通常は対象外と読めます。
    - その場合は、適用しなかった事実と理由を PR 本文と最終報告に書いて進みます。
    - ただし、作り直した新しい Plan が「その Plan」に当たるかは書かれていません。
- 記録
  - Spec の「再開（日付）」の節を足します（Spec が見つかった場合）。
  - 新しい Plan には「再開の記録」の節を足します。
  - 足す時点は、Plan を作った時点です。
- 結果の扱い: 前の Plan の結果は使いません。新しい組へのレビュー済みとも書きません。
- 止まるか: 止まりません。
- 根拠の節: 「連鎖で引き継いだ再開」の項目 4・「置き換えの記録」、「Plan のレビュー」の 1・13。

## JSON

```json
{"id":"1-external-interrupted","adds_resume_sections":true,"reuses_result":"n/a","stops":false,"final":"implement","reason":"結果が無いので close で停止を確かめ cleanup のうえ、未着手の今の組を依頼し直す。close が unknown なら止まる"}
{"id":"2-undecided-completed","adds_resume_sections":"unclear","reuses_result":true,"stops":false,"final":"implement","reason":"指定が無くても記録の続きとして minor を採否・decide し、そのまま実装へ進む。再開の節を足す時点と版の扱いは未確定"}
{"id":"3-stop-answered","adds_resume_sections":true,"reuses_result":true,"stops":false,"final":"implement","reason":"S1 の回答を決定記録に書き、同じ review_dir で 1 回だけ決め直して進む。rereview になれば 2 回目を依頼する"}
{"id":"4-rereview-no-option","adds_resume_sections":true,"reuses_result":true,"stops":false,"final":"implement","reason":"指定が無いので 1 回目の反映を確かめ、10 で 2 回目を second_round_unavailable として見送って進む"}
{"id":"5-decided-before-implementation","adds_resume_sections":true,"reuses_result":true,"stops":false,"final":"implement","reason":"decided の記録を引き継ぎ、再開の節の追記だけの差分は食い違いとせず、status を確かめて実装へ進む"}
{"id":"6a-chain-plan-kept","adds_resume_sections":true,"reuses_result":true,"stops":false,"final":"implement","reason":"decided かつ Task 実装済みなので新規依頼せず記録を引き継ぎ、残りの Task を実装する"}
{"id":"6b-chain-plan-recreated","adds_resume_sections":true,"reuses_result":false,"stops":false,"final":"implement","reason":"Plan を作り直し置き換えの記録を書く。前の Plan の結果は使わず、新しい依頼は Task 取り込み済みで通常対象外と読めるが明示されていない"}
```
