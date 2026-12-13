# Plan のレビュー（issue-to-pr の 4 章の詳細）

`issue-to-pr` の `SKILL.md` の 4 章「Plan のレビュー」の詳細である。読む条件は `SKILL.md` のその節の案内に従う。節名と手順の番号は、`SKILL.md` に書いていたときと同じである。

- `$SKILL_DIR` はスキルのルート（この `references/` の親）を指す。`$PARENT`・`LEDGER` など、この文書で定義していない変数は `SKILL.md` で決めた値を使う。
- 節名だけで指す「設計のレビュー」（その 3 の「担当の失敗からの継続」と拒否の表を含む）は `design-review.md`、「Spec のレビュー」は `spec-review.md`、「異常停止の後のレビューの復旧」（その中の「閉じた後の依頼」を含む）と「2 回目のレビューの担当」は `review-recovery.md` にある（どれもこのファイルと同じディレクトリ）。
- 「最終停止の条件」「条件 N」の番号と (a)〜(g) の分類は、`.agents/recoverable-failures.md` のものである。

## Plan のレビュー

1. **依頼する条件:** 使う Plan・Spec の絶対パスを `PLAN`・`SPEC` とする。引き継いだ記録の扱いは 13 に従う。新しい依頼を出すのは、この run に `--plan-review` があり、今の組に有効な採否（`status` が `proceed: true` かつ `basis: "decided"`）が無く、その Plan が 13 の「実装に進んだ Plan」でないときだけ。今回作った Plan と、見送りだけの記録を含む未レビューの Plan が対象になる。指定があっても対象外なら依頼せず、適用しなかった事実と理由を PR 本文と最終報告に書いて進む。
2. **作業場所:** 親の main worktree で `agent_tmp.py mkdir issue-<N>-plan-review` のセッションディレクトリ（`SESSION`）を作り、依頼・結果・採否の JSON をそこに書く。外部の担当にはレビューごとに `SESSION` の下の存在しないパスを `RUNNER_DIR` にする。helper が Plan の隣の `<Plan の stem>.plan-review/` に書いた記録は消さない。
3. **依頼の JSON（`REQUEST_JSON`）:** `plan_path`（Plan の絶対パス）、`spec_path`（Spec の絶対パス）、`repository`、`revision`、`issue`、`context` の 6 キーだけを持つ object を書く。`revision` は最初の採用した SHA。依頼前の `isolate --repository <作業 worktree> --adopted <依頼の revision> --branch <branch> --git-root "$TARGET_ROOT"` による照合は「Spec のレビュー」の 3 と同じで、出力の `worktree` の絶対パスを `repository` にする。`issue`・`context` は同節の 2 と同じ。Plan と Spec の本文は helper が写し（`pair.json`）を保存し依頼文に入れるので、`context` には書かない。
4. **依頼:** `SKILL.md` の 2 章の 2 の `check` と同じ `--plan-review` の値を渡す。再レビューで利用者が担当を変えた場合だけ「2 回目のレビューの担当」のとおり `--assignment-change-reason` を付ける。外部の担当には `--runner-dir` を付け、`monitoring-long-tasks` で監視し、同期で終わるまで待つ（期限は役割の `deadline_seconds`）。`self` はこのセッションが担当し、`--runner-dir` を付けない。依頼を出してから外部の結果が戻るまで（`self` は `submit` が `completed` を返すまで）、Plan・Spec・コードは編集しない。依頼し直しや形式の再試行でも同じ。

   ```bash
   uv run --project "$PARENT/tools/devenv" --locked python "$PARENT/tools/agent_runner/with_keys.py" -- \
     python "$SKILL_DIR/scripts/review_plan.py" review \
     --request "$REQUEST_JSON" --plan-review <plan_review の値> [--runner-dir "$RUNNER_DIR"]
   ```

5. **結果の扱い:** 出力に `review_dir` があれば `REVIEW_DIR` とする。`completed` は 6 へ進む。`self` は `prompt_path` の依頼文をこのセッションが読み、レビューして、依頼文の形の JSON（`RESULT_JSON`）を書いて提出する。`review` が `self` を返しただけではレビュー済みではない。

   ```bash
   uv run --project "$PARENT/tools/devenv" --locked python "$SKILL_DIR/scripts/review_plan.py" submit \
     --review-dir "$REVIEW_DIR" --result "$RESULT_JSON"
   ```

   `failed` と終了コード 2 の拒否は、「設計のレビュー」の 3 の表・「担当の失敗からの継続」と「Spec のレビュー」の 3 の表を使う。`--design-review`・`--spec-review` は `--plan-review`、`review_design.py`・`review_spec.py` は `review_plan.py`、`signature` の対象は `plan-review` に読み替える。照合・依頼・結果・後片付けはこの節の 3・4・5・12 を参照し、次の操作は出力の `failure.next_operations`・`rejection.next_operations` で条件を確かめる。文書の版の照合は Plan と Spec の両方に行う（`spec_sha256` は組の識別子）。どちらかが依頼後に変わった結果は受け付けない。設計・Spec レビューに固有の門（`design_after_spec`・`design_gate`）や `repair` の分岐は読み替えない。`retry`・`rerequest` を使えるときは `review` と同じく `with_keys.py` を付け、新しい `RUNNER_DIR` を使う。期限切れで依頼し直せるときは同じ担当に 1 回だけとする。依頼前に 11 の枠を確かめ、結果が無い・停止未確認の記録は「異常停止の後のレビューの復旧」に従う。着手前の利用者の指定の拒否は `SKILL.md` の 2 章に従う。

   読み替えた手順に「止まる」とあっても、条件番号だけで決めず、実際の原因を次のように扱う。どの手順から見送るときも、停止すべき理由が残るならそちらを優先する。

   - **利用者の判断・指示・上限で止まる:** `decide` が `stop` を返したら 9 に従い、利用者に留保された判断が未回答のときだけ尋ねて止まる（条件 2）。利用者の明示の中止・禁止に反して続けない（条件 4）。中断した主体を照合し、利用者の中止でないと確かめられなければ、見送りで実装へ進まない。実際の run の予算・期限や利用者の明示の上限に達したときも止まる（条件 1）。11 の Plan レビューの枠を使い切ったか、次の依頼 1 回分の時間が残っていないだけなら 10 で見送る。
   - **安全を確かめられず止まる:** `close` が `running` のまま、`unknown`、または拒否となり停止を確かめられない、依頼後の Plan・Spec の変更元を確認できない、記録（`invalid_record`・`rerequest_history` など）や資源の帰属が確かめられない、`checkout_audit`・`outside_changes` や秘密情報の問題を解消できない場合は、条件 3 に従う。`resubmit_unsafe` や案内された操作の条件を満たせない場合も、残った原因を調べ、停止・所有・監査・秘密情報の安全を確かめられないまま進まない。
   - **担当・依頼の問題は見送る:** 同じ担当で復旧を試しても結果が得られず、新しい補足を用意できない、`format_exhausted`・`resubmit_limit` などで使える手段を使い切った、`retry`・`rerequest` が拒否されてほかの手段がない、依頼の値や担当の設定・割り当ての問題で指定どおりに依頼できないなど、Plan レビューを続ける正規の経路が無ければ 10 で見送る（条件 1・4・5）。担当の認証・承認待ち（`awaiting_authentication`・`awaiting_approval`、条件 2）も、権限を迂回せず見送る。外部の担当を `self` や別の担当で代えない。指定が無いか割り当てが合わず 2 回目を依頼できないときは「2 回目のレビューの担当」に従う。
   - **復旧回数を台帳で確かめられなければ見送る:** 「担当の失敗からの継続」の 3 で、台帳が無い、または `mark` や `show` を実行できないために補足付きの再依頼の上限を確かめられなければ、`review_continue` は使わず 10 で `cause: reviewer_failed` として見送る。「閉じた後の依頼」も、上限に達した場合、上限内だと照合できない場合、台帳に記録できない場合は、停止を確認したうえで依頼し直さず見送る。
   - **結果だけを復旧できなければ見送る:** `recorded: false` で元の所見を取り戻せない、`review.json` が読めないなど、停止・所有・監査などの安全は確かめられるが結果を復旧できないときは、残った記録を保全して 10 に従う。完了した結果の採否が未記録・破損なら見送らず、`decide` で採否を記録する。
6. **採否:** `review.json` の `result.findings` の指摘を 1 件ずつ Issue の目的・明示の制約・既存の根拠に照らし、司令塔が `adopt`・`reject`・`needs_judgment` を決める。`needs_judgment` は利用者に留保された判断だけに使う。採用分は反映先を `reflected_in` に書く。`changes_spec_meaning` は Spec の意味を変える修正を採用したときだけ真にする。
7. **Plan の指摘で変わった Spec の再確認（実装前）:** この回で採用した指摘をまとめて同じ Spec と Plan に反映する。Spec を直した場合は、その理由と指摘 ID を Spec の決定記録に残し、次の順で先行工程を確かめる。Plan だけの修正なら 8 へ進む。利用者に留保された判断が未回答なら、先に 8・9 の `decide` で `stop` を記録し、回答を受けてから準備する。

   - **影響を判断する。** 設計の前提・安全性・互換性・別案の選択を変える修正は `design`、受け入れ条件・仕様の整合性・実装可能性を変える修正は `spec` に影響する。両方に影響する場合もある。表記だけなら元の判断を使える理由を書く。8 の全件の採否を `DECISIONS_JSON` に、工程ごとの判断を `IMPACT_JSON` に書く。例えば受け入れ条件だけを変えた場合は `{"design":{"affected":false,"reason":"同じ加算演算子で満たせる"},"spec":{"affected":true,"reason":"負の和も受け入れる条件を追加した"}}`。この回の `REVIEW_DIR` で次を実行する。

     ```bash
     uv run --project "$PARENT/tools/devenv" --locked python "$SKILL_DIR/scripts/review_plan.py" prepare-reconfirm \
       --review-dir "$REVIEW_DIR" --decisions "$DECISIONS_JSON" --impact "$IMPACT_JSON"
     ```

   - **設計、次に Spec または builder の順で確かめる。** `REVIEW_DIR/reconfirm.json` に元の工程・採否・割り当てと反映直後の版がある。9 の `status` の `reconfirmation` で、その回の完了済み工程と次の工程の入力 SHA-256 を読む。元から無効だった設計、影響がなく元の結果を使える工程はそのまま次へ進む。設計の採否で Spec をさらに直した場合は、後段への影響をその出力版で判断し直す。準備時に影響なしとした後段の結果を引き続き使えるなら、その理由をその版に `reused` で記録する。再確認中は Plan を編集しない。担当は依頼文中の Issue・最新版の Spec 全文と差分を読み、変更によって判断が変わる点を確かめる。
   - **元がレビューの工程。** この run の該当オプションと元の `agents`・`fallback` が一致する場合に依頼する。設計は `review_design.py reconfirm --plan-review-dir "$REVIEW_DIR" --design-review <指定値>`、Spec は `review_spec.py reconfirm --plan-review-dir "$REVIEW_DIR" --spec-review <指定値>`。外部は 4 と同じ `with_keys.py` と新しい `--runner-dir` を使い、`self` は返された依頼文でレビューする。依頼文には元の指摘と実効の採否、今回の採用指摘と差分が入る。各工程の通常の手順で、返された**試行の** `review_dir` を対象に提出・採否・反映・`decide`・後片付けを行う。設計の `continue`、Spec の `plan` でその工程を終え、ここへ戻る。同じ Plan 回の同じ工程で採否後に再依頼しない。
   - **元が builder の工程。** `SKILL.md` の 4 章の 4 の builder check で更新後の Spec を確認し、問いと答え、反映先を記録する。反映前に控えた工程の入力 SHA-256 で下の `builder` を記録する。再開時に元のレビューの指定を省いただけなら、builder に切り替えない。
   - **失敗・中断・見送り。** 試行がある場合は、元の工程の `explain`、`close`、`submit`、採否・決め直し、案内された `retry`・`rerequest`、Spec の `repair` 等を、その試行で通常の上限内で行う。外部の再依頼には新しい runner のディレクトリを使う。`rerequest` の `--request` は試行の `request.json` の `request`。版が変わった場合は自分の編集と照合し、失敗が観測した版を確かめる。通常の新規依頼が復旧手段なら、その工程の `reconfirm` を使う。5 の停止条件（停止・変更元・監査を確かめられない場合、利用者に留保された判断、実際の予算・期限、利用者の中止）を優先する。停止を確認しても元の指定が無い、割り当てが違う、元の採否が無い、または復旧手段を使い切った場合は、その工程だけを `unavailable`、11 の工程の枠不足は `budget` として記録する。理由には未確認の内容と試した復旧・結果を書く。新しい担当を選んだり指定を求めたりせず、残る工程へ進む。
   - **工程の結果を手動で記録する場合**は `review_plan.py record-reconfirm --review-dir "$REVIEW_DIR" --stage "$STAGE" --record "$RECORD_JSON"` を使う。`STAGE` は `design` または `spec`。JSON は `{"outcome":"unavailable","input_spec_sha256":"<status にあるその工程の入力 SHA-256>","reason":"<理由>"}` の形で、`outcome` は上記の `builder`・`reused`・`unavailable`・`budget` のいずれか。工程ごとに `status` を読み直す。
   - **最後に**、再確認で加わった変更を最終 Spec に合わせて Plan に反映する。8 の結果節に工程別の影響・理由、元の担当と実担当、再確認・再利用・見送りの結果と記録の場所を残し、同じ採用指摘・反映先で Plan の `decide` を行う。9 の `rereview` はこの最終版の組で行い、2 回目の採用で Spec が変わった場合も、その回で 7 から行う。
8. **反映と記録:** 採用分を Plan と必要に応じて Spec に反映してから、Plan に「Plan レビューの結果」の節を書く。有効であることと指定値、担当（`self` か外部か。外部なら出力の `actual_agent`・`identity` で観測した agent・モデル）、回数、各指摘の採否・理由・反映先、記録の場所を残す。採用分があれば、その回の担当は反映後の修正を見ておらず司令塔が確かめたことを書く。見送った場合は 10 の理由も残す。Plan・Spec への追記をすべて済ませ、次の形の JSON（`DECISIONS_JSON`）を渡して `decide` を行う。指摘が 0 件でも `{"decisions": []}` を渡す。`decide` の後は実装の作業領域を作るまで Plan も Spec も変えない（2 回目の依頼や決め直しに伴う反映は、その回の `decide` の前に済ませる）。

   ```text
   {"decisions": [{"id": ..., "decision": ..., "changes_spec_meaning": true | false, "reason": ..., "reflected_in": ... | null}]}
   ```

   13 の「受理の後・採否の前の差分」で説明できない差分があるときだけ、同じ object に `"unexplained_changes": "<1 行>"` を足す（決め直しでは、停止時の採否の値が引き継がれる）。

   ```bash
   uv run --project "$PARENT/tools/devenv" --locked python "$SKILL_DIR/scripts/review_plan.py" decide \
     --review-dir "$REVIEW_DIR" --decisions "$DECISIONS_JSON"
   ```

9. **`decide` の結果:** `next` に従う。終了コード 2 の拒否は原因を確かめ、採否の漏れなどは直して出し直す。
   - **`implement`:** 12 の後片付けを行い、実装の作業領域を作る直前に下の `status` で `proceed` が真であることを確かめる（記録した版との照合は `proceed` に含まれる）。見送りや引き継いだ記録を根拠に進む場合も同じ。ただし、13 の「実装に進んだ Plan」の再開では `proceed` を使わない。`status` の終了コードが 0 でも `proceed` は偽になり得る。偽なら `reason` と記録を照合し、13 の状態に応じた手順に戻る。未解決のまま実装に進まない。`unreviewed_reflection` が真なら、最終の修正を担当が見ていないことと、司令塔の確認を分けて PR 本文に書く。
   - **`rereview`:** 1 回目で `important` の指摘か Spec の意味を変える修正を採用した。11 の残りを確かめ、「2 回目のレビューの担当」に従って 4 から 2 回目を依頼する。この run に `--plan-review` が無いか、指定と設定の範囲では割り当てが合わず依頼できないときは、1 回目の反映を司令塔が確かめてから 10 で 2 回目を見送る。
   - **`stop`:** `reasons` が指す指摘を 6 の範囲で見直す。「Spec のレビュー」の 6 を Plan レビューに読み替え、判断と必要な変更を 7・8 のとおり反映し、同じ `review_dir` で `decide` をやり直す。決め直しは 1 回だけで、全項目を扱い `needs_judgment` を残さない。利用者に留保された判断が未回答のときだけ尋ねて止まり、見送りや新しいレビューで代えない。

   ```bash
   uv run --project "$PARENT/tools/devenv" --locked python "$SKILL_DIR/scripts/review_plan.py" status \
     --plan "$PLAN" --spec "$SPEC"
   ```

10. **見送り:** 5 のとおり担当の結果を得られず復旧を続けられない（`reviewer_failed`）、2 回目を依頼できない（`second_round_unavailable`）、読めない `review.json` が残る（保全した上で `record_unreadable`）、今の組を覆う記録が無く、この run に指定が無いか依頼できない（`pair_changed`。13 の「版の変化」）、Plan レビューの枠を使い切ったか次の依頼 1 回分の時間が残っていない（`budget`）ときは、`skip` で見送りを記録する。`--repository` に渡す `WORKTREE` は依頼と同じ作業 worktree の root（依頼前なら 3 で照合した root）。`SKIP_JSON` は `SESSION` に書き、`cause`、`reason`（見送る理由）、`recovery`（試した手段と結果を `{ "means": ..., "result": ... }` で並べた配列）、`not_checked`（行っていない確認の配列）を入れる。安全に追記できる状態なら、Plan の「Plan レビューの結果」に見送る理由を書いてから `skip` を行う。

    ```bash
    uv run --project "$PARENT/tools/devenv" --locked python "$SKILL_DIR/scripts/review_plan.py" skip \
      --plan "$PLAN" --spec "$SPEC" --repository "$WORKTREE" --record "$SKIP_JSON"
    ```

    `skip` は担当の停止と作業 worktree の監査を確かめ、許可されたときだけ `state: skipped` と記録の `path` を返す。拒否なら `rejection.next_operations` に従い、`close`・`submit`・`decide`・決め直し・監査の復旧を先に行う。採否が未記録なら `decide`、採否のファイルが壊れている場合も `decide` で記録し直す（壊れたファイルは helper が退避する）。停止未確認の担当を残したまま見送らない。`checkout_audit`・`safety` は所有を確認してこの run の資源だけを片付け、停止・所有・監査を確かめられなければ最終停止の条件 3 に従う。見送りで迂回しない。見送りを記録できたら 12 と 9 の `status` の照合を経て実装へ進む（`basis: "skipped"`、`reviewed: false`。レビュー済みと書かない）。

    見送ったことと理由は、Plan の節と PR 本文（`SKILL.md` の 5 章の「設計判断・実行記録」）のほか、最終報告（止まるときは停止の報告）と実行記録にも書く。報告には、見送った回、`cause`、理由、`skip` が返した記録の `path` の完全パスを書く。実行記録の `tasks` には `Plan レビューの見送り: <cause>（<理由の要点>）` の 1 件を足し、`minutes` は見送りの判断と記録にかかった実測時間にする。13 で前回までの見送りを引き継いで実装へ進んだ run は、引き継いだ見送りの記録の場所と理由を報告に書き、`tasks` には足さない（見送りはこの run の作業ではない）。
11. **予算と枠:** `--plan-review` がある run では、役割の `deadline_seconds` の 2 回分と採否・反映の 30 分（雛形の 2700 秒なら計 120 分）を Plan レビューの枠として、`BUDGET_MINUTES` の根拠と Plan の「実行予算」に含める。13 の「レビューの途中」では、予算の追記で Plan を変えずに同項目の書き先に記録する。初回・2 回目・復旧の依頼し直しはすべて同じ枠で数え、依頼し直すために枠を足さない。次の依頼を出す前に、レビューを始めてからの経過時間を枠から引いた残りと、run の予算の残りを確かめる。どちらかが役割の期限に満たなければ依頼せず 10 で見送り、実装の予算を使い切らない。

    初回の Plan の指摘に備え、元の有効な先行レビューごとに担当期限 1 回分と採否・反映 15 分を別途予約する。`BUDGET_MINUTES` の根拠と Plan の「実行予算」の両方にこの内訳を書く。2 回目の Plan の採用でも再確認が要るときは予算を増やさず、未使用の残りから工程ごとに期限と採否・反映 15 分を確保する。足りない工程だけを 7 の `budget` で見送る。
12. **後片付け:** 外部の担当のレビューごとに（`retry`・`rerequest`・`close` で処理した記録も含む）、停止を確かめたものに `review_plan.py cleanup --review-dir <review_dir>` を実行する。残したもの（`retained`）は完全パスを報告し、強制削除しない。実装へ進むときは `SESSION` に書いた JSON を消し、空の `SESSION` を `rmdir` する。中身が残れば消さず、完全パスを報告する。止まる場合は `SESSION` を残して報告する。
13. **再開の run での続き:** 前回までの run の Plan を使う run は、その Plan の隣の `<Plan の stem>.plan-review/` の記録をここで扱う。この run に `--plan-review` が無くても行う。採否・決め直し・停止の確認・見送りは担当なしで行える。新しい依頼だけが指定を要する。
    - **対象の run:** 一般 Issue の `inherit` の再開（`SKILL.md` の 4 章「連鎖で引き継いだ再開」「連鎖が空の再開」）と、既存の Plan を再利用するボードの子（`SKILL.md` の 2 章の 5、`planning-parallel-issues` の `session-workflow.md` の 6）。文書の探索は足さず、既存の手順で使うと決めた Plan の隣の記録を読む。ボードの子は `SKILL.md` の 4 章の 6 の「引き継いだ Plan レビューの記録があれば」の手順からここに入る。
    - **実装に進んだ Plan:** `$PARENT/tmp/agents/issue-<N>-implement.*/plan.json` のうち、`repository`・`issue` がこの Issue で、`plan` がその Plan を名指すものがある Plan。パスは `SKILL.md` の 4 章「連鎖で引き継いだ再開」の「パスの比べ方」で比べ、置き換えの記録は当てはめない。`plan.json` は 9 の確認を通り、実装の作業領域を作った直後に書く。
      この Plan では、続きも新しい依頼も見送りも行わない。再開の節や実装を始めてからの Plan の調整で `proceed` が偽になり得るので、実装に進む判定には使わない。`status` の `basis`・`reviewed` と記録の場所を PR 本文と最終報告に書く。`--plan-review` があれば、適用しなかったことと理由も書く。再開の節は既存の手順どおり足す。
    - **レビューの途中:** 使う Plan の隣の `<Plan の stem>.plan-review/` に `review-<k>/` か `skip-<n>.json` があり、その Plan が実装に進んだ Plan でない間（作り直した Plan を含む）。依頼時や採否・見送りの時点の組を照合するため、Spec の「再開（<日付>）」の節と Plan の「再開の記録」の節を足さない。再開の節を足した版に、その前の版のレビュー結果を使わない。
      - 足さない節の内容（`SKILL.md` の 4 章の 2 の引き継ぎの項目、この run のオプションと担当、使った Spec・Plan と根拠、予算、Task の状態、`SKILL.md` の 1 章「会話の中の自然文による再開」の「記録」の「オプションの引き継ぎ」）は、PR 本文の「設計判断・実行記録」と最終報告に書く。PR 本文のオプションの引き継ぎは `SKILL.md` の 1 章「会話の中の自然文による再開」の「記録」の公開の範囲に限る。一般 Issue の再開では実行記録の `tasks` に `再開の照合: Plan レビューの途中のため Spec・Plan に再開の節を足さない（Plan <絶対パス>、状態 <status の basis・reason>）` の 1 件を足す。`minutes` は照合にかかった実測時間。ボードの子が既存の Plan を再利用するときは、もともと再開の節を足さないので、この `tasks` の追記は要らない。
      - レビューの途中で Spec を作り直したときだけ、次の再開で新しい Spec にたどれるよう、既存の手順どおり Plan の「再開の記録」の節に Spec の置き換えの記録を書く。組が変わるので「版の変化」として扱う。ただし、完了して採否の無い記録があれば、新しい依頼の前に下の「レビューの途中の続き」の `the completed review has no decisions` の行で旧結果の採否を記録し、返った `next` に従う。
    - **レビューの途中の続き:** `SKILL.md` の 4 章の再開の 2 節（「連鎖で引き継いだ再開」「連鎖が空の再開」）の項目 2 の「Plan レビューの途中」の箇条に従い、Plan を扱う位置で 9 の `status` を読む。ボードの子は `SKILL.md` の 4 章の 6 で読む。既存の記録を照合する前や、照合を終えてから実装の作業領域を作るまで、再開の情報や実行方式の追記で Plan・Spec の版を変えない。選んだ実行方式と理由は、PR 本文の「設計判断・実行記録」と最終報告に書く。

      停止未確認の記録には、表の分岐に進む前に「異常停止の後のレビューの復旧」を行う。外部の担当は `close` で停止を確かめ、12 の `cleanup` を行う。結果の無い `self` は `submit` する。停止が確認できなければ、新しい依頼・後片付け・`decide`・見送りに進まない。復旧後は `status` を読み直す。利用者に留保された判断が未回答の `stop` も、版の変化より先に扱う。

      | `status` | 次の操作 |
      | --- | --- |
      | `proceed: true`（`basis: "decided"`） | 結果を引き継ぐ。9 の `implement` の確認を経て実装へ進む。 |
      | `proceed: true`（`basis: "skipped"`） | 前回までの見送りは未レビューとして扱う。この run に `--plan-review` があり、実装に進んだ Plan でなければ、1 で今の組を依頼する。指定が無ければ見送りを引き継いで実装へ進む。この run で見送ったときは 10 のとおり 9 の確認へ進む。 |
      | `reason`: `the review has no result` または `the review has no accepted result` | 停止未確認なら上の復旧を先に行う。`explain` の `recovery` が `rerequestable` なら「版の変化」に従う。結果が得られなければ、`--plan-review` があるときは 1・5 に従って依頼し直し、無ければ 10 で `reviewer_failed` を記録する。 |
      | `reconfirmation` がある | 完了済みの工程は引き継ぐ。`review_dir` と `next_operations` があれば、その試行で指定された操作を行う。`outcome: pending` で `attempts` があれば、末尾の試行を該当工程の `explain --review-dir <試行>` に渡し、`recovery` と `failure.next_operations` に従って 7 で復旧する。`attempts` が空なら 7 でその工程を始める。残りを終えたら 8 の採否へ進む。 |
      | `reason`: `the completed review has no decisions` | 「受理の後・採否の前の差分」を照合してから 6〜8 で採否・反映・`decide` を行う。 |
      | `reason`: `the decisions require judgment` | その回の結果が無いか採否に使えない（`review.json` が無い、または決め直しの `decide` が `decisions need a completed review`・`the result does not match the review request` で拒否する。拒否は何も記録しない）なら、それ以上 `decide`・`skip` を繰り返さず条件 3 で止まり、記録の完全パスを報告する。結果が使えれば「受理の後・採否の前の差分」を照合してから、9 の `stop` で決め直す。利用者に留保された判断が未回答のときだけ尋ねる。 |
      | `reason`: `a re-review is pending` | 9 の `rereview` に従う。指定が無いか割り当てが合わなければ、司令塔が反映を確かめて 10 で `second_round_unavailable` を記録する。 |
      | `reason`: `the Plan or Spec has changes the record does not cover` | 「版の変化」に従う。 |
      | `reason`: `the Plan review record is unreadable` | 記録を保全し、10 で `record_unreadable` を記録する。形式の不備や依頼との不一致で採否に使えない結果も、停止を確かめた後なら同じ。ただし `stop` の結果を照合できないときは `the decisions require judgment` の行に従う。 |

      続きの操作で `proceed` が真になったら、9 の `implement` の確認を経て実装へ進む。
    - **受理の後・採否の前の差分:** 採否の無い完了した結果と `stop` の決め直しの前は、今の Plan・Spec と記録の写し（採否が無ければ `pair.json`、`stop` の後は `reflected.json`）の差分を確かめる。
      - 差分が無いか、その回の指摘の反映だけで説明できれば、6〜8（`stop` は 9）で続ける。前回の run が Plan の「Plan レビューの結果」の節に書いた反映も、説明できる差分に含める。
      - 説明できない差分があれば、旧記録は書き換えず、差分を `RECORD_SESSION` に保存する。6〜8 のとおり旧結果の指摘について採否を記録し、`decide` の JSON に差分の要約と保存先を 1 行の `unexplained_changes` として入れる。`next` の決め方は変えないが、その採否は今の組を覆う根拠にならない。
      - 依頼時の Spec が存在しないときは、写しと今の組の差分に Spec の置き換えも含め、`unexplained_changes` に記録する。旧パスに Spec を書き戻さない。`decide` は `pair.json` の旧 Spec と今の Plan を使って採否を記録するが、その採否は今の組を覆わない。
      - 採用した指摘は、説明できない差分を残し、必要な箇所だけを直す。他者の変更を上書きしないと直せない指摘や、無くなった Spec への反映を要する指摘は `reject` にし、`reason` に「今の組のレビューで扱う」と書く。
      - `next: implement` でも実装へ進まない。何回目の採否でも、`status` は `the Plan or Spec has changes the record does not cover` を返す。「版の変化」に従って今の組を依頼し直すか、`pair_changed` で見送る。
      - `next: rereview` なら 9 の `rereview` に従う。2 回目の依頼文にはレビューした版から今の版への差分が入る。指定が無いか割り当てが合わなければ見送る。
      - `next: stop` なら 9 の `stop` に従う。`unexplained_changes` は決め直しに引き継がれ、停止の後に本文が変わっていなくても採否は今の組を覆わない。
    - **版の変化:** `status` の `reason` が `the Plan or Spec has changes the record does not cover` のとき（採否・見送りの後に組が変わったか、採否に `unexplained_changes` がある）、またはこの再開の run で最後の記録が受理の前の組の変化だけで失敗したとき（`explain` の `recovery` が `rerequestable`）に扱う。
      1. 旧記録を書き換えない。写し（採否の後は `reflected.json`、受理の前は `pair.json`）があれば、今の Plan・Spec との差分を `RECORD_SESSION` に保存する。他者の変更を上書きしないよう、今の Plan・Spec は旧版に書き戻さない。
      2. この run の司令塔による変更かを確かめられたかどうかに関わらず、今の組を対象にする。変更元を確かめるために利用者を待たない。
      3. `--plan-review` があり、実装に進んだ Plan でなければ今の組で依頼し直す。受理の前の変化で最後の記録が `rerequestable` なら、`SKILL.md` の 4 章「連鎖で引き継いだ再開」の項目 2 の `rerequestable` の箇条のうち、依頼の値の比較と `rerequest`・`review` の選び方だけを使う。依頼の値を比べるときは、Plan レビューの依頼 JSON の `plan_path`・`spec_path` を、記録の `request` の `spec_path`・`paired_spec_path` とそれぞれ比べる。利用者の回答を探す分岐と、決定記録による照合で確認を省く分岐と、「設計のレビュー」の 3 の `rerequestable` の行の (1) の、このセッションの編集かの確認は使わない。それ以外は 4 の `review` で新しく依頼する。版の変わった `implement` の採否は新しい依頼を妨げないので、1 回目として依頼する。
      4. 指定が無いか依頼できなければ、10 の `skip` を `cause: pair_changed` で記録する。
      5. 差分の保存先と、この run の司令塔の変更だと確かめたかを PR 本文と最終報告に書く。

      再開でない run で受理の前に組が変わったときは、5 の規則（このセッションの編集かを確かめ、確かめられなければ条件 3）のまま扱う。9 の確認で採否の後の変化が見つかったときは、再開でない run でもこの「版の変化」に従う。
    - **作り直した Plan:** `SKILL.md` の 4 章「連鎖で引き継いだ再開」の項目 4 の 3 で作り直した Plan には記録が無く、実装にも進んでいない。`--plan-review` があれば 1 のとおり新しく依頼する。依頼の `context` に、先頭に並べた取り込み済みの Task は実装済みで、残りの Task だけがレビューの対象だと書く。採用した指摘でも、取り込み済みの Task の番号・見出し・本文は変えない。取り込み済みの Task の変更を要する指摘は `reject` にし、`reason` に取り込み済みであることと、残りの Task で扱えるならその扱いを書く。再開の節の追記や実装を始めた後の Plan の調整は、新しい依頼の理由にしない。
    - **止まる場合:** ここでの続きや作り直す前の照合で止まるのは、`stop` で利用者に留保された判断が未回答の場合（条件 2）、担当の停止・作業 worktree の監査を確かめられない場合か、採否が `stop` なのに結果を照合できない場合（条件 3）、実際の予算・期限に達した場合（条件 1）だけ。指定が無い、担当の構成が合わない、記録を読めないことだけでは止まらず、10 に従って見送る。停止の段階は、7 の設計再確認なら `design_review`、Spec の再確認または builder check なら `spec_review`、Plan レビュー自体なら `plan` を `stops[].stage` に記録する。再開時も、未完了だった工程で選ぶ。
