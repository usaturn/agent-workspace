# レビューの復旧と 2 回目の担当（issue-to-pr の 4 章の詳細）

`issue-to-pr` の `SKILL.md` の 4 章「異常停止の後のレビューの復旧」と「2 回目のレビューの担当」の詳細である。読む条件は `SKILL.md` のそれぞれの節の案内に従う。節名と手順の番号は、`SKILL.md` に書いていたときと同じである。

- `$SKILL_DIR` はスキルのルート（この `references/` の親）を指す。`$PARENT`・`LEDGER` など、この文書で定義していない変数は `SKILL.md` で決めた値を使う。
- 節名だけで指す「設計のレビュー」は `design-review.md`、「Spec のレビュー」は `spec-review.md`、「Plan のレビュー」は `plan-review.md` にある（どれもこのファイルと同じディレクトリ）。
- 「最終停止の条件」「条件 N」の番号と (a)〜(g) の分類は、`.agents/recoverable-failures.md` のものである。

## 異常停止の後のレビューの復旧

分類は `.agents/recoverable-failures.md` の (g) に従う。設計レビュー・Spec レビュー・Plan レビューの `review.json` が無い記録と、次に定義する**停止未確認の記録**を対象とする。Plan レビューは外部の担当なら `review_plan.py close`、`self` なら `review_plan.py submit` を使う。復旧・再依頼ができないときは「Plan のレビュー」の 5・10・13 に従い、担当の失敗と、停止や監査を確かめられない場合を分ける。

**`recorded: false` を受けたときは先に処理する:** `review`・`retry`・`rerequest`・`submit`・`close` がこの出力を返したら、`review.json` を保存できていない。出力の JSON を `SESSION` の下に保全し、`review_dir` の容量・権限をこの run で直せるか確かめて直す。元の出力が失われ、所見を取り戻せないなら、残った成果を保全して止まる（最終停止の条件 3）。Plan レビューでは、結果が読めないだけで停止・所有・監査などの安全を確認できる場合は「Plan のレビュー」の 10 に従う。

- 外部の担当への依頼なら、下の 1〜3 の `close` で停止を確かめる。失敗した操作が `close` なら、まず `close.json` の有無と内容を確かめ、無ければ `close` をやり直す。読める停止済みの `close.json` があっても `review.json` が無ければ、下の 1 のとおり記録を補う。`self` の `submit` なら `close` も新しい `review` も出さず、保存先を直して同じ記録に同じ結果を `submit` し直す。
- 外部の担当では、`cleanup` や再依頼より先に、`close` が補った記録を保全した出力と照合する。元の `reasons`・`outside_changes`・試行の状態と停止確認・機微な領域や拒否された操作の有無・診断の原因と保全先を読み、`response_unsaved` 以外の原因があればその原因に対応する `failure` の手順に従う。補った記録が一般的な異常終了だけを示していても、元の監査や権限の所見を停止確認で代えない。照合後は該当するレビューの 3 の結果の扱いに戻る。

**今の分類を読む:** `failure` が無い失敗の記録や、`close`・`repair`・後続のレビューで分類が変わり得る記録は、該当する helper（`review_design.py`・`review_spec.py`・`review_plan.py`）の `explain --review-dir <review_dir>` で読む。`explain` は記録を書き換えず runner も起動しない（wrapper は不要）。停止を確かめたら、後片付けや「閉じた後の依頼」に進む前に残る原因と操作を照合し、元の所見も含めて未解消の条件を飛ばさない。形式の不備は該当する `recovery` の行で扱う。

停止未確認の記録とは、`review.json` があり、停止を確かめた `close.json`（読めて `check.state` が `stopped`）が無く、次のいずれかに当たる記録を指す。読めない `close.json` は停止の根拠にしない。

- `review.json` の `stop_unconfirmed` が空でない。
- 外部レビューの `batch` が `null` で `request.json` の `owner` が `null` でなく、runner の出力先の直下にあるいずれかのディレクトリの下に `attempt-<n>/` があるか、出力先を読めず試行が無いと確かめられない。

`batch: null` でも、試行のディレクトリが無いと確かめられた記録や、`owner` の無い古い記録は、`stop_unconfirmed` が空なら `failed` として扱う。

1. **閉じる:** 外部の担当の記録には、その種類のレビューの 3 の `close` を実行する。`state: closed`（終了コード 0）かつ `check.state: stopped` なら、7 の `cleanup` を実行する。読める `close.json` に `check.state: stopped` があっても `review.json` が無ければ、`close` をやり直して結果を補う。両方そろっていれば `close` は繰り返さない。`close` は記録だけを書き、runner を起動せず、試行を片付けない。出力は `state`・`kind`・`review_dir`・`check`・`kept`・`wrote_result`・`reason` を持つ 1 つの JSON である。閉じた失敗はレビューの完了・採否として数えない。
2. **待つ:** `state: running`（終了コード 1）なら、`monitoring-long-tasks` で `request.json` の `created_at` + 役割の `deadline_seconds` + 5 分を上限に 1 回だけ待ち、`close` をやり直す。既に期限を過ぎていれば待たずにやり直す。停止を確かめられなければ止まる。経過時間を停止の根拠にしない。担当のプロセスを強制終了しない。
3. **止まる:** `state: unknown`（終了コード 1）なら、待ってやり直さずに止まる。`request.json` に `owner` が無く runner の `runner.json` も無い古い記録、PID 名前空間が違う、同じ利用者のプロセスの環境を読めない、起動した記録の runner の出力先が消された、などが理由になる。`running` が解消しない場合も含め、`reason`・記録の完全パス・`close` の出力を報告する。終了コード 2 のときは、結果の無い `self` の記録なら 4 に進み、それ以外は止まって拒否の理由・記録の完全パス・`close` の出力を報告する。停止を確かめられない間は、`cleanup`・新しいレビュー・builder check・`decide` に進まない。Plan レビューも停止未確認のまま見送らない。
4. **`self` の場合:** 結果の無い `self` の記録は `close` せず、司令塔が `prompt.txt` を読んで、その種類のレビューの 3 の `submit` で結果を提出する。新しいレビューを起動しない。

**閉じた後の依頼:** `close` が停止を確かめた記録と、Spec レビューの `kind: broken_repair` で閉じた記録が対象になる。対象は、同じ Spec（Plan レビューでは同じ Plan）・同じ種類のレビューで、`request.json` の `round` が同じ記録のうち最後のもの。Plan の採用による再確認は `plan_review_dir` が同じ記録の中で照合する。通常のレビューは同キーが無い記録を使う。閉じた記録の後に同じ回の記録が続いていれば復旧済みとして対象から外し、再開では `SKILL.md` の 4 章「連鎖で引き継いだ再開」の項目 2 の「採否の記録」から読み直す（Plan レビューは「Plan のレビュー」の 13 に戻る）。1 回目の閉じた記録を理由に 2 回目を依頼し直さない。既存の門・オプションを照合し、対象の回の依頼ができるときだけ、`cleanup` の後に中断した操作を同じ担当でやり直す。再開の run で利用者が担当を指定し直した場合は、この run の指定を使い、2 回目は「2 回目のレビューの担当」にも従う。

- **この run の依頼の見分け方:** この run で呼んだ `review`・`retry`・`rerequest` の出力にある `review_dir` を使う。外部レビューが結果を返さなかった場合は、その呼び出しに渡したこの run 専用の `--runner-dir` の完全パスが `request.json` の `runner_dir` に一致する記録を使う。Spec と HEAD の一致だけではこの run の依頼とみなさない。

次の 2 つの箇条は、`close` で停止を確かめた記録（`close.json` の `check.state` が `stopped`）にだけ適用する。

- この run が出した依頼で、閉じた記録の `spec_sha256` と `request.revision` が今の Spec と作業 worktree の HEAD に一致し、`retry_of` があれば、`retry_of` が指す元の記録に `retry` を実行する。閉じた記録自体に `retry` を掛けない。新しい `review` は `use retry` で拒否される。
- `retry_of` が無い、前回までの run の記録である、または Spec か HEAD が変わったなら、今の依頼で新しい `review` を実行する。`rerequest_of` があるときも `rerequest` は使ったものとし、繰り返さない。`retry`・`review` はそれぞれの手順で新しい runner の出力先を使う。Plan レビューでは `spec_sha256` は組の識別子なので、Plan・Spec の両方が依頼時の版かを確かめる。どちらかが変わっていれば元の依頼に `retry` しない。
- **上限の照合:** `close` の後の依頼し直しは、この run 内で 1 つのレビューの回につき 1 回。前回までの台帳は探さない。この run の `LEDGER` にある `g:spec-review:closed`（Spec レビュー）・`g:design-review:closed`（設計レビュー）・`g:plan-review:closed`（Plan レビュー）のうち該当する `signature` の記録を読み、`phase` が指す閉じた記録の `request.json` を読み、`request.spec_path` が同じファイル（Plan レビューでは Plan、それ以外は Spec）を指し、`round` と `plan_review_dir` が今回の対象と一致すれば、上限に達したと判断する（通常のレビューでは双方に `plan_review_dir` が無いことを確かめる）。版が変わっても同じファイルなら数える。`review-<k>` の連番や `issue_budget.py show` の `retry_limit_reached` では判定しない（`signature` に回は含まれない）。run をまたいだ繰り返しは `SKILL.md` の 4 章「実行記録の準備」の「再開の予算と `resumes`」に従い、Issue 全体の予算をリセットしない。
- この run で上限に達した後に同じ回でまた結果が無い、停止未確認、または `repair.json` が読めない記録が残ったら、`close` で閉じ、閉じられれば `cleanup` して止まる。上限に達していないと確かめられないときも依頼し直さず止まる。上限内で依頼し直す直前に `"$PARENT/.agents/scripts/issue_budget.py" mark --ledger "$LEDGER" --event failure --failure-class reliability --signature <signature> --phase <閉じたレビューの記録の完全パス>` を実行する。台帳に記録できなければ依頼し直さず止まる。Plan レビューでは、停止・所有・監査などの安全を確認できているなら、上限に達した場合や上限内の依頼を裏付けられない場合は、依頼し直さず「Plan のレビュー」の 10 で見送る。
- `kind: broken_repair` で閉じた Spec レビューは `check` が `null` なので、停止確認の手順ではなく「Spec のレビュー」の 3 の「読めない `repair.json` の対処」に従う。`close` の後に新しい `review` を出すときも、対象と上限の判定は同じである。

## 2 回目のレビューの担当

Plan の採用による先行工程の再確認には「Plan のレビュー」の 7 を使う。

設計の再確認（`continue` で `recheck` が真）、Spec と Plan の再レビュー（`rereview`）では、この run の `check` の `assignment` を、同じ種類で採否を記録した最後のレビューの `request.json` の `assignment` と比べる。`--design-review`・`--spec-review`・`--plan-review` のうち必要なオプションが無ければ、新しいレビューは依頼せず、理由と必要なオプションを報告して止まる（最終停止の条件 4）。利用者の指定と設定の範囲で 2 回目を依頼できず、builder check や別の担当で代えると指定の読み替えになるためである。ただし Plan レビューでは、指定が無い場合も下の割り当ての食い違いで依頼できない場合も、司令塔が 1 回目の反映を確かめてから「Plan のレビュー」の 10 で 2 回目を見送る（`cause: second_round_unavailable`）。指定や確認を求めて止まらない。

- `assignment` が同じなら、そのまま 2 回目を依頼する。`--assignment-change-reason` は付けない。
- この run のオプションに利用者が別の担当を指定し、`agents` がそのレビューと違うなら、`review` に `--assignment-change-reason "<利用者が担当を変えた理由>"` を付ける。利用者の指定を根拠として書き、不明な動機は推測しない。helper は `assignment_change` に前の割り当てと理由を記録し、要約にも出す。決定記録には前の担当・今の担当・理由を書く。
- `agents` が同じで `fallback` だけ違うときは、理由を付けても拒否されるので止まって食い違いを報告する（最終停止の条件 4）。利用者の指定と設定の範囲で 2 回目を依頼できず、builder check や別の担当で代えると指定の読み替えになるためである。
- 司令塔が別の担当を選ばない。
- 1 回目には `--assignment-change-reason` を付けない。
- `retry`・`rerequest` は元の担当のままで、記録済みの `assignment_change` を引き継ぐ。
- レビューの回数の上限は変えない。
