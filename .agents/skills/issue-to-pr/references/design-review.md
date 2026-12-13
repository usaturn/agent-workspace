# 設計のレビュー（issue-to-pr の 4 章の詳細）

`issue-to-pr` の `SKILL.md` の 4 章「設計のレビュー」の詳細である。読む条件は `SKILL.md` のその節の案内に従う。節名と手順の番号は、`SKILL.md` に書いていたときと同じである。

- `$SKILL_DIR` はスキルのルート（この `references/` の親）を指す。`$PARENT`・`LEDGER` など、この文書で定義していない変数は `SKILL.md` で決めた値を使う。
- 節名だけで指す「異常停止の後のレビューの復旧」（その中の「閉じた後の依頼」を含む）と「2 回目のレビューの担当」は `review-recovery.md`、「Spec のレビュー」は `spec-review.md`、「Plan のレビュー」は `plan-review.md` にある（どれもこのファイルと同じディレクトリ）。
- 「最終停止の条件」「条件 N」の番号と (a)〜(g) の分類は、`.agents/recoverable-failures.md` のものである。

## 設計のレビュー

Plan の採用後に設計判断を再確認する入口は「Plan のレビュー」の 7。

新しい設計レビューは `--design-review` のある run だけで依頼する。再開時に既存の記録を扱う操作（`close`・`cleanup`・`submit`・`decide`）はオプションが無くても `SKILL.md` の 4 章「連鎖で引き継いだ再開」「連鎖が空の再開」「異常停止の後のレビューの復旧」に従う。Spec と決定記録を保存した後、Spec レビュー・builder check・Plan の前に、`--design-review` で指定した担当（`SKILL.md` の 2 章の 2 の `review_design.py check --design-review <値>`）に、設計が Issue の課題に対して正しいか、より良い別案が無いかをレビューさせる。担当は、実装ミスや修正時の回帰を生みやすくする不要な複雑さと、レビュー修正ループが収束しなくなる設計上の原因（修正の繰り返しを招くもの）も確かめる。観点の詳細と指摘の条件は `review_design.py` の `compose_prompt()` が作る依頼文にだけ定義する。`self` はこのセッション自身がレビューする指定で、通常の subagent の起動ではない。外部 agent は runner で起動する。どちらも `review_design.py` を通し、結果の形・依頼との対応・Spec の版を helper に検証させる。担当の解決（`self`）や runner の終了コードだけでレビュー済みとしない。設計レビューは 1 回を基本とし、1 回目の採否（決め直しを含む実効の採否）で `recheck` が真のときだけもう 1 回行う（上限 2 回、Issue の予算はリセットしない）。再確認の担当は「2 回目のレビューの担当」に従う。

1. **作業場所:** 担当が `self` でも外部 agent でも、親の main worktree で `agent_tmp.py mkdir issue-<N>-design-review` のセッションディレクトリ（`SESSION`）を作り、依頼・結果・採否の JSON をそこに書く。外部 agent のときは、レビューごとに `SESSION` の下の存在しないパスを `RUNNER_DIR` にする（ログを後で参照するため /tmp の下には置かない）。レビューの記録は helper が Spec の隣の `<Spec の stem>.design-review/review-<k>/` に書き、消さない。`.spec-review` の記録とは別の場所である
2. **依頼の JSON（`REQUEST_JSON`）:** 「Spec のレビュー」の 2 と同じ 5 つのキー（`spec_path`・`repository`・`revision`・`issue`・`context`）だけを持つ 1 つの object を書く。`repository`・`revision` の意味と、依頼の前の `isolate` の照合・HEAD の食い違いで拒否されたときの扱いは「Spec のレビュー」の 2・3 と同じ
3. **依頼:** `--design-review` には `SKILL.md` の 2 章の 2 の `check` と同じ値（`design_review` の値）を渡す。再確認で利用者が担当を変えた場合だけ、「2 回目のレビューの担当」のとおり `--assignment-change-reason` を付ける。外部 agent なら同期で終わるまで待つ（期限は役割の `deadline_seconds`。`monitoring-long-tasks` で監視する）

   ```bash
   uv run --project "$PARENT/tools/devenv" --locked python "$PARENT/tools/agent_runner/with_keys.py" -- \
     python "$SKILL_DIR/scripts/review_design.py" review \
     --request "$REQUEST_JSON" --design-review <design_review の値> [--runner-dir "$RUNNER_DIR"]
   ```

   `with_keys.py` は、ランチャー起動セッションでも runner に key を届ける wrapper である（`.devcontainer/README.md` の「API トークン」節）。

   形式だけの失敗（`retryable`）から再試行するときは、次のコマンドを使う。設計レビューには `repair` は無い。

   ```bash
   uv run --project "$PARENT/tools/devenv" --locked python "$PARENT/tools/agent_runner/with_keys.py" -- \
     python "$SKILL_DIR/scripts/review_design.py" retry \
     --review-dir <review_dir> --design-review <design_review の値> --runner-dir "$RETRY_RUNNER_DIR"
   ```

   `RETRY_RUNNER_DIR` は `SESSION` の下の新しい存在しないパスにする。`retry` は元の依頼を使う。戻るまで Spec もコードも編集せず、戻らなければ「異常停止の後のレビューの復旧」に従う。

   レビュー中の Spec 変更だけの失敗から依頼し直すときは、次のコマンドを使う。

   ```bash
   uv run --project "$PARENT/tools/devenv" --locked python "$PARENT/tools/agent_runner/with_keys.py" -- \
     python "$SKILL_DIR/scripts/review_design.py" rerequest \
     --review-dir <review_dir> --request "$REQUEST_JSON" --design-review <design_review の値> --runner-dir "$RERUN_RUNNER_DIR"
   ```

   `rerequest` は `review` と同じ wrapper を使い、`SESSION` の下の新しい存在しないパスを `RERUN_RUNNER_DIR` にする。

   停止未確認の記録は、`failed` の各行より先に「異常停止の後のレビューの復旧」の手順で扱う。`close` は runner を起動しないので wrapper を付けない。

   ```bash
   uv run --project "$PARENT/tools/devenv" --locked python "$SKILL_DIR/scripts/review_design.py" close --review-dir <review_dir>
   ```

   **レビューの間の編集:** `review`（依頼し直しの `rerequest` も同じ）を呼んでから、外部の担当ならそれが戻るまで、`self` なら `submit` が `completed` を返すまで、Spec もコードも編集しない。待つ間に気づいた穴は Spec に書かず `SESSION` の下のメモに控え、5 の反映のときに採否の反映と一緒に Spec に入れて、決定記録に司令塔の判断として書く。

   | 出力の `state` または残った記録 | 次の操作 |
   | --- | --- |
   | `review` が戻らなかった（結果の無いレビューが残る） | `rerequest` が戻らなかったときも含め、「異常停止の後のレビューの復旧」に従う。外部の記録は上の `close`、`self` の記録は `submit` を使う。 |
   | `self`（終了コード 0） | `prompt_path` の依頼文を読み、このセッションがその観点でレビューして、依頼文の形の JSON を書く。上の「レビューの間の編集」のとおり、提出するまで Spec もコードも編集しない。`review_design.py submit --review-dir <review_dir> --result <JSON>` で提出する。`submit` が `completed` を返すまで採否にも次の工程にも進まない（`submit` の終了コード 2 は形・対応の誤りで、何も記録されていない。直して出し直す） |
   | `completed`（終了コード 0） | 4 に進む |
   | `failed`（終了コード 1、`recovery` が `retryable`） | 対象と除外条件は「Spec のレビュー」の 3 の `retryable` の行と同じ。形式だけの失敗なら、担当の本文に JSON がない場合や補正できない `review_id`・`spec_sha256` の不一致も対象。不一致の場合の `retry` は `review` の形で原文を渡さずに依頼する。runner の段階で本文を受け取れない `invalid_result`・`missing_result` や、同節の試行の除外条件に当たる場合は、この表の `recovery` が `null` の行に従う。出力の `rejection` の `errors`・`preserved`・`next_operations` を読み、使える条件を満たすときだけ上の設計レビューの `retry` を依頼の連鎖につき 1 回実行する。再試行の応答も受け取り時の補正と検査を通る。再試行の結果は、その `state`・`recovery` に合う行で扱い、`recovery` が `null` なら下の「担当の失敗からの継続」に従う（同じ依頼の依頼し直しは 2 回まで）。同じ依頼・同じ Spec の版の連鎖で `retry` を使い切っても `retryable` なら、下の `format_exhausted` の行に従い、別の手段が残らなければ条件 5 で止まる（形式の失敗が続く同じ依頼を出し直す正規の経路が今の版に無い）。`retry` が拒否されたら下の終了コード 2 の扱いに従う。停止の報告は Spec レビューの `retryable` の行と同じ |
   | `failed`（終了コード 1、`recovery` が `rerequestable`） | Spec が変わったことだけが理由の失敗で、記録時に連鎖で `rerequest` が未使用だった（分類は `.agents/recoverable-failures.md` の (c)）。次の順に行う。(1) このセッションがレビューの最中に Spec を編集したかを確かめる。編集していないのに Spec が変わっていたら、担当やほかのセッションの書き込みの疑いがあり、並行の書き込みを防げないため、依頼し直さず条件 3 で止まり、停止の報告に書く。(2) 失敗したレビューに 7 の `cleanup` を実行する。(3) 控えた穴があれば、この時点で 1 回だけ Spec に入れてよい（その版が依頼し直しの対象になる。決定記録に司令塔の判断として書く）。(4) 2 の `isolate` の照合をし、同じ `REQUEST_JSON`（`repository` だけは照合の出力）と同じ `--design-review` の値で、`SESSION` の下の新しい存在しないパスを `RERUN_RUNNER_DIR` にして `rerequest` を連鎖につき 1 回だけ実行する。戻るまで Spec もコードも編集しない。`rerequest_used`・`rerequest_history` で拒否されたら下の表に従う。(5) 結果はこの表のとおり扱う。`rerequest` 使用後の同じ連鎖の失敗は `rerequestable` にならない。 |
   | `failed`（終了コード 1、`recovery` が `null`） | 外部の担当の失敗も `self` の `submit` の失敗も、下の「担当の失敗からの継続」に従う。 |

   **担当の失敗からの継続:** 分類名だけで止まらず、helper が示す操作と条件を照合する。利用者の明示の中止・禁止や、`.agents/recoverable-failures.md` の「最終停止の条件」を越えて続けない。

   0. **記録が書けなかったとき:** 出力が `recorded: false` なら、「異常停止の後のレビューの復旧」の `recorded: false` の手順を先に行い、その後 1 に進む。復旧後が `completed` なら表の対応する行に従う。
   1. **原因を読む:** `failure.causes`・`diagnostics`・`failure.preserved` を読む。`failure` が無いか、後続の記録などで古くなった分類は `review_design.py explain --review-dir <review_dir>` で読み直す。`stop_unconfirmed` があれば「異常停止の後のレビューの復旧」に従い、停止を確かめるまで `close` 以外のレビュー操作には進まない。停止を確かめた後は `explain` で残る原因を読む。
   2. **使える操作を確かめる:** `failure.next_operations` が空なら、`failure.stop` の条件と根拠（`causes`・`reasons`・`diagnostics` の試行ごとの `cause`、あれば `launcher_preflight.next_action`、`diagnostics` が `null` なら `diagnostic_error`）と保全先を停止の報告に書いて止まる。条件付きの操作は `when` を確かめ、`effect` に従う。作業領域の書き換えに応答の失敗や中断が重なり、同じ依頼の `review` が使えなくても、`review_continue` があれば保全・後片付けの後に補足付きで依頼できる。中断があれば、司令塔かホストによる中断だったと確かめる。Spec の変更に一時的な失敗や中断が重なった場合、司令塔自身の編集と確認でき、依頼の履歴を照合できたときだけ、案内された `review` を今の版で行う。複数の原因があれば、案内された条件をすべて満たしてから再依頼する。確かめられない条件があれば、その原因と満たせない条件を「最終停止の条件」と照合して記録し、止まる。たとえば `outside_changes` は変更元と登録の所有を確かめ、この run の資源だけを保全して片付ける。`isolate_sensitive` は `cleanup` の `retained` に領域を残し、複製・公開・再利用をせず、必要なら依頼から秘密を除く。残した領域の完全パスは最終報告に書く。
   3. **同じ依頼を出し直す:** 同じ依頼での `review` は `failure.next_operations` に案内され、条件を満たすときだけ出す。通常の依頼し直しでは、helper は元の試行の停止を確認できない場合や、担当が自身の作業領域を書き換えた場合に拒否する。この判定に必要な記録を読めない場合も拒否する。形式だけの失敗をすべて `retry` 済みで、最後が形式以外の失敗だったために形式の門の例外を使う場合は、さらに範囲外の変更・監査不能・機微な出力・承認の拒否・人の操作待ちがいずれも無いことを確かめる。通常の依頼し直しでこれらの原因がある場合は、`failure.next_operations` の `when` に従い、所有と監査の確認・後片付け、機微な出力の隔離、認証・承認の状態の再観測など、該当する条件を満たしてから許可済みの経路で続ける。同じ回・同じ割り当て・同じ依頼の値（`repository` を除く）での依頼し直しは 2 回までで、helper は `request.json` の `resubmit_of` で数え、3 回目を記録・起動の前に拒否する（`rejection.errors[].check` は `resubmit_limit`）。`retry`・`rerequest`・4 の文脈の追加はこの数に入らない。依頼し直す前には毎回、`failure.causes` の原因ごとに `"$PARENT/.agents/scripts/issue_budget.py" mark --ledger "$LEDGER" --event failure --failure-class reliability --signature <その signature>` を 1 回ずつ残す。利用者が 2026-11-21 に認めた 2 回を上限とするため、この依頼し直しは helper の数で判断し、台帳の `retry_limit_reached` は使わない。台帳が無いか `mark` できないときも、この上限は helper が確かめるので、ほかの開始条件を満たせば依頼し直してよく、記録できなかったことを報告する。4 の文脈の追加の上限は helper が数えないので、4 では `mark` の後に `"$PARENT/.agents/scripts/issue_budget.py" show --ledger "$LEDGER"` を実行し、`retry_limit_reached` に同じ `signature` があれば重ねない（条件 1）。台帳が無いか `mark`・`show` を実行できなければ、4 の上限を確かめる記録を確保できないため条件 3 で止まる。閉じた記録から同じ依頼を出し直す `review`・元の記録への `retry` は「閉じた後の依頼」の `g:<種類>:closed` の記録と上限にも従い、ここで同じ失敗の `signature` と混ぜない。`review` は必要な是正と、外部の担当なら `failure` の案内に従った保全・後片付け（7 の `cleanup`）を済ませ、2 の `isolate` で照合してから、同じ `--design-review` の値でこの 3 の `review` コマンドを使う。機械的な依頼し直しでは同じ `REQUEST_JSON`（`repository` だけは照合の出力）を使う。外部の担当には `SESSION` の下の新しい存在しないパスを `RUNNER_DIR` として渡す。戻るまで Spec もコードも編集せず、結果は表に従って扱う。
   4. **文脈を足して依頼し直す:** `review_continue` があれば、`reported_incomplete`・試行の記録・Spec・リポジトリで不足を確かめ、確認した事実・参照先を `REQUEST_JSON` の `context` に足す。帰属を確かめられない申告の原文は写さない。補足ごとに有限の識別子を決め、`signature` の要点を `<kind>.<補足の識別子>` にして 3 の `mark` と上限の照合を行う。外部の担当は 7 の `cleanup` で runner の出力先が残っていないことまで確かめ、2 の `isolate` の後、同じ割り当てで 3 の `review` に `--continue-from <review_dir>` を足す。外部の担当には新しい `RUNNER_DIR` を渡す。元にできるのは、同じ Spec・同じ種類の最後の記録だけ。連鎖内で使った `context` の再送は helper が拒否する。終了コード 2 なら新しい記録は無いので、`rejection` があればその `errors`・`next_operations` を読み、条件を満たせないまま繰り返さない。是正ごとに原因・足した補足・残った不足を決定記録に残す。新しい根拠で別の補足を組み立てられるときだけ予算内で続け、組み立てられず同じ `kind` で終わったら再依頼しない（最終停止の条件 1。外部の担当が固定されている場合は 4 も併記する）。
   5. **引き取らない:** 外部の担当の `failure.takeover.allowed` は偽。司令塔は `self` で引き取らず、別の担当にも切り替えない。固定した担当での独立したレビューが必要であることを、引き取らない根拠として決定記録に残す。`submit` も外部の記録を拒否する。利用者が次の依頼で別の担当を明示した場合だけその指定を使う。是正の経緯と引き取らない根拠は、Spec を編集できない間は `SESSION` に控え、「反映と記録」で決定記録に移す。停止時は停止の報告に書く。
   6. **`self` の続きを行う:** `self` の `submit` が `incomplete` なら、司令塔自身が未完了の点を続け、同じ `self` で新しい `review`（または `review --continue-from <review_dir>`）を出して、新しい依頼に対する結果を `submit` する。`spec_changed` ならこの run の司令塔自身の編集かを確かめ、確認できたときだけ今の Spec で新しい `self` の `review` を出して `submit` する。外部の担当の引き取りではない。
   7. **判断待ちを照合する:** `decide` が `next: stop` を返したら、5 の表の `stop` の行と 6 に従う。利用者に留保された判断に当たるものだけを尋ね、当たらないものは同じレビューのディレクトリで決め直す。

   **`review`・`rerequest` の終了コード 2:** 記録を作る前の操作の拒否である。出力の `rejection` の `errors[].check` と `next_operations` を読み、使える条件を照合して次の表に従う。後の門は前の門が開いた後の状態で決まるため、helper は最初に閉じた門の所見だけを返す（同じ門で見つけた所見はすべて返す）。(a) と停止条件の番号は `.agents/recoverable-failures.md` を参照する。司令塔が `--design-review` の値を変えて依頼し直さない。`target.review_dir` は拒否の原因になった記録を指し、`source_review_dir` は `--review-dir` または `--continue-from` で指定した元の記録を指す。別の種類のレビューの記録が原因なら、`blocking_ledger` と、記録を特定できたときの `blocking_review.review_dir` を読む。

   | `review` の検査名 | 起きる条件 | 次の操作 | 続けられないときの最終停止 |
   | --- | --- | --- | --- |
   | `request` | 依頼の JSON・Spec・HEAD・runner の出力先などの誤り | この run の組み立ての誤りは (a) として直して実行し直す。HEAD の食い違いは「Spec のレビュー」の 3 の `isolate` で照合する | 4（利用者の指定そのものが拒否され、その指定を守って依頼できない） |
   | `config` | 設定に無い agent や `writes` など、担当の設定の誤り | `SKILL.md` の 2 章の `check` と同じ手順で設定を照合し、写し違いなら直す | 4（指定どおりの担当を使えず、変更すると指定の読み替えになる） |
   | `checkout_audit` | worktree の登録の監査に失敗した | 所見の各パスの所有を確かめ、この run の資源で停止済みと確認できたものだけを片付けて 1 回実行し直す | 3（他者の登録、または所有・停止を確かめられない） |
   | `design_after_spec` | Spec レビューが既に始まっている | 設計レビューを行わなかったことを決定記録に書き、Spec レビューの手順へ進む | — |
   | `unresolved` | 結果の無い記録や停止未確認の記録が残る | 「異常停止の後のレビューの復旧」に従う（外部は `close`、結果の無い `self` は `submit`） | 復旧の手順のとおり（停止や記録の帰属を確かめられなければ 3） |
   | `invalid_record` | 結果・採否などの記録を読めないか、照合できない | 記録を保全して読み取りと帰属を照合する。結果の未記録とみなして `submit` や `close` を重ねない。Spec の補正記録は「Spec のレビュー」の 3 に従う | 3（記録を照合できず、既存の記録を安全に復旧する手段もない） |
   | `undecided` | 採否の無い完了したレビューが残る | その記録に `decide` | — |
   | `redecide` | `stop` を決め直していない | その記録で 6 の決め直しを行う | 2（利用者に留保された判断が未回答で、司令塔では決められない） |
   | `gate_closed` | 門が閉じている（設計の再確認が不要または済み） | 新しいレビューは不要。採否の記録に従って `SKILL.md` の 4 章の 4 へ進む | — |
   | `use_retry` | 同じ依頼に、まだ `retry` を使っていない形式だけの失敗が残る | `next_operations` に `retry` があり、開始条件を満たすときだけ、その記録に使う | `retry` の手順のとおり |
   | `format_exhausted` | 同じ依頼・同じ Spec の版の連鎖で `retry` を使い切った後も形式だけの失敗が続く | `retry` や同じ依頼の `review` を重ねない。Spec の古い記録に `repair` の案内があるときは、Spec の `repairable` の行と (g) に従って使えるかを確かめる。`next_operations` に `review_continue` があれば、根拠のある新しい補足で「担当の失敗からの継続」の 4 の手順を使う。別の依頼にする正当な根拠があるかも確かめる | 5（形式の失敗が続く同じ依頼を出し直す正規の経路が今の版に無いため、後続の変更に持ち越す） |
   | `use_rerequest` | 同じ依頼の `rerequestable` の失敗が残り、連鎖で `rerequest` が未使用 | `next_operations` に `rerequest` があり、編集元を確認して開始条件を満たすときだけ、その記録に使う | `rerequest` の手順のとおり |
   | `assignment_change` | 2 回目の担当の変更の条件に合わない、または理由の指定を誤った | 利用者がこの run のオプションで別の担当を指定したなら、「2 回目のレビューの担当」のとおり `--assignment-change-reason` を付けて依頼する。担当が同じなのに理由を付けるなどの誤りは (a) として直す | 4（`fallback` だけが違う、または利用者の指定が無いまま担当が違い、指定を守って 2 回目を依頼できない） |
   | `continue_from` | `--continue-from` の条件を満たさない | 「担当の失敗からの継続」の 4 に従い、条件を満たし直すか、満たせないなら使わない | 同 4 のとおり（新しい補足を用意できなければ 1、固定した担当で続けられなければ 4） |
   | `resubmit_limit` | 同じ依頼の依頼し直しが 2 回に達した | 同じ依頼は重ねず、`explain` を読む。`next_operations` に `review_continue` があるときだけ、原因を解消できる新しい補足があるかを確かめる | 1（依頼し直しの上限に達し、原因を変える方法が残らない） |
   | `resubmit_unsafe` | 元の試行の停止を確認できない、担当が自身の作業領域を書き換えた、またはその判定に必要な記録を読めない。形式の門の例外では上記の追加条件を満たさない場合も拒否する | 同じ依頼を出し直さず、失敗の記録の `failure`（`explain`）の原因と停止条件に従う。通常の依頼し直しでほかの原因を解消するときは `failure.next_operations` の `when` に従う | その失敗の原因と `failure.stop` のとおり |
   | `rerequest_history` | `rerequest` を使ったか照合できない | 下の `rerequest_history` の行と同じ。通常の `review` に切り替えても回避できない | 3（依頼の履歴や記録の帰属を確かめられない） |

   | `rerequest` の検査名 | 起きる条件 | 次の操作 | 続けられないときの最終停止 |
   | --- | --- | --- | --- |
   | `not_latest` | 失敗したレビューが最後の記録ではない | 最後の記録があれば、その状態に合う行に従う。無ければ依頼の Spec とレビューの種類を照合する | — |
   | `not_rerequestable` | `rerequestable` でない（`recovery` が別の値など） | その記録の `state`・`recovery` に合う行に従う | — |
   | `rerequest_used` | 連鎖で `rerequest` を使ったと確認できた | `rerequest` は重ねない。このセッション自身の編集と安全条件を確かめ、`next_operations` に `review` があれば今の Spec で通常の `review` を出す。`use_rerequest` では拒否されないが、ほかの開始条件と依頼し直しの上限は適用される | 3（Spec の変化をこのセッションの編集と確認できない）。開始条件や上限による拒否は `review` の表に従う |
   | `rerequest_history` | 連鎖を読めず、`rerequest` を使ったか照合できない | 同じ ledger の `request.json` の `retry_of`・`rerequest_of`・`resubmit_of`・`continue_from` をたどって履歴を読み直す。照合できるまで `rerequest` も通常の `review` も出さず、既存の記録は書き換えない | 3（依頼の履歴や記録の帰属を確かめられない） |
   | `request_values` | 依頼の値（`repository` を除く）が違う | 今の値が意図どおりで通常の `review` の条件を満たすなら、今の `REQUEST_JSON` で `review` を出す（値が違うので `use_rerequest` には当たらない） | — |
   | `assignment` | 担当の構成（`agents`・`fallback`）が変わった | 写し違いなら (a) で直す。利用者が 2 回目に別の担当を指定したなら「2 回目のレビューの担当」に従う | 4（指定を守って依頼する経路が無く、司令塔が別の担当を選ぶと指定の読み替えになる） |
   | `round_changed` | 元の依頼の回と今必要な回が異なる | `rerequest` は重ねず、採否と元の依頼を照合する。別の回が必要なら、その回の開始条件と担当を改めて確認する | 4（必要な回を利用者の指定どおりに依頼できない場合） |
   | `request`・`config`・`checkout_audit`・`unresolved`・`invalid_record`・`gate_closed`・`undecided`・`redecide`・`design_after_spec`・`assignment_change`・`resubmit_unsafe` | `review` の表と同じ | `review` の表と同じ。次の操作で元の依頼に戻る場合は `rerequest` の条件を改めて確かめる | `review` の表のとおり |

   `retry` の終了コード 2 は再試行の拒否で、新しい記録は作られない。出力の `rejection` の `errors`・`preserved`・`next_operations` を読み、今の記録で使える操作を確かめる。使える手段がなければ理由を報告して止まる。
4. **採否:** `<review_dir>/review.json` の `result.concerns` と `result.questions_for_user` を 1 件ずつ、Issue の目的・明示の制約・既存の根拠（リポジトリの規則・コード・決定済みの事項）と照合して司令塔が決める。`concerns` には `adopt`・`reject`・`needs_judgment` と `changes_what_is_built`（その別案を採ると、スコープ・利用者に見える挙動・安全・互換性・移行のどれかが変わるか）を決め、`questions_for_user` には `answers` で 1 件ずつ答える。指摘をすべて機械的に採用せず、理由なく拒否しない
   - `adopt`: 照合して正しく、Spec を直す。反映した節を `reflected_in` に書く。作るものが変わる指摘（`changes_what_is_built` が真）やレビュアーが利用者に任せた指摘（`recommendation` が `ask_user`）も、Issue の目的・明示の制約・既存の根拠で決められれば `adopt`（または `reject`）にし、根拠を `reason` に書く（`changes_what_is_built` は必須のまま記録する）
   - `reject`: 照合して当たらない。理由に照合の結果（Issue の目的・制約・既存の根拠）を書く
   - `answers`（`questions_for_user` への答え）: 位置 1 から順に 1 件ずつ、`answered` または `needs_judgment` を決める。根拠で答えられれば `answered` とし、答え（`answer`）・根拠（`reason`）・反映した節（`reflected_in`、Spec を直す場合は必須で反映する）を書く。下の `needs_judgment` の範囲に当たるものだけ `needs_judgment`（`answer` は `null`、`reason` に決められない理由）にする
   - `needs_judgment`: 人にしか出せない認証・追加の権限・明示的に人に留保された承認が要るもの（Issue・親 Issue・AGENTS.md が利用者の判断に留保したもの）に限る。迷うだけのものは、Issue の目的・明示の制約・既存の根拠に照らして推奨案に決め、ここに入れない
5. **反映と記録:** 採用分と反映先のある問いへの答えを Spec に反映し、Spec の決定記録に「設計レビュー」の節を書く（有効であること、指定した値（`--design-review`）と `check` の `assignment`、`self` か外部か、外部なら runner が観測した agent・モデル（出力の `actual_agent`・`identity`）、回数（1 回目・2 回目）、`verdict`、元の失敗と依頼し直し（`rerequest`）の有無と理由、各指摘の採否・`changes_what_is_built`・理由・反映先、利用者への問いと答え（`answers`）、`recheck` による再確認の有無、決め直しの有無と誰の判断か、レビューした版の SHA-256（出力の `spec_sha256`）と記録の場所（`review_dir`）。`actual_agent` が指定した値と異なる（設定の `fallback` が動いた）ときは、指定した担当と実際の担当の両方と、fallback が動いたことを書く。reviewer の評価を利用者の承認と書かない）。それを済ませてから、`{"decisions": [{"id": ..., "decision": ..., "changes_what_is_built": true | false, "reason": ..., "reflected_in": ... | null}], "answers": [{"question": 1, "decision": "answered" | "needs_judgment", "answer": ... | null, "reason": ..., "reflected_in": ... | null}]}` を書いて `review_design.py decide --review-dir <review_dir> --decisions <JSON>` を実行する（その時点の Spec を反映後の版として記録する）。指摘も問いも 0 件なら `{"decisions": [], "answers": []}`（`answers` は省略時は空の配列）で実行する

   | `next` | 次の操作 |
   | --- | --- |
   | `continue`（終了コード 0） | `recheck` が真なら、7 の後に 3 から 「2 回目のレビューの担当」に従い、新しい `RUNNER_DIR`（外部 agent のとき）で再確認を依頼し、その採否・反映・`decide` を同じ手順で行う。`recheck` が偽なら、7 の後に `SKILL.md` の 4 章の 4（Spec レビューか builder check）に進む。対象は反映後の Spec |
   | `stop`（終了コード 1） | `reasons` に出る指摘・問いごとに、4 の `needs_judgment` の範囲（利用者に留保された判断）に当たるかを照合する。`next_operations` の `decide` の条件を確認し、司令塔の根拠または利用者の回答で全項目を決められるなら、run を閉じずに 6 の手順で同じレビューのディレクトリで決め直す。利用者に留保され、未回答のものだけを停止の報告で尋ねる |

   `decide` の終了コード 2（指摘の採否または問いの答えの漏れ・重複、採用または反映先のある答えがあるのに Spec が変わっていない、決め直しで Spec に反映した内容（採用した指摘、反映先付きで答えた問い）が停止の時点から変わった（足した・外した・変えた）のに、Spec が停止の時点の版のまま、決め直しで `needs_judgment` を残した、既に決め直し済みまたは `continue` で確定済みのレビューへの実行 など）は何も記録されていない。直して出し直す。
6. **決め直しと再開:** `stop` の記録は、今の run でも再開した run でも、止まった指摘・問いごとに 4 の `needs_judgment` の範囲と照合する。利用者に尋ねて run を閉じた場合、回答の後の続きは新しい run になる。会話の中の自然文で答えられたときは、`SKILL.md` の 1 章の「会話の中の自然文による再開」に従う。その run は `SKILL.md` の 4 章「連鎖が空の再開」で前回の Spec を見つけてからこの 6 を行い、新しい Spec を作らない
   - **利用者が回答した:** その指摘・問いへの回答であることを確かめて必要な修正を Spec に反映し、決定記録の「設計レビュー」の節に回答・決め直しの有無・**利用者の判断**であることを書く
   - **利用者に留保された判断に当たらない:** Issue の目的・明示の制約・既存の根拠に照らして司令塔が決め、必要な修正を Spec に反映する。決定記録の「設計レビュー」の節に答え・根拠・決め直しの有無・**司令塔の判断**であることを書く
   - **利用者に留保された判断で未回答:** 残った項目と留保の根拠だけを示して利用者に尋ねる。未回答の項目が残る間は `decide` を実行しない

   全項目を決められたら、Spec と決定記録の更新を済ませてから、**同じレビューのディレクトリ**に `review_design.py decide --review-dir <review_dir> --decisions <JSON>` を実行して決め直す（`redecision.json` に記録される）。決め直しでは全項目（指摘と問い）をもう一度扱い、`needs_judgment` を含めない。1 つのレビューに 1 回だけで、レビューの回数（上限 2 回）は使わない。`stop` の門は決め直しで開け、新しいレビューを依頼して開けようとしない。決め直しの `decide` が返した `next` に従い、`continue` かつ `recheck` が真なら 3 から 2 回目の設計レビューを依頼し、`recheck` が偽なら `SKILL.md` の 4 章の 4 に進む
7. **後片付け:** 外部 agent のレビュー（`rerequest` で作った依頼し直しと `close` で閉じた記録を含む）ごとに、そのレビューの処理を終えたら（止まるときは停止の報告の前に）`review_design.py cleanup --review-dir <review_dir>` を実行する。ただし、停止を確かめられず `close` で閉じられなかった記録は片付けない。元の失敗の記録と依頼し直しの記録は別の `review_dir` なので、それぞれについて実行する。終了コード 1 の残したもの（`retained`）は完全パスを最終報告（止まるときは停止の報告）に書き、force・`rm -rf` で消さない。診断が要るのに全試行分が保存されていないときや、成功していない試行の原因を分類できなかったとき（診断の `cause` が `unknown`）は、runner の出力先も消さずに `retained` に入る。出力の `preserved_commits` があれば、SHA と ref も最終報告（止まるときは停止の報告）に書く。`continue` かつ `recheck` が偽で `SKILL.md` の 4 章の 4 に進むときは、`SESSION` に書いた JSON（中身は記録の場所に写されている）を消し、空になった `SESSION` を `rmdir` で消す。中身が残れば消さずに完全パスを報告する。`recheck` が真で 2 回目を行うときは、1 回目の JSON を残すか消して同じ `SESSION` を使い続け、2 回目の後に消す。止まるときは `SESSION` を残し、完全パスを報告する
