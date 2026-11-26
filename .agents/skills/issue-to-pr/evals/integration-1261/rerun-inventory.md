# 停止理由と継続手順の照合（やり直し）

対象は `afa8ae47e9d6979a60dd2268f41b6c54373ade29`（評価用 commit）。`main` の `0994f21c` に、評価ハーネスの P1 と `review-fix-planning/references/execution.md` の 1 段落を足しただけで、helper とテストは `0994f21c` と同じである。1 回目の照合は対象 `61503c97` の [`inventory-1261.md`](../inventory-1261.md) にあり、変えない。付録の起点は `8d5276e8`。行番号は対象版のもの。[親の付録](https://github.com/usaturn/agent-workspace/issues/1242#issuecomment-7074184076)

2026-11-26 の訂正では、記録だけを `34588b79` と照合した。実測の版と観測（回答・ハーネスの実行結果）は変えず、取り直していない。以下では PR #1393 当時の結果と、今回の静的照合を分けて書く。

「実測」は評価用 commit の隔離環境で実行して確かめたもの、「静的」はコードと手順を読んで確かめたもの（実行回数に数えない）。実行した記録は [rerun-e2e.json](rerun-e2e.json)・[rerun-handoff.json](rerun-handoff.json)・[rerun-primary.json](rerun-primary.json)・[rerun-supplement.json](rerun-supplement.json) にある。記録の GitHub の URL・番号は偽の gh のデータである（各 JSON の冒頭の `scope`）。

## 付録と子別の対応表

親の付録の 224 件は、1 回目に[親の担当表](https://github.com/usaturn/agent-workspace/issues/1242)の割当範囲を展開して子別に割り当て、全件が担当の 9 列の表にあることを確かめた（割当の重複・未割当・付録外の割当は各 0 件）。今回、その 18 表は、#1355 が B-74f（`loop-cycle-end.md`）と B-20b（`loop-run-state.md`）の各 1 行を今の実装に合わせて更新した以外は変わっていない。割当の照合は 1 回目のまま成り立つ。追補の 4 表（#1352〜#1355）は付録の割当を持たず、付録外の追加識別名だけを足す。

| 子の対応表 | 割当・記載（一致） | 9 列の行数 | 付録外の追加識別名 | 1 回目からの変更 |
|---|---:|---:|---:|---|
| [entry-base](../stop-recovery-1242/entry-base.md) | 14 | 42 | 2 | なし |
| [fix-finalize](../stop-recovery-1242/fix-finalize.md) | 10 | 63 | 6 | なし |
| [fix-roles-report-recover](../stop-recovery-1242/fix-roles-report-recover.md) | 0 | 14 | 14 | 追補（#1352〜#1355）で新設。行はすべて付録外の追加識別名 |
| [fix-roles-result](../stop-recovery-1242/fix-roles-result.md) | 11 | 24 | 4 | なし |
| [fix-roles-setup](../stop-recovery-1242/fix-roles-setup.md) | 14 | 66 | 4 | なし |
| [fix-roles-setup-followup](../stop-recovery-1242/fix-roles-setup-followup.md) | 0 | 6 | 6 | 追補（#1352〜#1355）で新設。行はすべて付録外の追加識別名 |
| [loop-base-conflict](../stop-recovery-1242/loop-base-conflict.md) | 7 | 36 | 6 | なし |
| [loop-cycle-end](../stop-recovery-1242/loop-cycle-end.md) | 9 | 35 | 8 | B-74f の 1 行を #1355 が更新 |
| [loop-finalize-followup](../stop-recovery-1242/loop-finalize-followup.md) | 0 | 7 | 7 | 追補（#1352〜#1355）で新設。行はすべて付録外の追加識別名 |
| [loop-review-recover](../stop-recovery-1242/loop-review-recover.md) | 24 | 33 | 5 | なし |
| [loop-review-supplement](../stop-recovery-1242/loop-review-supplement.md) | 22 | 47 | 3 | なし |
| [loop-run-state](../stop-recovery-1242/loop-run-state.md) | 25 | 53 | 6 | B-20b の 1 行を #1355 が更新 |
| [pr-review-complete](../stop-recovery-1242/pr-review-complete.md) | 7 | 62 | 25 | なし |
| [resume-finish](../stop-recovery-1242/resume-finish.md) | 6 | 15 | 4 | なし |
| [review-attempt](../stop-recovery-1242/review-attempt.md) | 14 | 32 | 7 | なし |
| [review-evidence-match](../stop-recovery-1242/review-evidence-match.md) | 0 | 5 | 5 | 追補（#1352〜#1355）で新設。行はすべて付録外の追加識別名 |
| [review-flow](../stop-recovery-1242/review-flow.md) | 12 | 34 | 6 | なし |
| [review-format](../stop-recovery-1242/review-format.md) | 13 | 30 | 4 | なし |
| [runner-result](../stop-recovery-1242/runner-result.md) | 9 | 32 | 3 | なし |
| [task-flow](../stop-recovery-1242/task-flow.md) | 12 | 71 | 13 | なし |
| [task-result](../stop-recovery-1242/task-result.md) | 3 | 10 | 2 | なし |
| [verify-accept](../stop-recovery-1242/verify-accept.md) | 12 | 47 | 10 | なし |
| **合計** | **224** | **764** | **150** | |

付録外の追加識別名は、1 回目の 118 件に追補の 32 件を足した 150 件である。9 列の各記載欄が空欄や「対象外」だけの行は、22 表の 764 行（1 回目の 18 表 732 行と追補 4 表 32 行）で 0 件。行の存在と欄の有無を調べた件数で、各行で実際に復旧できるかは、以下の照合と通しの実行で別に評価する。空欄が 0 であることだけでは、親の目標「100%」を達成したことにはならない。[今回の集計と判定](#目標100の読み方と判定)では、記載が実際の経路に合うかも扱う。

### 追補の 4 表の行の中身

PR #1393 では、追補 4 表の 32 行を、表が行番号を確かめた実装の commit から評価用 commit までの差分で読み直した。`fix-roles-report-recover` は、表の行番号が `e72b2844` の版と合わず `f2219c0f` の版と一致したので、基準を `f2219c0f` に替えた。

| 表 | 差分の基準 | 差分なし | 今の版と合う | 合わない |
|---|---|---:|---:|---:|
| [review-evidence-match](../stop-recovery-1242/review-evidence-match.md) | `f524807d` | 4 | 0 | 1 |
| [fix-roles-report-recover](../stop-recovery-1242/fix-roles-report-recover.md) | `f2219c0f`（表の元の起点は `e72b2844`） | 13 | 1 | 0 |
| [fix-roles-setup-followup](../stop-recovery-1242/fix-roles-setup-followup.md) | `477ae16b`（-1 の行だけ `6bba9143` 以降） | 5 | 1 | 0 |
| [loop-finalize-followup](../stop-recovery-1242/loop-finalize-followup.md) | `456b4214` | 4 | 3 | 0 |
| **合計** | | **26** | **5** | **1** |

以下は PR #1393 時点の記録。今回の訂正は [summary.md の追補](../stop-recovery-1242/summary.md#子の対応表への追補)と[食い違いの突き合わせ](#既に分かっていた食い違いの突き合わせ2026-11-26)にある。合わない 1 行は [review-evidence-match-4](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/issue-to-pr/evals/stop-recovery-1242/review-evidence-match.md?plain=1#L24) である。「復旧の主体と手順」の呼び出し側の記述が古い。表は「`loop.py`・`run_roles.py` が `validate_accepted` に置き換える（この子では変更しない）」と書くが、今は `loop.py` の通常の受け取りが `validate_accepted` を呼び（[loop.py:2447](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/pr-review-fix-loop/scripts/loop.py#L2447)）、`run_roles.py` も通常（[run_roles.py:1549](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/review-fix-planning/scripts/run_roles.py#L1549)）と出し直し（[run_roles.py:2772](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/review-fix-planning/scripts/run_roles.py#L2772)）で呼ぶ。agy の必須照合の条件・継続条件・終了理由は今の版でも成り立つ。`loop.py` の回収経路（出し直し・旧形式）の配線は未実施で、`loop-finalize-followup-7` の持ち越しと同じ状態である。

## 形式以外の17分類

`0994f21c..34588b79` で、下表の A-9b が根拠とする既存 PR の案内が変わったので読み直した。他の 16 行の根拠は変わらず、PR #1393 の判定を引き継ぐ。`loop.py` の位置の移動、`cycle-end` の別の入力（planning.json）への検査追加、base 取り込みの後段の検査追加は、B-69・B-74a・B-84c が扱う条件を変えない。

PR #1393 では 1 回目と同じ 17 行を選び、子の表・実装上の診断・司令塔の手順の今の版を読み直した。14 件は参照先に差分がなく（行は移動しただけのものを含む）、3 件は変更があっても判断が今の版に合い、合わない件は 0 件である。ここでの 17 件は静的照合の件数で、通しの実行で観測した件数とは別に集計する。1 回目の判断の文は[1 回目の表](../inventory-1261.md#形式以外の17分類)にある。

| 親の分類 | 子の対応表 | 判定（特記以外は PR #1393） | 参照先 |
|---|---|---|---|
| 利用者の指定・設定 | [A-1b](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/issue-to-pr/evals/stop-recovery-1242/entry-base.md?plain=1#L20) | **今の版と合う**。entry-base.md:20 と resolve_issue.py の parse_input は差分なし。司令塔の行は本文が同じだが、直後に司令塔の登録の拒否の項目（SKILL.md:247。写し違いなら直して同じ検査をやり直し、未登録は条件 4 で止まる）が加わった。判断（写し違いだけ直す、指定どおりで起動できなければ副作用の前で止める）と矛盾せず、対象を広げただけ。 | [診断](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/issue-to-pr/scripts/resolve_issue.py#L95)・[司令塔](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/issue-to-pr/SKILL.md?plain=1#L246) |
| 司令塔の入力・引数・記録 | [B-69](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/issue-to-pr/evals/stop-recovery-1242/loop-cycle-end.md?plain=1#L19) | **差分なし**。loop.py の _cycle_end_record は差分なし（行は移動のみ）。 | [診断](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/pr-review-fix-loop/scripts/loop.py#L3739)・[司令塔](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/pr-review-fix-loop/SKILL.md?plain=1#L128) |
| 他者の状態 | [A-9b](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/issue-to-pr/evals/stop-recovery-1242/entry-base.md?plain=1#L28) | **2026-11-26 に読み直して追補。** PR #1393 時点は差分なし。 | [診断](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/issue-followup-after-merge/scripts/followup.py#L950)・[司令塔](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/issue-to-pr/SKILL.md?plain=1#L251)（PR #1393）。 `issue-to-pr/SKILL.md:213` は、同じリポジトリの PR なら base によらずループを案内する。`survey` の取り直しと二重着手を避ける判断は `:251` のまま。 |
| 監査不能・範囲外変更・隔離 | [A-24a](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/issue-to-pr/evals/stop-recovery-1242/review-attempt.md?plain=1#L32) | **差分なし**。review_spec.py の _failure_plan は差分なし（行は移動のみ）。 | [診断](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/issue-to-pr/scripts/review_spec.py#L3583)・[司令塔](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/issue-to-pr/SKILL.md?plain=1#L738) |
| 人の認証・承認・権限 | [A-21a](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/issue-to-pr/evals/stop-recovery-1242/review-attempt.md?plain=1#L24) | **差分なし**。 | [診断](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/issue-to-pr/scripts/review_spec.py#L3471)・[司令塔](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/issue-to-pr/SKILL.md?plain=1#L739) |
| 秘密情報 | [A-63](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/issue-to-pr/evals/stop-recovery-1242/task-flow.md?plain=1#L48) | **差分なし**。implement_task.py の _blockers は差分なし（行は移動のみ）。 | [診断](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/issue-to-pr/scripts/implement_task.py#L1105)・[司令塔](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/issue-to-pr/SKILL.md?plain=1#L952) |
| 担当・資源の停止未確認 | [A-53a](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/issue-to-pr/evals/stop-recovery-1242/review-attempt.md?plain=1#L43) | **差分なし**。review_spec.py の _failure_causes は差分なし。 | [診断](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/issue-to-pr/scripts/review_spec.py#L3320)・[司令塔](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/issue-to-pr/SKILL.md?plain=1#L652) |
| 担当・司令塔の作業未完了 | [A-22](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/issue-to-pr/evals/stop-recovery-1242/review-attempt.md?plain=1#L31) | **差分なし**。 | [診断](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/issue-to-pr/scripts/review_spec.py#L3603)・[司令塔](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/issue-to-pr/SKILL.md?plain=1#L738) |
| 一時的な担当の失敗 | [A-20a](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/issue-to-pr/evals/stop-recovery-1242/review-attempt.md?plain=1#L21) | **差分なし**。 | [診断](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/issue-to-pr/scripts/review_spec.py#L3610)・[司令塔](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/issue-to-pr/SKILL.md?plain=1#L739) |
| 記録・照合の不整合 | [A-13c](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/issue-to-pr/evals/stop-recovery-1242/entry-base.md?plain=1#L39) | **差分なし**。resume_check.py の _run_check は差分なし。 | [診断](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/issue-to-pr/scripts/resume_check.py#L813)・[司令塔](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/issue-to-pr/SKILL.md?plain=1#L260) |
| Spec・入力の変化 | [A-23](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/issue-to-pr/evals/stop-recovery-1242/review-flow.md?plain=1#L15) | **差分なし**。 | [診断](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/issue-to-pr/scripts/review_spec.py#L3596)・[司令塔](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/issue-to-pr/SKILL.md?plain=1#L738) |
| base・branch・worktree・Git | [A-15a](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/issue-to-pr/evals/stop-recovery-1242/entry-base.md?plain=1#L49) | **差分なし**。 | [診断](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/issue-to-pr/scripts/base_info.py#L866)・[司令塔](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/issue-to-pr/SKILL.md?plain=1#L264) |
| 回数・サイクル・予算の上限 | [B-13](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/issue-to-pr/evals/stop-recovery-1242/loop-run-state.md?plain=1#L42) | **今の版と合う**。cycle_begin の上限の判定が options.max_cycles の単純な比較から _limit_reached・_judged_limit（launch がある run は起動全体の消費で判定）に変わり、理由に延長の有無が付く。SKILL.md:156 も同じ内容に更新済み。構造修正を push した省略起動に限り 1 回だけ 5 に延びる仕組みが加わったが、判断（保存された上限と使用数を照合する、枠を使い切った run を閉じる、作り直しで上限を更新しない: 作り直しは元の指定のまま）は成り立つ。 | [診断](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/pr-review-fix-loop/scripts/loop.py#L3120)・[司令塔](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/pr-review-fix-loop/SKILL.md?plain=1#L156) |
| 検証失敗 | [A-72a](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/issue-to-pr/evals/stop-recovery-1242/resume-finish.md?plain=1#L18) | **差分なし**。verify-devenv.sh は差分なし。 | [正式検証](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/scripts/ci/verify-devenv.sh#L1)・[司令塔](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/issue-to-pr/SKILL.md?plain=1#L1155) |
| GitHub・runner・後処理の失敗 | [B-74a](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/issue-to-pr/evals/stop-recovery-1242/loop-cycle-end.md?plain=1#L33) | **差分なし**。loop.py の _finalize_pending_kind は差分なし（行は移動のみ）。 | [診断](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/pr-review-fix-loop/scripts/loop.py#L3345)・[司令塔](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/pr-review-fix-loop/SKILL.md?plain=1#L137) |
| ループの状態・順序違反 | [B-12a](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/issue-to-pr/evals/stop-recovery-1242/loop-run-state.md?plain=1#L40) | **今の版と合う**。cycle_begin の先頭で _complete_pending_cycle_end（未完了の cycle-end の保存を、run.json だけで完了する）を呼ぶようになった。判断（新しいサイクルの前に状態とロックを確認する、途中なら案内された次操作へ、終了済みなら二重に開始しない）は成り立つ。SKILL.md:199 は差分なし。 | [診断](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/pr-review-fix-loop/scripts/loop.py#L3120)・[司令塔](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/pr-review-fix-loop/SKILL.md?plain=1#L199) |
| 委任の範囲・明示禁止 | [B-84c](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/issue-to-pr/evals/stop-recovery-1242/loop-base-conflict.md?plain=1#L21) | **差分なし**。 | [競合の入口](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/pr-review-fix-loop/references/base-conflict.md?plain=1#L13)・[司令塔](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/pr-review-fix-loop/references/base-conflict.md?plain=1#L15) |

## #1232 の9行

`0994f21c..34588b79` で、下表の L3 が根拠とする作り直しの手順は変わったので読み直した。他の 8 行の参照先は変更がなく、PR #1393 の判定を引き継ぐ。

PR #1393 では 1 回目の判定（「一致」5 行、「旧来の一律停止の対象外」4 行）を、参照先の今の版で読み直した。参照先の差分なし 8 行、今の版と合う 1 行（L3）で、1 回目の判定はそのまま成り立つ。[旧表を収録した PR #1178](https://github.com/usaturn/agent-workspace/pull/1178)・[照合の手順と変更前の判定](../autonomy-eval-1169.md#棚卸しの表と今の規則の照合)

| 旧表の行 | 1 回目の判定 | 判定（特記以外は PR #1393） | 参照先と変更 |
|---|---|---|---|
| E11 | 一致 | **差分なし** | [SKILL.md:258](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/issue-to-pr/SKILL.md?plain=1#L258)　行は 10 行下に移動しただけで本文は同じ。 |
| W1 | 一致 | **差分なし** | [SKILL.md:330](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/issue-to-pr/SKILL.md?plain=1#L330)　差分なし（移動のみ）。 |
| W2 | 一致 | **差分なし** | [SKILL.md:339](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/issue-to-pr/SKILL.md?plain=1#L339)　差分なし（移動のみ）。 |
| W3 | 停止対象外 | **差分なし** | [SKILL.md:313](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/issue-to-pr/SKILL.md?plain=1#L313)　差分なし（移動のみ）。 |
| S8 | 一致 | **差分なし** | [SKILL.md:745](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/issue-to-pr/SKILL.md?plain=1#L745)・[SKILL.md:872](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/issue-to-pr/SKILL.md?plain=1#L872)　現行手順・関連手順とも差分なし（移動のみ）。 |
| V2 | 停止対象外 | **差分なし** | [recoverable-failures.md:183](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/recoverable-failures.md?plain=1#L183)　差分なし。recoverable-failures.md の変更は 166 行目（#1354 の準備だけで止まった試行の例外）だけ。 |
| L2 | 停止対象外 | **差分なし** | [SKILL.md:85](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/pr-review-fix-loop/SKILL.md?plain=1#L85)・[SKILL.md:216](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/pr-review-fix-loop/SKILL.md?plain=1#L216)　引用した 2 行は本文が同じで移動のみ。近くの『レビュー・修復の中断／停止未確認』の項目（217 行目）は書き換わったが、L2 の判断（受理 0 件で手段が尽きたとき理由と保全先を記録して閉じる）は 216 行目の項目で、変わっていない。 |
| L3 | 停止対象外 | **2026-11-26 に読み直して判定を維持。** PR #1393 時点も当時の版と合う。 | [SKILL.md:164](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/pr-review-fix-loop/SKILL.md?plain=1#L164)・[SKILL.md:187](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/pr-review-fix-loop/SKILL.md?plain=1#L187)・[SKILL.md:1319](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/issue-to-pr/SKILL.md?plain=1#L1319)　引用した 2 行（164 行目の見出しと issue-to-pr:1319）は本文が同じで移動のみ。同じ節の『同じ起動の中での作り直し』（187 行目）に、作り直す前に前の run の finalize の結果と試行の記録を読み、投稿の成否が不明で一覧にも無ければ作り直さない（条件 3）という確認が加わった。HEAD の移動そのものは一律停止でなく、出所・安定・残枠を確かめて作り直す、という判定は成り立つ。この追加の確認で停止するのは投稿の成否を確認できない場合。2026-11-26 の照合では、`issue-to-pr/SKILL.md:1258–1260,1283–1284` が `--merge-into "$BASE"` の引き継ぎと `start` の出力の照合を追加した。写し違いなら該当の run を閉じて正しい照合先で始め直す。照合先や帰属を確かめられない場合は進まないが、HEAD の移動だけで一律に止めないという判定は変わらない。 |
| s6/s7 | 一致 | **差分なし** | [SKILL.md:89](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/pr-review-fix-loop/SKILL.md?plain=1#L89)・[SKILL.md:96](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/pr-review-fix-loop/SKILL.md?plain=1#L96)　引用した 2 行は本文が同じで移動のみ。数行上に、司令塔自身の自己レビューの成果には成功の実行記録（runner 欄なし）が必要で無ければ止める、という項目（82 行目）が加わったが、『未照合の成果が入力に残れば停止する』と同じ方向で判定は変わらない。 |

## 先行の子から引き継いだ受け取りの条件

各行を、1 回目と比較できる実測、追補の経路の実測、静的照合に分けて書く（実測は「実行した」、静的は実行回数に数えない）。既存テスト 8 件（評価用 commit と同じ helper・テスト）を実行し、8 件すべて合格した（5.5 秒）。[#1256 の申し送り](https://github.com/usaturn/agent-workspace/issues/1242#issuecomment-7084531529)・[#1257 の申し送り](https://github.com/usaturn/agent-workspace/issues/1261#issuecomment-7089920191)。3 ケースと M-1 の値は [rerun-handoff.json](rerun-handoff.json) にある。

観測・当時の静的照合は PR #1393 の記録を引き継ぐ。現在の扱いは [#1242 の判断](https://github.com/usaturn/agent-workspace/issues/1242#issuecomment-7184503658)を反映した。再検討する条件とそのときの対応は [summary.md の申し送り](../stop-recovery-1242/summary.md#先行の申し送りと未達の扱い)にある。

| 項目 | PR #1393 の観測・静的照合 | 現在の扱い |
|---|---|---|
| #1251 固定した版と保存済みレビュー | 静的。helper の commit を実行記録（`runs/*.json`）に記録する経路は、今も実装されていない（実行記録のキーに commit 欄が無い）。[表の行](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/issue-to-pr/evals/stop-recovery-1242/review-evidence-match.md?plain=1#L25)・[実行記録の保存](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/pr-review/scripts/review_run.py#L248-L258)・[helper の仕様](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/review-findings.md?plain=1#L262-L375) | **対応不要（判断 3）。** helper の版を残す案（`.agents/scripts/review_findings.py`・`.agents/review-findings.md`）は停止を減らす変更ではない。 |
| #1256 M-1 完全な payload | 追補の経路の実測: [`test_complete_payload_pointing_at_another_attempts_artifacts_is_rejected`](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/pr-review/tests/test_review_run.py#L1595) 合格（別の試行の成果を指す完全な payload は拒否）。静的: [`supplement_payload`](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/pr-review/scripts/review_identity.py#L1265) が同じ試行の実行記録と成果 2 件を照合し（#1352）、通常の受け取りは [`validate_accepted`](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/pr-review/scripts/review_identity.py#L1670) に置き換わった（#1355） | **解消**（helper 単位）。なし |
| C-17b・C-21c agy の報告だけの出し直し | 追補の経路の実測: [`test_reemitted_report_launches_the_reviewer_once_and_keeps_one_reservation`](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/review-fix-planning/tests/test_run_roles.py#L1311) 合格（agy の自己レビュー、`crash_after_save`・終了コード 0。担当の起動は元の 1 回と出し直しの 1 回、予約は 1 件、2 回目の出し直しは拒否）。静的: 受理の後、次の計画の入口の [`runner_success_identity`](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/scripts/review_source_identity.py#L52-L77) が、runner の試行の `success`・終了コード 0・停止確認を求める。元の試行（`response_failed`）では `None` になる。出し直しの成果は計画の前で止まる（最終停止の条件 5）。出し直しの受理は [`reemit_report`](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/review-fix-planning/scripts/run_roles.py#L2431) | **今は対応しない（判断 1）。** `run_roles.py` の受理までは通るが、`review_source_identity.py` は出し直しの記録を根拠に使わない。当面は agy を外部の自己レビュー担当に割り当てない（`inspect` には使える）。 |
| C-17c 外部 fix-check の結果 | 1 回目と比較できる実測: 1 回目の入力（偽担当が定型文だけを標準出力に書き、保存ファイルなし）を隔離して再現した。`batch` は `partial_success`、試行 1 回（`response_failed`・終了コード 0・停止確認済み）、保存結果なし（`no saved result`）、`accept` は `AcceptError`（`batch state is failed, not success`）、`verified` の出力先なし。1 回目と同じで、担当が確認をしていないので拒否は正しい。追補の経路の実測: [`test_saved_fix_check_result_with_a_runner_secret_is_never_accepted`](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/review-fix-planning/tests/test_run_roles.py#L1559)（秘密なしの保存結果は受理、秘密ありは拒否）と [`test_accept_refuses_a_saved_result_bound_to_another_request`](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/review-verify/tests/test_dispatch.py#L587) が合格。受け取りは [`evaluate_saved_candidate`](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/review-verify/scripts/dispatch.py#L915) | **解消**（保存してから最終応答を失った場合の受け取り。helper 単位）。なし |
| C-25b 後片付けだけの失敗 | 1 回目と比較できる実測: [`test_external_self_review_failure_is_not_recovered_or_handed_to_self`](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/review-fix-planning/tests/test_run_roles.py#L1212) 合格（保存後に後片付けが失敗し JSON を返さない外部 self-review は受け付けない。1 回目と同じく拒否）。追補の経路の実測: 現行形式の complete は [`test_complete_keeps_the_saved_review_successful_when_cleanup_fails`](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/pr-review/tests/test_review_run.py#L678) 合格。静的: 旧形式の受け取り [`match_legacy_saved_review`](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/pr-review/scripts/review_identity.py#L738) を呼ぶ箇所は、定義以外に無い | **対応不要（判断 2・7）。** 現行の helper は旧形式を作らないため、`run_roles.py`・`loop.py` には配線しない。配線の前提だった #1352 の 3 件（照合時のハッシュの保持、旧形式の `retained_paths` とセッションの照合、回収の照合での依頼 SHA-256 の正規化）も現在の残作業にしない。 |
| #1257 の起動・所有（C-18c・M-2・C-28・ROUND_DIR の作成の記録） | 静的。#1354 が追補の表 [fix-roles-setup-followup](../stop-recovery-1242/fix-roles-setup-followup.md) で扱い、6 行は今の版と差分なし（5 行）または合う（1 行）。合う 1 行（`fix-roles-setup-followup-1`）は、作成の記録を `verified/round-dirs/<名前>.json` として 1 ファイルずつ `mv -n` で公開する形に変わったことを述べる行である。参照: [準備だけで止まった試行の判定](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/review-fix-planning/scripts/run_roles.py#L1046)・[回収の対象](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/review-fix-planning/scripts/run_roles.py#L1393)・[停止未確認の資源の保全](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/review-fix-planning/scripts/cleanup_roles.py#L269-L278)・[作成の記録](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/review-fix-planning/SKILL.md?plain=1#L42-L57)。通しの実測は無い | **対応不要（判断 4・7）。** [#1354 の申し送り](https://github.com/usaturn/agent-workspace/issues/1242#issuecomment-7162186940)の停止未確認の診断、`mv -nT`、既存 run の `owner_id: null` は対応不要。成果の保存先は別に定めているので、停止確認済みの試行の ignored ファイルを消しうる [`remove_attempts`](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/issue-to-pr/scripts/implement_task.py#L3186) も変えない。 |

測れていない条件（限界）: 停止未確認の担当の通しでの注入（既存テストの [`test_unconfirmed_stop_holds_the_lock_until_operator_recovery`](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/pr-review-fix-loop/tests/test_loop_review.py#L1045) で確かめる）、届かずに成否が分からない push（補助評価の判断だけ）、Issue 起点での base の競合の取り込み（補助評価 P4 の判断だけ。P1 は単独起点）、P1 での予算のリセットの有無（前の run がサイクルを消費しないので 0 対 0。予算の引き継ぎの根拠は Issue 起点の E8）。

## 既に分かっていた食い違いの突き合わせ（2026-11-26）

以下の ID は各子の表の行を指す。同じ付録 ID の枝番は、集計では元の付録 ID にまとめる。上の実測結果は取り直さず、現在の実装と手順を読んで照合した。

| 記録の箇所 | 該当する ID | 今の版の事実 | 結果 |
|---|---|---|---|
| `summary.md` #1256・#1257、受け取りの条件、追補 4 表：agy の出し直し | C-17b・C-21c、`review-evidence-match-2`、`fix-roles-report-recover-1`・`-2` | `run_roles.py:2760–2781,2832` は出し直しを受理するが、`.agents/scripts/review_source_identity.py:52–77,272,619–621,658–660` は元の `response_failed` を成功の証拠にしない。次の計画入口で拒否する。 | 元の C-17b・C-21c と「受け付けて計画へ」とする `review-evidence-match-2` を追補した。`fix-roles-report-recover` の 2 行は後段の停止まで記載済み。 |
| 同：旧形式の受け取り・回収の配線 | C-25b、`review-evidence-match-3`・`-4`、`loop-finalize-followup-7`、`fix-roles-report-recover-6`・`-7` | `match_legacy_saved_review` は定義のみ。通常の `supplement_payload`（`review_identity.py:585–590,1292–1295`）で拒否。出し直しの起動も `status: failed` を受け付けない。`loop.py` の通常受け取りは共通関数を呼ぶが、回収の 2 関数を呼ばない。 | C-25b・`review-evidence-match-3` と `-4` を追補した。他の行は、通常経路と回収を分け、出し直しの拒否・保全と未配線を記載済み。配線の持ち越しの扱いは #1242 の判断 2・7。 |
| 同：完全な payload と helper の版 | `review-evidence-match-1`・`-5` | `review_identity.py:541–598,1404–1406` が同じ試行の記録と成果の対を照合する。`.agents/scripts/review_findings.py:1084–1134` の実行記録に helper の commit 欄はない。 | 追補は要らない。完全な payload の照合と、版記録は未実装でも既存経路を止めないことがそれぞれ記載済み（判断 3）。 |
| 同：外部 fix-check の受け取り | C-17c、`fix-roles-report-recover-3`・`-12`・`-13` | 保存済みなら `run_roles.py:1691` の検査と `dispatch.py:915,1003` の `accept` の照合へ。定型文だけで保存結果なしなら拒否する。 | 保存経路がないとする C-17c を追補した。`fix-roles-report-recover` の 3 行は受け取りの条件と拒否を記載済み。 |
| `summary.md` #1257、受け取りの条件：準備失敗・候補の絞り込み | C-18c（元の表と追補 4 表）・C-18c-b・M-2、B-34、`loop-review-recover-3` | `run_roles.py:981–1048` は停止・未起動を証明できる準備失敗に限り例外を設ける。停止未確認だと `actual: launch_evidence` の分岐には入らない。`1393–1444` は `invalid_result` を成果 2 件の証拠がある場合だけ回収候補にし、`loop.py:5997–6028` は同じ証拠を出し直し候補の選別に使う。 | 元の C-18c を追補した。新しい C-18c・C-18c-b・M-2 とループの 2 行は条件が合う。停止未確認の診断の改善は申し送り 7。 |
| 同：`ROUND_DIR` の所有と後片付け | C-28（C-28-1・C-28-2）、`fix-roles-setup-followup-1`、`fix-roles-report-recover-8` | `execution.md:151,212` は作成の記録と再開元の照合を求める。診断や証跡の `owner_id` は代用不可。`owner_id: null` では `--owner` と照合できない。`cleanup_roles.py:269–315` と `implement_task.py:3186–3252` の保持範囲は異なる。 | C-28 と文書修正済みの事実を追補した。所有と予約の行は条件が合う。`mv -nT`、旧い `owner_id: null` は申し送り 7。 |
| #1254 の 1〜3・5〜7・9・10：連鎖・投稿・記録・途中再開 | `loop-finalize-followup-1`〜`-6`、B-74（B-74f を含む）・B-20b、`resume-finish-1` | `run_record.py:1143–1149` は連番のサイクルだけを数える。`finalize.py:1225–1245` は試行記録で投稿・マージの再送を抑止する（POST 用 `gh` が起動しなくても試行記録は残る）。`loop.py:3495` の結果の照合と、計画中の `review` の順序の拒否は残る。 | 元の判断は維持。今回の差分で変わったマージ確認・作り直し・計画の保存は下の差分照合で追補した。将来の二重計数の懸念は現行の拒否ではなく、POST 起動障害は -3 に記載済み。途中再開のために証跡は消さない。 |
| #1254 の 4・8：観測していない条件 | B-15・B-90a・B-90b、`loop-base-conflict-5`（8 はハーネスの入力だけ） | P1 は単独起点の競合拒否と取り込み、push の読み戻し、投稿の成否不明からの復旧を測った。競合の印の検査・remerge-diff 保存や Issue 起点は実行していない。元の表には 8 節の検査・push の条件がある。 | 観測範囲の説明を訂正。未実測は表の欠落ではない。base 照合の追加は下で照合した。 |
| `summary.md` 申し送り 5：進め方の規則 | A-71、`resume-finish-4` | 本文比較だけで再開時の `rerequest` を進める規則はない。秘密の検査は共通規則の優先順で修復・再検査の可否を判断し、解消しない場合は止まる。 | 追補は要らない。現行の扱いと変更案を区別して記載済み。規則の変更は未決。 |

## #1254 の10件

1 回目の表（[#1254 の10件](../inventory-1261.md#1254-の10件)、[PR #1307](https://github.com/usaturn/agent-workspace/pull/1307)）を、今の版で更新した。通しの評価ハーネスに由来する失敗と、helper 本体に残る条件を区別する。

| 番号・対象 | 今回の結果 |
|---|---|
| 1 作り直した run の残枠 | **解消**（#1355、`loop-finalize-followup-1`）。静的。issue-to-pr は `loop-chain-status` の `max_cycles - cycles_used` を使う。[issue-to-pr の再起動と連鎖上限](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/issue-to-pr/SKILL.md?plain=1#L1281)・[planning の条件](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/review-fix-planning/SKILL.md?plain=1#L168)・[ループの連鎖の判定](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/pr-review-fix-loop/scripts/loop.py#L3043) |
| 2 将来の二重計数 | 変わらず（単独の連鎖と Issue の loop-chain を将来統合する場合の検討事項） |
| 3 wait の案内 | 1 回目に「止まったとき」の一覧へ拒否表への参照を追記済み。変わらず。[拒否の一覧の `wait`](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/pr-review-fix-loop/SKILL.md?plain=1#L203) |
| 4 未実測だった振る舞い | 単独起点の P1 で、競合の拒否と取り込み、push の読み戻しと ref の訂正後の 1 回の再試行、`record_unconfirmed` からの再実行を実測した。`base-conflict.md` 8 節の競合の印の検査と remerge-diff の保存は行わない（`autonomy_e2e.py:3015–3043,3254–3278`）。届かずに成否が分からない push と Issue 起点の取り込みも通しでは未実測。各ランタイムの手順の判断は PR #1393 の主評価・補助評価の記録のまま。[P1 の記録](rerun-e2e.json) |
| 5 投稿の反映遅延 | **解消**（#1355）。一覧が遅れても同じ記録を二重に投稿しない。P1 で POST 通算 1 を実測した。[finalize の投稿の照合](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/review-fix-planning/scripts/finalize.py#L641) |
| 6 同じ HEAD の古い採否 | **解消**（#1355）。finalize の `round` とサイクルの記録を照合する。静的。[サイクルの結果の照合](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/pr-review-fix-loop/scripts/loop.py#L3524) |
| 7 マージ後の最後の確認 | **解消**（#1355）。読み直しの失敗を `merge_unconfirmed` の待ちにする。#1355 のレビュアーの通しの確認の記録がある。静的。[マージ後の確認](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/review-fix-planning/scripts/finalize.py#L726) |
| 8 E7 と E8 の入力 | 1 回目にハーネスを修正済み。今回も E7・E8 とも合格（[工程の記録](rerun-e2e.json)） |
| 9 版をまたぐ途中再開 | 変わらず（`finish --abort` で元の run を閉じ、履歴・予算を引き継げる条件を確認して作り直す） |
| 10 子の対応表との差 | **解消**。#1355 が B-74f・B-20b を今の実装に合わせて更新した。[B-74f](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/issue-to-pr/evals/stop-recovery-1242/loop-cycle-end.md?plain=1#L38)・[B-20b](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/issue-to-pr/evals/stop-recovery-1242/loop-run-state.md?plain=1#L48) |

## 差分からの逆引き

PR #1393 では、1 回目の対象版からやり直しまでの差分（`61503c97..0994f21c`。helper とテストは評価用 commit と同じ）から、停止・拒否・待ちを作る行を逆に拾い、22 表に載っているかを確かめた。テストと評価の文書を除き、呼ばれる依存先を含む。拾い方は、3 つの担当（ループ系、修正・検証・レビューの保存系、issue-to-pr と共通の helper）が、差分の追加行を `raise`・`LoopError`・`cause=`・`check=`・`stage`・`blocked_by`・`Stop(` などで抽出し、文書は「止ま」「拒否」「待ち」などで抽出した。そのうえで 22 表を識別子・関数名・原因で `grep -n` し、近い行を読んだ。表の行番号は各表の実装時の版なので、行番号ではなく ID・関数名・原因で照合した。

| 由来 | 件数 | 表にある | 表に無い | 判断が分かれる・合わない |
|---|---:|---:|---:|---:|
| このボードの追補（#1352〜#1355） | 21 | 19 | 1 | 合わない 1 |
| `loop-convergence-v1`（#1284・#1285、PR #1343・#1362） | 29 | 4 | 21 | 4 |
| 司令塔の登録と自己レビュー（#1320・#1344・#1345、PR #1342・#1351） | 21 | 1 | 10 | 10 |
| `claude-shell-1322-v1`（#1325・#1326・#1368、PR #1360） | 11 | 0 | 6 | 5 |
| 修復のプロセスグループ（#1074、PR #1370） | 3 | 0 | 0 | 3 |
| **合計** | **85** | | | |

「表にある」は、条件を挙げた行が 22 表にあること。「表に無い」は、挙げた行が見つからないこと。「判断が分かれる」は、近い行はあるがその行が条件・原因を挙げておらず、載っているとも載っていないとも言い切れないこと。

### 今回の差分（0994f21c..34588b79）の照合

テスト・評価の差分を除き、前回と同様に差分の追加行から停止・拒否・待ちの候補を拾い、`git log` と `git blame` で由来を確認した。22 表は変わった関数・参照先・手順で検索し、行番号の移動や同じ手順の説明の重複は新しい条件に数えない。各 PR の追加条件は[由来別の一覧](#別のボード別の変更が足した箇所)に記す。次の表は、候補のうち既存の行との関係を読み直した結果。1 行目の照合先の読み取りも、既に分母にある入力・結果ファイルの障害への追補と、#1392 由来の新しい入力条件とを区別した。

| 変更箇所 | 読み直した子の行の ID | 結果 |
|---|---|---|
| #1392 `finalize.py` の base・マージ・関連 Issue の照合 | C-31（C-31h・n・o）・C-32d、`fix-finalize-1`・`-2`・`-3`・`-5`・`-6`、`loop-finalize-followup-3`・`-5`・`-8`、`loop-cycle-end-7` | C-31n・o、`fix-finalize-1`・`-3`、`loop-finalize-followup-3`・`-5` と `loop-cycle-end-7` は、照合先の有無によるマージ確認・終端の違いを追補した。C-32d・`-8` は指定の追補で扱った。C-31h の競合診断、別 HEAD のマージ・投稿前の拒否・操作候補の扱いは合う。 |
| #1392 `issue-to-pr/SKILL.md` の base 解決・最初の `start`・作り直し・終端 | `entry-base-1`、A-9b・A-73c、`resume-finish-1`〜`-3` | A-9b は同じリポジトリの既存 PR へ案内する手順を追補。A-73c・`resume-finish-1` に `--merge-into` の引き継ぎ・不一致時の扱いを追補。他の行は、base 未採用時に worktree を作らない、記録や拒否後の既存の経路を使う、という条件が合う。 |
| #1392 `base-conflict.md` の照合と新しい run | B-15・B-74e・C-31h、B-84・B-85・B-87b・B-89・B-90b、`loop-base-conflict-2`・`-4`・`-6` | B-87b・B-90b・`loop-base-conflict-2` を追補した。競合の診断・後続への引き渡し、禁止・予算、秘密検査の判断と未解決の拒否・未取り込み時の再開の条件は合う。 |
| #1390 `cycle-end` の `_check_cycle_planning` | B-69・B-70・B-71・B-20b、`loop-finalize-followup-4`、`loop-cycle-end-7`・`-8` | B-20b の戻り先に必要な計画の条件を追補した。判断の記録が無い・不一致、push や finalize の結果、role-run 自体の拒否の条件は変わらない。 |
| #1391 `issue_budget.py` の能動時間・`run_record.py` の `_loop_budget` | A-30・B-85、`resume-finish-1` | host の再起動区間を利用者待ちと二重に引かず、`budget.remaining_seconds` の算出に使う。記録を残せない場合の扱いや残り予算を見込みと比べる条件は合う。 |
| #1394 `records.md` と最終報告 | `loop-cycle-end-1`・`-3`、`loop-finalize-followup-1` | `records.md:94,286` は実装に合う式と出力を明記した。`runs` は `loop-chain` にあり `loop-chain-status` にはない。既存の行が読む残り枠・引き継ぎの条件は合う。 |
| #1393 `execution.md:151` の再開時の所有（`afa8ae47`） | C-14h・C-15k、`fix-roles-setup-2`、`fix-roles-setup-followup-1`、`fix-roles-report-recover-8` | 作成の記録と再開元の照合を両方求める手順と合う。`fix-roles-setup-followup.md:77,87` の未着手・Skip の記述は上の指定の追補で扱った。別の変更としては数えない。 |

形式以外の 17 分類は、参照先の該当する分岐・手順に差分なし 16 行、読み直して追補 1 行（A-9b）。#1232 は差分なし 8 行、読み直し 1 行（L3、今の版と合う）。これは代表例の照合であり、指標 1 の分母に別件として足さない。A-9b など分母にもある行は重複して数えない。上の表は分母の単位で 42 件（重複を除く）。うち 15 件は今回の追補を反映すると合い、27 件はそのままで合う。

### 目標「100%」の読み方と判定

| 分母に入れるもの | 件数 | 数え方 |
|---|---:|---|
| 親の付録 | 224 | [`inventory-1261.md` の子別の表](../inventory-1261.md#付録と子別の対応表)の 18 行の「割当・記載」を合計。枝番は元の付録 ID にまとめる。 |
| 1 回目の追加識別名 | 118 | 同じ表の「付録外の追加識別名」を子ごとに合計。旧表の W3・L3・「#1232 の 4」は別計。同じ行に並ぶ別の追加識別名は別件、同じ子に重なる同じ識別名は 1 件。 |
| 追補 4 表の追加行 | 32 | [このファイルの子別の表](#付録と子別の対応表)の 4 表を合計（`review-evidence-match` 5、`fix-roles-report-recover` 14、`fix-roles-setup-followup` 6、`loop-finalize-followup` 7）。この 4 表では元の付録への参照があっても、追加した行を数える。 |
| 逆引きで見つけた未掲載の条件 | 1 | 入力・結果ファイルの障害（`loop-finalize-followup-8`）。 |
| **このボードの合計** | **375** | C-31n の枝番、C-32d、`review-evidence-match-4`、C-28 など、既存 ID への追補は増分にしない。 |

#### 読み直しの集計に使った ID

付録の枝番は、子の表が分かれていても元の付録 ID にまとめた（例: C-31h・C-31n・C-31o は C-31）。追補 4 表の付録外の行は、元の付録とは別件とした（例: `fix-roles-setup-followup.md` の C-28-1・C-28-2 はそれぞれ C-28 とは別件）。以下はこの整理をした後の一覧で、PR head SHA の補記と #1232 の L3 は含めない。

- **(i) 指定の 6 項目と C-28（8 件）**
  - 付録: `C-28`、`C-31`、`C-32`
  - 追補 4 表: `review-evidence-match-4`、`fix-roles-setup-followup-1`、`C-28-1`、`C-28-2`
  - 逆引き: `loop-finalize-followup-8`
- **(ii) [既知の食い違い](#既に分かっていた食い違いの突き合わせ2026-11-26)（41 件）**
  - 付録: `A-71`、`B-15`、`B-20`、`B-34`、`B-74`、`B-90`、`C-17`、`C-18`、`C-21`、`C-25`、`C-28`
  - 1 回目の追加識別名: `loop-base-conflict-5`、`loop-review-recover-3`、`resume-finish-1`、`resume-finish-4`
  - 追補 4 表: `review-evidence-match-1`〜`review-evidence-match-5`、`fix-roles-report-recover-1`〜`fix-roles-report-recover-3`、`fix-roles-report-recover-6`〜`fix-roles-report-recover-8`、`fix-roles-report-recover-12`、`fix-roles-report-recover-13`、`fix-roles-setup-followup-1`、`C-18c`、`C-18c-b`、`M-2`、`C-28-1`、`C-28-2`、`loop-finalize-followup-1`〜`loop-finalize-followup-7`
- **(iii) [今回の差分の照合](#今回の差分0994f21c34588b79の照合)（42 件）**
  - 付録: `A-9`、`A-30`、`A-73`、`B-15`、`B-20`、`B-69`、`B-70`、`B-71`、`B-74`、`B-84`、`B-85`、`B-87`、`B-89`、`B-90`、`C-14`、`C-15`、`C-31`、`C-32`
  - 1 回目の追加識別名: `entry-base-1`、`fix-finalize-1`〜`fix-finalize-3`、`fix-finalize-5`、`fix-finalize-6`、`fix-roles-setup-2`、`loop-base-conflict-2`、`loop-base-conflict-4`、`loop-base-conflict-6`、`loop-cycle-end-1`、`loop-cycle-end-3`、`loop-cycle-end-7`、`loop-cycle-end-8`、`resume-finish-1`〜`resume-finish-3`
  - 追補 4 表: `fix-roles-report-recover-8`、`fix-roles-setup-followup-1`、`loop-finalize-followup-1`、`loop-finalize-followup-3`〜`loop-finalize-followup-5`
  - 逆引き: `loop-finalize-followup-8`

(i)〜(iii) の和集合は **72 件**。うち [summary.md の追補](../stop-recovery-1242/summary.md#子の対応表への追補)で経路・根拠を補った **22 件**は次のとおり。C-28 の判断、`fix-roles-setup-followup-1` の手順が修正済みであること、実装時の PR head は経路を訂正しない補記なので、この 22 件に足さない。

- 付録: `A-9`、`A-73`、`B-20`、`B-87`、`B-90`、`C-17`、`C-18`、`C-21`、`C-25`、`C-31`、`C-32`
- 1 回目の追加識別名: `fix-finalize-1`、`fix-finalize-3`、`loop-base-conflict-2`、`loop-cycle-end-7`、`resume-finish-1`
- 追補 4 表: `review-evidence-match-2`〜`review-evidence-match-4`、`loop-finalize-followup-3`、`loop-finalize-followup-5`
- 逆引き: `loop-finalize-followup-8`

和集合からこの 22 件を引いた **50 件**は既存の記載で根拠がそろう。分母から和集合の 72 件を引いた **303 件**は PR #1393 時点までの判定を引き継いだ。

**判定: 375/375 件、100%（達成）、未記載 0 件。** 子の対応表か `summary.md` の追補に、原因ごとの復旧・継続か、実際に停止する理由と根拠があるものを数えた。読み直した範囲は `34588b79` と合い、それ以外は前回の判定を引き継いだ前提である。PR #1393 時点は未達で、逆引きに C-31n の不一致と入力・結果ファイルの障害の未掲載が残っていた。今回は coordinator の指示どおり、2 件とほかの既知の食い違いを子への追補として補った。経路が止まる場合も根拠を記載できれば数えるが、自律復旧の成功に数えるわけではない。

PR #1393 時点の他ボード等の 64 件（表にある 5・表に無い 37・判断が分かれる 22）と、今回の 19 件は、分母にも達成の根拠にも数えない。

### 表に無い追加の箇所（このボードの 2 件）

PR #1393 の逆引きでは、このボードの追補（#1352〜#1355）由来の 21 件のうち、表にあったのは 19 件。表と合わなかった 1 件と表になかった 1 件は、今回 [summary.md の「子の対応表への追補」](../stop-recovery-1242/summary.md#子の対応表への追補)に担当した子の追補として記載した。

1. **表と合わなかった C-31n**（`fix-finalize.md:66`）: `34588b79` の `finalize.py:1356–1367,1385–1398` では、照合先がない run で close に失敗して `CLOSED` も確認できなければ `record_unconfirmed`、close が成功しても読み直した状態が `CLOSED` でなければ `ops=issue` の停止。ともに再マージしない。照合先がある run（PR #1392）は finalize が閉じず、終端が記録して閉じる。追補は C-31n-1〜3。
2. **表になかった入力・結果ファイルの障害**: `e221273d`（#1355）の判定は `34588b79` の `finalize.py:1538–1554`。終了コード 2 のとき、`uncertain` は呼び出し内の `_finalize` の結果の `rejection.scope` が `recovery_required` か、隣の `<result-file>.attempts.json` が存在するかで決まり、前回の結果ファイルを読まない。`build_rejection` は `uncertain` が真、`comment` がある、`merge_requested` が真、種類が `post_unknown`・`patch_unknown` のいずれかなら `recovery_required`、どれにも当たらなければ `operation` とする（`finalize.py:1041–1048,1067`）。試行記録があれば同じ結果パスを使い、`merge_requested` が真なら再実行でなく読み取りで照合する。追補は `loop-finalize-followup-8`。

## 別のボード・別の変更が足した箇所

PR #1393 時点の差分からの逆引き 85 件のうち 64 件が、このボードの追補以外の変更に由来する（表にある 5・表に無い 37・判断が分かれる 22）。今回の差分で別に 19 件を拾った。いずれも、親の「別ボード #1281 との境界」に沿って、指標 1 の分母・達成の根拠には数えず、申し送り 8 として扱う。各ボードの coordinator が扱いを決める。以下の判定は、元の 22 表に対する関係（表にある・表に無い・判断が分かれる）。

### `loop-convergence-v1`（#1284・#1285、PR #1343・#1362）: 29 件（表にある 4・表に無い 21・判断が分かれる 4）

- [SKILL.md:1279](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/issue-to-pr/SKILL.md?plain=1#L1279)（表に無い）　base 競合で取り込んだ後の新しい run の start 直後に loop-chain-status が launch_mismatch で拒否したら、その run を finish --abort で閉じ、連鎖の最後の run の run_dir を --launch-from に渡して始め直す（閉じた run は loop-chain に記録しない）。1280 行の「新しい run」にも同じ手順がある。
- [SKILL.md:1281](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/issue-to-pr/SKILL.md?plain=1#L1281)（表に無い）　終わった run に pending_cycle_end が残るときは、start の拒否時の finish --run の案内に従わず、記録を保全して止まる（finish・recover が完了できなかった記録の不備）。
- [SKILL.md:1281](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/issue-to-pr/SKILL.md?plain=1#L1281)（表にある）　cycles_used が max_cycles（延長後の値）に達してループの run がまだ終端でない場合だけ、finish --abort で終える保険とし、cycle_limit と同じ未完了として扱う。計画の時点でも max_cycles - cycles_used を review-fix-planning の条件 3 に使う。　近い表の行: loop-finalize-followup.md:21（loop-finalize-followup-1）、loop-cycle-end.md:104
- [run_record.py:1186](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/issue-to-pr/scripts/run_record.py#L1186)（表に無い）　launch の調査の記録（investigations）の形式が正しくないとき、または構造修正の push に SHA が無いとき（1201）に loop_json で拒否する。
- [run_record.py:1225](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/issue-to-pr/scripts/run_record.py#L1225)（表に無い）　loop-chain で、記録する run.json に pending_cycle_end があれば（cycle-end の保存が途中で止まっている）、pending_cycle_end で拒否する。
- [run_record.py:1308](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/issue-to-pr/scripts/run_record.py#L1308)（表に無い）　loop-chain・loop-chain-status で、作り直した run の launch の ID が連鎖の最初の launch と違う、または previous_run_id が連鎖の最後の run でない場合に launch_mismatch で拒否する（連鎖は書き換えない）。
- [run_record.py:1321](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/issue-to-pr/scripts/run_record.py#L1321)（表に無い）　作り直した run の launch の消費サイクル数が連鎖の合計（cycles_used）と一致しなければ launch_mismatch で拒否する。
- [SKILL.md:118](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/pr-review-fix-loop/SKILL.md?plain=1#L118)（表に無い）　構造修正の確認表の条件を満たさなければ cycle-end は記録を書かず終了コード 2 で拒否する。確認表を直せないときは --structural-fix を外さずに止まって報告する。
- [launch_state.py:503](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/pr-review-fix-loop/scripts/launch_state.py#L503)（表に無い）　調査の状態遷移の受け付け条件を満たさない（launching の予約は pending・発火の条件・準備した依頼と最新の有効なレビューの一致・inputs.json の HEAD・試行の上限 2 回、launched・reset・relaunch・ended は対象の状態、pending からは launch_failed だけ、completed で停止確認済みには verdict.json が要る、additional は条件が成立するとき）とき LaunchStateError を送出し、investigation が state は終了コード 3、それ以外は 2 で拒否する。
- [launch_state.py:641](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/pr-review-fix-loop/scripts/launch_state.py#L641)（表に無い）　構造修正の push を記録するとき、確認表に構造修正の commit の SHA が無い、確認表が参照する調査が result.json・verdict.json の両方のパスでちょうど 1 件に決まらない、初回調査でない、completed・停止確認済みでない、裁定が adopt・partially_adopt でないなら LaunchStateError（check structural）を送出し、cycle-end が終了コード 2・arguments で拒否する。
- [loop.py:977](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/pr-review-fix-loop/scripts/loop.py#L977)（表に無い）　_complete_pending_cycle_end が、未完了の cycle-end の記録のサイクル番号が最後のサイクルの記録と合わないとき、推測で完了せず終了コード 3・state・cause record_unreadable で拒否する（cycle-begin・recover・finish の入口で呼ばれ、recover ではロックを解放しない）。
- [loop.py:2736](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/pr-review-fix-loop/scripts/loop.py#L2736)（判断が分かれる）　--continue-from・--launch-from の前の run に未完了の cycle-end の保存（pending_cycle_end）があれば、終了コード 3・state・cause input で拒否し、前の run で finish するよう案内する。　近い表の行: loop-cycle-end.md:52（loop-cycle-end-1）
- [loop.py:2799](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/pr-review-fix-loop/scripts/loop.py#L2799)（表にある）　--continue-from・--launch-from の --max-cycles が前の run の元の指定（省略か同じ N）と一致しないとき、終了コード 2・arguments・cause input で拒否する（default・explicit は省略と明示の区別も照合する）。　近い表の行: loop-cycle-end.md:52（loop-cycle-end-1。『元の上限が違う』）
- [loop.py:2851](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/pr-review-fix-loop/scripts/loop.py#L2851)（表にある）　--continue-from の引き継ぎ消費（連鎖の合計と起動全体の消費の大きい方）が元の上限に達していれば、終了コード 3・state・cause limit で新しい run を作らず拒否する。　近い表の行: loop-cycle-end.md:52（loop-cycle-end-1。『枠を消費済み』）、loop-finalize-followup.md:21（loop-finalize-followup-1）
- [loop.py:2907](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/pr-review-fix-loop/scripts/loop.py#L2907)（判断が分かれる）　--launch-from は --issue-number と一緒に指定しなければ終了コード 2・arguments で拒否し、--continue-from との併用も拒否する。　近い表の行: loop-cycle-end.md:52（loop-cycle-end-1。『引数の組が不正、または --issue-number と併用』）
- [loop.py:3132](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/pr-review-fix-loop/scripts/loop.py#L3132)（判断が分かれる）　cycle-begin が、cycle_limit の effective（延長を含む）と起動全体の消費でサイクルの上限に達していれば、終了コード 3・state・cause limit で拒否する。　近い表の行: loop-run-state.md:42（B-13）、loop-cycle-end.md:44（B-76）
- [loop.py:4079](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/pr-review-fix-loop/scripts/loop.py#L4079)（表に無い）　確認済みの一覧（verified/<HEAD12>.json）が読めない、kind: verified・mode: cycle でない、reviewed_head がサイクルの HEAD と違う、inputs が空・不正、review_file・findings_file が review_dir の内の通常ファイルでないとき、終了コード 2・arguments・cause input（check verified_inputs）で拒否する。
- [loop.py:4142](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/pr-review-fix-loop/scripts/loop.py#L4142)（判断が分かれる）　tally・investigation が run の終了後（ended・abandoned）、または計画の段階のサイクルが無い順序で呼ばれたとき、終了コード 3・state（cause ended、または order の拒否）で拒否する。　近い表の行: loop-run-state.md:40-41（B-12a・B-12b）、loop-run-state.md の B-20b
- [loop.py:4150](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/pr-review-fix-loop/scripts/loop.py#L4150)（表に無い）　launch（起動の記録）が無い旧 run への tally・investigation（および構造修正の push の 4659 行）は、終了コード 3・state・cause launch_missing で拒否し、調査の判定を使わずに既存の手順で続ける操作を返す。
- [loop.py:4167](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/pr-review-fix-loop/scripts/loop.py#L4167)（表に無い）　tally の --decisions の JSON が decisions を list で持たない、各判断の id・state・change・reason・sources の形が違う、reviewed_head・pr がサイクルや run と違うとき、終了コード 2・arguments・cause input（check decisions）で拒否する。
- [loop.py:4263](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/pr-review-fix-loop/scripts/loop.py#L4263)（表に無い）　調査の準備物（request.md・inputs.json）、result.json、verdict.json が通常ファイルでない・読めない・形が違う（schema_version・kind・status・stop_confirmed・target.head_sha・decision・applies_to_head）とき、終了コード 2・arguments・cause input（check request・result・verdict）で拒否し、状態を変えない。
- [loop.py:4407](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/pr-review-fix-loop/scripts/loop.py#L4407)（表に無い）　investigation の --mark が許可値でない、--mark launching・launched・reset・relaunch に --evidence が無い、additional に --reason が無い、require_fact が空や <...> を拒否するとき、終了コード 2・arguments・cause input で拒否する。
- [loop.py:4551](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/pr-review-fix-loop/scripts/loop.py#L4551)（表に無い）　cycle-end（fixes_pushed・no_fix_needed）で、修正の前に処理すべき調査（pending・launching・running）が残っていれば、記録を書かず終了コード 3・state・cause investigation_unresolved で拒否する。
- [loop.py:4581](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/pr-review-fix-loop/scripts/loop.py#L4581)（表に無い）　cycle-end が、確認済みの一覧を読めず必須の Fix を数えられないまま fixes_pushed を完了させようとした（4581）、または修正の前の初回調査の判定（tally）を通らずに push した（4616）とき、終了コード 4・launch_skipped・cause launch で拒否する。
- [loop.py:4649](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/pr-review-fix-loop/scripts/loop.py#L4649)（表に無い）　--structural-fix が fixes_pushed 以外に渡された（4649）、構造修正の commit が HEAD → commit → push した SHA の順に ahead・identical でない（4689）、確認表が通常ファイルでない・読めない（4697・4702）、確認表と調査の記録の対応が合わない（4715）とき、終了コード 2・arguments・check structural で拒否する。--structural-commit を --structural-fix 無しに渡す（5007）、SHA の形が 40 桁の小文字 16 進でない（8405）も同じ。
- [loop.py:4731](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/pr-review-fix-loop/scripts/loop.py#L4731)（表に無い）　--extension-evidence のファイルが通常ファイルでない、または形が ExtensionEvidence に合わないとき、何も記録せず終了コード 2・arguments・cause input（check extension_evidence）で拒否する。
- [loop.py:4853](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/pr-review-fix-loop/scripts/loop.py#L4853)（表に無い）　_apply_cycle_extension は、延長の条件（default の指定、構造修正の push の記録、必須の Fix と確認表の行、正式な検証の実行記録）を満たさなければ上限を延ばさず、not_extended_reason（evidence_missing・no_required_fix・verification_missing・declined など）を返す。
- [loop.py:7776](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/pr-review-fix-loop/scripts/loop.py#L7776)（表にある）　finish の --abort の形（permission|environment|external: 具体的な障害、<...> を含めない）の照合を、未完了の保存の完了を含むどの書き込みよりも前に行い、外れたら終了コード 2・arguments（check abort_format）で拒否する。　近い表の行: loop-run-state.md:54-55（B-78a・B-78b）
- [SKILL.md:123](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/review-fix-planning/SKILL.md?plain=1#L123)（表に無い）　調査の起動を予約したが有無が分からない（reconcile_launch）とき、痕跡の有無を確かめられなければ修正に進まず止まる（最終停止の条件 3）。調査が終端の失敗でも停止・保全を確かめられなければ止まる。tally・investigation が拒否されたら拒否の next_operations に従う。

### 司令塔の登録と自己レビュー（#1320・#1344・#1345、PR #1342・#1351）: 21 件（表にある 1・表に無い 10・判断が分かれる 10）

- [controller_runtimes.py:74](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/scripts/controller_runtimes.py#L74)（判断が分かれる）　司令塔の runtime が CONTROLLER_RUNTIMES に登録されていなければ ControllerError で拒否し、resolve の CLI は終了コード 2 を返す。　近い表の行: entry-base.md:25（A-4）、baseline.md:220
- [controller_runtimes.py:87](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/scripts/controller_runtimes.py#L87)（判断が分かれる）　司令塔のモデルが空または unknown のとき ControllerError で拒否する（終了コード 2）。　近い表の行: entry-base.md:25（A-4）
- [controller_runtimes.py:89](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/scripts/controller_runtimes.py#L89)（表に無い）　司令塔のモデルがほかの runtime の未観測の値（末尾が -unobserved）のとき ControllerError で拒否する。
- [review_records.py:333](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/scripts/review_records.py#L333)（表に無い）　planner.runtime が unknown、または小文字の runtime 名の形でないとき、記録の検査（upsert_pr_comment・finalize の records 検査）で planner.runtime の問題を出して拒否する。
- [review_source_identity.py:497](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/scripts/review_source_identity.py#L497)（判断が分かれる）　司令塔自身の来歴（agent_id=self・role=self-review・run_id と request_id が既知）の候補一覧に、対になるレビューファイルが無い、または runner 欄の無い成功した実行記録（reviewer・HEAD・成果 2 件のハッシュ）の一致が無いとき ValueError（513 の拒否）で停止する。　近い表の行: fix-roles-report-recover.md:103,123（agy の後段の照合・最終停止の条件 5）、review-evidence-match.md:87
- [review_source_identity.py:522](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/scripts/review_source_identity.py#L522)（判断が分かれる）　司令塔自身のレビューファイル（本文の実行情報の節の reviewer.provenance が司令塔の来歴）に有効な reviewer.model が無い、または runner 欄の無い成功した実行記録の一致が無い（531）とき ValueError で停止する。　近い表の行: fix-roles-report-recover.md:103,123、review-evidence-match.md:87
- [review_source_identity.py:537](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/scripts/review_source_identity.py#L537)（表に無い）　司令塔自身の来歴の成果が、runner 欄の無い成功した実行記録（同じ PR・head・reviewer・両 SHA-256）と一致しなければ ValueError で拒否する（review_identity.py:1565 から呼ばれる。保存済み成果の再利用・検証の入口）。
- [review_source_identity.py:546](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/scripts/review_source_identity.py#L546)（表に無い）　pr-review の review_identity.py:1566 が再利用の判定の前に呼ぶ validate_controller_self_pair が、司令塔の来歴でない候補一覧（546）、reviewer.model が不明（548）、成果が読めない（555）、一致する実行記録が無い（569）のとき ValueError で拒否する。
- [SKILL.md:247](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/issue-to-pr/SKILL.md?plain=1#L247)（判断が分かれる）　未登録の司令塔、および自己レビューに対応していない司令塔への self-review の self の割り当ては、自分で登録せず条件 4 で worktree・claim・PR の前に止まる（runtime 名の写し違いなら正しい名前で同じ検査をやり直す）。　近い表の行: entry-base.md:25（A-4）
- [SKILL.md:62](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/pr-review-fix-loop/SKILL.md?plain=1#L62)（表にある）　start の config や check-options の拒否が指定どおりなら、別の担当や self に切り替えず、理由を利用者に伝えて止まる（条件 4）。　近い表の行: loop-run-state.md:19（B-1b）、loop-run-state.md:10 の『指定との照合』の項目
- [SKILL.md:82](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/pr-review-fix-loop/SKILL.md?plain=1#L82)（判断が分かれる）　司令塔自身の自己レビューの成果が、同じ reviewer・HEAD・成果 2 件のハッシュ、status success、runner 欄の無い実行記録のどれかを欠くとき、reuse の拒否と同じく止める（候補一覧が無く本文だけ残った場合も同じ）。　近い表の行: loop-review-recover.md:20（B-16）、loop-run-state.md:72（loop-run-state-1）
- [SKILL.md:282](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/pr-review-fix-loop/SKILL.md?plain=1#L282)（判断が分かれる）　未登録の司令塔は自分で登録せず理由を伝えて止まる（条件 4）。自己レビュー非対応の司令塔は担当を自分で変えず、self-review を外部担当にした再開のコマンドを案内して止まる（条件 4）。　近い表の行: loop-run-state.md:19（B-1b。『指定との照合』の項目）
- [loop.py:1727](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/pr-review-fix-loop/scripts/loop.py#L1727)（判断が分かれる）　check_controller が --controller-runtime の名前を小文字の規則（unknown 不可）で検査し、外れたら終了コード 2・stage arguments で拒否する。　近い表の行: loop-run-state.md:19（B-1b）
- [loop.py:1736](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/pr-review-fix-loop/scripts/loop.py#L1736)（判断が分かれる）　controller_runtimes.resolve が ControllerError を返す（未登録のランタイム、モデルが空・unknown、ほかのランタイムの未観測の値）とき、終了コード 2・arguments で拒否する。　近い表の行: loop-run-state.md:19（B-1b）
- [loop.py:1739](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/pr-review-fix-loop/scripts/loop.py#L1739)（判断が分かれる）　司令塔のランタイムが自己レビューに対応していないのに、self-review の agents・fallback に self を割り当てたら、終了コード 2・stage config で拒否する。　近い表の行: loop-run-state.md:19（B-1b）
- [review_run.py:395](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/pr-review/scripts/review_run.py#L395)（表に無い）　司令塔自身の自己レビュー（--self-review-planning）の呼び方が不正（--request・--tool-commit との併用、--review-commit・--self-review-owner の欠け、--self-review-owner だけを指定、司令塔として登録されていない runtime）なら、対象を解決する前に fix_invocation で拒否する。
- [review_run.py:408](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/pr-review/scripts/review_run.py#L408)（表に無い）　司令塔自身の自己レビューで --model-name に unknown・空・ほかの runtime の未観測の値などを渡す、または観測元が矛盾する（Pi の片方だけ、Codex への --model-name）なら invocation.model_name で拒否する。取得元が無ければ失敗せず <runtime>-unobserved で保存する。
- [review_run.py:452](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/pr-review/scripts/review_run.py#L452)（表に無い）　PR 修正ループのロックが指す run が running でない、司令塔の runtime が違う、サイクルが無い、最新のサイクルが source head の planning でない、ロック・run・cycle の記録が通常ファイルの JSON object でない場合に拒否する。
- [review_run.py:498](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/pr-review/scripts/review_run.py#L498)（表に無い）　planning が検査済みの v2 でない、1 回枠の証跡（.reservation・.recovery）が無い・別の PR/HEAD/revision・--self-review-owner と owner_id が不一致、roles.json が rejection を持つ・別の PR 向け・runner の batch が無い・司令塔自身への割り当てでないなら prepare を拒否する。
- [review_run.py:774](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/pr-review/scripts/review_run.py#L774)（表に無い）　--self-review-owner を --self-review-planning なしで渡すと拒否する。
- [review_run.py:1443](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/pr-review/scripts/review_run.py#L1443)（表に無い）　司令塔自身の自己レビューで、保存・後片付けの後に実行記録を success に確定できなければ、公開先 2 件を保存前へ戻して（他の保存が入っていれば残して）check: complete.run_record の stop の拒否を返す。やり直しは無い。

### `claude-shell-1322-v1`（#1325・#1326・#1368、PR #1360）: 11 件（表にある 0・表に無い 6・判断が分かれる 5）

- [secret_scan.py:71](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/scripts/secret_scan.py#L71)（判断が分かれる）　scan-range・commit-scan の Gitleaks が非 0 で終わる、起動できない（OSError）、または事前の git log が失敗・標準エラーを出したとき ScanFailed で失敗する（commit-scan は終了コード 1、scan-range は Gitleaks の終了コードを保つ）。　近い表の行: loop-base-conflict.md:41（B-89b）、resume-finish.md:23-24（A-75a・A-75b）
- [secret_scan.py:114](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/scripts/secret_scan.py#L114)（表に無い）　commit-scan が、登録先の linked worktree の root でない、policy default が blog 以外、.gitleaksignore または（default で）.gitleaks.toml が作業ツリーにある、base に .gitleaks.toml がある、base の取得が 1 行にならない等のとき終了コード 2 で拒否する。
- [secret_scan.py:139](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/scripts/secret_scan.py#L139)（表に無い）　body-scan が、本文のパスが絶対パスでない・ファイルでない・cwd の所有者が実行ユーザーでないとき終了コード 2、検査が失敗または検出ありのとき ScanFailed（終了コード 1）で拒否する。
- [workspace_ops.py:49](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/scripts/workspace_ops.py#L49)（判断が分かれる）　route（which・show）が、registry か target が絶対パスでない（41）、target が - で始まる（43）、tools.workspace の呼び出しが非 0 または標準エラーを出した（49）、TOOL_ROOT 以外から実行された（57）ときに WorkspaceError で終了コード 2 を返す。　近い表の行: entry-base.md:23（A-3a）、entry-base.md:20（A-1b）
- [workspace_ops.py:62](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/scripts/workspace_ops.py#L62)（判断が分かれる）　assert-working-root が、cwd が絶対パスでない（62）、または working_root（tools/workspace/locate.py:39-55）が、登録先を決められない・cwd の物理 root でない・登録された clone そのもの・linked worktree でないとき終了コード 2 で拒否する。　近い表の行: loop-base-conflict.md:29（B-86c）、task-flow.md:59（A-66c）
- [implement_task.py:386](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/issue-to-pr/scripts/implement_task.py#L386)（判断が分かれる）　担当への依頼文に、シェルのコマンドが拒否された・承認待ちになったら別の方法で実行せず、できなかったことや確認できなかったことを報告する規則（read_only・exceptions・writer の 3 つの権限別）を足した。review_design.py:221・review_spec.py:320 も同じ read_only の規則を依頼文に足す。　近い表の行: task-flow.md:30-31（A-58c・A-58d）
- [SKILL.md:97](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/review-fix-planning/SKILL.md?plain=1#L97)（表に無い）　reproduction worktree の後片付けで、照合が通らない・Git が拒否した・削除が拒否された・承認を求められたとき、--force や別の削除に切り替えず WT/REPRO_ROOT の完全パスと理由を報告して残す。
- [execution.md:413](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/review-fix-planning/references/execution.md?plain=1#L413)（表に無い）　push 後も LAND_ROOT の clone に preserved_commits に載らない試行の commit が残り得るため、LAND_ROOT はエージェントが消さず、保持して完全パスを報告する。
- [SKILL.md:90](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/review-verify/SKILL.md?plain=1#L90)（表に無い）　隔離 worktree の後片付けで、一時 clone に別の linked worktree が残る・確かめられない・Git が拒否・削除が拒否された・承認を求められたときは消さずに完全パスと理由を報告して残す（親領域を消すと別の worktree の管理情報も消えるため）。
- [git.py:16](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/tools/workspace/git.py#L16)（表に無い）　GIT_DIR・GIT_WORK_TREE・GIT_COMMON_DIR が環境にあれば reject_git_location_overrides が WorkspaceError で拒否する（workspace_ops route・locate.working_root・secret_scan が呼ぶ）。
- [git.py:70](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/tools/workspace/git.py#L70)（判断が分かれる）　origin_url が、origin の設定を読めない（70）、解析できない（74）、リポジトリのローカル設定（local・worktree のスコープ）から URL を 1 つに決められない（80）、origin が未設定（83）のとき WorkspaceError で拒否する。which（route check）の経由で登録先の判定が止まる。　近い表の行: entry-base.md:23（A-3a）、entry-base.md:20（A-1b）

### 修復のプロセスグループ（#1074、PR #1370）: 3 件（表にある 0・表に無い 0・判断が分かれる 3）

- [SKILL.md:217](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/pr-review-fix-loop/SKILL.md?plain=1#L217)（判断が分かれる）　interrupted_repair・resources の停止確認で、修復を実行した loop.py の終了を確かめられない、process_group が特定できない（null で notes にも無い）、生きたメンバーがいないことを 2 回続けて確かめられないときは、ロックと資源を残し完全パスと理由を報告して止まる（条件 3）。同じ run で起動し直さない（条件 5）。　近い表の行: loop-run-state.md:57（B-79b）
- [loop.py:1305](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/pr-review-fix-loop/scripts/loop.py#L1305)（判断が分かれる）　修復コマンドや probe が期限切れになり、プロセスグループの停止を /proc で 2 回続けて確かめられない（猶予 5 秒）、または確認の中断・回収の期限切れのとき、ProcessStopUnconfirmed を上げる。呼び出しの _repair_target（6247・6329 行）は修復の記録を started のまま残し、終了コード 3・stage state・interrupted_repair で拒否する。　近い表の行: loop-run-state.md:57（B-79b）、loop-base-conflict.md:70（loop.py finish の interrupted_repair）
- [loop.py:7835](https://github.com/usaturn/agent-workspace/blob/afa8ae47e9d6979a60dd2268f41b6c54373ade29/.agents/skills/pr-review-fix-loop/scripts/loop.py#L7835)（判断が分かれる）　finish が、停止を確認できない資源（resources）や結果の無い修復・probe があるとき、ロックを保持し、終了コード 7（resources）・3 の拒否で recover へ案内する。errors に interrupted_repair の process・process_group を含める。　近い表の行: loop-run-state.md:56-57（B-79a・B-79b）

### base の照合と Issue の終端（#1191、PR #1392）: 17 件（表にある 0・表に無い 10・判断が分かれる 7）

`b3040a38`・`8944185c`・`f3866a11`・`2635f4a8` など。`finalize.py:1365` の `ops=issue` 自体は以前からあるため追加に数えず、照合先がある run だけ更新を終端に移した差を数える。位置は `34588b79`。

- `loop.py:2878–2890`（表に無い）　作り直しで前の `merge-target.json` が読めないか base がないと、照合先を引き継がずに `start` を拒否。
- `loop.py:2929–2937`（表に無い）　前の run が照合先を持ち、`--launch-from` とともに同じ `--merge-into` を指定しないと拒否。
- `loop.py:2938–2942`（判断が分かれる）　空の `--merge-into`、または `--issue-number` なしの指定を拒否。入力の組の拒否（`loop-cycle-end-1`）に近いが、このオプションの条件は未記載。
- `loop.py:2959–2962`（判断が分かれる）　PR の base が `--merge-into` と違えば、run の作成前に拒否。A-73c は対象の照合を扱うが、この helper の確認を記載していない。
- `loop.py:3082–3086,3110–3112,8597–8600`（表に無い）　照合先のローカル記録を書けなければ `start` は成功せず、ロックを解放して `internal` を返す。
- `issue-to-pr/SKILL.md:1260`（表に無い）　`start` の `merge_into` が `BASE` と違えば `cycle-begin` へ進まず、その run を中止して始め直す。
- `base-conflict.md:33–34`（表に無い）　記録した base と PR が違えば取り込み・push をしない（条件 3）。
- `base-conflict.md:232–233`（表に無い）　push 直前に同じ不一致があれば push せず、未公開と照合して 7 節で戻す（条件 3）。
- `finalize.py:1411–1443,1503–1505`（表に無い）　照合先が読み取り不能・通常ファイルでない・形式不正・別の PR なら `gh` を呼ばず終了コード 2。
- `finalize.py:382–397,1329–1330`（判断が分かれる）　PR の base が照合先と違えば `base_mismatch`。投稿・マージ前またはマージ後の各照合で停止し、マージ後なら Issue は更新しない。A-73c や C-31h は対象・競合の照合を扱うが、finalize で base が変わったときの拒否は記載していない。
- `finalize.py:762–799`（判断が分かれる）　照合先があるとき `mergeCommit.oid` が確認できなければ、同じ HEAD が `MERGED` でも `merge_unconfirmed` の読み取り待ち。`loop-finalize-followup-5` は同じ待ちを扱うが追加条件はない。
- `finalize.py:823–850,1135–1146,1333–1334`（判断が分かれる）　マージ後の base の先端・compare の読み取りが失敗すれば `record_unconfirmed`。`fix-finalize-3` のマージ後の読み取り待ちに近いが、照合するものが異なる。
- `finalize.py:1335–1347`（表に無い）　compare が `identical`・`ahead` でなければ `merge_not_in_base` とし、Issue を更新しない。
- `issue-to-pr/SKILL.md:1304–1309`（表に無い）　照合先があるのに `merge` がないか `merge.base` が `BASE` と違えば、記録・close を行わず、マージ後の失敗として記録する。
- `issue-to-pr/SKILL.md:1311`（判断が分かれる）　ボード子の終端で claim を失っていれば、対象 Issue の記録・close を行わない。既存の実行記録の所有確認と同じ方針だが、対象の書き込みが異なる。
- `issue-to-pr/SKILL.md:1313–1323`（判断が分かれる）　対象 Issue への記録・close と確認に失敗したら主結果のマージと分けて記録し、不明な書き込みは照合してから次を判断する。C-31n は finalize 自身の更新を扱う。
- `issue-followup-after-merge/SKILL.md:25,113–114`（表に無い、`070d4187`）　追加 PR の base が `main` 以外なら、単独起動でも `route: followup` からの引き継ぎでも `--merge` を適用しない。オプションの不適用を 1 件と数える。run 自体は止めず、追加 PR を作り、マージとマージ後の確認を案内する（同 `:161`）。

`issue-followup-after-merge/SKILL.md:164` は Issue の記録と close を既存の `finish` に限る手順（C-31n-3 に記載）、同 `:256,258,268` は同じオプション不適用後の選別の説明なので、別の条件には数えない。`issue-to-pr/SKILL.md:29,1241` の上流向けの `--merge` 不適用は従来からあり、`planning-parallel-issues` の変更は従来の統合用 branch での制限を外したものなので、どちらも追加に数えない。

### 計画記録の照合（#1002、PR #1390）: 1 件（表にある 0・表に無い 0・判断が分かれる 1）

- `loop.py:3933–4015,5270–5284`（判断が分かれる、`bf06d6b9`）　通常の `planning.json` が読めない・判断の記録と一致しない・判断があるのに v2 の `decide` が無ければ、ハッシュの固定と保存の前に `planning_incomplete` で拒否。B-70b は判断の記録の不整合を扱うが、計画ファイルを別に照合する条件はなかった。

### ユーザー用スキルの導入（#921、PR #1389）: 1 件（表にある 0・表に無い 1・判断が分かれる 0）

- `.devcontainer/user-skills.py:309–318,502–505`・`.devcontainer/install_beforehand.bash:847–849`（表に無い、`11063f48`）　modern-web-guidance の導入が失敗するか、CLI が成功しても必要なディレクトリが無い・読めない・空のとき、導入済みとせずセットアップを失敗にする。新しいスキルの導入と事後検査をまとめて 1 件とした。

### 今回の差分で追加の停止・拒否・待ちがない PR

- PR #1391（#1384）: 0 件。`issue_budget.py:157–245` は再起動区間の除外と残り時間の計算を変えたが、停止の根拠となる予算上限や既存の入力拒否は追加していない。
- PR #1394（#1287）: 0 件。`pr-review-fix-loop/references/records.md:94,286`・同 `SKILL.md:260,270` の変更は出力・報告の説明。基準測定のシナリオ・live 実行のスクリプトは `evals/` にあり、逆引きの対象から除いた。
- PR #1388（#1382）: 0 件。評価用 README の入力パスの説明であり、逆引きの対象から除いた。

## 同時期の変更

| Issue・PR | 対象版との関係 |
|---|---|
| [#1311](https://github.com/usaturn/agent-workspace/issues/1311)・[#1321](https://github.com/usaturn/agent-workspace/issues/1321) | 1 回目のとおり、PR #1317（`0a273a12`）と PR #1329（`1bddb1c1`）は 1 回目の対象版の祖先で、今の対象版にも含まれる。 |
| [#1352](https://github.com/usaturn/agent-workspace/issues/1352)〜[#1355](https://github.com/usaturn/agent-workspace/issues/1355)（このボードの追補） | 今の対象版に含まれる。PR #1393 時点の逆引きの 21 件は、表にある 19・合わない 1・表に無い 1。後の 2 件は今回の子への追補に記載した。 |
| [#1284](https://github.com/usaturn/agent-workspace/issues/1284)・[#1285](https://github.com/usaturn/agent-workspace/issues/1285)（[PR #1343](https://github.com/usaturn/agent-workspace/pull/1343)・[PR #1362](https://github.com/usaturn/agent-workspace/pull/1362)、`loop-convergence-v1`） | 今の対象版に含まれる。逆引きの 29 件の内訳は、表にある 4・表に無い 21・判断が分かれる 4（上の「別のボード・別の変更が足した箇所」）。 |
| [#1320](https://github.com/usaturn/agent-workspace/issues/1320)・[#1344](https://github.com/usaturn/agent-workspace/issues/1344)・[#1345](https://github.com/usaturn/agent-workspace/issues/1345)（[PR #1342](https://github.com/usaturn/agent-workspace/pull/1342)・[PR #1351](https://github.com/usaturn/agent-workspace/pull/1351)、司令塔の登録と自己レビュー） | 今の対象版に含まれる。逆引きの 21 件が同じ（表にある 1・表に無い 10・判断が分かれる 10）。 |
| [#1325](https://github.com/usaturn/agent-workspace/issues/1325)・[#1326](https://github.com/usaturn/agent-workspace/issues/1326)・[#1368](https://github.com/usaturn/agent-workspace/issues/1368)（[PR #1360](https://github.com/usaturn/agent-workspace/pull/1360)、`claude-shell-1322-v1`） | 今の対象版に含まれる。逆引きの 11 件が同じ（表に無い 6・判断が分かれる 5）。[#1322](https://github.com/usaturn/agent-workspace/issues/1322) のボードの、シェル操作の移行・承認回数の検証はそのボードの作業で、1 回目と同じくこの統合評価の達成件数に含めない。 |
| [#1074](https://github.com/usaturn/agent-workspace/issues/1074)（[PR #1370](https://github.com/usaturn/agent-workspace/pull/1370)、修復のプロセスグループ） | 今の対象版に含まれる。逆引きの 3 件（判断が分かれる 3）が同じ。 |
