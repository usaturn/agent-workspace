---
name: issue-to-pr
description: "Issue の URL・#番号を指定して『着手して』『実装して PR まで』『推奨案で進めて』と依頼されたときに使う。PR の番号・URL、PR レビュー・レビュー指摘の修正計画、ボードの親 Issue からの子の選択には使わない。対応する PR がマージ済みの Issue は、入力の確認の後で issue-followup-after-merge に引き継ぐ。"
argument-hint: "<Issue> [--implement AGENT] [--spec-review AGENT] [--design-review AGENT] [--plan-review AGENT] [--merge [--max-cycles N] [--hold-action skip|fix] [--assign ROLE=AGENT[,AGENT]]... [--template PATH]]"
---

# Issue to PR

## 1. 入口と委任の範囲

このスキルによる着手を、**通常の設計判断は推奨案で決め、検証・commit・PR 作成まで継続する指示**として扱う。質問、設計・Spec・Plan の確認、実行方式、終了方法の選択は追加で尋ねない。作るもの（スコープ・利用者に見える挙動・互換性・移行）が変わる判断も、Issue の目的・明示の制約・既存の根拠（リポジトリの規則・コード・決定済みの事項）で推奨案を選べれば、理由を決定記録に書いて進む。利用者に尋ねて止まるのは、答えに人にしか出せない認証・追加の権限、または明示的に人に留保された承認・判断（Issue・親 Issue・AGENTS.md が利用者の判断に留保したもの）が要るときだけである（以下、**利用者に留保された判断**。設計レビュー・Spec レビューの `needs_judgment` と同じ範囲）。AGENTS.md の曖昧な指示への確認は、ここでは利用者に留保された判断・安全境界・後述の停止条件に適用する。実在しない承認や検証結果を記録しない。

- **Claude Code など:** `superpowers:using-superpowers` を読み、以下の流れを開始する。
- **Pi:** 自動 bootstrap や設定を変更しない。明示 `/sp-brainstorm` から開始し、このスキルを使う。明示 `/skill:issue-to-pr`、または利用者が `/skill:planning-parallel-issues` と明示して親から子を選択し実装を依頼した場合も opt-in として、`brainstorming` を直接読んで開始できる。
- Pi で自然言語の依頼しかなく（モデル自身が `planning-parallel-issues` を選んだだけの run を含む）、明示 `/sp-*`・`/skill:*` 限定の指示がある場合は、読み取りだけで入力（親からの読み取り選択を含む）を解決し、次の入口（利用者が書いたオプションをそのまま保持した形式）を案内して終了する。モデルがスラッシュコマンドを実行したふりをしない。

```text
/sp-brainstorm <解決した Issue URL> [利用者が指定した元のオプション] issue-to-pr を使い、推奨案で進めて途中で止めずに PR まで作成せよ
```

一度明示入口（`/sp-brainstorm`・`/skill:issue-to-pr`・`/skill:planning-parallel-issues`）から開始した run では、工程ごとやスキル遷移ごとに次のコマンド入力を求めず、各スキルを読んで最後まで続ける。ランタイムの明示された承認・ツール制限は迂回しない。

### `--merge`

`--merge` は、PR を作った後にレビュー修正ループ（pr-review-fix-loop）を回し、修正不要と確かめられたらマージと関連 Issue の更新まで進める指示である。

- 有効なのは、**利用者のメッセージ（スラッシュコマンドの引数を含む）に `--merge` という語が書かれているときだけ**。自然文の「マージまで」「マージして」は `--merge` として扱わない。モデルが自分でこのスキルを選んだ run で、`--merge` を補わない。停止後に会話の中の自然文で再開するときは、「会話の中の自然文による再開」の条件を満たすときだけ、最初の起動のメッセージに書かれた `--merge` を引き継ぎ、再開の指示の自然文からは足さない。
- ループ用オプション（`--max-cycles`・`--hold-action`・`--assign`・`--template`）は、pr-review-fix-loop の `start` と名前・値・意味が同じで、`--merge` と一緒のときだけ受け付ける。**利用者が書いたものだけを、書いた順に渡す。**既定値を足さない（ループの既定はサイクルの上限 3、Hold は `skip`、レビュアーは agent-runner の設定どおり）。停止後に会話の中の自然文で再開するときは、「会話の中の自然文による再開」の条件を満たすときだけ、最初の起動のメッセージに書かれたループ用オプションを引き継ぎ、再開の指示の自然文からは足さない。
- `--plan-review` と独立で、書く位置は問わない。`--merge` の後ろに書かれた `--plan-review` とその値もループには渡さない。
- 上流の base（`upstream:<branch>`）の run では、`--merge` を適用しない（2 章の 5）。`--merge` が指定されていたら、指定された事実と適用しなかった事実・理由を Spec の決定記録と最終報告に書き、`--merge` が無い run として続ける。以降の「`--merge` のとき」は、この run を含まない。`main` 以外の base（`--base`・ボードの指定）でも、`main` と同じ経路で `--merge` を適用してマージする。
- `--merge` が無い run は、PR の作成（`ci_required = true` の登録先は CI green と登録の必須チェックの確認）で終わる。ループもマージもしない。最終報告で、`/pr-review-fix-loop <PR>`（Pi は `/skill:pr-review-fix-loop <PR>`）で続けられることを 1 行で伝える。尋ねて止まらない。base が既定の branch 以外の PR では、単独起動のループは base を照合せず Issue も閉じないので、マージ後に `/issue-followup-after-merge <Issue>` で Issue を閉じることも添える。

### `--implement`

Plan の Task を実装する担当は、agent-runner の `workflows.issue` の `implement` で決まる（雛形 `.devcontainer/agent-runner.toml` < `--implement`）。雛形の既定は `self` で、このセッション（司令塔）が自分で実装する（runner を起動しない）。外部の担当に任せるときは、`--implement <agent>` でその回だけ指定するか、いつも使う構成として PR で雛形の同じ節の `agents` を書き換える（外部の担当は runner を起動して実装する）。`--implement self` は既定と同じである。

- `--implement AGENT` は、その回だけ一次担当を置き換える。値は agent-runner の設定にある agent 名か `self`。`fallback` は設定のものを保つ。停止後に会話の中の自然文で再開するときは、「会話の中の自然文による再開」の条件を満たすときだけ、最初の起動のメッセージに書かれた `--implement` を引き継ぎ、再開の指示の自然文からは足さない。
- `--merge`・`--plan-review` と独立で、書く位置は問わない。`--merge` の後ろに書いてもループ用オプションにならず、`--plan-review` の値にもならない。
- ループ用オプションの `--assign implement=...` はレビュー修正の担当（`workflows.fix` の `implement`）であり、Plan の実装の担当ではない。ループ用オプションの `--template` も Plan の実装の担当の決定には使わない

### `--spec-review`

`--spec-review AGENT` は、Spec を保存した後、Plan を書く前に、Spec を指定した担当にレビューさせる指示である。設計レビューが有効なら、その後の版を見る（以下、Spec レビュー。手順は 4 章の 4 と「Spec のレビュー」）。担当は agent-runner の `workflows.issue` の `spec-review` で、一次担当（`agents`）を `--spec-review` の値で置き換える。

- 有効なのは、**利用者のメッセージ（スラッシュコマンドの引数を含む）に `--spec-review` という語と値が書かれているときだけ**（`--merge` と同じ規則）。自然文のレビュー依頼（「Spec を X にレビューさせて」など）は `--spec-review` として扱わず、Pi の入口を案内するときにも足さない。モデルが自分でこのスキルを選んだ run で、`--spec-review` を補わない。停止後に会話の中の自然文で再開するときは、「会話の中の自然文による再開」の条件を満たすときだけ、最初の起動のメッセージに書かれた `--spec-review` を引き継ぎ、再開の指示の自然文からは足さない。
- 値は agent-runner の設定にある agent 名か `self`（このセッション自身がレビューする）。その run だけに効き、設定ファイルは書き換えない。
- 雛形 `.devcontainer/agent-runner.toml` に `spec-review` の割り当ては無い。雛形に `[workflows.issue.assignments.spec-review]` があっても、それだけでは Spec レビューは有効にならない。雛形のこの節に `fallback` が明示されていれば保つ（`--implement` と同じ）。
- `--merge`・`--implement`・`--plan-review` と独立で、書く位置は問わない。`--merge` の後ろに書いてもループ用オプションにならず、`--implement`・`--plan-review` の値にもならない。
- ループ用オプションの `--assign` は PR レビュー・レビュー修正の担当であり、Spec レビューの担当ではない。ループ用オプションの `--template` も Spec レビューの担当の決定には使わない。
- `--spec-review` が無い run は、Spec レビューを行わない。代わりに brainstorming の builder check を brainstorming の手順どおり行う（4 章の 4）。

### `--design-review`

`--design-review AGENT` は、Spec を保存した後、Spec レビュー・builder check・Plan の前に、設計の妥当性と別案を指定した担当にレビューさせる指示である（以下、設計レビュー。手順は 4 章の 3 と「設計のレビュー」）。妥当性の確認には、バグを生みにくくするための実装の簡素さの確認と、レビュー修正ループが収束しない状態を避けるための、修正の繰り返しを招く設計上の原因の確認を含む。担当は agent-runner の `workflows.issue` の `design-review` で、一次担当（`agents`）を `--design-review` の値で置き換える。

- 有効なのは、**利用者のメッセージ（スラッシュコマンドの引数を含む）に `--design-review` という語と値が書かれているときだけ**（`--merge` と同じ規則）。自然文のレビュー依頼（「設計もレビューして」など）は `--design-review` として扱わず、Pi の入口を案内するときにも足さない。モデルが自分でこのスキルを選んだ run で、`--design-review` を補わない。停止後に会話の中の自然文で再開するときは、「会話の中の自然文による再開」の条件を満たすときだけ、最初の起動のメッセージに書かれた `--design-review` を引き継ぎ、再開の指示の自然文からは足さない。
- 値は agent-runner の設定にある agent 名か `self`（このセッション自身がレビューする）。その run だけに効き、設定ファイルは書き換えない。雛形に `fallback` が明示されていれば保つ。
- 雛形 `.devcontainer/agent-runner.toml` に `design-review` の割り当ては無い。雛形に `[workflows.issue.assignments.design-review]` があっても、それだけでは設計レビューは有効にならない。
- `--merge`・`--implement`・`--spec-review`・`--plan-review` と独立で、書く位置は問わない。`--merge` の後ろに書いてもループ用オプションにならず、`--implement`・`--spec-review`・`--plan-review` の値にもならない。
- ループ用オプションの `--assign`・`--template` は、設計レビューの担当の決定に使わない。
- `--design-review` が無い run は、設計レビューを行わない。

### `--plan-review`

`--plan-review AGENT` は、Plan を保存し実行方式を記録した後、実装の前に、Plan と Spec の組を指定した担当にレビューさせる指示である（以下、Plan レビュー。手順は「Plan のレビュー」）。`--plan-review=AGENT` の形でも書ける。担当は agent-runner の `workflows.issue` の `plan-review` で、一次担当（`agents`）を `--plan-review` の値で置き換える。

- 有効なのは、**利用者のメッセージ（スラッシュコマンドの引数を含む）に `--plan-review` という語と値が書かれているときだけ**（`--merge` と同じ規則）。自然文のレビュー依頼（「Plan もレビューして」など）は `--plan-review` として扱わず、Pi の入口を案内するときにも足さない。モデルが自分でこのスキルを選んだ run で、`--plan-review` を補わない。停止後に会話の中の自然文で再開するときは、「会話の中の自然文による再開」の条件を満たすときだけ、最初の起動のメッセージに書かれた `--plan-review` を引き継ぎ、再開の指示の自然文からは足さない。
- 値は agent-runner の設定にある agent 名か `self`（このセッション自身がレビューする）。その run だけに効き、設定ファイルは書き換えない。雛形に `fallback` が明示されていれば保つ。
- 雛形 `.devcontainer/agent-runner.toml` に `plan-review` の割り当ては無い。雛形に `[workflows.issue.assignments.plan-review]` があっても、それだけでは Plan レビューは有効にならない。
- `--merge`・`--implement`・`--spec-review`・`--design-review`・`--base` と独立で、書く位置は問わない。`--merge` の後ろに書いてもループ用オプションにならず、ほかのオプションの値にもならない。
- ループ用オプションの `--assign`・`--template` は、Plan レビューの担当の決定に使わない。
- `--plan-review` が無い run は、新しい Plan レビューを依頼しない。再開の run で引き継いだ記録があれば、指定の有無によらず「Plan のレビュー」の再開の手順に従い、その記録の続きを行う。
- 決定記録・PR 本文に「Plan レビュー: 無効（`--plan-review` なし）」と書くのは、新しい依頼も引き継いだ記録の続きも行わない run だけとする。指定は無いが引き継いだ記録の続きを行った run では、「この run の指定は無い（`--plan-review` なし）」と引き継いだ記録の内容（実施済みの回数・採否・見送り）を分けて書く。実施したレビューを無効と書かない。

### `--base`

`--base BRANCH` は、worktree の起点と PR の向き先を指定する。`--base=BRANCH` の形でも書ける。

- 有効なのは、**利用者のメッセージ（スラッシュコマンドの引数を含む）に `--base` と値が書かれているときだけ**（`--merge` と同じ規則）。自然文の「dev 向けに」は `--base` として扱わず、モデルが補わない。会話の中の自然文で再開するときは、次の節の条件を満たすときだけ、最初の起動の指定を引き継ぐ。
- 値は対象リポジトリの `origin` にある branch 名で、tag・revision 式・完全な ref・`origin` 以外の remote は対象外だが、上流を宣言した登録先の一般 Issue に限り `upstream:<branch>` を指定できる（2 章の 5「上流の branch を base に指定したとき」）。`upstream:` の base の run には、branch 名（`upstream:main` を含む）によらず `--merge`・レビュー修正ループ・`finalize.py`・Issue の close を適用しない。指定が無いときの既定は `main` で、登録先ごとの既定は無い。ボードの子では 2 章の 5 でほかの指定元とも照合する。
- `--merge`・`--implement`・`--spec-review`・`--design-review`・`--plan-review` と独立で、書く位置は問わない。`main` 以外の base でも `--merge` を適用する（上流の base を除く）。
- `--base` またはボードの指定で base を決めた run では、規則より具体的な利用者の指示として、AGENTS.md と `.agents/projects/<name>.md` の「`origin/main` から worktree を作る」を `base.json` に記録した base（その SHA）に読み替える。未指定の run は今の規則のままとする。

### 会話の中の自然文による再開

issue-to-pr の run が止まった後、利用者がスラッシュコマンド（Pi は明示入口）で起動し直さず、同じ会話の中で自然文（「推奨案で再開してください。」「(a) で」「D1 は推奨案で」など、改行や記号を含む短い文）で答えたときは、この節に従う。スラッシュコマンドで起動し直す再開は、今までどおりその引数だけで決まり、この節を使わない。

**引き継ぐ条件（すべてを満たす）:**

1. **停止の報告がこの会話にある。** このセッションが出した issue-to-pr の停止の報告が会話の文脈に原文で残り、対象の Issue（リポジトリと番号）と「停止時の報告」の必須項目（停止した run の記録、起動元の checkout、PR の状態、次の操作）が読める。「次の操作」は、同じ Issue の issue-to-pr の再開である。既存の手順で別の次の操作を定めている停止（open PR への `/pr-review-fix-loop` の案内、マージ済みの後の `issue-followup-after-merge` の案内、資源の整理など）は対象外である。自然文で「再開して」と答えられても、オプションを引き継いだ run を始めず、停止の報告の次の操作をもう一度案内する。
2. **最初の起動の引数の原文を、会話から直接引用できる。** 停止した run を始めた利用者のメッセージ（スラッシュコマンドで始めた場合はその引数、Pi は明示入口の引数）が原文で残っている。`planning-parallel-issues` で親から子を選んだ run では、利用者の元のメッセージに子の参照が無いので、停止の報告の対象の Issue から子の完全 URL を取り、利用者の元のメッセージからはオプションの原文だけを取る。2 章の 2 と同じく、子の完全 URL の後ろに利用者が書いたオプションの文字列をそのまま続けたものを `INPUT` にする。Issue の参照はオプションではないので停止の報告から取ってよいが、オプションは停止の報告から取らない。会話を圧縮した要約・記憶・ファイル（Spec の決定記録、実行記録、`answers.json` など）や停止の報告に写したコマンドから復元しない。引き継いで再開した run がまた止まった後の再開でも、根拠は最初の起動の原文である。
3. **利用者のメッセージが、その停止の報告への回答である。** 停止の報告より後の利用者のメッセージで、停止の報告が尋ねた問いへの答えか、再開の指示（対象を名指さないか、同じ Issue を名指す）である。次は当たらない。
   - 別の Issue・PR・作業を名指す指示
   - 問いへの答えでも再開の指示でもない発言（質問、感想、無関係な依頼）
   - 停止の報告と回答の間に、この会話で別の Issue・別の run の作業を始めていて、どの停止への回答かを 1 つに決められないとき
4. **停止した run の記録と照合できる。** 最初の起動の `INPUT` の原文で `resolve_issue.py` を実行し、結果の `repo`・`number` が停止の報告の Issue と一致することを確かめる。加えて、停止した run を次のどちらかで確かめる。どちらでも確かめられなければ引き継がない。
   - **実行記録を投稿した停止:** 一般 Issue では `resume_check.py check` の `resume` が真で、`record.url` が停止の報告に書いた実行記録の URL と一致することを確かめる。ボードの子では `resume_check.py` を呼ばず、その URL の実行記録を読み、同じ Issue で `stopped` であることを確かめる。
   - **実行記録を投稿していない停止**（ボードの子の claim を持たない停止など、規則で投稿しない経路、または投稿が `failed` だった停止）: 停止の報告に書いたローカルの `RECORD_SESSION` が存在し、次のどちらかで、同じ Issue の未マージのまま止まった run であることを確かめる。
     - その run の `request.json`（5 章の実行記録の request）があるときは、`repository`・`number` が停止の報告の Issue と一致し、`outcome` が `stopped` で、`ledger` がその `RECORD_SESSION` の `budget.jsonl` を指す。`target` は前回の run の `target.json`（`previous_target` の再利用）を指していてもよい。
     - `request.json` を作らない停止（規則で `post` を実行しない経路）では、binding（その `RECORD_SESSION` の `target.json`。前回の binding を再利用した run は停止の報告に書いた `TARGET_STATE`）の `repository`・`number` が停止の報告の Issue と一致し、`budget.jsonl` が `end` で閉じており、停止の報告に PR が未マージまたは未作成と書かれている。
     - マージ後の停止（`outcome` が `merged`、または停止の報告にマージ済みとある）は、再開する run が無いので引き継がない。残作業は `issue-followup-after-merge` の範囲である。
   - この照合は、利用者が指定したオプションを引き継げるかだけを決める。worktree・branch・claim を再利用できるかは、2 章の 4・5 と 3 章の既存の判定（`resume_check` の `decision`、`survey`、claim の所有の確認）で別に決め、省略しない。
5. **最初の起動から今の回答までに、利用者がオプションの差し替え・取り消しを求めていない。** 今の回答だけでなく、最初の起動のメッセージより後の、この会話の利用者のメッセージをすべて見る。
   - 停止した run（その Issue）のオプションについての求めだけを数える。別の Issue・別の run での求め（別の Issue での「マージはしないで」など）は数えない。どちらについての求めか決められないときは、停止した run についての求めとして数える。
   - 差し替え（「レビューは別の担当で」）・取り消し（「マージはしないで」）を一度でも求めていれば、その後の回答（「では推奨案で再開して」など）がオプションに触れていなくても引き継がない。自然文からオプションを組み立てず、下の「当たらないとき」に従って起動し直しを案内する。
   - 追加の求め（最初の起動に無い `--merge` を「マージまで」と頼むなど）は、1 章の規則どおりオプションとして扱わないだけで、引き継ぎを妨げない。最初の起動のオプションだけで再開する。求められた追加を適用していないことと、適用するにはコマンドで起動し直すか、PR の作成後に `/pr-review-fix-loop <PR>` を使うことを、再開の最初の報告と最終報告に書く。
6. **最初の起動と同じ作業ディレクトリで解決できる。** `resolve_issue.py` は `#N` を作業ディレクトリの checkout の origin で解決し、相対パス（`--template` の値など）を作業ディレクトリを基準に絶対パスにする。`INPUT` の形によらず、条件の照合に使う `resolve_issue.py` は、停止の報告に書いた起動元の checkout（最初の起動で `resolve_issue.py` を実行した作業ディレクトリ）で実行する。報告に記載が無い、またはその checkout がもう無いときは、推測で補わず引き継がない。
   - 引き継いだ run では、2 章の「現在の checkout を cwd として helper を実行する」の「現在の checkout」を、起動元の checkout に読み替える。2 章の `resolve_issue.py` も同じ checkout で実行し、結果の `repo`・`number` が停止の報告の Issue と一致することを、実行記録の準備・worktree・claim などの副作用の前に確かめる。一致しなければ何もせずに止まり、起動し直すよう案内する。引き継いだ run がまた止まったときの報告にも、同じ起動元の checkout（最初の起動のもの）を書く。

**引き継ぐとき:** 最初の起動の `INPUT` の原文（Issue の参照とオプション）の後ろに回答の原文を続けて起動し直したものとして、新しい run を始める。

- `INPUT` は最初の起動の原文のまま使い、語を足さず、減らさず、並べ替えない。書かれていない `--merge`・レビューのオプション・`--base`・既定値は補わない。
- 2 章の最初から行う（`resolve_issue.py`、ボードの親の判定、実行記録の準備、各オプションの検査、`survey`、競合・所有権の確認）。前回の検査結果は使い回さない。
- 回答の原文は「この run の依頼の文」として扱う（4 章の再開の手順が回答を探す最初の場所）。
- 引き継いだオプション（`resolve_issue.py` の `merge`・`implement`・`spec_review`・`design_review`・`plan_review`・`base` に対応）は最初の起動での利用者の指定として扱い、司令塔の判断や既定の適用とはしない。

**当たらないとき:** オプションを引き継いだ run を始めない。オプションの無い run も勝手に始めない。

- 条件 3 に当たらない別の依頼（別の Issue の指示など）は、再開ではなく、そのメッセージの依頼として通常どおり扱う。止まった run のオプションをその依頼に持ち込まない。
- 条件 1 で別の次の操作を案内する停止を除き、それ以外（どの停止への回答か決められない、原文を引用できない、記録と照合できない、オプションの差し替え・取り消しを求めていた、起動元の checkout を確かめられない）は、理由を 1〜2 行で伝え、スラッシュコマンド（Pi は明示入口）で起動し直すよう案内して終える。原文を引用できないときは、オプションを推測で埋めない。下の 2 つの箇条に当たらない場合は、原文を引用できなければ `/issue-to-pr <Issue> [必要なオプション] <回答>` の形だけを示し、原文を引用できて停止の報告が会話に残っているときはそこに書いた再開のコマンドを指す。
- オプションの差し替え・取り消しを求められていたときは、停止の報告のコマンドも最初の起動のオプション入りのコマンドも示さない（取り消された `--merge` などを勧めない）。`/issue-to-pr <Issue> [使うオプション] <回答>` の形を示し、使うオプションを利用者が書くよう案内する。
- 起動元の checkout を確かめられないときは、停止の報告のコマンドをそのまま示さず、Issue を URL で、パスを絶対パスで書いて起動し直すよう案内する。
- 回答の内容は捨てない。起動し直すコマンドの後ろに同じ回答を書けばよいことを案内に添える。

この節に従って案内だけで終える場合は、run を始めないので、実行記録の準備・投稿も「停止時の報告」の (a)〜(d) の報告も行わない。

**Pi の `/sp-*`・`/skill:*` 限定のセッション:** 自然文で答えたとき（問いへの答え・再開の指示のどちらも）は、1 章の入口の規則どおり入口を案内して終える。引き継いで続けない。入口に最初の起動のオプションを載せる前に、読み取りだけで条件 1〜6 をすべて確かめ、すべて満たすときだけ載せる。満たさないときは「当たらないとき」と同じ案内にする。オプションの差し替え・取り消しを求められていたときは、最初の起動のオプション入りの入口を示さず、使うオプションを利用者が書く形だけを示す。

**記録:** 引き継いだ run は、次を残す。

- **Spec の決定記録:** 新しい Spec なら決定記録の項目、引き継いだ Spec なら「再開（<日付>）」の節に、「オプションの引き継ぎ」を書く。最初の起動の引数の原文（コードブロックでそのまま）、再開の指示の原文、確かめた根拠（停止の報告の実行記録の URL と `record.url` の一致など、条件 4 の照合結果、回答が答えた問いまたは再開の指示であること、`resolve_issue.py` の結果の一致）、引き継いだオプション（`resolve_issue.py` の `merge`・`implement`・`spec_review`・`design_review`・`plan_review`・`base`）を残す。
- **実行記録:** 5 章の request の `tasks` に 1 件、`会話の中の再開: 最初の起動のオプションを引き継いだ（引数の原文: <最初の起動の引数の原文>。根拠: 停止の実行記録 <URL> への同じ会話での回答）` を加える。`minutes` は条件を確かめるのにかかった実測時間とし、ほかの Task の時間と重ねて数えない。引数は利用者が書いた原文を、パスの値も含めて置き換えずに `tasks[].name` に入れる。コメント表示では `run_record.py` が記号をエスケープするが、司令塔は原文を加工しない。実行記録は Issue のコメントとして公開され、そこにも引数の原文をそのまま載せる。秘密情報は既存の投稿前の検査（Gitleaks）が止める。停止の実行記録の URL が無いとき（未投稿）は、根拠を「この会話の停止の報告（実行記録は未投稿）」と書き、照合したローカルのパスは載せない。
- **`ANSWERS`:** 引き継ぐと決めたら、2 章の対象確定直後に行う「実行記録の準備」の直後（設定検査より前）に、その run の `ANSWERS`（`RECORD_SESSION` の既存の `answers.json`）を書く。`confirm_record` と `answers` は、4 章の「受け取った回答の記録（`ANSWERS`）」の規則どおりに決める。再開の指示の原文はこの run の依頼の文として `answers` に入れ、前回の run のセッションにある回答も同じ規則で入れる。`inherited_options` に `{"original_arguments": "<最初の起動の引数の原文>", "grounds": "<確かめた根拠>"}` を入れる。後で `ANSWERS` 全体を書き直しても、このキーはそのまま残す。Spec・Plan が決まり、利用者の判断として扱った回答を決定記録に書いた後は、`repository`・`issue` と `inherited_options` を保ち、`confirm_record` を `null`、`answers` を空の配列にして `ANSWERS` を書き直す。Spec の保存前に競合・先行条件・設定の検査で止まった run でも、何を引き継ぎ、何を根拠にしたかが残る。Spec を作った、または引き継いだ run では、上の決定記録にも書く。
- `answers.json` の `inherited_options` と Spec の決定記録は、後から判断を確かめるための記録である。次の run がオプションを決めるためには読まない。根拠にするのは、条件 2 のとおり、会話に残る利用者のメッセージの原文だけである。
- 照合の根拠の全体（照合したローカルのパスを含む）は、この 2 か所に残す。`docs_draft/`・`tmp/` は commit しない。PR 本文に書くオプションの引き継ぎの記録は、実行記録と同じ範囲（引数の原文と根拠）に限る。
- PR 本文の「設計判断・実行記録」と最終報告にも、オプションを引き継いだことと根拠を 1 行で書く。PR 本文は上の公開の範囲で書く。最終報告は会話の中なので原文を書いてよい。

## 2. 入力・所有者・競合の確認

1. **必須:** `repository-ownership` と作業対象に適用される AGENTS.md を読む。`repository-ownership` の route check で、作業する場所の登録先を確認する。Issue の内容による担当と入力先が一致しなければ停止し、別 repo の同番号を推測しない。
2. スキルの実ディレクトリを `SKILL_DIR`、親 main worktree を `PARENT` とする。PARENT は親 checkout の `.agents/scripts/agent_tmp.py root` の手順で取得する。現在の checkout を cwd として、読み取り専用 helper を実行する。`INPUT` は、**利用者が書いた引数の先頭から、Issue の参照とオプション（`--implement` とその値、`--spec-review` とその値、`--design-review` とその値、`--plan-review` とその値、`--base` とその値、`--merge`、ループ用オプションとその値）のうち最後のものまでを、書かれたまま切り出した文字列**である。その後ろに続く自然文（「推奨案で進めて」など）は含めない。1 つの文字列として渡し、語を足したり並べ替えたりしない。最後の Issue・オプションより前に自然文があれば、取り除かずにそのまま渡す。helper の拒否（exit 2）は、下の「着手前の確認の拒否の扱い」で原因を分けてから停止を判断する。例: 引数が `#12 --merge --max-cycles 2 推奨案で進めて` なら、`INPUT` は `#12 --merge --max-cycles 2`。
   - `planning-parallel-issues` で親 Issue から子を選択してこのスキルへ引き継ぐ場合は、親選択を依頼する自然文は除き、**選んだ子の完全 URL の後ろに、利用者が元のメッセージで指定したオプションの文字列（順序・値・相対位置を保持）をそのまま続けた文字列**を `INPUT` とする。書かれていない `--merge`・レビューオプション・`--base`・既定値を補わず、不正なオプション・不足値・重複も修復せずに渡す。helper が拒否したら下の「着手前の確認の拒否の扱い」に従う。

   ```bash
   uv run --project "$PARENT/tools/devenv" --locked python "$SKILL_DIR/scripts/resolve_issue.py" -- "$INPUT"
   ```

   - 受け付ける表記: `https://github.com/<owner>/<repo>/issues/N`、`<owner>/<repo>#N`、`<name>#N`（`projects.toml` の名前。ワークスペースはリポジトリ名の部分）、`#N`。どれも `projects.toml` に登録されたリポジトリだけ
   - `#N`: **現在の checkout の origin** で解決する。どのリポジトリかを番号で推測しない。
   - 成功: exit 0、`repo/name/number/url/title/body/merge/implement/spec_review/design_review/plan_review/base` の JSON。`merge` は `--merge` が無ければ `null`、あれば `{"loop_args": [...]}`（`start` に足す引数の列。パスは絶対パス）。`implement` は `--implement` の値か `null`。`spec_review` は `--spec-review` の値か `null`。`design_review` は `--design-review` の値か `null`。`plan_review` は `--plan-review` の値か `null`。`base` は `--base` の値か `null`。**最初に `repo` と `title` を利用者に表示する。**失敗: exit 2、stderr（`--merge` なしのループ用オプション、未知のオプション、`--merge`・`--implement`・`--spec-review`・`--design-review`・`--plan-review`・`--base` の重複、値の無い `--implement`・`--spec-review`・`--design-review`・`--plan-review`・`--base`、`--base` の不正な branch 名、`--fresh-review` を含む）。失敗時は副作用に進まず、下の「着手前の確認の拒否の扱い」に従う。
   - `gh issue view` の成功だけでは Issue と証明できない。helper は返された URL の `/pull/`・不一致・closed を拒否する。
   - **ボードの親の直接入力の判定（実行記録の準備より前）:** `resolve_issue.py` 成功 JSON の `body` のコードフェンス外・行頭に親 board 開始マーカー `<!-- planning-parallel-issues:board:` がある（かつ子マーカー `<!-- planning-parallel-issues board:... -->` ではない）ことを確認した場合、このスキルは親からの子の選択や親丸ごとの実装を担当しないため、**4 章の実行記録の準備・設定検査（`check-options` 等）・worktree・claim に進む前に対象外として案内のみで停止する**。親を丸ごと実装せず、自動で親選択へも戻らない。利用者に `planning-parallel-issues`（Pi の `/sp-*`・`/skill:*` 限定セッションでは `/skill:planning-parallel-issues` 等）で子を選ぶか、実装したい子の URL・`#番号` を直接指定して再開するよう案内して終える。なお、子マーカー `<!-- planning-parallel-issues board:... -->` がある子、native Sub Issue があるだけの通常 Issue、コードフェンスや引用内の例としてマーカーが書かれているだけの Issue はこの対象外判定で止めない。
   - 成功 JSON の `name` で `repository-ownership` の `project_clone`（ワークスペースなら main worktree）を求め、**TARGET_ROOT（対象 repository の checkout）** を確定する。求められないとき、登録された `path` に何も無い（clone が無いだけ）なら、`project_clone` が案内する `prepare <name>` を 1 回実行してから `project_clone` をやり直す（AGENTS.md の「clone が無ければ」の手順）。`path` に別のリポジトリやファイルがある、`prepare` が失敗した、またはやり直しても求められないときは、下の「着手前の確認の拒否の扱い」に従う。入力・所有者を確定できずに止まる場合は、session・ledger を作らない。以降の ref・branch・worktree・fetch 検査は `git -C "$TARGET_ROOT" ...` で行い、起動元の親 checkout の一覧でプロジェクトを検査したことにしない。
   - **対象が確定したら（ボード親でないと確認した後）、設定検査の前に 4 章の「実行記録の準備」を行う。**`inspect` を行ったときは、その `metadata`（見積もり）と `size` を報告し、観測不能・旧書式・壊れ/未知・L/XL でも停止しない（4 章）。
   - `merge` が `null` でなければ、続けて**親の main worktree の** `loop.py` でループ用オプション・司令塔の登録・agent-runner の設定を検査する。司令塔の `--controller-runtime` と、現在のモデルを得られた場合だけ `--controller-model` を渡し（「ランタイムごとの違い」）、その後に `loop_args` の要素を順に、それぞれ 1 つの引数として渡す。

     ```bash
     uv run --project "$PARENT/tools/devenv" --locked python \
       "$PARENT/.agents/skills/pr-review-fix-loop/scripts/loop.py" check-options \
       --controller-runtime "<ランタイム>" [--controller-model "<現在のモデル>"] <loop_args の各要素>
     ```

     `loop_args` が空なら司令塔の引数だけで実行する（既定の雛形を検査する）。exit 0 なら、出力の `options`・`assignments` を Spec の決定記録に写し、出力の `controller.model` を保持する（5 章の `start` の `--controller-model`・`MODEL_NAME`・実行記録の `model` に使う）。exit 2 なら `reason`（argparse の拒否は stderr）を読み、下の「着手前の確認の拒否の扱い」に従う。停止する場合は理由を利用者に伝える。検査が通るまで worktree・Herdr・claim のどれにも触れない。
   - `merge` が `null` なら、`loop.py check-options` の代わりに、実行記録の `model` を `controller_runtimes.py resolve` で決める。`--model` は現在のモデルを得られた場合だけ渡す。

     ```bash
     uv run --project "$PARENT/tools/devenv" --locked python \
       "$PARENT/.agents/scripts/controller_runtimes.py" resolve --runtime "<ランタイム>" [--model "<現在のモデル>"]
     ```

     exit 0 なら出力の `model` を保持する。exit 2 なら標準エラー出力の理由を読み、下の「着手前の確認の拒否の扱い」に従う。
   - `--merge` の有無と関係なく、続けて Plan の実装の担当を検査する。`implement` が `null` でなければ `--implement <implement の値>` を付け、`null` なら付けない。

     ```bash
     uv run --project "$PARENT/tools/devenv" --locked python "$SKILL_DIR/scripts/implement_task.py" check [--implement <値>]
     ```

     exit 0 なら、出力の `assignment`（`agents`・`fallback`）と `self` を Spec の決定記録に写す。exit 2 なら `reason`（設定に無い agent、`agents` が 2 つ以上、`implement` の役割の `writes = false` など）を読み、下の「着手前の確認の拒否の扱い」に従う。停止する場合は理由を利用者に伝える。検査が通るまで worktree・Herdr・claim のどれにも触れない。
   - 続けて、`--merge` の有無と関係なく、Spec レビュー（1 章の `--spec-review`）の有効／無効を決める。`spec_review` が `null` なら `review_spec.py` を実行せず、Spec の決定記録に「Spec レビュー: 無効（`--spec-review` なし）」と書く。雛形に `spec-review` の節があっても有効にしない。`null` でなければ、`--spec-review <spec_review の値>` を付けて Spec レビューの担当（`workflows.issue` の `spec-review`）を検査する。

     ```bash
     uv run --project "$PARENT/tools/devenv" --locked python "$SKILL_DIR/scripts/review_spec.py" check --spec-review <spec_review の値>
     ```

     exit 0 なら、指定した値と、出力の `assignment`（`agents` は指定した値、`fallback` は雛形にあればその値）と `self` を Spec の決定記録に写す。exit 2 なら `reason`（設定に無い agent、`fallback` と同じ名前の agent、`spec-review` の役割の `writes = true` など）を読み、下の「着手前の確認の拒否の扱い」に従う。停止する場合は理由を利用者に伝える。検査が通るまで worktree・Herdr・claim のどれにも触れない。
   - 続けて、`--merge` の有無と関係なく、設計レビュー（1 章の `--design-review`）の有効／無効を決める。`design_review` が `null` なら `review_design.py` を実行せず、Spec の決定記録に「設計レビュー: 無効（`--design-review` なし）」と書く。雛形に `design-review` の節があっても有効にしない。`null` でなければ、`--design-review <design_review の値>` を付けて設計レビューの担当（`workflows.issue` の `design-review`）を検査する。

     ```bash
     uv run --project "$PARENT/tools/devenv" --locked python "$SKILL_DIR/scripts/review_design.py" check --design-review <design_review の値>
     ```

     exit 0 なら、指定した値と、出力の `assignment`・`self` を Spec の決定記録に写す。exit 2 なら `reason`（設定に無い agent、`fallback` と同じ名前の agent、`design-review` の役割の `writes = true` など）を読み、下の「着手前の確認の拒否の扱い」に従う。停止する場合は理由を利用者に伝える。検査が通るまで worktree・Herdr・claim のどれにも触れない。
   - 続けて、`--merge` の有無と関係なく、この run の Plan レビューの指定（1 章の `--plan-review`）を確認する。`plan_review` が `null` なら `review_plan.py check` を実行しない。雛形に `plan-review` の節があっても新しいレビューは依頼しない。Spec の決定記録には、引き継いだ記録の続きを行わない run だけ「Plan レビュー: 無効（`--plan-review` なし）」と書く。引き継いだ記録の続きを行う run は 1 章の記録の書き方に従う。`null` でなければ、`--plan-review <plan_review の値>` を付けて Plan レビューの担当（`workflows.issue` の `plan-review`）を検査する。

     ```bash
     uv run --project "$PARENT/tools/devenv" --locked python "$SKILL_DIR/scripts/review_plan.py" check --plan-review <plan_review の値>
     ```

     exit 0 なら、指定した値と、出力の `assignment`・`self` を Spec の決定記録に写す。exit 2 なら `reason`（設定に無い agent、`fallback` と同じ名前の agent、`plan-review` の役割の `writes = true` など）を読み、下の「着手前の確認の拒否の扱い」に従う。停止する場合は理由を利用者に伝える。検査が通るまで worktree・Herdr・claim のどれにも触れない。
3. 本文、全ページのコメント、依存関係を読む。Issue の本文・コメントが利用者に留保された判断（1 章。「未決事項」に残る利用者への問い、明示の承認の要求）を未解決のまま残していれば、推奨案での委任では代用せず停止する。「エージェントに任せる事項」に当たる判断は、止まる理由にしない。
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
   | `open_pr` | 停止の前に、下の「着手前の確認の拒否の扱い」に従い `survey` を 1 回取り直し、新しい `route` に従う。関連 PR が残れば `STATE` を残し、完全パスを報告し、下の案内のとおり PR の URL と base で再開を案内する |
   | `blocked` | 従来どおり止まり、`STATE` を残して完全パスと `survey` の理由（資源のパス・branch・SHA・分類）を報告する。ただしボード子（`<!-- planning-parallel-issues board:... -->`）で、`survey` の `related_prs` に `MERGED` の PR が無く、`survey` の理由が既存の worktree・branch（`dirty`・`unknown`）だけで claim が無いときに限り、止まる前に下の検査の「既存 worktree、ローカル・remote branch」の再利用の判定に進み、安全に再利用できると確認できなければ止まる（確認できて続けるときは、`initial` の行と同じく `STATE_SESSION` を `uv run --no-project python "$PARENT/.agents/scripts/agent_tmp.py" rm "${STATE_SESSION:?}"` で削除する）。一般 Issue でも、`resume_check` が `inherit` で、`survey` の理由が既存の worktree・branch（`dirty`・`unknown`）だけで claim が無いときに限り、`related_prs` に `MERGED` が無ければその停止だけを免除する（下の「一般 Issue の `route` と `resume_check` の順」に従い、残りの検査と 2 章の 5 を省略しない）。`MERGED` の PR がある、claim がある、または停止理由に `dirty`・`unknown` 以外の分類の資源があるときは、他者の作業かマージ後の残作業で、この run が引き継ぐ根拠が無いため免除しない（条件 3）。マージ後の残作業は資源を整理するか前の `STATE` を引き継いで `issue-followup-after-merge` で進めるよう案内する |
   | `followup` | `.agents/skills/issue-followup-after-merge/SKILL.md` をファイルとして読み、3 章（残作業の切り分け）から続ける。解決・検査済みのオプション（`implement`・`spec_review`・`design_review`・`plan_review`・`merge.loop_args`）と準備済みの実行記録をそのまま持ち込む。マージ済みの資源が残っていることを理由に止まらない。引き継ぎ先でも `issue-to-pr` の `$SKILL_DIR` は `ISSUE_TO_PR_DIR`（`$PARENT/.agents/skills/issue-to-pr`）、`followup.py` は `FOLLOWUP_DIR`（`$PARENT/.agents/skills/issue-followup-after-merge`）として使い分ける |

   **一般 Issue の `route` と `resume_check` の順:** 一般 Issue では、4 章の「実行記録の準備」で保持した `adopt`・`resume_check` の結果と `survey` の `route` を次の順に見る（ボードの子には適用しない）。
   1. `open_pr`: `adopt` の終了コード 1 や `resume_check` の結果にかかわらず、その行に従って `survey` を取り直す。`open_pr` のままなら実際の `baseRefName` で案内して止まる。別の `route` になったら、その結果で以下の順に進む。
   2. それ以外（`followup`・`initial`・`blocked`）で `adopt` が終了コード 0（`first`・`match`・`skipped_no_resources`）なら次の判定に進む。終了コード 1（`mismatch`・`unknown`）なら route の操作・claim・worktree の作成や利用の前に、想定された停止として止まる。今回の base と、照合できた場合は記録された base、出力の `reasons` と、あれば `evidence` を「着手前の確認の拒否の扱い」と「停止時の報告」に従って報告する。実行記録は `stopped` で投稿する。`base.pending.json` は `base.json` にせず、次の照合で採用済みの base として扱わない。
   3. `followup`: `base.json` が無ければ引き継がずに止まる。あればその行に従い、`base.json` とその `branch`（`BASE`）を引き継ぐ。`resume_check` の結果で route を上書きしない。
   4. それ以外（`initial`・`blocked`）で `resume_check` が `stop` または終了コード 2: 下の「着手前の確認の拒否の扱い」で原因を分ける。実行し直して判定を取得できたら新しい結果を使う。止まる場合は、当たった分岐・理由・条件の番号と、取得できた `reasons`・`resources`・`checks` を報告する（終了コード 2 の分類は「停止時の報告」）。
   5. `blocked` で `resume_check` が `inherit`: `related_prs` に `MERGED` が無く、`survey` の理由が既存の worktree・branch（`dirty`・`unknown`）だけで claim が無いときに限り、その停止だけを免除する（`STATE_SESSION` は `initial` の行と同じく削除する）。2 章の 4 の残りの検査（open PR、claim、未完了の先行 Issue・必要な未マージ PR）と 2 章の 5 の `BASE`・権限の確認は省略せず、ほかの停止理由があれば止まる。すべて通ったときだけ 3 章で引き継ぐ。
   6. `blocked` でそれ以外の結果（`new`・`not_resume` で `survey` と食い違う）: 従来どおり止まる。
   7. `initial` で `new`・`not_resume`: 従来どおり続ける。

   **worktree 作成（または引き継ぎ再利用）より前に**次を検査する。どれかあれば、新規作業を作らず状態を報告する。古い claim も横取りしない。`--merge` があっても、既存の PR をループに乗せない。
   - 同じ Issue に対応する open PR（`issue-followup-after-merge` 2 章の 5 の `survey` の `open_prs` と同じ定義で確認し、最初のページだけで判定しない）。タイトルや本文で対象 Issue の番号に言及しているだけの PR（別 Issue の PR の検証理由・残件の説明など）は対応 PR に数えず、それを理由に止まらない。
   - 他セッションの `refs/heads/agent-claims/issue-N`、コメントに記録された未解放の担当（ただしこの run が取得して保存した同一 `(repo, Issue, ref, CLAIM_SHA)` だけは以降の再確認で他者 claim に数えない。remote の ref が保存した `CLAIM_SHA` と異なる SHA に変わっていた場合は失権として即停止し、再取得も削除もしない）
   - 対象 repository の既存 worktree、ローカル・remote branch（`issue-N` は番号の境界で照合し、N=58 と N=580 を混同しない。`survey` が `merged` と分類した資源は競合に数えない）。ただしボード子（`<!-- planning-parallel-issues board:... -->`）で、open PR・他者 claim・先行条件違反のいずれも無い場合に限り、既存 worktree/branch を検出した時点で一律停止せず、まず 2 章 5 の `BASE` および `session-workflow.md`「実行側の事前確認と claim」の 6 に従って状態（`git status`）・`HEAD`・差分・既存 handoff（あれば）との整合を確かめ、安全に引き継いで再利用できると確認できた場合だけ停止を免除して 3 章で再利用する（安全な再利用を確認できない場合は従来どおり停止して状態を報告する。一般 Issue は `resume_check` が `inherit` のときだけ 3 章で引き継ぎ、それ以外は従来どおり停止して状態を報告する）
   - 未完了の先行 Issue・必要な未マージ PR（ボード子は `session-workflow.md`「実行側の事前確認と claim」の厳密な先行条件を適用し、単なる `closed` ではなく `state_reason=completed`・対象 branch への必須 PR マージ・利用可能な入力を確認し、`not_planned`・`duplicate`（重複先を確認）・計画だけの早いゲートを実装の完了とみなさない）
   既存の open PR で止まるときは、その PR の URL と base（`gh pr view <PR> --repo "$REPO" --json url,baseRefName`）を報告に書き、再開の案内をする。案内には PR の URL を使う（番号だけでは、ループも pr-review も親の origin の PR として解決する）。base によらず、同じリポジトリの PR には利用者の `/pr-review-fix-loop <PR の URL>`（Pi は `/skill:pr-review-fix-loop <PR の URL>`）を案内する。base が既定の branch（`main`）以外なら、単独起動のループは base を照合せず Issue も閉じないことを添え、マージ後の Issue の close は `/issue-followup-after-merge <Issue>` で行うよう案内する。ループを使えない PR（上流宛ての PR など）には、レビューだけなら `/pr-review <PR の URL>`（Pi は `/skill:pr-review <PR の URL>`。マージしない）で行えることを伝える。
   順序は「`survey` →（ボード子なら）2 章 5 の `BASE` の決定・照合 → `route` と `adopt`・`resume_check` の結果に応じた操作 → 2 章 4 の競合・先行条件検査（ボード子の既存 worktree/branch は再利用可否の判定を含む）→ 2 章 5 の権限等確認 →（ボード子なら）claim 取得と SHA 保存 → 取得後の前提・所有権再確認 → 3 章の worktree 作成（または確認済みの既存 worktree の再利用）」とする。worktree 作成直前と、編集・push・PR 作成前に最新の Issue 状態・競合・自分の所有権を再確認する。新規競合や closed 化、失権があれば停止し、自分がこの run で作った worktree/branch と他者の作業を区別する。
5. `<!-- planning-parallel-issues board:... -->` がある子は **`planning-parallel-issues` の `references/session-workflow.md`（「実行側の事前確認と claim」「継続・公開・解放」）と `references/github-operations.md`（「固定 ref による claim のプロトコル」）だけ**を参照し、実行側の厳密な先行条件・事前確認・1 回の claim 取得・所有権の再確認・終端または停止時の（自分の `CLAIM_SHA` 保持時に限る）結果記録後の解放を行う。claim 取得前の停止や取得後の失権時は子へ書き込まず、他者 SHA を削除しない。このスキルに claim の具体操作を写さない。また、親からの子の選択や、明示的な計画引き継ぎ専用の手順（事前 4 点の公開・復元）へは戻らない。親からの子の選択は担当外である（ボード親の直接指定は 2 章 2 で事前停止する）。`--merge` のときの claim の解放の時点は 5 章。
   - **PR の向き先（`BASE`）:** ボードの子では、子本文の「状態と反映」・親 Issue（本文・コメント）・現状に合う既存の handoff・`--base` のうち指定があるものがすべて一致すれば、その branch を選ぶ。古い handoff は指定元にしない。どれにも指定が無ければ `main` とする。食い違えば黙って上書きせず、claim を取らずに止まって報告する。一般 Issue は 4 章で決めた値を使う。
     1. `survey` の直前の fetch に続けて、`survey` の後、route の操作（`followup` への引き継ぎを含む）より前に、4 章の `resolve`・`adopt` を実行する。ボードの子も `adopt` に `--checkout "$TARGET_ROOT"` を渡す。`resolve` には選んだ branch を渡し、`--source` は `--base` があれば `option`（ボードの指定と一致するときも）、ボードの指定だけなら `board`、どれも無ければ `default` とする。`resolve`・`adopt` が拒否されたら、下の「着手前の確認の拒否の扱い」に従う。この節で続けられると確認できず停止する場合は、claim を取らない。
     2. `adopt` の終了コード 1（`mismatch`・`unknown`）はその場で止まらず保持する。`open_pr` なら 2 章 4 の表に従って取り直し、その結果でも `open_pr` なら実際の `baseRefName` で案内して止まる。それ以外は route の操作・claim・worktree の作成や利用の前に止まり、今回の base と、照合できた場合は記録された base、出力の `reasons` と、あれば `evidence` を「着手前の確認の拒否の扱い」と「停止時の報告」に従って報告する。claim を取っていないので子へは書き込まない。終了コード 0（`first`・`match`・`skipped_no_resources`）なら次へ進み、以降は `base.json` の `branch` を `BASE` とする。`followup` には `base.json` があるときだけ、これと `BASE` を引き継ぐ。
     3. 既存の worktree・branch は、再利用を決める前（claim の前）に `base_info.py bind --base-info "$BASE_INFO" --checkout "$TARGET_ROOT" --branch "$FEATURE" --verify-only` で照合する（`FEATURE` は再利用する branch。実行に使う `uv` とスクリプトのパスは 3 章と同じ）。照合できなければ、下の「着手前の確認の拒否の扱い」に従い、記録した base と違う base の作業を混ぜないため再利用せずに止まる（条件 3）。
   - **`main` 以外の base と `--merge`:** `BASE` が `main` 以外でも、指定元（`--base`・ボードの指定）によらず `--merge` を適用し、`main` と同じ経路（最終の全体レビューをループの 1 サイクル目で代える・CI・ループ・finalize）で進める。5 章のとおり、ループの `start` に `--merge-into "$BASE"` を渡す。

   - **上流の branch を base に指定したとき:** 以下は `--base upstream:<branch>` の run だけに適用し、1 章の「`--merge`」、この章の「`main` 以外の base と `--merge`」、5 章の CI green の確認と「実行記録の投稿」の 4 より優先する。
     - **対象:** `projects.toml` に `upstream` を宣言した登録先の一般 Issue だけ。ボードの子では使えず、`resolve_issue.py` が実行記録の準備・claim より前に拒否する。
     - **fetch:** 2 章の 4・4 章の「base の解決（一般 Issue）」・3 章の 1 では、`origin` の fetch に続けて次のコマンドで上流を取得し、成功してから後続の `survey`・`resolve`・`check` に進む。

       ```bash
       git -C "$TARGET_ROOT" fetch --no-tags --prune --refmap= upstream '+refs/heads/*:refs/remotes/upstream/*'
       ```

     - **`BASE`:** `resolve` の出力と `base.json` の `branch` を使う。5 章の `pr-check`・`pr-create` の `--base` にはこの値をそのまま渡す。次の 2 か所だけ読み替える。
       - 4 章の `resume_check.py` の `--base` には、`BASE` ではなく `upstream:<branch>`（`base.json` の `remote` と `branch` を `:` でつないだ値）を渡す。
       - 3 章の連鎖で引き継いだときの報告と差の確認では、`origin/$BASE` を `upstream/<branch>` と読む。
     - **`--merge`:** branch 名（`upstream:main` を含む）によらず、`--merge`・レビュー修正ループ・`finalize.py`・Issue の close を適用しない。`--merge` が指定されていれば、適用しない理由を利用者に伝えて続ける。最後の全体レビュー（4 章の 8）は行う。
     - **push:** `origin`（fork）の feature branch にだけ push する。上流には push せず、fork の `main` も書き換えない。push 前の `pr-check` は `--repo <上流> --head-repo "$REPO" --base-info "$BASE_INFO"` とし、`--base`・`--checkout` は 5 章のとおり渡す。`<上流>` は `base.json` の `repository`（`owner/repo`）、`REPO` は Issue がある fork の `owner/repo` とする。
     - **秘密検査:** 5 章の手順で、`base.json` の `remote`・`branch`（`upstream`・`<branch>`）を渡し、上流の base から HEAD までを対象にする。上流の base に `.gitleaks.toml` が無い場合は `repository-ownership` の「上流を宣言した登録先」に従う。
     - **PR の作成:** `pr-create --repo <上流> --head-repo "$REPO" --base-info "$BASE_INFO"` を使う。`--base`・`--head` などは 5 章のとおり。
     - **PR 本文:** 上流の CONTRIBUTING・PR テンプレートがあれば従い、上流の読者に目的・設計・検証が伝わるように書く。ワークスペースの PR 書式（`pr-authoring`）や 5 章の必須項目は適用しない。非公開の Spec・Plan のパス、fork の Issue を指す `#N`、`Closes` など Issue を閉じる語は書かず、ラベルも付けない。fork の Issue との対応は、その Issue に投稿する実行記録に残す。
     - **終端:** PR の作成後は `ci_required` によらず上流の CI を待たずに、fork の Issue へ `pr_created` で実行記録を投稿する。`pr` には上流の PR の URL を書く。最終報告でその URL を伝えて終え、`/pr-review-fix-loop`（Pi は `/skill:pr-review-fix-loop`）は案内しない。

### 着手前の確認の拒否の扱い

この節は 2 章・3 章の呼び出しと、4 章「実行記録の準備」の `resolve`・`adopt`・`resume_check` の呼び出しの両方に適用する。4 章にある停止や session の削除を行う前に、司令塔はこの節で原因を分ける。`.agents/recoverable-failures.md` の「拒否と run の終了の区別」に従い、helper の終了コードや `stop` だけで run を終えない。以下の条件番号は同文書の「最終停止の条件」を指す。

`base_info.py` は拒否時（argparse の usage エラーを除く）に stdout の `rejection` で `target`（拒否した対象）、`errors`（検査の全エラー）、`preserved`（保全した記録・資源）、`next_operations`（次に取れる正規の操作とその条件）を返す。`next_operations` が空なら、helper の中で続ける正規の操作は無い。司令塔が入力を組み立て直す場合は、元の指定を変えず、拒否された操作で新たな記録や起動が無かったことを確かめる。`resume_check.py` は `stop` のとき `reasons`・`resources`・`checks` で検出した全エラーと資源を返す。終了コード 2 で JSON が無いときは stderr を読む。停止の報告には、実際に当たった分岐、根拠、保全したものと使えなかった手段を残す。

- **`resolve_issue.py`・`loop.py check-options`・`implement_task.py check`・`review_spec.py check`・`review_design.py check`・`review_plan.py check`（A-1・A-4）:** 終了コード 2 の拒否を読み、司令塔が `INPUT` の切り出しや引数の並べ方を誤っただけなら、利用者の指定を変えず組み立てだけを直し、同じ検査をやり直す（(a)。同じ訂正は繰り返さない）。未知・重複・値の無いオプション、`--merge` なしのループ用オプション、設定に無い agent、未登録のリポジトリ、PR や closed の参照など、利用者の指定そのものが拒否された場合は、指定を読み替えると別の run になるため条件 4 で止まる。未登録のリポジトリから別の登録先を推測しない。設定・雛形の不整合（`agents` が 2 つ以上、役割の `writes` の不一致、`fallback` と同じ名前の agent など）は作業範囲外の設定を書き換えず、理由を報告して条件 4 で止まる。`resolve_issue.py` で読み取りが一時的に失敗した場合は「停止時の報告」に従い、間をおいて 1 回だけ実行し直す。
- **司令塔の登録の拒否（`loop.py check-options`・`controller_runtimes.py resolve`）:** 司令塔の runtime 名の写し違いなら、正しい名前で同じ検査をやり直す。未登録の司令塔は登録と対応が要るので、自分で登録せずに条件 4 で止まる。自己レビューに対応していない司令塔への `self-review` の `self` の割り当ても条件 4 とし、pr-review-fix-loop の「ランタイムごとの違い」の「司令塔の登録と自己レビュー」の書き方で再開のコマンドを案内する。どちらも worktree・claim・PR の前に止まる。
- **ボードの親の判定（A-2）:** 2 章 2 の案内のみとし、司令塔は子の選択を自動でやり直さない。親からの子の選択は担当外であり、この範囲のまま実装に進めない（条件 4）。
- **`project_clone`・`prepare`（A-3）:** 初回の `prepare` がネットワークや API の一時的な原因で失敗したら、司令塔は登録された `path` に何も作られていないことを確かめ、間をおいて 1 回だけ `prepare` を実行し直し、成功したら `project_clone` をやり直す。`path` に別のリポジトリ・ファイルがある場合や、やり直しても登録先の checkout を確定できない場合は、他者の物を退かしたり未確認の checkout を使ったりせず、条件 3 で止まる。
- **`survey` の拒否（A-8）:** 2 章 4 のとおり、司令塔は組み立ての誤りを (a) として直すか、一時的な失敗なら新しい `--state` で間をおいて 1 回だけ実行し直す。それでも競合を判定できなければ、他者の作業に重ねるおそれがあるため条件 3 で止まる。
- **`survey` の `open_pr`（A-9）:** 司令塔は PR の本文を独自に分類しない。停止を確定する前に、同じ `STATE_SESSION` 内の新しい `--state` に `survey` を 1 回取り直し、成功したら `STATE` を切り替えて新しい `route` に従う。言及だけの PR は `survey` が除外し、取得後に閉じられた・マージされた PR は最新の事実に従って `blocked`・`followup`・`initial` に振り分けられる。取り直しても `open_prs` に PR が残るなら、`survey` が関連 PR と判定したものであり、二重に着手しうるため `initial` に切り替えず条件 3 で止まる。取り直しに失敗したときは上の `survey` の拒否に従い、新しい判定を得られないまま先に進まない。照合した PR・`matched_by`・取り直した `route`（取得できなければその理由）を報告に書く。
- **`survey` の `blocked`（A-10）:** 司令塔は 2 章 4 の表の免除条件を確認し、当たる場合だけ既存資源を照合する。免除に当たらない `MERGED` の PR・claim・`dirty`/`unknown` 以外の分類の資源を見つけたら、この run の作業として再利用せず条件 3 で止まる。マージ後の残作業には `issue-followup-after-merge` を案内する。
- **`base_info.py resolve`（A-11）:** 終了コード 3 は司令塔が fetch から 1 回だけやり直す。それでも失敗し、base を確かめる手段が無ければ条件 3 で止まる。終了コード 2 で `origin` に無い branch や対象 Issue の `issue-N` を番号の境界で含む名前が拒否された場合は、利用者の `--base` やボードの指定を読み替えず、条件 4 で止まる。出力先が既にある場合は、先に成功したこの run の `RECORD_SESSION` の `resolve` の出力であり、`branch`・`source` が今回の値と一致することを確かめる。確かめられたら `resolve` は重ねず、その出力の `branch` を `BASE` として `adopt` へ進む。出力の帰属や今回の入力との対応を確かめられなければ、上書きも削除もせず保全し、条件 3 で止まる。
- **`base_info.py adopt`（A-12）:** 終了コード 3 は司令塔が (f) に従い出力の有無を照合し、まだ適用されていなければ 1 回だけやり直す。終了コード 2 で `base.json` が既にある場合（照合で作成済みと分かった場合も同じ）は、先に成功したこの run の `RECORD_SESSION` の `adopt` の出力であり、その `branch`・`ref`・`sha` が `resolve` の出力と一致することを確かめる。確かめられたら `adopt` は重ねず次へ進む。出力の帰属や対応を確かめられない、または再実行しても base の照合を済ませられない場合は、残る記録を保全して条件 3 で止まる。終了コード 1 の停止は 2 章 4・5 の順で判断する。
  - `mismatch`: 有効な `base.json` の base と今回の base が異なる。どちらで続けるかは利用者が指定する。黙って別の base で続けず、条件 4 で止まる。session の欠落や `base.json` の未記録を挟んで古い記録の base と食い違った場合は、直近の run ではなく過去の実行記録の base との食い違いだと明示し、`reasons` と `evidence.recorded_source`（`url`・`base_info`）を報告する。
  - `unknown`: 過去の base を安全に照合できないため条件 3 で止まる。該当するのは、複数の session が一致したとき、実行記録が読めない・コメント URL が無い・投稿試行の `result.json` や照合に使う `record.json` が壊れているなど記録を照合できないとき、`base.json` が読めないか壊れているとき、`ended_at` が同着のとき。session が欠落しているか、`base.json` が未記録で古い記録にも有効な `base.json` が無い場合は、対象 Issue の worktree・ローカル branch・origin の remote branch・open PR・除外できない claim が残っていれば `unknown` とする。単独起動の `followup` で資源を確認する際、`--followup-state` の `own.claim_sha` が origin の実測値と一致しない場合（失権を含む）も `unknown` とする。「停止時の報告」に従って根拠と再開方法を報告する。
  - 終了コード 0 のうち `skipped_no_resources`、または欠落・未記録を挟んで古い記録の `base.json` と照合した `match` は、`state`・`reasons`・`evidence` を 4 章の「base の解決（一般 Issue）」に従って記録する。
- **`resume_check.py check`（A-13 / E11）:** 司令塔は終了コード 2 の原因が `gh`・`git` の一時的な失敗（ネットワーク、API の 5xx・rate limit、タイムアウト）なら、「停止時の報告」に従い間をおいて 1 回だけ実行し直す。呼び出しの組み立ての誤りなら (a) として直す。ボードの子はこの helper を再実行せず、2 章 5 の手順で扱う。照合に必要な読み取りが回復せず、所有を確かめられなければ条件 3 で止まる。`stop` は次のように分け、記録や資源を変更して判定を通さない。
  - `unreadable`: 信頼できる作者の実行記録のブロックが壊れているか未知の版。実行し直しても前回の状態は分からず、誤った資源を引き継ぎうるため条件 3。
  - `tie`: 最新の記録が同着で、どちらが前回の run か決められないため条件 3。
  - `other`: 最新の記録が `pr_created`・`merged` など `stopped` 以外。2 章 4 の順で `open_pr`・`followup` を先に扱い、それ以外にこの結果が残るときは、前回の終わり方と残る資源の対応が分からず、完了済みの作業に重ねうるため条件 3。マージ済みなら `issue-followup-after-merge` を案内する。
  - `none` で資源が残る: 対応する停止記録が無く、`issue-N` の資源が他者や手作業のものではないと確かめられないため条件 3。
  - claim が残る、資源が条件を満たさない、`TASK_RECORD` で連鎖を確認できない、候補が無いか同着で選べない: 引き継ぐと他者の作業を横取りしうるため条件 3。隔離された `agent-external:` の worktree は `reasons` に出るだけで、それ自体は止まる理由にしない。
- **`base_info.py check`（A-15）:** 司令塔は終了コード 3 なら fetch から 1 回だけやり直す。それでも base を照合できなければ、検査が済んだとみなさず条件 3 で止まる。`missing` は base が origin から消えた状態、`diverged` は記録した SHA が今の base の祖先でない状態。記録した base のままでは PR が今の base と合わず、別の base への変更は指定の読み替えになるので、やり直さず条件 4 で止まる。
- **`base_info.py bind --verify-only`（A-16）:** 司令塔は一時的な終了コード 3 なら (f) に従い成否を確かめ、未実施と確認してから 1 回だけやり直す。結び付けを照合できなければ、記録した base と違う base の作業を混ぜうるため、その worktree を再利用せず条件 3 で止まる。
- **`base_info.py bind --start`（`entry-base-2`）:** 3 章の引き継ぎで、司令塔は終了コード 2 が自分の入力の組み立ての誤りなら (a) として直す。終了コード 3 なら (f) に従い `git config` で対象 branch の base の ref と起点を読み直す。結び付けが意図した `ref` と `--start` の SHA になっていれば重ねず、操作前のままと確かめ、失敗の原因を解消できた場合だけ同じ操作を 1 回やり直す。終了コード 1 の `mismatch`・`unknown`（不一致、片方だけの結び付け、分岐点を確認できない、`main` 以外の未確認の結び付けなど）や、やり直しても結び付けを照合できない場合は、起点を書き換えると別の base の作業を混ぜうるため条件 3 で止まる。

`gh issue/pr` には毎回 `--repo "$REPO"` を付ける。`gh api` は `--repo` を受け付けないため、`repos/<owner>/<repo>/...` の完全な endpoint で対象を固定し、一覧は `--paginate` で取得する。helper は入力検証のみで、競合・承認・claim の確認済み証拠にはならない。

## 3. Herdr と作業場所

着手条件がそろったら、`HERDR_ENV=1` の場合に `herdr-agent-task` と `herdr` を読む。**現在の pane** をリネームし、担当タスクを設定する。他 pane や focus を変更しない。

```bash
ISSUE_PANE_ID="${HERDR_PANE_ID:?}"
ISSUE_PANE_LABEL="${REPO##*/}:#${NUMBER:?}"
herdr pane rename "$ISSUE_PANE_ID" "$ISSUE_PANE_LABEL"
herdr-agent-task set "Issue #$NUMBER 実装・PR作成"
```

`REPO` と `NUMBER` は入力解決・所有者確認済みの対象 Issue から取る。リポジトリ名は `owner/repo` の `repo` 部分で、登録名や PR 番号ではない。`ISSUE_PANE_ID` と `ISSUE_PANE_LABEL` はこの run の間保持する。現在 pane が特定できない・rename が失敗した場合は、別 pane を推測せず、`ISSUE_PANE_ID`・`ISSUE_PANE_LABEL` を未確定のまま作業を続ける（ペイン名は表示であり、本来の作業を止める理由にしない）。以降のペイン名の更新（下の終了状態）は行わず、更新できなかったことと理由を最終報告（止まるときは停止の報告）に書く。`herdr-agent-task` が失敗したときも、作業を止めずに報告する。

### ペイン名の終了状態（Issue 起点の run だけ）

ペイン名と `herdr-agent-task` の担当タスク表示は別である。以下は `HERDR_ENV=1` で、確認済みの `ISSUE_PANE_ID`・`ISSUE_PANE_LABEL` があるときだけ行う。未確定なら更新せず、その理由を報告する。他 pane・focus は変更しない。

| 観測した状態 | 名前の更新 |
| --- | --- |
| 対応 PR のマージ成功を確認（finalize の `merged: true` など） | 確認した時点で `herdr pane rename "${ISSUE_PANE_ID:?}" "${ISSUE_PANE_LABEL:?}:END"` |
| 予期しない障害で処理を中断する | 停止の報告前に `herdr pane rename "${ISSUE_PANE_ID:?}" "${ISSUE_PANE_LABEL:?}:Glitch"` |
| PR 作成だけで完了、マージ未実施、通常の工程区切り・待機、想定された停止 | 名前を維持。`END`・`Glitch` を付けない |

- **予期しない障害:** 必要なツール/API の失敗（「停止時の報告」の読み取りの実行し直しと、`.agents/recoverable-failures.md` の (f) の照合の後も解消しないもの）、`resume_check.py check` の終了コード 2 のうちツールの失敗（同じ）、`base_info.py` の終了コード 3 で実行し直しても解消しないもの、担当の起動・結果形式の失敗で依頼し直し・復旧の上限の後も残るもの（設計レビュー・Spec レビュー・Task。Plan レビューでは止まらずに見送る）、全レビュアーの失敗、資源の停止未確認（下の `close` での想定された停止を除く）、(e) の上限の後も解消できない検証失敗、後片付けなどの実行障害。helper の `stopped`・`error` という値だけで決めず、`stage`・`reason` と実際の原因で分類する。
- **想定された停止:** 不正入力・設定の事前拒否（`base_info.py resolve` の終了コード 2 を含む）、`base_info.py` の `adopt`・`check`・`bind` の終了コード 1、`resume_check.py check` の `stop`、終了コード 2 のうち引数・ボードの子、競合・claim/ロック、Issue の closed 化、未完了依存、利用者に留保された判断（1 章）・明示承認待ち、許可されない操作・安全境界での停止、設計レビュー・Spec レビューの `decide` の `stop`（`needs_judgment` の指摘・問いの答えが残る）、Plan レビューの `decide` の `stop` で利用者に留保された判断が未回答の場合、「Plan のレビュー」の 13 で、採否が `stop` なのに結果を照合できない場合（条件 3）、`--spec-review` の無い run の builder check（brainstorming）で利用者に留保された判断に当たる問い（4 章の 4）、この run の push で説明できない PR の HEAD を 5 章の照合で確認し、採用せずに止まる場合（条件 3）、実行予算・サイクルの上限、base との食い違う競合（base-conflict.md 6 節の食い違い。追随で解消できない検証の失敗を含む）・取り込みの回数の上限（base-conflict.md 1 節）・取り込みの前の予算不足、4 章の「連鎖で引き継いだ再開」の照合での停止（引き継いだ commit の根拠と食い違う `plan.json`、作り直しの前の照合で残る停止、設計レビュー・Spec レビューの 2 回目を行えない、利用者に留保された判断に当たる作るものの変更）、4 章の「連鎖が空の再開」の照合での停止（利用者に留保された判断が残る `stop` の門、作り直しの前の照合で残る停止、設計レビュー・Spec レビューの 2 回目を行えない）、設計レビュー・Spec レビューの `rerequestable` の失敗で、このセッションが Spec を編集していなかった（安全境界）、再開の run が `rerequestable` の記録の依頼し直しを利用者に確かめる停止。設計レビュー・Spec レビュー・Plan レビューの `close` が `unknown` を返した場合と、復旧の手順どおり 1 回やり直しても `running` のままの場合も、安全のための想定された停止とする。CI 待ち・mergeable 計算中などの待機や、run を中断せず再試行・回復する一時的な失敗も `Glitch` にしない。
- ループの `head_moved` は、それ自体を issue-to-pr の停止に数えない。ループの手順でその run を終え、5 章の 6 の判定と照合を経て、条件を満たす場合は新しいループの run で続ける。
- 1 章の「会話の中の自然文による再開」に従って案内だけで終える場合は、run を始めていないのでペイン名を変えない。
- マージ後に関連 Issue 更新などが失敗し、その障害で中断する場合は **`Glitch` を優先**する。マージ済みの事実を取り消す意味ではなく、報告ではマージ成功と未完了の後続処理を分ける。通常の待機では `END` のままにする。
- rename 自体が失敗しても、元の停止理由やマージ結果を隠さず、ペイン名が未更新であることも報告する。更新のために別 pane を探さず、rename の再帰的な再試行もしない。この表示処理で既存の停止・回収・マージ権限を変更しない。

**必須:** `superpowers:using-git-worktrees` と `repository-ownership` に従い、status・worktree 一覧・ignore を確認する。新しい worktree の名前は `issue-N-<要約>`、`FEATURE` は `feat/issue-N-<要約>` または `fix/issue-N-<要約>` とする。URL と #番号で作成方法を分けない。プロジェクトの worktree も親の ignored `.claude/worktrees/` に配置し、登録された clone の中に作らない。親の detached HEAD 直下では編集しない（ただしボード子で 2 章 4・5 および `session-workflow.md`「実行側の事前確認と claim」の 6 に従い、状態・`HEAD`・差分を確認し、claim の前に `bind --verify-only` で照合して再利用できると判断した既存 worktree は、新規作成せず引き継ぐ。再利用する場合も `repository-ownership` の route check と、作業開始前の最新状態・claim 所有権の再確認は省略しない）。

`$RECORD_SESSION/base.json` が無い場合、`issue-followup-after-merge` の単独起動の `change` に限り、同スキルの 1 章（このスキルの 2 章の 5 を参照）の規則で決めた追加 PR の向き先 `BASE` を `BASE_BRANCH` に渡す。ボードの子では claim の事前確認・取得に使った branch と一致することを確かめ、食い違えば止まる。`BASE_SOURCE` はボードの指定で決めた場合は `board`、ボードの指定が無く利用者の追加指示で決めた場合は `option`、どちらの指定も無ければ `default` とする。`BASE_PENDING="$RECORD_SESSION/base.pending.json"`、`BASE_INFO="$RECORD_SESSION/base.json"` とし、作成済みの `RECORD_SESSION` で 4 章の「base の解決（一般 Issue）」の fetch → `resolve` → `adopt` を行う。ボードの子で、今回の `survey` 後に新規取得・登録した自分の claim を記録した `STATE` がある場合は、`adopt` に `--followup-state "$STATE"` を追加する。資源の確認では `own.claim_sha` が origin の実測値と一致する場合だけその claim を除外する。`--resume-state` で前回から引き継いだ claim は除外しない。ledger と対象の binding は作り直さない。`adopt` が成功したら `base.json` の `branch` を `BASE` として 1 に進む。`resolve`・`adopt` の拒否は 2 章の「着手前の確認の拒否の扱い」に従い、解消できない場合は session を消さず、理由を報告して worktree を作らずに止まる。ほかの経路で `base.json` が無い場合は、採用した base を照合せずに worktree を作ることになるため止まる（条件 3）。引き継いだ `base.json` と `BASE` はそのまま使い、解決し直さない。

1. worktree を作る直前（引き継ぎでは使う直前）に、対象 repository の remote 追跡 ref を更新し、fetch が成功したら記録した base を照合する。fetch の一時的な失敗は「停止時の報告」の「読み取りの一時的な失敗」に従い、間をおいて 1 回だけ実行し直す。`base.json` の `remote` が `upstream` のときは、2 章の 5「上流の branch を base に指定したとき」の fetch も行ってから `check` する。

   ```bash
   git -C "$TARGET_ROOT" fetch origin --prune
   uv run --project "$PARENT/tools/devenv" --locked python "$SKILL_DIR/scripts/base_info.py" check \
     --base-info "$RECORD_SESSION/base.json" --checkout "$TARGET_ROOT"
   ```

   `same` なら続ける。`advanced` なら `base.json` の `sha` を書き換えず、その SHA のまま続けて前進を報告する。`missing`（base branch が origin から消えた）・`diverged`（記録した SHA が現在の base の祖先でない）は、記録した base のままでは PR が現在の base と合わず、別の base への変更は指定の読み替えになるため止まる（終了コード 1、条件 4）。終了コード 3 は fetch から 1 回だけやり直し、それでも 3 なら予期しない障害として止まる。
2. 新規の場合は、`base.json` の `sha` から worktree を作り、作った branch に base と作業の起点を結び付ける。

   ```bash
   uv run --project "$PARENT/tools/devenv" --locked python "$SKILL_DIR/scripts/base_info.py" worktree \
     --base-info "$BASE_INFO" --checkout "$TARGET_ROOT" \
     --path "$PARENT/.claude/worktrees/issue-N-<要約>" --branch "$FEATURE" \
     --attempt-record "$RECORD_SESSION/worktree-attempt.json"
   ```

   指定した base の SHA から作るので、統合用の branch を後から merge しない。

   **`worktree` の作成が拒否された場合（A-17）:** 司令塔は `rejection` を読み、終了コード 3 で一時的な原因を解消できたら、同じ記録・同じ引数で 1 回だけやり直す。helper は branch も作成先も無ければ記録の `attempt_id` で作り直す（成功は `state: created`）。資源が残っていれば、作成の記録のパス・branch・base の ref と SHA が今回と一致し、実体のある worktree が同じパス・branch で登録されていることを確かめる。ロックされている場合は、理由が `issue-to-pr-attempt: <attempt_id>` と一致することを確認する。ロックの有無にかかわらず、管理領域の `issue-to-pr-attempt.json` の識別子が記録と同じで、HEAD が記録した SHA と一致し、作業状態が空で、既存の base と起点の結び付けに食い違いが無いことを照合する。すべて満たす場合だけ、足りない結び付けを書き、試行のロックが残っていれば解除し、`state: reused` を返す。`created` と `reused` のどちらも後続の SHA の照合に進む。

   管理領域の識別子が無い、作成の記録で既存の branch・作成先の帰属を立証できないなど、照合の条件を満たさなければ（終了コード 2）、他者や由来不明の資源を使いうるため条件 3 で止まる。再実行しても終了コード 3 で作成や結び付けの完了を確認できない場合も、未確認の worktree を使わず条件 3 で止まる。記録・資源を削除したり識別子を手で補ったりせず、`errors` と `preserved` を報告する。

`--base` またはボードの指定で決めた run では、規則より具体的な利用者の指示として、AGENTS.md と `.agents/projects/<name>.md` の「`origin/main` から worktree を作る」を `base.json` の SHA に読み替える。読み替えたことを Spec の決定記録と PR 本文に書く。未指定の run は今の規則のままとする。

一般 Issue で `resume_check` の `decision` が `inherit` のときは、新しい worktree を作らず `selected.worktree` を使う。上の fetch と base の照合の後、`resume_check.py check` をもう一度実行する（コマンドは 4 章の「実行記録の準備」と同じで、`--state-root "$PARENT/tmp/agents"` を付ける）。拒否は 2 章の「着手前の確認の拒否の扱い」に従う。`decision` が `inherit` で、`selected` の worktree・branch・head が準備のときと同じであることを確かめる。`inherit` を確認できない、または `selected` が違う場合は、準備の後に資源が動いた可能性があり、ほかの run の操作を否定できないため条件 3 で止まる（W1）。`FEATURE` を `selected.branch` として、使う前に照合する。

```bash
uv run --project "$PARENT/tools/devenv" --locked python "$SKILL_DIR/scripts/base_info.py" bind \
  --base-info "$BASE_INFO" --checkout "$TARGET_ROOT" --branch "$FEATURE" --verify-only
```

この `bind --verify-only` で照合できない worktree は、2 章の「着手前の確認の拒否の扱い」に従い再利用しない。

`selected.chain` が空なら、`selected.worktree` で `git merge --ff-only <base.json の sha>` を実行する（W2）。事前の fetch の一時的な失敗の扱いは上の 1 と同じ。`merge --ff-only` が失敗したら、`.agents/recoverable-failures.md` の (f) に従い、`git worktree list --porcelain` の登録、`selected.worktree` の checkout 中の branch・HEAD・`git status --porcelain` を読み直す。成功扱いと再実行のどちらも、同じ worktree が登録され、そこが `selected.branch` を checkout し、作業状態が空であることが前提である。

- 前提を満たし、HEAD（`selected.branch` の先端）が既に `base.json` の `sha` なら、マージは重ねず起点の更新へ進む。
- 前提を満たし、HEAD が操作前の `selected.head` のままで `sha` の祖先であり、Git の stderr で index のロックなど一時的な原因を確かめた場合だけ、`resume_check` で同じ `selected` と所有を再確認し、同じ `merge --ff-only` を 1 回だけ実行し直す。失敗したら再び照合し、済んでいる場合だけ先に進む。再実行は重ねない。
- 登録が無いか別の branch なら、登録・所有を確認できないため、自動で切り替えず条件 3 で止まる。HEAD が `sha` の祖先でない、別の由来不明の SHA に動いた、作業状態に差分がある、原因を確認できない、または再実行後も更新を確認できない場合は、他者の変更を取り違えうるため条件 3 で止まる。

マージの終了コードが 0 でも、HEAD が `base.json` の `sha` と一致することを確かめる。違えば、この操作の結果と確認できないため条件 3 で止まる。一致したら、上の `bind` の `--verify-only` を `--start <HEAD の完全な SHA>` に替えて起点を更新する。`bind --start` の拒否は 2 章の「着手前の確認の拒否の扱い」（`entry-base-2`）に従い、成否を照合して終了コード 3 は未実施なら 1 回だけやり直す。終了コード 1 の `mismatch`・`unknown` なら結び付けを確認できず、別の base の作業を混ぜるおそれがあるため条件 3 で止まる。終了コード 2 のうち司令塔の入力の組み立ての誤りは (a) として直す。

`selected.chain` が空でないときは fast-forward も起点の更新もせず、連鎖の起点（`selected.chain` の最初の `revision`）はそのまま、`base.json` の `sha` は今回の観測値として報告する。`origin/$BASE` との差は、PR の作成後の mergeable の確認と、`--merge` のときのループの base の競合の手順（[base-conflict.md](../pr-review-fix-loop/references/base-conflict.md)）で扱う。このときも `repository-ownership` の route check（`assert_working_root`）を省略しない。`selected.chain` が空でないときの Spec・Plan・Task の扱いは 4 章の「連鎖で引き継いだ再開」に、空のときは 4 章の「連鎖が空の再開」に従う。

**最初の採用した SHA:** worktree を作った直後（引き継ぎでは上の fast-forward の後。連鎖で引き継いで fast-forward をしないときは `selected.head`）の HEAD の完全な SHA を、この run の最初の採用した SHA として控える。新規の場合は `base.json` の `sha` と一致することを確かめる。Spec の決定記録の「作業場所」（4 章の 2）に書き、Spec・設計レビューの依頼の `revision` と `plan.json` の `base`（「実装の作業領域」）には、今の HEAD ではなくこの値を使う。作業 worktree がこの SHA からずれていても（外部の未 commit の変更・外部の commit・branch の切り替え）、`implement_task.py isolate` の照合で採用した SHA にそろえて続ける（「採用した SHA との照合と隔離」）。main worktree の変化と feature worktree の外部の変更は、停止理由にしない。

## 4. 推奨案 → Spec → Plan → 実装

### 実行記録の準備

明示入口から入った run または 1 章の「会話の中の自然文による再開」で始めた run で、2 章の対象と所有者が確定（およびボード親でないと確認）した直後、2 章の設定検査（`loop.py check-options`・`implement_task.py check`・`review_spec.py check`・`review_design.py check`）と worktree・claim より前に 1 回行う。Pi の自然文から入力だけを解決して入口を案内する経路、2 章 2 でボードの親 Issue を対象外として停止する経路、および入力・所有者が未確定の経路では、session も ledger も作らず投稿しない（未準備による実行記録 `failed` とも報告しない）。

- **session と保存先:** 親の main worktree で `agent_tmp.py mkdir issue-<N>-run-record` を実行し、`RECORD_SESSION` を得る。`TARGET_STATE="$RECORD_SESSION/target.json"`、`LEDGER="$RECORD_SESSION/budget.jsonl"`、`RECORD_OUT="$RECORD_SESSION/record"`、`RECORD_REQUEST="$RECORD_SESSION/request.json"`、`DOCUMENTS="$RECORD_SESSION/documents.json"`、`ANSWERS="$RECORD_SESSION/answers.json"`、`BASE_PENDING="$RECORD_SESSION/base.pending.json"`、`BASE_INFO="$RECORD_SESSION/base.json"`、`LOOP_CHAIN="$RECORD_SESSION/loop-chain.jsonl"` とする。これらはこの run の間保持する。これらの予約済みのパスは、この節と各手順が定めた用途にだけ使う。ほかのスキル（pr-review-fix-loop・review-fix-planning など）の対象情報や一時出力を、これらのパスや同じファイル名で `RECORD_SESSION` に書かない（PR の対象情報を `target.json` に書くと binding が失われ、実行記録を投稿できなくなる）。再開で `TARGET_STATE` が前回の run のセッションの `target.json` を指すときも同じである。
- **記録の種類:** `LEDGER` は `issue_budget.py` で作る予算記録で、更新は `start`・`mark` だけにする。`issue_budget.py` は `"$PARENT/.agents/scripts/issue_budget.py"` にあり（`$SKILL_DIR/scripts/` には無い）、どの手順でも `uv run --project "$PARENT/tools/devenv" --locked python "$PARENT/.agents/scripts/issue_budget.py" <サブコマンド> ...` の形で実行する。Task の依頼結果（Task 名、依頼回数、`requested_agent`・`actual_agent`・`identity`・`elapsed_seconds`、verdict、accept、retained）を `budget.jsonl` に手書きしない。Task の依頼記録は `implement_task.py cleanup` が `RUN_DIR` の兄弟の `TASK_RECORD`（`<RUN_DIR 名>.record.json`）へ保存する。`TASK_RECORD` は、再開の判定（`resume_check.py`）でも、前回までの run が取り込んだ commit の連鎖の確認に使う。SDD の設計判断・contingency・deferred は実装セッションの台帳（`<IMPLEMENT_SESSION>/progress.md`。4 章の「実装の作業領域」）に残す既存の意味のままとし、`LEDGER`・`TASK_RECORD` と混同しない。
- **base の解決（一般 Issue）:** `RECORD_SESSION` を作ったら、再開の判定・予算の `start` より前に、2 章の 2 で求めた `TARGET_ROOT` で解決する。`BASE_BRANCH` は `resolve_issue.py` の `base`（`null` なら `main`）、`BASE_SOURCE` は `--base` があれば `option`、無ければ `default` とする。fetch が成功してから `resolve` を実行する。ボードの子はここでは解決せず、2 章の 5 で同じ helper を使う。`resolve_issue.py` の `base` が `upstream:<branch>` のときは、その値をそのまま `BASE_BRANCH` に渡し、上流の fetch と `resume_check.py` の `--base` の値は 2 章の 5「上流の branch を base に指定したとき」に従う。

   ```bash
   git -C "$TARGET_ROOT" fetch origin --prune
   uv run --project "$PARENT/tools/devenv" --locked python "$SKILL_DIR/scripts/base_info.py" resolve \
     --checkout "$TARGET_ROOT" --branch "$BASE_BRANCH" --source "$BASE_SOURCE" \
     --issue "$NUMBER" --output "$BASE_PENDING"
   ```

   `resolve` の終了コード 2（入力の誤り。`origin` に無い branch や、対象 Issue の `issue-N` を番号の境界で含む名前も拒否する）なら、`uv run --no-project python "$PARENT/.agents/scripts/agent_tmp.py" rm "${RECORD_SESSION:?}"` で session を消して止まる。終了コード 3 は fetch から 1 回だけやり直し、それでも 3 なら同じ手順で session を消し、予期しない障害として止まる。いずれも一般 Issue では session・ledger を残さず、実行記録を投稿しない。

   成功したら、`resolve` の stdout の JSON の `branch` を `BASE` に控え、過去の `stopped` の実行記録に対応する base と照合する。

   ```bash
   uv run --project "$PARENT/tools/devenv" --locked python "$SKILL_DIR/scripts/base_info.py" adopt \
     --session "$RECORD_SESSION" --repo "$REPO" --issue "$NUMBER" \
     --checkout "$TARGET_ROOT" --state-root "$PARENT/tmp/agents"
   ```

   終了コード 0（`first`・`match`・`skipped_no_resources`）では `base.pending.json` が `base.json` になる。`skipped_no_resources` は、照合対象の `stopped` 記録に対応する有効な `base.json` が見つからず、session が 1 件以上欠落していて、対象 Issue の残存資源が 0 件と確認できたため、base の照合を省いて採用したことを示す。session の欠落を挟んでも、残存資源が 0 件で、古い記録の `base.json` と照合して一致すれば `match` になる。`base.json` の未記録だけを挟み、古い記録に有効な `base.json` がある場合は、資源を確かめずにその base と照合し、一致すれば `match` になる。未記録の run は `adopt` が成功する前に止まっており、2 章 4 の順では資源を作っていない。

   `skipped_no_resources` と、欠落・未記録を挟んで古い記録の `base.json` と照合した `match` では、出力の `state`・`reasons` と `evidence` を Spec の決定記録・PR 本文・最終報告に残す。根拠は `missing_sessions`（session が欠落した実行記録の URL）、`unrecorded_sessions`（session はあるが `base.json` が未記録の実行記録の URL）、`checked_resources`（確認した資源と、該当すれば `excluded_own_claim_sha`。資源を確かめなかった場合は `null`）、`recorded_source`（参照した過去の実行記録の URL と `base.json` のパス。参照していなければ `null`）。

   終了コード 1（`mismatch`・`unknown`）は結果を保持して 2 章の 4 の順で扱う（その場では止まらない）。終了コード 3 は `adopt` を 1 回だけやり直し、それでも 3 なら予期しない障害として止まる。
- **再開の判定（一般 Issue だけ）:** base の解決に続けて、`inspect` の前に `resume_check.py check` を 1 回実行する。一般 Issue の `BASE` は `--base` があればその値、無ければ `main` である（上で控えた値を渡す）。ボードの子では呼ばない（既存の手順のまま）。

   ```bash
   uv run --project "$PARENT/tools/devenv" --locked python "$SKILL_DIR/scripts/resume_check.py" check \
     --repo "$REPO" --issue "$NUMBER" --checkout "$TARGET_ROOT" \
     --worktrees-root "$PARENT/.claude/worktrees" --base "$BASE" \
     --state-root "$PARENT/tmp/agents"
   ```

   `resume` が真（最新の信頼できる issue-to-pr の記録が `stopped`）なら再開である。`previous_target` があれば `TARGET_STATE` の値を `previous_target` に置き換え、それを `target` に再利用する（`inspect` を行わず、新しい `target.json` を作らない）。`previous_target` が無ければ `inspect` を行い、新しい binding を作る（`inspect` の終了コード 2 は既存の規則どおり binding を作れない run として続ける）。再開でなければ従来どおり `inspect` を行う。`decision` が `stop` または終了コード 2 でも、ここでは止まらず結果を保持する。予算の `start` は行い（止まる経路の実行記録を残すため）、設定検査の後、2 章の 4 の `survey` の route を確認する。保持した `adopt`・`resume_check` の結果は、2 章の 4 の順で扱う。
- **再開の予算と `resumes`:** 数え方は既存の規則のまま変えない。予算は最初の Issue 全体予算から先行 run の `active_seconds` を引いた残り（分）にする。先行 run の `active_seconds` は `previous_ledgers` の各 ledger を `"$PARENT/.agents/scripts/issue_budget.py" show --ledger <ledger>` で読んで合計し、最初の Issue 全体予算は最も古い ledger の予算を使う。`previous_ledgers` が空か読めない ledger があるときは、Issue の見積もりと判明している範囲から予算を決め、先行 run の能動時間を取得できなかったことと理由を報告・決定記録に書く（推測した値を実績と書かない）。`skipped_sessions` が空でないときは、その session の repository・Issue を `target.json` でも `request.json` でも確かめられず、先行 run の能動時間が欠けている可能性があるため、その旨と各パスを報告・決定記録に書く。再開では `resumes` は最新の記録の `resumes` を前 run までの累計として + 1 する。資源で `stop` になった再開も再開として数える。残りが無ければ利用者の明示の延長が無い限り再開せず、延長された場合はその値と根拠を記録して使う。
- **inspect:** 予算の start より先に、`resolve_issue.py` が返した `repo`・`number` で対象を固定し、見積もりと `size:` ラベルを読む。再開で `previous_target` があるときは行わない。

   ```bash
   uv run --project "$PARENT/tools/devenv" --locked python "$SKILL_DIR/scripts/run_record.py" inspect \
     --repo "$REPO" --issue "$NUMBER" --state "$TARGET_STATE"
   ```

   出力の `metadata`（`estimate.hours_high` など）と `size` を 2 章の報告に使う。`ok: false`、`metadata.status` が `broken`・`missing`・`unknown_version`、`size.status` が `missing`・`unknown`・`ambiguous`・`broken` でも停止せず、観測できた内容と `warning`・`reason` を報告して続ける。L・XL も報告だけにする。`inspect` が終了コード 2 で state を作れなかったときは、その理由を記録し、binding を作れない run として続行する（終了時は記録を failed と報告し、投稿したことにしない）。API の失敗で `ok: false` でも state は残るので、そのまま使う。
- **正式予算の start:** 着手時に分かる作業範囲から `BUDGET_MINUTES` を 1 つ決め、根拠（見積もりの上限、`--plan-review` がある run の Plan レビューの枠（「Plan のレビュー」の 11）、`--merge` のサイクル上限×レビュー/修正枠、検証・PR の枠など）を最終報告と Spec の決定記録に書く。再開では「再開の予算と `resumes`」で決めた残りを `BUDGET_MINUTES` にする。見積もりが無い・壊れているときは Issue の本文と判明している範囲から決め、推測した値を実績と書かない。

   ```bash
   uv run --project "$PARENT/tools/devenv" --locked python \
     "$PARENT/.agents/scripts/issue_budget.py" start \
     --ledger "$LEDGER" --budget-minutes "$BUDGET_MINUTES"
   ```

   この値は 4 章の 5（Plan）の実行予算にもそのまま使い、同じ run で `start` し直さない（計測をリセットしない）。`start` に失敗しても run 本体をその理由だけで止めず、終了時は実行記録 failed（ledger なし）と理由を報告する。時間を 0 と偽らない。
- **停止と再開:** 停止する run では、停止の報告の前に、5 章の「実行記録の投稿」の 1 の手順で ledger を閉じ（`show` で `state: ended` を確かめる）、同節に従って投稿する（未マージなら `stopped`、マージ済みなら後続処理の失敗を `stops` に残した `merged`。作成済みの PR URL は `pr` に残す）。end の後に ledger へ追記しない。利用者の再開とは、最新の信頼できる issue-to-pr の実行記録が `stopped` であること（`resume_check.py check` の `resume`）をいう。再開の入口は、スラッシュコマンド（Pi は明示入口）での起動し直しか、1 章の「会話の中の自然文による再開」の条件を満たす回答である。会話の中の回答から始める場合も新しい run となり、新しい `RECORD_SESSION` と `LEDGER` を作る。資源の扱い（`inherit`・`new`・`stop`）は 2 章の 4 と 3 章に従い、資源で `stop` になった再開も再開として `resumes` を数える。再開で `previous_target` があれば前 run の `TARGET_STATE` をそのまま `target` に再利用する（`inspect` をやり直さない）。`previous_target` が無ければ `inspect` で新しい binding を作る。ただし、2 章 4 の worktree 作成直前と編集・push・PR 作成前の最新 Issue 状態と競合の確認、および 2 章 5 の所有権の再確認（`planning-parallel-issues` を含む）は再開でも行い、前 run の worktree・claim があることを理由に省略しない。予算と `resumes` は「再開の予算と `resumes`」に従う。同じ run の Task 再試行・CI 待ち・工程移動は数えない。各 RunRecord の時間・規模はその run だけの実績で、Issue 全体の合計は記録を集める側で合算する（このスキルでは合算しない）。
- **文書の記録（`DOCUMENTS`）:** 次の run が前回の Spec・Plan をたどれるように、この run が使う Spec・Plan を書く。書く時点は、4 章の 1 で Spec を保存した後（設計レビュー・Spec レビュー・builder check の前。`plan` は `null`）、4 章の 5 で Plan を保存した後、再開の run（「連鎖で引き継いだ再開」「連鎖が空の再開」）で使う Spec・Plan が決まった時点、Spec・Plan を作り直した時点、隔離で作業 worktree が変わった時点（「採用した SHA との照合と隔離」。`worktree` を新しい worktree にする。`branch_created` は branch を作ったときの記録で隔離では変わらないので、そのまま書く）である。毎回ファイル全体を書き直し、前の run のセッションには書かない。Spec が決まる前は書かない（`spec` は必ずある）。

   ```json
   {"repository": "<owner/repo>", "issue": <N>, "worktree": "<feature worktree の絶対パス>", "branch": "<branch>", "branch_created": {"commit": "<SHA>", "at": <unix 秒>} | null, "spec": "<Spec の絶対パス>", "plan": "<Plan の絶対パス>" | null}
   ```

   `branch_created` は、同じ名前で作り直した branch と見分けるための識別情報である。`git -C <feature worktree> reflog show --date=unix --format='%H %gd' "refs/heads/<branch>"` の最後の行（branch を作ったときの記録）の commit と、`@{...}` の中の時刻を書く。reflog を読めなければ `null` にする。
- **受け取った回答の記録（`ANSWERS`）:** Spec・Plan が決まる前に止まる run（「連鎖で引き継いだ再開」で `rerequestable` の記録の依頼し直しを確かめるために止まる run、作り直しの前の照合で利用者に問いを尋ねて止まる run など）は、停止の報告の前に `ANSWERS` を書く。受け取った回答が 0 件でも書く。`answers` には、この run の依頼の文で受け取った利用者の回答と、前回の run のセッションの `answers.json` の回答を原文のまま入れる（Issue のコメントの回答は Issue に残るので入れない）。`confirm_record` は確かめの対象の実行記録の URL で、前回の run のセッションの `answers.json` の `confirm_record` が `null` でなければその値をそのまま引き継ぎ、それ以外（`answers.json` が無い、`confirm_record` が `null`）はこの run の `resume_check` の `record.url`（前回の run の実行記録。再開でなければ `null`）にする。`null` は確かめの対象を示さないので引き継がない（再開でない run や、1 章の「会話の中の自然文による再開」の「記録」に従う書き直しで使う）。確かめのために止まる run は新しい実行記録を投稿するので、引き継がないと、利用者が答えた問いの対象と次の run の `record.url` がずれる。文書が決まり、回答を決定記録に利用者の判断として書いた後は使わない。

   ```json
   {"repository": "<owner/repo>", "issue": <N>, "confirm_record": "<確かめの対象の実行記録の URL>" | null, "answers": [{"text": "<回答の原文>", "source": "<この run の依頼の文、または前回の run の answers.json の絶対パス>", "received_on": "<日付>"}], "inherited_options": {"original_arguments": "<最初の起動の引数の原文>", "grounds": "<確かめた根拠>"}}
   ```

   `inherited_options` は省略できる。オプションを引き継いだ run での `ANSWERS` の書き込みと書き直しは、1 章の「会話の中の自然文による再開」の「記録」に従う。次の run がオプションを決めるために `inherited_options` は読まない。
- **前回の run のセッション:** 再開の run（連鎖の有無を問わない）で「前回の run のセッション」というときは、`resume_check` の `record.url` と、`$PARENT/tmp/agents/issue-<N>-run-record.*/record/*/result.json` の `url` を比べ、`status` が `posted`・`already_posted` で `url` が一致するセッション（ちょうど 1 つ）を指す。見つからない・2 つ以上あるときは、前回の run のセッションは無いものとし、その `documents.json`・`answers.json` を使わない。

1. **`superpowers:brainstorming` 必須。** 一般 Issue で `inherit` を引き継いだ run では、1〜5 の代わりに、`selected.chain` が空でなければ下の「連鎖で引き継いだ再開」、空なら「連鎖が空の再開」に従う（それらの節で Spec を作り直すときは、この 1 の brainstorming と保存だけを行い、この分岐には戻らない）。意図・受け入れ条件・編集禁止を整理し、推奨案を選ぶ。Spec は規模にかかわらず、親 main worktree の `docs_draft/superpowers/` に `<日付>-issue-<N>-<要約>-design.md` の名前で Markdown で保存する。`docs/superpowers/` に置かず、commit しない。保存したら、設計レビュー・Spec レビュー・builder check の前に `DOCUMENTS` を書く（「実行記録の準備」）。
2. Spec に **決定記録** を設け、各項目に「選択した案 / 検討した別案 / 選択理由 / 委任指示または停止条件」を残す。依頼にある質問・承認要求と通常の設計確認を区別する。`--merge` の有無と、渡すループ用オプション（`check-options` の `options`）、Plan の実装の担当（`implement_task.py check` の `assignment`。`--implement` で変えたか）、Spec レビューの有効／無効（無効なら「無効（`--spec-review` なし）」、有効なら指定した `--spec-review` の値と `review_spec.py check` の `assignment`）、設計レビューの有効／無効（無効なら「無効（`--design-review` なし）」、有効なら指定した `--design-review` の値と `review_design.py check` の `assignment`）、Plan レビューの有効／無効（有効なら指定した `--plan-review` の値と `review_plan.py check` の `assignment`。無効または引き継いだ記録の続きは 1 章の `--plan-review` の記録の書き方に従う）も書く。既定値（Hold の `skip`、雛形の implement の担当など）は既定の適用として書き、利用者の指定と書かない。会話の中の自然文で再開してオプションを引き継いだ run では、1 章の「会話の中の自然文による再開」の「記録」に従い、「オプションの引き継ぎ」に最初の起動の引数の原文、再開の指示の原文、確かめた根拠、引き継いだオプションを書く。作業する worktree の絶対パス・branch・最初の採用した SHA（3 章で控えた HEAD）は、「作業場所」として引き継ぎでない run も書く。隔離で作業 worktree が変わったときは、新しいパスをこの「作業場所」に書き足す（「採用した SHA との照合と隔離」）。引き継いだときは、前回の実行記録の URL、worktree、branch、HEAD SHA、`BASE`、`git status` が空だったこと、remote branch・open PR・claim が無いこと、fast-forward の前後の SHA（連鎖で引き継いだときは、fast-forward をしなかったこと、`selected.chain` の各 TASK_RECORD の絶対パス・Task 名・`revision` → `commit`、連鎖の commit の一覧、連鎖の起点（最初の `revision`）と今の `origin/<BASE>` の SHA）、複数候補なら選んだ候補と落とした候補・理由も書く。
   - `adopt` が `skipped_no_resources`、または欠落・未記録を挟んで古い記録の `base.json` と照合した `match` なら、その `state`、理由（`reasons`）、根拠（`evidence`。欠落・未記録の session、資源を確認した場合はその結果と除外した自分の claim、参照した古い `base.json`）を「base の解決（一般 Issue）」に従って決定記録に書く。
3. **設計レビューは `--design-review` のときだけ行う。** 決定記録まで保存したら、Spec レビュー・builder check・writing-plans の前に、下の「設計のレビュー」の手順で行う。`review_design.py decide` が `continue` を返すまで次に進まない。`stop`（`needs_judgment` が残るときだけ返る）なら止まり、続きは「設計のレビュー」の 6 の決め直しで行う。`--design-review` が無いときは `review_design.py` を起動しない。設計レビューは Spec レビューも builder check も代えない。
4. **Spec レビューは `--spec-review` のときだけ行う。** 設計レビューを行った run では、その反映後の Spec を対象にする。決定記録まで保存したら、writing-plans の前に、`--spec-review` の有無で次のどちらか一方だけを行う。builder check と Spec レビューの両方は行わない。
   - **`--spec-review` のとき:** 下の「Spec のレビュー」の手順で、指定した担当に Spec をレビューさせ、採否を記録して採用分を反映する。Spec の規模、`--merge` の有無、Plan の実装の担当にかかわらず行う。brainstorming の builder check（新しい subagent に設計書を読ませる確認）はこの工程で代え、別に起動しない。`review_spec.py decide` が `next: plan` を返すまで（`stop` で止まった後は、「Spec のレビュー」の 6 で決め直すまで）writing-plans に進まない。
   - **`--spec-review` が無いとき:** `review_spec.py` を起動せず、Spec レビューを writing-plans に進む条件にしない。brainstorming の builder check を、決定記録まで書き終えてから 1 回だけ、brainstorming の手順どおり行い（`builder-check-prompt.md` で新しい subagent に Spec を読ませる。subagent を起動するツールが無いランタイムでは、このセッションが builder として読む）、結果を反映してから writing-plans に進む。brainstorming の手順は文書を書き終えた直後に builder check を起動するので、4 章の 1 の brainstorming の中で決定記録まで書いてから起動し、起動済みならここで改めて起動しない。ただし `--design-review` のある run では、4 章の 1 の brainstorming の中では builder check を起動せず、3 の `decide` が `continue` を返し、7 の後始末を終えた後に、反映後の Spec に対してここで 1 回だけ起動する。builder の問いは、brainstorming の 3 つの分類を委任の範囲に合わせて次のように扱う。決定記録・PR 本文には「builder check（brainstorming）」として書き、Spec レビューの結果と書かない。初回の builder check の結果は決定記録に残す。Plan の採用で再確認するときは「Plan のレビュー」の 7 で結果を記録する。
     - 回答済み（会話・Issue・リポジトリで答えが出ている）: Spec に書く
     - minor（作るものを変えずに決められる）: このセッションが決め、決定記録に自分の判断として書く
     - 利用者の判断（答えで作るものが変わる）: 利用者に留保された判断（1 章）・安全境界に当たるときだけ止まり、停止時の報告で尋ねる。答えで作るものが変わるだけなら、Issue の目的・明示の制約・既存の根拠で推奨案を選んで決め、決定記録に理由とともに書く（1 章の委任の範囲）
5. **`superpowers:writing-plans` 必須。** 同じ保存先に `<日付>-issue-<N>-<要約>-plan.md` の名前で Plan を作り、実在する Spec パス、Task、担当ファイル、検証入口、実行方式・理由、contingency を記録する。AGENTS.md の SDD 実行運用に従う。`--merge` のときは、実行予算にループの段階を含める（目安はサイクルの上限 ×（レビュー最大 45 分＋計画・修正））。`--plan-review` のときは、実行予算に Plan レビューの枠も含める（「Plan のレビュー」の 11）。Plan を保存したら、`plan` を足して `DOCUMENTS` を書き直す。
6. 実行方式は次で決める。ランタイムのツール仕様を確認し、存在しない一覧操作や同期フラグを渡さない。リポジトリが要求する起動条件を満たせなければ inline を選ぶ。

   | 条件 | 選ぶ方式 |
   |---|---|
   | `implement_task.py check` の `self` が false | `superpowers:subagent-driven-development` の形で、各 Task の実装を runner の担当に依頼する（下の「Task の実装を runner の担当に依頼する」） |
   | `self` が true で、Task が独立し、文脈を子に渡しきれ、同期委譲を使える | `superpowers:subagent-driven-development` |
   | `self` が true で、同じファイルの逐次変更、1–2 Task、委譲不可 | `superpowers:executing-plans` |

   Pi の `/sp-implement` は直列実行、`/sp-implement-parallel` は依存を満たした独立 Task を別 worktree で並列実行する入口。SDD なら常に parallel という対応ではない。同じファイルを同時に書かせない。run 中は選んだスキルで続け、コマンド再入力待ちにしない。

   選んだ実行方式と理由は Plan に記録する。ただし「Plan のレビュー」の 13 の「レビューの途中」に当たるときは、Plan を変えずに同節の書き先に記録する。引き継いだ Plan レビューの記録があれば、指定が無くても同節の 13 に従う（再開の項目 2 で扱った記録の続きはここで繰り返さない）。引き継いだ記録が無く `--plan-review` があるときは同節の 1 から行う。実装に進んだ Plan を除き、依頼または記録の続きを行ったときは、実装の作業領域を作る直前に同節の 9 の照合を行い、`proceed` が真になってから 7 に進む。
7. 選んだスキルの実装・TDD・レビューに従う。実装の作業領域（実装セッション・台帳・`plan.json`）は下の「実装の作業領域」に従う。スキルを作る場合は `superpowers:writing-skills` の無し/ありの振る舞い比較を行う。固定文言の検査テストで代用しない。検証の失敗は `systematic-debugging` で調べ、`.agents/recoverable-failures.md` の (e) で直して実行し直す。その上限の後も解消できなければ停止する。ただし @AGENTS.md を読み直し不必要なテストは書かない。テストを書くときは本当に必要かよく考えて。迷ったらテストを書かない。
8. **`--merge` のときは、実装スキルの最終の全体レビュー（全 Task の後のブランチ全体のレビュー）を行わず、ループの 1 サイクル目で代える。**Task ごとのレビューは残す。最終レビューに回すはずだった minor の指摘（実装セッションの台帳（`<IMPLEMENT_SESSION>/progress.md`）の `deferred`）は、PR 本文に一覧で書く。`--merge` が無ければ、最終の全体レビューを省かない。

### 連鎖で引き継いだ再開

一般 Issue で、3 章の手順で `inherit` を引き継ぎ、`selected.chain` が空でない run に適用する。連鎖が空の引き継ぎは、次の節「連鎖が空の再開」に従う。ボードの子には適用しない。

この節の照合は、次の決まりで行う。項目 1〜4 はこの決まりを参照し、別の言い方で定め直さない。

- **パスの比べ方:** ファイル・ディレクトリが同じかを比べるとき（`plan.json` の `worktree`・`spec`・`plan`、Plan が名指す Spec、台帳の `plan-path`・`Spec:` 行・`RUN_DIR`、`task_record`、レビューの記録の `request` の下の `repository`、Spec・Plan の本文の worktree、利用者の確認の記録）は、文字列のまま比べず、`realpath` で解決した絶対パスどうしで比べる。絶対パスは、存在の有無に関わらず `realpath`（存在しない末尾も解決する形）でそのまま解決する（`implement_task.py cleanup` で消えた `RUN_DIR` も、消える前と同じ絶対パスで比べる）。相対パスは、それを書いたファイルのディレクトリ、`$PARENT/docs_draft/superpowers/`、`$PARENT` の 3 つを基準にそれぞれ解決し、存在するファイルの実体を集める。実体が 1 つならそのファイル、1 つも無ければ「名指したファイルが存在しない」、2 つ以上なら「解決できない」とする（存在を数えるのは、この相対パスの解決だけである）。どちらも、参照の行そのものが無い「名指すものが無い」とは別に扱う。照合の相手が「解決できない」ときは、照合できないので、その記録を根拠に使わない（下の「記録の食い違い」）。存在しないファイルを名指すパスは、1 つの絶対パスにして比べる。絶対パスは `realpath` の結果を、相対パスはそれを書いたファイルのディレクトリを基準に解決した絶対パス（存在しなくてもよい）を使い、ほかの 2 つの基準は使わない。ファイルが無いとどの基準の意味で書いたかを確かめられず、別のディレクトリの記録が同じ相対名で別のファイルを名指していても、残りの基準では同じパスになるためである。消えた Spec を名指す置き換えの記録と `**Spec:**` の行も、これで比べる
- **置き換えの記録:** 項目 4 で Spec か Plan を作り直したとき（1 の 1・1 の 2 の補いで、前回の run が作り直した Spec を使い、その Spec の置き換えの記録がまだどこにも無いときを含む）は、その run で使う Plan の末尾の「再開の記録」の節に、作り直した文書ごとに `置き換え: <前のパス、または「なし」> → <新しいパス>` の行を書く。書き先と時点は、Spec だけを作り直したときは引き継いだ Plan に、新しい Spec を保存した時点（レビューの前）で書く。Plan を作り直したときは新しい Plan に、その Plan を作った時点で書く（Spec も作り直したときは、Spec の行も新しい Plan に書く）。どちらのパスも、パスの比べ方で解決した絶対パスで書く（前のファイルはもう存在しなくてもよい）
  - **前のパス:** 作り直す直前にその文書を名指していたパスに、下の当てはめを済ませたもの。Spec なら、使う Plan が名指す Spec と、照合した記録（`plan.json` の `spec`、台帳の `Spec:` 行、「連鎖が空の再開」の `documents.json` の `spec`）が名指す Spec である。Plan なら、照合した記録（`plan.json` の `plan`、台帳の `plan-path`、`documents.json` の `plan`）が名指す Plan である。1 の 3、または「連鎖が空の再開」の 1 の 2 で、利用者の確認の記録によって使った組なら、その記録が名指す Spec・Plan も前のパスの出どころに入れる。名指していたパスが 2 つ以上あれば（記録どうしが食い違って作り直したときなど）、パスごとに 1 行ずつ書く。名前で見つけただけで使わなかった候補（1 の 3）は、記録が名指したものではないので書かない。名指すものが無ければ「なし」と書く
  - **当てはめ:** この節のパスの照合のすべて（項目 1 の照合、1 の 3 の組の決め方と利用者の確認の記録、1 の 5 の組の照合、「前回の記録の範囲」を決める `plan.json` の `plan`）の前に、使う Plan と、照合する記録が名指す Plan のうち存在するものに書かれた置き換えの記録を、Spec・Plan を名指す記録（`plan.json` の `spec`・`plan`、台帳の `plan-path`・`Spec:` 行、Plan の冒頭の `**Spec:**` の行）に当てはめる。記録が名指すパスから始め、前のパスがそれと同じ行があればその新しいパスに進み、進んだ先でも同じことを繰り返して、当てはまる行が無くなったパスを、その記録が名指すものとして読む（`A → B` と `B → C` があれば、A を名指す記録も B を名指す記録も C を名指すものとして読む）。置き換えの記録に無い食い違いは、食い違いのまま扱う
  - **1 つに決まらないとき:** 前のパスには当てはめを済ませたパスを書くので、同じ前のパスの行はふつう 1 つしかない。前のパスに Plan の `**Spec:**` の行をそのまま書いていた記録で、1 つの Plan に同じ前のパスの行が 2 つ以上あるときは、同じ Spec の作り直しの履歴として、その Plan で最後に書いた行を使う。それより前の行の新しいパスを名指す記録も、最後の行の新しいパスを名指すものとして読む（`A → B`・`A → C` の順なら、A を名指す記録も B を名指す記録も C を名指す）。ただし、前の行の新しいパスに別の置き換えの行があり、その先が最後の行の新しいパスと違うとき、別の Plan どうしで同じ前のパスの行が別の新しいパスを指すとき、またはたどった先が前に通ったパスに戻るときは、その記録が名指すものを「解決できない」とする（下の「記録の食い違い」）
- **Plan が名指す Spec:** Plan の冒頭の `**Spec:**` の行の Spec に、上の当てはめを済ませたもの。`**Spec:**` の行が無い Plan では、その Plan の、前のパスが「なし」の行（2 つ以上あれば最後に書いた行）の新しいパスから当てはめを始める（作り直した Plan には `**Spec:**` の行を書くので、`**Spec:**` の行が無い Plan の置き換えの記録は Spec のものである）。`**Spec:**` の行も、前のパスが「なし」の行も無ければ、名指す Spec は無い
- **前回の記録の範囲:** 前回の台帳と `no_changes` の TASK_RECORD は、次のセッションディレクトリの中だけを見る。範囲の外の記録は、Task 名が同じでも使わない
  - 連鎖の各リンクの `task_record` の親ディレクトリ（実装セッション）
  - `$PARENT/tmp/agents/issue-<N>-implement.*/` のうち、`plan.json` の `worktree` が `selected.worktree` で、`plan` が使う Plan と同じファイルのもの（`no_changes` の Task だけを終えた run のセッションは連鎖に出ないため）
  - 1 の 2 で連鎖に結び付いた worktree の台帳の、依頼の行に書かれた `RUN_DIR` の親ディレクトリ

  読む台帳は、範囲の各セッションの `progress.md` と、1 の 2 で連鎖に結び付いた worktree の台帳（`.superpowers/sdd/*/progress.md`）である。`no_changes` の TASK_RECORD は、範囲の各セッションの直下の `*.record.json` だけから探す。この変更より前の run で `no_changes` だけを終えた Task のセッションは、連鎖にも（`accept` の済んだ記録だけが連鎖になる）、`plan.json` にも、`RUN_DIR` 付きの台帳にも出ないので、範囲に入らない（既知の穴）。その Task は残りとしてもう一度依頼する（担当が変更の要らないことを確かめ直す）。範囲を名前の一致などで広げない
- **Task 名の対応付け:** 連鎖のリンクと `no_changes` の TASK_RECORD の `task` が `Task <n>` で始まり、その直後が数字でないとき（`Task 1: パーサを足す`・`Task 1 fix 1: …`・`Task 3 修正: …`・`Task 1 review fixes: …`・`Task 1 の修正: …` など）は、Plan の `Task <n>` を候補にし、下の名前の照合を通ったものを対応付ける。番号の境界で照合し、`Task 1` と `Task 12` を混同しない
  - `task` が `Task <n>:` の形（番号の直後がコロン）のときは、Plan のその番号の見出し `Task <n>: <名前>` と名前も照合する。見出しの名前が長い別の作業（今の見出し `Task 2: 設定ファイルを読む`、記録 `Task 2: 設定ファイルを読む処理を削除する`）を、前の作業の記録で済んだことにしないためである。連鎖のリンクは、`task` が見出しと一致するか、見出しの直後に括弧（`（`・`(`）で始まる追記が続くとき（`Task 1: パーサを足す（指摘の修正）`）だけ対応付け、ほかは候補なしとして項目 3（Plan と食い違うとき）で扱う。`no_changes` の TASK_RECORD は、`task` が見出しと一致するときだけ対応付け、ほかは無いものとして扱う（commit を持たず、追記と見出しの一部を区別できないため）。`Task 1 fix 1: …` などのほかの形は見出しの名前を持たないので、番号だけで対応付ける
  - 名前の中に別の番号の `Task <m>` も書かれたもの（`Task 3 fix 1 + Task 4: …`）は、書かれた番号の Task をすべて候補にするが 1 つの Task には決めず、項目 3 で扱う。`Task <n>` で始まらないもの、Plan に `Task <n>` の見出しが無いものは、候補なしで項目 3 で扱う
  - Plan の見出しの番号は、連鎖のリンクから 1 つの Task に対応付いた Task では、そのリンクの `Task <n>` の番号をそのまま使い、振り直さない。1 つのリンクに複数の番号が書かれているときは、項目 3 の照合で決めた Task の番号を使う。ほかに新しく番号を振る Task（作り直した Plan の残りの Task、新しく足す Task、分け方を変えた Task）には、連鎖のリンク、前回の記録の範囲の `no_changes` の TASK_RECORD、前回の記録の範囲の台帳の完了の行（`Task <n>: complete`）が使う番号と重ならない番号を振る。対応付けと台帳の完了の行は番号で読むので、前の作業が使った番号を別の作業に振ると、前の作業の記録で新しい作業を済んだことにしてしまう
- **門が閉じた記録:** 設計レビュー・Spec レビューのそれぞれについて、その種類の記録（`<stem>.design-review/`・`<stem>.spec-review/`）のうち、採否を記録した（`decisions.json` がある）最後の `review-<k>` の実効の採否（決め直しの `redecision.json` があればそれ、無ければ `decisions.json`）の `next` が、Spec レビューなら `plan`・`stop`、設計レビューなら `stop`、または `continue` で `recheck` が偽であるもの。Spec レビューの `rereview` と、設計レビューの `continue` で `recheck` が真のときは、門は閉じていない（helper も、門が閉じた後の新しいレビューを拒否し、2 回目だけを受け付ける）。実効の採否が `stop` の門は、同じレビューのディレクトリで決め直すまで次の工程に進めない（「連鎖が空の再開」の「`stop` で閉じた門」）
- **利用者の確認の記録:** 1 の 3 で、候補の組が前回の run のものかを利用者が答えたら（再開の依頼の文、または Issue のコメント）、その回答が対象にした組の Spec の決定記録と、その組の Plan があれば Plan の「再開の記録」に（組の Spec・Plan のうち存在するものに書き、既存の記録は書き換えずに行を足す。Plan の「再開の記録」の節が無ければ末尾に足す）、`利用者の判断（<日付>）: 前回の run の組の確認 — Spec <パス、または「なし」>、Plan <パス、または「なし」>、worktree <selected.worktree> は前回の run のもの`（そうでないと答えたら `… は前回の run のものではない`）の行を書く
- **記録の食い違い:** この節と次の節「連鎖が空の再開」で、Spec・Plan を名指す記録（`plan.json` の `spec`・`plan`、台帳の `plan-path`・`Spec:` 行、Plan が名指す Spec、`documents.json`、名前で見つけた候補の組）が互いに食い違う、照合の相手を「解決できない」、または前回の run のものと確かめられない（数える利用者の確認の記録が無い）ときは、推測で選ばず、利用者にも尋ねず、その文書（Spec か Plan、または両方）は見つからなかったものとして作り直す（この節は項目 4、「連鎖が空の再開」は項目 3）。作り直せば誤った文書を使わずに進めるので、確かめるために止まる理由にならない。見た記録・候補と使わなかった理由を決定記録に書く。ただし、次の 2 つは文書を作り直すだけでは解消しないので、個別に照合する。
  - 引き継いだ commit の根拠と食い違う記録。連鎖のリンクの実装セッションの `plan.json` の `repository`・`issue` がこの Issue と一致し、`worktree` だけが `selected.worktree` と違うときは、隔離の履歴で補えるか確かめる。履歴の候補は「前回の記録の範囲」とは別に、`selected.chain` の各リンクの実装セッションと、`$PARENT/tmp/agents/issue-<N>-implement.*/` のうち `plan.json` の `repository`・`issue` がこの Issue で `branch` が `selected.branch` のセッションから、`isolation-<n>.json` を集める。候補の `plan.json` の `worktree` の一致は求めない（隔離の履歴を保存した後、`plan.json` を書き換える前に止まった場合を含む）。同じ実体の履歴は 1 件として扱い、候補に入ったこと自体は根拠にしない。
    - 「パスの比べ方」で、履歴の `previous_worktree` → `worktree` が `plan.json` の `worktree` から `selected.worktree` へ一意につながることを確かめる。その経路の各履歴の `branch` が `selected.branch` であり、`adopted` が `selected.chain` の `revision`・`commit` のいずれかと同じか、その祖先であることを Git で確かめられたときだけ、記録のずれとして補う。使った履歴の完全パスを決定記録に書いて続ける。
    - `repository`・`issue` が違う、経路が無いか 2 つ以上ある、経路の `branch` が違う、`adopted` を裏付けられない場合は、取り込み済みの commit の出所を確かめられないので、`plan.json` と連鎖の TASK_RECORD、および照合の結果を報告して止まる（最終停止の条件 3）。
  - 作り直す前の照合で残る停止。この照合は、理由がこの箇条の食い違いでも、項目 1 の 3 の「1 つも残らない」、「連鎖が空の再開」の 1 の 1 の存在しない文書・1 の 2 の「どれも残らなければ」でも、Spec・Plan を作り直すときはすべて行う（この節の項目 4、「連鎖が空の再開」の項目 3 に進む前）。文書を使うかどうかと、前回から残る停止は別々に照合する。作り直す前に、使わない記録・候補が名指す Spec のパスの隣のレビューの記録（`<stem>.design-review/`・`<stem>.spec-review/`）を見る。Spec の本体が存在しなくても、レビューの記録の場所はパスで決まるので、記録が残っていれば見る。ただし、別の Issue の記録と分かったもの（`documents.json`・`plan.json` の `repository`・`issue`、記録の `request` の `issue` がこの Issue と違う）は見ない。結果の無いレビューや停止未確認の記録は「異常停止の後のレビューの復旧」に従う。外部の担当なら `close` を実行し、停止が確認されて `closed` を返したら `cleanup` して照合を続ける。`running`・`unknown` は、まず「異常停止の後のレビューの復旧」の 2・3 の停止確認で解消を試みる（`running` は 1 回だけ待って `close` をやり直し、`unknown` は待ってやり直さない）。解消しない場合に作り直しを続けてよいのは、停止未確認の処理すべて（記録の `owner` であるレビューの helper 自身、runner、全試行）について、今回の実行で有効だった隔離と書き込み範囲を記録から確かめ、どれも新しい Spec・依頼・記録・作業領域に書き込めないと示せる場合だけである。担当の子プロセスの sandbox や作業パスの違い、`writes = false` の設定、ファイル名の違いだけを根拠にしない。今の版の記録は helper 自身の書き込み範囲を示さないため、停止確認で解消できなければ記録を片付けず保全し、完全パスと `close` の出力を報告して止まる（最終停止の条件 3）。この照合では使わない Spec のレビューを新たに依頼しない。実効の採否が `stop` の門があれば、その問い（「連鎖が空の再開」の「`stop` で閉じた門」に書いた実効の結果の本文）を作り直す Spec の決定記録で扱う。利用者に留保された判断（1 章）に当たる問いが、決定記録・この run の依頼の文・前回の run のセッションの `answers.json`・Issue のコメントのどこでも答えられていなければ、作り直さずに止まって尋ねる（最終停止の条件 2。止まる前に `ANSWERS` を書く。新しい名前の Spec のレビューの記録は元の `stop` を見ないので、作り直しで迂回しない）。当たらない問いと、答えのある問いは、作り直す Spec の決定記録に答え（司令塔の判断か利用者の判断か）を書いて反映する。
    - Plan を作り直すときは、使わない記録・候補が名指す Plan の隣の `<Plan の stem>.plan-review/` も見る。Plan の本体が無くても記録が残っていれば見る。別の Issue の記録は見ない。停止未確認の外部の担当は「異常停止の後のレビューの復旧」に従って `review_plan.py close` で停止を確かめてから、「Plan のレビュー」の 12 の `cleanup` を行う。`running`・`unknown` が解消しなければ条件 3 で止まる。
    - 実効の採否が `stop` なら、同じ回の `request.json` と `review.json` を読み、完了した結果の `review_id` と `spec_sha256` が依頼と一致することを確かめる。結果が無い、読めない、依頼と一致しないなど、照合できなければ条件 3 で止まる。照合には `decide` を使わない。照合できれば、上と同じ出どころ（Spec の決定記録・この run の依頼の文・前回の run のセッションの `answers.json`・Issue のコメント）で回答を探す。利用者に留保された判断が未回答なら、作り直さずに `ANSWERS` を書いて止まり、尋ねる（条件 2）。答えがあるか、留保に当たらない指摘は、作り直す Plan に反映し、答え（司令塔の判断か利用者の判断か）と反映先を Spec の決定記録に書く。使わない Plan の `stop` の記録は書き換えない。
    - それ以外の未完了の Plan レビューの記録も書き換えずに残し、続きを行わない。使わない Plan に `skip` や決め直しを記録しない。見た記録と続けなかった理由を決定記録に書く。Plan レビューの記録で止まるときは `stops[].stage` を `plan` にする。

1. **前回の Spec と Plan を見つける。** 文書の名前（`issue-<N>-`）と、worktree に残る SDD の作業領域は、探す手がかりにとどめる。使うかどうかは `selected.chain` に結び付く根拠で決め、次の順に使う。
   1. **実装セッションの記録:** `selected.chain` の各リンクの `task_record` の親ディレクトリ（実装セッション）にある `plan.json`（「実装の作業領域」で書く記録）を読む。`repository`・`issue` がこの Issue で、`worktree` が `selected.worktree` と一致するか、「記録の食い違い」の隔離の履歴で補えれば、存在する `spec`・`plan` のファイルを使う。同じセッションの `progress.md` が前回の台帳である。出所の食い違いを補えないときは、同じ箇条のとおり報告して止まる（最終停止の条件 3）。`spec`・`plan` のどちらかのファイルだけが存在する `plan.json` は、存在するほうだけをこの根拠で使い（1 の 4 と同じく、片方だけでも使う）、もう片方は 1 の 2・1 の 3 で探す。両方のファイルが存在しない `plan.json` は結び付かないものとして 1 の 2 に進む。使う Spec と、使う Plan が名指す Spec の照合は 1 の 5 で行う。連鎖が複数の実装セッションにまたがるときは、次のとおりにする。
      - この根拠で使える `plan.json` が複数あるときは、その `spec`・`plan` がすべて一致していれば、一致した `spec`・`plan` を使う（それぞれファイルが存在するほうだけ）。`plan.json` の無いセッション（この変更より前の run）があっても、この段を捨てない。
      - `plan.json` どうしの `spec`・`plan` が食い違うときは、その `spec`・`plan` のどれも使わず、Spec と Plan の両方を見つからなかったものとする。`plan.json` の無いセッションについて 1 の 2 で結び付く台帳が、使う Plan・Spec と別のものを名指すときは、食い違うほうの文書（Spec か Plan）を見つからなかったものとする（どちらもこの節の冒頭の「記録の食い違い」）。
   2. **連鎖に結び付く SDD の台帳（この変更より前の run）:** `<selected.worktree>/.superpowers/sdd/*/progress.md` のうち、依頼の行（`- Task <n> dispatched: RUN_DIR ...`）に書かれた `RUN_DIR` が `selected.chain` のいずれかのリンクの `task_record`（`<RUN_DIR>.record.json`）と一致する台帳を選ぶ。この照合は、1 の 1 で使う Spec・Plan のどちらかが決まった run でも行い、結び付いた台帳の `plan-path`・`Spec:` 行が、使う Plan・Spec と別のものを指すときは、食い違うほうの文書を見つからなかったものとする（「記録の食い違い」）。結び付いた台帳は、項目 2（見つかったとき）の Task の状態で読む台帳に入れる。1 の 1 で使う Plan が決まっていないときは、その作業領域の `plan-path` が指す Plan を使う。使う Spec が決まっていないときは、`plan-path` の指す Plan が名指す Spec（名指すものが無ければ台帳の `Spec:` 行）を使う。Plan が名指す Spec と台帳の `Spec:` 行が両方あって食い違うときは、推測で選ばず、Spec は見つからなかったものとする（「記録の食い違い」）。`plan-path` が無いか、その指す Plan が存在しないときは、使う Spec が決まっていなければ台帳の `Spec:` 行の Spec（そのファイルが存在すれば）を使い、Plan はこの根拠では見つからなかったものとして 1 の 3 に進む。worktree に残っているだけで、連鎖の `RUN_DIR` と一致しない台帳は使わない。依頼の行（`RUN_DIR`）を持たない台帳も、連鎖に結び付けられないので使わず、1 の 3 に進む（この変更より前は、台帳に `RUN_DIR` を書く規則が無かった）。一致する台帳が 2 つ以上で Plan が食い違うときは、Plan は見つからなかったものとする（「記録の食い違い」）。
      - **1 の 1・1 の 2 の補い（前回の run の文書の記録）:** 1 の 1・1 の 2 で使う Plan が決まらないとき（名指す Plan が存在しない、記録どうしが食い違う、名指す記録が無い）だけ、1 の 3 の名前の候補より先に、前回の run のセッション（「実行記録の準備」の「前回の run のセッション」）の `documents.json` を見る。Plan を作り直した run が Task を取り込む前に止まると、新しい文書と置き換えの記録は連鎖の記録から見えないためである。`repository`・`issue` がこの Issue で、`worktree`・`branch` が `selected.worktree`・`selected.branch` と一致し、`branch_created` が今の `selected.branch` の reflog の最後の行（commit と時刻）と一致するときだけ使う。
        - `plan` の Plan が存在し、その Plan の置き換えの記録を当てはめると、1 の 1・1 の 2 で照合した記録（`plan.json` の `plan`、台帳の `plan-path`）が名指す Plan がすべてその Plan に着くときは、その Plan を使う。Spec は 1 の 3（使う Plan が決まっていて Spec だけを探すとき）と 1 の 5 で決める
        - `plan` が `null` で、1 の 1・1 の 2 で使う Spec も決まっていない（照合した記録が名指す Spec が存在しない、記録どうしが食い違う、名指す記録が無い）ときは、`spec` の Spec が存在すればそれを使う（両方を作り直す run が Plan を作る前に止まった）。Plan は見つからなかったものとして項目 4 で作る。新しい Plan には、この Spec の置き換えの記録も書く（項目 4 の 3）
        - どちらにも当たらなければ、この補いは何も返さない

        補いで使うと決めた文書は、1 の 1・1 の 2 で照合した記録が別の文書を名指していても、その食い違いでは見つからなかったものにしない（その記録が名指す文書を使えないので補いに来たため）。その記録は、項目 4 で Plan を作るときの置き換えの記録の前のパスになる。
   3. **文書の名前とレビューの記録:** 1 の 1・1 の 2 で見つからないときは、`$PARENT/docs_draft/superpowers/` の下（`specs/`・`plans/` などの下を含む）で、名前に `issue-<N>-` を含む Spec・Plan を候補にする（番号の境界で照合し、`issue-58-` と `issue-580-` を混同しない）。候補は、Plan と、その Plan が名指す Spec の組（Plan の無い Spec は、Spec だけの組）で扱い、次の 2 つで絞り込む。どちらも絞り込みで、通っただけでは前回の run の文書とみなさない（Plan の見出しは run ごとに一意ではなく、連鎖のリンクにも Plan の識別子が無い）。
      - **worktree での絞り込み:** 組の Spec か Plan が、次のどれかで `selected.worktree` に結び付く組だけを残す。
        - Spec の隣の `<stem>.design-review/`・`<stem>.spec-review/` の `review-*/request.json` で、`request` の下の `repository`（記録の最上位のキーではない）が `selected.worktree` で、`request` の下の `revision` が `selected.head` の祖先（`git -C <selected.worktree> merge-base --is-ancestor <revision> <selected.head>`）
        - Spec か Plan に `selected.worktree` の絶対パスか `selected.branch` が書かれている
      - **連鎖との見出しの照合:** 組に Plan があるときに行う。連鎖のリンクのうち、この節の冒頭の「Task 名の対応付け」で 1 つの番号を取り出せるもののすべてについて、Plan にその番号の見出し `Task <n>: <名前>` があり、そのうち `task` が `Task <n>:` の形のものは、この節の冒頭の「Task 名の対応付け」の連鎖のリンクの名前の照合で、その見出しに対応付く組だけを残す。`Task 1 fix 1: …` などの形は見出しの名前を持たないので、番号の照合だけに使う。runner への依頼の `task` は Plan の見出しで始める（「Task の実装を runner の担当に依頼する」の 2）ので、見出しの違う別の run の組を外せる。

      この run の依頼の文か Issue のコメントに候補の組についての利用者の回答があれば、その回答を利用者の確認の記録として書く（この節の冒頭の決まり）。利用者の確認の記録は、組の Spec の決定記録と Plan の「再開の記録」から読み、記録が名指す Spec・Plan（置き換えの記録を当てはめた後）と worktree が、組と `selected.worktree` に一致するものだけを数える。前回の run のものではないとした記録がある組を外す。外した後に残った組のうち、前回の run のものと答えた記録がある組があれば、残りの組の数によらずその組を使う（複数の組についてその記録があるときは、推測で選ばず、どの組も使わない。「記録の食い違い」）。その記録がある組が無ければ、外した後に残った組を次のとおりに扱う。
      - **1 つも残らない:** この根拠では見つからなかったものとする。正しい Spec・Plan が残っていても結び付ける根拠が無い（既知の穴）。名前だけで使わず、作り直す前の照合（この節の冒頭の「記録の食い違い」）を行ってから項目 4（見つからないとき）に進む。
      - **1 組以上:** 前回の run のものと答えた記録がある組が無いので、推測で使わず、利用者にも尋ねず、見つからなかったものとする（この節の冒頭の「記録の食い違い」。作り直す前の照合を行ってから項目 4 に進む）。組のパス、絞り込みの根拠、連鎖との直接の参照（`plan.json`・`RUN_DIR` 付きの台帳）が無いことを決定記録に書く。

      使う Plan が 1 の 1・1 の 2（その補いを含む）で決まっていて、ここでは Spec だけを探すときは、名前の候補の絞り込みより先に、その Plan が名指す Spec（この節の冒頭の決まり）を見る。名指す Spec が存在すればそれを使い、利用者に確かめない（その Plan は連鎖に直接結び付いている）。名指したファイルが存在しなければ、名前の候補から別の Spec を選ばず（選んでも 1 の 5 で食い違う）、Spec は見つからなかったものとして項目 4 に進む。Plan が Spec を名指していないときだけ、名前の候補を Spec だけの組として上のとおり絞り込む。この変更の後の run は `plan.json` があるので、1 の 3 の絞り込みと利用者の確認に当たらない。
   4. **Spec と Plan は別々に確かめる:** 片方だけ見つかったときも、見つかったほうは使う（Spec が見つかれば、その決定記録を引き継ぐ）。どの根拠でも結び付かないときは、名前の合う候補を使わずに項目 4（見つからないとき）に進み、見た候補と足りなかった根拠を決定記録に書く。
   5. **組の照合:** 使う Spec と Plan がどちらも見つかったときは、どの根拠で決まったかによらず、Plan が名指す Spec（この節の冒頭の決まり）を、使う Spec とパスの比べ方で比べる。別のファイルなら（名指したファイルが存在しないときを含む）、推測で選ばず、Spec は見つからなかったものとする（「記録の食い違い」。項目 4 で作り直し、Plan の「再開の記録」に Spec の置き換えの記録を書く）。Plan が名指す Spec が無いときだけ、そのことを決定記録に書いて続ける。項目 4 で作り直した側は、この照合の対象にしない（作り直したときは、項目 4 のとおり置き換えの記録を書く）。
2. **見つかったとき:** 使う Spec・Plan が決まったら `DOCUMENTS` を書き（「実行記録の準備」）、次の箇条を上から順に行う。
   - **やり直さない工程:** Spec が見つかれば brainstorming を、Plan が見つかれば writing-plans を行わない。builder check も行わない（前回の Spec の brainstorming の工程である）。
   - **Plan レビューの途中:** 使う Plan が「Plan のレビュー」の 13 の「レビューの途中」に当たるときは、下の「Spec」の「再開（<日付>）」の節と「Plan」の「再開の記録」の節を足さない（足さない内容の書き先は 13）。中断したレビューの照合、採否の記録、設計レビュー・Spec レビューは今の規則のまま行う。「Plan」の箇条の代わりに 13 の「レビューの途中の続き」を行い、9 の `status` の `proceed` が真になってから「SDD の台帳」「Task の状態」に進む。
   - **中断したレビューの照合:** Spec に「再開」の節を足す前に、引き継いだ Spec の隣の記録（`<stem>.design-review/review-<k>/`・`<stem>.spec-review/review-<k>/`）のうち、結果の無いレビューや停止未確認の記録を「異常停止の後のレビューの復旧」の手順で扱い、`self` の `submit` や外部レビューの `close` と `cleanup` までを済ませる。読めない `repair.json` は「Spec のレビュー」の 3 の「読めない `repair.json` の対処」のうち前回までの run の手順で閉じる。前回までの run の記録には `repair`・`retry` を使わない。
     - 既に閉じた記録は `kind: broken_repair` も含め、「閉じた後の依頼」のとおり同じ回の最後のものだけを復旧の対象とし、まだなら `cleanup` を行う。同じ回に後続の記録があれば復旧済みとして、下の「採否の記録」「設計レビュー・Spec レビュー」で通常どおり読み直す。閉じた記録を再レビューの回数に数えず、採否の条件も変えない。
     - 下の「設計レビュー・Spec レビュー」で新しい依頼を出せると判断したときは、依頼する回の最後が復旧対象かを確かめる。対象なら、通常の依頼の代わりに「再開」の節を足した版で「閉じた後の依頼」の手順を使う。
   - **採否の記録（「再開」の節を足す前）:** 引き継いだ Spec の隣の記録に、完了したが採否の無いレビュー（`repair` 済みの Spec レビューを含む）があれば、新しいレビューを依頼せず、その `review_dir` に対して「設計のレビュー」「Spec のレビュー」の採否・反映・`decide` の手順を行う（設計レビューを先に。helper は採否の無い完了したレビューが残ると新しい `review` を拒否する）。実効の採否が `stop` の門（この節の冒頭の「門が閉じた記録」）があれば、「連鎖が空の再開」の「`stop` で閉じた門」のとおり、同じレビューのディレクトリで決め直す。どちらも Spec に「再開」の節を足す前に行う。helper は、採用した指摘（決め直しでは反映した内容の変更）があるのに Spec の SHA-256 がレビューした版（決め直しでは停止の時点の版）のままなら `decide` を拒否して反映の漏れを止める。この検査は補助だが、節を足した後では働かないためである。この `decide` は担当を起動せず、前回までの run のレビューの採否を記録するだけなので、この run にそのオプションが無くても行う（1 章の、`--spec-review`・`--design-review` が無い run はそのレビューを行わないという規則と、4 章の 3 の「`review_design.py` を起動しない」・4 章の 4 の「`review_spec.py` を起動せず」は、新しいレビューの依頼を指す）。Spec レビューの `decide` が `rereview` を返したとき、設計レビューの `decide` が `recheck` の真の `continue` を返したときは、ここでは依頼せず、下の「設計レビュー・Spec レビュー」の 2 回目の箇条に従う。
   - **Spec:** 同じファイルを使う。前回までの決定記録（利用者の判断を含む）は書き換えない。決定記録の末尾に「再開（<日付>）」の節を足し、4 章の 2 の引き継ぎの項目、この run のオプションと担当（`check-options`・`implement_task.py check`・`review_spec.py check`・`review_design.py check` の結果）、使った Plan と Spec のパスと根拠（1 の何番目の根拠か）、上の「やり直さない工程」で決めたやり直さなかった工程、上の「採否の記録」で記録した採否を書く。レビューと Task の状態は、下の箇条で決めた後に同じ節に書き足す。
   - **設計レビュー・Spec レビュー:** 上の「Spec」で「再開」の節を足した Spec の隣のその種類の記録（`<stem>.design-review/review-<k>/`・`<stem>.spec-review/review-<k>/`）の状態で、次の上から順に、最初に当たったものに従う。記録の状態は helper と同じく実効の状態で読む。Spec レビューで読める `repair.json` があり、元の応答・候補・依頼の対応を確認できれば、`review.json` の `state` が `failed` のままでも完了したレビューとし、結果は `candidate.json` の最上位の `findings` を読む。読めても照合が通らない記録は採用せず、理由を報告して止まる。`repair.json is not readable` に当たる記録は完了とも失敗とも読まず、「Spec のレビュー」の 3 の `repair.json is not readable` の行に従う。`repair.json` が無ければ `candidate.json` だけで完了扱いにせず、`review.json` の `state` で読む（設計レビューには `repair` が無い）。以下の「`failed` の記録」は、`review.json` があり、「異常停止の後のレビューの復旧」で定義する停止未確認の記録ではなく、実効の状態が `failed` の記録を指す。前回までの run の記録には `repair`・`retry` を使わない（この run は上の「Spec」で「再開」の節を足してから依頼するので、Spec の SHA-256 が前回までのどの依頼とも変わり、helper は前回までの記録への `repair`・`retry` を拒否し、新しい `review` を受け付ける）。ただし、最後の記録が `rerequestable` の `failed` で、この run の依頼の値（`repository` を除く）が失敗したレビューの依頼と同じときは、Spec の版が変わっても通常の `review` は拒否される（下の `rerequestable` の箇条に従う）。
     - 門が閉じた記録（この節の冒頭の決まり）があれば、行わない。記録の場所と結果を決定記録に写す。実効の採否が `stop` の門は、上の「採否の記録」で決め直してある。決め直しの `next` に従う。
     - 最後の記録が `rerequestable` の `failed`（Spec が変わったことだけが理由の失敗で、まだ依頼し直していない）なら、この run の担当（2 章の 2 の `check` の `assignment`）と失敗したレビューの `request.json` の `assignment` で分ける。同じなら下の手順に進む。違うなら `rerequest` を使わず、下の箇条に従って新しく依頼できるかを確かめる。2 回目の担当の変更は「2 回目のレビューの担当」に従う。
       1. 「Spec のレビュー」の 3 の冒頭の `isolate` の照合を済ませる。隔離で作業 worktree が変わったら「作業場所」も書き足す。この run の `REQUEST_JSON` を「設計のレビュー」「Spec のレビュー」の 2 のとおり今の値で書き、`repository` を除く 4 つの値（`spec_path`・`revision`・`issue`・`context`）を失敗したレビューの `request.json` の `request` と比べる。
       2. **4 つとも同じ:** 利用者の回答（この run の依頼の文・前回の run のセッションの `answers.json`・Issue のコメント）で依頼し直してよいと確かめたら、その `review_dir` に対して「設計のレビュー」「Spec のレビュー」の 3 の `rerequestable` の行の (2) から続ける。回答が無ければ、失敗したレビューの `prompt.txt` に含まれる Spec の本文と今の Spec を比べ、差分の変更を次の 3 つに分ける。
          1. **再開の手順の定型の追記:** この run の「再開」の節と隔離で書き足した「作業場所」、および前回までの再開の run の「再開」の節のうち、手順が求める項目で `documents.json` と実行記録に食い違わないものに限る。定型の追記を本文の変更の根拠にしない。
          2. **前回までの run の判断の反映:** 対応する決定記録の項目があるものに限る。差分で初めて現れた項目を根拠にする変更は、その項目の内容が失敗したレビューの `request.json` の `runner_dir` の親ディレクトリにある控えのメモ、採否の `reflected_in`、前回の run のセッションの `answers.json`、Issue のコメントにある利用者の回答のいずれかと結び付くものに限る。結び付かなければ、その変更は 3 に当たる。
          3. **説明できない変更:** それ以外の変更を指す。既存の決定記録の行の書き換え・削除も含む。

          すべて説明できれば、この run の「再開」の節に失敗したレビューの `review_dir`、変更ごとの分類と根拠、利用者に尋ねずに依頼し直すことを書き、(2) から続ける。この経路では (3) を行わず、照合した版に照合結果だけを追記して `rerequest` で 1 回だけ依頼し直す。(4) の `isolate` で書き足した「作業場所」も定型の追記として扱う。採否・反映・`decide` まで進み、控えた穴は依頼し直したレビューの採否・反映のときに入れる。

          説明できない変更が 1 つでもあれば、その箇所と説明できた変更の要点を示して確かめを求め、`ANSWERS` を書いて止まる（最終停止の条件 2）。
       3. **1 つでも違う:** 利用者の回答で依頼し直してよいと確かめたときだけ、今の `REQUEST_JSON` で通常の `review` から新しく依頼する。前回の値に書き戻して `rerequest` に合わせず、決定記録による照合で確認を省く分岐も使わない。回答が無ければ、違う値と Spec の差分の要点を示して確かめを求め、`ANSWERS` を書いて止まる（最終停止の条件 2）。
     - Spec レビューの最後の採否の `next` が `rereview` なら（上の「採否の記録」の `decide` がそれを返したときを含む）、門は閉じていないので 2 回目を行う。この run の `--spec-review` の有無と 2 回目の担当を「2 回目のレビューの担当」に従って確かめる。2 回目の記録が無いか、`failed` の記録だけなら（`recovery` を問わない。最後の記録が `rerequestable` の `failed` のときは上の `rerequestable` の箇条に従う。前回までの run が `retry` を行った後の失敗や、Spec・HEAD が今と違う依頼の失敗も含む。helper は実効の状態が `failed` の記録をレビューの回数に数えないため、何度失敗して再開しても上限にかからず、新しい依頼は次の連番の `review-<k>` として 2 回目のレビューで受け付けられる）、引き継いだ Spec（上の「Spec」で「再開」の節を足した版）に対して、「Spec のレビュー」の 5 の `rereview` の行のとおり、新しい `RUNNER_DIR` で 3 から依頼し、採否・反映・`decide` まで行う。この run が出したその依頼が形式だけの失敗になったときは、「Spec のレビュー」の 3 の表のとおり `repair`・`retry` を使う（Spec も HEAD も依頼のままなので helper が受け付ける）。依頼できないときは builder check で代えず、「2 回目のレビューの担当」のとおり止まる。
     - 設計レビューの実効の採否が `continue` で `recheck` が真なら（上の「採否の記録」の `decide` がそれを返したときを含む）、門は閉じていないので 2 回目を行う。この run の `--design-review` の有無と 2 回目の担当を「2 回目のレビューの担当」に従って確かめる。行えるときは、引き継いだ Spec（上の「Spec」で「再開」の節を足した版）に対して、新しい `RUNNER_DIR` で「設計のレビュー」の 3 から依頼し、採否・反映・`decide` まで行う。依頼できないときは Spec レビュー・builder check で代えず、「2 回目のレビューの担当」のとおり止まる。
     - 記録が無いか、`failed` の記録だけなら、この run にそのオプションがあるときに、引き継いだ Spec（上の「Spec」で「再開」の節を足した版）に対して、新しい依頼として 4 章の 3・4 の手順で行う（その依頼の `failed` の扱いは「Spec のレビュー」の 3 の表のとおり。前回までの run の `failed` の記録には `repair`・`retry` を使わない）。「閉じた後の依頼」に当たらない通常の新しい依頼には、復旧の上限を適用しない。設計レビューは、Spec レビューの記録が無いときだけ行う（設計レビューは Spec レビューの前の工程で、helper が拒否する）。
     - 行わなかったレビューは、行わなかったことと理由を決定記録と PR 本文に書き、実施済みと書かない。
   - **Plan:** 同じファイルを使う。Plan の末尾に「再開の記録」の節を足し、この run の予算（「実行記録の準備」の「再開の予算と `resumes`」）と、下で決めた Task の状態の表（Task、根拠にした TASK_RECORD・commit・台帳の行、状態）を書く。項目 4 で Spec を作り直したときの Spec の置き換えの記録は、項目 4 の 1 のとおり新しい Spec を保存した時点で書いてあるので、重ねて書かない。Plan の冒頭の `**Spec:**` の行と、取り込み済みの Task の本文は書き換えない。
   - **SDD の台帳:** 前回の台帳（前回の実装セッションの `progress.md`、またはこの変更より前の run の worktree の `.superpowers/sdd/*/progress.md`）は証拠として読む。消さず、上書きせず、書き足さない。依頼の対象は台帳の `complete` だけでは決めず、下の Task の状態で決める。この run は「実装の作業領域」のとおり新しい実装セッションを作り、その `progress.md` の 1 行目に同じ Plan を名指し、下で決めた Task の状態を SDD の書式で書いてから実装を始める（完了の Task は `Task <n>: complete (commits <base7>..<head7>, 前回の run、根拠: <TASK_RECORD か台帳の行>)`。取り込み済みでレビューから続ける Task は、完了の行を書かず、レビューが済んでから書く）。SDD の再開の手順（complete の Task を依頼し直さない）は、この新しい台帳に対して働く。
   - **Task の状態（最初の依頼の前に 1 回だけ決める）:**
     - 読む台帳と `no_changes` の TASK_RECORD は、この節の冒頭の「前回の記録の範囲」のものだけにする。ある Task の完了の行は、読む台帳のどれか 1 つにあればよい。
     - `selected.chain` の各リンクを、この節の冒頭の「Task 名の対応付け」で Plan の Task に対応付ける。1 つの Task に対応付けられないリンクは、項目 3（Plan と食い違うとき）で扱う。
     - 連鎖のリンクがある Task は、取り込み済みとし、実装をもう一度依頼しない。台帳に `Task <n>: complete` があれば完了。無ければ、その Task に対応付いたすべてのリンクを対象に、SDD の Task のレビューから続ける。レビューの差分は、リンクが 1 つのときはその `revision..commit`、2 つ以上のときは `selected.chain` の順で最初のリンクの `revision` から最後のリンクの `commit` までの、Task 全体の差分とする（指摘の修正は「Task の実装を runner の担当に依頼する」の 4 のとおり、取り込んだ後の HEAD を `revision` にした新しい依頼）。
     - 連鎖のリンクが無い Task のうち、Plan に担当ファイルが無い（司令塔が行う確認など、commit を作らない）Task は、台帳に `complete` があれば完了。
     - 連鎖のリンクが無く、担当ファイルがある Task は、その Task に対応付く `no_changes` の TASK_RECORD（前回の記録の範囲のもの）と台帳の `complete` の両方があれば完了。台帳に `complete` が無ければ残り。
     - `summary.verdict` が `incomplete` の `TASK_RECORD` は `preserve` が保存した結果の無い依頼なので、完了の根拠にも `no_changes` の記録にもならない。
     - 連鎖のリンクも `no_changes` の記録も無いのに、前回の台帳に `complete` がある担当ファイルのある Task は、記録が食い違っている（台帳は完了と書くが、取り込んだ commit も変更不要の記録も無い）。前回の記録の範囲の外にだけ同じ名前の Task の `no_changes` の記録があるときも、記録は無いものとして同じに扱う。引き継いだ worktree の HEAD は連鎖で確かめた commit だけなので、その Task の変更は branch に無い。止まらず、記録は無いものとして残りに戻し、もう一度依頼する（変更が要らなければ担当が `no_changes` を返す）。もう一度依頼する回数は、`.agents/recoverable-failures.md` の「上限」の (d) の回数の上限に従い、無制限に依頼し直さない。食い違いと根拠を Plan の「再開の記録」に書く。ただし「Plan レビューの途中」の箇条に従ったときは、Plan を変えずに「Plan のレビュー」の 13 の書き先に記録する。
     - レビューから続ける Task のレビューを済ませてから、Plan の順で、最初の残りの Task から依頼する。残りが無ければ 4 章の 8 と 5 章に進む。
3. **Plan と食い違うとき:** 食い違いとは、連鎖のリンクに、この節の冒頭の「Task 名の対応付け」で 1 つの Task に対応付けられないもの（候補が複数か、候補が無いもの）があるとき、または残りの Task の分け方を変える必要があるとき（前回の停止の理由が Task の分け方にあった など）をいう。
   - 対応が曖昧なリンクは、依頼の前に、そのリンクの `revision..commit` の差分の全体（`git -C <selected.worktree> diff <revision> <commit>`）を、Plan の各 Task の成果物と受け入れ基準と照合して決める。変えたファイルの名前と、名前から得た候補の Task は、候補を絞るためだけに使う。1 つのリンクが複数の Task に当たると決めたときは、各 Task の完了とレビューの範囲も、この照合で Task ごとに確かめる。
   - 照合で Plan のどの Task にも当たらないと決めたリンク（Plan の見出しを別の作業に書き換えた前の run の作業など）は、取り込み済みの commit として branch に残し、どの Task の完了にも数えない。「再開の記録」に、そのリンクと照合の結果を書く。
   - Plan は同じファイルのまま、取り込み済みの Task の本文は変えず、残りの Task だけを直す（見出しの番号は「Task 名の対応付け」のとおりに振り、前回の記録が使う番号を別の作業に振り直さない）。「再開の記録」の節に、変えた Task、理由、取り込み済みの commit との対応を書く。
   - 分け方を変えた Task（分割・統合）は、照合で未達と確かめた差分だけを依頼する。依頼の `prompt` に、既存の commit と、それが済ませた内容を書く。
   - 未達の範囲を差分から切り分けられないときは、止まらず、分け方を変えずに元の Task をもう一度依頼する（この依頼も、`.agents/recoverable-failures.md` の「上限」の (d) の回数の上限に従う）。依頼の `prompt` に、対応の曖昧なリンクの `revision..commit` と照合の結果を書き、担当に未達の範囲を確かめさせる（Task のレビューで、既存の commit との重複・欠落を確かめる）。「再開の記録」に、リンク・Task・照合の結果を書く。
   - 作るもの（Spec の意味）が変わるときも、1 章の委任の範囲で推奨案を選び、Spec の決定記録に変更と理由を書いて進む。利用者に留保された判断（1 章）に当たるときだけ止まって尋ねる（想定された停止）。
4. **見つからないとき:** 次の順に行う。Spec・Plan を作り直したら、そのたびに `DOCUMENTS` を書き直す（「実行記録の準備」）。置き換えの記録は、この節の冒頭の決まりのとおり、この run で使う Plan に書く。
   1. **Spec:** Spec が見つからなければ、4 章の 1 の brainstorming で Spec を作り、4 章の 1 の保存先に新しいファイル名で保存し、4 章の 2 の決定記録を書く。4 章の 1 の冒頭の分岐（`inherit` の引き継ぎをこの節と「連鎖が空の再開」に回す）は、ここでは当てはめない（この節に戻らない）。決定記録に、前回の Spec が見つからなかったこと（見た候補と、足りなかった根拠）、前回の run の判断を引き継げなかったこと、Issue のコメントにある利用者の判断を拾ったことを書く。Plan が見つかっていれば、新しい Spec を保存した時点で（レビューの前に）、その Plan の「再開の記録」に Spec の置き換えの記録を書く（レビューの途中で止まっても、次の再開で新しい Spec にたどれるように）。Spec が見つかっていれば、項目 2 の「中断したレビューの照合」「採否の記録」「Spec」のとおりに扱う。
   2. **設計レビュー・Spec レビュー:** 作り直した Spec には、4 章の 3・4 のとおり設計レビュー・Spec レビュー・builder check を行う（設計レビューのある run では、設計レビューの `decide` が `continue` を返してから、Spec レビューか builder check に進む）。見つかった Spec は、項目 2 の「設計レビュー・Spec レビュー」のとおりに扱う。
   3. **Plan:** 2 を終えてから扱う。Plan の Task は、レビューで直した後の Spec から決める。
      - Plan が見つかっていれば、Spec レビューの `decide` の `next: plan`（または builder check の反映）の後も writing-plans には進まず、項目 2 の「Plan」「SDD の台帳」「Task の状態」から続ける（項目 2 の「やり直さない工程」）。Plan レビューの途中なら、項目 2 の「Plan レビューの途中」の箇条に従う。Spec の置き換えの記録は 1 で書いた。
      - Plan が見つからなければ、新しいファイル名で Plan を作り、冒頭の `**Spec:**` の行で使う Spec を名指し、末尾の「再開の記録」に Plan の置き換えの記録を書く。Spec も作り直したとき、または 1 の 1・1 の 2 の補いで前回の run が作り直した Spec を使い、その Spec の置き換えの記録がまだどこにも無いときは、Spec の置き換えの記録も同じ新しい Plan に書く（前のパスは、照合した記録が名指していた消えた Spec など。この節の冒頭の「置き換えの記録」）。`selected.chain` の Task を取り込み済みの Task（Task 名・`task_record`・commit）として先頭に並べ、依頼しない。見出しの番号は「Task 名の対応付け」のとおり連鎖のリンクの番号をそのまま使い、見出しは、対応付いたリンクの `task` のうち `Task <n>:` の形のものがすべて、その見出しと一致するか、その見出しの直後に括弧の追記を足した形になるように付ける（次の再開でも同じ Task に対応付けるため）。残りの作業は、Issue の作るものから、連鎖の差分（`git -C <selected.worktree> diff <最初の revision> <selected.head>`）で済んだものを除いて決め、「Task 名の対応付け」のとおり前回の記録が使っていない番号を振る。済んだかどうかは項目 3（Plan と食い違うとき）の照合で確かめる。作った Plan で、項目 2 の「SDD の台帳」「Task の状態」から続ける。作り直した Plan のレビューは「Plan のレビュー」の 13 の「作り直した Plan」に従う。

使う Plan の隣の Plan レビューの記録は、「Plan のレビュー」の 13 に従って扱う（レビューの途中なら項目 2 の「Plan レビューの途中」の箇条、実装に進んだ Plan なら続きを行わない）。項目 4 の 3 で作り直した Plan は、13 の「作り直した Plan」に従う。

残りの Task の実装は、4 章の 6 以降の手順（実行方式の選択、「実装の作業領域」、Task ごとの依頼・レビュー）に従う。

### 連鎖が空の再開

一般 Issue で、3 章の手順で `inherit` を引き継ぎ、`selected.chain` が空の run に適用する（前回の run が Task の commit を 1 つも取り込まずに止まった。Plan を書いた後に最初の Task を取り込む前に止まった、Spec レビュー・設計レビューの `stop` で止まった、など）。ボードの子には適用しない。

この節の照合も「連鎖で引き継いだ再開」の冒頭の決まり（パスの比べ方・置き換えの記録・Plan が名指す Spec・Task 名の対応付け・門が閉じた記録・利用者の確認の記録・記録の食い違い）で行い、`documents.json` の `worktree`・`spec`・`plan` もパスの比べ方で比べる。「前回の記録の範囲」は、連鎖が空なので、`$PARENT/tmp/agents/issue-<N>-implement.*/` のうち `plan.json` の `worktree` が `selected.worktree` で、`plan` が使う Plan と同じファイルのセッションだけになる。

1. **前回の Spec と Plan を見つける。** 次の順に使う。
   1. **前回の run の文書の記録:** 「実行記録の準備」の「前回の run のセッション」の `documents.json` を読む。
      - `repository`・`issue` がこの Issue で、`worktree` が `selected.worktree`、`branch` が `selected.branch` で、`branch_created` が今の `selected.branch` の reflog の最後の行（commit と時刻）と一致すれば、`spec`・`plan` を使う。
      - `worktree` か `branch` が食い違うとき（前回の run が別の worktree で作業していた）、または `repository`・`issue` が食い違うとき（別の Issue の記録）は、推測で使わず、`documents.json` を根拠にしない（「記録の食い違い」）。この根拠は何も返さず、1 の 2 に進む。
      - `worktree`・`branch` は一致するが、`branch_created` が `null`・食い違う・今の reflog を読めない、のどれかなら、同じ名前で作り直した branch かもしれないので自動では使わない。`documents.json` の `spec`・`plan` の組を 1 の 2 の候補にする。
      - 名指したファイルが存在しなければ、名前の候補から別のファイルを選ばず、その文書は見つからなかったものとする（Spec を作り直すなら、作り直す前の照合を行ってから項目 3。Plan なら項目 2 の Plan）。
      - `plan` が `null` なら、前回の run は Plan を決めていない。Plan を 1 の 2 の候補から探さず、項目 2 の Plan の「見つからなければ」に従う。
      - 前回の run のセッションが無い、または `documents.json` が無いときは、この根拠は何も返さない。1 の 2 に進む。
   2. **確かめが要る組（`documents.json` の無い run、識別情報を照合できない run）:** 「連鎖で引き継いだ再開」の 1 の 3（文書の名前とレビューの記録）の絞り込みと、利用者の確認で決める。連鎖が空なので、連鎖との見出しの照合は行わない。worktree での絞り込みには、実装セッションの `plan.json` のうち `repository`・`issue` がこの Issue で `worktree` が `selected.worktree` のものの `spec`・`plan` の組と、1 の 1 で `branch_created` を照合できなかった `documents.json` の組（`repository`・`issue`・`worktree`・`branch` が合うもの）も加える（絞り込みを通ったものとする）。
      - **確かめの対象の実行記録:** 前回の run のセッションの `answers.json` の `confirm_record` が `null` でなければその値、それ以外（`answers.json` が無い、`confirm_record` が `null`）は今の `resume_check` の `record.url`（前回の run の実行記録）である。`null` は確かめの対象を示さない（「実行記録の準備」の「受け取った回答の記録（`ANSWERS`）」）。確かめのために止まった run の記録に `null` でない値があれば、再開でも利用者が答えた問いの対象を指す。
      - 利用者の確認の記録は、組の Spec の決定記録と、その組の Plan があれば Plan の「再開の記録」に、既存の行を書き換えずに `利用者の判断（<日付>）: 前回の run の組の確認 — Spec <パス、または「なし」>、Plan <パス、または「なし」> を worktree <selected.worktree> で引き継ぐ（確かめの対象の実行記録 <URL>）`（引き継がないと答えたら `… を引き継がない（確かめの対象の実行記録 <URL>）`）の行を足す。数えるのは、記録の URL が確かめの対象の実行記録と一致するものだけである。URL の無い確認と別の URL の確認は、前の試みの run についての確認かもしれないので数えない。「連鎖で引き継いだ再開」の 1 の 3 の「前回の run のもの」と答えた記録はこの「引き継ぐ」の記録、「前回の run のものではない」と答えた記録は「引き継がない」の記録として読む。
      - 数える確認の記録で「引き継ぐ」と答えた組がちょうど 1 つなら、その組を使う。無い、または 2 つ以上なら、組の数によらず、推測で使わず、利用者にも尋ねず、見つからなかったものとする（「記録の食い違い」。作り直す前の照合を行ってから項目 3 に進む）。候補の組・絞り込みの根拠・確かめの対象の実行記録の URL を決定記録に書く。
      - どれも残らなければ、見つからなかったものとする（作り直す前の照合を行ってから項目 3）。
   3. **Spec と Plan は別々に確かめる:** 「連鎖で引き継いだ再開」の 1 の 4・1 の 5 のとおり（片方だけでも使う。使う Plan が名指す Spec と使う Spec が別のファイルなら、Spec は見つからなかったものとする）。

   決まったら `DOCUMENTS` を書く（`branch_created` は今の `selected.branch` の reflog から取る）。
2. **見つかったとき:** 上から順に行う。
   - **やり直さない工程:** Spec が見つかれば brainstorming を、Plan が見つかれば writing-plans を行わない。
   - **Plan レビューの途中:** 使う Plan が「Plan のレビュー」の 13 の「レビューの途中」に当たるときは、下の「Spec」の「再開（<日付>）」の節と「Plan」の「再開の記録」の節を足さない（足さない内容の書き先は 13）。「中断したレビューの照合」「設計レビュー」「Spec レビューか builder check」「`stop` で閉じた門」は今の規則のまま行う。「Plan」の箇条の代わりに 13 の「レビューの途中の続き」を行い、9 の `status` の `proceed` が真になってから「Task の状態」に進む。
   - **中断したレビューの照合:** Spec に「再開」の節を足す前に、「連鎖で引き継いだ再開」の項目 2 と同じ順序で、結果の無いレビュー、停止未確認の記録、読めない `repair.json` を扱う。外部レビューは `close` と、閉じた記録の `cleanup` までをここで行う。既に閉じた記録は `kind: broken_repair` も含め、同じ回の最後のものだけを復旧の対象とし、まだなら `cleanup` を行う。同じ回に後続の記録があれば復旧済みとして、下の設計レビュー・Spec レビューの判定に進む。前回までの run の記録に `repair`・`retry` は使わない。新しい `review` は、「再開」の節を足し、下の門とこの run のオプションを照合した後に依頼する。依頼する回の最後が復旧対象なら「閉じた後の依頼」に従う。
   - **Spec:** 「連鎖で引き継いだ再開」の項目 2 の Spec のとおり（同じファイルを使い、前回までの決定記録は書き換えず、末尾に「再開（<日付>）」の節を足す）。連鎖の項目の代わりに、連鎖が空であることと、使った Spec・Plan の根拠（前回の run のセッションの `documents.json` の完全パス、または 1 の 2 の絞り込みと利用者の確認の記録）を書く。
   - **設計レビュー:** 「連鎖で引き継いだ再開」の項目 2 の設計レビュー・Spec レビューの規則のとおり。門が `stop` で閉じていれば、下の「`stop` で閉じた門」に従う。
   - **Spec レビューか builder check:** 設計レビューの門が閉じてから（`stop` なら決め直してから）行う。Spec レビューの記録は「連鎖で引き継いだ再開」の項目 2 の規則（実効の状態の読み方、結果の無いレビュー・停止未確認の記録の `close` または `submit`、読めない `repair.json` への対処、採否の無いレビューへの `decide`、`rereview` の 2 回目を含む）のとおりで、門が `stop` で閉じていれば下の「`stop` で閉じた門」に従う。builder check は、この run に `--spec-review` が無く、Spec レビューの記録が無いか `failed` の記録（同じ規則の読み方）だけのときに限り、決定記録に builder check（brainstorming）の結果があるかを見て、無ければ 4 章の 4 のとおり 1 回行う。採否の無いレビューがあるとき、門が `rereview` のまま開いているとき（採否の無いレビューへの `decide` が `rereview` を返したときを含む）、「中断したレビューの照合」で扱う記録が未解決のときは、builder check で代えず、同じ規則に従う（`--spec-review` が無ければ、`rereview` の 2 回目を行えずに止まる）。
   - **`stop` で閉じた門:** 実効の採否（「門が閉じた記録」）が `stop` のままの門は、同じレビューのディレクトリに決め直し（`redecision.json`）を記録するまで次の工程に進めない（決め直していない設計レビューの門では、Spec レビューの `review` を helper が拒否する）。そのレビューは依頼し直さない（helper も拒否する）。問いへの回答を、Spec の決定記録（その種類のレビューの節の利用者の判断）、この run の依頼の文、前回の run のセッションの `answers.json`、Issue のコメントの順に探す。
     - 回答があれば、その回答がこの Spec のその門の問いに答えていることを確かめる。問いの本文は、その門のレビューの記録の実効の結果にある。設計レビューは `review.json` の `result` の `concerns`・`questions_for_user`、Spec レビューは `review.json` の `result` の `findings` で、`repair` で形式を補正した Spec レビューは `review.json` が `failed` のまま残るので、`candidate.json` の最上位の `findings` である（「Spec のレビュー」の 4）。`decisions.json` の `reasons` はどの指摘・問いで止まったかの要約である。確かめたら、設計レビューは「設計のレビュー」の 6、Spec レビューは「Spec のレビュー」の 6 の「利用者が回答した」に従い、回答を Spec に反映し（決定記録に無ければ、その種類のレビューの節に利用者の判断の行を足す。既存の行は書き換えない）、同じレビューのディレクトリで決め直してから先へ進む。回答が決定記録にあっても、決め直しが無ければ決め直しを済ませてから進む。`answers.json` の回答は、決定記録に回答の原文と、受け取った run を書く。
     - 回答が無くても、止まった項目が「設計のレビュー」「Spec のレビュー」の 4 の `needs_judgment` の範囲に当たらなければ、それぞれの 6 の「回答が無くても」のとおり、司令塔の判断で Spec を直して決め直し、先へ進む。
     - 当たる（人にしか決められないものが残る）ときだけ、門を越えずに止まり、前回と同じ問い（`reasons` が指す、上の実効の結果の指摘・問いの本文）を利用者に尋ねる（最終停止の条件 2）。
   - **Plan:** 見つかれば、「連鎖で引き継いだ再開」の項目 2 の Plan のとおり（同じファイルを使い、末尾に「再開の記録」の節を足す）。見つからなければ、作り直す前の照合を済ませ、レビューの工程の後に 4 章の 5 のとおり writing-plans で Plan を作る。Task の番号は、「連鎖で引き継いだ再開」の冒頭の「Task 名の対応付け」のとおり、前回の記録が使う番号と重ならないように振る。前回の `documents.json` が名指した Plan が存在しなかったときは、その「再開の記録」に置き換えの記録を書く。
   - **Task の状態（最初の依頼の前に 1 回だけ決める）:** 「連鎖で引き継いだ再開」の項目 2 の Task の状態の規則を、連鎖のリンクが無いものとして使う。ただし、`no_changes` の TASK_RECORD の `revision` が今の HEAD（3 章の fast-forward の後）と違う Task は、完了にせず残りに戻し、もう一度依頼して担当に確かめさせる（その revision での判定で、今の HEAD の裏付けにならない）。`failed` で止まった Task は、残りとしてもう一度依頼する。実装セッションは「実装の作業領域」のとおり新しく作る。
3. **見つからないとき:** 文書を作り直す前に、「連鎖で引き継いだ再開」の「記録の食い違い」の作り直し前の照合を済ませる。Spec が見つからなければ、「連鎖で引き継いだ再開」の項目 4 の Spec のとおりにして（4 章の 1 の brainstorming と保存だけを行い、この節に戻らない。見た候補と足りなかった根拠を決定記録に書く）、4 章の 2〜5 を通常どおり行う。Plan だけが見つかって Spec が見つからないときも、同じ項目 4 のとおり（Plan の「再開の記録」に Spec の置き換えの記録を書く）。

使う Plan の隣の Plan レビューの記録は、「Plan のレビュー」の 13 に従って扱う（レビューの途中なら項目 2 の「Plan レビューの途中」の箇条、実装に進んだ Plan なら続きを行わない）。項目 3 で作り直した Plan は、4 章の 6 から「Plan のレビュー」の 1 で扱う。

残りの Task の実装は、4 章の 6 以降の手順に従う。

### 採用した SHA との照合と隔離（`implement_task.py isolate`）

この run が PR の内容として採用した commit（採用した SHA）を基準に依頼・検証・push を行う。今の HEAD を、採用した SHA と比べずに基準にしない。feature worktree が採用した SHA からずれていたら（外部の未 commit の変更・外部の commit・branch の切り替え。`implement_task.py accept` では Task が新しく追跡するパスと重なる ignore されたファイルもずれに数える）、その worktree の作業ツリー・index・ignore されたファイルには触れずに残し、採用した SHA から作る新しい worktree で続ける。この照合と隔離を `implement_task.py isolate` が行う。外部の変更は何も失わず、PR には採用した commit だけが入る。

**採用した SHA の決め方:**

- 実装セッションを作る前: 3 章で控えた最初の採用した SHA。
- PR の作成前（runner に依頼する run）: `isolate --implement-session` が `plan.json` の `base` から、同じセッションの accepted の TASK_RECORD を `revision` → `commit` の順にたどって計算する。司令塔の記憶や古い SHA を渡さない（この run が取り込んだ commit を、外部の commit として branch から外す誤りを防ぐ）。
- PR の作成後: 取り込み前の照合（修正の取り込み・base の競合の取り込み）では、この run が最後に push した SHA（`PUSHED_SHA`。5 章）。PR の HEAD（`gh pr view --json headRefOid`）を採用した SHA として使う前に、`PUSHED_SHA` と一致することを確かめる。一致しなければ、ほかのセッションが PR の branch に push した（外部の commit が PR に入った）ので、その SHA を採用せずに止まる（force push は禁止で、PR から外部の commit を外せないため。安全境界）。修正・merge commit を作った後（自己レビュー・fix-check の依頼の前、push の前）は、この run が作った最後の commit（検証した SHA）を採用した SHA にする（下の `--repository` の形）。
- 最初から `self` の実装: 司令塔が自分で作った最後の commit を明示する。runner から引き取った Task の commit は `record-self` で連鎖に残すので、PR の作成前は `--implement-session` の形を使い続ける。

**形は 2 つ。**`--git-root` には対象の checkout（`TARGET_ROOT`。作業 worktree が無くなっていても git を実行できる同じリポジトリの checkout）を渡す。

```bash
uv run --project "$PARENT/tools/devenv" --locked python "$SKILL_DIR/scripts/implement_task.py" isolate \
  --implement-session "$IMPLEMENT_SESSION" --git-root "$TARGET_ROOT"
```

```bash
uv run --project "$PARENT/tools/devenv" --locked python "$SKILL_DIR/scripts/implement_task.py" isolate \
  --repository <作業 worktree> --adopted <採用した SHA> --branch <branch> --git-root "$TARGET_ROOT"
```

- `--implement-session` の形は、`plan.json` の `worktree`・`branch`・`base` と accepted の TASK_RECORD から採用した SHA を計算する（branch を plan.json から読むので、渡し間違いが起きない）。`plan.json` に `base` が無い・同じ `revision` の accepted の記録が 2 つあるなど、計算に使う記録が壊れている・食い違うときは、何も動かさずに失敗する。
- `--repository` の形は、Spec・設計レビューの依頼の前、実装セッションを作る前、PR の作成後、`self` の実装で使う。`--branch` には Spec の決定記録の「作業場所」の branch（PR の作成後は PR の head branch）を渡す。PR の作成後、`--adopted` に PR の HEAD（`PUSHED_SHA` と一致することを確かめた値）を渡すのは取り込み前の照合（修正の取り込み・base の競合の取り込み）だけである。修正・merge commit を作った後（自己レビュー・fix-check の依頼の前、push の前）は、この run が作った最後の commit（検証した SHA）を渡す。PR の HEAD を渡すと、この run の修正 commit を外部の commit として branch から外してしまう。ループの依頼の作成（`run_roles.py` の role-run・`dispatch.py` の fix-check。どちらも起動の前に `repository` の HEAD を確かめる）・修正の取り込み・base の競合の取り込み・push の前に同じ照合を行う（[execution.md](../review-fix-planning/references/execution.md)・[base-conflict.md](../pr-review-fix-loop/references/base-conflict.md)）。
- 終了コード: 0 = ずれが無い・隔離できた、1 = 隔離に失敗（stdout の JSON に `"status": "failed"` と `stage`・作った ref と新しい worktree）、2 = 入力の誤り。stdout は 1 つの JSON で、`worktree`（以降の作業 worktree）・`adopted`・`isolated` を持つ。ずれが無ければ `worktree` は今の作業 worktree のまま。
- 隔離すると、外部の未 commit の変更は元の worktree にそのまま残り、外部の commit は `refs/agent-external/<uuid>/branch`・`refs/agent-external/<uuid>/head` に残る（作成専用で push しない）。元の worktree は `agent-external:` の理由でロックされ、再開の判定（`resume_check.py`）は資源・候補から外す。新しい worktree は元の worktree と同じ親ディレクトリの `<元の名前>-<k>`。結果の JSON には、残した worktree（`previous_worktree`）・未 commit の変更のパス（`dirty_paths`）・外部の commit（`external_commits`）・Task の変更したパスとの重なり（`overlapping_paths`。Task が新しく追跡するパスと重なる ignore されたパスを含む）・作った ref（`refs`）が入る。ファイルの内容・diff は出さない。`dirty_paths`・`overlapping_paths`・`external_commits` の `paths` に入るファイル名と、元の branch（`previous_branch`）は、UTF-8 として読めないバイトを `\xff` のように表した表示用の文字列で記録する。UTF-8 の名前はそのまま記録し、表示用の値は照合に使わない。成功時の `worktree`・`previous_worktree`・`branch` は実際の値のままで、UTF-8 で表せない作業先のパスや branch 名は何も動かさずに拒否する。失敗の結果（`"status": "failed"`）は報告用で、UTF-8 で表せない値は表示用の文字列に変わる。失敗の結果の値を作業先に使わない。`overlapping_paths` は Task のパスを受け取る `accept` の隔離だけが計算し、単独の `isolate` では `null` になる。
- 既定の branch（`main` など）を `--branch` に渡すと拒否する。この run の branch がほかの worktree で checkout されている・作業 worktree が `agent-external:` 以外の理由でロックされている・登録が残ったまま実体が無い（prunable）・main worktree や登録された clone の root・worktree の subdirectory・登録の無い既存のパスを渡した、なども何も動かさずに失敗する。
- 隔離で作業 worktree が変わったら（`isolated` が真）、新しいパスを Spec の決定記録の「作業場所」に書き足し、この run の `DOCUMENTS` を `worktree` を新しい worktree にして書き直す（「実行記録の準備」）。「連鎖が空の再開」は前回の run の `documents.json` の `worktree` が `selected.worktree` と食い違うと、その記録を根拠にせず作り直しに回る（「記録の食い違い」）。隔離の後の再開では元の worktree がロックで外れて `selected.worktree` が新しい worktree になるため、書き直しておく（書き直さないと、前回の Spec・Plan を引き継げない）。`branch_created` は branch を作った記録（reflog の最後の行）で、隔離の `update-ref` では変わらないので書き直さない。`--implement-session` の形では、helper が同じ Issue の実装セッションの `plan.json` の `worktree` も書き換える（隔離の履歴は `<IMPLEMENT_SESSION>/isolation-<n>.json` に残る）。

**隔離に失敗したとき:** `stage`・`reason`・`refs`・`new_worktree`・`previous_head`・`previous_branch`・`previous_locked`・`branch_tip` を記録し、作った ref と worktree は消さない。同じ失敗のやり直しは 1 回まで（`signature` は `isolation:<作業 worktree の名前>:stage-<n>`）。右端の番号は `.agents/recoverable-failures.md` の「最終停止の条件」を指す。

| `stage`・`reason` | 原因 | 次の操作 | 実際に止まる条件 |
| --- | --- | --- | --- |
| 0: `worktree path exists but is not a registered worktree`・`… must be the root of a linked worktree …` | 作業 worktree の指定の誤り | `plan.json`・`DOCUMENTS`・Spec の「作業場所」で最新の作業 worktree を確かめ、そのパスで実行し直す | — |
| 0: `worktree registration is prunable …` | 作業 worktree が消えたか移動した | AGENTS.md の「一時ファイル・ディレクトリの削除」に従い所有を確かめる。移動していれば `git -C <repo> worktree repair <移動先>` で接続を戻してやり直す。消えていれば `git -C <repo> worktree remove <path>` でその登録だけを外す。回収済みなら、`isolate` をやり直す（同じ `accept`・`record-self` で隔離まで進める場合は、その操作をやり直す）。helper が採用した SHA から新しい worktree を作り、`worktree` に出す。司令塔は手で作らず、成功時の `worktree` を以降の作業 worktree にする。隔離結果の `isolated` が真なら、上のとおり Spec の「作業場所」と `DOCUMENTS` を更新する | 所有・移動先を確かめられなければ 3 |
| 0: `worktree is not a readable checkout`・`worktree is not a readable git checkout` | 作業 worktree が git で読めない | 原因を調べ、この run の範囲で直せたら実行し直す | 直せなければ 3 |
| 3: `branch is the default branch` | branch の指定の誤り | Spec の「作業場所」の branch で実行し直す | — |
| 3: `branch is checked out in another worktree` | 別の worktree が branch を使っている | この run の前の隔離で作った worktree（`<元の名前>-<k>`。`isolation-<n>.json`・`plan.json` で確認）なら、それを作業 worktree として実行し直す。未 commit の変更やロックで使い直せなければ、出所を確かめて保全する | 他者の worktree なら 3 |
| 3: `worktree is locked for another reason` | 作業 worktree がロックされている | ロックの理由と所有者を調べ、この run のロックかを確かめる | 他者のロックなら 3 |
| 3: `adopted revision does not resolve to a commit` | 採用した SHA の誤り | `--implement-session` の形で計算し直すか、記録（TASK_RECORD・`PUSHED_SHA`）から SHA を取り直し、実行し直す | — |
| 4・7・8、`git or filesystem operation failed` | 一時的な git・ファイル操作の失敗、または新しい worktree の状態（8） | `refs`・`new_worktree` を控え、1 回実行し直す。作った worktree は次の `isolate` が使い直す。8 では新しい worktree の未 commit の変更の出所を確かめる | やり直しも同じなら 3 |
| 5・6: 隔離の間に HEAD・branch が動いた | ほかの書き手（外部の commit） | 書き手を確かめ、止まってから 1 回実行し直す | 他者の作業が続くなら 3 |
| 10: `plan.json could not be read`・`plan.json could not be written` | 実装セッションの記録の不備 | Spec の「作業場所」・Plan・`base.json`・隔離の結果を根拠に `plan.json` を作り直し、実行し直す | — |
| `--implement-session` の形の終了コード 2（`plan.json` を読めない・`base` が無い、同じ `revision` の accepted が 2 つ、連鎖が輪、TASK_RECORD を読めない） | 古い形の記録か、記録の食い違い | `plan.json` を読めないときは 10 の行の根拠から作り直す。`base` が無いだけなら、Spec の「作業場所」の最初の採用した SHA を `plan.json` に足す。それ以外は TASK_RECORD を書き換えず、git の履歴と読める記録で採用した SHA を確かめ、`--repository` の形で照合する | 採用した SHA を確かめられなければ 3 |

`accept` の隔離の失敗もこの表で直し、同じ `RUN_DIR` で `accept` をやり直す。「停止時の報告」の一覧に隔離の失敗があっても、この表で続けられるときは続け、最終停止に当たるときだけ報告して止まる。それ以外の外部の変更は停止理由にしない。

`cleanup`・`preserve` が git を実行する場所は、RUN_DIR に `cleanup-repository.json` が無ければ、まず依頼（`preserve` は pending）の `repository` を使う。元のパスが無ければ、`accept.json`、実装セッションの `plan.json` の順に `worktree` を候補にし、登録と本体がそろう試行と同じリポジトリかを `--git-common-dir` で確かめる。`cleanup` は試行の登録を外す前に、確かめた worktree と共通ディレクトリを `cleanup-repository.json` に残す（本体のある試行がどれも別のリポジトリにあると分かったときは残さない）。この記録があるときは、依頼の `repository`、記録の `repository`、`accept.json` と `plan.json` の `worktree` の順に調べ、worktree の root で `--git-common-dir` が記録と一致する最初の候補を使う。どの候補でも確かめられなければ `retained` に理由を記録し、RUN_DIR を残す（TASK_RECORD の `revision` や元の依頼は書き換えない）。

### 異常停止の後のレビューの復旧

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

**閉じた後の依頼:** `close` が停止を確かめた記録と、Spec レビューの `kind: broken_repair` で閉じた記録が対象になる。対象は、同じ Spec（Plan レビューでは同じ Plan）・同じ種類のレビューで、`request.json` の `round` が同じ記録のうち最後のもの。Plan の採用による再確認は `plan_review_dir` が同じ記録の中で照合する。通常のレビューは同キーが無い記録を使う。閉じた記録の後に同じ回の記録が続いていれば復旧済みとして対象から外し、再開では「連鎖で引き継いだ再開」の項目 2 の「採否の記録」から読み直す（Plan レビューは「Plan のレビュー」の 13 に戻る）。1 回目の閉じた記録を理由に 2 回目を依頼し直さない。既存の門・オプションを照合し、対象の回の依頼ができるときだけ、`cleanup` の後に中断した操作を同じ担当でやり直す。再開の run で利用者が担当を指定し直した場合は、この run の指定を使い、2 回目は「2 回目のレビューの担当」にも従う。

- **この run の依頼の見分け方:** この run で呼んだ `review`・`retry`・`rerequest` の出力にある `review_dir` を使う。外部レビューが結果を返さなかった場合は、その呼び出しに渡したこの run 専用の `--runner-dir` の完全パスが `request.json` の `runner_dir` に一致する記録を使う。Spec と HEAD の一致だけではこの run の依頼とみなさない。

次の 2 つの箇条は、`close` で停止を確かめた記録（`close.json` の `check.state` が `stopped`）にだけ適用する。

- この run が出した依頼で、閉じた記録の `spec_sha256` と `request.revision` が今の Spec と作業 worktree の HEAD に一致し、`retry_of` があれば、`retry_of` が指す元の記録に `retry` を実行する。閉じた記録自体に `retry` を掛けない。新しい `review` は `use retry` で拒否される。
- `retry_of` が無い、前回までの run の記録である、または Spec か HEAD が変わったなら、今の依頼で新しい `review` を実行する。`rerequest_of` があるときも `rerequest` は使ったものとし、繰り返さない。`retry`・`review` はそれぞれの手順で新しい runner の出力先を使う。Plan レビューでは `spec_sha256` は組の識別子なので、Plan・Spec の両方が依頼時の版かを確かめる。どちらかが変わっていれば元の依頼に `retry` しない。
- **上限の照合:** `close` の後の依頼し直しは、この run 内で 1 つのレビューの回につき 1 回。前回までの台帳は探さない。この run の `LEDGER` にある `g:spec-review:closed`（Spec レビュー）・`g:design-review:closed`（設計レビュー）・`g:plan-review:closed`（Plan レビュー）のうち該当する `signature` の記録を読み、`phase` が指す閉じた記録の `request.json` を読み、`request.spec_path` が同じファイル（Plan レビューでは Plan、それ以外は Spec）を指し、`round` と `plan_review_dir` が今回の対象と一致すれば、上限に達したと判断する（通常のレビューでは双方に `plan_review_dir` が無いことを確かめる）。版が変わっても同じファイルなら数える。`review-<k>` の連番や `issue_budget.py show` の `retry_limit_reached` では判定しない（`signature` に回は含まれない）。run をまたいだ繰り返しは「再開の予算と `resumes`」に従い、Issue 全体の予算をリセットしない。
- この run で上限に達した後に同じ回でまた結果が無い、停止未確認、または `repair.json` が読めない記録が残ったら、`close` で閉じ、閉じられれば `cleanup` して止まる。上限に達していないと確かめられないときも依頼し直さず止まる。上限内で依頼し直す直前に `"$PARENT/.agents/scripts/issue_budget.py" mark --ledger "$LEDGER" --event failure --failure-class reliability --signature <signature> --phase <閉じたレビューの記録の完全パス>` を実行する。台帳に記録できなければ依頼し直さず止まる。Plan レビューでは、停止・所有・監査などの安全を確認できているなら、上限に達した場合や上限内の依頼を裏付けられない場合は、依頼し直さず「Plan のレビュー」の 10 で見送る。
- `kind: broken_repair` で閉じた Spec レビューは `check` が `null` なので、停止確認の手順ではなく「Spec のレビュー」の 3 の「読めない `repair.json` の対処」に従う。`close` の後に新しい `review` を出すときも、対象と上限の判定は同じである。

### 2 回目のレビューの担当

Plan の採用による先行工程の再確認には「Plan のレビュー」の 7 を使う。

設計の再確認（`continue` で `recheck` が真）、Spec と Plan の再レビュー（`rereview`）では、この run の `check` の `assignment` を、同じ種類で採否を記録した最後のレビューの `request.json` の `assignment` と比べる。`--design-review`・`--spec-review`・`--plan-review` のうち必要なオプションが無ければ、新しいレビューは依頼せず、理由と必要なオプションを報告して止まる（最終停止の条件 4）。利用者の指定と設定の範囲で 2 回目を依頼できず、builder check や別の担当で代えると指定の読み替えになるためである。ただし Plan レビューでは、指定が無い場合も下の割り当ての食い違いで依頼できない場合も、司令塔が 1 回目の反映を確かめてから「Plan のレビュー」の 10 で 2 回目を見送る（`cause: second_round_unavailable`）。指定や確認を求めて止まらない。

- `assignment` が同じなら、そのまま 2 回目を依頼する。`--assignment-change-reason` は付けない。
- この run のオプションに利用者が別の担当を指定し、`agents` がそのレビューと違うなら、`review` に `--assignment-change-reason "<利用者が担当を変えた理由>"` を付ける。利用者の指定を根拠として書き、不明な動機は推測しない。helper は `assignment_change` に前の割り当てと理由を記録し、要約にも出す。決定記録には前の担当・今の担当・理由を書く。
- `agents` が同じで `fallback` だけ違うときは、理由を付けても拒否されるので止まって食い違いを報告する（最終停止の条件 4）。利用者の指定と設定の範囲で 2 回目を依頼できず、builder check や別の担当で代えると指定の読み替えになるためである。
- 司令塔が別の担当を選ばない。
- 1 回目には `--assignment-change-reason` を付けない。
- `retry`・`rerequest` は元の担当のままで、記録済みの `assignment_change` を引き継ぐ。
- レビューの回数の上限は変えない。

### 設計のレビュー

Plan の採用後に設計判断を再確認する入口は「Plan のレビュー」の 7。

新しい設計レビューは `--design-review` のある run だけで依頼する。再開時に既存の記録を扱う操作（`close`・`cleanup`・`submit`・`decide`）はオプションが無くても「連鎖で引き継いだ再開」「連鎖が空の再開」「異常停止の後のレビューの復旧」に従う。Spec と決定記録を保存した後、Spec レビュー・builder check・Plan の前に、`--design-review` で指定した担当（2 章の 2 の `review_design.py check --design-review <値>`）に、設計が Issue の課題に対して正しいか、より良い別案が無いかをレビューさせる。担当は、実装ミスや修正時の回帰を生みやすくする不要な複雑さと、レビュー修正ループが収束しなくなる設計上の原因（修正の繰り返しを招くもの）も確かめる。観点の詳細と指摘の条件は `review_design.py` の `compose_prompt()` が作る依頼文にだけ定義する。`self` はこのセッション自身がレビューする指定で、通常の subagent の起動ではない。外部 agent は runner で起動する。どちらも `review_design.py` を通し、結果の形・依頼との対応・Spec の版を helper に検証させる。担当の解決（`self`）や runner の終了コードだけでレビュー済みとしない。設計レビューは 1 回を基本とし、1 回目の採否（決め直しを含む実効の採否）で `recheck` が真のときだけもう 1 回行う（上限 2 回、Issue の予算はリセットしない）。再確認の担当は「2 回目のレビューの担当」に従う。

1. **作業場所:** 担当が `self` でも外部 agent でも、親の main worktree で `agent_tmp.py mkdir issue-<N>-design-review` のセッションディレクトリ（`SESSION`）を作り、依頼・結果・採否の JSON をそこに書く。外部 agent のときは、レビューごとに `SESSION` の下の存在しないパスを `RUNNER_DIR` にする（ログを後で参照するため /tmp の下には置かない）。レビューの記録は helper が Spec の隣の `<Spec の stem>.design-review/review-<k>/` に書き、消さない。`.spec-review` の記録とは別の場所である
2. **依頼の JSON（`REQUEST_JSON`）:** 「Spec のレビュー」の 2 と同じ 5 つのキー（`spec_path`・`repository`・`revision`・`issue`・`context`）だけを持つ 1 つの object を書く。`repository`・`revision` の意味と、依頼の前の `isolate` の照合・HEAD の食い違いで拒否されたときの扱いは「Spec のレビュー」の 2・3 と同じ
3. **依頼:** `--design-review` には 2 章の 2 の `check` と同じ値（`design_review` の値）を渡す。再確認で利用者が担当を変えた場合だけ、「2 回目のレビューの担当」のとおり `--assignment-change-reason` を付ける。外部 agent なら同期で終わるまで待つ（期限は役割の `deadline_seconds`。`monitoring-long-tasks` で監視する）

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
   | `config` | 設定に無い agent や `writes` など、担当の設定の誤り | 2 章の `check` と同じ手順で設定を照合し、写し違いなら直す | 4（指定どおりの担当を使えず、変更すると指定の読み替えになる） |
   | `checkout_audit` | worktree の登録の監査に失敗した | 所見の各パスの所有を確かめ、この run の資源で停止済みと確認できたものだけを片付けて 1 回実行し直す | 3（他者の登録、または所有・停止を確かめられない） |
   | `design_after_spec` | Spec レビューが既に始まっている | 設計レビューを行わなかったことを決定記録に書き、Spec レビューの手順へ進む | — |
   | `unresolved` | 結果の無い記録や停止未確認の記録が残る | 「異常停止の後のレビューの復旧」に従う（外部は `close`、結果の無い `self` は `submit`） | 復旧の手順のとおり（停止や記録の帰属を確かめられなければ 3） |
   | `invalid_record` | 結果・採否などの記録を読めないか、照合できない | 記録を保全して読み取りと帰属を照合する。結果の未記録とみなして `submit` や `close` を重ねない。Spec の補正記録は「Spec のレビュー」の 3 に従う | 3（記録を照合できず、既存の記録を安全に復旧する手段もない） |
   | `undecided` | 採否の無い完了したレビューが残る | その記録に `decide` | — |
   | `redecide` | `stop` を決め直していない | その記録で 6 の決め直しを行う | 2（利用者に留保された判断が未回答で、司令塔では決められない） |
   | `gate_closed` | 門が閉じている（設計の再確認が不要または済み） | 新しいレビューは不要。採否の記録に従って 4 章の 4 へ進む | — |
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
   | `continue`（終了コード 0） | `recheck` が真なら、7 の後に 3 から 「2 回目のレビューの担当」に従い、新しい `RUNNER_DIR`（外部 agent のとき）で再確認を依頼し、その採否・反映・`decide` を同じ手順で行う。`recheck` が偽なら、7 の後に 4 章の 4（Spec レビューか builder check）に進む。対象は反映後の Spec |
   | `stop`（終了コード 1） | `reasons` に出る指摘・問いごとに、4 の `needs_judgment` の範囲（利用者に留保された判断）に当たるかを照合する。`next_operations` の `decide` の条件を確認し、司令塔の根拠または利用者の回答で全項目を決められるなら、run を閉じずに 6 の手順で同じレビューのディレクトリで決め直す。利用者に留保され、未回答のものだけを停止の報告で尋ねる |

   `decide` の終了コード 2（指摘の採否または問いの答えの漏れ・重複、採用または反映先のある答えがあるのに Spec が変わっていない、決め直しで Spec に反映した内容（採用した指摘、反映先付きで答えた問い）が停止の時点から変わった（足した・外した・変えた）のに、Spec が停止の時点の版のまま、決め直しで `needs_judgment` を残した、既に決め直し済みまたは `continue` で確定済みのレビューへの実行 など）は何も記録されていない。直して出し直す。
6. **決め直しと再開:** `stop` の記録は、今の run でも再開した run でも、止まった指摘・問いごとに 4 の `needs_judgment` の範囲と照合する。利用者に尋ねて run を閉じた場合、回答の後の続きは新しい run になる。会話の中の自然文で答えられたときは、1 章の「会話の中の自然文による再開」に従う。その run は「連鎖が空の再開」で前回の Spec を見つけてからこの 6 を行い、新しい Spec を作らない
   - **利用者が回答した:** その指摘・問いへの回答であることを確かめて必要な修正を Spec に反映し、決定記録の「設計レビュー」の節に回答・決め直しの有無・**利用者の判断**であることを書く
   - **利用者に留保された判断に当たらない:** Issue の目的・明示の制約・既存の根拠に照らして司令塔が決め、必要な修正を Spec に反映する。決定記録の「設計レビュー」の節に答え・根拠・決め直しの有無・**司令塔の判断**であることを書く
   - **利用者に留保された判断で未回答:** 残った項目と留保の根拠だけを示して利用者に尋ねる。未回答の項目が残る間は `decide` を実行しない

   全項目を決められたら、Spec と決定記録の更新を済ませてから、**同じレビューのディレクトリ**に `review_design.py decide --review-dir <review_dir> --decisions <JSON>` を実行して決め直す（`redecision.json` に記録される）。決め直しでは全項目（指摘と問い）をもう一度扱い、`needs_judgment` を含めない。1 つのレビューに 1 回だけで、レビューの回数（上限 2 回）は使わない。`stop` の門は決め直しで開け、新しいレビューを依頼して開けようとしない。決め直しの `decide` が返した `next` に従い、`continue` かつ `recheck` が真なら 3 から 2 回目の設計レビューを依頼し、`recheck` が偽なら 4 章の 4 に進む
7. **後片付け:** 外部 agent のレビュー（`rerequest` で作った依頼し直しと `close` で閉じた記録を含む）ごとに、そのレビューの処理を終えたら（止まるときは停止の報告の前に）`review_design.py cleanup --review-dir <review_dir>` を実行する。ただし、停止を確かめられず `close` で閉じられなかった記録は片付けない。元の失敗の記録と依頼し直しの記録は別の `review_dir` なので、それぞれについて実行する。終了コード 1 の残したもの（`retained`）は完全パスを最終報告（止まるときは停止の報告）に書き、force・`rm -rf` で消さない。診断が要るのに全試行分が保存されていないときや、成功していない試行の原因を分類できなかったとき（診断の `cause` が `unknown`）は、runner の出力先も消さずに `retained` に入る。出力の `preserved_commits` があれば、SHA と ref も最終報告（止まるときは停止の報告）に書く。`continue` かつ `recheck` が偽で 4 章の 4 に進むときは、`SESSION` に書いた JSON（中身は記録の場所に写されている）を消し、空になった `SESSION` を `rmdir` で消す。中身が残れば消さずに完全パスを報告する。`recheck` が真で 2 回目を行うときは、1 回目の JSON を残すか消して同じ `SESSION` を使い続け、2 回目の後に消す。止まるときは `SESSION` を残し、完全パスを報告する

### Spec のレビュー

Plan の採用後に Spec または builder の確認を行う入口は「Plan のレビュー」の 7。

新しい Spec レビューは `--spec-review` のある run だけで依頼する。再開時に既存の記録を扱う操作（`close`・`cleanup`・`submit`・`decide`）はオプションが無くても「連鎖で引き継いだ再開」「連鎖が空の再開」「異常停止の後のレビューの復旧」に従う。Spec と決定記録を保存した後、Plan の前に、`--spec-review` で指定した担当（2 章の 2 の `review_spec.py check --spec-review <値>`）に Spec をレビューさせる。`self` はこのセッション自身がレビューする指定で、通常の subagent の起動ではない。外部 agent は runner で起動する。どちらも `review_spec.py` を通し、結果の形・依頼との対応・Spec の版を helper に検証させる。担当の解決（`self`）や runner の終了コードだけでレビュー済みとしない。

1. **作業場所:** 担当が `self` でも外部 agent でも、親の main worktree で `agent_tmp.py mkdir issue-<N>-spec-review` のセッションディレクトリ（`SESSION`）を作り、依頼・結果・採否の JSON をそこに書く。外部 agent のときは、レビューごとに `SESSION` の下の存在しないパスを `RUNNER_DIR` にする（ログを後で参照するため /tmp の下には置かない）。レビューの記録は helper が Spec の隣の `<Spec の stem>.spec-review/review-<k>/` に書き、消さない
2. **依頼の JSON（`REQUEST_JSON`）:** 次の 5 つのキーだけを持つ 1 つの object を書く
   - `spec_path`: Spec の絶対パス
   - `repository`: 作業 worktree の root の絶対パス（下の 3 の照合の出力の `worktree`）
   - `revision`: 最初の採用した SHA（3 章で控えた値。今の HEAD がずれていてもこの値を使う）
   - `issue`: `resolve_issue.py` の出力の `repo`・`number`・`url`・`title`・`body` をそのまま写した object
   - `context`: レビューに要る文脈（Issue のコメントの要点、適用される AGENTS.md・`.agents/projects/<name>.md` の規則）。Spec の本文は helper が依頼文に入れるので書かない
3. **依頼:** `--spec-review` には 2 章の 2 の `check` と同じ値（`spec_review` の値）を渡す。再レビューで利用者が担当を変えた場合だけ、「2 回目のレビューの担当」のとおり `--assignment-change-reason` を付ける。外部 agent なら同期で終わるまで待つ（期限は役割の `deadline_seconds`。`monitoring-long-tasks` で監視する）。`repair`・`retry` の復旧の時間もこの期限と Issue の予算に含める。依頼の前に、`isolate --repository <作業 worktree> --adopted <依頼の revision（最初の採用した SHA）> --branch <branch> --git-root "$TARGET_ROOT"` で作業 worktree を採用した SHA と照合し（「採用した SHA との照合と隔離」）、出力の `worktree` を依頼の `repository` にする（ずれが無ければ今の worktree のまま）。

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

   **読めない `repair.json` の対処:** 「閉じた後の依頼」の見分け方に従い、依頼を出した run を確かめる。既に `kind: broken_repair` で閉じた記録は、同じ回に後続の記録があれば復旧済みとして対象から外し、再開では「連鎖で引き継いだ再開」の項目 2 または「連鎖が空の再開」に戻って通常のレビューの判定に進む。`close` が拒否されたら「異常停止の後のレビューの復旧」の 3 に従って止まる。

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

   `retry` の終了コード 2 は、再試行を受け付けられない拒否（Spec・HEAD・担当が元のレビューと変わった、`repair` 済み、再試行の後の再試行など）で、何も記録されていない。`repair` の終了コード 2 は候補・原文・Spec・HEAD の検査に通らなかった拒否で、何も記録されていない。`repair`・`retry` のどちらの拒否でも、出力の `rejection` の `errors`・`preserved`・`next_operations` を読む。`next_operations` は記録の今の状態で使える操作を示す。`retry` を受け付けられないとき、または `repair` が拒否されて `retry` も受け付けられないときは、今の状態で使える手段が残っていなければ理由を報告して止まる。司令塔が `--spec-review` の値を変えて依頼し直さない。ただし、`repository` の HEAD と依頼の `revision` の食い違いによる拒否（`review`・`retry`・`repair`・`rerequest`）は、`isolate --repository <作業 worktree> --adopted <依頼の revision> --branch <branch> --git-root "$TARGET_ROOT"` で照合し、出力の `worktree` で依頼し直せる（「採用した SHA との照合と隔離」。依頼の前に作業 worktree がずれていたときも同じ）。`retry`・`repair` は元の依頼のまま使うので、隔離で作業 worktree が変わり元の `repository` に戻せないときは、`retry`・`repair` を使わず新しい依頼にする。`rerequest` は `--request` の `repository` を照合の出力にできる。読み取りだけのレビューなので外部の commit が PR に入る危険は無いが、依頼の対象を採用した SHA にそろえる。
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
6. **決め直しと再開:** `stop` の記録は、今の run でも再開した run でも、止まった指摘ごとに 4 の `needs_judgment` の範囲と照合する。利用者に尋ねて run を閉じた場合、回答の後の続きは新しい run になる。会話の中の自然文で答えられたときは、1 章の「会話の中の自然文による再開」に従う。その run は「連鎖が空の再開」で前回の Spec を見つけてからこの 6 を行い、新しい Spec を作らない
   - **利用者が回答した:** その指摘への回答であることを確かめて必要な修正を Spec に反映し、決定記録の「Spec レビュー」の節に回答・決め直しの有無・**利用者の判断**であることを書く
   - **利用者に留保された判断に当たらない:** Issue の目的・明示の制約・既存の根拠に照らして司令塔が決め、必要な修正を Spec に反映する。決定記録の「Spec レビュー」の節に答え・根拠・決め直しの有無・**司令塔の判断**であることを書く
   - **利用者に留保された判断で未回答:** 残った指摘と留保の根拠だけを示して利用者に尋ねる。未回答の項目が残る間は `decide` を実行しない

   全項目を決められたら、Spec と決定記録の更新を済ませてから、**同じレビューのディレクトリ**に `review_spec.py decide --review-dir <review_dir> --decisions <JSON>` を実行して決め直す（`redecision.json` に記録される）。決め直しは 1 つのレビューに 1 回だけで、全項目をもう一度扱い、`needs_judgment` を含めない。レビューの回数（上限 2 回）は使わない。`stop` の門は決め直しで開け、新しいレビューを依頼して開けようとしない。決め直しの `decide` が返した `next` に従い、`rereview` なら 3 から 2 回目の Spec レビューを依頼し、`plan` なら 7 の後片付けを経て writing-plans に進む（決定記録・PR 本文には、決め直しを経て進んだ結果と誰の判断かを事実どおりに書く）
7. **後片付け:** 外部 agent のレビュー（`retry` で作った再試行、`rerequest` で作った依頼し直し、`close` で閉じた記録を含む）ごとに、そのレビューの処理を終えたら（止まるときは停止の報告の前に）`review_spec.py cleanup --review-dir <review_dir>` を実行する。ただし、停止を確かめられず `close` で閉じられなかった記録は片付けない。元の失敗の記録と再試行・依頼し直しの記録は別の `review_dir` なので、それぞれについて実行する。終了コード 1 の残したもの（`retained`）は完全パスを最終報告（止まるときは停止の報告）に書き、force・`rm -rf` で消さない。診断が要るのに全試行分が保存されていないときや、成功していない試行の原因を分類できなかったとき（診断の `cause` が `unknown`）は、runner の出力先も消さずに `retained` に入る。出力の `preserved_commits` があれば、SHA と ref も最終報告（止まるときは停止の報告）に書く。`next: plan` で writing-plans に進むときは、`SESSION` に書いた JSON（中身は記録の場所に写されている）を消し、空になった `SESSION` を `rmdir` で消す。中身が残れば消さずに完全パスを報告する。止まるときは `SESSION` を残し、完全パスを報告する

### Plan のレビュー

1. **依頼する条件:** 使う Plan・Spec の絶対パスを `PLAN`・`SPEC` とする。引き継いだ記録の扱いは 13 に従う。新しい依頼を出すのは、この run に `--plan-review` があり、今の組に有効な採否（`status` が `proceed: true` かつ `basis: "decided"`）が無く、その Plan が 13 の「実装に進んだ Plan」でないときだけ。今回作った Plan と、見送りだけの記録を含む未レビューの Plan が対象になる。指定があっても対象外なら依頼せず、適用しなかった事実と理由を PR 本文と最終報告に書いて進む。
2. **作業場所:** 親の main worktree で `agent_tmp.py mkdir issue-<N>-plan-review` のセッションディレクトリ（`SESSION`）を作り、依頼・結果・採否の JSON をそこに書く。外部の担当にはレビューごとに `SESSION` の下の存在しないパスを `RUNNER_DIR` にする。helper が Plan の隣の `<Plan の stem>.plan-review/` に書いた記録は消さない。
3. **依頼の JSON（`REQUEST_JSON`）:** `plan_path`（Plan の絶対パス）、`spec_path`（Spec の絶対パス）、`repository`、`revision`、`issue`、`context` の 6 キーだけを持つ object を書く。`revision` は最初の採用した SHA。依頼前の `isolate --repository <作業 worktree> --adopted <依頼の revision> --branch <branch> --git-root "$TARGET_ROOT"` による照合は「Spec のレビュー」の 3 と同じで、出力の `worktree` の絶対パスを `repository` にする。`issue`・`context` は同節の 2 と同じ。Plan と Spec の本文は helper が写し（`pair.json`）を保存し依頼文に入れるので、`context` には書かない。
4. **依頼:** 2 章の 2 の `check` と同じ `--plan-review` の値を渡す。再レビューで利用者が担当を変えた場合だけ「2 回目のレビューの担当」のとおり `--assignment-change-reason` を付ける。外部の担当には `--runner-dir` を付け、`monitoring-long-tasks` で監視し、同期で終わるまで待つ（期限は役割の `deadline_seconds`）。`self` はこのセッションが担当し、`--runner-dir` を付けない。依頼を出してから外部の結果が戻るまで（`self` は `submit` が `completed` を返すまで）、Plan・Spec・コードは編集しない。依頼し直しや形式の再試行でも同じ。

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

   `failed` と終了コード 2 の拒否は、「設計のレビュー」の 3 の表・「担当の失敗からの継続」と「Spec のレビュー」の 3 の表を使う。`--design-review`・`--spec-review` は `--plan-review`、`review_design.py`・`review_spec.py` は `review_plan.py`、`signature` の対象は `plan-review` に読み替える。照合・依頼・結果・後片付けはこの節の 3・4・5・12 を参照し、次の操作は出力の `failure.next_operations`・`rejection.next_operations` で条件を確かめる。文書の版の照合は Plan と Spec の両方に行う（`spec_sha256` は組の識別子）。どちらかが依頼後に変わった結果は受け付けない。設計・Spec レビューに固有の門（`design_after_spec`・`design_gate`）や `repair` の分岐は読み替えない。`retry`・`rerequest` を使えるときは `review` と同じく `with_keys.py` を付け、新しい `RUNNER_DIR` を使う。期限切れで依頼し直せるときは同じ担当に 1 回だけとする。依頼前に 11 の枠を確かめ、結果が無い・停止未確認の記録は「異常停止の後のレビューの復旧」に従う。着手前の利用者の指定の拒否は 2 章に従う。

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
   - **元が builder の工程。** 4 章の 4 の builder check で更新後の Spec を確認し、問いと答え、反映先を記録する。反映前に控えた工程の入力 SHA-256 で下の `builder` を記録する。再開時に元のレビューの指定を省いただけなら、builder に切り替えない。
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

    見送ったことと理由は、Plan の節と PR 本文（5 章の「設計判断・実行記録」）のほか、最終報告（止まるときは停止の報告）と実行記録にも書く。報告には、見送った回、`cause`、理由、`skip` が返した記録の `path` の完全パスを書く。実行記録の `tasks` には `Plan レビューの見送り: <cause>（<理由の要点>）` の 1 件を足し、`minutes` は見送りの判断と記録にかかった実測時間にする。13 で前回までの見送りを引き継いで実装へ進んだ run は、引き継いだ見送りの記録の場所と理由を報告に書き、`tasks` には足さない（見送りはこの run の作業ではない）。
11. **予算と枠:** `--plan-review` がある run では、役割の `deadline_seconds` の 2 回分と採否・反映の 30 分（雛形の 2700 秒なら計 120 分）を Plan レビューの枠として、`BUDGET_MINUTES` の根拠と Plan の「実行予算」に含める。13 の「レビューの途中」では、予算の追記で Plan を変えずに同項目の書き先に記録する。初回・2 回目・復旧の依頼し直しはすべて同じ枠で数え、依頼し直すために枠を足さない。次の依頼を出す前に、レビューを始めてからの経過時間を枠から引いた残りと、run の予算の残りを確かめる。どちらかが役割の期限に満たなければ依頼せず 10 で見送り、実装の予算を使い切らない。

    初回の Plan の指摘に備え、元の有効な先行レビューごとに担当期限 1 回分と採否・反映 15 分を別途予約する。`BUDGET_MINUTES` の根拠と Plan の「実行予算」の両方にこの内訳を書く。2 回目の Plan の採用でも再確認が要るときは予算を増やさず、未使用の残りから工程ごとに期限と採否・反映 15 分を確保する。足りない工程だけを 7 の `budget` で見送る。
12. **後片付け:** 外部の担当のレビューごとに（`retry`・`rerequest`・`close` で処理した記録も含む）、停止を確かめたものに `review_plan.py cleanup --review-dir <review_dir>` を実行する。残したもの（`retained`）は完全パスを報告し、強制削除しない。実装へ進むときは `SESSION` に書いた JSON を消し、空の `SESSION` を `rmdir` する。中身が残れば消さず、完全パスを報告する。止まる場合は `SESSION` を残して報告する。
13. **再開の run での続き:** 前回までの run の Plan を使う run は、その Plan の隣の `<Plan の stem>.plan-review/` の記録をここで扱う。この run に `--plan-review` が無くても行う。採否・決め直し・停止の確認・見送りは担当なしで行える。新しい依頼だけが指定を要する。
    - **対象の run:** 一般 Issue の `inherit` の再開（「連鎖で引き継いだ再開」「連鎖が空の再開」）と、既存の Plan を再利用するボードの子（2 章の 5、`planning-parallel-issues` の `session-workflow.md` の 6）。文書の探索は足さず、既存の手順で使うと決めた Plan の隣の記録を読む。ボードの子は 4 章の 6 の「引き継いだ Plan レビューの記録があれば」の手順からここに入る。
    - **実装に進んだ Plan:** `$PARENT/tmp/agents/issue-<N>-implement.*/plan.json` のうち、`repository`・`issue` がこの Issue で、`plan` がその Plan を名指すものがある Plan。パスは「連鎖で引き継いだ再開」の「パスの比べ方」で比べ、置き換えの記録は当てはめない。`plan.json` は 9 の確認を通り、実装の作業領域を作った直後に書く。
      この Plan では、続きも新しい依頼も見送りも行わない。再開の節や実装を始めてからの Plan の調整で `proceed` が偽になり得るので、実装に進む判定には使わない。`status` の `basis`・`reviewed` と記録の場所を PR 本文と最終報告に書く。`--plan-review` があれば、適用しなかったことと理由も書く。再開の節は既存の手順どおり足す。
    - **レビューの途中:** 使う Plan の隣の `<Plan の stem>.plan-review/` に `review-<k>/` か `skip-<n>.json` があり、その Plan が実装に進んだ Plan でない間（作り直した Plan を含む）。依頼時や採否・見送りの時点の組を照合するため、Spec の「再開（<日付>）」の節と Plan の「再開の記録」の節を足さない。再開の節を足した版に、その前の版のレビュー結果を使わない。
      - 足さない節の内容（4 章の 2 の引き継ぎの項目、この run のオプションと担当、使った Spec・Plan と根拠、予算、Task の状態、1 章の「オプションの引き継ぎ」）は、PR 本文の「設計判断・実行記録」と最終報告に書く。PR 本文のオプションの引き継ぎは 1 章の公開の範囲に限る。一般 Issue の再開では実行記録の `tasks` に `再開の照合: Plan レビューの途中のため Spec・Plan に再開の節を足さない（Plan <絶対パス>、状態 <status の basis・reason>）` の 1 件を足す。`minutes` は照合にかかった実測時間。ボードの子が既存の Plan を再利用するときは、もともと再開の節を足さないので、この `tasks` の追記は要らない。
      - レビューの途中で Spec を作り直したときだけ、次の再開で新しい Spec にたどれるよう、既存の手順どおり Plan の「再開の記録」の節に Spec の置き換えの記録を書く。組が変わるので「版の変化」として扱う。ただし、完了して採否の無い記録があれば、新しい依頼の前に下の「レビューの途中の続き」の `the completed review has no decisions` の行で旧結果の採否を記録し、返った `next` に従う。
    - **レビューの途中の続き:** 再開の 2 節の項目 2 の「Plan レビューの途中」の箇条に従い、Plan を扱う位置で 9 の `status` を読む。ボードの子は 4 章の 6 で読む。既存の記録を照合する前や、照合を終えてから実装の作業領域を作るまで、再開の情報や実行方式の追記で Plan・Spec の版を変えない。選んだ実行方式と理由は、PR 本文の「設計判断・実行記録」と最終報告に書く。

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
      3. `--plan-review` があり、実装に進んだ Plan でなければ今の組で依頼し直す。受理の前の変化で最後の記録が `rerequestable` なら、「連鎖で引き継いだ再開」の項目 2 の `rerequestable` の箇条のうち、依頼の値の比較と `rerequest`・`review` の選び方だけを使う。依頼の値を比べるときは、Plan レビューの依頼 JSON の `plan_path`・`spec_path` を、記録の `request` の `spec_path`・`paired_spec_path` とそれぞれ比べる。利用者の回答を探す分岐と、決定記録による照合で確認を省く分岐と、「設計のレビュー」の 3 の `rerequestable` の行の (1) の、このセッションの編集かの確認は使わない。それ以外は 4 の `review` で新しく依頼する。版の変わった `implement` の採否は新しい依頼を妨げないので、1 回目として依頼する。
      4. 指定が無いか依頼できなければ、10 の `skip` を `cause: pair_changed` で記録する。
      5. 差分の保存先と、この run の司令塔の変更だと確かめたかを PR 本文と最終報告に書く。

      再開でない run で受理の前に組が変わったときは、5 の規則（このセッションの編集かを確かめ、確かめられなければ条件 3）のまま扱う。9 の確認で採否の後の変化が見つかったときは、再開でない run でもこの「版の変化」に従う。
    - **作り直した Plan:** 「連鎖で引き継いだ再開」の項目 4 の 3 で作り直した Plan には記録が無く、実装にも進んでいない。`--plan-review` があれば 1 のとおり新しく依頼する。依頼の `context` に、先頭に並べた取り込み済みの Task は実装済みで、残りの Task だけがレビューの対象だと書く。採用した指摘でも、取り込み済みの Task の番号・見出し・本文は変えない。取り込み済みの Task の変更を要する指摘は `reject` にし、`reason` に取り込み済みであることと、残りの Task で扱えるならその扱いを書く。再開の節の追記や実装を始めた後の Plan の調整は、新しい依頼の理由にしない。
    - **止まる場合:** ここでの続きや作り直す前の照合で止まるのは、`stop` で利用者に留保された判断が未回答の場合（条件 2）、担当の停止・作業 worktree の監査を確かめられない場合か、採否が `stop` なのに結果を照合できない場合（条件 3）、実際の予算・期限に達した場合（条件 1）だけ。指定が無い、担当の構成が合わない、記録を読めないことだけでは止まらず、10 に従って見送る。停止の段階は、7 の設計再確認なら `design_review`、Spec の再確認または builder check なら `spec_review`、Plan レビュー自体なら `plan` を `stops[].stage` に記録する。再開時も、未完了だった工程で選ぶ。

### 実装の作業領域

issue-to-pr のすべての run の実装に適用する（`self`・runner の担当、`superpowers:subagent-driven-development`・`superpowers:executing-plans` のどれでも。引き継ぎかどうかによらない）。

- **実装セッション（`IMPLEMENT_SESSION`）:** Plan を書いた後、実装を始める前（実装スキルの Setup）に、親の main worktree で `agent_tmp.py mkdir issue-<N>-implement` を 1 回実行し、そのセッションディレクトリを `IMPLEMENT_SESSION` とする。1 つの run に 1 つ。runner への依頼の `RUN_DIR`・`TASK_RECORD` も `IMPLEMENT_SESSION` の直下に置く。引き取った Task の `self-<k>/`（専用の worktree・検証のログ・`start.json`）と `self-<k>.record.json` も実装セッションの直下に置く。実装セッションを作る前に、`isolate --repository <作業 worktree> --adopted <最初の採用した SHA> --branch <branch> --git-root "$TARGET_ROOT"` で作業 worktree を照合し（「採用した SHA との照合と隔離」）、出力の `worktree` を以降の作業 worktree にする
- **作業領域:** 実装スキル（SDD・executing-plans）が `sdd-workspace` で作る作業領域の代わりに、`IMPLEMENT_SESSION` を Plan の作業領域として使い、`sdd-workspace` は実行しない（feature worktree に `.superpowers/sdd/` を作り、AGENTS.md の「コミットしないファイルの置き場所」に反するため）。台帳は `<IMPLEMENT_SESSION>/progress.md` とし、1 行目は `# SDD ledger — plan: <Plan の絶対パス>`、ほかの行も SDD の書式に従う。`task-brief`・`review-package` には OUTFILE を必ず渡し、`<IMPLEMENT_SESSION>/` の下に出す（`review-package` は `-C <feature worktree>` で working tree を指定する）。SDD の担当（implementer・reviewer の subagent）に書かせる報告・資料も `<IMPLEMENT_SESSION>/` の下に置く
- **台帳の書き方:** `self` の run は、選んだ実装スキル（SDD・executing-plans）の標準の手順で `<IMPLEMENT_SESSION>/progress.md` に書く。runner に依頼する run では、書くのは司令塔で、`self` の run と同じ時点で書き足す
  - runner に依頼するたびに、依頼の前に `- Task <n> dispatched: RUN_DIR <RUN_DIR の絶対パス>` を書く（指摘の修正・依頼し直しも同じ）
  - 失敗から再依頼するときは、依頼の行の前に `- Task <n> recovery: <分類>（<signature>）: <是正の内容>（根拠: <前の依頼の .run.json または検証のログの絶対パス>）` を書く。理由の文は改行を空白に置き換えた 1 行にする
  - runner の依頼の `verdict` の処理の後に、その結果（`importable` を accept した commit、`no_changes`、`retry`・`rejected`・`failed` と理由）を書く
  - 引き取ったときは `- Task <n> taken over by self: <理由>（根拠: <.run.json の絶対パス>、<TASK_RECORD の絶対パス>）` を書く。引き取った後の担当ファイルがある Task の完了の行は、`record-self` の記録の後にだけ書く（「失敗からの復旧」の 6 の手順 5 の書式）
  - Task のレビューが済んだら、完了の行を書く。commit がある Task は `Task <n>: complete (commits <base7>..<head7>, review clean)`、`no_changes` の Task は `Task <n>: complete (no changes, review clean)`。担当ファイルの無い Task（司令塔が行う確認など）も、済んだら `Task <n>: complete (...)` を書く
- **`plan.json`:** `IMPLEMENT_SESSION` を作った直後に、司令塔が `<IMPLEMENT_SESSION>/plan.json` に次の object を書く（作業 worktree・branch・Spec・Plan はこの時点で確定済みの値を書く）。再開の run も、自分の新しい実装セッションに、引き継いだ Spec・Plan のパスで同じ形を書く。`worktree` には上の照合の出力の worktree を、`base` には最初の採用した SHA（実装セッションを作ったときの作業 worktree の HEAD の完全な SHA）を書く。`isolate --implement-session` はこの `base` から accepted の TASK_RECORD の連鎖をたどって採用した SHA を計算する。runner に依頼する run では、司令塔は feature worktree で直接 commit しない（引き取るまでの Task の commit は `accept` で入る。引き取った後は「Task の実装を runner の担当に依頼する」の 3 の「失敗からの復旧」の 6 に従う）

  ```json
  {"repository": "<owner/repo>", "issue": <N>, "worktree": "<作業 worktree の絶対パス>", "branch": "<branch>", "base": "<最初の採用した SHA>", "spec": "<Spec の絶対パス>", "plan": "<Plan の絶対パス>", "record_session": "<RECORD_SESSION の絶対パス>"}
  ```

  `record_session` は、工程ごとのトークン数を集計するときに実装の記録をこの run に結び付けるためだけに使い、ほかの処理の判断には使わない（`implement_task.py` は知らないキーがあっても読み込み、`isolate` で書き直すときもそのキーを残す）。

- **後片付け:** 実装スキルの最終レビューの後の「作業領域を消す」は行わない。台帳と `TASK_RECORD` が残る `IMPLEMENT_SESSION` は消さず、「Task の実装を runner の担当に依頼する」の 5 のとおり完全パスを報告する
- **既存の `.superpowers/sdd/`:** この変更より前の run が feature worktree に作った `.superpowers/sdd/` は移さず消さない

### Task の実装を runner の担当に依頼する（`self` 以外のとき）

`superpowers:subagent-driven-development` を読み、Task を実装するサブエージェントの代わりに、`implement_task.py` で runner の担当に Task を 1 つずつ順に依頼する（並行しない）。司令塔が Task ごとにレビューし、`implement_task.py accept` で取り込んだ commit を `TASK_RECORD` の連鎖に残すため、Plan 全体を 1 回で渡さない。

1. **出力先:** 「実装の作業領域」で作った `IMPLEMENT_SESSION` を使い、依頼ごとにその直下の存在しないパス（例: `<IMPLEMENT_SESSION>/task-2-attempt-1`）を `RUN_DIR` にする（`TASK_RECORD` は `RUN_DIR` の兄弟として `IMPLEMENT_SESSION` の直下に残る。再開のとき、`resume_check.py` は `--state-root` の下の `issue-<N>-implement.*` の直下の `*.record.json` を読み、取り込んだ commit の連鎖を確かめる）。同じ `RUN_DIR` 名は `cleanup` で消した後も再利用しない。`TASK_RECORD` または pending（`<RUN_DIR 名>.pending.json`）が残る名前は、`run` が runner を起動する前に拒否する。ログを後で参照するため `/tmp` の下には置かない
2. **依頼の JSON（`REQUEST_JSON`）:** 次の 8 項目だけを書く。依頼の前に `implement_task.py isolate --implement-session "$IMPLEMENT_SESSION" --git-root "$TARGET_ROOT"` を実行し（「採用した SHA との照合と隔離」）、出力の `worktree` を `repository` に、出力の `adopted` を `revision` にする（ずれが無ければ今の worktree・採用した SHA のまま）。
   - `repository`: 作業 worktree の root の絶対パス（上の `isolate` の出力の `worktree`）。`revision`: 採用した SHA の完全な SHA（今の HEAD ではない。未 commit の変更を残さない）。`branch`: この run の branch（Spec の決定記録の「作業場所」の branch。`run` は今の作業 worktree の branch がこれと違うときも、起動の前に終了コード 2 で拒否する）
   - `task`: Plan のその Task の見出し（`Task <n>: <名前>`）で始める 1 行の Task 名。指摘の修正・依頼し直しの依頼も、見出しそのものを `task` にし、後ろに区別を足さない。区別は `RUN_DIR` の名前と台帳の行、`prompt` に書く（再開の「Task 名の対応付け」は、`no_changes` の記録を見出しと一致するときだけ使う）。`allowed_files`: Plan のその Task の担当ファイル（root からの相対パス。`/` で終わればディレクトリ）
   - `commit_message`: Plan の commit の手順のメッセージ（担当が commit できなかったときに helper が使う）
   - `prompt`: 担当がそれだけで作業できる依頼。Plan のその Task の全文、Spec の関係する節、受け入れ基準（Task をレビューする担当と同じもの）、実行する関連テストと静的チェック、テストの要否と理由。担当がどのスキルを読めるかはランタイムで違うので、スキルを前提にしない。作業範囲・禁止事項・返す JSON の形は helper が足す
   - `red`（省略可能）: 足したテストの RED の指定。Plan のその Task の「テストの要否」が「書く」なら `{"pytest": {"argv": [...], "tests": [...], "support": [...], "cases": [...]}}` を書く（`argv` は pytest を起動する argv の前半。一時 worktree には `.venv` が無いので `uv run --project tools/devenv --locked pytest -c tools/devenv/pyproject.toml --rootdir .` のように同期する形にする。`tests` は足す・変えるテストのファイル。`support` には足す・変える conftest・fixture などテストケースを含まない補助だけを入れる。テストケースを含むファイルは `tests` に入れる。`support` に入れたファイルのケースは確認されない。`cases` は分かれば RED になるべきケースの node id。分からなければ省き、`accept --red` で確定する）。「書かない」Task は省略する。`accept` は、テストらしい名前（`test_*`・`test-*`・`*_test.*`・`*.test.*`・`*.spec.*`・`conftest.py`、`test`・`tests`・`__tests__`・`spec` の下）のファイルを追加・変更した Task を、指定でそのパスを覆わない限り取り込まない。RED の確認の pytest には、`PATH`・`HOME`・`LANG`・`LC_*` のほか、uv の場所や Python の選択（`UV_CACHE_DIR`・`UV_PYTHON_PREFERENCE` など）、XDG のディレクトリ（`XDG_CACHE_HOME` など）、ブラウザの置き場所（`PLAYWRIGHT_BROWSERS_PATH`）に使う許可リストの環境変数だけを引き継ぐ。資格情報らしい名前の変数と、URL に資格情報を含む値は渡さない。

   `red.pytest` を指定すると、helper はテストを先に書き、各ケースが実装前に本体で失敗することを確かめるよう依頼文に足す。実装し直さず結果だけを出し直す `resubmit` ではこの指示を足さない（`include_red=False`）。取り込み前の確認はどちらも `accept` で行う。
3. **依頼:** 「失敗からの復旧」の「新しい依頼の前の照合」で、前の依頼が残っていないか確かめる。依頼を出す前に、台帳（`<IMPLEMENT_SESSION>/progress.md`）に `- Task <n> dispatched: RUN_DIR <RUN_DIR の絶対パス>` を書く（指摘の修正・依頼し直しも同じ。「実装の作業領域」の「台帳の書き方」）。依頼は同期で終わるまで待つ（`implement` の役割の期限は 90 分。`monitoring-long-tasks` で監視する）。

   ```bash
   set -o pipefail
   uv run --project "$PARENT/tools/devenv" --locked python "$PARENT/tools/agent_runner/with_keys.py" -- \
     python "$SKILL_DIR/scripts/implement_task.py" run \
     --request "$REQUEST_JSON" --output-dir "$RUN_DIR" [--implement <値>] \
     | tee "$IMPLEMENT_SESSION/<RUN_DIR 名>.run.json"
   ```

   `with_keys.py` は、ランチャー起動セッションでも runner に key を届ける wrapper である（`.devcontainer/README.md` の「API トークン」節）。`run` の標準出力は `RUN_DIR` の兄弟の `"$IMPLEMENT_SESSION/<RUN_DIR 名>.run.json"` に保存し（`cleanup` が `RUN_DIR` を消すため中に入れない）、`set -o pipefail` で `run` の終了コードを保ったまま終了コード（0・1・2）で分岐する（終了コード 2 は 5 の「`run` が戻らなかったとき・終了コード 2 のとき」を参照）。`recovery` はこの `.run.json` の出力のほか、`task.json` と、`cleanup` の後の `TASK_RECORD` の `summary.recovery` にも残る。`--implement` は利用者が指定したときだけ付け、再依頼・指摘の修正の依頼でも最初と同じ `--implement` を渡す（`--implement` を付けると、helper は担当を固定したものとして `recovery.takeover` を偽にする）。

   出力の `verdict` で次を決める。次の依頼を出す前・引き取る前・止まる前に、その依頼の `RUN_DIR` を 5 のとおり片付ける（`stop_unconfirmed` で止まるときは片付けない）。verdict の処理を終えたら、その結果を台帳に書く（「実装の作業領域」の「台帳の書き方」）。

   | `verdict` | 次の操作 |
   | --- | --- |
   | `importable` | まず出力の `recovery.blockers` を見る。`sensitive_paths` があれば、出力の `attempts[]`（TASK_RECORD では `summary.attempts[]`）の `sensitive_paths` で試行とファイルを確かめる。receipt・export とその試行の標準出力は読まず、依頼文・報告・PR に内容を写さず、消さない。`accept` せず、5 の `cleanup` で `sensitive_paths` の無い取り込み対象の commit を ref に保全する。`sensitive_paths` のある試行は ref を作らず領域を残す。runner は隔離を提供せず、未加工のファイルを後の担当も読める。implement には redact や隔離の操作が無いので最終停止 3 とし、`blockers`・保全した ref・残した領域とファイルのパスを報告する。`pinned`（`--implement` で担当を固定したので引き取れないことを示すだけ）と、`awaiting_authentication`・`awaiting_approval`（先行の試行の記録で、runner の `fallback` が成功した）は、取り込みを止めない（`awaiting_*` は最終報告に書く）。`accept` の前に、試行の差分（`git -C <試行の worktree> diff <revision>` と `git -C <試行の worktree> status --porcelain` の未追跡のファイル）を見て、依頼の `red` で足りるか確かめる。足りなければ、依頼の `red` を写して完全な指定（`pytest` を使う場合は `argv`・`tests` も含む）を `<IMPLEMENT_SESSION>/<RUN_DIR 名>.red.json` に書き、`accept --red <そのパス>` で渡す（`--red` は依頼の `red` を置き換える）。足したケースは `cases` に入れる。`support` には conftest・fixture などテストケースを含まない補助だけを入れ、テストケースを含むファイルは `tests` に入れる（`support` に入れたファイルのケースは確認されない）。pytest 以外のテストは、司令塔が候補のテストのファイルだけを `revision` に重ねた状態で失敗し、候補で通ることを実行して確かめる。`manual` の各項目に対象の `paths`、ログの絶対パスを `evidence`、1 行の理由を `reason` として書く。RED の対象の無いテストらしい変更（テストの整理・挙動を変えない書き換え）は `exempt` に `paths` と 1 行の `reason` を書く。削除だけのパスは書かない。Plan が「書く」とした Task がテストを変えずに終わったなら `accept --no-red` で依頼の `red` を取り下げる。続けて下のコマンドで `accept` する。判定を今の状態でやり直し、担当が commit しなかったとき（`helper_commit`）は helper が `commit_message` で commit する。取り込みの前に採用した SHA（`revision`）と作業 worktree のずれ（Task が新しく追跡するパスと重なる ignore されたファイルを含む）を調べ、ずれていれば外部の変更と ignore されたファイルを残して隔離した新しい worktree に取り込む（ずれが無ければ今の worktree）。取り込みの merge は `--ff-only --no-overwrite-ignore` を使い、ignore されたファイルを上書きしない。ずれ無しの worktree への取り込みが止まったら `isolate` で観測し直し、ずれを確認できたときだけ隔離した worktree に取り込み、確認できなければ拒否する。出力の `worktree` を以降の作業 worktree にする。取り込み済みの Task の `accept` のやり直しは何もせずに拒否する |
   | `no_changes` | 取り込むものは無い。まず出力の `recovery.blockers` を見る。`sensitive_paths` があれば、試行とファイルの確認・保全・報告は `importable` の行と同じ。完了にせず、最終停止 3 とする。`pinned`・`awaiting_authentication`・`awaiting_approval` は、完了を止めない（`importable` の行と同じ。`awaiting_*` は最終報告に書く）。Task のレビューで、変更が要らないことを確かめる |
   | `retry`（担当が `BLOCKED`・`NEEDS_CONTEXT`） | `recovery.retry` が偽なら、`recovery.denied_by.retry` の理由ごとに「再依頼を妨げる条件」の表で確かめる。偽というだけでは止まらない。真なら「失敗からの復旧」の原因の表で手段を選ぶ |
   | `rejected`（`outside_changes`（識別した対象以外の監査できない登録）、取り込みの前の確認に反した） | `recovery.retry` が偽なら、`recovery.denied_by.retry` の理由ごとに「再依頼を妨げる条件」の表で確かめる。偽というだけでは止まらない。真なら「失敗からの復旧」の原因の表で手段を選ぶ。取り込まず、`reasons` と判断の理由を最終報告に書く。依頼の記録は 5 の `cleanup` が TASK_RECORD に残す（`stop_unconfirmed` は除く） |
   | `failed`（停止を確認できない、期限切れ・認証待ち・起動の失敗、`fallback` が尽きた。結果の形の誤り（`TaskResult` に合わない）は runner が `fallback` の次の候補を試し、候補が無いか尽きたらここに入る） | まず出力の `recovery` を見る。`recovery.retry` が偽なら、`blockers` を停止の報告に書いてその Task で止まる。真なら、`.agents/recoverable-failures.md` の (d) として下の「失敗からの復旧」で続ける。結果の形の誤り（`invalid_result`・`missing_result`・exit 0 の `response_failed`）の試行を helper が組み立て直せたときは、`verdict` が `importable` になり `reconstruction` が付く（`importable` の行に従い、取り込んだ後の確認は報告の `commands` に頼らず実行し、`reconstruction` を最終報告と PR 本文に書く）。出力に `rejection` が付くときは、`rejected`（帰属の食い違い）でもこの行に従い、表の前と 5 の「前の依頼の `RUN_DIR` を片付けてから新しい依頼を出す」の例外として、元の `RUN_DIR` を `cleanup` する前に、(d) の再依頼として `rejection.next_operations` の順に `implement_task.py resubmit --run-dir <元の RUN_DIR> --attempt <試行> --output-dir <新しい RUN_DIR>`（`--template` は `run` と同じ。`--implement` は付けない）を 1 候補ずつ実行する（台帳の依頼の行・`.run.json` の保存・verdict の処理は `run` と同じ）。最初に `importable` になったものを `accept` し、`importable` 以外の結果や `accept` の拒否ではその候補を使い切ったものとして次の候補へ進む。候補を取り込んだ後か、すべての候補を使い切った後（止まるときは停止の報告の前）に元の `RUN_DIR` を `cleanup` し、使い切ったときは通常の (d) の再依頼へ進む。`cleanup` の `raw_outputs`（原文の保存先）と残した ref を最終報告に書く |

   ```bash
   set -o pipefail
   uv run --project "$PARENT/tools/devenv" --locked python "$SKILL_DIR/scripts/implement_task.py" accept \
     --run-dir "$RUN_DIR" [--red <指定のパス> | --no-red] \
     | tee "$IMPLEMENT_SESSION/<RUN_DIR 名>.accept.json"
   ```

   `--red` と `--no-red` はどちらも付けないか、必要な方だけを付ける。`--red` の指定には `pytest` と `manual` を併記できる。pytest の対象が無いときは `pytest` を省き、該当する `manual`・`exempt` だけを書く。

   `accept` は RED の確認で pytest を最大 3 回（コマンドごとの期限は既定 1200 秒、`--red-timeout-seconds` で変える）実行するので、`monitoring-long-tasks` で監視し、終了コード（0・1・2）で分岐する。司令塔のツールの期限で切れたときは、`<RUN_DIR>` の `accept.json`・`red.json`・`import-intent.json` で成否を照合してからやり直す（`.agents/recoverable-failures.md` の (f)）。各実行のログと pytest の報告は `<RUN_DIR>` の `red-<phase>.log`・`red-<phase>.jsonl` に残る。

   `failed` の行の「`blockers` を停止の報告に書いてその Task で止まる」は、次のように読む。`recovery.retry` が偽なら、`recovery.denied_by.retry` の理由ごとに「再依頼を妨げる条件」の表で確かめる。その表で続けられると確かめたら続ける。真なら「失敗からの復旧」の原因の表で手段を選ぶ。結果の形式の手順は `failed` の行のとおり。

   - `run` の出力の `retained_outside_agents_tmp` には、停止を確認した試行の有効な `TaskResult` で担当が残したと申告したパスのうち、解決した絶対パスが親の main worktree の `tmp/agents/` の配下にあると確認できなかったものが、申告どおりの形で入る。取り込みの判定にかかわらず、失敗した試行（`fallback` の前の試行を含む）の申告も入る。`tmp/agents/` 自体は配下に含めず、名前の形やファイルの有無は見ない。この項目は `verdict`・`reasons`・`recovery` に影響せず、取り込み・完了・再依頼の判断には使わない。
   - 空でなければ、Task 名とパスを最終報告（止まるときは停止の報告）に書く。司令塔はそのパスを消さず、移さない。`/tmp` の掃除は `.devcontainer/cleanup-workspace.bash` の役割である。
   - 同じ Task を依頼し直すときは、前の試行が残したファイルをその試行の結果として担当に読ませない。前の試行の `retained_paths`（`retained_outside_agents_tmp` に入ったものを含む）と、`concerns`・`incomplete` に書かれたそれらのパスは `prompt` に写さず、必要なことをパスなしで書く。表の `retry` の行に従って文脈を足すときも同じである。

   **`accept` の拒否:** 終了コード 1（`status: refused`）のときは `reason` で分ける。RED の確認で拒否したとき、`reason` は `red check refused: ` の後ろに理由が `; ` 区切りで並ぶ。`red.json` と出力の `red` の `reasons` で全件を読む。ツリーの不一致・試行の変化で拒否したときは、この接頭辞は付かない。

   | `reason` | 原因 | 次の操作 |
   | --- | --- | --- |
   | `the task was already accepted` | 取り込み済み（出力を失った後のやり直しなど） | `<RUN_DIR>/accept.json`（`cleanup` の後は TASK_RECORD の `accept`）の `commit`・`worktree` を読み、作業 worktree の HEAD からその commit を辿れることを確かめて次へ進む（先端の外部の commit は次の照合で隔離する）。重ねて取り込まない |
   | `not importable (<verdict>): …` | `run` の後に試行の worktree か作業 worktree が変わり、判定が変わった | その verdict の行に従う |
   | `isolation failed`（`isolation` に失敗の結果） | 隔離の失敗 | 「採用した SHA との照合と隔離」の失敗の表で直し、同じ `RUN_DIR` で `accept` をやり直す |
   | `plan.json could not be read`・`plan.json is not an object`・`branch does not match plan.json` | 記録の食い違い | Spec の「作業場所」・Plan・`base.json` を根拠に `plan.json` を作り直す。依頼の `branch` の誤りなら、正しい依頼で新しく依頼する |
   | `the staged paths differ …`・`the helper commit differs …`・`the feature worktree HEAD is not the imported commit …`・`git … failed` | 取り込みの間に試行の worktree・作業 worktree が変わったか、git が失敗した | 両方の HEAD を確かめる。試行の HEAD が `run` の判定時、作業 worktree の HEAD が依頼の `revision` のままなら、`isolate --implement-session` で観測し直して `accept` を 1 回やり直す。試行に helper の commit が残った（元の結果の `commit` が `null` で試行の HEAD が `revision` から進んだ）なら、帰属の食い違いになるので `accept` を重ねない。`cleanup` でその commit を ref に保全して新しく依頼する。依頼文にその commit を示し、取り込み直して完全な SHA を返すよう求める。取り込みは新しい試行の範囲の検査を通す。作業 worktree の HEAD が動き続けるなら書き手を確かめ、他者なら最終停止 3 |
   | `not importable (reconstructed): …` | 組み立て直した試行の HEAD や帰属を確認できない | 新しい依頼にする |
   | `red not confirmed: …` | 足したケースが実装の前でも通るか、本体まで届かない（収集・setup のエラー）。または指定の誤り | `red.json` の `cases` で確かめる。RED にならない既存のケースを `cases` に入れた、補助を `support` に入れ忘れて setup で失敗したなど指定の誤りなら、`accept --red` で直して同じ `RUN_DIR` でやり直す（担当は起動し直さない）。テストの誤りなら、同じ担当に新しい依頼で、テストが実装の前に本体で失敗するよう直させる（`prompt` に理由を書き、まだ無い名前・新しいモジュールの import はケースの本体で参照するよう求める。(d)） |
   | `undeclared new test cases: …`・`red check: test files not covered: …`・`red check: … is not added or modified by the task`・`test files changed without a red check: …`・`red check: cases are not specified`・`red check: manual evidence does not exist: …` | 指定の不足か誤り | 差分を見て `accept --red` の指定を直し、同じ `RUN_DIR` で `accept` をやり直す（担当は起動し直さない） |
   | `green not confirmed: …` | 候補で足したケースが通らない | 同じ担当に修正を依頼する（新しい `RUN_DIR`） |
   | `red check could not run: …`・`red check could not clean up: …` | pytest が起動しなかった・報告が無い・期限切れ、または一時 worktree を外せなかった | `red.json` の `phases` のログで切り分ける。`argv` の誤りなら `accept --red` で直してやり直す。環境の一時的な失敗なら 1 回やり直す。一時 worktree が残ったら `git worktree list --porcelain` で確かめ、AGENTS.md の「一時ファイル・ディレクトリの削除」に従って外す |
   | `red check: the commit tree differs from the verified tree`・`the attempt changed during the red check` | 確認の間に試行が変わったか、commit の hook が内容を変えた | 試行の HEAD と状態を確かめる。hook が原因なら新しい依頼にする。書き手が他者なら最終停止 3 |

   **`accept`・`cleanup` の終了コード 2:** `accept` が `red: invalid red: …` で終了コード 2 になったときは、`--red` のファイルの誤りで、何も記録していない（取り込みも RED の確認もしていない）。依頼の `red` を写して完全な指定（`pytest` を使う場合は `argv`・`tests` も含む）に直し、同じ `RUN_DIR` でやり直す。下の空き容量・権限の扱いとは別である。

   `accept` は merge の直前に、取り込む commit・取り込み先・更新する ref を `RUN_DIR/import-intent.json` に保存する。`accept` が終了コード 2（`status: error`。`accept.json` の保存の失敗など）で終わったら、空き容量・権限などの原因を直し、`cleanup`・`isolate` などほかの操作の前に、同じ `RUN_DIR` で `accept` をやり直す。取り込み済みなら、`accept` はこの記録と実際の取り込み先を照合して accepted を記録し、出力に `recovered: true` を付ける。以降は `importable` の行のとおり続ける。`cleanup` が `the task was imported but accept.json does not record it` で終了コード 2 になったら、同じ `RUN_DIR` で `accept` をやり直してから `cleanup` する。`accept`・`cleanup` が `cannot confirm whether the previous accept imported the task` で終了コード 2 になったら、理由に書かれた取り込み先・branch・試行の worktree を確かめる。この run の範囲で読める状態に戻せればやり直し、戻せなければ記録と資源を保全して最終停止 3 とする。どちらの拒否でも、`cleanup` は試行・ref・`RUN_DIR` に触れていない。

   **失敗からの復旧:**

   `.agents/recoverable-failures.md` の (d) として、失敗を記録し、状態と原因を確かめてから手段を選ぶ。是正後は取り込みの検査・レビュー・検証に戻る。表の右端の番号は同文書の「最終停止の条件」を指す。

   1. **記録:** 失敗のたびに `"$PARENT/.agents/scripts/issue_budget.py" mark --ledger "$LEDGER" --event failure --failure-class reliability --signature d:task-<n>:<要点>` で残す。要点は自由記述でなく、次の有限の分類にする。
      - runner の `state`: `timed_out`・`launch_failed`・`response_failed`・`unsupported`・`interrupted`・`awaiting_authentication`・`awaiting_approval`
      - result の `status`: `BLOCKED`・`NEEDS_CONTEXT`
      - `rejected` の検査: `outside_allowed_files`・`merge_commit`・`not_descendant`・`leftovers`・`report_mismatch`・`no_worktree`・`unreadable_worktree`・`outside_changes`・`attribution`
      - ほかに `stop_unconfirmed`・`sensitive_paths`

   2. **原因ごとの手段:**

      | 観測 | 原因の切り分け | 手段 | 実際に止まる条件 |
      | --- | --- | --- | --- |
      | `retry`（`NEEDS_CONTEXT`） | `result.incomplete` の不足を Spec・Plan・コード・Issue で答えられるか | 調べた答えを依頼文に足して再依頼する（B）。部分の commit は `cleanup` の `preserved_commits` の ref を示して続きに使わせてよい。答えを足しても同じ `signature` が進捗なしで出たら、Task の大きさや前提の欠けを見直し、分割・範囲の縮小を行う。固定でなく `recovery.takeover` が真なら引き取りも評価する | 答えが利用者に留保された判断なら 2 |
      | `retry`（`BLOCKED`） | `result.concerns` で Task の大きさ・期限、環境・道具、Plan・Spec の矛盾、担当ファイルの不足、前の Task の未完了を切り分ける | 大きければ分割・範囲の縮小。環境は委任内で直すか制約を伝える（`.git` に書けないなら commit しない、など）。矛盾は Plan を直す（作るものが変わるなら Spec の決定記録に理由を書く）。担当ファイルが不足していれば、Issue の範囲内で `allowed_files` を足して Plan に記録し、範囲外なら分け方を変える。前の Task が未完了なら順序を直す。担当側の道具・権限が欠け、同じ担当では直らないと分かったら、固定でなく `recovery.takeover` が真なら引き取る | 必要な変更が Issue の範囲を超えるか禁止に当たるなら 4。利用者に留保された判断なら 2 |
      | `failed`（`timed_out`） | 役割の `deadline_seconds` の中で終わらない量か | 分割・範囲の縮小。期限は延ばさない。残した commit は ref を示して続きに使わせてよい | 分割しても進まないなら 1 |
      | `failed`（`launch_failed`・`response_failed`・`fallback` が尽きた。結果の形式の失敗は `failed` の行のとおり） | 出力の `attempts[]`（TASK_RECORD では `summary.attempts[]`）の `state`・`collection_diagnostic`・`preparation_diagnostic` と runner の診断 | 呼び出しや環境の原因を直し、同じ担当に 1 回再依頼する。続くなら、固定でなく `recovery.takeover` が真なら引き取る | 固定した担当で続けば 4 |
      | `failed`（`unsupported`） | 設定の定義元とランタイムの対応 | 再依頼しても同じ非対応になるので再依頼しない。固定でなく `recovery.takeover` が真なら引き取る | 固定した担当なら 4 |
      | `rejected`（`changes outside allowed_files`） | `reasons` の各パスを試行の worktree の `git log --name-status --no-renames <revision>..HEAD -- <path>` と `git diff <revision> HEAD -- <path>` で照合する。途中の commit で変えて戻した、rename の片方が範囲外、ディレクトリ指定の末尾の `/` が無い、非 UTF-8 の名前の扱いなどを切り分ける。誤検出でなければ Task に要る変更かを確かめる | 依頼の指定が誤りなら直す。helper の誤検出なら根拠を記録し、`implement_task.py` の修正が今回の作業範囲に含まれるなら直す。範囲外なら `.agents/recoverable-failures.md` の「原因ごとの復旧の扱い」の 7 として扱い、検査を外さない。必要な変更の漏れで Issue の範囲内なら、Plan の担当ファイルと依頼の `allowed_files` を直して再依頼する。不要な変更なら外すよう原因を伝えて再依頼する。残した commit の ref は示してよいが、取り込みは新しい試行の範囲の検査を通す | 要る変更が Issue の範囲外なら 4 |
      | `rejected`（merge commit・`does not descend`・`uncommitted changes remain`・`changed_files does not match`・`commit equals revision`） | 試行の worktree の中の不備 | `reasons` の全件と残した commit の ref を伝えて再依頼する。直線の履歴にする、残った変更を commit する、報告を直すなど、不備に合った是正を求める | 是正しても進まないなら 1 |
      | `rejected`（`no worktree`・`cannot be read with git`） | 試行の作業領域の欠け | `cleanup` が登録の HEAD を ref に残したら（`preserved_commits`・`retained` の理由）それを示して再依頼する。残せなければ作業のやり直しを依頼する | 進まないなら 1 |

   3. **再依頼を妨げる条件:** `recovery.denied_by.retry` の理由をすべて確かめる。1 つでも最終停止の条件が残れば再依頼しない。

      | 理由 | 確かめること | 続けられるとき | 実際に止まる条件 |
      | --- | --- | --- | --- |
      | `stop_unconfirmed` | 担当がまだ書き込みうるか | implement には停止を確かめ直す操作が無い。起動後の試行の receipt は redact されていない（`sensitive_paths`）。再依頼・引き取り・`cleanup` をせず、`RUN_DIR`・`task.json`・試行の領域のパスを残して報告する | 担当を起動した後の試行（`sensitive_paths` が付く）は 3。起動前の worktree の準備で止まった試行（`preparation_diagnostic` があり、`sensitive_paths` が無い）は、停止を確認できれば作り直せるが、その操作が今は無いので 5。停止の再確認と、停止後の receipt の redact は後続に持ち越す |
      | `sensitive_paths`（どの verdict でも。`importable`・`no_changes` は上の行のとおり） | `attempts[]`（TASK_RECORD では `summary.attempts[]`）で試行とファイルを確かめる | receipt・export・標準出力を読まず、写さず、消さない。解消には runner と同じ secrets で redact し直すか、後の担当が読めない場所への隔離が要る。runner は隔離を提供せず、implement は adapter が試行ごとに足す secrets を組み立て直せない。今は再依頼も引き取りもしない。停止を確認済みなら `cleanup` で該当の試行を ref を作らずに残す（commit は残した worktree の HEAD にある）。ほかの試行の commit は ref に残し、領域のパスと ref に残した commit を分けて報告する | 漏えいの疑いを解消できないので 3。redact・隔離は後続に持ち越す |
      | `awaiting_authentication`・`awaiting_approval` | 人の操作が済んだか（利用者が済ませたと伝えた、launcher の preflight が通る） | 済んだと確かめたら同じ担当に 1 回再依頼する | 人の操作がまだ要るなら 2 |
      | `outside_changes` | 各パスの所有者と、この試行が作ったものでないこと | この試行の成果は採用しない。所有者が試行の外で、登録が落ち着いて起動前の監査が通る状態なら再依頼する。新しい `run` が監査をやり直す | この試行が作った、または所有者を確かめられないなら 3 |
      | `unsupported` | 上の原因の表 | 固定でなく `recovery.takeover` が真なら引き取る | 固定した担当なら 4 |
      | `interrupted` | 中断の主体 | 司令塔のツールの期限やホストの停止が原因と確かめたら、`stop_confirmed` と成果を確かめて (d) として再依頼する。helper は主体を判定できず `retry` を偽にするので、この確認を根拠にする。`recovery.takeover` は偽なので引き取らない | 利用者が中断・中止したなら再開しない（4） |
      | `verdict` | — | `importable`・`no_changes` の行に従う | — |

      `denied_by` では `pinned` は `recovery.denied_by.takeover` にだけ出る。引き取り以外の方法変更を評価する。

      **新しい依頼の前の照合:** どの理由の再依頼でも、分割した Task の依頼でも、Task を問わず実装セッションの前の依頼がすべて止まったことを確かめる。pending（`<名前>.pending.json`）が無く、`task.json` のある `RUN_DIR` に `stop_confirmed` が偽の試行が無く、TASK_RECORD の `cleanup.retained` に `stop not confirmed` で始まる理由が無いことを確認する。読めない `task.json`・TASK_RECORD も停止未確認として扱う。`self-<k>` の作業領域（`start.json`）は対象にしない。`run`・`resubmit` も起動前に照合し、該当すれば終了コード 2（`launched: false`、対象のパスは `unfinished`）で拒否する。残った pending は、`RUN_DIR` が無ければ 5 の「pending だけが残ったとき」で扱い、あれば 5 の「`run` が戻らなかったとき」の手順で扱う。停止未確認の結果は `stop_unconfirmed` の行で扱う。対処した後にもう一度照合し、すべて解消したと確かめるまで新しい依頼を出さない。

   4. **上限と進捗:** 同じ手段・同じ入力での再依頼は、同じ `signature` につき 1 回まで。上限に達しても、文脈の追加、分割・範囲の縮小、担当ファイル・Plan の訂正、作業領域の作り直し、引き取りを評価する。分割した Task の名前は元の Task の見出しで始め、分け方を台帳と Plan の「実行予算」の後ろに書く。

      再依頼は新しい `RUN_DIR` を使い、前の依頼を 5 で片付けてから、台帳に `recovery` の行を書いて出す。是正ごとに原因・変えた入力・再検証の結果（解消した理由、残る理由、完了した Task）をその行に記録する。同じ `signature` が進捗なしで出たら、その是正は使い切ったとする。新しい証拠から入力・手順を具体的に変えた是正を組み立てられる間は続け、組み立てられなくなったら最終停止 1。予算と同じ失敗の数は、新しい依頼・分割した Task・引き取りでもリセットしない。

   5. **引き取り:** `.agents/recoverable-failures.md` の「引き取りと担当の切り替え」の条件をすべて満たし、`recovery.takeover` が真のときだけ行う。偽なら `recovery.denied_by.takeover` を読み、停止・記録の不整合など解消できる理由だけを解消し、新しい依頼の結果で判定し直す。`--implement` で固定した担当は引き取らない。前の依頼を「新しい依頼の前の照合」と同様に照合し、後述の「依頼ごとの記録と後片付け」で TASK_RECORD を残してから、台帳に `taken over by self` の行を書く。

   6. **引き取った後:** この run の残りの Task は `self` で実装する（runner の担当に戻さない）。実行方式は 4 章の 6 の `self` の行で選び直し、担当ファイルがある Task ごとに次の順で行う。

      1. `self-start` で採用した SHA から専用の worktree を作る（終了コード 0、`status: started`）。出力の `run_dir`・`worktree`・`revision`・`branch` を控える。外部の書き手の commit を混ぜないため、共有の作業 worktree では実装しない。

         ```bash
         uv run --project "$PARENT/tools/devenv" --locked python "$SKILL_DIR/scripts/implement_task.py" self-start \
           --implement-session "$IMPLEMENT_SESSION"
         ```

      2. 専用の worktree で実装し、commit する（TDD は選んだ実装スキルのとおり）。調べて変更が要らないと分かったら commit しない。
      3. 関連テストと静的チェックを実行し、Task のレビュー（SDD の reviewer）を行う。司令塔の自己承認で代えない。指摘を直して commit する。
      4. `record-self` に手順 1 の `run_dir` と `revision` を使う依頼を渡す。`repository` は今の `plan.json` の作業 worktree の実パス、`branch` は `plan.json` の値、`task`・`allowed_files` は Plan のとおり。`commit_message` には Plan のメッセージを、`prompt` には Task の要約を書く。helper はこの 2 項目を形の検査にだけ使う。`--request` と `--checks` はそれぞれ JSON ファイルのパス。`--checks` は `{"commands": [{"argv": ["<program>", "<argument>"]}]}` の形で、関連テストと静的チェックを 1 件以上列挙する。各 `argv` は空でない文字列を 1 要素以上持ち、改行・非 ASCII も使える。

         ```bash
         uv run --project "$PARENT/tools/devenv" --locked python "$SKILL_DIR/scripts/implement_task.py" record-self \
           --run-dir "<self-start の出力の run_dir>" --request "$REQUEST_JSON" --checks "$CHECKS_JSON" [--timeout-seconds <秒>]
         ```

         helper は専用の worktree ですべての検証を順に実行し、`check-<i>.log` に出力を保存する。期限はコマンドごとに既定 3600 秒。すべて通り、履歴・担当ファイル・検証前後の状態の検査も通ったときだけ取り込んで TASK_RECORD を書く（変更なしなら `no_changes` を記録）。終了コード 0 の `status: recorded` で `task_record` を読み、出力の `worktree` を以降の作業 worktree にする。`retained` があれば報告する。

         終了コード 1（`status: refused`）なら、残った専用の worktree と検証ログを使い、`rejection.errors` の原因を直して手順 3 からやり直す。隔離の失敗は `isolation` を「採用した SHA との照合と隔離」の失敗の表で扱う。隔離の後は依頼の `repository` を出力の `worktree`（今の `plan.json` の作業 worktree）に作り直す。

         取り込み（`merge --ff-only`）が失敗したら、branch の先端から `import.json` の `commit` を辿れるか確かめる。辿れれば取り込み済みなので、同じ `--run-dir` でやり直して記録する。先端にある外部の commit は次の照合で隔離する。辿れなければ、原因（ignore されたファイルの重なりなど）を直し、同じ `--run-dir` で検証からやり直す。外部の先端は取り込み時の隔離で残す。変更なしの Task では merge しないので、branch の先端によらず同じ `--run-dir` でやり直して記録する。`record-self` が中断・失敗したときは、取り込み済みの commit を隔離で外さないよう、ほかの操作（`isolate --implement-session` を含む）の前に同じ `--run-dir` でやり直す。隔離の失敗や入力の誤りが確認できた場合は、該当する手順で先に原因を直す。

         **`self-start`・`record-self` の終了コード 2（`status: error`）:**

         | `reason` | 次の操作 |
         | --- | --- |
         | `the self task was already recorded` | `self-<k>.record.json` の `accept`（変更なしなら `summary.verdict` が `no_changes`）を読む。作業 worktree の HEAD から `accept.commit`（変更なしなら `revision`）を辿れれば（HEAD がその commit と同じか、その上に外部の commit がある）、完了の行から続ける。先端の外部の commit は次の照合（`isolate --implement-session`）で隔離する |
         | `plan.json` を読めない・`base` が無い・連鎖の記録が食い違う | 「採用した SHA との照合と隔離」の失敗の表の `--implement-session` の行で直し、`self-start` または同じ `--run-dir` の `record-self` をやり直す |
         | `request.revision must match start.json and the adopted revision`・`request.branch must match start.json and plan.json`・`request.repository must match plan.json` | `import.json` があれば取り込み済みで未記録の commit がありうるので、`isolate` を実行しない。依頼の `repository` を今の `plan.json` の `worktree` に作り直し、同じ `--run-dir` でやり直す。`import.json` が無ければ `isolate --implement-session` で観測し直し、`adopted`・`worktree` で依頼を作り直す。採用した SHA が `start.json` の `revision` から進んでいれば、新しい `self-start` からやり直す。前の commit は専用の worktree に残す |
         | `--run-dir` が `self-<k>` でない、`start.json` を読めない、または `the dedicated worktree is missing before import` | 新しい `self-start` からやり直す |
         | `invalid checks: …`・`invalid request: …` | JSON の形を直して実行し直す（(a)） |
         | `timeout-seconds must be finite and positive` | `--timeout-seconds` を有限の正の値に直すか、省略してやり直す（(a)） |
         | `import.json does not match the self task's revision and branch` | 依頼と `start.json`・`plan.json` がこの Task のものかを照合する。入力の誤りなら直し、同じ `--run-dir` でやり直す。`import.json` を書き換えたり `isolate` を先に実行したりしない。取り込みの帰属を確かめられなければ最終停止 3 |
         | `the dedicated worktree is missing but still registered` | AGENTS.md の「一時ファイル・ディレクトリの削除」に従い、専用の worktree の所有と移動の有無を照合する。移動していれば登録を修復する。消えていれば登録の HEAD が `import.json` の `commit` と一致し branch から辿れることを確かめてから、その登録だけを外す。処置後は同じ `--run-dir` でやり直す。照合できなければ最終停止 3 |
         | `the dedicated and feature worktrees must share the same git common directory`・`the feature worktrees in start.json and plan.json are from different repositories`・`start.json does not name this run's dedicated worktree` | `--run-dir` と `plan.json` がこの Task の記録を指すか確かめる。指定の誤りなら直してやり直す。記録や worktree の帰属を確かめられなければ、`start.json` は書き換えず最終停止 3 |
         | `the adopted revision is not a commit in the feature worktree's repository` | 作業 worktree が対象リポジトリか、連鎖の先端がそのリポジトリの commit かを確かめる。「採用した SHA との照合と隔離」の失敗の表で直して `self-start` をやり直す。対象や SHA を確かめられなければ最終停止 3 |
         | `could not save the self task import intent: …`・`could not save the self task record: …`（`imported`・`worktree` が出る） | 空き容量・権限などの原因を直す。依頼の `repository` を出力の `worktree` に作り直し、同じ `--run-dir` でやり直す。`imported` が真なら branch に取り込み済みの commit があり、helper が `import.json` と照合して続ける。`isolate --implement-session` などほかの操作を先に実行しない |

      5. `record-self` の記録の後にだけ、台帳に完了の行を書く。変更ありは `Task <n>: complete (commits <base7>..<head7>, review clean, self: <TASK_RECORD の絶対パス>)`、変更なしは `Task <n>: complete (no changes, review clean, self: <TASK_RECORD の絶対パス>)`。

      担当ファイルが無い Task（司令塔が行う確認など）は、確認の後に完了の行を書く。`record-self` は使わない。

      記録した commit は連鎖に入る。次の `self-start` も 5 章の `--implement-session` の照合も、司令塔の最後の記録済みの commit を採用する。5 章で `--repository` の形を使う場合も同じ SHA を渡す。作業 worktree で直接 commit しない。記録していない commit は `--implement-session` の形では外部の commit として外れる。

      **後片付けの時点:** `stop_unconfirmed` で止まるときは `cleanup` を実行しない。ほかの経路で止まるときは 5 のとおり停止の報告の前に片付ける。

      **「停止時の報告」の一覧との関係:** 隔離の失敗、`recovery.retry` が偽の `retry`・`rejected`・`failed`、(d) の方法変更の後も同じ失敗が出た Task が一覧にあっても、上の表と手順で続けられるときは続ける。最終停止に当たるときだけ「停止時の報告」に従う。

   7. **最終停止の記録:** 元の問題、調べた根拠、試した手段と結果、試せなかった手段と理由、残る制約の番号（1〜5）と具体的な条件、保全した成果・資源、再開に要る条件を、停止の報告と台帳に残す（`.agents/recoverable-failures.md` の「最終停止の条件」）。

main worktree の変化と feature worktree の外部の変更は、拒否・再試行・中断の理由にしない（feature worktree のずれは `accept` の隔離で扱う。「採用した SHA との照合と隔離」）。`accept` の出力の `isolation` が null でないときは、残した worktree（`previous_worktree`）・未 commit の変更のパス（`dirty_paths`）・外部の commit（`external_commits`）・重なったパス（`overlapping_paths`。重なった ignore されたパスを含む）・保全した ref（`refs`）を最終報告（止まるときは停止の報告）と PR 本文に書く。司令塔は外部の変更を見て、Issue の作業に当たるものがあれば新しい Task として依頼する（`prompt` に ref・パスを書く）。`dirty_paths` などの表示用の名前を、実際のパスとして `prompt` に写さない。UTF-8 として読めないバイトと、文字どおり `\xff` などを含む名前は同じ表示になり得るため、残した worktree か保全した ref で元のパスを確かめてから、その確認方法と一緒に書く。当たらなければ残して報告する。片付け（ロックの解除・worktree の削除・ref の削除）は利用者が決める。司令塔はロックを解除せず、ref を消さない。

4. **確認とレビュー:** 取り込んだ後、`accept` の出力の `worktree`（以降の作業 worktree）で関連テストと静的チェックを実行し、SDD の Task のレビューを行う。Task のレビューでは、`accept` の出力の `red`（`state`・`source`・`coverage`・`cases`・`manual`・`exempt`）も確かめる。`state` は `confirmed`（指定した確認を通過）・`refused`（拒否）・`not_required`（確認不要）、`source` は `request`（依頼）・`accept`（`--red`）・`withdrawn`（`--no-red`）・`none`（指定なし）を示す。pytest の対象は `cases[].confirmed` と `undeclared` も確認する。`exempt`・`manual` の理由が受け入れ基準に合うか、名前を変えずに中身を置き換えたケースが `cases` に入っているか（helper はこれを検出しない）を差分と照合する。関連テスト・静的チェックが失敗したら、`.agents/recoverable-failures.md` の (e) に従い原因を確かめ、この run の変更が原因なら同じ担当への修正の依頼（新しい `RUN_DIR`。再試行・上限・方法変更は (e) と 3 の「失敗からの復旧」に従う）にする。Task のレビューが済んだら、台帳に完了の行を書く（「実装の作業領域」の「台帳の書き方」）。指摘の修正も同じ担当に新しい依頼として出す（新しい `RUN_DIR`。`revision` は取り込んだ後の採用した SHA。次の依頼の前の `isolate --implement-session` の出力の `adopted`）
5. **依頼ごとの記録と後片付け:** 依頼し直し（`retry`・`rejected`・`failed`）も指摘の修正も、それぞれ 1 つの依頼として数える。1 つの依頼の `verdict` を処理し終えるたびに、その依頼の `RUN_DIR` について次の順に行う。依頼し直すときも、前の依頼の `RUN_DIR` を片付けてから新しい依頼を出す（Task の最後にまとめると、止まる経路で前の依頼の runner の worktree の登録が残る）
   1. `stop_unconfirmed` で止まるときは `cleanup` しない。それ以外では `implement_task.py cleanup --run-dir "$RUN_DIR"` を実行する。時点は、`importable` は `accept` の後（取り込めなかった場合も）（`accept` が終了コード 2 で終わったときは、上の「`accept`・`cleanup` の終了コード 2」のやり直しを先に行う）、`no_changes`・再依頼や引き取りに進む `retry`・`rejected`・`failed` は verdict の処理の直後（次の依頼や引き取りの書き込みの前）。`sensitive_paths` で `accept` せずに止まる場合を含め、最終停止に当たるときは停止の報告の前に行う
   2. `run` は runner を起動する前に、`RUN_DIR` の兄弟に pending（`<RUN_DIR 名>.pending.json`）を書き、`task.json` を書いた後に消す。pending には `schema_version` と依頼の識別情報（Task 名（`task`）・`repository`・`revision`・`branch`・`owner`）だけを入れ、`prompt` は入れない。

      `cleanup` は `task.json` と、存在すれば `accept.json` を読み、必要な形を検証する。`accept.json` が accepted でなく `import-intent.json` があるときは、試行に触れる前に実際の取り込み先と照合し、取り込み済みか照合できなければ何も変えずに終了コード 2 で止まる。`task.json` が無いか読めないときは拒否する。停止を確認した試行の worktree を外す前に、試行の HEAD がどの ref からも辿れなければ、`refs/agent-attempts/<run_id>/<request_id>/attempt-<n>` を作って残し、`TASK_RECORD` の `cleanup.preserved_commits`（`path`・`commit`・`ref`）と stdout に記録する。ref を残せなければ worktree を外さず `retained` に理由を残す。

      worktree の本体が消えて Git の登録だけ残る試行（`RUN_DIR` の中を手で消したときなど）は、登録の HEAD が依頼の `revision` と違えば（担当が commit した）、その HEAD を同じ規則で ref に残す。保存した場合は `preserved_commits` に記録し、`retained` の理由に保存先の ref を書く。HEAD が `revision` と同じ試行には ref を作らず、その HEAD がどの ref からも辿れないか、辿れるかを確認できないときは `retained` の理由が HEAD の確認を促す。どの場合も本体の無い登録は外さない。

      `cleanup` は `preserve` が作った `observed` の ref も、Git から読み取れれば `preserved_commits` に記録する。追加したときは `TASK_RECORD` の `summary` と stdout に `sensitive_paths_checked: false` を入れる。

      外せる試行の worktree は force せずに登録を外す。Task 名・`run_dir`・`revision`・`summarize` の結果・accept の結果・`removed_worktrees`/`retained`/`preserved_commits` を `TASK_RECORD`（`RUN_DIR` の兄弟の `<RUN_DIR 名>.record.json`）へ一意な一時ファイル経由で保存する。保存に成功してから、残っている pending があれば消し、`retained` が空なら `RUN_DIR` を消す。保存に失敗したら `RUN_DIR` を消さず、非 0 で終わる

      `cleanup` は、`run` の時点の判定として `task.json` に保存された `retained_outside_agents_tmp` を、判定し直さず `TASK_RECORD` の `summary` に写す。

      `summarize` の結果の `attempts[]` には、試行ごとに `state`・`exit_code`・`stop_confirmed` に加えて `reported_state`、`collection_diagnostic`（`reason`・`terminal`）と `preparation_diagnostic`（`stage`・`reason`）が入る。どちらの診断も有限の分類だけで、生ログ・モデル本文・stderr は含まない。`run` の stdout にも同じ項目が出る。診断は原因の切り分けに使うが、`verdict` や取り込みの採否を上書きしない。再依頼は「失敗からの復旧」の表で判断する。

      - `collection_diagnostic: null` は診断が無いことを表す。診断を付けない runtime（agy 以外）、収集が中断した試行、停止未確認や Devin の export を redact できないなどで収集を実行しなかった試行（このとき `reported_state` も null）、項目の無い旧記録のどれか。
      - 診断があって `reason: null` は、collector の検査がどれも拒否しなかったことを表す。このとき意味を持つのは `terminal` だけで、これは生出力の result が宣言した status の分類（未検証の宣言）であり、成功の根拠にしない。`reason: null` でも `state` と `reported_state` が食い違うことがあり、収集時の状態（`runner.py` の `_collect` で `payload_check` の拒否、および別 adapter が `reason: null` の診断を付けた場合の receipt 識別子不一致・payload の形や空は `invalid_result`。現行 agy では receipt ファイルがあると `reason: "receipt_present"` になるため `reason: null` の `invalid_result` は `payload_check` 拒否に限る。また agy で stderr に認証・承認待ちの診断がある場合は `awaiting_authentication`・`awaiting_approval`）を後段の runner が優先順で上書きしうる。runner の最終判定は、(1) 期限切れは `timed_out`・起動失敗は `launch_failed`、(2) 中断は `interrupted`（いずれも `response_failed` にならず収集時の状態に優先）、(3) 収集時 `success` での receipt の redact 失敗（`sensitive_paths`）は `response_failed`、(4) 非 0 の `exit_code`、または終了 0 でも起こりうるプロセス監視の失敗（上記以外の `process.state`）は、収集時の状態が `awaiting_authentication`・`awaiting_approval`・`interrupted` でなければ `response_failed` に置き換える（`invalid_result` 等も上書き）。なお、停止未確認では収集を実行しないため診断自体が `null` になる。
      - `preparation_diagnostic` は、CLI を起動する前の準備（試行ディレクトリの作成と `git worktree add`）で失敗した試行に runner が付ける分類で、`stage` が失敗した段階（`attempt_directory`・`worktree`）、`reason` がその理由を表す。`null` は、準備が通った後の失敗（CLI の失敗など）、準備を始める前に終わった試行（`unsupported` や、開始前の `interrupted`・`timed_out`）、形の正しくない診断を落とした場合、項目の無い旧記録のどれかである。
   3. 終了コード 1 は、残したもの（`retained`。停止を確認できない試行、`sensitive_paths` のある試行など）があることを示す。それだけでは止まらない。`retained` は `TASK_RECORD` にも残る。完全パスを最終報告（止まるときは停止の報告）に含める。force・`rm -rf` で消さない。本体の無い登録を外すときは、AGENTS.md の「一時ファイル・ディレクトリの削除」の手順に従う。登録を外す前に、`retained` の理由と `preserved_commits` に保存先が記録されていれば、`git -C <repository> rev-parse --verify <ref>` で ref が試行の commit を指していることを確かめる。理由が HEAD の確認を促すときは、登録の HEAD（`git -C <repository> worktree list --porcelain`）を確かめ、必要なら ref に残してから外す
   4. `preserved_commits` があれば、SHA と ref を最終報告（止まるときは停止の報告）に書く。取り出しは `git -C <repository> log <ref>`（`cherry-pick` など）。採るか消すかは利用者が決め、不要なら利用者が `git -C <repository> update-ref -d <ref>` で消す。司令塔は ref を消さず、自動で取り込まない。終了コードの意味（1 は `retained` があるとき）は変わらない
   5. stdout の `task_record` の絶対パスを読み、最終報告（止まるときは停止の報告）に書く。`TASK_RECORD` が残る `IMPLEMENT_SESSION` は `rmdir` で消さず、記録のある `IMPLEMENT_SESSION` の完全パスを報告する。空になったセッションだけ `rmdir` で消してよい

   **`run` が戻らなかったとき・終了コード 2 のとき:** 司令塔のセッションやホストが止まって `run` が戻らなかったときは、下の `launched` が真の場合と同じように扱う。`RUN_DIR` があり、`task.json` が読めるなら通常の手順に戻る。出力を失ったときは `task.json` の `recovery` を読む。`cleanup` の後は TASK_RECORD の `summary.recovery` を読む。`RUN_DIR` はあるが読める `task.json` が無ければ、`preserve` で保全して最終停止 3 とする。`RUN_DIR` が無く pending だけなら、例外として下の「pending だけが残ったとき」に従う。

   `run`・`resubmit` が終了コード 2（`status: error`）で終わったときは `launched` で分ける。真（キーが無い旧版も真とする）なら、担当を起動した可能性がある。読める `task.json` があるときは通常の手順に戻る。無ければ、`RUN_DIR` があるときは下の `preserve` の手順で保全し、pending だけなら退避せずそのまま残す。`RUN_DIR` も pending も無く、その `RUN_DIR` の下に worktree の登録も無い（`git worktree list --porcelain`）ときだけ、作業領域が作られず担当は起動していないと判断し、原因を確かめて 1 回実行し直す。それ以外は試行の停止を確かめられないので、再依頼・引き取り・別名での実行をせず、最終停止 3 として保全したものを報告する。

   `launched` が偽なら起動前の拒否で、何も起動していない。`unfinished` が出たときは、「失敗からの復旧」の「新しい依頼の前の照合」に従う。それ以外は `reason` で分ける。`check` は起動しないので `launched` は出ない。2 章の実装担当の設定検査でも `config: …` の行を適用し、値の写し違いを直せるときは止まらず同じ指定で検査をやり直す。

   | `reason` | 原因 | 次の操作 |
   | --- | --- | --- |
   | `config: …`（`check` も同じ） | 渡した `--implement`・`--template` | `resolve_issue.py` の `implement` と雛形のパスを渡した値と比べる。司令塔の写し違いなら利用者の値に直して実行し直す（(a)）。同じなら利用者の指定そのものの拒否なので、意味を読み替えず最終停止 4。`--implement` なしで雛形が拒否されたら設定の定義元を調べ、直すことが Issue の範囲外なら 4 |
   | `invalid request: …` | 依頼の JSON の誤り | 直して実行し直す（(a)） |
   | `branch must be the current branch …`・`revision must be the current HEAD …`・`the feature worktree has uncommitted changes`・`repository must be the root of a linked feature worktree`・`repository is not a readable git checkout` | 作業 worktree のずれか、依頼の値の誤り | `isolate --implement-session` をやり直し、出力の `worktree`・`adopted` で依頼の JSON を作り直す。新しい `RUN_DIR` で実行する |
   | `output directory must be new` | 同名のディレクトリがある | 中を確かめる。`task.json` があれば、その `RUN_DIR` を通常の手順（`accept`・`cleanup`）で扱ってから新しい名前で実行する。pending があれば下の pending の行に従う。どちらも無ければ触らずに新しい名前で実行する |
   | `the output directory name is already used by a task record` | 片付けた依頼の名前 | TASK_RECORD の `cleanup.retained` に `stop not confirmed` で始まる理由が無いことを確かめ、新しい名前で実行する。あれば再依頼せず最終停止 3 |
   | `the output directory name is already used by a pending request` | 同じ名前の依頼が未完了 | 名前を替える前に「`run` が戻らなかったとき」として扱う。`RUN_DIR` があれば読める `task.json` で通常の手順に戻るか、`preserve` で保全して最終停止 3。`RUN_DIR` が無ければ、下の「pending だけが残ったとき」に従う。`owner` の PID が同じ `starttime` で生きていれば待つ。生きておらず登録も無いと確かめたら、その pending だけを `<名前>.pending.json.stale-<unix 秒>` に退避して新しい名前で実行する。確かめられなければ最終停止 3 |
   | `checkout_audit: …` | 登録の監査の失敗 | `checkout_audit` の各パスの所有を確かめる。この run の前の依頼で停止を確認済みなら `cleanup`・`preserve` の手順で片付けてから実行し直す。ほかのセッションの登録なら間をおいて 1 回実行し直す。解消しなければ最終停止 3 |
   | `runner: …`・`OSError` など | 起動前の一時的な失敗か | 原因を確かめ、一時的なら 1 回実行し直す |

   **`preserve` の手順:** `with_keys.py` は要らない。

   ```bash
   uv run --project "$PARENT/tools/devenv" --locked python "$SKILL_DIR/scripts/implement_task.py" preserve --run-dir "$RUN_DIR"
   ```

   - `preserve` は、登録された試行の HEAD が依頼の `revision` と違い、どの ref からも辿れなければ `refs/agent-attempts/<run_id>/<request_id>/observed/attempt-<n>/<SHA>` に残す。結果の無い依頼として `TASK_RECORD` を保存する（`summary.verdict` は `incomplete`、stdout の `incomplete` は真）。runner の停止は確かめず、worktree の登録・`RUN_DIR`・pending は残す。`retained` に停止未確認の理由が残り、終了コードは 1。担当がまだ動いていても実行してよく、担当が commit を進めた後にやり直してもよい。
   - 読める `task.json` があるため `preserve` が `task.json exists; use cleanup` で拒否したとき（終了コード 2）は、依頼の結果が書かれているので通常の手順に従う。取り込む場合は先に `accept` を行い、`stop_unconfirmed` で止まるときは `cleanup` しない。
   - 司令塔は残った登録を外さず、`retained`（完全パスと理由）・`preserved_commits`（SHA と ref）・`TASK_RECORD` の完全パスを最終報告（止まるときは停止の報告）に書く。`observed` の ref は `sensitive_paths` の検査を経ていない（stdout の `sensitive_paths_checked` が偽）。`cleanup` に引き継いだ ref も含め、push せず、取り込む・公開する前に人が中身を確かめることも報告に書く。
   - 人が片付けるときは、runner と担当が止まっていることを確かめ、`preserve` をもう一度実行する。登録された各試行の worktree の HEAD（`git -C <worktree> rev-parse HEAD`）がどれかの ref から辿れることを `git -C <repository> for-each-ref --contains <HEAD>` で確かめる。必要な未 commit の変更は差分を保存し、`git -C <repository> worktree remove <path>` で force せずに登録を外す。本体の無い登録は上の 3 の手順で扱う。登録が残っていないことを確かめてから `RUN_DIR` と pending を消す。
   - `preserve` が扱うのは、この変更の後の `run` が作った pending があり、`runner.json` の `owner` が pending と一致する `RUN_DIR` だけである。読める `task.json` がある場合以外に拒否されたら（pending が無い古い `RUN_DIR` など）、`RUN_DIR` の完全パスと理由を報告する。人が片付けるときは、runner と担当が止まっていることを確かめ、登録された試行の HEAD がどの ref からも辿れなければ（`git -C <repository> for-each-ref --contains <HEAD>` が正常終了して出力が空）、`git -C <repository> update-ref refs/agent-attempts/manual/<RUN_DIR 名>/<request_id>/attempt-<n> <HEAD> ""` で残す。HEAD が ref に残っていることを確認できなければ登録を外さない。確認できたら、必要な未 commit の変更を差分として保存してから、force せずに登録を外す。

   **pending だけが残ったとき:** `RUN_DIR` が無ければ `preserve` の対象外である。前の依頼の終了コード 2 の出力が `launched` 真（キーが無い旧版を含む）なら、上のとおり最終停止 3 とし、pending は退避しない。それ以外は、pending の `owner` の PID が同じ `starttime` で生きているかを `/proc/<pid>/stat` で確かめる。生きていれば、その `run` が終わるまで待ち、結果と残った記録を確かめ直す。生きていないことと、その `RUN_DIR` の下に worktree の登録が無いこと（`git worktree list --porcelain`）の両方を確かめたら、司令塔がその pending だけを `<名前>.pending.json.stale-<unix 秒>` に名前を変えて退避する。削除や上書きはしない。起動前に照合する pending は `*.pending.json` だけである。退避後に実装セッションを照合し直し、ほかに停止未確認の依頼が無ければ新しい名前で実行する。PID 名前空間が違うなどで確かめられない、登録が残る、または退避できないときは、新しい依頼も引き取りもせず最終停止 3 とし、残ったパスと理由を報告する。

   `cleanup` が TASK_RECORD の保存に失敗したら、`RUN_DIR` と `task.json`・`accept.json` を残す（`rm -rf` しない）。実装セッションの空き容量・権限などの原因を確かめ、この run の範囲で直せたら、同じ `RUN_DIR` で `cleanup` を 1 回やり直す。`task.json` が残るのでやり直せる。前に外した登録は `removed_worktrees` に載らないことがあるが、ref に残した commit は記録される。直せないか、やり直しても失敗したら、連鎖と再開の照合に必要な記録を確保できないので最終停止 3 とし、完全パスを報告する。

引き取り・切り替えは `.agents/recoverable-failures.md` の「引き取りと担当の切り替え」の条件に当たるときだけ行う（`--implement` で固定した担当は引き取らず、割り当てに無い別の agent へ切り替えない）。止まった Task の後の Task・最後の全体レビュー・PR には進まない。すべての Task を取り込めたとき（引き取りの後に残りを `self` で終えたときを含む）の最後の全体レビューと PR は、`self` のときと同じ。

## 5. 検証・PR・完了

- **`verification-before-completion` と `finishing-a-development-branch` 必須。** 終了方法は PR 作成を選び、改めて選択肢を尋ねない。作業対象 root と remote を確認し、AGENTS.md の「PR の検証」に従う。正式な検証・関連テスト・CI が失敗したら `.agents/recoverable-failures.md` の (e) に従う。(e) の上限に達しても、すぐには止まらない。「上限」に従い、減った失敗・通った検査を進捗として確かめ、まだ試していない是正（原因を切り分け直した別の修正、Task の分割、条件を満たす引き取り）を評価する。原因が作業範囲の外なら同文書の V2 の条件で扱う。委任内に有効な手段が残らないか、実際の予算が尽きた場合だけ、該当する最終停止の条件と根拠を記録して止まる（無進捗・予算は 1、利用者に留保された判断は 2、V2 で他者の作業に手を加えなければ直せない場合や監査・停止を確保できない場合は 3、範囲・担当の制約は 4）。検証を省いたり軽くしたりせず、失敗した検証を成功と書かない。
  - `required_checks` がある登録先は、push 前に登録の `local_verify` がある場合だけ `tools.workspace.local_verify_argv` の argv で実行する。`verify` は再現・切り分けに使う。公開後に同じ HEAD で必須チェックの結果を確かめる。
  - `required_checks` がない登録先は、従来どおり登録の `verify` を実行する。プロファイルのあるプロジェクトでは、登録先の規則に従って差分全体を検査するプロファイルを選ぶ。
- **正式な検証・commit・push の前に、`implement_task.py isolate` で作業 worktree を採用した SHA と照合する**（「採用した SHA との照合と隔離」。PR の作成前、runner に依頼する run（引き取らずに終えたとき）は `--implement-session "$IMPLEMENT_SESSION" --git-root "$TARGET_ROOT"`、`self` の run は `--repository <作業 worktree> --adopted <司令塔が自分で作った最後の commit> --branch <branch> --git-root "$TARGET_ROOT"`、引き取った run も `self` と同じ `--repository` の形で、`--adopted` には司令塔が自分で作った最後の commit（まだ commit を作っていなければ引き取り時の `isolate --implement-session` が出した `adopted`）を使う）。PR の作成後（ループの修正 push・base の競合の取り込みの push）は `--repository` の形を使い、`--adopted` には PR の HEAD ではなくこの run が作った最後の commit（検証した SHA）を渡す（`--branch` は PR の head branch）。出力の `worktree` で検証する。push にはこの run が照合した clean HEAD の完全な SHA（`VERIFIED_SHA`）を明示する。必要なローカル工程があれば、その工程が成功した SHA を使う。今回の run で push したことを確認するたびに、その SHA を `PUSHED_SHAS` に足し、最後に push した SHA を `PUSHED_SHA` として更新する（最終報告に書く）。ループの中の修正の push（`cycle-<n>.json` に記録）と base の取り込みの push も、この一覧に入れる。他のセッションが push した SHA は入れない。
- commit 後に `git status --porcelain` が空であることと `VERIFIED_SHA` を記録する。必要なローカル工程をその HEAD で実行し、実際の argv、終了コード、所要時間、親の `tmp/agents/` のログの完全パスを記録する。`--merge` の `--checks-file` はその HEAD に結び付ける。必須チェックのみなら `commands: []`、`local_verify` があればその成功記録を渡す。
- 長時間の検証・子・CI は `monitoring-long-tasks` 必須。同期の終了を待ち、終了コードと実ログを確認する。
- worktree で明示パスのみ stage、commit する。push には照合した worktree のパス `WORKTREE`、上で記録した `VERIFIED_SHA`、`FEATURE` を別々の引数で渡す。push・PR 本文更新の成否が分からないときは、重ねて実行する前に `.agents/recoverable-failures.md` の (f) で照合する（push は `git ls-remote`、本文の更新は `gh pr view`）。

  すべての run で、5 章の最初の push（秘密検査を行う場合はその検査）の直前に `run_record.py pr-check --repo "$REPO" --base "$BASE" --base-info "$BASE_INFO" --checkout <検証した worktree>` を実行し（`BASE` は `base.json` の `branch`、上流宛ての引数は 2 章の 5 に従う）、終了コード 0 の場合だけ進み、拒否（終了コード 2）なら設定を書き換えず push せずに止まる（最終停止の条件 4、ただし `rejection.errors[].check` が `push_destination` の場合は他者の設定の可能性があるため条件 3）。

  秘密検査を要しない場合は次を実行する。

  ```bash
  uv run --project "$PARENT/tools/devenv" --locked python "$PARENT/.agents/scripts/push_verified_sha.py" \
    --checkout "$WORKTREE" --sha "$VERIFIED_SHA" --branch "$FEATURE"
  ```

  プロジェクトの規則が公開前の秘密検査を求める登録先では、次のように SHA の照合を挟む。検査にはその規則が指定する関数を使い、`<base-remote>`・`<base-branch>` に `base.json` の `remote`・`branch` を渡す（`repository-ownership` の「公開前の秘密検査」）。blog では、例の `scan_before_push <name>` を `scan_before_push_blog` に置き換える。`VERIFIED_SHA` には、上で記録した push 対象の完全な SHA を使う。

  ```bash
  SCANNED_SHA="$(scan_before_push <name> <base-remote> <base-branch>)" \
    && [[ -n "$SCANNED_SHA" && "$SCANNED_SHA" == "$VERIFIED_SHA" ]] \
    && uv run --project "$PARENT/tools/devenv" --locked python "$PARENT/.agents/scripts/push_verified_sha.py" \
      --checkout "$WORKTREE" --sha "$SCANNED_SHA" --branch "$FEATURE"
  ```

  検査に失敗したら push しない。検査が返した SHA が検証した SHA と一致しなければ push せず、照合（`isolate`）からやり直す。照合の後、検査が HEAD を読むまでの間に外部の commit が入ると、SHA の比較なしでは検査に通っても、この run が採用していない commit を push しうる。
- **PR の作成と公開の照合:** push の終了コードが 0 か、既存の読み戻しで指定 SHA の公開を確認できた場合に進む。2 章の公開条件を再確認し、`pr-create` を使う。`BASE` は `base.json` の `branch`（既定は `main`）、`FEATURE` は feature branch である。上流宛ての run は 2 章の 5「上流の branch を base に指定したとき」の引数を使う。draft にしない。helper は対象のリポジトリで、指定した head リポジトリ・head branch の PR を全状態で照合し、別のリポジトリの同名 head branch は除外する。新規作成の場合だけ GitHub 上の head リポジトリの branch と `--head-sha` の一致を確認する。一致したら既存の PR 番号（`seen_before`）と `create_attempted: true` を保存し、作成の応答の成否にかかわらず照合する。PR が見えないか、新しい PR の head SHA だけが違うときは、(f) の読み直しの範囲で反映を待つ。

  ```bash
  uv run --project "$PARENT/tools/devenv" --locked python "$SKILL_DIR/scripts/run_record.py" pr-create \
    --repo "$REPO" --base "$BASE" --base-info "$BASE_INFO" --head "$FEATURE" --head-sha "$PUSHED_SHA" \
    --title "<題名>" --body-file "<準備した本文のパス>" --output "$RECORD_SESSION/pr-create-1.json"
  ```

  - `already_exists`・`created`: 一致する open の PR の `pr.url` と `pr.number` を採用して次へ進む。作成の応答を失った後に照合できた場合も新しく作らない。
  - `outcome_unknown`: 前の出力（応答を失ったときは保存された `create_attempted: true` の記録）を `--previous` に渡し、`--output` は未使用の `pr-create-<n>.json` にして、同じ対象を照合する。上流宛てでは最初の作成と同じ `--head-repo`・`--base-info` も渡す。`create_attempted: true` なら作成は再実行しない。読み直しの上限後も不明なら、`gh api --hostname github.com` の `repos/<base リポジトリ>/pulls?head=<head リポジトリの owner>:<branch>&state=all` や Issue の linked PR も読み取る。作成されていないと確かめられなければ、二重の PR を防げないので根拠を記録して止まる（最終停止の条件 3）。作成の非 0 終了や PR が一覧に見えないことだけを未作成の根拠にせず、`--previous` を外して作成し直さない。
  - `rejected`: `rejection.errors` を読み、`rejection.next_operations` に従う。head の参照を確認できない場合は、公開先の branch・SHA と、GitHub の読み取り権限や通信を確認する。作成を試みた記録（`create_attempted: true`）があれば、`--output` に指定したパスにその記録が残っていた場合も、必ずその記録を `--previous` に渡し、未使用の `--output` で照合だけを行う。
  - `failed`: 作成を試みていない。入力・読み取りの原因を直し、前の出力を `--previous` に渡して、新しい出力先で 1 回だけやり直す。
  - `mismatch`: PR の状態・base・head と `rejection.errors` を読む。初めてのループの `start` の前まで（ループを使わない run の公開の照合も含む）は、同じリポジトリ・base・head branch の open の PR が一意に確認でき、違いが head SHA だけで、かつその SHA が `PUSHED_SHAS` にあれば `PUSHED_SHA` の記録をその SHA に直す。その SHA の正式な検証の記録が無ければ検証をやり直してから続ける。`PUSHED_SHAS` に無い SHA、base の違い、closed・merged の PR、対象を一意にできない場合は既存の PR を書き換えず、URL・観測した値・PR の作者を報告して止まる（最終停止の条件 3）。作者の login は `pr.author` を読む。ループを作り直すときの照合は下の 4 に従う。
- **PR 本文の準備は公開前に行う。** 上流宛ての run は以下の本文準備の手順・必須項目を適用せず、2 章の 5「上流の branch を base に指定したとき」の「PR 本文」に従う。

  同じリポジトリ宛ての run では、route check が `kind=workspace`（`usaturn/agent-workspace`）なら `pr-authoring` を読み、`.agents/pr-format.md` の JSON 入力から render/check した本文を上の `pr-create` の `--body-file` に渡す。本文更新は最新本文を `--existing` に渡して手書き追記を保持する。境界の拒否を全置換で回避しない。作成後の番号は取得した snapshot から結合し、保存 snapshot を extract する。追加の承認待ちは設けず、2 章の競合確認と既存の公開条件は変えない。登録プロジェクトはこの書式を適用せず、そのプロジェクトの既存手順で、以下の必須情報を本文へ残す。
  - **要点・根拠・残件:** 同 repo の `Closes #N`、変更概要、受け入れ条件ごとの検証・結果と根拠、実行した検証の HEAD、公開後に確認する CI、判断・未確認・繰越（4 章の 8 の deferred を含む）。workspace ではそれぞれ `issues`・`summary`・`checks`・`remaining` に入れ、折り畳みの外へ出す。実装・検証の途中で実際に確かめた範囲外の不具合（この Issue の作業に入れないもの）は、残件（workspace の `remaining`）に 1 件ずつ、内容・関連ファイル（`path:line`）・根拠（再現コマンド、ログの場所と行、既定の設定で起きるか、既存の手段でどう直せるか）を数行で残す。マージ後の Issue 候補の選別（5 章「`--merge` のとき」の 8）がこの欄を出典として読む。確かめていない懸念は確かめていないと書き、ログの中身や秘密情報を貼らない。未実行の確認を成功と書かず、未実施理由と次の確認方法・時期を残す。本文の HEAD は本文作成時の観測であり、修正ループ push 後の最新検証は既存の状況コメントを参照する。自動本文更新があるとは説明しない。隔離で外部の変更を残したときは、残した worktree・未 commit の変更のパス・外部の commit・重なったパス（`overlapping_paths`。重なった ignore されたパスを含む）・保全した ref も本文に残す（「Task の実装を runner の担当に依頼する」の 3）。
  - **設計判断・実行記録:** 以下は workspace では `details` に集め、「設計判断・実行記録」の折り畳みに置く。**Spec の決定と理由、実行方式と理由**、作業時間と主要 Task 別内訳を残す。設計レビュー・Spec レビューの有効／無効と結果は区別し、無効ならそれぞれ「無効（`--design-review` なし）」「無効（`--spec-review` なし）」と書く。有効なら指定した担当、`self` か外部か、外部なら runner が観測した agent・モデル、指摘の件数、重要な採否と理由を残し、設計レビューは `verdict`、元の失敗と `rerequest` の有無と理由、Spec レビューは回数、元の失敗、`repair`・`retry`・`rerequest` の有無と理由も書く。fallback が動いた場合は指定した担当・実際の担当の両方と fallback の発生を記す。builder check（brainstorming）を行ったなら結果を Spec レビューと分け、行っていないレビューを実施済み・問題なしと書かない。Plan の実装の担当が `self` 以外なら、割り当て（設定・`--implement`）、runner が観測した agent・モデル、Task ごとの依頼回数と所要時間も残す。引き継いだときは、前回の実行記録の URL、worktree、branch、HEAD SHA、`BASE`、`git status` が空だったこと、remote branch・open PR・claim が無いこと、fast-forward の前後の SHA（連鎖で引き継いだときは、fast-forward をしなかったこと、`selected.chain` の各 TASK_RECORD の絶対パス・Task 名・`revision` → `commit`、連鎖の commit の一覧、連鎖の起点（最初の `revision`）と今の `origin/<BASE>` の SHA、使った Spec・Plan のパスと根拠（見つからなかったときは見た候補と足りなかった根拠）、Task ごとの状態（取り込み済み・完了・この run で依頼）、やり直さなかった工程とレビュー。連鎖が空の再開では、使った Spec・Plan のパスと根拠（前回の run のセッションの `documents.json` の完全パス、または絞り込みと利用者の確認の記録）、`stop` の門で反映した利用者の判断、Task ごとの状態、やり直さなかった工程とレビュー）、複数候補なら選んだ候補と落とした候補・理由も残す。

    Plan の指摘で Spec が変わった回は、「Plan のレビュー」の 7 の工程別の結果と理由・未確認の範囲を PR 本文にも書く。Plan レビューの有効／無効は 1 章の `--plan-review` の記録の書き方に従う。新しい依頼も引き継いだ記録の続きも無い未指定の run は「Plan レビュー: 無効（`--plan-review` なし）」、指定せずに記録を引き継いだ run は今回の指定が無いことと記録の内容を分けて書く。実施したレビューは、指定した担当、`self` か外部か、外部なら runner が観測した agent・モデル（fallback が動いた場合はそのことも）、回数、指摘の件数と重要な採否・理由を残す。見送った場合は理由を書き、レビュー済みとはしない。`unreviewed_reflection` が真なら、最終の修正を担当が見ていない事実と司令塔の確認を分けて書く。`status` の `pair_matches` が偽なら、別の Spec の組に対するレビューまたは見送りであったことを明記する。

    `base.json` の `branch`・`sha`・`source` を残す。`adopt` が `skipped_no_resources`、または欠落・未記録を挟んで古い記録の `base.json` と照合した `match` なら、4 章の「base の解決（一般 Issue）」に従い、その `state`、理由、根拠（欠落・未記録の session、資源を確認した場合はその結果と除外した自分の claim、参照した古い `base.json`）も残す。AGENTS.md とプロジェクト規則の worktree の起点を読み替えたときは、そのことも書く（3 章）。会話の中の自然文で再開してオプションを引き継いだときは、1 章の「会話の中の自然文による再開」の「記録」に従い、そのことと根拠を 1 行で書く。
- 上流宛ての run の CI の扱いは 2 章の 5「上流の branch を base に指定したとき」の「終端」に従う。それ以外では、`ci_required = true` の登録先は **CI green を確認してから完了**。`required_checks` がある場合には、公開した PR の `gh pr view "$PR_URL" --json headRefOid,statusCheckRollup` の同じ応答を使い、`tools.workspace.evaluate_required_checks(rollup, required, head=PUSHED_SHA, observed_head=headRefOid)` の `state` が `success` になったことも確かめる。`waiting`（未観測を含む）は読み直し、`failed`・`invalid` は原因を調べる。`head_mismatch` なら公開時の SHA を照合し直す。`--merge` のときは PR の作成後に CI を待たず、ループに進む（マージの前に `finalize.py` が CI green を確かめ、実行中なら `wait_for: ci` で待つ）。`ci_required = false` の CI 免除をほかの登録先に適用しない。`--merge` のときの `finalize.py` によるマージを除き、マージ・タグ・リリース・デプロイ・プロビジョニングは行わない。admin マージ・auto-merge・force push・branch の削除はどの場合も行わない。
- ボード子の結果記録と claim 解放は、`planning-parallel-issues` の `references/session-workflow.md`（「継続・公開・解放」）および `references/github-operations.md`（「固定 ref による claim のプロトコル」）に従い、自身の保存した `CLAIM_SHA` だけを扱う。通常の終端では PR 作成と必要な CI（`ci_required = true` の登録先は CI green）を確認し、投稿直前に自分の `CLAIM_SHA` の所有を確かめたうえで、実行記録コメント（PR・状況・残作業）を子へ投稿して確認した後に解放する（同じ内容の別状況コメントは追加しない）。`--merge` のときは、作り直しを含むループ全体が終わってから、自分の `CLAIM_SHA` の所有を確かめ、実行記録および既存のループの状況コメントを確認して解放する。途中停止時は、**自分の `CLAIM_SHA` を依然として保持している場合だけ**（投稿直前にも所有を確認する）停止の実行記録を確認した後に解放する。`binding`/`ledger` 欠落で投稿できないとき、または `run_record.py post` が `failed` を返したときは、下の「実行記録の投稿」の 3 の実行し直しの例外を除いて `post` を再実行・再帰実行しない。どの実行し直しでも、実行し直す直前に自分の `CLAIM_SHA` の所有を確かめる。`post` が `failed` を返したときは、短い状況コメントを試す前に `.agents/recoverable-failures.md` の (f) の `run_record.py post` の分け方に従う（秘密の検査の失敗は下の 5 の手順で修復・再検査を評価し、実行し直しの失敗後も秘密の検査の問題が残るか再検査できない場合は状況コメントを投稿せず、claim を解放せずに未解放の ref を報告する。`stop_stage` の例外と、書き込み前の確認（`stage: binding`・`budget`）の例外を使える間は、照合・状況コメント・解放に進まない。`binding`・`budget` の失敗を直せないか、その枠を使った後に再び `binding`・`budget` で失敗したときは、`comment.md` の照合を行わず、下の `binding`/`ledger` 欠落のときと同じ短い状況コメントの手順に進む。(f) の「それ以外の `failed`」に当たるときは、信頼できる作者で本文が `comment.md` と一致するコメントを読み取りだけで探し、見つかれば投稿済みとして扱い、状況コメントを足さずに自分の `CLAIM_SHA` の所有を確かめたうえで claim を解放する。照合の読み取り自体が失敗したときは (f) のとおり間をおいて照合をやり直し、分からないまま状況コメントを重ねない。上限後も読めなければ状況コメントを投稿せず、claim も解放せずに未解放の ref とローカル記録を報告する）。`binding`/`ledger` 欠落または読み取りに成功した照合でも見つからなかったときは、自分の `CLAIM_SHA` の所有を確かめたうえで PR 作成済み／停止状況と残作業を伝える短い状況コメントを 1 回だけ試み、その投稿を読み戻して確認できた場合だけ自分の SHA を解放する。状況コメントも公開・確認できない場合は安全条件を緩めて解放せず、未解放の ref とローカル記録を明示して報告する（実行記録の `failed` は主結果と分けて報告し、残存 ref を古さで横取り可能にしない）。なお、**ボード子で claim を取得する前の停止や、取得後に remote ref が別 SHA へ変わって失権した場合（claim 非所有の停止）は、子への書き込み（`run_record.py post` および状況コメントの投稿を含む）を行わず、他者 SHA を削除せずにローカルの停止結果のみ報告する**。
- 完了時は Herdr task を completed にする。ペイン名は 3 章の観測した状態に従う（PR 作成だけでは `END` にしない）。PR URL、検証結果、worktree/branch、push した SHA（`PUSHED_SHA`）、実在する Spec/Plan・残存ログ（runner の出力先と残したパスを含む）の絶対パス、所要時間、ペイン名の更新結果を報告する。該当する run では、マージ後の作業（5 章「`--merge` のとき」の 8）の結果も報告する。隔離で外部の変更を残したときは、残した worktree・未 commit の変更のパス・外部の commit・重なったパス（`overlapping_paths`。重なった ignore されたパスを含む）・保全した ref も報告する。連鎖で引き継いだ run では、引き継ぎの根拠にした TASK_RECORD の絶対パスと連鎖の commit の一覧も報告する。連鎖が空の再開の run では、引き継ぎの根拠にした前回の run のセッションの `documents.json`（または利用者の確認の記録）の完全パスも報告する。再開の照合で前回の Spec・Plan を使わずに作り直したときは（「記録の食い違い」）、見た記録・候補と使わなかった理由も報告する。Plan レビューを見送った run と、前回までの見送りを引き継いで実装へ進んだ run では、「Plan のレビュー」の 10 のとおり見送りも報告する。

  最終報告には `base.json` の `branch`・`sha`・`source` も書く。`adopt` が `skipped_no_resources`、または欠落・未記録を挟んで古い記録の `base.json` と照合した `match` なら、4 章の「base の解決（一般 Issue）」に従い、その `state`、理由、根拠（欠落・未記録の session、資源を確認した場合はその結果と除外した自分の claim、参照した古い `base.json`）も報告する。会話の中の自然文で再開してオプションを引き継いだときは、1 章の「会話の中の自然文による再開」の「記録」に従い、そのことと根拠を最終報告に 1 行で書く。

### 実行記録の投稿（各終了経路）

終端は、PR 作成で run を終えるとき、最終停止したとき、`--merge` のループ全体が終わったときだけ。ループの run を作り直す途中、CI 待ち・mergeable 計算中・工程区切り・待機は終端ではなく、投稿しない。run ごとに 1 回だけ、新しいコメントを投稿する（既存コメントを編集しない）。

1. **ledger を閉じる:** ループの run の記録とサイクル数の確認（下の 6）を先に済ませる（`loop-chain` は失敗を ledger に追記するので、`end` より前に行う）。続けて、ledger の状態を `show` で読む。

   ```bash
   uv run --project "$PARENT/tools/devenv" --locked python \
     "$PARENT/.agents/scripts/issue_budget.py" show --ledger "$LEDGER"
   ```

   終了コード 0 で `state` が `ended` なら、既に閉じているので `end` を重ねない。`ended` でなければ、次の `mark` で閉じ、終了コード 0 を確かめてから、もう一度 `show` で `state: ended` を確かめる。

   ```bash
   uv run --project "$PARENT/tools/devenv" --locked python \
     "$PARENT/.agents/scripts/issue_budget.py" mark --ledger "$LEDGER" --event end --reason "<終了理由>"
   ```

   `state: ended` を確かめてから 2・3 に進む。`mark` と `post` を `;` などでつないで、閉じる操作が失敗した後に無条件で `post` を実行しない。`show`・`mark` が失敗したら、原因（helper のパスや引数の誤りなど）を直して実行し直す。ledger が無い、または壊れていて直せないときは、5 のとおり `post` を実行せず、`failed` とその理由を報告する。`end` の後に ledger へ追記しない。閉じた後の修復・実行し直しの経緯は、各試行の出力と最終報告に残し、閉じた ledger に `failure` などを足さない。ledger を手で書き直さず、作り直さない。
2. **request を書く:** `$RECORD_OUT` の外の存在しない JSON パス `"$RECORD_REQUEST"` に、次のキーだけを持つ 1 つの object を書く。
   - `target`: `TARGET_STATE` の絶対パス（再開で `previous_target` があるときは前 run の state）
   - `repository`・`number`: `resolve_issue.py` の `repo`・`number`
   - `ledger`: `LEDGER` の絶対パス
   - `runtime`: 司令塔のランタイムの小文字の名前（`--controller-runtime` と同じ値。例: `claude-code`・`pi`・`agy`）。`model`: 2 章の 2 で保持した値（`check-options` の出力の `controller.model`、`merge` が `null` の run は `controller_runtimes.py resolve` の `model`）。未観測の値（`<runtime>-unobserved`）もそのまま書き、推測で置き換えない。値を得る前に止まったときは、得られた現在の値か `<runtime>-unobserved` を書く
   - `session`: ランタイムのセッション ID。Claude Code では `CLAUDE_CODE_SESSION_ID` の値を書く。取れなければ `null`。`post` はこの ID でセッション記録を探し、run の期間内の司令塔のトークン数を読み取る。司令塔はトークン数を計算して request に書かない
   - `outcome`: `pr_created`・`merged`・`stopped`
   - `tasks`: 計測した主要 Task/phase の `{"name": ..., "minutes": ...}` の配列。`TASK_RECORD` の依頼回数・担当の所要時間はここへ足さず、能動時間に二重加算しない。会話の中の自然文で再開してオプションを引き継いだときは、1 章の「会話の中の自然文による再開」の「記録」にある文の形と実測時間で 1 件を加える。この run で Plan レビューを見送ったときは、「Plan のレビュー」の 10 の形で 1 件を加える。
   - `stops`: 停止の `{"reason": ..., "kind": "expected" | "unexpected", "stage": ...}` の配列（停止が無ければ空）。`stage` は `.agents/issue-format.md` の 6 章「停止の段階」の表から、止まった工程に対応する値を選ぶ。`stage` が欠けているか `null` の停止があると、`post` は GitHub を読み書きする前に `failed`（`rejection.kind: stop_stage`）を返す
   - `resumes`: 4 章の準備で数えた累計。`review_cycles`: `loop-chain` の `cycles_used`（整数。作り直した run を含むサイクルの合計）。ループが無ければ `null`。終端にできず連鎖に記録できない run があるときは、ledger を閉じる前に `loop-chain-status --current-run <run_dir>` で観測した合計を使い、観測値であることを報告する。合計を取得できなければ `null` とし、取得不能の理由を最終報告に書く
   - `pr`: PR が存在するとき（作成済みで未マージの停止を含む）はその URL、存在しない・観測できないときは `null`。`pr_created`・`merged` は URL が必須
3. **post:** 出力先はまだ存在しないパスにする。`post` は原則 1 回だけ実行する。例外は次の 3 つで、それぞれ同じ run で 1 回までとし、別々に数える。実行し直すときは前の出力を残し、次の番号の出力先（`$RECORD_OUT/attempt-<n+1>`）を `--output-dir` に渡す。それ以外の再実行や再帰実行はしない。
   - **`rejection.kind: stop_stage`（`stage: compose`）:** `rejection.errors` の `location` と `rejection.next_operations` を読み、2 の `stops` の規則に従って各停止に `stage` を足す。`RECORD_OUT` の外に新しい request を書き、そのパスを `--request` に渡して 1 回だけ実行し直す。
   - **秘密の検査（`stage: scan`）:** 5 の手順で失敗の原因を修復できたときだけ、1 回実行し直す。
   - **書き込み前の確認（`stage: binding`・`stage: budget`）:** 保存された `result.json` で `status: failed` かつ `stage` が `binding` または `budget` と確かめられた失敗が対象である。この 2 段階は GitHub の読み書きの前なので、書き込みは起きていない。`failed` という値だけ、エラー文の部分一致、`result.json` が無い・読めない（段階が分からない）実行には使わない。
     - **回数:** `binding`・`budget` を合わせて同じ run で 1 回まで。上の 2 つの例外とは別に数える。request・出力先・失敗の段階を変えても、この枠は戻らない。
     - **適用範囲:** issue-to-pr の入口から始め、この章の手順で司令塔が行う終了時の投稿（通常の run・再開の run・ボード子）だけ。`issue-followup-after-merge` が同スキルの手順で行う投稿には広げない。
     - **`binding`:** 開始時に確定した対象（`resolve_issue.py` の `repo`・`number`）と、残っている元の binding（`TARGET_STATE`。再開で採用した `previous_target` を含む）を確かめる。元の binding が残り、request の `target`・`repository`・`number` の参照や転記の誤りだと確かめられるときだけ、request を直す。壊れた binding に request を合わせて対象を変えない。元の binding が上書き・消失で確かめられないときは、手書きや終了時の `inspect` のやり直しで作り直さず、実行し直さない。
     - **`budget`:** `error` を読んで原因を決める。ledger が閉じていないだけなら、上の 1 の手順で閉じる。それ以外の原因（request の `ledger` のパスの誤りなど）は、その原因を直す。無条件に `end` を足さない。ledger を手で書き直さず、作り直さず、計測値を変えない。
     - **実行し直す前:** 失敗した段階によらず、request と元の binding の対応と、ledger の終了状態（1 の `show` の `state: ended`）の両方を確かめ、分かっている不備をまとめて直す。
     - **request の扱い:** 失敗した試行の出力と、各試行に渡した request の内容は消さず、書き換えない。request を直すときは、直前の試行に渡した request を元に直したものを、`RECORD_OUT` の外の未使用のパス（例: `$RECORD_SESSION/request.attempt-<n+1>.json`）に書き、そのパスを `--request` に渡す。既にあるファイルには書かない。再開の判定・base の照合・Issue 候補の起票は、セッション直下の `request.json`（`RECORD_REQUEST`）で対象と ledger を照合する。その `target`・`repository`・`number`・`ledger` が元の対象・binding・ledger と合っていれば動かさない。合っていないときだけ、そのファイルを未使用の名前（例: `$RECORD_SESSION/request.superseded-<n>.json`）へ `mv` で名前を変えて残し、直した request の写しを `"$RECORD_REQUEST"` に置く。request を直さない復旧（ledger を閉じるだけ）では、同じ request を渡し、request のファイルは動かさない。
     - **実行し直した後:** 同じ run の対象・ledger・実際の outcome は変えない。返った `status`・`stage` に従う。`failed` なら、まだ使っていない上の 2 つの例外か、`.agents/recoverable-failures.md` の (f) の「それ以外の `failed`」に進む。再び `binding`・`budget` なら、5 の「書き込み前の確認で失敗し、実行し直せない場合」に進む。

   ボード子では、どの実行し直しでも直前に自分の `CLAIM_SHA` の所有を確かめる。以下は初回のコマンド。

   ```bash
   uv run --project "$PARENT/tools/devenv" --locked python "$SKILL_DIR/scripts/run_record.py" post \
     --request "$RECORD_REQUEST" --output-dir "$RECORD_OUT/attempt-1"
   ```

4. **終端ごとの outcome:**
   - 上流宛ての PR の作成後: 2 章の 5「上流の branch を base に指定したとき」の「終端」に従い、CI を待たずに `pr_created` で 1 回投稿する。
   - `--merge` なし（上流宛てを除く）: PR を作成し、上の規則で `ci_required` と `required_checks` に応じた成功を確認した後に `pr_created` で 1 回投稿する。CI の実行中は投稿しない。
   - `--merge`: PR の作成時には投稿しない。ループを作り直して続ける間は投稿せず、ループ全体の終端で 1 回だけ投稿する。`no_fix_needed` でマージ済みなら `merged`。マージ後の後続処理（Issue の更新など）で失敗したときも `merged` とし、`stops` にその失敗を残す。未マージの `cycle_limit`・ループの停止・エラー・予算上限は `stopped` とし、作成済みの PR URL を `pr` に残す。
   - その他の停止: 未マージなら `stopped`、マージ済みなら `merged` とし、後続処理の失敗を `stops` に残す。停止の分類（3 章）を `kind` に使う。ただし、ボード子で自分の `CLAIM_SHA` を保持していない停止（claim 取得前の停止および取得後の失権）では、GitHub へ書き込まないため `post` を実行せず、短い状況コメントも投稿しない（4 章の `ledger` があれば `end` で閉じてローカルの停止状態のみ報告する）。
5. **結果の扱い:** stdout と `result.json` の `status` を読む。`posted`・`already_posted` は `url` を最終報告に書く（`already_posted` は既存コメントの URL）。`record.json`・`comment.md` は URL を記録した後に削除してよい。`result.json` は報告の後も消さない（再開の run が、前回の実行記録を投稿したセッションを見つけるのに使う。「実行記録の準備」の「前回の run のセッション」）。`failed` は `stage` と `rejection` を読み、3 の実行し直しの例外を使えなければ、記録を消さず、`error` と `paths` の完全パスを最終報告に書く。実行し直した結果もその `status` で判断し、`failed` ならまだ使っていない例外に当たるかを確認する。投稿に失敗した run は記録自体が無いので、失敗を `stops` に足した記録を作らない。投稿の失敗で PR 作成・マージ・停止の主結果を変えず、成功と偽らない。binding か ledger が無いときは post を実行せず、`failed` とその理由（準備できない対象/計測）を報告する。ボード子で自分の `CLAIM_SHA` を保持している場合は、投稿前に所有を確認したうえで実行記録の投稿確認（または投稿不可時の 1 回限りの短い状況コメントの読み戻し確認）の後に 5 章のとおり自分の SHA を解放し、どちらも公開・確認できない場合は解放せず未解放 ref を報告する。claim 取得前の停止または失権時は `post` も状況コメントも投稿せず、ref に触れずにローカル記録・停止理由を報告する（扱いは「停止時の報告」に従う）。
   - **秘密の検査で失敗した場合（`failed` かつ `stage: scan`）:** POST より前の失敗なので、失敗した実行の記録を保全し、次の是正ができた場合だけ次の番号の出力先で `post` を 1 回実行し直す。投稿前の既存コメントの照合と Gitleaks の検査は helper が再び行う。ボード子はこの実行の直前にも自分の `CLAIM_SHA` の所有を確かめる。
     - `rejection.kind: unavailable`: Gitleaks の起動不能・期限切れなどの原因（PATH、一時領域の容量、一時的な負荷など）を確かめて直す。Dev Container に Gitleaks を再導入しない（AGENTS.md）。
     - `rejection.kind: detected`: `rejection.errors` の `location` で、この run の request の検出箇所（`tasks[i].name`・`stops[i].reason`）を確かめる。helper は同じ設定で欄ごとに隔離して検査し、欄の位置を返す。秘密の値・断片は表示・転記しない。request の文が出所なら、その文から秘密を除いて `RECORD_OUT` の外に新しい request を書き、そのパスを `--request` に渡す。出所を特定できない、request の外（Issue の本文など）にある、再検査でも検出された場合は投稿せずに止まる（最終停止の条件 3）。
     - `.agents/recoverable-failures.md` の「優先の順」に従い、「どの分類でも止まるもの」の秘密情報の疑いの行を適用する。検査を省いたり緩めたりしない。
     - 是正できないか実行し直しが失敗したときは、秘密の検査を理由にそれ以上 `post` を実行しない。秘密の検査の問題が残るか再検査できない場合は、最終停止の条件 3 として状況コメントを投稿しない。この場合、ボード子は claim を解放せず、未解放の ref とローカル記録を報告する。一方、実行し直しが検査を通った後の投稿失敗なら、(f) の読み取りで投稿済みかを照合する。成功を確認できないまま書き込みを重ねない。
   - **書き込み前の確認で失敗し、実行し直せない場合（`failed` かつ `stage: binding`・`budget`）:** 原因を直せない、元の binding を確かめられない、または 3 の枠を使った後に再び `binding`・`budget` で失敗したときも、書き込み前の失敗として扱う。この段階の `result.json` は `paths.record`・`paths.comment` が `null` になり得る。`comment.md` が無く、書き込みも起きていないので、`.agents/recoverable-failures.md` の (f) の「それ以外の `failed`」の本文の照合は行わない。記録を消さず、`error` と残っているパスを最終報告に書き、binding か ledger が無いときと同じ既存の終了処理に進む（ボード子は、自分の `CLAIM_SHA` の所有を確かめたうえで短い状況コメントを 1 回だけ試み、読み戻して確認できたときだけ解放する）。状況コメントを実行記録の復旧とは数えない。前の試行で出た秘密の検査の問題が未解消か、再検査で解消を確かめられていないときは、直近の失敗の段階によらず、上の秘密の検査の規則（状況コメントを投稿しない、claim を解放しない）を優先する。

### `--merge` のとき: PR の作成後のループ

1. **始めない場合:** 2 章の 5 で上流の base を指定した run は、ループを始めない。この節を使わず、`--merge` が無い run と同じく PR の作成で終える。ここで改めて判断しない。
2. `HERDR_ENV=1` のとき Herdr のタスクを変える: `herdr-agent-task set "PR #$PR_NUMBER レビュー・マージ"`。ペイン名は Issue の識別を維持する。`start` に解決済みの `--issue-number "$NUMBER"` を渡し、`PR#<PR番号>` に上書きさせない。これは Issue 起点を示す内部コンテキストで、利用者指定の `loop_args` には追加せず別引数にする。
3. **親の main worktree の** `.agents/skills/pr-review-fix-loop/SKILL.md` をファイルとして読む。このセッションが司令塔である。
4. **親の main worktree の** `loop.py` で `start` を実行する。feature worktree の `loop.py` は使わない（`loop.py` は置き場所から `tool_root` を決め、レビュアーはそこのスキルを読む。PR で変更中のスキルでレビューさせない）。`start` の前に `gh pr view <PR> --repo "$REPO" --json number,url,state,baseRefName,headRefName,headRefOid,isCrossRepository` を読み、委任された PR と同じリポジトリ・PR・base・head branch で open であることを確かめる。初回は 5 章の「PR の作成と公開の照合」に従う。作り直すときは、「採用した SHA との照合と隔離」のとおり、PR の HEAD がこの issue-to-pr の run が最後に push した `PUSHED_SHA` と一致することを確かめる。`PUSHED_SHAS` の古い SHA を指していれば反映の遅れとして (f) の読み直しの範囲で待つが、作り直しでは古い SHA に合わせない。この run の push で説明できない HEAD（別のセッションの push・force push など）は採用しない。読み直しても照合できなければ、URL・PR の作者・観測した値・この run の push の SHA の一覧を記録し、最終停止の条件 3 として止まる。

   作り直しで照合した `PUSHED_SHA` は新しい run の開始時の `ADOPTED_HEAD` として保持する。新しい run の各 `cycle-begin` が返す `head` が、その時点の `PUSHED_SHA`（最初は `ADOPTED_HEAD`、修正の push の後は更新後の値）と一致した場合だけレビュー・計画へ進む。一致しなければ後続の操作をせず `finish --abort` で終え、6 とこの照合をやり直す。ループ内の `head_moved` の判定は変えない。

   `--controller-model` には、初回は 2 章の 2 の `check-options` の出力の `controller.model` を、作り直しでは前の run の `run.json` の `controller.model` を渡す（未観測の値もそのまま渡し、モデルを取り直さない）。`--controller-runtime` も同じ run の値を渡す。

   ```bash
   uv run --project "$PARENT/tools/devenv" --locked python \
     "$PARENT/.agents/skills/pr-review-fix-loop/scripts/loop.py" start "$PR_URL" \
     --controller-runtime "<ランタイム>" --controller-model "<check-options または前の run の controller.model>" \
     --issue-number "$NUMBER" --merge-into "$BASE" \
     <loop_args の各要素>
   ```

   `--merge-into "$BASE"` は、`--issue-number` と同じく issue-to-pr だけが渡す内部の文脈で、`loop_args` には足さない。`start` は PR の base が `BASE` と違えば拒否し、一致すれば run のディレクトリに照合先の記録 `merge-target.json` を書く。finalize はこの記録で、マージの前後に base を照合する。作り直し（6 の「新しい run」）と base の取り込みの `start` にも、同じ `--merge-into "$BASE"` を渡す。

   `start` の出力の `merge_into` が `BASE` と一致することを、`cycle-begin` の前に確かめる（作り直し・base の取り込みの `start` も同じ）。違えば（`null` を含む）、その run を `finish --abort` で閉じ（`loop-chain` に記録しない）、`--merge-into "$BASE"` を付けて始め直す。

5. サイクルは、pr-review-fix-loop の SKILL.md の「サイクル」「終わり方」「止まったとき」「監視」に従う。対応 PR のマージ成功を確認した時点と、障害で中断する時点で、3 章の終了状態も適用する。ループの `run.json.herdr_pane` は start 時点の結果なので、終了時の更新結果は別に報告する。
   - レビュアーが Pi のランチャーの起動前の設定不足で止まると、ループの `next` が `repair` になることがある。利用者に確認せずに実行し、ループの後の工程（計画・修正・再レビュー・マージの判断・Issue の更新）をそのまま続ける（`--merge` の無い run はループを使わないので、自動マージもしない）。`repair` は `setup_pi_superagents.zsh` で全ランチャーの tier 設定を上書きしうる。最終報告には、`run.json` の `repairs` の修復の内容と、tier 設定を置き直したときは既存スクリプトが差分のあった設定を `.bak.<日時>` に退避したこと、修復できなかった担当の `next_action` を書く（pr-review-fix-loop の SKILL.md の「最終報告」）。
6. **ループの終了を受けて続けるか決める:** `stopped`（`finish --abort` を含む）やループのエラーは、issue-to-pr の最終停止と同じではない。司令塔は `.agents/recoverable-failures.md` の「拒否と run の終了の区別」に従い、ループの `stage`・`reason`・`next` と実際の状態を照合して原因を確かめる。ループ内の正規の操作で続けられる間はその手順に戻る。新しい run が必要なときは、`head_moved`、全レビュアーが失敗した形式の原因、runner の設定誤り、`resources` の停止未確認、一時的な API 障害などについて、原因の解消・停止・成果の保全を確かめる。利用者の中止・禁止や、人の認証・承認が必要な場合は作り直さない（最終停止の条件 4・2）。
   - **終端を確認して記録する:** 各ループの run が `finish` で `ended`、または停止を確認した `recover --operator-confirmed-stopped` で `ended`（保存済みの `result` がある）か `abandoned`（`result: null`）になったら、ループの `status --run` の JSON を保存して `loop-chain` をその run ID につき 1 回だけ実行する。状態・ロック・実効の `result` は `status --run` で確認する。自分の run がロックを持ったままか終端でない場合は記録も作り直しもしない。`loop-chain` が終了コード 2 を返したら `rejection` と `next_operations` を読み、原因を確かめる。ループが終端でなければ `finish`・`recover` など正規の手順で停止を確かめる。停止を確かめられなければ保全して最終停止の条件 3 とする。ほかの run のロックは消さない。

     `LOOP_RUN_DIR` は終わった run の完全パス、`LOOP_STATUS_FILE` はその run のために用意した `RECORD_SESSION` 内の新しい保存先とする。`status` の終了コードを確かめ、取得できた JSON を使う。`MIN_REMAINING_MINUTES` は、次のサイクルのレビューの期限（`run.json` の `options.template` が指す agent-runner の設定の `[roles.inspect]` の `deadline_seconds` を分に換算）に、計画・修正の 15 分と、この run の登録に応じた検証時間を足した分数とする。`required_checks` がある場合は、`local_verify` の実測時間（指定なしなら 0）と同じ PR の必須チェックの経過時間を使う。時刻の照合は `base-conflict.md` 3 節に従う。期限や正式な検証の所要時間を読めず見込みを出せない場合だけ、読めなかった項目と理由を記録し、既定の 60 分を使う。

     ```bash
     uv run --project "$PARENT/tools/devenv" --locked python \
       "$PARENT/.agents/skills/pr-review-fix-loop/scripts/loop.py" status --run "$LOOP_RUN_DIR" > "$LOOP_STATUS_FILE"
     uv run --project "$PARENT/tools/devenv" --locked python "$SKILL_DIR/scripts/run_record.py" loop-chain \
       --chain "$LOOP_CHAIN" --ledger "$LEDGER" --run-dir "$LOOP_RUN_DIR" \
       --status-file "$LOOP_STATUS_FILE" --signature "loop:review:head_moved" \
       --min-remaining-minutes "$MIN_REMAINING_MINUTES"
     ```

     `--signature` は `stopped`・エラー・`abandoned` を失敗として数えるとき必須とし、失敗ごとに「上限」の有限の分類（例 `loop:review:all_reviewers_failed`、`loop:recover:interrupted_review`）を使う。失敗でない `no_fix_needed`・`fixes_pushed` では省略できる。`recover` の出力があれば `--recover-output <保存先>` で渡す。helper は `lock_released: true` と `status` との run ID・`state` の一致を確認し、回収時の `result` は `status` の `original_result`（マージ後の `reconcile` が無ければ `result`）と照合する。連鎖のサイクル数とマージの判定には `status` の実効の `result` を使う。終わった run の開始時に実際に適用した是正は `--applied-means`（最初の run は無し）、次に試す候補は `--next-means` に分けて渡す（改行は helper が空白に置き換える）。次の候補は適用済みの是正に数えない。今の run の結果と是正、同じ失敗の回数、予算、サイクルの合計は、作り直しても同じ `LEDGER`・`LOOP_CHAIN` のまま引き継ぐ。`loop-chain` は `status --run` の `launch`（起動の状態）も連鎖に写し、連鎖の最初の `launch` を持つ記録と起動の ID が違う、または前の記録の run を引き継いでいない run は `launch_mismatch` で拒否する（連鎖は書き換えない）。
   - **拒否した保存済みの成果を同じ HEAD の計画に渡さない:** 実効の `result` でマージ済みならこの確認は不要。未マージなら、終わった run の最後の `cycle-<n>.json` で `verdict: rejected` になったレビュアーを調べる（再実行前の拒否は `review.rerun.replaced` も参照する）。理由・段階や終了コードで絞らず、記録された成果のパスを確認する。パスが無ければ、拒否された payload や候補一覧の ID だけを根拠にせず、runner が記録した実担当・試行と [review-findings.md](../../review-findings.md) の保存名の規則から探す。作り直す HEAD は直近の `PUSHED_SHA` とし、`findings/*-<HEAD 先頭 12 文字>.json` と対応する本文が残っているか、候補一覧の完全な `reviewed_head` も照合する。`cycle-begin` の `reuse` が保存先の対を拒否した場合も、その対が同じ HEAD のまま残るかを確認する。
     拒否された成果の対が作り直す HEAD のまま残っていれば、`restart` が真でも同じ HEAD では作り直さず、成果を変更・削除せず保全する。下の base の取り込みの条件を満たす場合は取り込みへ進める。同じ HEAD で作り直すしかない場合は、その保存成果を計画の入力から外すか照合し直す正規の経路がないため、最終停止の条件 5 とし、保全した成果・検査の全エラー・閉じた操作・後続で足すべき操作を記録する。この run が新しい commit を push して HEAD が進んでいれば、前の HEAD の成果は再利用の対象外なので、この条件では止めない。成果を避けるためだけの commit は作らない。
   - **作り直しの判定:** `cycles_used`・`max_cycles`・`budget`・`runs` と `restart`・`blockers` を読む。`merged` なら作り直さず 8 のマージ後の処理へ進む。`restart` が偽なら、`cycle_limit` は最終停止の条件 1 として上限と残りを記録する。`budget` は残り時間が上の見込みに満たない場合の条件 1 とし、見込み・残り時間・見込みの根拠を記録する。`lock_held` は `status <PR>` で所有者を確かめて待ち、解消しなければ条件 3 とする。ロック解消を確認した場合も、同じ run を記録し直さず、残り予算・上限と作り直し前の照合を改めて確かめる。
   - `restart` が真でも原因が復旧できたとはみなさない。`same_failure.mechanical_retry_exhausted` が真なら、`same_failure.history` の適用済みの是正と結果を読み、次の是正が原因・変更する入力や手順・再検証の点で前と違うかを「上限」に従って評価する。文言だけ変えたものは別の是正とせず、起動前の照合で止まって適用されなかった候補は試したものに数えない。同じ是正しか残らなければ最終停止の条件 1 とする。
   - **base と競合した場合:** [base-conflict.md](../pr-review-fix-loop/references/base-conflict.md) の 1 節の条件に当たる場合だけ、その手順で取り込む。取り込み前に上の作り直しの判定と、同文書の取り込み回数・3 節の予算の確認を行う。上限に達したか予算が見込みに足りなければ取り込まず、根拠を記録して止まる。取り込んだ場合は HEAD が変わるので、前の HEAD で拒否された成果を理由に止めない。検証・push を済ませ、`--base-merge` にその merge commit の完全な SHA を渡して新しい run を始める。`--base-merge` の 1 サイクル目では保存済みの成果を再利用しない。この新しい run の `start` にも、下の「新しい run」と同じく `--launch-from <前の run の run_dir>` と `--merge-into "$BASE"` を渡す（base-conflict.md の「最初の run と同じオプション」より、issue-to-pr ではこの項目を優先する）。`start` の直後、`cycle-begin` の前に `loop-chain-status --current-run <新しい run_dir>` を実行し、`launch_mismatch` で拒否されたら、その run を `finish --abort` で閉じ、連鎖の最後の run の `run_dir` を `--launch-from` に渡して始め直す（下の「新しい run」と同じ。閉じた run は `loop-chain` に記録しない）。
   - **新しい run:** 作り直す前に、終わった run の最後のサイクルの番号 `n`（`status --run` の `cycles` の最後）から `<run_dir>/cycle-<n>.finalize.json` とその隣の `.attempts.json` を読む（終わった run の `status` は `finalize_result_file` を返さない）。結果が `kind: post_unknown` で `cause` が `not_found`・`read_failed` のとき、または試行の記録に `post` があって結果に `comment` が無いときは、PR のコメント一覧で同じ `round`・HEAD の自分の記録を読み取りで探す。見つかれば作り直してよい。見つからない・読めないときは、同じ判断を重ねて投稿しうるので作り直さず、最終停止の条件 3 として根拠（結果と試行の記録のパス、照合した一覧）を残す。`cause: duplicate` は既存の `duplicate_round` の停止のまま。作り直す HEAD に上の拒否された成果の対が残っておらず、原因を直して作り直しの条件を満たしたら、利用者に尋ねず、4 の照合を経て `start` を実行する。最初と同じ `loop_args` と `--issue-number "$NUMBER"`・`--merge-into "$BASE"` を渡す。あわせて `--launch-from <前の run の run_dir>` を渡す（同じ起動の通算のレビュー回数と調査の状態を引き継ぐための内部の文脈で、`loop_args` には足さない）。`start` の直後、`cycle-begin` の前に `loop-chain-status --current-run <新しい run_dir>` を実行し、`launch_mismatch` で拒否されたら、その run を `finish --abort` で閉じ、連鎖の最後の run の `run_dir` を `--launch-from` に渡して始め直す。ここで閉じた run は `loop-chain` に記録しない（「終端を確認して記録する」の対象はループの結果として終わった run であり、引き継ぎの食い違いで閉じた run を記録すると `launch_mismatch` で拒否される）。新たな取り込みを行わない場合、`carry_base_merge` が `null` でなければその値を `--base-merge` に渡す。前の run で済んでいない取り込みのレビューを引き継ぐためであり、このための新しい取り込みは行わない。base-conflict.md 1 節の取り込みの上限は、同じ起動で始めた run のうち `run.json` に `base_merge` がある run の数なので、引き継いだ run も 1 回と数える。
   - **作り直した run のサイクル:** 5 の手順で進め、`cycle-end` の後、次の `cycle-begin` の前に `loop-chain-status` を実行する。計画の時点（修正を push するかを決める前）にも `loop-chain-status --current-run <run_dir>` を実行し、その `max_cycles - cycles_used` を review-fix-planning の「5.」の条件 3 に使う。上限はループが起動全体の消費（延長を含む `cycle_limit.effective`）で自ら判定して `cycle_limit` の終了を決めるので、`cycles_used` が `max_cycles`（延長後の値）に達してループの run がまだ終端でない場合だけ、`finish --run <run_dir> --abort "external: 連鎖したループの run のサイクルの合計が上限 <N> に達した"` で終える保険とし、`cycle_limit` と同じ未完了として扱う。出力に `pending_cycle_end` が出たら、上限を判定する前に、所有を確かめて `loop.py cycle-end --run <run_dir>` で未完了の保存を完了する（完了するまでサイクルの記録は `planning` のまま。`cycles_used` の件数は完了の前後で変わらない）。終わった run に `pending_cycle_end` が残るのは `finish`・`recover` が完了できなかったとき（記録の不備）なので、`start` の拒否時の完了の案内（`finish --run <前の run>`）には従わず、記録を保全して止まる。構造修正の push のサイクルでは、`cycle-end` に [records.md](../pr-review-fix-loop/references/records.md) の 3.3 節のとおり `--extension-evidence` を渡し、最終停止の条件に当たると確かめたときは `--decline-extension` を渡す。ループの中の上限の判定・延長の記録はループ自身が行い、呼び出し元は `cycle_limit` を写して読む。終わった run は上の手順で記録する。

     ```bash
     uv run --project "$PARENT/tools/devenv" --locked python "$SKILL_DIR/scripts/run_record.py" loop-chain-status \
       --chain "$LOOP_CHAIN" --ledger "$LEDGER" --current-run "$LOOP_RUN_DIR"
     ```
7. **検証記録の再利用:** 1 サイクル目で修正不要となり、HEAD が PR の作成時から変わっていなければ、`finalize.py` の `--checks-file` には登録が必要とするローカル工程の記録を再利用できる。同じ clean HEAD で終了コード 0 とログを確認できた実行だけを使い、不足するローカル工程はその HEAD で実行する。必須チェックのみならその HEAD と `commands: []` を渡す。CI の成否は finalize が PR から再取得する。
8. **終了:** 6 の判定を経た結果を次のように報告する。すべてのループの run ID、`<review_dir>/loop/<run_id>/` の完全パス、サイクルごとの結果、各取り込みの merge commit の SHA、ループの段階の所要時間を報告に加える。サイクルの上限を延長した起動では、延長の根拠・適用の前後の上限・残りの回数を `status` の `cycle_limit`（`extension`・`before`・`after`・`remaining`）から報告に残す。ループ全体の終端は最後の run を受けて継続しないと決めた時点であり、作り直すたびに終了とは扱わない。実行記録の `review_cycles` は `loop-chain` の `cycles_used` を使う。

   | ループの結果 | 報告 | マージ |
   | --- | --- | --- |
   | `no_fix_needed` | 完了。関連 Issue は、finalize の結果に含まれる更新後に観測した state を書く。対象 Issue の記録と close は、表の下の「マージ済みの run の終了」に従う | した |
   | `fixes_pushed`（`ended_by: cycle_limit`）、または連鎖のサイクルの合計が上限に達した未マージの run | 未完了。push 済みの修正とサイクルの合計を書き、作り直さない | していない |
   | 6 で確認した拒否済みの成果の対が、作り直す HEAD のまま保存先に残り、同じ HEAD で作り直すしかない | 同じ HEAD では作り直さず、成果を変更・削除せず保全する。入力から外すか照合し直す正規の経路がないため、最終停止の条件 5 として、保全した成果・検査の全エラー・閉じた操作・後続で足すべき操作を記録する。6 の条件を満たす base の取り込みから新しい HEAD で続ける場合は、この行で終了しない | していない |
   | `stopped` | `stop_reason` を記録し、6 で判定する。作り直せるなら同じ issue-to-pr の run のまま続ける。最終停止なら条件と根拠を書く。実効の `result.merged` が真なら作り直さず、マージ済みと後続の失敗を分けて書く | 実効の結果のとおり |
   | ループのエラー（`lock_held`、全レビュアーの失敗、資源の停止を確認できない など） | `stage`・`reason`・`next` と、残した資源の完全パスを記録し、6 で復旧を評価する。継続できなければ該当する最終停止の条件と根拠を書く | していない |

   表のうちマージしていない行で終えるときは、[pr-review-fix-loop の「最終報告」](../pr-review-fix-loop/SKILL.md#最終報告)の「未マージで終わる起動」の項目も最終報告に書く。5 章の実行記録の request の `stops` に入れる未マージの停止の `reason` には、停止の理由に続けて同じ箇所の「公開できる要約」を書く。別のコメントは足さない。実行記録を投稿できず短い状況コメントに進む場合も、同じ要約を使う。

   **マージ済みの run の終了:** 実効の `result.merged` が真の run では、`outcome`（`no_fix_needed`・`stopped`）によらず、最後の run の最後のサイクルの finalize の結果 `<run_dir>/cycle-<n>.finalize.json` を読む（`n` は `status --run` の `cycles` の最後。6 の「新しい run」と同じ読み方）。ループの `cycle-end`・`status` の出力は `merge` を含まないので、このファイルから読む。照合先がある run（run のディレクトリに `merge-target.json` がある run）では finalize は関連 Issue を閉じず（結果の `issues` は空）、対象 Issue の記録と close は終端だけが行う。既定の branch では GitHub が閉じる語の Issue をマージで自動で閉じる。

   - 結果に `merge` があり、`merge.base` が `BASE` と一致するときだけ、下の「対象 Issue の記録と close」を行う。`stopped` でも、Issue の更新の段階で止まった（`merge` がある）なら行う。`merge` があっても `merge.base` が `BASE` と一致しないときは行わず、マージ後の後続処理の失敗として `stops` に残す。
   - 結果に `merge` が無いとき:
     - この変更より前に始めたループの run（run のディレクトリに `merge-target.json` が無い）は、従来どおり finalize の `issues` を報告し、記録と close は行わない。`BASE` が `main` 以外なら Issue が閉じていないので、`/issue-followup-after-merge <Issue>` で閉じるよう最終報告に書く。
     - この変更の後に始めた run（`merge-target.json` がある）で `merge` が無いのは、マージ後の照合（base・到達・記録）で止まったときである。記録と close は行わず、マージ後の後続処理の失敗として扱う（実行記録は `merged`、`stops` に残す）。記録の食い違い（`record_changed` など）で Issue を更新しないのは既存の方針である。

   **対象 Issue の記録と close:** 5 章の実行記録の投稿の前に行う。ボードの子では、各書き込みの直前に自分の `CLAIM_SHA` の所有を確かめ、失権していれば書き込まない（`planning-parallel-issues` の `references/session-workflow.md`）。

   1. 対象 Issue のコメントの全ページを読み、本文に `<!-- issue-to-pr:merge-record pr=<PR 番号> commit=<merge commit> -->` を含むコメントがあるかを確かめる。
   2. 無ければ、次の本文のコメントを 1 件投稿する。本文は `RECORD_SESSION` の中の新しいファイルに書き、`gh issue comment "$NUMBER" --repo "$REPO" --body-file <本文のファイル>` で投稿する。

      ```text
      <!-- issue-to-pr:merge-record pr=<PR 番号> commit=<merge commit> -->
      PR <PR の URL> を `<base の branch>` にマージしました（merge commit: `<merge commit>`）。
      ```

   3. Issue が `OPEN` なら `gh issue close "$NUMBER" --repo "$REPO"` で閉じ、`CLOSED` を読み戻す。
   4. どこかで失敗したら、マージ後の後続処理の失敗として扱う（実行記録は `merged`、`stops` に残す）。成否が不明な書き込みは、`.agents/recoverable-failures.md` の (f) で照合してから重ねる（1 を読み直せば、記録の重複を避けられる）。

   `<PR 番号>` は `$PR_NUMBER`、`<merge commit>` は `merge.commit`、`<base の branch>` は `merge.base` を使う。最終報告に `merge.base`・`merge.commit` と、記録のコメントの URL を書く。

   **マージ後の作業:** 実効の `result.merged` が真の run（`no_fix_needed`、またはマージ後の後続処理の失敗による `stopped`）だけ、5 章の実行記録の投稿と、ボードの子では claim の解放を終えた後、最終報告の前に行う。6 で新しい run を始めた場合も、最後の run の実効の結果でマージを確認してから行う。無人実行（`claude -p`・SDK）でも、司令塔が以下の作業を上から順に 1 回ずつ行う。

   - Issue 候補の選別: `.agents/skills/issue-followup-after-merge/SKILL.md` の「Issue 候補の選別」を経路 `merge` で行う（結果の PR への投稿を含む。報告は同節の 6 に従う）。
   - Jev 活用提案書の作成: `.agents/skills/jev-proposal/SKILL.md` の「マージ後に作る PR」の基準に当たるときだけ、同スキルに従い、今回マージした PR の提案書を解決した Issue とまとめて 1 本作る。当たらないときや判定できないときは、提案書を作らず Jev の API も呼ばない。最終報告には、同スキルが定める「対象外」または「判定できず」の報告を 1 行書く。

   どれも補助の作業である。行えない・失敗した・上限に達したときは、その作業を飛ばすか途中で終え、理由を最終報告に書いて次の作業へ進む。元の run の結果（outcome・停止の理由・ペイン名）は変えず、停止条件にも close の条件にも入れない。利用者に尋ねず、実行記録を投稿し直さない。

   ledger を閉じた後に行うので、Issue の能動時間の予算には数えない。作業量の上限は各作業の参照先に従う。最終報告には、各参照先が定める報告（行わなかったときは理由）を作業ごとに 1 行ずつ載せ、マージ後の作業の所要時間も書く。

   - 未マージで終えた run（`fixes_pushed`（`cycle_limit`）、マージしていない `stopped`、ループのエラー）と、ループを始めない上流宛ての PR では行わない。範囲外の不具合は PR 本文の残件に残り、PR のマージ後に利用者が `issue-followup-after-merge` を実行したとき、その run の終わりに選別される。
   - `issue-followup-after-merge` の「`change` がある場合」の差し替えで回したループ（引き継ぎ・単独指定の followup の追加 PR）では、ここで行わない。followup の run では 6 章の 4 で選別（結果の PR への投稿を含む）だけを 1 回行い、ほかのマージ後の作業は行わない。

## 停止時の報告

異常停止の後のレビューの記録は、先に「異常停止の後のレビューの復旧」と「Spec のレビュー」の 3 の手順に従う（Plan レビューでは「Plan のレビュー」の 5・10・13 に従う）。復旧して続けた失敗は停止として扱わない。`close` が `running` のまま、または `unknown` で止まったときは、`reason`・レビューの記録の完全パス・`close` の JSON 出力を書く。新しいレビューや `cleanup` に進んだとは書かない。

`.agents/recoverable-failures.md` の「拒否と run の終了の区別」の判定手順を経て、委任内で実行できる有効な手段が残らず、同文書の「最終停止の条件」に当たると確かめた場合だけ止まる。helper の拒否・終了コード、工程やループの終了だけでは止まらない。操作の安全条件、利用者の指定・禁止・上限は変えず、省略・成功扱い・別 repo への切替で回避しない。**main worktree の変化と feature worktree の外部の変更は、それ自体を停止条件・想定された停止に入れない**（種類・実行者を問わず、隔離して続ける。「採用した SHA との照合と隔離」）。

ループの `head_moved` はループの手順で run を終え、5 章の作り直しの判定と照合を経て新しい run で続ける。`pushed_head_mismatch`・`merge_mismatch` はループの手順の結果に従い、その終了を 5 章の手順で受ける。PR の HEAD と `PUSHED_SHA` の違いも 5 章の照合で扱い、この run の push で説明できない HEAD は採用しない。

`resume_check.py check` の `stop` で止まったときは、出力の `reasons` と `resources`（資源の一覧）を報告する。終了コード 2 は、ツールの失敗なら予期しない障害、引数・ボードの子なら想定された停止として扱う。

`adopt` の `unknown` で止まったときは、出力の `reasons` と、あれば `evidence`（session が欠落した実行記録、session はあるが `base.json` が未記録の実行記録、検出した資源と claim の状態）を報告する。`reasons` に従い、該当する再開方法も案内する。

- 対応する session が残っている場合は、実行記録の URL とローカルの投稿試行（`result.json`、投稿結果が保存されていない場合などは `record.json`）を照合して session を一意に特定し、人が確かめた base をその session の `base.json` に保存したうえで `adopt` をやり直す。照合不能や複数一致が解消しない間は、推測で session を選ばない。
- 対応する session が残っていない場合は、残存資源と claim の状態を確認・整理してから `adopt` をやり直す。失権していれば他者の claim に触れない。

`.agents/recoverable-failures.md` の「復旧してよい失敗」に当たる失敗は停止理由にせず、原因を確認して入力を直し、上限の中で続けて再実行する（復旧の時間も予算・期限に含め、延長しない）。利用者が指定したオプションの検査（`resolve_issue.py`・`check-options`・各 `check`）が拒否されたら、司令塔が組み立てた入力の誤り（`INPUT` の切り出し、引数の並べ方など）と利用者の指定そのものの拒否を分ける。前者は元の指定を変えずに組み立てだけを直し、副作用の前に同じ検査をやり直す。後者は指定の意味を読み替えず、指定を守ったまま続ける経路が無ければ最終停止の条件 4、必要な正規の経路が今の版に無ければ条件 5 とする。

**読み取りの一時的な失敗:** 読み取りだけの操作（`gh api` の GET・`gh issue view`・`gh pr view`・`gh pr list`・`git fetch`・`git ls-remote`・`resume_check.py check` など、何も書き込まない helper）が一時的な原因（ネットワーク、API の 5xx・rate limit、接続・応答のタイムアウト）で失敗したら、間をおいて 1 回だけ実行し直す（`.agents/execution-budget.md` の信頼性の失敗。既定の再試行の上限）。`survey` は 2 章の 4 のとおり新しい `--state` のパスで実行し直す。成否の分からない書き込みは、実行し直す前に `.agents/recoverable-failures.md` の (f) で照合する。実行し直しても失敗する、または入力・設定・認証・権限の誤りを示すときは、原因に応じた正規の是正と最終停止の条件を評価する。人にしかできない認証・承認は迂回しない。

`base_info.py` の終了コード 3 は 1 回だけやり直す（`resolve`・`check` は fetch から）。書き込みを伴う操作で成否が分からないときは、先に (f) に従って照合し、変更が適用されたか分からないまま重ねて実行しない。

**補助の失敗で止めない:** ペイン名と担当タスクの表示（3 章）、実行記録の準備（`inspect`・予算の `start`）と投稿（5 章）、レビュー・Task の `cleanup` が残したもの（`retained`）、マージ後の作業（5 章「`--merge` のとき」の 8）の失敗は、本来の作業を止める理由にしない。作業を続け、失敗と残したパスを最終報告（止まるときは停止の報告）に書く。未実施を実施済みと書かない。秘密の検査（Gitleaks）の検出・実行不能は補助の失敗と区別し、5 章の「実行記録の投稿」で修復・再検査を評価する。疑いを解消できなければ、秘密や疑わしい出力を公開せず、最終停止の条件 3 とする。本来の作業の入力になる記録（`TASK_RECORD`・`plan.json`。`isolate` と再開の照合が読む）の保存の失敗も補助ではない。監査や照合を確保できなければ、根拠を保全して止まる。

ペイン名は 3 章で分類する。予期しない障害での中断なら `:Glitch`、想定された停止なら名前を維持する。入力・所有者・現在 pane が未確定なら操作せず、別 pane を推測しない。

所有者が確定した run（2 章 2 でボードの親 Issue として対象外停止した経路を除く）では、停止の直前に 4 章の「実行記録の準備」の ledger があれば `end` で閉じる。そのうえで、**ボード子で自分の `CLAIM_SHA` を保持していない停止（claim 取得前の設定検査拒否・2 章 4 の他者 claim・open PR・再利用不可の既存 worktree/branch・厳密な先行条件未達・明示承認待ち、2 章 5 の `BASE` 食い違い・権限未確認、claim 取得競合、または取得後に remote ref が別 SHA に変わった失権）**では、子への書き込みを止めるため 5 章の `run_record.py post` も短い状況コメントも投稿せず、他者 SHA を削除・変更しない。この場合は停止理由、存在するローカルの `RECORD_SESSION`・`LEDGER` 等の完全パス、および claim 未取得または失権のため GitHub 投稿を省略したことを報告する（投稿を行っていないため `posted` とも `failed` とも偽らない）。一般 Issue の停止、および自分の `CLAIM_SHA` を依然として保持しているボード子の停止（ボード子は投稿直前にも remote の所有を確認し、失権していれば上の非所有停止として投稿を止める）では、5 章の「実行記録の投稿」に従って試みる。outcome は 5 章の「終端ごとの outcome」に従い、未マージなら `stopped`、マージ済みなら後続処理の失敗を `stops` に残した `merged` とし、作成済みの PR URL を `pr` に残す。投稿の `status` を停止の報告に書き、`posted`・`already_posted` は URL、`failed` は理由と保存した `paths` の完全パスを書く。準備（binding か ledger）が無いときは投稿せず、failed とその理由を書く。記録の失敗で停止理由を変えず、再帰投稿・別 repo への投稿をしない。自分の `CLAIM_SHA` を保持しているボード子では、停止記録の確認後（投稿不可時は 5 章の 1 回限りの短い状況コメントの読み戻し確認後）に自分の SHA のみ解放し、どちらも確認できない場合は解放せず未解放 ref を報告する。入力・所有者が未確定の経路、Pi の自然文から入口を案内するだけの経路、および 2 章 2 でボードの親 Issue を対象外として案内のみで停止する経路では、session/ledger を作らず投稿せず、未準備による実行記録 `failed` とも報告しない。一般 Issue の `resolve` の終了コード 2、またはやり直しても残る終了コード 3 で session を消した停止（4 章）も投稿せず、実行記録 `failed` とも報告しない。停止で run を閉じ、再開は 4 章のとおり新しい session/ledger と前 run の binding（あれば）を使う（2 章 4・5 の最新状態・競合・厳密な先行条件・所有権の再確認は省略しない）。

**理由 / 現在の状態 / 実施済み検証と終了コード / 存在する worktree・branch・Spec・Plan・ログ / 次の操作 / ペイン名の更新結果（未更新なら理由）** を報告する。Task を runner の担当に依頼した run では、`cleanup`・`preserve` が残したもの（`retained` の完全パスと理由）、残した commit（`preserved_commits` の SHA と ref）、`TASK_RECORD` と記録のある `IMPLEMENT_SESSION` の完全パス、`preserve` でも扱えなかった `RUN_DIR` の完全パスを書く。`observed` の ref があれば、未検査のため push せず、取り込む・公開する前に人が中身を確かめることも書く。隔離で外部の変更を残したときは、残した worktree・未 commit の変更のパス・外部の commit・重なったパス（`overlapping_paths`。重なった ignore されたパスを含む）・保全した ref（`accept` の出力の `isolation`）も書く。隔離の失敗で止まったときは、その結果（`stage`・`reason`・作った ref と worktree）を書く。連鎖で引き継いだ run では、引き継ぎの根拠にした TASK_RECORD の絶対パスと連鎖の commit の一覧、使った Spec・Plan のパスと根拠（見つからなかったときは見た候補と足りなかった根拠）、Task ごとの状態（取り込み済み・完了・この run で依頼）、やり直さなかった工程とレビューも書く。連鎖が空の再開の run では、使った Spec・Plan のパスと根拠（前回の run のセッションの `documents.json` の完全パス、または絞り込みと利用者の確認の記録）、`stop` の門で反映した利用者の判断、やり直さなかった工程とレビュー、Task ごとの状態を書く。再開の照合で前回の Spec・Plan を使わずに作り直したとき（「記録の食い違い」）は、見た記録・候補と使わなかった理由も書く。作り直す前の照合で止まったときは、照合したレビューの記録の完全パス・尋ねた問い・確かめの対象の実行記録の URL と、`ANSWERS` の完全パスも書く。設計レビューで止まったときは、レビューの記録（元の失敗と `rerequest` の `review_dir`）・`SESSION`・`RUNNER_DIR`・`review_design.py cleanup` が残したものの完全パスと、失敗したときは `diagnostics` の試行ごとの `cause`（あれば `launcher_preflight.next_action`、`diagnostics` が `null` なら `diagnostic_error`）、`stop` のときは `needs_judgment` が残った指摘・問い（`reasons` の `needs_judgment`・`needs_judgment_questions` が指すもの）も書く。Spec レビューで止まったときは、レビューの記録（元の失敗と `retry`・`rerequest` の `review_dir`）・`SESSION`・`RUNNER_DIR`・`response_path`・`review_spec.py cleanup` が残したもの、および `response.txt`・`candidate.json`・`repair.json` などの残した記録の完全パスと、失敗したときは `diagnostics` の試行ごとの `cause`（あれば `launcher_preflight.next_action`、`diagnostics` が `null` なら `diagnostic_error`）、`stop` のときは `needs_judgment` の指摘も書く。`rerequestable` の失敗で、このセッションが Spec を編集していなかったために止まったときは、そのことを書く。builder check（brainstorming）の問いで止まったときは、その問いと Spec の完全パスを書き、Spec レビューの記録とは書かない（ペイン名は 3 章の想定された停止として維持する）。ループで止まったときは、ループの `stage`・`reason`・`next`・run のディレクトリ・残した資源の完全パスも書き、未マージなら pr-review-fix-loop の「最終報告」の「未マージで終わる起動」の項目も書く。作っていないパスは「未作成」と書く。通常の工程区切り、推奨案の選択、実装方式の選択は停止理由にしない。

Plan の指摘による再確認で止まったときは、設計なら `design_review`、Spec または builder check なら `spec_review` を実行記録の `stops[].stage` に使う。再開時も同じ値を使い、「Plan のレビュー」の 7 の工程名・入力版、当該 Plan 回と未完了の試行の記録の場所、再開時の次の操作も報告する。Plan レビューで止まったときは、レビューの記録・保全した `SESSION`・`RUNNER_DIR`・`cleanup` が残したものの完全パスと、未解決の指摘を報告する。`decide` の `stop` なら `reasons` が指す未回答の指摘と利用者に留保された判断である根拠、安全の規則による停止なら確認できなかった条件と残った所見を書く。見送りを記録して続けた場合は停止に数えない。先行工程の再確認を終え、Plan レビュー自体の記録で止まった再開の照合（「Plan のレビュー」の 13、作り直す前の照合）でも同じものを報告し、実行記録の `stops[].stage` を `plan` にする。

最終停止の記録には、元の問題、調べた根拠、試した復旧と結果、試せなかった手段と理由、残る制約（最終停止の条件の番号と具体的な条件）、保全した成果・資源、再開に要る具体的な条件を書く。条件 5 では、今の版に無い操作、後続で足すべき操作と再検証、安全に閉じるために行った操作を分けて書く。

所有者が確定した run の停止の報告には、対象の Issue（リポジトリと番号）とともに、次の項目を必ず書く。1 章の「会話の中の自然文による再開」で照合に使う。

- **(a) 停止した run の記録:** 投稿した停止の実行記録の URL。投稿していないときは、未投稿であることと理由、ローカルの `RECORD_SESSION` と binding（`TARGET_STATE`）の完全パスを書く。前回の binding を再利用したときはそのパスを書く。作っていないパスは「未作成」と書く。
- **(b) 起動元の checkout:** 最初の起動で `resolve_issue.py` を実行した作業ディレクトリの完全パス。会話の中の再開で引き継いだ run は、引き継いだ起動元の checkout をそのまま書く。
- **(c) PR の状態:** 未作成・作成済みで未マージ（URL）・マージ済み（URL）のいずれか。`outcome_unknown` が解消しなければ未作成と断定せず、不明であることと照合した根拠を書く。
- **(d) 次の操作:** 既存の手順が別の次の操作を定めている停止（open PR の案内、マージ後の `issue-followup-after-merge`、資源の整理、ボードの親の案内など）では、その操作を書き、issue-to-pr の再開のコマンドは書かない。それ以外で、同じ Issue の issue-to-pr を再開して続けられる想定された停止（設計レビュー・Spec レビュー・Plan レビューの `stop`、builder check の問い、候補の組や依頼し直しの確かめ、利用者に留保された判断など）では、次を書く。
  1. **再開のコマンド:** `/issue-to-pr <最初の起動の INPUT の原文> <回答>`（Pi は明示入口の形）を、最初の起動の引数の原文をそのまま引用して示す。
  2. **会話の中で答えたときの扱い:** 同じ会話で自然文で答えてもよく、そのときは 1 章の「会話の中の自然文による再開」に従って最初の起動のオプションをそのまま引き継ぐこと、オプションを変えるときや別の会話から再開するときはコマンドで起動し直すことを 1〜2 行で書く。Pi の `/sp-*`・`/skill:*` 限定のセッションではこの説明は書かず、回答の後に明示入口を案内して終えることを書く。

  停止の時点で最初の起動の引数の原文を引用できないとき（圧縮で残っていない場合など）は、そのことを明記する。オプションは推測で埋めず、`/issue-to-pr <Issue> [必要なオプション] <回答>`（Pi は明示入口の形）を示し、会話の中の回答では引き継がないことを書く。

## ランタイムごとの違い

- **Claude Code:** `/issue-to-pr <Issue> [--implement AGENT] [--spec-review AGENT] [--design-review AGENT] [--plan-review AGENT] [--merge ...]`。スラッシュコマンドの引数（`ARGUMENTS`）から、2 章の規則で `INPUT` を切り出す。モデルが Skill ツールでこのスキルを呼ぶときは、モデル自身の判断で `--merge`・`--spec-review`・`--design-review`・`--plan-review` を追加しない（ただし、親 Issue から子を選択して継続するときに、利用者が元のメッセージで明示したオプションをそのまま忠実に引き渡すことは許容する）。会話の中の自然文による再開では、1 章の「会話の中の自然文による再開」の条件を満たすときだけ最初の起動のオプションを引き継ぐ。pr-review-fix-loop は `disable-model-invocation: true` なので、Skill ツールで起動せず、5 章のとおりファイルとして読む。`--spec-review` のときは、brainstorming の builder check の subagent（`Agent` ツール）を起動しない（4 章の 4 の Spec レビューで代える）。`--spec-review` が無いときは、brainstorming のとおり `Agent` ツールで builder check の subagent を起動してよい（`--design-review` のある run では、brainstorming の中では起動せず、設計レビューの `continue` の後に反映後の Spec に対して起動する）。`--spec-review self` でも、`Agent` ツールでレビューさせない（このセッション自身がレビューする）。`--design-review self`・`--plan-review self` でも同じで、`Agent` ツールで設計レビューや Plan レビューをさせない。設計レビューは builder check の代わりにならない（`--spec-review` が無ければ、設計レビューの後に builder check を `Agent` ツールで行う）。
- **すべてのランタイム:** `--spec-review` を書いた run では、Pi の `/sp-brainstorm`・`/skill:issue-to-pr`・`/skill:planning-parallel-issues` から入った run でも、Spec レビュー（4 章の 4）を同じ手順で行う。opt-in と、ランタイムの承認・ツール制限は変えない。`--design-review` を書いた run も、Pi の入口から入った run でも、設計レビュー（4 章の 3 と「設計のレビュー」）を同じ手順で行う。`--plan-review` を書いた run も、2 章の 2 の `review_plan.py check` で `plan_review` の値を検査し、「Plan のレビュー」の手順で進める。
- **完了通知の有無によらない操作:** Pi など完了通知の無いランタイムでも、`loop-chain`・`loop-chain-status`・`pr-create` は同じ手順で前景で実行し、終了コードと出力を確認してから次に進む。
- **Pi:** `/skill:issue-to-pr` の引数（または明示 `/skill:planning-parallel-issues` で親から選択した子の完全 URL と利用者の元オプション）から、2 章の規則で `INPUT` を切り出す。`/sp-brainstorm` から入るときは、Issue の直後にオプションを続ける（`/sp-brainstorm <Issue URL> [--implement AGENT] [--spec-review AGENT] [--design-review AGENT] [--plan-review AGENT] [--merge [ループ用オプション]] issue-to-pr を使い、推奨案で進めて途中で止めずに PR まで作成せよ`）。`--merge`・`--spec-review`・`--design-review`・`--plan-review` は利用者の入力にその語があるときだけ有効で、`INPUT` は `/sp-brainstorm` の引数から同じ規則で切り出す。1 章の入口を案内するときも、利用者が書いた `--implement`・`--spec-review`・`--design-review`・`--plan-review`・`--merge`・ループ用オプションだけを含める。`/sp-*`・`/skill:*` 限定のセッションでは自然文の再開でも入口の案内で終える。それ以外の明示入口から始めた会話では、1 章の「会話の中の自然文による再開」に従う。
- **`--controller-model`・`--controller-runtime`:** `--controller-runtime` は司令塔のランタイムの小文字の名前で、`.agents/scripts/controller_runtimes.py` に登録した名前（Claude Code なら `claude-code`、Pi なら `pi`、agy なら `agy`。ほかのランタイムは pr-review-fix-loop の「起動」の規則に従う）。`--controller-model`（`controller_runtimes.py resolve` では `--model`）は pr-review-fix-loop の「ランタイムごとの違い」の方法で得た現在の値で、得られなければ省く（Pi は pi-model-name のスキルで `PI_PROVIDER` と `PI_MODEL` を確かめる。agy は利用者が依頼の文か会話で伝えた slug だけを使い、無ければ省いて `agy-unobserved` で進める）。モデルを得られないことだけを理由に止まらない。
- **司令塔の登録と自己レビュー:** 未登録の司令塔と、自己レビューに対応していない司令塔への `self-review` の `self` の割り当ては、2 章の 2 の `check-options`（`merge` が `null` の run は `controller_runtimes.py resolve` で未登録だけ）が終了コード 2 で拒否する。worktree・claim・PR の前に止まり、扱いは 2 章の「着手前の確認の拒否の扱い」と pr-review-fix-loop の「ランタイムごとの違い」の「司令塔の登録と自己レビュー」に従う。agy の司令塔は登録済みで自己レビューにも対応しているので、既定の `self-review = self` のまま進める。
