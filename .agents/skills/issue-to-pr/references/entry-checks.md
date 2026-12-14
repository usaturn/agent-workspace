# 入力・所有者・競合の確認の詳細

`issue-to-pr` の [SKILL.md](../SKILL.md)（以下、本体）の 2 章「入力・所有者・競合の確認」のうち、番号付きの手順 2・4・5 の詳細である。手順 1・3 と、2・4・5 の順と主な分岐は本体にある。読む時点は、本体の 2 章の案内に従う。

- 本体やほかの文書の「2 章の 2」「2 章の 4」「2 章の 5」は、この文書の同じ番号の見出しの下を指す。番号は本体の 2 章の手順の番号と同じである。
- 「N 章」「N 章の M」や節名（「着手前の確認の拒否の扱い」「停止時の報告」など）は、断りが無ければ本体の章・節・手順を指す。指した節に分割先の案内があれば、その案内に従って読む。
- `$SKILL_DIR` は、スキルのルート（この `references/` の親）を指す。
- この文書の「`session-workflow.md`」は、`planning-parallel-issues` の [session-workflow.md](../../planning-parallel-issues/references/session-workflow.md) を指す。

## 2 章の 2（入力の解決、対象の確定、設定の検査）

2. スキルの実ディレクトリを `SKILL_DIR`、親 main worktree を `PARENT` とする。PARENT は親 checkout の `.agents/scripts/agent_tmp.py root` の手順で取得する。現在の checkout を cwd として、読み取り専用 helper を実行する。`INPUT` は、**利用者が書いた引数の先頭から、Issue の参照とオプション（`--implement` とその値、`--spec-review` とその値、`--design-review` とその値、`--plan-review` とその値、`--base` とその値、`--merge`、ループ用オプションとその値）のうち最後のものまでを、書かれたまま切り出した文字列**である。その後ろに続く自然文（「推奨案で進めて」など）は含めない。1 つの文字列として渡し、語を足したり並べ替えたりしない。最後の Issue・オプションより前に自然文があれば、取り除かずにそのまま渡す。helper の拒否（exit 2）は、2 章の「着手前の確認の拒否の扱い」で原因を分けてから停止を判断する。例: 引数が `#12 --merge --max-cycles 2 推奨案で進めて` なら、`INPUT` は `#12 --merge --max-cycles 2`。
   - `planning-parallel-issues` で親 Issue から子を選択してこのスキルへ引き継ぐ場合は、親選択を依頼する自然文は除き、**選んだ子の完全 URL の後ろに、利用者が元のメッセージで指定したオプションの文字列（順序・値・相対位置を保持）をそのまま続けた文字列**を `INPUT` とする。書かれていない `--merge`・レビューオプション・`--base`・既定値を補わず、不正なオプション・不足値・重複も修復せずに渡す。helper が拒否したら2 章の「着手前の確認の拒否の扱い」に従う。

   ```bash
   uv run --project "$PARENT/tools/devenv" --locked python "$SKILL_DIR/scripts/resolve_issue.py" -- "$INPUT"
   ```

   - 受け付ける表記: `https://github.com/<owner>/<repo>/issues/N`、`<owner>/<repo>#N`、`<name>#N`（`projects.toml` の名前。ワークスペースはリポジトリ名の部分）、`#N`。どれも `projects.toml` に登録されたリポジトリだけ
   - `#N`: **現在の checkout の origin** で解決する。どのリポジトリかを番号で推測しない。
   - 成功: exit 0、`repo/name/number/url/title/body/merge/implement/spec_review/design_review/plan_review/base` の JSON。`merge` は `--merge` が無ければ `null`、あれば `{"loop_args": [...]}`（`start` に足す引数の列。パスは絶対パス）。`implement` は `--implement` の値か `null`。`spec_review` は `--spec-review` の値か `null`。`design_review` は `--design-review` の値か `null`。`plan_review` は `--plan-review` の値か `null`。`base` は `--base` の値か `null`。**最初に `repo` と `title` を利用者に表示する。**失敗: exit 2、stderr（`--merge` なしのループ用オプション、未知のオプション、`--merge`・`--implement`・`--spec-review`・`--design-review`・`--plan-review`・`--base` の重複、値の無い `--implement`・`--spec-review`・`--design-review`・`--plan-review`・`--base`、`--base` の不正な branch 名、`--fresh-review` を含む）。失敗時は副作用に進まず、2 章の「着手前の確認の拒否の扱い」に従う。
   - `gh issue view` の成功だけでは Issue と証明できない。helper は返された URL の `/pull/`・不一致・closed を拒否する。
   - **ボードの親の直接入力の判定（実行記録の準備より前）:** `resolve_issue.py` 成功 JSON の `body` のコードフェンス外・行頭に親 board 開始マーカー `<!-- planning-parallel-issues:board:` がある（かつ子マーカー `<!-- planning-parallel-issues board:... -->` ではない）ことを確認した場合、このスキルは親からの子の選択や親丸ごとの実装を担当しないため、**4 章の実行記録の準備・設定検査（`check-options` 等）・worktree・claim に進む前に対象外として案内のみで停止する**。親を丸ごと実装せず、自動で親選択へも戻らない。利用者に `planning-parallel-issues`（Pi の `/sp-*`・`/skill:*` 限定セッションでは `/skill:planning-parallel-issues` 等）で子を選ぶか、実装したい子の URL・`#番号` を直接指定して再開するよう案内して終える。なお、子マーカー `<!-- planning-parallel-issues board:... -->` がある子、native Sub Issue があるだけの通常 Issue、コードフェンスや引用内の例としてマーカーが書かれているだけの Issue はこの対象外判定で止めない。
   - 成功 JSON の `name` で `repository-ownership` の `project_clone`（ワークスペースなら main worktree）を求め、**TARGET_ROOT（対象 repository の checkout）** を確定する。求められないとき、登録された `path` に何も無い（clone が無いだけ）なら、`project_clone` が案内する `prepare <name>` を 1 回実行してから `project_clone` をやり直す（AGENTS.md の「clone が無ければ」の手順）。`path` に別のリポジトリやファイルがある、`prepare` が失敗した、またはやり直しても求められないときは、2 章の「着手前の確認の拒否の扱い」に従う。入力・所有者を確定できずに止まる場合は、session・ledger を作らない。以降の ref・branch・worktree・fetch 検査は `git -C "$TARGET_ROOT" ...` で行い、起動元の親 checkout の一覧でプロジェクトを検査したことにしない。
   - **対象が確定したら（ボード親でないと確認した後）、設定検査の前に 4 章の「実行記録の準備」を行う。**`inspect` を行ったときは、その `metadata`（見積もり）と `size` を報告し、観測不能・旧書式・壊れ/未知・L/XL でも停止しない（4 章）。
   - `merge` が `null` でなければ、続けて**親の main worktree の** `loop.py` でループ用オプション・司令塔の登録・agent-runner の設定を検査する。司令塔の `--controller-runtime` と、現在のモデルを得られた場合だけ `--controller-model` を渡し（「ランタイムごとの違い」）、その後に `loop_args` の要素を順に、それぞれ 1 つの引数として渡す。

     ```bash
     uv run --project "$PARENT/tools/devenv" --locked python \
       "$PARENT/.agents/skills/pr-review-fix-loop/scripts/loop.py" check-options \
       --controller-runtime "<ランタイム>" [--controller-model "<現在のモデル>"] <loop_args の各要素>
     ```

     `loop_args` が空なら司令塔の引数だけで実行する（既定の雛形を検査する）。exit 0 なら、出力の `options`・`assignments` を Spec の決定記録に写し、出力の `controller.model` を保持する（5 章の `start` の `--controller-model`・`MODEL_NAME`・実行記録の `model` に使う）。exit 2 なら `reason`（argparse の拒否は stderr）を読み、2 章の「着手前の確認の拒否の扱い」に従う。停止する場合は理由を利用者に伝える。検査が通るまで worktree・Herdr・claim のどれにも触れない。
   - `merge` が `null` なら、`loop.py check-options` の代わりに、実行記録の `model` を `controller_runtimes.py resolve` で決める。`--model` は現在のモデルを得られた場合だけ渡す。

     ```bash
     uv run --project "$PARENT/tools/devenv" --locked python \
       "$PARENT/.agents/scripts/controller_runtimes.py" resolve --runtime "<ランタイム>" [--model "<現在のモデル>"]
     ```

     exit 0 なら出力の `model` を保持する。exit 2 なら標準エラー出力の理由を読み、2 章の「着手前の確認の拒否の扱い」に従う。
   - `--merge` の有無と関係なく、続けて Plan の実装の担当を検査する。`implement` が `null` でなければ `--implement <implement の値>` を付け、`null` なら付けない。

     ```bash
     uv run --project "$PARENT/tools/devenv" --locked python "$SKILL_DIR/scripts/implement_task.py" check [--implement <値>]
     ```

     exit 0 なら、出力の `assignment`（`agents`・`fallback`）と `self` を Spec の決定記録に写す。exit 2 なら `reason`（設定に無い agent、`agents` が 2 つ以上、`implement` の役割の `writes = false` など）を読み、2 章の「着手前の確認の拒否の扱い」に従う。停止する場合は理由を利用者に伝える。検査が通るまで worktree・Herdr・claim のどれにも触れない。
   - 続けて、`--merge` の有無と関係なく、Spec レビュー（1 章の `--spec-review`）の有効／無効を決める。`spec_review` が `null` なら `review_spec.py` を実行せず、Spec の決定記録に「Spec レビュー: 無効（`--spec-review` なし）」と書く。雛形に `spec-review` の節があっても有効にしない。`null` でなければ、`--spec-review <spec_review の値>` を付けて Spec レビューの担当（`workflows.issue` の `spec-review`）を検査する。

     ```bash
     uv run --project "$PARENT/tools/devenv" --locked python "$SKILL_DIR/scripts/review_spec.py" check --spec-review <spec_review の値>
     ```

     exit 0 なら、指定した値と、出力の `assignment`（`agents` は指定した値、`fallback` は雛形にあればその値）と `self` を Spec の決定記録に写す。exit 2 なら `reason`（設定に無い agent、`fallback` と同じ名前の agent、`spec-review` の役割の `writes = true` など）を読み、2 章の「着手前の確認の拒否の扱い」に従う。停止する場合は理由を利用者に伝える。検査が通るまで worktree・Herdr・claim のどれにも触れない。
   - 続けて、`--merge` の有無と関係なく、設計レビュー（1 章の `--design-review`）の有効／無効を決める。`design_review` が `null` なら `review_design.py` を実行せず、Spec の決定記録に「設計レビュー: 無効（`--design-review` なし）」と書く。雛形に `design-review` の節があっても有効にしない。`null` でなければ、`--design-review <design_review の値>` を付けて設計レビューの担当（`workflows.issue` の `design-review`）を検査する。

     ```bash
     uv run --project "$PARENT/tools/devenv" --locked python "$SKILL_DIR/scripts/review_design.py" check --design-review <design_review の値>
     ```

     exit 0 なら、指定した値と、出力の `assignment`・`self` を Spec の決定記録に写す。exit 2 なら `reason`（設定に無い agent、`fallback` と同じ名前の agent、`design-review` の役割の `writes = true` など）を読み、2 章の「着手前の確認の拒否の扱い」に従う。停止する場合は理由を利用者に伝える。検査が通るまで worktree・Herdr・claim のどれにも触れない。
   - 続けて、`--merge` の有無と関係なく、この run の Plan レビューの指定（1 章の `--plan-review`）を確認する。`plan_review` が `null` なら `review_plan.py check` を実行しない。雛形に `plan-review` の節があっても新しいレビューは依頼しない。Spec の決定記録には、引き継いだ記録の続きを行わない run だけ「Plan レビュー: 無効（`--plan-review` なし）」と書く。引き継いだ記録の続きを行う run は 1 章の記録の書き方に従う。`null` でなければ、`--plan-review <plan_review の値>` を付けて Plan レビューの担当（`workflows.issue` の `plan-review`）を検査する。

     ```bash
     uv run --project "$PARENT/tools/devenv" --locked python "$SKILL_DIR/scripts/review_plan.py" check --plan-review <plan_review の値>
     ```

     exit 0 なら、指定した値と、出力の `assignment`・`self` を Spec の決定記録に写す。exit 2 なら `reason`（設定に無い agent、`fallback` と同じ名前の agent、`plan-review` の役割の `writes = true` など）を読み、2 章の「着手前の確認の拒否の扱い」に従う。停止する場合は理由を利用者に伝える。検査が通るまで worktree・Herdr・claim のどれにも触れない。

## 2 章の 4（`survey` と、競合・先行条件の検査）

4. まず対象の checkout で remote 追跡 ref を更新してから `issue-followup-after-merge` の `survey` を実行し、既存の関連 PR（マージ済み・open）と資源を振り分ける。`STATE` の置き場所（`STATE_SESSION`）と `--resume-state` の規則は `.agents/skills/issue-followup-after-merge/SKILL.md` の 2 章に従う。

   ```bash
   git -C "$TARGET_ROOT" fetch origin --prune
   uv run --project "$PARENT/tools/devenv" --locked python \
     "$PARENT/.agents/skills/issue-followup-after-merge/scripts/followup.py" survey \
     --state "$STATE" [--resume-state "$PRIOR_STATE"] -- "$INPUT"
   ```

   `survey` が終了コード 2 を返したら、標準出力の `error` を読む。API・Git の一時的な失敗（ネットワーク、API の 5xx・rate limit、接続・応答のタイムアウト）なら、間をおいて、同じ `STATE_SESSION` の中の新しい `--state` のパスで 1 回だけ実行し直す（`survey` は既にあるパスを上書きしない）。実行し直したら `STATE` をその新しいパスにし、以降の工程（下の `route` の表の報告、`followup` の引き継ぎの `recheck`・`finish`）はそれを使う（失敗した最初のパスには state が書かれていない）。この run が組み立てた入力の誤りなら、`.agents/recoverable-failures.md` の (a) として直して実行し直す。それ以外の拒否、または実行し直しても終了コード 2 なら、判定できないまま進めず理由を報告して止まる（競合を判定できないまま進むと、他者の作業を横取りしうる。`STATE` が未作成で `STATE_SESSION` が空なら `agent_tmp.py rm` で削除し、何か残っていれば完全パスを報告する）。終了コード 0 のとき、ボードの子は 2 章の 5 の `BASE` の決定・照合まで続けて行う。その後、一般 Issue は下の「一般 Issue の `route` と `resume_check` の順」、ボードの子は 2 章の 5 の停止条件に従い、該当する `route` の操作を行う。

   | `route` | 次の操作 |
   | --- | --- |
   | `initial` | `STATE_SESSION` は以降使わないため `uv run --no-project python "$PARENT/.agents/scripts/agent_tmp.py" rm "${STATE_SESSION:?}"` で削除し、従来どおり下の残りの検査（コメントの担当、未完了の先行 Issue など）を行って続ける |
   | `open_pr` | 停止の前に、2 章の「着手前の確認の拒否の扱い」に従い `survey` を 1 回取り直し、新しい `route` に従う。関連 PR が残れば `STATE` を残し、完全パスを報告し、下の案内のとおり PR の URL と base で再開を案内する |
   | `blocked` | 従来どおり止まり、`STATE` を残して完全パスと `survey` の理由（資源のパス・branch・SHA・分類）を報告する。ただしボード子（`<!-- planning-parallel-issues board:... -->`）で、`survey` の `related_prs` に `MERGED` の PR が無く、`survey` の理由が既存の worktree・branch（`dirty`・`unknown`）だけで claim が無いときに限り、止まる前に下の検査の「既存 worktree、ローカル・remote branch」の再利用の判定に進み、安全に再利用できると確認できなければ止まる（確認できて続けるときは、`initial` の行と同じく `STATE_SESSION` を `uv run --no-project python "$PARENT/.agents/scripts/agent_tmp.py" rm "${STATE_SESSION:?}"` で削除する）。一般 Issue でも、`resume_check` が `inherit` で、`survey` の理由が既存の worktree・branch（`dirty`・`unknown`）だけで claim が無いときに限り、`related_prs` に `MERGED` が無ければその停止だけを免除する（下の「一般 Issue の `route` と `resume_check` の順」に従い、残りの検査と 2 章の 5 を省略しない）。`MERGED` の PR がある、claim がある、または停止理由に `dirty`・`unknown` 以外の分類の資源があるときは、他者の作業かマージ後の残作業で、この run が引き継ぐ根拠が無いため免除しない（条件 3）。マージ後の残作業は資源を整理するか前の `STATE` を引き継いで `issue-followup-after-merge` で進めるよう案内する |
   | `followup` | `.agents/skills/issue-followup-after-merge/SKILL.md` をファイルとして読み、3 章（残作業の切り分け）から続ける。解決・検査済みのオプション（`implement`・`spec_review`・`design_review`・`plan_review`・`merge.loop_args`）と準備済みの実行記録をそのまま持ち込む。マージ済みの資源が残っていることを理由に止まらない。引き継ぎ先でも `issue-to-pr` の `$SKILL_DIR` は `ISSUE_TO_PR_DIR`（`$PARENT/.agents/skills/issue-to-pr`）、`followup.py` は `FOLLOWUP_DIR`（`$PARENT/.agents/skills/issue-followup-after-merge`）として使い分ける |

   **一般 Issue の `route` と `resume_check` の順:** 一般 Issue では、4 章の「実行記録の準備」で保持した `adopt`・`resume_check` の結果と `survey` の `route` を次の順に見る（ボードの子には適用しない）。
   1. `open_pr`: `adopt` の終了コード 1 や `resume_check` の結果にかかわらず、その行に従って `survey` を取り直す。`open_pr` のままなら実際の `baseRefName` で案内して止まる。別の `route` になったら、その結果で以下の順に進む。
   2. それ以外（`followup`・`initial`・`blocked`）で `adopt` が終了コード 0（`first`・`match`・`skipped_no_resources`）なら次の判定に進む。終了コード 1（`mismatch`・`unknown`）なら route の操作・claim・worktree の作成や利用の前に、想定された停止として止まる。今回の base と、照合できた場合は記録された base、出力の `reasons` と、あれば `evidence` を「着手前の確認の拒否の扱い」と「停止時の報告」に従って報告する。実行記録は `stopped` で投稿する。`base.pending.json` は `base.json` にせず、次の照合で採用済みの base として扱わない。
   3. `followup`: `base.json` が無ければ引き継がずに止まる。あればその行に従い、`base.json` とその `branch`（`BASE`）を引き継ぐ。`resume_check` の結果で route を上書きしない。
   4. それ以外（`initial`・`blocked`）で `resume_check` が `stop` または終了コード 2: 2 章の「着手前の確認の拒否の扱い」で原因を分ける。実行し直して判定を取得できたら新しい結果を使う。止まる場合は、当たった分岐・理由・条件の番号と、取得できた `reasons`・`resources`・`checks` を報告する（終了コード 2 の分類は「停止時の報告」）。
   5. `blocked` で `resume_check` が `inherit`: `related_prs` に `MERGED` が無く、`survey` の理由が既存の worktree・branch（`dirty`・`unknown`）だけで claim が無いときに限り、その停止だけを免除する（`STATE_SESSION` は `initial` の行と同じく削除する）。2 章の 4 の残りの検査（open PR、claim、未完了の先行 Issue・必要な未マージ PR）と 2 章の 5 の `BASE`・権限の確認は省略せず、ほかの停止理由があれば止まる。すべて通ったときだけ 3 章で引き継ぐ。
   6. `blocked` でそれ以外の結果（`new`・`not_resume` で `survey` と食い違う）: 従来どおり止まる。
   7. `initial` で `new`・`not_resume`: 従来どおり続ける。

   **worktree 作成（または引き継ぎ再利用）より前に**次を検査する。どれかあれば、新規作業を作らず状態を報告する。古い claim も横取りしない。`--merge` があっても、既存の PR をループに乗せない。
   - 同じ Issue に対応する open PR（`issue-followup-after-merge` 2 章の 5 の `survey` の `open_prs` と同じ定義で確認し、最初のページだけで判定しない）。タイトルや本文で対象 Issue の番号に言及しているだけの PR（別 Issue の PR の検証理由・残件の説明など）は対応 PR に数えず、それを理由に止まらない。
   - 他セッションの `refs/heads/agent-claims/issue-N`、コメントに記録された未解放の担当（ただしこの run が取得して保存した同一 `(repo, Issue, ref, CLAIM_SHA)` だけは以降の再確認で他者 claim に数えない。remote の ref が保存した `CLAIM_SHA` と異なる SHA に変わっていた場合は失権として即停止し、再取得も削除もしない）
   - 対象 repository の既存 worktree、ローカル・remote branch（`issue-N` は番号の境界で照合し、N=58 と N=580 を混同しない。`survey` が `merged` と分類した資源は競合に数えない）。ただしボード子（`<!-- planning-parallel-issues board:... -->`）で、open PR・他者 claim・先行条件違反のいずれも無い場合に限り、既存 worktree/branch を検出した時点で一律停止せず、まず 2 章 5 の `BASE` および `session-workflow.md`「実行側の事前確認と claim」の 6 に従って状態（`git status`）・`HEAD`・差分・既存 handoff（あれば）との整合を確かめ、安全に引き継いで再利用できると確認できた場合だけ停止を免除して 3 章で再利用する（安全な再利用を確認できない場合は従来どおり停止して状態を報告する。一般 Issue は `resume_check` が `inherit` のときだけ 3 章で引き継ぎ、それ以外は従来どおり停止して状態を報告する）
   - 未完了の先行 Issue・必要な未マージ PR（ボード子は `session-workflow.md`「実行側の事前確認と claim」の厳密な先行条件を適用し、単なる `closed` ではなく `state_reason=completed`・対象 branch への必須 PR マージ・利用可能な入力を確認し、`not_planned`・`duplicate`（重複先を確認）・計画だけの早いゲートを実装の完了とみなさない）
   既存の open PR で止まるときは、その PR の URL と base（`gh pr view <PR> --repo "$REPO" --json url,baseRefName`）を報告に書き、再開の案内をする。案内には PR の URL を使う（番号だけでは、ループも pr-review も親の origin の PR として解決する）。base によらず、同じリポジトリの PR には利用者の `/pr-review-fix-loop <PR の URL>`（Pi は `/skill:pr-review-fix-loop <PR の URL>`）を案内する。base が既定の branch（`main`）以外なら、単独起動のループは base を照合せず Issue も閉じないことを添え、マージ後の Issue の close は `/issue-followup-after-merge <Issue>` で行うよう案内する。ループを使えない PR（上流宛ての PR など）には、レビューだけなら `/pr-review <PR の URL>`（Pi は `/skill:pr-review <PR の URL>`。マージしない）で行えることを伝える。

   順序（`survey` から worktree の作成まで）と、worktree の作成直前・編集・push・PR 作成前の再確認は、本体の 2 章の 4 に定める。

## 2 章の 5（PR の向き先）

5. ボードの子が claim を扱うときに参照する文書と、「上流の branch を base に指定したとき」の案内は、本体の 2 章の 5 に定める。この文書には、次の 2 項目の詳細を定める。
   - **PR の向き先（`BASE`）:** ボードの子では、子本文の「状態と反映」・親 Issue（本文・コメント）・現状に合う既存の handoff・`--base` のうち指定があるものがすべて一致すれば、その branch を選ぶ。古い handoff は指定元にしない。どれにも指定が無ければ `main` とする。食い違えば黙って上書きせず、claim を取らずに止まって報告する。一般 Issue は 4 章で決めた値を使う。
     1. `survey` の直前の fetch に続けて、`survey` の後、route の操作（`followup` への引き継ぎを含む）より前に、4 章の `resolve`・`adopt` を実行する。ボードの子も `adopt` に `--checkout "$TARGET_ROOT"` を渡す。`resolve` には選んだ branch を渡し、`--source` は `--base` があれば `option`（ボードの指定と一致するときも）、ボードの指定だけなら `board`、どれも無ければ `default` とする。`resolve`・`adopt` が拒否されたら、2 章の「着手前の確認の拒否の扱い」に従う。この節で続けられると確認できず停止する場合は、claim を取らない。
     2. `adopt` の終了コード 1（`mismatch`・`unknown`）はその場で止まらず保持する。`open_pr` なら 2 章 4 の表に従って取り直し、その結果でも `open_pr` なら実際の `baseRefName` で案内して止まる。それ以外は route の操作・claim・worktree の作成や利用の前に止まり、今回の base と、照合できた場合は記録された base、出力の `reasons` と、あれば `evidence` を「着手前の確認の拒否の扱い」と「停止時の報告」に従って報告する。claim を取っていないので子へは書き込まない。終了コード 0（`first`・`match`・`skipped_no_resources`）なら次へ進み、以降は `base.json` の `branch` を `BASE` とする。`followup` には `base.json` があるときだけ、これと `BASE` を引き継ぐ。
     3. 既存の worktree・branch は、再利用を決める前（claim の前）に `base_info.py bind --base-info "$BASE_INFO" --checkout "$TARGET_ROOT" --branch "$FEATURE" --verify-only` で照合する（`FEATURE` は再利用する branch。実行に使う `uv` とスクリプトのパスは 3 章と同じ）。照合できなければ、2 章の「着手前の確認の拒否の扱い」に従い、記録した base と違う base の作業を混ぜないため再利用せずに止まる（条件 3）。
   - **`main` 以外の base と `--merge`:** `BASE` が `main` 以外でも、指定元（`--base`・ボードの指定）によらず `--merge` を適用し、`main` と同じ経路（最終の全体レビューをループの 1 サイクル目で代える・CI・ループ・finalize）で進める。5 章のとおり、ループの `start` に `--merge-into "$BASE"` を渡す。
