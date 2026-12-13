---
name: issue-to-pr
description: "Issue の URL・#番号を指定して『着手して』『実装して PR まで』『推奨案で進めて』と依頼されたときに使う。PR の番号・URL、PR レビュー・レビュー指摘の修正計画、ボードの親 Issue からの子の選択には使わない。対応する PR がマージ済みの Issue は、入力の確認の後で issue-followup-after-merge に引き継ぐ。"
argument-hint: "<Issue> [--implement AGENT] [--spec-review AGENT] [--design-review AGENT] [--plan-review AGENT] [--merge [--max-cycles N] [--hold-action skip|fix] [--assign ROLE=AGENT[,AGENT]]... [--template PATH]]"
---

# Issue to PR

**分割先の読み方:** この本体は、入口・オプションの要点・工程の順序と分岐を定める。詳細の一部は、同じスキルの `references/` に置く（以下、分割先）。見出しの下の案内に `references/<名前>.md` がある節は、その節の手順を初めて使う前に、案内の「読む条件」のとおり分割先を最後まで読む。案内は要約で、案内に無い分岐と条件の細目は分割先が定める。案内だけで手順を進めない。

- **基準のディレクトリ:** 分割先のパスは、読み込んだこの `SKILL.md` がある実ディレクトリからの相対パスである。2 章で `SKILL_DIR` を決める前（1 章で自然文による再開の可否を判断するときなど）も、このディレクトリを基準に開く。
- **章の順に進まない経路:** 会話の中の自然文による再開、2 章の途中で先に行う 4 章「実行記録の準備」、`issue-followup-after-merge` がこの本体の途中から手順を使う場合も、使う節に案内があれば、その節を初めて使う前に読む。先に行う「実行記録の準備」で helper が拒否を返したときも、止まる・session を消す前に、2 章の「着手前の確認の拒否の扱い」の案内に従う。
- **繰り返さないもの:** 分割先を読むことは、済んだ処理（準備済みの実行記録、済んだ設定の検査、取得済みの claim など）をやり直す理由にしない。読んだ内容が文脈に残っていれば読み直さず、会話の圧縮などで残っていなければ、使う前に読み直す。
- **本体だけを返すランタイム:** スキルを読み込む機能が本体だけを返すときの開き方は、「ランタイムごとの違い」に従う。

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

**詳細:** `references/resume-by-reply.md`（引き継ぐ条件の 1〜6、引き継ぐとき、当たらないとき、Pi の `/sp-*`・`/skill:*` 限定のセッション、記録）。

**読む条件:** 停止の報告より後の利用者の自然文を、再開として扱うか、最初の起動のオプションを引き継ぐかを判断する前に読む。2 章の `SKILL_DIR` を決める前なので、この `SKILL.md` がある実ディレクトリを基準に開く。引き継いだ run の記録（Spec の決定記録・実行記録・`ANSWERS`）を書く前にも、内容が文脈に残っていなければ読む。

**要点:**

- 新しい run を始めるか、入口の案内だけで終えるか、別の依頼として扱うかは、この案内では決めない。分割先の条件と分岐、この章の入口の規則で決める。
- オプションの根拠は、会話に残る最初の起動の引数の原文だけである。会話の要約・記憶・ファイル・停止の報告に写したコマンドから復元せず、再開の指示の自然文からも足さない。
- 引き継ぐときも、最初の起動の `INPUT` の原文に語を足さず、減らさず、書かれていないオプションや既定値を補わない。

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

   - **上流の branch を base に指定したとき:** `--base upstream:<branch>` の run だけに適用する。詳細は `references/upstream-base.md`（対象、fetch、`BASE` の読み替え、`--merge` を適用しないこと、push、秘密検査、PR の作成と本文、終端）にあり、1 章の「`--merge`」、この章の「`main` 以外の base と `--merge`」、5 章の CI green の確認と「実行記録の投稿」の 4 より優先する。`resolve_issue.py` の `base` が `upstream:` で始まる run では、4 章「実行記録の準備」の base の解決より前に読む。

### 着手前の確認の拒否の扱い

**詳細:** `references/preflight-rejection.md`（helper ごとの原因の分け方、やり直しの条件、当たる最終停止の条件）。

**読む条件:** 2 章・3 章の呼び出しと、4 章「実行記録の準備」の `resolve`・`adopt`・`resume_check` の呼び出しが、拒否（0 以外の終了コード、`stop`、`rejection`）または `survey` の `open_pr`・`blocked` を返したら、止まる・session を消す・やり直すのどれかを決める前に読む。

**要点:**

- helper の終了コードや `stop` だけで run を終えない。`.agents/recoverable-failures.md` の「拒否と run の終了の区別」に従い、原因を分けてから決める。
- 組み立ての誤りの訂正、一時的な失敗のやり直し、最終停止のどれに当たるかは、helper ごとに分割先で決める。利用者の指定の読み替えや、記録・資源の書き換えで拒否を通さない。
- 停止の報告には、当たった分岐、根拠、保全したもの、使えなかった手段を残す。

`gh issue/pr` には毎回 `--repo "$REPO"` を付ける。`gh api` は `--repo` を受け付けないため、`repos/<owner>/<repo>/...` の完全な endpoint で対象を固定し、一覧は `--paginate` で取得する。helper は入力検証のみで、競合・承認・claim の確認済み証拠にはならない。

## 3. Herdr と作業場所

この章の作業は 2 種類ある。**Herdr の表示**（ペイン名と担当タスク）は `HERDR_ENV=1` のときだけ行う表示の操作で、失敗しても本来の作業を止めない。**作業場所の手順**（worktree の確認・新規作成・引き継ぎ、base の照合、最初の採用した SHA）と**停止の分類**は、Herdr の利用にかかわらず使う。

着手条件がそろったら、`HERDR_ENV=1` の場合に `herdr-agent-task` と `herdr` を読む。**現在の pane** をリネームし、担当タスクを設定する。他 pane や focus を変更しない。

```bash
ISSUE_PANE_ID="${HERDR_PANE_ID:?}"
ISSUE_PANE_LABEL="${REPO##*/}:#${NUMBER:?}"
herdr pane rename "$ISSUE_PANE_ID" "$ISSUE_PANE_LABEL"
herdr-agent-task set "Issue #$NUMBER 実装・PR作成"
```

`REPO` と `NUMBER` は入力解決・所有者確認済みの対象 Issue から取る。リポジトリ名は `owner/repo` の `repo` 部分で、登録名や PR 番号ではない。`ISSUE_PANE_ID` と `ISSUE_PANE_LABEL` はこの run の間保持する。現在 pane が特定できない・rename が失敗した場合は、別 pane を推測せず、`ISSUE_PANE_ID`・`ISSUE_PANE_LABEL` を未確定のまま作業を続ける（ペイン名は表示であり、本来の作業を止める理由にしない）。以降のペイン名の更新（下の終了状態）は行わず、更新できなかったことと理由を最終報告（止まるときは停止の報告）に書く。`herdr-agent-task` が失敗したときも、作業を止めずに報告する。

**作業場所の手順（Herdr の利用にかかわらず行う）:** 着手時の表示の後（`HERDR_ENV=1` でなければ、着手条件がそろった時点）に、下の順で行う。下は順と主な分岐の要約で、照合・作成・fast-forward が通らないときの扱いなど、ここに無い分岐は分割先が定める。

- **詳細:** `references/work-location.md`（各手順のコマンド、拒否・失敗の扱い、引き継ぎの照合）。
- **読む条件:** worktree を作る前、または既存の worktree を引き継ぐ前に読む。`issue-followup-after-merge` などがこの章から手順を使う場合も同じである。
- **確認:** `superpowers:using-git-worktrees` と `repository-ownership` に従い、status・worktree 一覧・ignore を確かめる。新しい worktree は親の `.claude/worktrees/` の `issue-N-<要約>`、branch は `feat/issue-N-<要約>` か `fix/issue-N-<要約>` とする。
- **`base.json` が無いとき:** `issue-followup-after-merge` の単独起動の `change` だけ、分割先の手順で base を解決して続ける。ほかの経路は worktree を作らずに止まる。

1. worktree を作る直前（引き継ぎでは使う直前）に fetch し（`base.json` の `remote` が `upstream` なら上流も）、`base_info.py check` で記録した base を照合する。`same`・`advanced` は続け、`missing`・`diverged` は止まる。
2. 新規の場合は、`base_info.py worktree` で `base.json` の `sha` から worktree を作る。

- **引き継ぎ（一般 Issue の `inherit`）:** 新しい worktree を作らず `selected.worktree` を使う。`resume_check.py check` を取り直し、`inherit` のままで `selected` が準備のときと同じことを確かめる（違えば止まる）。`bind --verify-only` で照合してから使う。`selected.chain` が空なら fast-forward と起点の更新を行い、空でなければどちらも行わない。
- **ボードの子の再利用:** 2 章の 4・5 で再利用できると確かめた既存の worktree は、新規作成せずに引き継ぐ。route check と、最新状態・claim の所有の再確認は省略しない。
- **最初の採用した SHA:** worktree を作った直後（引き継ぎでは分割先が定める時点）の HEAD の完全な SHA を控える。Spec の決定記録の「作業場所」、Spec・設計レビューの依頼の `revision`、`plan.json` の `base` に使う。

### ペイン名の終了状態（Issue 起点の run だけ）

**詳細:** `references/pane-status.md`（ペイン名の更新の表、予期しない障害と想定された停止の一覧、`END` と `Glitch` の優先）。

**読む条件:** 対応 PR のマージ成功を確認してペイン名を更新する前と、run を止めると決めて停止の報告・実行記録の `stops` を書く前に読む。後者は `HERDR_ENV=1` でない run でも読む。

**要点:**

- ペイン名の更新は、`HERDR_ENV=1` で、確認済みの `ISSUE_PANE_ID`・`ISSUE_PANE_LABEL` があるときだけ行う。マージ成功を確認したら `:END`、予期しない障害で中断するときは `:Glitch`（マージ後の障害での中断も `Glitch`）を付け、それ以外（PR の作成だけで完了、待機、想定された停止）は名前を維持する。他 pane・focus は変更しない。
- 停止の分類（予期しない障害・想定された停止）は、ペイン名を更新しない run でも、停止の報告と、5 章の「実行記録の投稿」の `stops` の `kind` に使う。どの停止がどちらに当たるかと、ここに無い場合（rename の失敗、案内だけで終える場合など）の扱いは、分割先で決める。

## 4. 推奨案 → Spec → Plan → 実装

### 実行記録の準備

2 章で対象と所有者を確定し、ボードの親でないと確かめた直後に、2 章の設定検査（`loop.py check-options` など）・worktree・claim より前に 1 回行う。準備を始める前に [run-record-setup.md](references/run-record-setup.md) を読む。行わない経路と、次の項目をそこに定める: 「session と保存先」「記録の種類」「base の解決（一般 Issue）」「再開の判定（一般 Issue だけ）」「再開の予算と `resumes`」「inspect」「正式予算の start」「停止と再開」「文書の記録（`DOCUMENTS`）」「受け取った回答の記録（`ANSWERS`）」「前回の run のセッション」。

- 再開で `previous_target` があれば `inspect` を省く。`--plan-review` のある run は、予算を決める前に「Plan のレビュー」の 11 を読む。
- 準備と予算の `start` は run に 1 回で、4 章の工程では繰り返さない。`issue-followup-after-merge` の単独起動は同スキル 2 章の 7 で 1 回行い、このスキルからの引き継ぎは準備済みの `LEDGER`・`TARGET_STATE` を使う。どちらも `change` でこのスキルの 3 章以降に進むときに繰り返さない。
- `DOCUMENTS`・`ANSWERS` を書く前、停止する run の ledger を閉じる前、再開の run で前回の run のセッションを使う前にも、同じファイルの該当の項目を読む。

準備の後の 4 章の工程は、次の 1〜8 である。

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

一般 Issue で、`resume_check` の `decision` が `inherit` で、3 章で引き継いだ `selected.chain` が空でない run に適用する。再開（`resume` が真）でも `decision` が `inherit` でなければ使わない。ボードの子には適用しない。4 章の 1〜5 の代わりに、連鎖の記録から前回の Spec・Plan を探し、見つかれば引き継ぎ、見つからなければ作り直して、Task の状態を決める。照合の共通の決まり（「パスの比べ方」「置き換えの記録」「Plan が名指す Spec」「前回の記録の範囲」「Task 名の対応付け」「門が閉じた記録」「利用者の確認の記録」「記録の食い違い」）と項目 1〜4 は [resume-inherit.md](references/resume-inherit.md) にある。Spec・Plan を探す前に、同じファイルの「連鎖が空の再開」も含めて読む（2 つの節は互いに参照する）。

### 連鎖が空の再開

一般 Issue で、`resume_check` の `decision` が `inherit` で、3 章で引き継いだ `selected.chain` が空の run に適用する（前回の run が Task の commit を 1 つも取り込まずに止まった）。再開（`resume` が真）でも `decision` が `inherit` でなければ使わない。ボードの子には適用しない。4 章の 1〜5 の代わりに、前回の run の `documents.json` などから Spec・Plan を探す。「`stop` で閉じた門」の扱いもこの節にある。手順は [resume-inherit.md](references/resume-inherit.md) の「連鎖が空の再開」にあり、同じファイルの「連鎖で引き継いだ再開」の冒頭の決まりと項目 1・2・4 を使う。Spec・Plan を探す前に、2 つの節を両方読む。

### 採用した SHA との照合と隔離（`implement_task.py isolate`）

この run が PR の内容として採用した commit（採用した SHA）を基準に、依頼・検証・push を行う。今の HEAD を、採用した SHA と比べずに基準にしない。feature worktree がずれていたら、`implement_task.py isolate` が元の worktree をそのまま残し、採用した SHA から作る新しい worktree で続ける。採用した SHA の決め方、`isolate` の 2 つの形、終了コード、隔離の後の記録、失敗したときの表は [isolation.md](references/isolation.md) にある。通常の着手でも、この run で最初に照合する前（設計レビュー・Spec レビュー・Plan レビューの依頼、実装セッションの作成のうち最初に来るもの）に読み、以降の照合（Task の依頼と `accept`、検証・commit・push、PR の作成後の取り込み）でも従う。ずれや失敗が出てから読むのではない。

### 異常停止の後のレビューの復旧

詳細は `references/review-recovery.md` の同名の節にある。設計・Spec・Plan のレビューで、結果（`review.json`）の無い記録、停止未確認の記録、`recorded: false` の出力、`close` で閉じた記録の後の依頼（「閉じた後の依頼」）を扱う。停止未確認の記録の見分け方はこの節にだけ定義するので、レビューの指定の有無によらず、再開の run が既存のレビューの記録を分類する前と、この run のレビューの失敗・中断を処理する前に読む。停止を確かめるまで、`cleanup`・新しいレビュー・builder check・`decide`・Plan レビューの見送りに進まない。この節を使うことを理由に、指定の無いレビューを新しく依頼しない。

### 2 回目のレビューの担当

詳細は `references/review-recovery.md` の同名の節にある。設計の再確認（`continue` で `recheck` が真）と、Spec・Plan の再レビュー（`rereview`）を依頼する前に読む。この run の割り当てを前のレビューと比べ、利用者が別の担当を指定したときだけ理由を付けて変える。司令塔は別の担当を選ばない。必要なオプションが無い、または `fallback` だけが違うときは、設計・Spec は止まり、Plan は 2 回目を見送る。Plan の採用による先行工程の再確認には「Plan のレビュー」の 7 を使う。

### 設計のレビュー

詳細は `references/design-review.md` にある（手順 1〜7: 作業場所、依頼の JSON、依頼、採否、反映と記録、決め直しと再開、後片付け）。次のときに、その操作の前に読む。

- **新しい依頼:** `--design-review` のある run だけが、Spec と決定記録の保存後、Spec レビュー・builder check・Plan の前に依頼する（1 回目の採否で `recheck` が真ならもう 1 回）。依頼の JSON と依頼前の `isolate` の照合は「Spec のレビュー」の 2・3 と共通なので、`--spec-review` が無くても `references/spec-review.md` の 2・3 を読む。
- **既存の記録:** 再開の run は、`--design-review` が無くても、引き継いだ記録の `close`・`submit`・採否・`decide`・決め直し・`cleanup` をこの手順で行う。指定が無ければ新しい依頼はしない。
- **ほかの節からの参照:** Spec・Plan のレビューは、`recovery` が `null` の失敗と終了コード 2 の拒否に、3 の「担当の失敗からの継続」と拒否の表を使う。Plan の採用による設計の再確認は「Plan のレビュー」の 7 から入る。参照のために読んでも、指定の無い設計レビューは依頼しない。

### Spec のレビュー

詳細は `references/spec-review.md` にある（手順 1〜7。並びは「設計のレビュー」と同じ）。次のときに、その操作の前に読む。

- **新しい依頼:** `--spec-review` のある run だけが、Spec と決定記録の保存後（設計レビューを行う run ではその後）、Plan の前に依頼する。`recovery` が `null` の失敗と終了コード 2 の拒否は「設計のレビュー」の 3 を使うので、`--design-review` が無くても `references/design-review.md` の 3 を読む。
- **既存の記録:** 再開の run は、`--spec-review` が無くても、引き継いだ記録の `close`・`submit`・採否・`decide`・決め直し・`cleanup` と、読めない `repair.json` の対処をこの手順で行う。指定が無ければ新しい依頼はしない。
- **ほかの節からの参照:** 設計・Plan のレビューは、依頼の JSON（2）と、依頼前の `isolate` の照合・HEAD の食い違いの扱い（3）を共通の規則として使う。Plan の採用による Spec・builder の確認は「Plan のレビュー」の 7 から入る。参照のために読んでも、指定の無い Spec レビューは依頼しない。

### Plan のレビュー

詳細は `references/plan-review.md` にある（手順 1〜13）。次の時点で読む。

- **予算（11）:** `--plan-review` のある run は、「実行記録の準備」で `BUDGET_MINUTES` を決める前と、Plan の「実行予算」を書く前。
- **新しい依頼（1〜12）:** `--plan-review` があり、今の組に有効な採否が無く、実装に進んだ Plan でないときだけ、Plan の保存と実行方式の記録の後、実装の前に依頼する。依頼の JSON と依頼前の照合は `references/spec-review.md` の 2・3、失敗と拒否はその 3 と `references/design-review.md` の 3 を使うので、ほかの指定が無くても読む。担当や依頼の問題・枠の不足では止まらずに見送り（10）、利用者に留保された判断・利用者の中止・安全を確かめられない場合・実際の予算の上限では止まる（5）。
- **既存の記録（13）:** 前回までの run の Plan を使う run（一般 Issue の引き継ぎ、既存の Plan を再利用するボードの子）は、`--plan-review` が無くても、既存の記録を照合する前と、Plan・Spec に再開の節や実行方式を書き足す前に読む。レビューの途中は Plan・Spec の版を変えず、実装に進んだ Plan には続き・新しい依頼・見送りを行わない。
- **Spec の再確認（7）:** 採用した指摘で Spec を直したら、実装の前に、設計、次に Spec または builder の順で確かめる。
- **実装の直前（9）:** 実装に進んだ Plan を除き、依頼・記録の続き・見送りを行ったら、実装の作業領域を作る直前に `status` の `proceed` が真であることを確かめる。

### 実装の作業領域

issue-to-pr のすべての run の実装に適用する（`self`・runner の担当、`superpowers:subagent-driven-development`・`superpowers:executing-plans` のどれでも。引き継ぎかどうかによらない）。詳細は [references/implement-workspace.md](references/implement-workspace.md) にあり、Plan を書いた後、実装セッションを作る前に読む。ほかの節がこの節の項目（「台帳の書き方」など）を指すときも、同じファイルを読む。

- 実装セッションを作る前に、`implement_task.py isolate --repository` で作業 worktree を照合する（「採用した SHA との照合と隔離」）。
- 親の main worktree で `agent_tmp.py mkdir issue-<N>-implement` を 1 回実行して `IMPLEMENT_SESSION` とし、Plan の作業領域に使う（`sdd-workspace` は実行しない）。台帳（`progress.md`）と `plan.json` をここに置く。
- 台帳と `TASK_RECORD` が残る `IMPLEMENT_SESSION` は消さず、「Task の実装を runner の担当に依頼する」の 5 のとおり完全パスを報告する。最初から `self` の run も同じである。

### Task の実装を runner の担当に依頼する（`self` 以外のとき）

`implement_task.py check` の `self` が偽の run では、`superpowers:subagent-driven-development` を読み、`implement_task.py` で runner の担当に Task を 1 つずつ順に依頼する（並行しない）。詳細は [references/implement-task.md](references/implement-task.md) にあり、最初の依頼を準備する前に読む。ほかの節がこの節の番号や「失敗からの復旧」を指すときも、同じファイルの同じ番号を読む。

1. 出力先（`RUN_DIR`）
2. 依頼の JSON（`REQUEST_JSON`）
3. 依頼（`run`・`accept`・「失敗からの復旧」）
4. 確認とレビュー
5. 依頼ごとの記録と後片付け（`cleanup`・`preserve`）

- runner から引き取った Task は、3 の「失敗からの復旧」の 6 のとおり `self-start`・`record-self` で実装と記録を行う。
- 最初から `self` の run には、runner の起動と依頼ごとの後片付けを求めない。5 のうち、記録の残る `IMPLEMENT_SESSION` を消さずに完全パスを報告する規則（5 の 5）だけを適用する。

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
- **分割先（`references/`）の読み方:** スキルを読み込む機能が本体（`SKILL.md`）だけを返すランタイム（Muse Code の `read_skill` など）では、案内にある分割先は一緒に読み込まれない。本体と同じスキルのディレクトリにある `references/<名前>.md` を、通常のファイル読み込みのツールで開く。スキルのディレクトリは、ランタイムが示した本体のパスの親で、示されなければセッションを起動した checkout の `.agents/skills/issue-to-pr/` である。ほかのランタイムでも、分割先はファイルとして読む。読む時点は、冒頭の「分割先の読み方」と各節の案内で決まる。
