# Spec のレビュー（issue-to-pr の 4 章の詳細）

`issue-to-pr` の `SKILL.md` の 4 章「Spec のレビュー」の詳細である。読む条件は `SKILL.md` のその節の案内に従う。節名と手順の番号は、`SKILL.md` に書いていたときと同じである。

- `$SKILL_DIR` はスキルのルート（この `references/` の親）を指す。`$PARENT`・`LEDGER` など、この文書で定義していない変数は `SKILL.md` で決めた値を使う。
- 節名だけで指す「設計のレビュー」（その 3 の「担当の失敗からの継続」と拒否の表を含む）は `design-review.md`、「異常停止の後のレビューの復旧」（その中の「閉じた後の依頼」を含む）と「2 回目のレビューの担当」は `review-recovery.md`、「Plan のレビュー」は `plan-review.md` にある（どれもこのファイルと同じディレクトリ）。
- 「最終停止の条件」「条件 N」の番号と (a)〜(g) の分類は、`.agents/recoverable-failures.md` のものである。

## Spec のレビュー

Plan の採用後に Spec または builder の確認を行う入口は「Plan のレビュー」の 7。

新しい Spec レビューは `--spec-review` のある run だけで依頼する。再開時に既存の記録を扱う操作（`close`・`cleanup`・`submit`・`decide`）はオプションが無くても `SKILL.md` の 4 章「連鎖で引き継いだ再開」「連鎖が空の再開」「異常停止の後のレビューの復旧」に従う。Spec と決定記録を保存した後、Plan の前に、`--spec-review` で指定した担当（`SKILL.md` の 2 章の 2 の `review_spec.py check --spec-review <値>`）に Spec をレビューさせる。`self` はこのセッション自身がレビューする指定で、通常の subagent の起動ではない。外部 agent は runner で起動する。どちらも `review_spec.py` を通し、結果の形・依頼との対応・Spec の版を helper に検証させる。担当の解決（`self`）や runner の終了コードだけでレビュー済みとしない。

1. **作業場所:** 担当が `self` でも外部 agent でも、親の main worktree で `agent_tmp.py mkdir issue-<N>-spec-review` のセッションディレクトリ（`SESSION`）を作り、依頼・結果・採否の JSON をそこに書く。外部 agent のときは、レビューごとに `SESSION` の下の存在しないパスを `RUNNER_DIR` にする（ログを後で参照するため /tmp の下には置かない）。レビューの記録は helper が Spec の隣の `<Spec の stem>.spec-review/review-<k>/` に書き、消さない
2. **依頼の JSON（`REQUEST_JSON`）:** 次の 5 つのキーだけを持つ 1 つの object を書く
   - `spec_path`: Spec の絶対パス
   - `repository`: 作業 worktree の root の絶対パス（下の 3 の照合の出力の `worktree`）
   - `revision`: 最初の採用した SHA（`SKILL.md` の 3 章で控えた値。今の HEAD がずれていてもこの値を使う）
   - `issue`: `resolve_issue.py` の出力の `repo`・`number`・`url`・`title`・`body` をそのまま写した object
   - `context`: レビューに要る文脈（Issue のコメントの要点、適用される AGENTS.md・`.agents/projects/<name>.md` の規則）。Spec の本文は helper が依頼文に入れるので書かない
3. **依頼:** `--spec-review` には `SKILL.md` の 2 章の 2 の `check` と同じ値（`spec_review` の値）を渡す。再レビューで利用者が担当を変えた場合だけ、「2 回目のレビューの担当」のとおり `--assignment-change-reason` を付ける。外部 agent なら同期で終わるまで待つ（期限は役割の `deadline_seconds`。`monitoring-long-tasks` で監視する）。`repair`・`retry` の復旧の時間もこの期限と Issue の予算に含める。依頼の前に、`isolate --repository <作業 worktree> --adopted <依頼の revision（最初の採用した SHA）> --branch <branch> --git-root "$TARGET_ROOT"` で作業 worktree を採用した SHA と照合し（`SKILL.md` の 4 章「採用した SHA との照合と隔離」）、出力の `worktree` を依頼の `repository` にする（ずれが無ければ今の worktree のまま）。

   ```bash
   uv run --project "$PARENT/tools/devenv" --locked python "$PARENT/tools/agent_runner/with_keys.py" -- \
     python "$SKILL_DIR/scripts/review_spec.py" review \
     --request "$REQUEST_JSON" --spec-review <spec_review の値> [--runner-dir "$RUNNER_DIR"]
   ```

   `with_keys.py` は、ランチャー起動セッションでも runner に key を届ける wrapper である（`.devcontainer/README.md` の「API トークン」節）。

   形式だけの失敗から復旧するときは、次のコマンドを使う。

   ```bash
   uv run --project "$PARENT/tools/devenv" --locked python "$SKILL_DIR/scripts/review_spec.py" repair \
     --review-dir <review_dir> --candidate <候補の JSON> --reason "<整形の理由（1 行）>"
   ```

   ```bash
   uv run --project "$PARENT/tools/devenv" --locked python "$PARENT/tools/agent_runner/with_keys.py" -- \
     python "$SKILL_DIR/scripts/review_spec.py" retry \
     --review-dir <review_dir> --spec-review <spec_review の値> --runner-dir "$RETRY_RUNNER_DIR"
   ```

   ```bash
   uv run --project "$PARENT/tools/devenv" --locked python "$PARENT/tools/agent_runner/with_keys.py" -- \
     python "$SKILL_DIR/scripts/review_spec.py" rerequest \
     --review-dir <review_dir> --request "$REQUEST_JSON" --spec-review <spec_review の値> --runner-dir "$RERUN_RUNNER_DIR"
   ```

   `repair` は runner を起動しないので wrapper を付けない。`retry` は同じ担当への再試行なので `review` と同じ wrapper を使い、`SESSION` の下の新しい存在しないパスを `RETRY_RUNNER_DIR` にする。`retry` は新しい依頼を受け取らず、元の `request.json` の依頼をそのまま使う。`rerequest` は `review` と同じ wrapper を使い、`SESSION` の下の新しい存在しないパスを `RERUN_RUNNER_DIR` にする。`retry` と違い、今の Spec の版で新しい記録を作る。

   停止未確認の記録は、`failed` の各行より先に「異常停止の後のレビューの復旧」の手順で扱う。`close` は runner を起動しないので wrapper を付けない。

   ```bash
   uv run --project "$PARENT/tools/devenv" --locked python "$SKILL_DIR/scripts/review_spec.py" close --review-dir <review_dir>
   ```

   **レビューの間の編集:** `review`（依頼し直しの `rerequest`・形式の再試行の `retry` も同じ）を呼んでから、外部の担当ならそれが戻るまで、`self` なら `submit` が `completed` を返すまで、Spec もコードも編集しない。待つ間に気づいた穴は Spec に書かず `SESSION` の下のメモに控え、5 の反映のときに採否の反映と一緒に Spec に入れて、決定記録に司令塔の判断として書く。

   | 出力の `state`、拒否の理由、または残った記録 | 次の操作 |
   | --- | --- |
   | `review` が戻らなかった（結果の無いレビューが残る） | `retry`・`rerequest` が戻らなかったときも含め、「異常停止の後のレビューの復旧」に従う。外部の記録は上の `close`、`self` の記録は `submit` を使う。 |
   | `repair.json is not readable`（`decide`・`explain` などの終了コード 2、`review` の `invalid_record` の拒否で原因が読めない `repair.json`、または再開の照合で発見）、あるいは `kind: broken_repair` で閉じた同じ回の最後の記録（`repair.json` が無い） | 下の「読めない `repair.json` の対処」に従う。 |
   | `self`（終了コード 0） | `prompt_path` の依頼文を読み、このセッションがその観点でレビューして、依頼文の形の JSON を書く。上の「レビューの間の編集」のとおり、提出するまで Spec もコードも編集しない。`review_spec.py submit --review-dir <review_dir> --result <JSON>` で提出する。`submit` が `completed` を返すまで採否にも Plan にも進まない（`submit` の終了コード 2 は形・対応の誤りで、何も記録されていない。直して出し直す） |
   | `completed`（終了コード 0） | 4 に進む。受け取り時に helper が補正して受け付けた場合は、出力の `correction` に補正の内容がある。採否は補正後の `review.json` の `result` で行う |
   | `failed`（終了コード 1、`recovery` が `rerequestable`） | Spec が変わったことだけが理由の失敗で、記録時に連鎖で `rerequest` が未使用だった（分類は `.agents/recoverable-failures.md` の (c)）。次の順に行う。(1) このセッションがレビューの最中に Spec を編集したかを確かめる。編集していないのに Spec が変わっていたら、担当やほかのセッションの書き込みの疑いがあり、並行の書き込みを防げないため、依頼し直さず条件 3 で止まり、停止の報告に書く。(2) 失敗したレビューに 7 の `cleanup` を実行する。(3) 控えた穴があれば、この時点で 1 回だけ Spec に入れてよい（その版が依頼し直しの対象になる。決定記録に司令塔の判断として書く）。(4) 3 の冒頭の `isolate` の照合をし、同じ `REQUEST_JSON`（`repository` だけは照合の出力）と同じ `--spec-review` の値で、`SESSION` の下の新しい存在しないパスを `RERUN_RUNNER_DIR` にして `rerequest` を連鎖につき 1 回だけ実行する。戻るまで Spec もコードも編集しない。`rerequest_used`・`rerequest_history` で拒否されたら下の終了コード 2 の扱いに従う。(5) 結果はこの表のとおり扱う。`rerequest` 使用後の同じ連鎖の失敗は `rerequestable` にならない。 |
   | `failed`（終了コード 1、`recovery` が `null`） | 外部の担当の失敗も `self` の `submit` の失敗も、「設計のレビュー」の 3 の「担当の失敗からの継続」に従う。読み替えは 4 点。`--design-review` を `--spec-review`、`signature` の対象を `design-review` から `spec-review`、手順の「2 の `isolate`」をこの「3 の冒頭の `isolate`」とし、新しい `RUNNER_DIR`（`SESSION` の下の存在しないパス）はこの 3 の `--runner-dir "$RUNNER_DIR"` に渡す（`rerequest` の `RERUN_RUNNER_DIR` ではない）。helper は `review_spec.py` を使い、各参照先は Spec レビューの対応する手順（`explain`・7 の `cleanup`・3 の `review`・結果の表・判断待ちの扱い）として読む。 |
   | `failed`（終了コード 1、`recovery` が `repairable`） | この変更より前の記録だけに当たる。新しい記録は helper が受け取り時に補正を試すので `repairable` にならない。`response_path` の原文から、末尾カンマや外側のフェンスを除くなど、根拠から一意に決まる補正だけを候補の JSON として `SESSION` に書き、`repair` を実行する。helper が原文に補正を適用した結果と値まで一致し、結果の検査と依頼との照合に通る候補だけが受け付けられる。通れば 4 に進む。候補を作れないか拒否された場合は、`retry` が使えるときだけ下の `retryable` の行に従う。古い記録に `rejection` がなければ `reasons` を読む |
   | `failed`（終了コード 1、`recovery` が `retryable`） | 受け取り時の補正でも通らなかった形式の不備で、ほかの失敗理由がない場合。例は、JSON がない本文（作業報告など）、値が異なる複数の候補、必須欄の欠け、表記の正規化では直せない enum の値、1 MiB を超える応答、補正できない `review_id`・`spec_sha256` の不一致。不一致の場合は別の依頼や別の版の結果かもしれないため、`retry` は `review` の形で原文を渡さずに依頼する。一方、runner の段階で本文を受け取れない `invalid_result`・`missing_result` や、いずれかの試行に `sensitive_paths`・承認の拒否（`denied_tools`）・停止未確認・範囲外の変更がある場合は、`recovery` が `null` の行に従う。出力に `rejection` があれば、`errors`（全件）・`preserved`（保全した原文）・`next_operations`（使える操作）を読む。使える条件を満たすときだけ、同じ依頼・担当で `retry` を依頼の連鎖につき 1 回実行する。helper は全エラーと求める結果の形を依頼に入れ、前回の原文は依頼との対応を確認できる場合に限って添える（最大 128 KiB）。`request.json` の `retry_mode` は、内容を変えず JSON だけを出し直す `reformat`、または今の Spec をレビューし直す `review`。再試行の応答も受け取り時の補正と検査を通る。再試行の結果は、その `state`・`recovery` に合う行で扱い、`recovery` が `null` なら「担当の失敗からの継続」に従う（同じ依頼の依頼し直しは 2 回まで）。同じ依頼・同じ Spec の版の連鎖で `retry` を使い切っても `retryable` なら、設計レビューの拒否の表の `format_exhausted` の行に従い、別の手段が残らなければ条件 5 で止まる（形式の失敗が続く同じ依頼を出し直す正規の経路が今の版に無い）。`retry` が拒否されたら下の終了コード 2 の扱いに従う。停止の報告には `reasons`・`rejection` と、`diagnostics` の試行ごとの `cause`（あれば `launcher_preflight.next_action`。`diagnostics` が `null` なら `diagnostic_error`）を書き、決定記録（Spec）には書かない |

   **読めない `repair.json` の対処:** 「閉じた後の依頼」の見分け方に従い、依頼を出した run を確かめる。既に `kind: broken_repair` で閉じた記録は、同じ回に後続の記録があれば復旧済みとして対象から外し、再開では `SKILL.md` の 4 章「連鎖で引き継いだ再開」の項目 2 または `SKILL.md` の 4 章「連鎖が空の再開」に戻って通常のレビューの判定に進む。`close` が拒否されたら「異常停止の後のレビューの復旧」の 3 に従って止まる。

   - **同じ回でこの run の上限に達したとき:** `repair`・`retry` は使わず、読めない `repair.json` があれば `close` で閉じ、7 の `cleanup` を行って止まる。既に閉じていれば `close` は繰り返さない。
   - **前回までの run の依頼、または Spec か HEAD が変わった依頼:** `repair`・`retry` は使わない。読めない `repair.json` があれば `close` で閉じる（`state: closed`、`kind: broken_repair`、`check: null`）。既に閉じた記録に `close` を繰り返さない。閉じた記録に 7 の `cleanup` を行う。再開の照合で見つけたときは、「再開」の節を足す前にここまで済ませる。同じ回の最後の記録で、門とこの run のオプションがその回の依頼を許すときだけ、「閉じた後の依頼」の記録と上限に従って今の依頼で新しい `review` を出す。再開の run では「再開」の節を足した版で依頼する。
   - **この run の依頼で Spec と HEAD が依頼のまま:** 次の順に行う。
     1. `repairable` の行のとおり原文から候補を確認し、この記録に `repair` をやり直す。通れば 4 に進む。
     2. 拒否されたら `request.json` の `retry_of` を見る。`retry_of` があれば止まる。`retry` は重ねない。
     3. `retry_of` が無ければ、読めない `repair.json` がまだ残っているときだけ `close` で閉じて 7 の `cleanup` を行う。閉じた記録から `retry` するときは「閉じた後の依頼」の上限を照合して台帳に記録する。その後、この記録に `retry` を 1 回だけ実行する。`retry` が拒否されたときは理由を報告して止まる。

   `repair` をやり直すと、helper は読めない `repair.json` を `repair.broken-<uuid>.json` に名前を変えて残す。残っていた `candidate.json` は、渡した候補とバイト列が同じなら使い、違えば `candidate.orphan-<uuid>.json` に名前を変えて残す。新しい `repair.json` の `replaced` に退避した名前が残る。読める `repair.json` があれば `repair` はやり直せない。`close` で閉じる場合は、読めない `repair.json` だけを退避し、名前を `close.json` の `kept` に残す。候補だけで完了扱いにしない。読めるが候補や依頼と値が食い違う記録はこの復旧の対象外である。読める記録を書き換える正規の操作が無く、候補や依頼との帰属を確かめられないため、記録を保全し、最終停止の条件 3 で止まる。

   **`review`・`rerequest` の終了コード 2:** 記録を作る前の操作の拒否である。出力の `rejection` の `errors[].check` と `next_operations` を読み、使える条件を照合する。後の門は前の門が開いた後の状態で決まるため、helper は最初に閉じた門の所見だけを返す（同じ門で見つけた所見はすべて返す）。`target` の記録の読み方と次の表に無い検査名は「設計のレビュー」の 3 の `review`・`rerequest` の説明に従い、操作や参照先を Spec レビューの対応する手順に読み替える。

   | 検査名 | 起きる条件 | 次の操作 | 続けられないときの最終停止 |
   | --- | --- | --- | --- |
   | `design_gate` | 最初の Spec レビューで、設計レビューの門がまだ解決していない | 設計レビューに戻り、`close`・`submit`・`decide`・決め直し・再確認のうち記録の状態に合う操作を行う | 設計レビューの手順のとおり |
   | `invalid_record`（Spec の補正記録） | `repair.json` が読めないか、候補や依頼との照合に通らない | 上の「読めない `repair.json` の対処」に従う。読めるのに照合に通らない記録には、書き直しや退避を行わない。それ以外の記録の不備は設計の表と同じ | 3（読める記録を書き換える正規の操作が無く、記録の帰属を確かめられない場合）。読めない場合は復旧の手順のとおり |
   | `gate_closed` | `plan` で門が閉じているか、2 回目のレビューの採否が済んでいる | 新しいレビューは不要。採否の記録に従って writing-plans へ進む | — |

   `retry` の終了コード 2 は、再試行を受け付けられない拒否（Spec・HEAD・担当が元のレビューと変わった、`repair` 済み、再試行の後の再試行など）で、何も記録されていない。`repair` の終了コード 2 は候補・原文・Spec・HEAD の検査に通らなかった拒否で、何も記録されていない。`repair`・`retry` のどちらの拒否でも、出力の `rejection` の `errors`・`preserved`・`next_operations` を読む。`next_operations` は記録の今の状態で使える操作を示す。`retry` を受け付けられないとき、または `repair` が拒否されて `retry` も受け付けられないときは、今の状態で使える手段が残っていなければ理由を報告して止まる。司令塔が `--spec-review` の値を変えて依頼し直さない。ただし、`repository` の HEAD と依頼の `revision` の食い違いによる拒否（`review`・`retry`・`repair`・`rerequest`）は、`isolate --repository <作業 worktree> --adopted <依頼の revision> --branch <branch> --git-root "$TARGET_ROOT"` で照合し、出力の `worktree` で依頼し直せる（`SKILL.md` の 4 章「採用した SHA との照合と隔離」。依頼の前に作業 worktree がずれていたときも同じ）。`retry`・`repair` は元の依頼のまま使うので、隔離で作業 worktree が変わり元の `repository` に戻せないときは、`retry`・`repair` を使わず新しい依頼にする。`rerequest` は `--request` の `repository` を照合の出力にできる。読み取りだけのレビューなので外部の commit が PR に入る危険は無いが、依頼の対象を採用した SHA にそろえる。
4. **採否:** 要約の `result_path` のファイルの指摘を 1 件ずつ、Issue の目的・明示の制約・既存の根拠（リポジトリの規則・コード・決定済みの事項）と照合して司令塔が決める。`review.json` なら `result.findings`、`candidate.json` なら最上位の `findings` を読む（`repaired` が真なら `candidate.json`。`review.json` は `failed` のまま残り、`decide` が候補を検証して使う）。指摘をすべて機械的に採用せず、理由なく拒否しない
   - `adopt`: 照合して正しく、Spec を直す。反映した節を `reflected_in` に書く
   - `reject`: 照合して当たらない。理由に照合の結果（Issue の目的・制約・既存の根拠）を書く
   - `needs_judgment`: 人にしか出せない認証・追加の権限・明示的に人に留保された承認が要るもの（Issue・親 Issue・AGENTS.md が利用者の判断に留保したもの）に限る。迷うだけのものは、Issue の目的・明示の制約・既存の根拠に照らして推奨案に決め、ここに入れない
5. **反映と記録:** 採用分を Spec に反映し、Spec の決定記録に「Spec レビュー」の節を書く（有効であること、指定した値（`--spec-review`）と `check` の `assignment`、外部なら runner が観測した agent・モデル（出力の `actual_agent`・`identity`）、回数（1 回目・2 回目）、元の失敗・`repair`/`retry`/`rerequest` の有無と理由、各指摘の採否・理由・反映先、決め直しの有無と誰の判断か、レビューした版の SHA-256（出力の `spec_sha256`）と記録の場所（`review_dir`）。`actual_agent` が指定した値と異なる（設定の `fallback` が動いた）ときは、指定した担当と実際の担当の両方と、fallback が動いたことを書く。reviewer の評価を利用者の承認と書かない）。それを済ませてから、`{"decisions": [{"id": ..., "decision": ..., "reason": ..., "reflected_in": ... | null}]}` を書いて `review_spec.py decide --review-dir <review_dir> --decisions <JSON>` を実行する（その時点の Spec を反映後の版として記録する）。指摘が 0 件でも `{"decisions": []}` で実行する

   | `next` | 次の操作 |
   | --- | --- |
   | `plan`（終了コード 0） | 7 の後、writing-plans に進む |
   | `rereview`（終了コード 0） | 1 回目で `important` の指摘を採用した。「2 回目のレビューの担当」に従い、新しい `RUNNER_DIR` で 3 からもう 1 回だけ依頼する（helper が今の Spec と前回の採否・差分を依頼文に入れる）。2 回目の採否の後は `plan` か `stop` になる |
   | `stop`（終了コード 1） | `reasons` に出る指摘ごとに、4 の `needs_judgment` の範囲（利用者に留保された判断）に当たるかを照合する。`next_operations` の `decide` の条件を確認し、司令塔の根拠または利用者の回答で全項目を決められるなら、run を閉じずに 6 の手順で同じレビューのディレクトリで決め直す。利用者に留保され、未回答のものだけを停止の報告で尋ねる |

   `decide` の終了コード 2（採否の漏れ・重複、採用したのに Spec が変わっていない、決め直しで採用した指摘が停止の時点から変わった（足した・外した）のに、Spec が停止の時点の版のまま、決め直しで `needs_judgment` を残した、既に決め直し済みまたは `stop` 以外で確定済みのレビューへの実行 など）は何も記録されていない。直して出し直す。
6. **決め直しと再開:** `stop` の記録は、今の run でも再開した run でも、止まった指摘ごとに 4 の `needs_judgment` の範囲と照合する。利用者に尋ねて run を閉じた場合、回答の後の続きは新しい run になる。会話の中の自然文で答えられたときは、`SKILL.md` の 1 章の「会話の中の自然文による再開」に従う。その run は `SKILL.md` の 4 章「連鎖が空の再開」で前回の Spec を見つけてからこの 6 を行い、新しい Spec を作らない
   - **利用者が回答した:** その指摘への回答であることを確かめて必要な修正を Spec に反映し、決定記録の「Spec レビュー」の節に回答・決め直しの有無・**利用者の判断**であることを書く
   - **利用者に留保された判断に当たらない:** Issue の目的・明示の制約・既存の根拠に照らして司令塔が決め、必要な修正を Spec に反映する。決定記録の「Spec レビュー」の節に答え・根拠・決め直しの有無・**司令塔の判断**であることを書く
   - **利用者に留保された判断で未回答:** 残った指摘と留保の根拠だけを示して利用者に尋ねる。未回答の項目が残る間は `decide` を実行しない

   全項目を決められたら、Spec と決定記録の更新を済ませてから、**同じレビューのディレクトリ**に `review_spec.py decide --review-dir <review_dir> --decisions <JSON>` を実行して決め直す（`redecision.json` に記録される）。決め直しは 1 つのレビューに 1 回だけで、全項目をもう一度扱い、`needs_judgment` を含めない。レビューの回数（上限 2 回）は使わない。`stop` の門は決め直しで開け、新しいレビューを依頼して開けようとしない。決め直しの `decide` が返した `next` に従い、`rereview` なら 3 から 2 回目の Spec レビューを依頼し、`plan` なら 7 の後片付けを経て writing-plans に進む（決定記録・PR 本文には、決め直しを経て進んだ結果と誰の判断かを事実どおりに書く）
7. **後片付け:** 外部 agent のレビュー（`retry` で作った再試行、`rerequest` で作った依頼し直し、`close` で閉じた記録を含む）ごとに、そのレビューの処理を終えたら（止まるときは停止の報告の前に）`review_spec.py cleanup --review-dir <review_dir>` を実行する。ただし、停止を確かめられず `close` で閉じられなかった記録は片付けない。元の失敗の記録と再試行・依頼し直しの記録は別の `review_dir` なので、それぞれについて実行する。終了コード 1 の残したもの（`retained`）は完全パスを最終報告（止まるときは停止の報告）に書き、force・`rm -rf` で消さない。診断が要るのに全試行分が保存されていないときや、成功していない試行の原因を分類できなかったとき（診断の `cause` が `unknown`）は、runner の出力先も消さずに `retained` に入る。出力の `preserved_commits` があれば、SHA と ref も最終報告（止まるときは停止の報告）に書く。`next: plan` で writing-plans に進むときは、`SESSION` に書いた JSON（中身は記録の場所に写されている）を消し、空になった `SESSION` を `rmdir` で消す。中身が残れば消さずに完全パスを報告する。止まるときは `SESSION` を残し、完全パスを報告する
