# Spec の決定記録と、Spec レビュー・builder check の詳細

`issue-to-pr` の [SKILL.md](../SKILL.md)（以下、本体）の 4 章「実行記録の準備」に続く工程の一覧（番号 1〜8）のうち、2（決定記録）と 4（Spec レビューと builder check）の詳細である。工程の順と、2・4 の要点は本体にある。読む時点は、本体の 4 章の工程の一覧の前にある案内に従う。

- 本体やほかの文書の「4 章の 2」「4 章の 4」は、この文書の同じ番号の見出しの下を指す。番号は本体の 4 章の工程の番号と同じである。
- この文書の 4 の「3 の `decide`」の 3 は本体の 4 章の工程 3（設計レビュー）を、「7 の後始末」の 7 は「設計のレビュー」の 7（後片付け）を指す。
- 「N 章」「N 章の M」や節名（「Spec のレビュー」「採用した SHA との照合と隔離」など）と、項目名（「base の解決（一般 Issue）」など）は、断りが無ければ本体の章・節・手順を指す。指した節に分割先の案内があれば、その案内に従って読む。
- `$SKILL_DIR` は、スキルのルート（この `references/` の親）を指す。

## 4 章の 2（決定記録）

2. Spec に **決定記録** を設け、各項目に「選択した案 / 検討した別案 / 選択理由 / 委任指示または停止条件」を残す。依頼にある質問・承認要求と通常の設計確認を区別する。`--merge` の有無と、渡すループ用オプション（`check-options` の `options`）、Plan の実装の担当（`implement_task.py check` の `assignment`。`--implement` で変えたか）、Spec レビューの有効／無効（無効なら「無効（`--spec-review` なし）」、有効なら指定した `--spec-review` の値と `review_spec.py check` の `assignment`）、設計レビューの有効／無効（無効なら「無効（`--design-review` なし）」、有効なら指定した `--design-review` の値と `review_design.py check` の `assignment`）、Plan レビューの有効／無効（有効なら指定した `--plan-review` の値と `review_plan.py check` の `assignment`。無効または引き継いだ記録の続きは 1 章の `--plan-review` の記録の書き方に従う）も書く。既定値（Hold の `skip`、雛形の implement の担当など）は既定の適用として書き、利用者の指定と書かない。会話の中の自然文で再開してオプションを引き継いだ run では、1 章の「会話の中の自然文による再開」の「記録」に従い、「オプションの引き継ぎ」に最初の起動の引数の原文、再開の指示の原文、確かめた根拠、引き継いだオプションを書く。作業する worktree の絶対パス・branch・最初の採用した SHA（3 章で控えた HEAD）は、「作業場所」として引き継ぎでない run も書く。隔離で作業 worktree が変わったときは、新しいパスをこの「作業場所」に書き足す（「採用した SHA との照合と隔離」）。引き継いだときは、前回の実行記録の URL、worktree、branch、HEAD SHA、`BASE`、`git status` が空だったこと、remote branch・open PR・claim が無いこと、fast-forward の前後の SHA（連鎖で引き継いだときは、fast-forward をしなかったこと、`selected.chain` の各 TASK_RECORD の絶対パス・Task 名・`revision` → `commit`、連鎖の commit の一覧、連鎖の起点（最初の `revision`）と今の `origin/<BASE>` の SHA）、複数候補なら選んだ候補と落とした候補・理由も書く。
   - `adopt` が `skipped_no_resources`、または欠落・未記録を挟んで古い記録の `base.json` と照合した `match` なら、その `state`、理由（`reasons`）、根拠（`evidence`。欠落・未記録の session、資源を確認した場合はその結果と除外した自分の claim、参照した古い `base.json`）を「base の解決（一般 Issue）」に従って決定記録に書く。

## 4 章の 4（Spec レビューと builder check）

4. **Spec レビューは `--spec-review` のときだけ行う。** 設計レビューを行った run では、その反映後の Spec を対象にする。決定記録まで保存したら、writing-plans の前に、`--spec-review` の有無で次のどちらか一方だけを行う。builder check と Spec レビューの両方は行わない。
   - **`--spec-review` のとき:** 4 章の「Spec のレビュー」の手順で、指定した担当に Spec をレビューさせ、採否を記録して採用分を反映する。Spec の規模、`--merge` の有無、Plan の実装の担当にかかわらず行う。brainstorming の builder check（新しい subagent に設計書を読ませる確認）はこの工程で代え、別に起動しない。`review_spec.py decide` が `next: plan` を返すまで（`stop` で止まった後は、「Spec のレビュー」の 6 で決め直すまで）writing-plans に進まない。
   - **`--spec-review` が無いとき:** `review_spec.py` を起動せず、Spec レビューを writing-plans に進む条件にしない。brainstorming の builder check を、決定記録まで書き終えてから 1 回だけ、brainstorming の手順どおり行い（`builder-check-prompt.md` で新しい subagent に Spec を読ませる。subagent を起動するツールが無いランタイムでは、このセッションが builder として読む）、結果を反映してから writing-plans に進む。brainstorming の手順は文書を書き終えた直後に builder check を起動するので、4 章の 1 の brainstorming の中で決定記録まで書いてから起動し、起動済みならここで改めて起動しない。ただし `--design-review` のある run では、4 章の 1 の brainstorming の中では builder check を起動せず、3 の `decide` が `continue` を返し、7 の後始末を終えた後に、反映後の Spec に対してここで 1 回だけ起動する。builder の問いは、brainstorming の 3 つの分類を委任の範囲に合わせて次のように扱う。決定記録・PR 本文には「builder check（brainstorming）」として書き、Spec レビューの結果と書かない。初回の builder check の結果は決定記録に残す。Plan の採用で再確認するときは「Plan のレビュー」の 7 で結果を記録する。
     - 回答済み（会話・Issue・リポジトリで答えが出ている）: Spec に書く
     - minor（作るものを変えずに決められる）: このセッションが決め、決定記録に自分の判断として書く
     - 利用者の判断（答えで作るものが変わる）: 利用者に留保された判断（1 章）・安全境界に当たるときだけ止まり、停止時の報告で尋ねる。答えで作るものが変わるだけなら、Issue の目的・明示の制約・既存の根拠で推奨案を選んで決め、決定記録に理由とともに書く（1 章の委任の範囲）
