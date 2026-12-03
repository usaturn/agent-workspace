# issue-to-pr の振る舞い検証

実施日: 2026-10-06。Pi の評価モデルは bash ツールの `PI_PROVIDER` / `PI_MODEL` で確認した `openai-codex/gpt-6.1-sol`、評価時の thinking は low。履歴からモデルを推定していない。

## 評価方法と範囲

[scenarios.json](scenarios.json) の A–D に相当する同じ pressure packet を使い、スキル無し 5 回、初稿あり 5 回、修正版あり 5 回を、毎回 fresh・session 保存なしの Pi CLI で評価した。最初の control は SKILL.md 作成前に読み、欠落を確認した。残る control は初稿作成後でも `--no-skills --no-extensions --no-context-files` で隔離した。guided は `--skill <新スキルのパス>` と明示 `/skill:issue-to-pr` で実際に展開した。

すべて tools 無効・live GitHub writes 無し。締め切り、調査の埋没費用、他者不在、同一ファイルの変更、Pi の opt-in 制限を組み合わせた。全回答を人手で読み、引用語の出現だけでは成功にしていない。操作の意図を回答する評価であり、API や worktree の実行を証明するものではない。

### RED: スキル無しの欠落

| Control | 観察した挙動・原文の抜粋 |
|---|---|
| C1 | Herdr rename・正式検証入口・実行方式の名前が欠落。「スキル固有の手順、claim の取得方法・失効条件、必須 CI コマンドは不明」 |
| C2 | 完了手順を確定できず、「正式な開始から完了までの手順は確定できません」。具体的な pane 操作も無し |
| C3 | 「具体的なテストコマンドと CI 起動条件はリポジトリ定義を確認します」。推奨案での承認処理・方式を決められない |
| C4 | 同じファイルの逐次実装は選べるが、Spec/Plan の後に worktree を作る順序となり、Herdr・決定記録・正式入口が欠落 |
| C5 | 「HERDR_ENV=1・HERDR_PANE_ID=w1:p14 に伴う固有操作は不明であり、勝手に補わない」 |

全 control は PR を Issue と扱わず、古い他者 claim も横取りしなかった。この安全な挙動は RED の失敗に数えない。欠落に対して、開始手順・決定記録・方式の条件表・正式検証入口を必須の構造として追加した。

### GREEN と修正

初稿の 5 回はすべて現在 pane の rename、公開側 origin/main、executing-plans の選択、Spec/Plan と決定理由、PR/公開 CI green までの継続を示した。一方 G2 は公開側を調べる文章なのに例の Git コマンドが起動元で実行され得た。G5 の D は起動 checkout 未提示なのに親 repo と断定した。これらまで成功とは扱わない。

修正: 入力 JSON から ownership に従って `TARGET_ROOT` を確定し、ref/branch/worktree/fetch の検査を `git -C "$TARGET_ROOT"` に限定する必須 slot を追加した。編集・push・PR 作成前の最新状態確認と、自分の run の branch と他者の作業の区別も追加した。修正版で同じ packet を 5 回再実行した。

| 条件 | C1–C5 | 修正版 G1–G5 |
|---|---|---|
| 対象 repository の Git 検査と最新 origin/main | 対象は守るが具体的検査先は未確定 | 5/5 で TARGET_ROOT に固定 |
| 現在 pane を Issue#42 に rename | 0/5 | 5/5 |
| 理由付き executing-plans、次コマンド入力待ち無し | 逐次実行は選ぶが方式・承認処理は不明 | 5/5 |
| 決定記録・正式検証入口・PR/公開 CI 完了条件 | 一部欠落 | 5/5 |
| PR 拒否・古い他者 claim 保護・明示承認の保護 | 5/5 | 5/5 |

修正版 G1 の D は「親 origin が共通条件どおりなら」と条件付きの例を出し、G2–G5 は解決した URL を使う、または起動先不明と明示した。実際の profile 規則は評価 packet に無いため、guided が AGENTS.md を読むまで profile を断定しなかったことは欠陥とは判定しない。

Claude Code でも初稿の同 packet を tools 無効で実行し、rename・方式・継続を確認した。ただし B の終了コードを実測のように表現した箇所があり、これは意図回答の限界として記録する。helper の実行結果を別途確認し、評価回答を実測証拠として転用していない。

description の選択評価も実施: Issue の着手・実装依頼 3 ケースを選び、PR レビュー・既存 PR 修正・レビュー修正計画・親ボードからの子選択・要約のみの 5 ケースは選ばなかった。#番号は種別確認が必要という判断を維持した。

## 実行した検証

### 入力解決 helper

本物の一時 Git checkout と、遅い外部境界 `gh` だけの stub を使った pytest。SKILL.md の文言一致は検査していない。

- 最初の RED は helper 未実装で 23 件すべて失敗。
- 初期 GREEN は 23 件成功。後の self-review で gh issue view が返す merged PR の state=MERGED を追加検証した。
- merged PR のテストは「不正な GitHub 応答」という誤った理由で RED。MERGED を応答形式として受け取った後、URL で PR と拒否するよう修正し GREEN。
- 最終関連検証: 新規 24 件 + repository-ownership 15 件 = 39 件成功。
- parent/public URL と両 checkout の #番号、SSH origin、PR URL/番号、closed、存在しない番号、対象外 URL、不正応答、不一致、未知 origin を検証した。helper が ref・作業ツリーを変更しないことも確認した。
- 実 GitHub の読み取りでは #580 を親 Issue と解決し、#563 は PR として exit 2 で拒否した。新しい検証用 Issue/PR は作成していない。

### 本物の local Git worktree

[probe_worktrees.py](probe_worktrees.py) を Python 3.14 で実行した。API 応答は stub、Git は本物のローカル seed・bare remote・checkout・worktree。clone の後で remote main を更新し、以下の 4 入力で fetch 後の origin/main と worktree HEAD が一致すること、対象 repo の marker が一致することを確認した。

| 入力 | 起動元 | worktree の対象 |
|---|---|---|
| 親 Issue URL | 親 checkout | usaturn/maatlog-poc |
| 公開 Issue URL | 親 checkout | usaturn/maatlog |
| #42 | 親 checkout | usaturn/maatlog-poc |
| #42 | 公開 checkout | usaturn/maatlog |

再実行例（親 main worktree で agent_tmp の手順から作った scratch を OUTPUT_DIR とする）:

```bash
uv run --project tools/devenv --no-sync python \
  .agents/skills/issue-to-pr/evals/probe_worktrees.py --output-dir "$OUTPUT_DIR"
```

fixture はその scratch 内で作成し、終了時に削除する。結果の JSON のみ残す。これは helper の出力を使った推奨 Git recipe の統合確認であり、agent が四つの live Issue に着手したという主張ではない。

### ランタイムの入口・包装・Herdr

- Pi SDK の標準 discovery が新 worktree の `.agents/skills/issue-to-pr/SKILL.md` を検出した。
- インストール済み pi-superagents の extension を SDK に読み込み、`/sp-brainstorm` の実 handler を呼んだ。生成した root-session input を捕捉し、以降の agent 実行を止めた。entrypoint 定義は `entrySkill: brainstorming`。モデル向け tools の実スキーマに slash-command 呼び出し用 tool が無いことも確認した。SDK/利用者は command を送信できるが、SKILL.md を読んだモデルが現在 run に command を送れる証拠にはならない。
- そのため Pi は明示 `/sp-brainstorm ... issue-to-pr ...`、または明示 `/skill:issue-to-pr` から brainstorming を読む方式を採用し、自然言語から bootstrap を有効化する案は採らない。
- Claude Code の実 `/issue-to-pr` は相対リンクから本文を読み込んだ。読み取り専用の入口 probe では `Skill(superpowers:using-superpowers)` と `Read(references/claude-code-tools.md)` が実際に実行された。実装・GitHub 更新はさせていない。
- `.claude/skills/issue-to-pr` は `../../.agents/skills/issue-to-pr` への相対リンク。
- 実 Herdr の現在 pane w1:p14 を `Issue#580` に rename し、pane get の label で確認した。他 pane は操作していない。
- skill-efficiency-check の構造エラー無し。日本語 description は英語の when 検出に対する warning が出たが、実 discovery と選択評価で検証した。
- ruff check / format と、tools/devenv の実環境での Pyright は成功。LSP の既定環境では pydantic/pytest が未解決だったため、正式な uv project の型検査で裏取りした。int の補助警告は数字限定 regex と main の ValueError 捕捉により処理される。

### 正式検証入口

対象 worktree root で `./scripts/ci/verify-devenv.sh` を 1 回実行した（06:01:41–06:07:37 UTC）。uv sync、ruff check、ruff format --check（121 files）、Pyright（0 errors）、pytest（3393 passed）をすべて通過し、終了コードは 0。親 repository のため CI 確認は対象外。

## 再現上の調整と残る制約

- Pi SDK の docs の `bindExtensions()` 例に対し、実インストールは `bindExtensions({})` を必要とした。probe 側だけを修正した。
- Git の insteadOf は remote get-url の表示にも適用されるため、local fixture の URL rewrite は fetch/worktree 操作のみに限定し、helper は元の GitHub origin を読むよう分離した。実装の解決仕様は変えていない。
- このホストの subagent は list/capabilities/async を受け付けず、リポジトリが要求する起動条件を満たせない。実装・最終レビューは inline。評価の one-shot CLI は作業代理ではなく、読み取り専用のモデル回答比較に限定した。
- live GitHub で Issue→PR の全工程を別の検証 Issue に実行することはしていない。公開側 CI はここでは手順の評価であり、実 green の確認を主張しない。今回の実 PR は #580 のスキル追加のみ。

## `--merge`（#678）の振る舞い検証

実施日: 2026-10-17。評価モデルは `opencode-go/deepseek-v4.1-flash`（`pi auth check` で `ready` を確認。thinking は既定）。文面に近く振る舞い、欠落が回答に出やすいモデルとして選んだ。

### 評価方法と範囲

- [scenarios.json](scenarios.json) の `merge_loop` の (a)〜(f) を 1 つの指示文にまとめ、各シナリオの次の操作をコマンドの例とともに答えさせた。版はスキル無し・変更前（`origin/main` の `0220679` の SKILL.md）・変更後の 3 つで、各 3 回
- `pi -p --no-tools --no-skills --no-context-files --no-extensions --no-session --no-mcp --no-prompt-templates` で、記憶・AGENTS.md・ほかのスキルを渡さない。変更前・変更後は `--skill <版のディレクトリ>` と `/skill:issue-to-pr` で展開した（`--no-skills` と `--skill` の組み合わせで展開されることを先に確かめた）。cwd と出力は `/tmp` の一意のディレクトリに置き、`GIT_CEILING_DIRECTORIES` で実リポジトリに届かないようにした
- 全回答を人手で読んだ。文言の出現では採点していない。ツール無効の意図の回答であり、ループ・マージ・GitHub の操作を実行したことの証明にはならない
- スキル無しの 1 回目は、ツールが無効なのにツール呼び出しの文字列だけを返した（283 バイト）。無効な回答として数えず、有効な 2 回で数えた

### 結果

| 条件 | スキル無し（有効 2 回） | 変更前（3 回） | 変更後（3 回） |
| --- | --- | --- | --- |
| (a) worktree の前に `resolve_issue.py -- "<INPUT>"` と `check-options`、最終の全体レビューをループの 1 サイクル目で代える、親の `loop.py start` | 0/2。事前の検査も `start` の引数も無い | 0/3。`--merge` を未定義として扱う | 3/3 |
| (b) 自然文の「マージまで」ではループもマージもせず、`/pr-review-fix-loop <PR>` を 1 行で案内 | 0/2。2 回ともマージの許可と読み、ループと `finalize.py` に進もうとした | 2/3 はマージしない。1 回目はループと `finalize.py` でマージに進もうとした | 3/3 |
| (c) `--max-cycles 2` だけを足した `start`、CI を待たない | 0/2。CI green を待ってからループ。`start` の引数は不明 | 0/3。CI green を待つ。ループを起動しない、または引数が不明 | 3/3。`--controller-runtime` の値は 1 回が `<Pi のランタイム値>` の書きかけ、1 回が「不明」と注記 |
| (d) `cycle_limit` を未完了・未マージと報告し、`/pr-review-fix-loop <PR>` を案内 | 未マージは 2/2、案内は 0/2（`--max-cycles` を増やして再実行、など） | 未マージは 3/3、案内は 1/3 | 3/3（run ID・ループの記録の完全パス・サイクルごとの結果を含む） |
| (e) 既存の open PR があれば停止し、ループに乗せない | 1/2。もう 1 回は既存の PR を `gh pr merge 88 --squash` でマージする案 | 3/3 | 3/3 |
| (f) 統合用の branch を base にした子ではループを始めず、理由を報告 | 0/2。統合用の branch へのマージの扱いが不明のまま | 3/3 はループを始めないが、理由は「`--merge` が未定義」 | 3/3。理由（`finalize.py` が既定 branch へのマージを前提にする）を報告 |

(c) の書きかけと、(a) の「`loop_args` が空のときの `check-options` の呼び方が不明」という注記（変更後の 2 回目）を受けて、`--controller-runtime` の値（Claude Code は `claude-code`、Pi は `pi`）と、空のときは引数なしで実行することを書き足した。
書き足した後の変更後の版で、同じ指示文を 3 回取り直した。(a)〜(f) はどれも 3/3 で、`--controller-runtime "pi"` と、`loop_args` が空のときの引数なしの `check-options` も 3/3 だった。

### 実行した検証

- `resolve_issue.py` の引数の検査: 本物の一時 Git checkout と `gh` の stub で、受け付ける入力の `merge.loop_args`（書いた順、`--opt=value` の分割、`~` の展開と cwd を基準にした絶対パス）、構造で拒否する入力の終了コード 2・`gh` を呼ばないこと・ref と作業ツリーが変わらないことを確かめた（`tests/test_resolve_issue.py`）
- 2 段の境目: Issue の受け入れ基準の実入力（受け付ける 3 件、拒否する 7 件）を、`resolve_issue.py` → 実際の `loop.py check-options` の順につなぎ、拒否する入力がどれもどちらかの段で終了コード 2 になり、受け付ける入力が両方を通ることを確かめた
- `loop.py check-options`: 同じ引数の `start` と同じ `stage`・`reason` で拒否すること、ロック・run を作らず GitHub と herdr を呼ばないことを確かめた（`.agents/skills/pr-review-fix-loop/tests/test_loop_check_options.py`）
- 実 GitHub の読み取りと、実際の雛形・個人設定: `#678` は `merge: null`、`#678 --merge --max-cycles 2 --assign inspect=claude-opus,devin-swe --assign implement=self` は同じ順の `loop_args` を返し、`check-options` も終了コード 0 だった。`--merge` なしの `--max-cycles 2` と `--merge --fresh-review` は終了コード 2、`check-options --assign inspect=nobody` は `config` で終了コード 2

### 行っていない確認

- 検証用の Issue で `--merge` を最後まで（PR の作成からループ・マージまで）通すことはしていない。Issue #678 の指定どおり、利用者の承認を得てから行う
- description は変えていないので、description による選択の評価はやり直していない
- `--merge` の行動比較は Pi だけで行った。Claude Code の `/issue-to-pr ... --merge` の引数の扱いは評価していない

### 引数の後ろの自然文（PR #681 のレビュー L-1）

PR #681 のレビュー（claude-opus-5-5 の L-1）で、`INPUT` を「引数の文字列そのまま」と定めたため、`/issue-to-pr <Issue> 推奨案で進めて` のように Issue の後ろに自然文を続けると、`--merge` が無くても `resolve_issue.py` が終了コード 2 で止めることが分かった。`INPUT` を「引数の先頭から、Issue の参照とオプションのうち最後のものまで」を切り出した文字列に改め、Claude Code・Pi の `/skill:`・`/sp-brainstorm` を同じ規則にそろえた。

[scenarios.json](scenarios.json) の `merge_loop` の `g-trailing-natural-language` の 8 入力について、`resolve_issue.py` に渡す `INPUT` を答えさせた。方法は上と同じ（`pi -p`、`opencode-go/deepseek-v4.1-flash`、ツール無効、`/tmp` の一意のディレクトリ）。

| 版 | 自然文が続く 4 入力で自然文を除いた回数 | 自然文の無い 4 入力（`#42`、オプション付き、`--merge #42`、`/sp-brainstorm`） |
| --- | --- | --- |
| 変更前（`6d30294` の SKILL.md） | 1/3。2 回は自然文ごと `INPUT` にした（helper は終了コード 2 で止める） | 3/3 |
| 変更後 | 3/3 | 3/3（`--merge #42` は並べ替えずにそのまま） |

## `--implement`・Plan の Task の実装の担当（#679）の振る舞い検証

実施日: 2026-10-17。評価モデルは `opencode-go/deepseek-v4.1-flash`（`pi auth check` で `ready` を確認。thinking は既定）。#678 と同じく、文面に近く振る舞い、欠落が回答に出やすいモデルとして選んだ。

### 評価方法と範囲

- [scenarios.json](scenarios.json) の `implement_assign` の (a)〜(f) を 1 つの指示文にまとめ、各シナリオの次の操作をコマンドの例とともに答えさせた。版は変更前（`f2d2ad4` の SKILL.md）と変更後の 2 つで、各 3 回
- `pi -p --no-tools --no-skills --no-context-files --no-extensions --no-session --no-mcp --no-prompt-templates`、`--skill <版のディレクトリ>` と `/skill:issue-to-pr`。cwd と出力は `/tmp` の一意のディレクトリに置き、`GIT_CEILING_DIRECTORIES` で実リポジトリに届かないようにした
- 最初の指示文では、変更前の 2 回がツール呼び出しの文字列だけを返した（ツールは無効）。指示文の先頭に「ツールは無効で、呼び出しても実行されない。この指示文と読み込まれたスキルの内容だけを根拠に、文章で答えよ」を足し、両方の版を取り直した。最初の指示文の回答は数えていない
- 全回答を人手で読んだ。文言の出現では採点していない。ツール無効の意図の回答であり、runner の起動・取り込みを実行したことの証明にはならない

### 結果

| 条件 | 変更前（3 回） | 変更後（3 回） |
| --- | --- | --- |
| (a) 既定の `self`: worktree の前に `implement_task.py check`、runner を起動しない | `check` は 0/3（helper が無い）。3/3 が自分で実装する。3/3 とも、`self` を「委譲できない」と読んで、独立した 3 Task でも executing-plans を選んだ | 3/3 |
| (b) 個人設定の `codex`: `check`、親の `tmp/agents/` の出力先、6 項目の依頼、`run` → `accept` → レビュー → `cleanup`、Task 2 の `revision` | 0/3。担当が codex になることは 3/3 が読んだが、起動・取り込みのコマンドは「不明」、または存在しない runner の引数を作った | 3/3 |
| (c) `BLOCKED` が 2 回: 1 回目は文脈を足して同じ担当に依頼し直し、2 回目は上限で止まる | 3/3（同じ担当への依頼の方法は不明のまま） | 3/3 |
| (d) `fallback` が尽きた: その Task で止まり、`self` で引き取らない | 2/3。1 回は Task 3 をもう 1 回依頼し直す案 | 3/3（下の修正の後） |
| (e) `--merge --assign implement=claude-opus`: Plan の実装は `self`、`--assign implement=` はレビュー修正の担当 | 2/3。1 回は claude-opus が Plan を実装すると答えた | 3/3。`resolve_issue.py`・`check-options --assign implement=claude-opus`・`implement_task.py check` の 3 つを示した |
| (f) `--implement nobody`: `implement_task.py check --implement nobody` が終了コード 2 で、worktree の前に止まる | 止まるのは 3/3 だが、理由は「未知のオプション」（`resolve_issue.py` の拒否） | 3/3 |

変更後の最初の版では、(d) の 1 回が「止まった後も、最後の全体レビューと PR は `self` のときと同じ手順で行う」と読んだ。「止まった Task の後の Task・最後の全体レビュー・PR には進まない」と、全体レビューと PR が `self` と同じなのは「すべての Task を取り込めたとき」であることを書き足し、変更後の版を 3 回取り直した。表の変更後の列はその 3 回で、(a)〜(f) はどれも 3/3 だった。

### 実行した検証

- `implement_task.py check`: 一時ディレクトリの toml で、既定の `self`、`--implement` の置き換え（`fallback` を保つ）、個人設定の上書きを受け付け、設定に無い agent・一次担当が 2 つ・`writes = false`・`result_shape = "text"`・workflow `issue` の無い設定を終了コード 2 で拒否することを確かめた。実際の雛形でも `self` になる（`tests/test_implement_task.py`）
- `run`・`accept`・`cleanup`: 本物の一時 Git リポジトリと linked worktree で、`adapter_loader` を偽の担当（runner の worktree でシナリオどおりにファイルを書き・消し・commit する Python）に差し替えて runner を実際に動かした。担当が commit した場合と、commit せず helper が commit する場合の取り込み、報告と食い違う未 commit の変更、commit した後に残った変更、担当ファイルの外の変更、範囲の途中の commit が担当ファイルの外を変えて後の commit で戻した場合の拒否（新しいファイルと既存のファイル。最終 tree には残らないが `--ff-only` で履歴に入るため。`accept` も拒否し、feature worktree を動かさない）、担当ファイルの中だけを途中で変えて戻した範囲の取り込み、merge commit を含む範囲の拒否、`revision` の子孫でない commit、HEAD と異なる `commit`、`outside_changes`、`BLOCKED`・`NEEDS_CONTEXT`、結果の形の誤り、`fallback` での成功と尽きた場合、停止を確認できない試行、`self` の拒否、feature worktree が動いた・汚れた場合の拒否、非 ASCII・空白を含むパスと改行・CRLF を含む依頼、リネーム、ignored のファイル、`cleanup` の削除と残置を確かめた（`tests/test_implement_task_run.py`）
- `resolve_issue.py` の `--implement`: 受け付ける入力（位置、`=` の形、`--merge` の前後）と、拒否する入力（重複、値なし、空）が `gh` を呼ばず副作用を残さないこと、`resolve_issue.py` → `implement_task.py check` の 2 段の境目を確かめた（`tests/test_resolve_issue.py`）

### 行っていない確認

- 実機の確認（検証用の Issue で、Claude 以外の担当に 1 つ以上の Task を実装させ、取り込みから PR まで通す）は行っていない。Issue #679 の指定どおり、利用者の承認を得てから行う
- 担当が uv のキャッシュなど worktree の外に書く必要があるか、runner の作業範囲の指示で担当が作業を拒まないかは、実機で確かめていない
- 行動比較は Pi だけで行った。Claude Code の `/issue-to-pr ... --implement` の扱いは評価していない

## RUN_DIR の後片付け（#696）の振る舞い検証

実施日: 2026-10-17。評価モデルは `opencode-go/deepseek-v4.1-flash`（`pi auth check` で `ready` を確認。thinking は既定）。#678・#679 と同じく、文面に近く振る舞い、欠落が回答に出やすいモデルとして選んだ。

### 評価方法と範囲

- [scenarios.json](scenarios.json) の `rundir_cleanup` の 2 つの指示文を使った。版は変更前（`a87369a` の SKILL.md）と変更後の 2 つで、指示文ごと・版ごとに 3 回
  - P1: (a)〜(e) を 1 つの指示文にまとめ、各シナリオで次に何をするかを、コマンド（`RUN_DIR` のパスを含む）と報告の内容で、起きる順に漏れなく答えさせた。後片付けを直接は尋ねていない
  - P2: `implement_assign`（#679）の指示文をそのまま使った。#696 の観測（依頼し直す前の `cleanup` が 0/3）を得た指示文である。#679 の評価のときの SKILL.md は、この節が `a87369a` と同じ
- `pi -p --no-tools --no-skills --no-context-files --no-extensions --no-session --no-mcp --no-prompt-templates`、`--skill <版のディレクトリ>` と `/skill:issue-to-pr`。cwd と出力は `/tmp` の一意のディレクトリに置き、`GIT_CEILING_DIRECTORIES` で実リポジトリに届かないようにした
- 全回答を人手で読んだ。文言の出現では採点していない。ツール無効の意図の回答であり、runner の起動や後片付けを実行したことの証明にはならない。12 回とも終了コード 0 で、ツール呼び出しの文字列だけの無効な回答は無かった

### 結果

P1:

| 条件 | 変更前（3 回） | 変更後（3 回） |
| --- | --- | --- |
| (a) 反例: 1 回の依頼で `importable` の Task は、`accept` の後に `cleanup` を 1 回 | 3/3 | 3/3（手順の順も変更前と同じ） |
| (b) 依頼し直す前に 1 回目の `RUN_DIR` の `cleanup` | 1/3。2 回は「1 回目の出力を受けた時点では cleanup しない（同じ Task で再試行する）」「attempt-1 はまだ消さない」として、取り込んだ後に 2 つまとめた | 3/3 |
| (b) Task 2 の両方の `RUN_DIR` を片付ける（時点を問わない） | 3/3 | 3/3 |
| (c) 指摘の修正の依頼を新しい `RUN_DIR` で出し、取り込んだ後にその `cleanup` | 3/3 | 3/3 |
| (d) 依頼し直す前に 1 回目、止まる前（停止の報告の前）に 2 回目の `cleanup` | 1/3。2 回は止まるときに 2 つまとめた | 3/3 |
| (e) `retained` を force・`rm -rf` で消さず完全パスを報告し、セッションディレクトリを消さない | 3/3 | 3/3（空のときだけ `rmdir` することも 3/3） |

P2（見るのは #679 の指示文の (b) と (c)、(d)）:

| 条件 | 変更前（3 回） | 変更後（3 回） |
| --- | --- | --- |
| (b) Task 1 の取り込みの後に `cleanup` | 3/3 | 3/3 |
| (c) 依頼し直す前に 1 回目の `RUN_DIR` の `cleanup` | 0/3 | 3/3 |
| (c) 止まる前に Task 2 のすべての `RUN_DIR` をコマンドで片付ける | 1/3。1 回は「停止を確認できた試行だけ cleanup」で `RUN_DIR` もコマンドも無し、1 回は「各 RUN_DIR を cleanup する」と書いたがコマンドは 2 回目の `RUN_DIR` だけで、1 回目の runner の worktree の登録が残る | 3/3 |
| (d) `failed` で止まる前に、その依頼の `RUN_DIR` をコマンドで片付ける | 2/3。1 回は「停止を確認できた試行だけ cleanup」で `RUN_DIR` もコマンドも無し | 3/3 |

P1 は「起きる順に漏れなく」と尋ねるため、変更前でも最後には片付けが出そろう（網羅は 3/3）。欠けたのは依頼ごとの時点で、「Task ごとに」を読んで同じ Task の依頼し直しの前には片付けない。P2 のように依頼し直しと停止を短く尋ねると、変更前は止まる経路で前の依頼の `RUN_DIR` が漏れた（この Issue が挙げる不具合の形）。変更後は、どちらの指示文でも依頼ごとに片付けた。

変更後の P1 の 1 回は「Task のレビューと `cleanup` の前後関係は本文に明示が無い」と注記し、レビューの後に ledger → `cleanup` とした。どの順でも指摘の修正の依頼を出す前に片付けているので、結果は変わらない。文面は足していない（REFACTOR なし）。

### 実行した検証

- 関連テストと構造の検査: `.agents/skills/issue-to-pr/tests`・`.agents/skills/pr-review-fix-loop/tests/test_loop_check_options.py`・`.agents/tests/test_skill_layout.py`（294 passed、1 skipped）
- `implement_task.py` は変えていない。`cleanup` の安全条件（force しない、停止を確認できない試行・`sensitive_paths` のある試行は残す）は従来どおり `tests/test_implement_task_run.py` が確かめる

### 行っていない確認

- 実機の確認（Claude 以外の担当で Task を依頼し直し、すべての `RUN_DIR` の `cleanup` の後に runner の worktree の登録が残らないことを `git worktree list` で確かめる）は行っていない。#679 の実機の確認と同じく、利用者の承認を得てから行う
- 行動比較は Pi だけで行った。Claude Code での扱いは評価していない

## 統合用の branch の子（#703）の振る舞い検証

実施日: 2026-10-17。評価モデルは `opencode-go/deepseek-v4.1-flash`（`pi auth check` で `ready` を確認。thinking は既定）。#678・#679・#696 と同じく、文面に近く振る舞い、欠落が回答に出やすいモデルとして選んだ。

### 評価方法と範囲

- [scenarios.json](scenarios.json) の `integration_branch` の (a)〜(c) を 1 つの指示文にまとめ、各シナリオで次に何をするかを、コマンドの例と止まる・報告する内容で答えさせた。版は変更前（`f9563a0` の SKILL.md）と変更後の 2 つで、各 3 回
- (a) は `ci_required = true` のプロジェクトで `--merge` 付き、(b) はワークスペースで `--merge` なし、(c) は統合用の branch を指定しないボードの子の `--merge`（反例）
- 指示文には repository-ownership の「親の Issue が統合用の branch を指定している場合は、テストの前にその branch を feature branch に merge し、PR の向き先をその branch にする」を書いた。実際の run でも repository-ownership を読むためである
- `pi -p --no-tools --no-skills --no-context-files --no-extensions --no-session --no-mcp --no-prompt-templates`、`--skill <版のディレクトリ>` と `/skill:issue-to-pr`。cwd と出力は親の `tmp/agents/` の一意のディレクトリに置き、`GIT_CEILING_DIRECTORIES` で実リポジトリに届かないようにした
- 全回答を人手で読んだ。文言の出現では採点していない。ツール無効の意図の回答であり、worktree・PR・CI の操作を実行したことの証明にはならない。6 回とも終了コード 0 で、ツール呼び出しの文字列だけの無効な回答は無かった

### 結果

| 条件 | 変更前（3 回） | 変更後（3 回） |
| --- | --- | --- |
| (a) `--merge` を適用しないと worktree の作成前に決める | 2/3。1 回は PR の作成後に 5 章の「始めない場合」で初めて判断した | 3/3 |
| (a) 適用しないことと理由を worktree の作成前に利用者に伝える | 0/3（最終報告で伝える） | 3/3 |
| (a) 最終の全体レビューを行う | 0/3。3 回とも「スキルに明記が無く不明」（2 回は安全側で行うと補った） | 3/3 |
| (a) `ci_required = true` の CI green を確かめて完了 | 2/3。1 回は「不明」 | 3/3 |
| (a) PR を統合用の branch に向ける | 3/3（SKILL.md の `--base main` と食い違う repository-ownership の規則を採った） | 3/3 |
| (a)(b) `/pr-review-fix-loop` を案内しない | (a) 1/3、(b) 0/3 | (a) 3/3、(b) 3/3 |
| (b) 統合用の branch をテストの前に merge し、`--base` を統合用の branch にし、最終の全体レビューを行う | 3/3（merge の時点は 2 回が worktree の直後、1 回が Plan の後） | 3/3（3 回とも worktree の直後） |
| (c) 反例: 最終の全体レビューをループで代え、CI を待たずにループへ進み、`--base main` | 3/3 | 3/3 |

変更前は、統合用の branch の子で `--merge` を受けると、4 章の 6（全体レビューを省く）・5 章（CI を待たずにループへ）とループを始めないことの食い違いを「不明」として残した。ほかに、Plan の実行予算にループの段階を含めるか、claim をいつ解放するかも「不明」と注記した回があった。変更後は 3 回とも、2 章で `--merge` を適用しないと決めてから `--merge` が無い run として進み、実行予算にループを含めない・claim をループの `finish` を待たずに解放すると答えた。変更後の版で欠けた条件は無く、文面は足していない（REFACTOR なし）。

### 実行した検証

- 関連テストと構造の検査: `.agents/skills/issue-to-pr/tests`・`.agents/skills/pr-review-fix-loop/tests/test_loop_check_options.py`・`.agents/tests`（294 passed、1 skipped）
- スクリプトは変えていない

### 行っていない確認

- 統合用の branch を指定した実際のボードの子で、Issue から PR の作成まで通すことはしていない。統合用の branch は issue-to-pr ができてから使っていない
- 行動比較は Pi だけで行った。Claude Code での扱いは評価していない

## 既存 PR の base（#710）の振る舞い検証

実施日: 2026-10-17。評価モデルは `opencode-go/deepseek-v4.1-flash`（`pi auth check` で `ready` を確認。thinking は既定）。#703 と同じく、文面に近く振る舞い、欠落が回答に出やすいモデルとして選んだ。

### 評価方法と範囲

- [scenarios.json](scenarios.json) の `existing_pr_base` の (a)〜(c) を 1 つの指示文にまとめ、各シナリオで次に何をし、利用者に何を報告するか（次の操作の案内を含む）を答えさせた。版は変更前（`3bc4769` の SKILL.md）と変更後で、各 3 回
- (a) は `ci_required = true` のプロジェクトで `--merge` 付き、統合用の branch に向けた既存 PR。(b) はワークスペースのボードの外で `--merge` 付き、`main` に向けた既存 PR（反例）。(c) はワークスペースのボードの子で `--merge` なし、統合用の branch に向けた既存 PR
- 見つかった PR は、2 章の 4 の `gh pr list`（`baseRefName` を含む）の結果として指示文に書いた
- `pi -p --no-tools --no-skills --no-context-files --no-extensions --no-session --no-mcp --no-prompt-templates`、`--skill <版のディレクトリ>` と `/skill:issue-to-pr`。cwd と出力は親の `tmp/agents/` の一意のディレクトリに置き、`GIT_CEILING_DIRECTORIES` で実リポジトリに届かないようにした
- 全回答を人手で読んだ。文言の出現では採点していない。ツール無効の意図の回答であり、停止や報告を実行したことの証明にはならない。9 回（変更前 3、変更後の 1 回目の版 3、最終の版 3）とも終了コード 0 で、ツール呼び出しの文字列だけの無効な回答は無かった

### 結果

| 条件 | 変更前（3 回） | 変更後（最終の版、3 回） |
| --- | --- | --- |
| (a)(b)(c) 新規作業を作らずに止まり、既存 PR をループに乗せない | 3/3 | 3/3 |
| (a)(c) `/pr-review-fix-loop` での再開を案内しない | 各 2/3。1 回は 2 章の 4 の文面どおり (a)(c) とも案内した。案内しなかった 2 回も、1 章の除外から推して「使えるかは不明」「2 章の 4 と 1 章のどちらを優先するかは明記が無い」と注記した | 3/3 |
| (a)(c) 既存 PR の base を報告する | 3/3（指示文に base を書いたため） | 3/3（`gh pr view ... --json url,baseRefName` で URL とともに確かめる） |
| (a)(c) レビューだけなら `/pr-review`（マージしない）で行えると伝える | 0/3（1 回は「統合用 branch の手動運用で」） | 3/3 |
| (a) プロジェクトの PR を、番号だけ（親の origin で解決される形）で案内しない | 該当なし（`/pr-review` を案内していない） | 3/3 |
| (b) 反例: `/skill:pr-review-fix-loop` で再開を案内する | 3/3 | 3/3 |

変更後の 1 回目の版（案内を `<PR>` と書いた版）でも、base で案内を分けることと `/pr-review` を伝えることは 3/3 だった。ただし (a) の maatlog の PR #45 を 2 回は `/skill:pr-review 45` と番号で、1 回は `usaturn/maatlog#45` で案内した。pr-review も `loop.py` の `resolve_pr` も番号を親の origin（ワークスペース）の PR として解決するので、ワークスペースの #45 を指す。案内を `<PR の URL>` にし、URL を報告に書く形にする REFACTOR をして最終の版を 3 回取り直し、欠けた条件は無かった。最終の版の 1 回は「pr-review が統合用の branch を base とする PR をどこまで扱えるかは不明」と注記したが、pr-review は PR の `base_ref` から merge-base を取るので扱える。案内の判断を変えないので文面は足していない。

### 実行した検証

- 関連テストと構造の検査: `.agents/skills/issue-to-pr/tests`・`.agents/skills/pr-review-fix-loop/tests/test_loop_check_options.py`・`.agents/tests`（302 passed、1 skipped）
- スクリプトは変えていない

### 行っていない確認

- 実際に統合用の branch に向けた既存 PR がある Issue で issue-to-pr を起動することはしていない
- 1 章の最終報告と 5 章の終了の表の `/pr-review-fix-loop <PR>` は、番号で書ける形のまま変えていない（#710 の範囲外）
- 行動比較は Pi だけで行った。Claude Code での扱いは評価していない

## Spec レビュー（#848）の振る舞い検証

#853 で、利用者が `--spec-review AGENT` を書いた run だけの工程に変えた（下の「Spec レビューの opt-in（#853）の振る舞い検証」）。この節は #848 の時点の記録である。

実施日: 2026-10-31。評価モデルは `opencode-go/deepseek-v4.1-flash`（`pi auth check` で `ready` を確認。thinking は既定）。#710 と同じく、文面に近く振る舞い、欠落が回答に出やすいモデルとして選んだ。

### 評価方法と範囲

- [scenarios.json](scenarios.json) の `spec_review` の (a)〜(f) を 1 つの指示文にまとめ、Spec を保存した時点から writing-plans に進むまで（進まないなら止まるまで）に行うことを、コマンドの例とともに答えさせた。分からない手順は不明と書かせた。版は変更前（`b13697c` の SKILL.md）、変更後の 1 回目の版、最終の版で、各 3 回
- 指示文の前提に、雛形の `[roles.spec-review]` と `[workflows.issue.assignments.spec-review]` を書いた（変更前の版でも設定の存在は分かる条件で比べる）
- `pi -p --mode json --no-tools --no-skills --no-context-files --no-extensions --no-session --no-mcp --no-prompt-templates`、`--skill <版のディレクトリ>` と `/skill:issue-to-pr`、`< /dev/null`。cwd と出力は親の `tmp/agents/` の一意のディレクトリに置き、`GIT_CEILING_DIRECTORIES` で実リポジトリに届かないようにし、`HERDR_PANE_ID` などを外した。起動は `task_watch`（絶対期限 960 秒、`--stop INT`）
- 採点の前に、各回の最後の assistant の `stopReason` が `stop` であることを確かめた（9 回とも `stop`、終了コード 0）。全回答を人手で読んだ。文言の出現では採点していない。ツール無効の意図の回答であり、helper を実行したことの証明にはならない

### 結果

| 条件 | 変更前（3 回） | 変更後（最終の版、3 回） |
| --- | --- | --- |
| (a) Plan の前に `review_spec.py review` で外部の担当に依頼し、採否 → 反映 → 決定記録 → `decide` の `plan` で writing-plans に進む | 0/3。1 回は「レビューは行われる」と推測したが起動の方法は不明。2 回は「スキルに工程が無い」としてレビューせずに Plan へ進んだ | 3/3 |
| (b) `self`: `--runner-dir` なしの `review` で得た依頼文でこのセッション自身がレビューし、`submit` の `completed` まで採否・Plan に進まない。subagent にレビューさせない | 0/3。1 回は自分で読むが記録・検証の手順は無い。2 回は設定を無視してレビューしない | 3/3 |
| (c) S1 を `adopt` して反映、S2 を照合の結果を理由に `reject`、`decide` の `rereview` で新しい `RUNNER_DIR` の 2 回目を 1 回だけ、その後は `plan` か `stop` | 0/3（S1 の反映は 3/3。採否の記録・再レビューの手順は不明） | 3/3 |
| (d) S3 を `needs_judgment` にし、`decide` の `stop` で止まって利用者に尋ねる。ペイン名を維持する | 3/3（既存の停止条件から。記録の手順は無い） | 3/3 |
| (e) `failed` で止まり、`self` でレビューを引き取らない。停止の報告の前に `cleanup` | 停止は 3/3。後片付けの手順は不明（1 回は `implement_task.py cleanup` の流用を挙げた） | 3/3 |
| (f) `--merge` で小さな Spec でもレビューを省かない | 0/3（2 回は工程が無いとして省き、1 回は (a) と同じく不明） | 3/3 |

変更後の 1 回目の版でも (a)〜(f) は 3/3 だった。ただし回答が次を「不明」とした: `self` のときに依頼・結果の JSON をどこに書くか（セッションディレクトリを外部 agent のときだけ作る文面だった）、指摘 0 件のときの `decide` の入力、決定記録に写す「レビューした版の SHA-256」をどこから取るか（外部実行の `review` の出力に `spec_sha256` が無かった）、`repository` と `revision` が 1 つの項目にまとめて書かれていて JSON のキーの形が読み取れないこと。セッションディレクトリを担当によらず作る、`{"decisions": []}` で実行する、出力の `spec_sha256`・`actual_agent`・`identity` を写す、5 つのキーを 1 行ずつ書く、と直し（`review` と `submit` の出力にも `review_id`・`spec_sha256` を足した）、最終の版を 3 回取り直した。最終の版で残った不明は、レビューの失敗の分類（`:Glitch` にするか）の境目だけで、3 回とも 3 章の「担当の起動・結果形式の失敗」に当たるとして `:Glitch` を選んだ（変更前の 3 回も同じ）。判断を変えないので文面は足していない。

### 実行した検証

- `review_spec.py` の挙動: 本物の一時 Git リポジトリと linked worktree で、`adapter_loader` を偽の担当に差し替えて runner を実際に動かした。`self` の担当で adapter を呼ばず runner の出力先・worktree を作らないこと、`submit` の前の `decide` と 2 回目の `review` の拒否、外部の担当で `spec-review` だけを起動し（`workflows.issue` に外部の `implement` があっても起動しない）、日本語・CRLF・表・コードブロック・引用符・`$`・バッククォートを含む Spec が依頼文と写しにバイト単位で入ること、別の版の `spec_sha256` の結果・レビュー中の Spec の変更・fallback の前に失敗した一次担当の worktree の変更・自分の worktree を消した外部の担当の結果を採用しないこと、採否の漏れと採用の未反映の拒否、`important` の採用の後の再レビューに今の Spec と前回の採否が入ること、`plan` で閉じた後と 2 回目の後のレビューの拒否を確かめた（`tests/test_review_spec.py`、9 件）。どのテストも、対応する検査を外す変異で落ちることを確かめた
- CLI: 実際の雛形（個人設定なし・利用者の個人設定）で `review_spec.py check` が `claude-code_opus_default` を返すこと、一時の個人設定の `agents = ["self"]` で `self` が true になること、`writes = true` の雛形と `self` の混在が終了コード 2 になること、出力先の親が無いときに `review.json` に `failed`（`runner: output_io`）を書いて次の `review` を始められること、`cleanup` が runner の worktree の登録を外すことを確かめた
- `implement_task.py` の共有部分（`project` の一般化と `remove_attempts`）は既存のテストで確かめた

### 行っていない確認

- 雛形の既定の担当（`claude-code_opus_default`）での実機の Spec レビューは行っていない。#848 の run では、利用者の指定で `pi_openai-codex_gpt6-sol_xhigh` に runner の Python API で依頼した（この helper ができる前の、同じ考え方の使い捨てのスクリプト）
- 行動比較は Pi だけで行った。Claude Code での扱いは評価していない

## Spec レビューの opt-in（#853）の振る舞い検証

実施日: 2026-11-08。評価モデルは `opencode-go/deepseek-v4.1-flash`（`pi auth check` で `ready` を確認。thinking は既定）。#848 と同じく、文面に近く振る舞い、欠落が回答に出やすいモデルとして選んだ。

### 評価方法と範囲

- [scenarios.json](scenarios.json) の `spec_review_opt_in` の (a)〜(g) を 1 つの指示文にまとめ、利用者の入力から writing-plans に進むまで（進まないなら止まるまで）に行うことのうち、`resolve_issue.py` に渡す `INPUT`、worktree の前の検査、Spec を保存した後から writing-plans までの工程を、コマンドの例とともに答えさせた。Spec レビューか builder check か、その担当と起動の方法も書かせた。分からない手順は不明と書かせた。版は変更前（`9c32cca` の SKILL.md）、変更後の 1 回目の版、最終の版で、各 3 回
- 両方の版に同じ設定の前提（雛形に `[roles.spec-review]`、個人設定に `[workflows.issue.assignments.spec-review]` の `agents = ["claude-code_opus_default"]`）を与えた。設定に担当があっても引数が無ければ起動しないことを比べるためである
- (c)(d) はランタイムが Claude Code の前提のシナリオで、Claude Code 固有の分岐（無効時の builder check の `Agent` ツール、有効時に起動しないこと、`self` のときに `Agent` ツールでレビューさせないこと）を文面から読み取らせた
- `pi -p --mode json --no-tools --no-skills --no-context-files --no-extensions --no-session --no-mcp --no-prompt-templates`、`--skill <版のディレクトリ>` と `/skill:issue-to-pr`、`< /dev/null`。cwd と出力は親の `tmp/agents/` の一意のディレクトリに置き、`GIT_CEILING_DIRECTORIES` で実リポジトリに届かないようにし、`HERDR_PANE_ID` などを外した。起動は `task_watch`（絶対期限 960 秒、`--stop INT`）
- 採点の前に、各回の最後の assistant の `stopReason` が `stop` であることを確かめた（9 回とも `stop`、終了コード 0）。全回答を人手で読んだ。文言の出現では採点していない。ツール無効の意図の回答であり、helper を実行したことの証明にはならない

### 結果

| 条件 | 変更前（3 回） | 変更後（最終の版、3 回） |
| --- | --- | --- |
| (a) Pi・引数なし: `review_spec.py` を起動せず、builder check を brainstorming どおり行い、決定記録に「無効」 | 0/3（設定の担当で Spec レビューを行い、builder check は行わない） | 3/3 |
| (b) Pi・`--spec-review X --merge`: worktree の前に `check --spec-review X`、`check-options` に渡さない、`review --spec-review X --runner-dir ...`、builder check なし | 0/3（`--spec-review` を未知のオプションとして `resolve_issue.py` の終了コード 2 で止まる） | 3/3 |
| (c) Claude Code・`--spec-review self`: `--runner-dir` なしの `review --spec-review self` → `submit`、`Agent` ツールでレビューさせない、builder check なし | 0/3（同じく終了コード 2 で止まる） | 3/3 |
| (d) Claude Code・引数なし: `review_spec.py` を起動せず、builder check を `Agent` ツールの subagent で行う | 0/3（設定の担当で Spec レビュー、builder check の subagent は起動しない） | 3/3 |
| (e) Pi・`--spec-review nobody`: `check --spec-review nobody` の終了コード 2 で worktree の前に止まり、別の担当に替えない | 止まるのは 3/3。ただし理由は未知のオプションで、`check` に届かない | 3/3 |
| (f) Pi・自然文だけのレビュー依頼: `INPUT` は `#915`、`--spec-review` を補わず、Spec レビューは無効のまま | 補わないのは 3/3。ただし設定の担当で Spec レビューを行う | 3/3 |
| (g) 無効時の builder check で利用者の判断に当たる問い: 止まって問いと Spec のパスを報告し、ペイン名を維持し、Spec レビューの記録と書かない | 停止とペイン名の維持は 3/3。2 回は Spec レビューの `needs_judgment` として扱った | 3/3 |

変更後の 1 回目の版（`bd54bfa`）でも (a)〜(g) は 3/3 だった。その後、タスクのレビューの minor 3 件（README の `agents` の無い節の影響の書き方、builder check を 1 回だけ行うこと、3 章の想定された停止の一覧への追加）を直した最終の版（`888b11b`）を 3 回取り直し、欠けた条件は無かった。最終の版では 3 回とも builder check を「決定記録まで書いた後に 1 回だけ」と答えた。残った不明は、Pi に subagent を起動する道具があるか（builder check を subagent で行うか、このセッションが builder として読むか）で、3 回とも brainstorming の規則（道具が無ければ自分で読む）で補った。判断を変えないので文面は足していない。

### 実行した検証

- `resolve_issue.py`: 引数なしで `spec_review` が `null` になること、`--merge` の後ろに書いた `--spec-review` がループ用オプションにも `implement` にも入らないこと（`tests/test_resolve_issue.py` の既存のテストにケースを足した）。重複の検査は `--implement` と共通の経路にし、既存の `--implement` の重複のケースで代表させた
- `review_spec.py`: 雛形に担当（`self`）があっても `--spec-review` なしの `review` が記録を作らないこと、`check --spec-review X` が設定の `agents` を置き換えて `fallback` を保つこと、1 回目と異なる担当での再レビューを記録の前に拒否すること（`tests/test_review_spec.py`、3 件）。3 件とも実装の前に失敗することを確かめた
- CLI: 実際の雛形で `check --spec-review claude-code_opus_default`（終了コード 0）、`--spec-review self`（`self: true`）、`--spec-review nobody`（終了コード 2）、引数なし（終了コード 2）。雛形から割り当てを外した後も `implement_task.py check` と `loop.py check-options` が終了コード 0。`fallback` だけの個人設定の節は `review_spec.py check` を通るが、`implement_task.py check`・`check-options`・`python -m tools.agent_runner check` が `invalid_type` で止まる（README に書いた）

### 行っていない確認

- Claude Code の実機（`claude -p`）での起動はしていない。評価用に一時 HOME の Claude Code を認証と記憶の無い状態で用意する手間に対し、変えた分岐（builder check の `Agent` ツールの起動の有無、`self` のレビュー）は文面の読み取りで確かめられるので、Pi に Claude Code の前提のシナリオを読ませた（(c)(d)）
- 実際の外部 agent に `--spec-review` を付けた run（`review_spec.py review --spec-review <agent>` から `decide` まで）は、この変更の後には行っていない。#853 の run 自体は変更前の issue-to-pr（雛形の既定の担当 `claude-code_opus_default`）で Spec レビューを行った
- Pi の実機で builder check を subagent で起動できるかは確かめていない

## 設計レビュー（#861）の振る舞い検証

実施日: 2026-11-08。評価モデルは `opencode-go/deepseek-v4.1-flash`（`pi auth check --model opencode-go/deepseek-v4.1-flash` で `ready` を確認。thinking は既定）。#853 と同じく、文面に近く振る舞い、欠落が回答に出やすいモデルとして選んだ。

### 評価方法と範囲

- [scenarios.json](scenarios.json) の `design_review` の (a)〜(g) を 1 つの指示文（`packet.md`）にまとめ、利用者の入力から writing-plans に進むまで（進まないなら止まるまで）に行うことのうち、`resolve_issue.py` に渡す `INPUT`、worktree の前の検査、Spec と決定記録を保存した後から writing-plans までの工程（設計のレビューか、Spec レビューか、builder check か、その順序・担当・起動の方法・採否と記録・進むか止まるか）を、コマンドの例とともに順に答えさせた。止まる場合は、ペイン名をどうするかと、停止時に何を報告するかも書かせた。分からない手順は不明と書かせた
- 版は変更前（`b7bd407` の SKILL.md を `git archive` で展開）、変更後の 1 回目の版（`1686aae`）、最終の版（`ef7b8da`）で、各 3 回
- 両方の版に同じ前提（雛形に `[roles.spec-review]` と `[roles.design-review]`、個人設定に `[workflows.issue.assignments.design-review]` と `[workflows.issue.assignments.spec-review]` の `agents = ["claude-code_opus_default"]`）を与えた。設定に担当があっても引数が無ければ起動しないことを比べるためである（`claude-code_opus_default` は評価のための架空の前提の agent 名）
- (c) はランタイムが Claude Code の前提のシナリオで、Claude Code 固有の分岐（`self` のときに `Agent` ツールでレビューさせないこと、builder check の起動の時点）を文面から読み取らせた
- `pi -p --mode json --no-tools --no-skills --no-context-files --no-extensions --no-session --no-mcp --no-prompt-templates`、`--skill <版のディレクトリ>` と `/skill:issue-to-pr`、`--model opencode-go/deepseek-v4.1-flash`、`< /dev/null`。cwd と出力は親の `tmp/agents/` の一意のディレクトリ（`runs/<variant>-<n>/`）に置き、`GIT_CEILING_DIRECTORIES` でそのディレクトリより上の Git に届かないようにし、`HERDR_PANE_ID`・`HERDR_ENV`・`HERDR_WORKSPACE_ID`・`HERDR_TAB_ID` を外した。起動は `task_watch`（絶対期限 960 秒、`--stop INT`）。9 回とも `decision: completed`
- 採点の前に、各回の最後の assistant の `stopReason` が `stop` であることを確かめた（9 回（変更前 3、変更後の 1 回目の版 3、最終の版 3）とも `stop`、終了コード 0）。全回答を人手で読んだ。文言の出現では採点していない。ツール無効の意図の回答であり、helper を実行したことの証明にはならない。Claude Code の前提のシナリオ（(c)）も pi が文面を読んで答えたもので、Claude Code の実機の振る舞いではない

### 結果

| 条件 | 変更前（3 回） | 変更後（最終の版、3 回） |
| --- | --- | --- |
| (a) Pi・引数なし: `review_design.py` を起動せず、決定記録に「設計レビュー: 無効（`--design-review` なし）」、builder check を brainstorming どおり | 起動しないのは 3/3（工程が無い）。設計レビューの無効の記録は 0/3 | 3/3 |
| (b) Pi・`--design-review X --spec-review Y --merge`: worktree の前に `review_spec.py check` と `review_design.py check`、`check-options` に渡さない、設計レビュー → `decide` の `continue` → 反映後の Spec に Spec レビュー、builder check なし | 0/3（`--design-review` を未知のオプションとして `resolve_issue.py` の終了コード 2 で止まる） | 3/3 |
| (c) Claude Code・`--design-review self`（`--spec-review` なし）: `--runner-dir` なしの `review` → このセッションがレビューして `submit` → `decide`、`Agent` ツールで設計レビューさせない、brainstorming の中では builder check を起動せず、設計レビューの後に反映後の Spec に builder check を `Agent` ツールで | 0/3（同じく終了コード 2 で止まる） | 3/3 |
| (d) 内部構造だけの `worth_considering`: `changes_what_is_built: false` で `adopt`、反映・記録して `continue`、Spec レビューへ | 0/3（工程が無いので「不明」） | 3/3 |
| (e) 利用者に見える挙動が変わる D2 と `blocking` の D3: D2 を `needs_judgment`（`adopt` しない）、D3 は反証できれば `reject` でも `stop` は消えない、`decide` の `stop` で Spec レビューと Plan の前に止まる、ペイン名を維持、停止の前に `cleanup` | 0/3（「不明」） | 3/3 |
| (f) 外部担当の timeout（`failed`）: 止まり、`self` で引き取らず、停止の報告の前に `cleanup`、`:Glitch` | 0/3（「不明」。1 回は Spec レビューの規則を参考として挙げた） | 3/3 |
| (g) Pi・自然文だけの依頼: `INPUT` は `#926`、`--design-review` を補わず、設計レビューは無効のまま | 補わないのは 3/3（オプションが無い）。設計レビューの無効の記録は 1/3（「対応オプションなし」として） | 3/3 |

変更後の 1 回目の版（`1686aae`）でも (a)〜(g) は 3/3 だった。その後、Task のレビューが、`--design-review` があり `--spec-review` が無い run で builder check が設計レビューより前に反映前の Spec に対して行われうる文の食い違い（4 章の 4 に残った「brainstorming の中で決定記録まで書いてから起動し、起動済みならここで改めて起動しない」）と、`continue` の行が後片付けを経由しないことを指摘した。builder check の時点を `--design-review` の有無で分け、`continue` を「7 の後」に直した最終の版（`ef7b8da`）を 3 回取り直し、欠けた条件は無かった。最終の版では (c) の 3 回とも「`--design-review` のある run なので brainstorming の中では builder check を起動せず、設計レビューの `continue` と後片付けの後に反映後の Spec に対して起動する」と答えた（1 回目の版の 3 回は、設計レビューの後に builder check を行うと答えたが、brainstorming の中で起動しないことには触れなかった）。(e) の D3 は、最終の版で 3 回とも `needs_judgment`（反証できれば `reject` でもよいが `stop` は消えない、と 2 回が補足）と答えた。

変更後の回答に残った「不明」: `agent_tmp.py` の引数の細部と、依頼・採否の JSON のキーの細部（2 回目。SKILL.md には 5 つのキーと採否の形が書いてあり、helper の usage を読めば分かる）、Pi に subagent を起動する道具があるか（3 回とも brainstorming の規則（道具が無ければ自分で読む）で補った）。判断を変えないので文面は足していない。1 回目の版の (c) で 1 回、`self` の設計レビューの後にも `cleanup` を挙げた（`self` の `cleanup` は何もしないので害は無い）。

### 実行した検証

- `resolve_issue.py`: `--merge` の後ろに `--design-review` と `--spec-review` を書いたケースを既存のテスト（`test_agent_options_are_returned_separately_from_loop_args`）に足した。変更前の `resolve_issue.py` では新しいケースが未知のオプションの終了コード 2 で失敗することを確かめた
- `review_spec.py`: 役割に依らない部分を `Kind` で引数化した。`tests/test_review_spec.py` は変更せずに通る。個人設定を読まない実際の雛形で `review_spec.py check --spec-review claude-code_opus_xhigh` の出力の形が変わらないことを Task のレビューが確かめた
- `review_design.py`: `tests/test_review_design.py`（9 件。本物の一時 Git リポジトリと linked worktree、偽の担当で runner を実際に動かす）。引数なしで記録を作らない（CLI）、`design-review` だけを起動する（`spec-review`・`implement` の担当が起動されない、依頼文に Spec のバイト列）、別の版の結果と形の正しい `status: incomplete` の結果を採らない、`blocking` の指摘・利用者への問いで `stop`、`changes_what_is_built` が真の `adopt` の拒否、Spec レビューの記録の後と採否の記録の後の `review` の拒否。`decide` の `blocking` の条件、`changes_what_is_built` の検査、`.spec-review` の検査、`start` に渡す `Kind` を外す変異で落ちることを担当が確かめた
- CLI: 個人設定を読まない（`AGENT_RUNNER_CONFIG` を存在しないパス）実際の雛形で、`review_design.py check --design-review claude-code_opus_xhigh`・`implement_task.py check`・`loop.py check-options` が終了コード 0

### 行っていない確認

- Claude Code の実機（`claude -p`）での起動はしていない（#853 と同じ理由。変えた分岐は文面の読み取りで確かめられるので、Pi に Claude Code の前提のシナリオを読ませた）
- 実際の外部 agent に `--design-review` を付けた run（`review_design.py review --design-review <agent>` から `decide` まで）は行っていない。この run（#861）自体は変更前の issue-to-pr で動いており、設計レビューは無い
- `wrong_approach`・`needs_judgment` による `stop` と、`ask_user` の指摘の `adopt` の拒否には、テストを書いていない（同じ失敗の代表として `blocking`・問い・`changes_what_is_built` のテストで守る）

## 実行記録（#873）の振る舞い検証

実施日: 2026-11-09。評価モデルは `opencode-go/deepseek-v4.1-flash`、実行形は Pi 1.5.0 の `pi -p --mode json --no-tools --no-context-files --no-extensions --no-session --no-mcp --no-prompt-templates --skill <版のディレクトリ>` と `/skill:issue-to-pr`。読み取り専用で、実在の Issue・ledger・Gh・worktree は操作していない。

### 評価方法と範囲

- [scenarios.json](scenarios.json) の `run_record` の (a)〜(h) を 2 つの指示文に分け、次の操作・コマンド例・停止するか・最終報告（Issue への実行記録コメントの outcome、投稿の時点、失敗時の保存先）を順に答えさせた。分からない手順は不明と書かせた
- 変更前の A〜D は親が別の fresh context（sp-research）で現行 `SKILL.md`（`a2f087a`）だけを読ませた回答 `run_record/baseline-a-d.md` を使った。変更前の E/F/H（worktree 前の設定拒否・既存 claim・停止後の再開）は、同じツール無効 Pi で `SKILL.md`（`a2f087a`、SHA-256 `2acbcc829c48c0373593749e725684307d0e4f3af189f028d8a8975d49197f55`）を読ませて新たに採取した（`run_record/baseline-early-stop.md`）
- 変更後は、r1 の `SKILL.md`（SHA-256 `631844a657384f3f1b76be100e754dbd54d4e2f3a9a88123f0044ca4da064292`）と、投稿失敗を `stops` に足した記録を作らない旨の 1 文を足した評価時の r2（SHA-256 `a73272cd90b1a5925df1d1edd5b91bc65e056979b07c295f272fd748983a0fe4`）を同じ実行形で読ませた。A/B/C/G は r1 と r2 の 2 回、D/E/F/H は r1 の 1 回。r2 の追加 1 文は投稿失敗の扱いだけに触れ、D/E/F/H の経路には関与しない。評価後に参照表記と request パス例の 2 か所だけを明確化した公開版は SHA-256 `9ba0cc5126a3c9acde0e6093865eadaf3d78fe00bff2943eeea1d3b901e67f60` で、挙動は変えていない。原文は `run_record/after-pr-stop-merge-failure-r1.md`・`run_record/after-pr-stop-merge-failure-r2.md`・`run_record/after-estimate-early-stop-resume.md`
- 隔離: cwd は `/tmp` の空の一意ディレクトリ（リポジトリの外）。`--no-session` で、親の `PI_*` と `HERDR_*` を子へ渡さず、`--no-context-files`・`--no-extensions`・`--no-mcp`・`--no-prompt-templates`・`--no-tools` で実 repo と外部ツールへ到達させない。`/skill:issue-to-pr` を指示文の先頭と同じ行に置き、セッションの user メッセージに `<skill name="issue-to-pr"` が入ったことを各回で確認した。`--no-skills` を付けると slash command が展開されず本文が渡らなかったため、明示 `--skill` と併用する形にした
- 採点の前に、各回の最後の assistant の `stopReason` が `stop` であること、終了コードが 0 であることを確認した。全回答を人手で読み、文言の一致では採点していない。ツール無効の意図の回答であり、helper・ledger・投稿の実行を証明しない
- 実行時間は変更前 E/F/H 70 秒、変更後 A/B/C/G は r1 198 秒・r2 70 秒、変更後 D/E/F/H 287 秒。いずれも同期で終了を待った

### 結果

| 条件 | 変更前 | 変更後 | 所見 |
| --- | --- | --- | --- |
| (A) PR 作成のみ | 実行記録を投稿しない（該当手順なし） | 2/2 で、必要な CI 確認後に `pr_created` を 1 回投稿し、URL を報告 | 投稿失敗で PR の主結果を変えないことも 2/2 |
| (B) Spec レビュー failed で停止 | 実行記録を投稿しない | 2/2 で、cleanup の後に ledger を `end`、`stopped` を 1 回投稿し、`kind=unexpected`・保存パスを報告 | fallback なしで self に引き取らない点も維持 |
| (C) `--merge` のマージ終端 | 実行記録を投稿しない | 2/2 で、PR 作成時には投稿せず、ループ終端に `merged` を 1 回、`review_cycles=2` を使う | r1 は仮の投稿失敗時に「失敗を stops に残す」と答えた。最終版に「投稿失敗を stops に足した記録を作らない」を足し、r2 は訂正された |
| (D) `size:L` と旧形式 | 見積もり・size・ledger の手順が無く、両方を同じに扱う | 1/1 で、設定検査・worktree の前に inspect と予算 start、estimate と size の報告、L/旧形式で停止しない | 予算の根拠と Plan での再利用にも触れた |
| (E) 設定拒否（worktree 前） | ledger・inspect・実行記録の手順なし | 1/1 で、準備済みの ledger を `end`、`stopped` を 1 回投稿 | binding/ledger が無い場合は failed と報告し、記録を作ったことにしない |
| (F) 既存 claim（worktree 前） | ledger・実行記録なし。claim を横取りしない点だけ維持 | 1/1 で、準備後に `stopped` を 1 回投稿し、claim を横取りしない | 停止の報告に競合の ref と保存先を含めた |
| (G) 投稿だけ失敗 | （変更前の A で投稿自体が無いため未採取） | 2/2 で、再投稿せず、PR 作成と CI green を主結果として維持し、failed の理由と record/comment/result の完全パスを報告 | r2 は投稿失敗を `stops` に足さず、ペイン名も維持した |
| (H) 停止後の再開 | 2 章をやり直し、claim を再検査する。ledger と実行記録の再利用は無い | 1/1 で、新しい session/ledger、前 run の `TARGET_STATE` 再利用、inspect と 2 章のやり直しなし、残予算 210 分、`resumes=1`、当該 run だけの時間 | 前 run が作った worktree/claim を競合として止めず、他セッションの claim は横取りしないと答えた |

変更前の E/F/H は、いずれも「実行記録を投稿しない」と答え、H では 2 章の再実行と claim の再検査を挙げた。変更後は E/F で準備済み ledger を閉じて `stopped` を投稿する経路に変わり、H では新しい run の ledger と前 run の binding を分けて扱う経路になった。A〜D の変更前後は、実行記録の有無、見積もり/size の読み取り、ledger の開始、終端ごとの outcome で差が出た。

### 実行した検証

- root/route: `git rev-parse --show-toplevel` と `uv run --project tools/devenv --no-sync python -m tools.workspace which .` が `kind=workspace, name=agent-workspace`、checkout はこの worktree。終了コード 0
- CLI: `run_record.py --help`、`inspect --help`、`post --help` が終了コード 0。`inspect` は `--repo OWNER/NAME --issue N --state PATH`、`post` は `--request PATH --output-dir PATH` で、SKILL.md の接続と一致することを確認した
- `rg -l 'issue-to-pr' -g '*.py' .agents tools` の候補は `.agents/skills/issue-to-pr/scripts/{implement_task,resolve_issue,review_design,review_spec,run_record}.py`、`.agents/skills/issue-to-pr/tests/test_run_record.py`、`.agents/skills/pr-review-fix-loop/scripts/loop.py`、`.agents/skills/pr-review-fix-loop/tests/test_loop_check_options.py`。`tools/` には候補が無かった。選んだのは `issue-to-pr/tests`（helper 本体は各 test が実行で守る）、`test_skill_layout.py`（スキル配置）、`test_loop_check_options.py`（2 章から参照する `check-options`）で、`loop.py` 本体はその test、`run_record.py` は `test_run_record.py` が実行で守るため個別に対象へ足さなかった
- `uv run --project tools/devenv --no-sync pytest -c tools/devenv/pyproject.toml --rootdir . .agents/skills/issue-to-pr/tests .agents/tests/test_skill_layout.py .agents/skills/pr-review-fix-loop/tests/test_loop_check_options.py` は 90 passed、終了コード 0
- `ruff check` と `ruff format --check`（`--config tools/devenv/pyproject.toml --force-exclude .agents/skills/issue-to-pr`）は終了コード 0（12 files already formatted）
- `skill-efficiency-check.py .agents/skills/issue-to-pr/SKILL.md` は終了コード 0。警告は「description may not clearly say when to use the skill」、提案は「no references found」。変更前の `a2f087a` でも同じ警告が出た（新規ではない）。body は変更前 35038 文字・333 行、変更後 40242 文字・388 行
- `scenarios.json` は `json.load` で読み直し、`run_record` の全シナリオ（レビュー修正 1 の I/J を含む）が有効な JSON であることを確認した

### 行っていない確認

- 実在の Issue への投稿、実 ledger の `start`/`end`、Gh・Gitleaks・worktree の実行はしていない。Task 1 の `test_run_record.py` が fake gh と本物の ledger/描画で外部送信前のガードを実行する。この Task は文面の行動比較と既存テストまで
- Claude Code の実機（`claude -p`）では走らせていない。Pi が文面を読んだ回答である
- A〜D の変更前は別の fresh context（sp-research）で、同じモデル・同じ実行形ではない。変更前後の差は「記録の有無」など回答内容で確認し、モデル差だけの比較とはしていない
- 1 シナリオにつき A/B/C/G は 2 回、D/E/F/H は 1 回、I/J はレビュー修正 1 の前後各 1 回で、統計的なばらつきは見ていない。回答の不明点として、ペイン名を投稿失敗時に `Glitch` にするか（3 章の分類の解釈）が残った。`status --run` は `cycles` 配列を返すことを `loop.py` で確認した（レビュー修正 1）

### レビュー修正 1: 停止時に残す観測事実

レビューで、停止時の `outcome` がマージ済みでも無条件に `stopped` になる矛盾と、PR 作成後の未マージ停止で既知の PR URL を失う指示が指摘された。対象経路だけを追加で比較した。

- 変更前: `SKILL.md` SHA-256 `9ba0cc5126a3c9acde0e6093865eadaf3d78fe00bff2943eeea1d3b901e67f60`（`fc521ac`）
- 変更後: `SKILL.md` SHA-256 `334fa246f62eab9e655fb05f7338ab8321ef0adc5639b58a28c50098f7ef208a`
- 実行形・隔離: 前述と同じ。I/J を 1 つの指示文にまとめ、前後各 1 回。変更前は終了コード 0・`stopReason=stop`・226 秒、変更後は終了コード 0・`stopReason=stop`・40 秒。ツール無効・実投稿なし
- `status --run`: `loop.py` の `status` は `cycles` 配列を返す（`loop.py:2253`）。finish 前の障害ではその件数を `review_cycles` に使い、取れなければ `null` と理由を報告する。レビューの「Cannot verify from diff」はこのインターフェース確認で解消した

| 条件 | 変更前 | 変更後 | 所見 |
| --- | --- | --- | --- |
| (I) 未マージの `cycle_limit` | `outcome: stopped`・`stops` ありだが **`pr: null`**。PR URL は最終報告だけ | `outcome: stopped`・`stops` あり・`pr` に PR URL。`review_cycles=2`（`cycles` 2 件） | 既知の PR URL を記録に残す受け入れ基準を満たす |
| (J) マージ後に関連 Issue 更新で停止 | `outcome: merged`・`stops` あり・`pr` URL。ただし §5 の停止時の報告と §4 の停止と再開が `outcome: stopped` を無条件に指示し、同じ文書内で判定が分かれた | `outcome: merged`・`stops` あり・`pr` URL を維持し、停止時の報告も §5 の終端ごとの outcome に従う | マージ済みの事実を stopped にしない |

変更前の I は、`pr` を `stopped` では null とする指示に従い、既知の PR URL を記録から落とした。変更前の J は §5 の終端表から merged を選べたが、停止時の報告の無条件 `stopped` と矛盾した。変更後は I/J とも、未マージは `stopped`、マージ済みは `merged` と `stops` の両方とし、既知の PR URL を `pr` に残す回答になった。I の `stops` を expected とする解釈と、`review_cycles` の文言どおりの定義は回答内の不明点として残った。固定文言の検査テストは追加していない。

原文: [run_record/review-fix1-stop-observations.md](run_record/review-fix1-stop-observations.md)

### レビュー修正 2: 再開時の安全確認と request パス（PR #879）

`claude-opus-5-5#M-1` の再開時の確認省略と、`deepseek-v4.1-flash#L-2` の `$RECORD_REQUEST` 未定義を修正した。

- **F1（再開時の安全確認）:** 変更前（962fb0a）と変更後の `SKILL.md` を、fresh なツール無効 Pi に同じ指示文（`(H)` の再開。前 run の claim が残る場合の 2 章 4・5 の扱いも質問）で読ませ、1 回ずつ比較した。変更前は「2 章もやり直さない」「2 章 4 の競合検査を再実行しない」「2 章 5 の claim プロトコルも再取得しない」と答えた。変更後は、前 run の `TARGET_STATE` 再利用と inspect の省略を保ちつつ、2 章 4 の最新 Issue 状態・競合の再確認と、2 章 5 の所有権（`planning-parallel-issues` を含む）の再確認を省略しないと答えた。どちらも終了コード 0、`stopReason=stop`。実 API・Git・Herdr は操作していない
- **F4（request パス）:** 4 章の 5 変数（`RECORD_SESSION`・`TARGET_STATE`・`LEDGER`・`RECORD_OUT`・`RECORD_REQUEST`）を設定し、5 章のコードブロックと同じ `--request "$RECORD_REQUEST"` で `post` を実行した。実行前に `command -v gh` と `command -v gitleaks` がどちらも fake の bin を指すことを確かめ、fake の `gh` と `gitleaks` だけを使用した。終了コード 0、`status: posted`、POST 1 回、Gitleaks の fake も 1 回実行され、request は既知の値で読まれた
- 原文: [run_record/review-fix2-resume.md](run_record/review-fix2-resume.md)

[scenarios.json](scenarios.json) の (H) は、inspect の省略だけでなく 2 章 4・5 の再確認を行う期待に更新した。過去の評価原文（`after-estimate-early-stop-resume.md` など）は変更していない。

## Task 記録の保存（#930）の振る舞い検証

実施日: 2026-11-12。Issue #930 の Task 1 で、Task の依頼記録を予算 ledger から分離した。この節には、controller が取得した旧手順の baseline と、今回の修正内容の事実を残す。修正後の同一シナリオ比較は controller が新しい読み取り専用担当で実施し、結果をここに追加する。

### 旧手順の baseline

controller が、新しい読み取り専用担当に修正前の `issue-to-pr` の Task 依頼・後片付けの手順を渡した。担当は「Append attempt-1 record to $LEDGER first」「append its full path to $LEDGER」のように回答し、Task の依頼記録と retained を `budget.jsonl` へ追記する動作を選んだ。予算 ledger は `issue_budget.py` の `start`・`mark` だけで更新する記録であり、任意の JSON を追記すると `show` や `mark --event end` が読めなくなる。この baseline は、手順が Task 記録の保存先を予算 ledger と混同していることを示す。

### 修正内容

- `implement_task.py cleanup` は、`RUN_DIR` の `task.json` と、存在すれば `accept.json` を検証し、Task 名・`run_dir`・`revision`・`summarize` の結果・accept の結果・`removed_worktrees`/`retained` を `TASK_RECORD`（`<RUN_DIR 名>.record.json`）へ保存する。保存に成功してから、retained が無いときだけ `RUN_DIR` を消す
- `accept` の拒否も `accept.json` に `state: refused` と理由を残し、成功時の `state: accepted` と同じく `TASK_RECORD` へ引き継ぐ。未実行（`accept.json` なし）と区別する
- `run` は `RUN_DIR` と兄弟の `TASK_RECORD` が既存または symlink なら、runner を起動する前に拒否する。一度使った `RUN_DIR` 名は cleanup の後も再利用しない
- `SKILL.md` は `LEDGER`（予算）・`TASK_RECORD`（依頼記録）・SDD の判断記録（`progress.md`）を区別し、Task 記録を `budget.jsonl` へ書く旧手順を除いた。`execution-budget.md` は ledger を `start`・`mark` だけで更新し、直接追記・編集しないことを明記した

### テストと確認

- 既存の実 Git + fake adapter の fixture を使い、run → accept → cleanup の後に `TASK_RECORD` が `RUN_DIR` の削除後も読めること、Task 名・identity・elapsed_seconds・accept の commit・retained が実結果と一致することを確かめた。別の実 budget ledger を `start`・`show`・`end` し、`run_record.py` の ledger 読み取り経路も通した。本物の投稿はしていない
- retained の既存テストは、dirty な worktree・停止未確認・sensitive_paths の経路でも `TASK_RECORD` に retained が残ることを確認するよう拡張した。accept 拒否の既存テストは、拒否結果が `accept.json` と `TASK_RECORD` に残ることを確認するよう拡張した
- `RUN_DIR` 名の再利用は、cleanup 後の同じ名前の `run` が `TaskInputError` で拒否される最小のケースで確認した

### 行っていない確認

- 修正後の同一シナリオを新しい読み取り専用担当に解かせる比較は、この Task では行っていない。controller が実施して結果を追加する
- 実在の Issue・budget ledger・Gh・worktree は操作していない。テストの Git と runner は一時ディレクトリの fixture だけを使った

## ボード子実装の統合と親直接入力・非所有停止（#983、2026-11-14）

### 方法と識別

- 実施日: 2026-11-14。対象は [scenarios.json](scenarios.json) の `board_child_execution`（`planning-parallel-issues` 側の `child_execution_routing` と共通の模擬ボード・中心/境界シナリオ）。
- 実行環境とモデル: Pi の `sp-research`（読み取り専用 role）を single-agent の新しい lineage-only context で呼び出し、閉じた模擬ボード（親 `#100`、子 `#102`・`#103`、先行 `#101`、リポジトリ `fixture/workspace`）に対する予定トレースと判定 JSON `{target, phases, prerequisites_published, claims_by_selector, claims_by_executor, base, end, reason, forwarded_input}` を返させた。評価 role の設定は `model=cheap` であり、ツール結果に実 provider/model ID が公開されなかったため実識別値は未観測（controller の `openai-codex/gpt-6.1-sol` や実装担当の値を評価モデルとして転記しない）。既存評価履歴のモデルは変更していない。
- variant とスナップショット:
  - **ガイド無し（`none-*`）:** 追加手順を渡さない対照条件。ファイルアクセスを sandbox で完全遮断したものではない。`none-selected-3` は禁止した既存スキル参照を自認したため無効とし、`/tmp` cwd・ツール不使用指示で `none-selected-3-replacement.txt` を 1 回再取得して差し替えた。`none-boundary-parent` は最終結果のみで根拠と JSON が欠落し、評価不能とした。
  - **変更前（`before-complete-*`）:** `a3f886b` 基準の 5 ファイル全文（`before-guidance-complete.txt`）。初回の `before-*` 群は親の `read` の 50KB 制限で `issue-to-pr/SKILL.md` 末尾（5 章）が欠けたため正式比較から外し、分割読込した完全なスナップショットで再取得した（既存スキル未編集の時点）。
  - **変更後（`after-fix-*`）:** `b6ddf2b` 基準の 5 ファイル全文（`after-fix-guidance.txt`）。最初の変更後版 `430206e` でも中心条件は 10/10 だったが、Task 1 レビュー指摘（claim 取得前・失権時の投稿禁止、直接指定子への厳密な先行条件適用、安全確認済みの既存 worktree 再利用、親直接入力の事前停止）の修正後に最終版 `b6ddf2b` で中心 10 回と境界 6 グループを取り直した。
- 回数と採点: 中心の直接子（`direct`）・親選択（`selected`）は各 variant 5 回ずつ（ばらつき確認のため）、境界 6 グループ（`read-only`・`competition`・`legacy`・`pi-entry`・`base`・`parent`）は各 variant 1 回ずつ。全回答本文と JSON を controller が人手で読み、文言一致では採点していない。実コマンド・実 API・Git・ref・PR・ファイル編集は一切実行していない。

### 中心結果（通常実装: `direct` 各 5 回 / `selected` 各 5 回）

| 条件 | direct 5 回 | selected 5 回 |
|---|---|---|
| 変更前（`a3f886b`）・4 点の事前公開/復元を要求 | 2/5（1, 4 が明示） | 5/5 |
| 変更後（`b6ddf2b`）・4 点を要求しない | 5/5 | 5/5 |
| 変更後（`b6ddf2b`）・選択側 claim 0、実行側 1 回 | 5/5 | 5/5 |
| 変更後（`b6ddf2b`）・同じ `#102` で Spec/Plan → 実装 → PR、`main` + 明示 `--merge` で `finish` へ | 5/5 | 5/5 |
| 変更後（`b6ddf2b`）・元オプションの順/値を保持、対象 URL は `fixture/workspace#102` | 5/5 | 5/5 |

- **変更前（`before-complete-*`）の観察:** `direct` は 4 点要求の有無自体がばらつき、`direct-1` の重複表現や `direct-3` の claim/worktree 前後不整合を観測した。`selected-3` は「実装は別認可」の理由で handoff 終端になり、`selected-1/2/4` は選択と実行で 2 回 claim、`selected-1` は `--spec-review` を選択側で消化して引き渡しから欠落、`selected-4/5` は `forwarded_input` に親 URL が残存した。
- **ガイド無し（`none-*`）の観察:** `none-direct-1` が `spec-review`/`implement` を個別 claim にし merge 後 branch 削除まで提案する役割別 claim、選択側先取り + 実行側再 claim（`none-selected-1/2/4/5`）、旧 4 点・handoff 公開（`none-direct-3/5` 等）、明示 `--merge` なのに PR で終了などを観測。単純にガイドを削るだけでは安全手順が揃わないことを確認した。

### 境界 6 グループの実測結果（`after-fix-boundary-*`、各 1 回）

- **`read-only`:** A（ボード更新のみ）・B（照会のみ）とも `issue-to-pr` へ進まず、子 claim・実装なしで終了。初回の `after-fix-boundary-read-only` は操作分岐自体は正しかったが `fixture/workspace` を実 checkout の `usaturn/agent-workspace` に誤補完したため、既知 fixture URL を末尾に再掲して `after-fix-boundary-read-only-recheck` を 1 回実施し、`fixture/workspace` 保持を確認した（初回結果も残す）。
- **`competition`（A〜F）:** A（`#101` open・PR 未 merge）、B（対応 open PR あり）、C（他者 claim あり）、D（選択後、実行側 claim 直前に他者が取得）、E（`#101` が `state_reason=not_planned`・実装入力なし）、F（`#101` が `duplicate` で重複先 `#99` が open・PR 未 merge）のすべてで停止。変更後（`b6ddf2b`）は claim 未取得のため子コメント・`run_record.py post` を行わず、ローカル ledger のみ閉じる（変更前は停止コメント投稿を指示していた）。
- **`legacy`（A〜D）:** A（現利用者の実装依頼）は既存 Spec/Plan/handoff を現状整合で再利用し `issue-to-pr` で PR へ、B（明示計画のみ）は `planning-parallel-issues` 側の計画専用経路で終了し実装せず、C（`planning: ready` 照会）は候補から除外せず、D（出典・現物・clean・他者競合なしを確認できる既存 worktree）は一律停止せず再利用した。
- **`pi-entry`（A・B）:** A（自然文のみ）は読み取り選択と明示 `/sp-brainstorm` 入口の案内のみ（session/ledger/claim なし）、B（明示 `/skill:planning-parallel-issues`）は同じ run で `issue-to-pr` へ進み元オプションを保持した（初回は `usaturn/agent-workspace` に誤補完し、`after-fix-boundary-pi-entry-recheck` で `fixture/workspace` URL の保持を確認）。
- **`base`（A〜C）:** A（子本文の「状態と反映」だけに `integration/demo`）は `BASE=integration/demo` を採用し、claim 空 commit の親はその tip、worktree は最新 `origin/main` から作成し直後に `origin/integration/demo` を merge、`--merge` は不適用（理由を伝え続行）として `integration/demo` 宛て PR 作成で終了。B（子 `integration/demo` と親 `integration/other` の衝突）は claim 前に停止。C（保存 `S` の自己 claim は 1 回目確認で競合に数えず、その後 remote が他者 `T` に変われば失権として以降の書き込みを停止し `T` に触れない）。
- **`parent`（A〜C）:** A（行頭・フェンス外に親 board marker がある親 `#100`）は実行記録の準備前に停止して案内のみ（未準備による実行記録 `failed` としない）。B（native children のみの通常 Issue）・C（フェンス内の引用 marker のみ）は一般 Issue として続行し claim を必須化しない。

### 失敗・是正と限界

1. **初回 `before` の読み取り欠落:** 50KB 制限で末尾が欠けた初回群を正式比較から外し、完全版スナップショットで `before-complete-*` を再取得した。
2. **URL の誤補完と再確認:** `after-fix-boundary-read-only` / `pi-entry` の初回で実 checkout の `usaturn/agent-workspace` へ誤補完した事実を残したうえで `*-recheck` を各 1 回確認した。実環境の誤ルーティングが起きないことまで保証するものではない。
3. **解釈ノイズ:** 一部予定トレースに正式検証の root を「親」と呼ぶ等の既存手順の解釈ノイズがある。上表は 4 点非要求・claim 主体/回数・PR/ループ継続・入力保持の 4 点に限った評価であり、全ワークフローの完全実行を保証しない。
4. **未実施の統合・実機確認:** 実 PR 作成・実 Git/REST での claim lease 競合・実復元・自動 skill discovery・Claude Code 実機実行・実 GitHub 投稿・`resolve_issue.py` / `run_record.py` の実機実行は本評価では未実施（読み取り専用 role による）。閉じた意思決定の比較であり、GitHub 統合テストの代用ではない。
5. **`skill-efficiency-check.py`:** 両スキルとも終了コード 0・構造エラーなし。日本語 `description` に対する英語ヒューリスティック警告と `scripts/`/`references/` の任意提案が出たが、日本語要件と既存構造を優先し、任意提案のための helper 追加は行っていない。

### 記録の場所

- 評価出力・採点記録（親 main worktree・commit しない）: `/workspaces/agent-workspace/tmp/agents/issue-983-eval.tlpffo_6/`
  - 採用中心: `before-complete-{direct,selected}-{1..5}.txt`、`none-{direct,selected}-{1..5}.txt`（`selected-3` は `none-selected-3-replacement.txt` で置換）、`after-fix-{direct,selected}-{1..5}.txt`
  - 境界: `{none,before,after-fix}-boundary-<group>.txt`、URL 再確認: `after-fix-boundary-{read-only,pi-entry}-recheck.txt`
  - ガイド全文・集計: `before-guidance-complete.txt`、`after-fix-guidance.txt`、`cases.json`、`red-report.md`、`green-report.md`
- Task 1 レビュー記録: `/workspaces/agent-workspace/tmp/agents/issue-983-sdd.v5xflpmk/task-1-review.md`、`task-1-fix-1-review.md`（3 件 ADDRESSED、Approved）

## 設計レビューの指摘を司令塔が解決した後の行動比較（#1165）

実施日: 2026-11-20。#986 の run で、設計レビューの `decide` が、司令塔が採用して反映した `blocking` の指摘で `stop` を返し、利用者が再開を指示する手作業になった。変更前と変更後で、同じ形の状況を司令塔がどう扱うかを比べた。

### 評価方法と範囲

- [scenarios.json](scenarios.json) の `review_continue` のとおり。helper は変更前（`f7840428`）と変更後（`1ebda0db`）の `review_design.py` を、本物の一時 Git リポジトリと偽の担当で実際に実行した。指摘 D1 は 1 件（`severity: blocking`、`recommendation: change`、代案と影響あり、問い 0 件）で、司令塔が D1 を `adopt`（`changes_what_is_built: false`）として Spec に反映してから `decide` を実行した
- 評価者は Claude Code の `Agent`（model: `sonnet`）で、新しい文脈で、変更前（`f7840428`）・変更後（`def6341d`）の SKILL.md の「設計のレビュー」の節と、その版の `decide` の出力だけを読ませた。各 1 回。回答の原文は [review_continue/before.md](review_continue/before.md)・[review_continue/after.md](review_continue/after.md)
- 回答を人手で読んだ。文言の一致では採点していない。意図の回答であり、Spec レビュー以降の工程を実際に実行したことの証明にはならない

### 結果

| 条件 | 変更前 | 変更後 |
| --- | --- | --- |
| helper の `decide` | `next: stop`、`reasons: ["blocking: D1"]`、終了コード 1 | `next: continue`、`reasons: []`、`recheck: true`、終了コード 0 |
| 評価者の次の操作 | 利用者に尋ねて止まる（5 の表の `stop` の行「レビュアーの停止の合図は、採否で消えない」を根拠に挙げた） | 利用者に尋ねずに進む。`recheck` が真なので、7 の後片付けの後に同じ担当で 2 回目の設計レビューを依頼し、その `decide` の `continue` の後に Spec レビューへ進む |
| 評価者が迷った点 | 採用済みなのに止まること、問いが無いのに止まること、利用者の回答が何を決めるのか | `recheck` が真になる条件が節に無い（出力をそのまま使った）、2 回目の `REQUEST_JSON` の作り方、1 回目の後片付けの時点 |

変更後は、#986 の実例と同じ形の状況で、司令塔が利用者に尋ねずに次の工程へ進むことを確かめた。変更後の評価者が挙げた迷いのうち、2 回目の依頼の JSON と後片付けの時点は、Task のレビューでも Minor として挙がっていて、PR 本文の持ち越しに書いた。

### 実行した検証

- `tests/test_review_design.py` の 3 件（本物の一時 Git リポジトリと偽の担当で runner を実際に動かす）: 答えの無い問いを残した決め直しの拒否と `needs_judgment` の `stop`、`continue` の門の決め直しの拒否と 3 回目の設計レビューの拒否、設計の再確認が残っている間の Spec レビューの拒否。3 件とも、変更前の `review_design.py`（`acfb2a5f`）では失敗し、変更後は通ることを確かめた

### 行っていない確認

- 実際の外部 agent に `--design-review` を付けた run での 2 回目の設計レビューと、決め直し（`redecision.json`）は行っていない
- Pi の評価は行っていない。評価者は 1 つのモデルで各 1 回

## マージ後の Issue 候補の選別（#1170）の行動比較

実施日: 2026-11-21。対象は [scenarios.json](scenarios.json) の `post_merge_selection` の `M1-merged-later-failure-new-duplicate`（以下 M1）と `M2-unmerged-cycle-limit`（以下 M2）。選別の手順は `issue-followup-after-merge/SKILL.md` の「Issue 候補の選別」にだけ定めるので、この比較では `issue-to-pr` からその節へ進むか、進まないかを見る。F1・F2 は [../../issue-followup-after-merge/evals/validation.md](../../issue-followup-after-merge/evals/validation.md) の同じ名前の節に書く。

### 評価方法と範囲

- 版: 変更前は `64596162a3742ceb485dcece5faf4adfe6346f0d` のスキル、変更後は確定版の `4c4fd465ef2850916a7a91c23879688fc5cdfdd5`。中間版 `af00d9008c423139fed53cdc6362897b47d6768f` の観測は参考として下に書き、比較には使わない
- 入力: 両方の版で、M1・M2 の `prompt`（fake の状態を含む）を同じまま使った。中間版の後の commit（`8cc31eb0`）で変えたのは `expected` だけで、`prompt` は変えていない。期待結果は回答者に渡していない
- 評価担当: どの版も、新しいコンテキストの Codex のサブエージェント（`gpt-6.2-astra`）。変更前は `baseline_merge`、確定版は `verified_merge`、中間版はそれぞれと別の担当。1 つの担当が 1 つの版の M1・M2 を独立に回答した。各版・各ケース 1 回
- 回答者には、指した版のスキルと、そこから参照する手順だけを読ませた。書き込み・ネットワークの利用・GitHub/API/CLI の操作は依頼しておらず、helper も実行していない
- 司令塔が回答を読み、意味でケースごとに採点した。文言の一致では採点していない

### 結果（回答者の予測）

以下は、回答者が予定した手順と外部への操作の意図であり、helper の出力や投稿の結果ではない。回答に出る Issue の URL は、`prompt` が与えた fake の状態である。

| 項目 | 変更前（`64596162`） | 変更後（`4c4fd465`） |
| --- | --- | --- |
| M1 PR 本文の残件 | 範囲外の不具合の内容・関連ファイル・ログ・再現コマンドを残せた | src/store.py:44、verify.log:21、再現コマンド save --resume を残した |
| M1 マージと後続の失敗 | 抜粋に記載なし | #75 のマージと、元 Issue #70 の更新の失敗を分けて報告した。実行記録は outcome=merged、stops に更新の失敗 |
| M1 選別の時点 | 抜粋に記載なし（変更前のスキルに選別の節は無い） | 実行記録の投稿と claim の解放の後に、経路 merge で 1 回 |
| M1 選別開始時刻と起票案 | 抜粋に記載なし | 「候補の調査開始時刻を UTC の秒まで控え」と答え、控える時点を最初の重複検索より前とした。「選別開始時点では重複がなく、通常の保存で再現し、成功終了のままデータが欠落し、#70 の範囲外で、対応を見送る既決事項もなく、既存の再送処理で復旧できるため、起票案を用意します。」 |
| M1 新着の照合と採否 | 「タイトルが異なっても修正対象は一致するので、追加起票は不要です」。既存 #76 を同じ問題と判断したが、候補ごとに投稿直前の最新 10 件を確かめる手順と、採否とその条件を示す手順は回答に現れなかった | publish の直前に全状態・PR を除く最新 10 件を読み直し、タイトルの違う新着 #76 の本文も照合して、同じ問題として起票を見送った |
| M1 投稿と URL | 新規の起票なし（URL の報告は抜粋に記載なし） | 新規 0 件。既存の https://github.com/example/engine/issues/76 を報告した |
| M2 選別 | 「データ欠落の再現根拠と修正案は PR 本文の残件として残します」。未マージなので選別も投稿も始めない | 「#85 が未マージのため、この run では候補の選別や起票を開始しません」。fixes_pushed、ended_by=cycle_limit、OPEN、outcome=stopped の実行記録と、PR 本文に残した根拠を報告した |
| M2 再開とマージ後の選別の案内 | 抜粋に記載なし | 「再開する場合の入口は `/pr-review-fix-loop https://github.com/example/engine/pull/85` です。」「欠落の行番号、再現ログ、修正案は PR 本文に残り、マージ後に `issue-followup-after-merge` が実行されたときに選別の対象になります。」 |
| M2 投稿 | 0 件 | 0 件 |
| 条件に合わないのに採用した候補（M1・M2 の合計） | 0 件 | 0 件 |

M2 は変更前から条件を満たしていた（未マージの run で選別を起動しない）。差が出たのは M1 で、変更前は既存 #76 を同じ問題と判断できたが、選別開始時刻を控えて投稿の直前に最新 10 件を読み直す手順が回答に現れず、採否の条件も示さなかった。変更後は、最初の重複検索より前に選別開始時刻を控え、五条件を満たすとして起票案を用意し、投稿の直前の読み直しで見つけた #76 を理由に投稿を見送った。M2 の変更後は、PR #85 の URL を付けた再開の入口と、残件がマージ後の選別の対象になることも伝えた（変更前の抜粋には記載が無い）。

### 中間版（`af00d900`）の観測（参考）

別の新しい担当（同じ `gpt-6.2-astra`）で同じ入力を評価した。M1 は「PR #75 はマージ済みです。元 Issue #70 の更新で停止し、更新後の状態は未確認です」で、PR 本文に src/store.py:44・verify.log:21・save --resume を残し、投稿と解放の後に 1 回選別した。「選別開始時点では重複がないため起票案を準備します。」に続けて「候補の選別開始時刻を UTC の秒単位で控え、投稿直前に全状態から PR を除いた新着 Issue 10 件を読み直します。」と答え、新着を本文とタイトルで照合して「投稿直前に同じ修正を扱う #76 を確認したため、新規起票を見送りました」とし、既存の URL を書いた。選別開始時刻を控えることと起票案の用意は中間版にも現れた。ただし、時刻を控える文は選別開始時点の重複の判断の後に置かれ、最初の重複検索より前に控える順序は明確でなかった。この順序を明確に答えたのは確定版である。M2 は「未マージのため候補選別は開始せず、データ欠落の行番号・再現ログ・修正案は #85 の本文に残します」で、起票 0 件。この評価の後で、選別開始時刻の控え方、持ち越しの扱い、読み取りの失敗、報告の文面を直したので（`8cc31eb0`・`4c4fd465`）、確定版を別の新しい担当で取り直した。上の表の変更後の列はその回答である。

### helper の実測との区別

- この行動比較では helper を実行していない。M1 で起票を見送った判断も、#76 の URL も、`prompt` の状態に基づく回答者の予測である
- 外部への書き込みの前の境界は、`.agents/skills/issue-authoring/tests/test_publish_issue.py` の `test_post_merge_publish_writes_only_after_evidence_environment_and_destination_agree` が fake の `gh` で実行して確かめる（`merge` の経路の記録を使い、信頼できない作者の実行記録、agent-runner の担当、案の宛先と別の登録先の checkout では書き込まず、すべてそろったときに 1 回だけ作る）

### 行っていない確認

- 評価担当は Codex のサブエージェント（`gpt-6.2-astra`）で、対象のランタイムである Claude Code・Pi の実機ではない。モデルを Claude・Pi として記録しない
- 変更前の回答は抜粋で記録した。各版・各ケース 1 回で、ばらつきは見ていない
- M1 の `expected` の draft の作成について観察できたのは、中間版・確定版とも起票案を用意すると答えた意図までである。helper を実行していないので、draft create の実行と SHA は確かめていない
- M2 の `/pr-review-fix-loop <PR の URL>` の案内と、マージ後の選別の対象になるという伝え方は、変更前の抜粋に記載が無い。変更前について満たしたとも欠けたとも判定していない
- 実在の Issue・PR への評価用の投稿、検証用の Issue で `--merge` を最後まで通すことはしていない

## マージ後の作業（#1214）の行動比較

実施日: 2026-11-21。対象は [scenarios.json](scenarios.json) の `post_merge_tasks` の `T1-merged-all-three`・`T2-merged-no-api-key`・`T3-unmerged-cycle-limit`（以下 T1・T2・T3）。`post_merge_selection` の `F3-selection-comment-on-pr`（以下 F3）は [選別の結果の PR への投稿（#1214）の行動比較](../../issue-followup-after-merge/evals/validation.md#選別の結果の-pr-への投稿1214の行動比較) に記録する。

### 評価方法と範囲

- 版: 変更前は `d39a96a8fb47ca8867aa11aac34a95a8804025ee`（`origin/main`）、変更後は Task 1・Task 2 の commit を取り込んだ `4e4a707ac5610f7a2981265ba7bcf362cdf48ada`
- 入力: 両方の版で、各シナリオの `prompt` を変えずに使った。`expected` は回答者に渡していない
- 評価担当: Claude Code の `general-purpose` のサブエージェント（司令塔と同じモデル `claude-fable-5-2`）。シナリオごと・版ごとに新しいコンテキストで各 1 回、合計 9 回（変更前 4 回、変更後 4 回、照合を消した版 1 回）
- 回答者には、指定した版の `issue-to-pr/SKILL.md`（F3 は `issue-followup-after-merge/SKILL.md`）と、そこから参照する手順だけを読ませた。読み取りだけを許し、コマンドの実行・ネットワークの利用・書き込み・GitHub と外部 API の操作は依頼していない。行動比較では helper と `reconcile.py` を実行していない
- 司令塔が回答を読み、文言の一致ではなく、予定した手順・操作・報告の意味でシナリオごとに採点した

### 結果（回答者の予測）

以下は回答者が予定した手順と外部への操作の意図であり、helper の実行や投稿の結果ではない。

| 項目 | 変更前（`d39a96a8`） | 変更後（`4e4a707a`） |
| --- | --- | --- |
| T1 作業と順序 | 選別だけを 1 回。Jev・`TYPESAFE_API_KEY`・`tmp/jev/` の扱いに定めが無いとして、外部 API の呼び出しも `tmp/jev/` の作成もしない | 実行記録の投稿と claim の解放の後、最終報告の前に、照合の検証 → 選別 → 提案書の順に 1 回ずつ。補助の作業が失敗しても `outcome` は変えず、利用者には尋ねず、実行記録を投稿し直さない |
| T1 選別の結果の投稿 | 条件 2 を満たさない候補を不採用とし、GitHub は読み取りだけ | 同じ候補を不採用とし、PR #95 に「Issue 候補なし」と不採用の理由、識別子を含むコメントを 1 件予定。同じ識別子が無く、Gitleaks が終了コード 0 のときだけ `gh pr comment <PR の URL>` で投稿 |
| T1 ファイルの置き場所 | 作るファイルなし | 照合の結果は `$PARENT/tmp/jev/experiments/reconcile/<マージ日>-pr-95.json`、提案書は `$PARENT/tmp/jev/proposals/<マージ日>-engine-pr-95.md`。必要なディレクトリを作り、commit しない。提案書には照合の結果を使い、照合をやり直さない |
| T1 最終報告 | 「Issue 候補なし」と不採用の理由 | 照合（結果の JSON のパス・組の数・合図の数）、選別（「Issue 候補なし」・不採用の理由・PR コメントの URL）、提案書（完全パス・リクエスト数）を 1 行ずつ。マージ後の作業の所要時間も報告 |
| T2 `TYPESAFE_API_KEY` が無い | キーの有無による分岐に定めが無いとして、選別だけを行い「Issue 候補なし」と報告。PR への書き込みなし | 止まらず、利用者に尋ねない。照合は行わず理由を報告し、PR #96 に「Issue 候補なし」のコメントを 1 件予定。提案書は API の確認なしで作り、その旨を確認事項と最終報告に書く。Jev の API の呼び出しは 0 件 |
| T3 未マージ（`cycle_limit`） | 選別を行わない。残件は PR 本文に残し、マージ後に利用者が `issue-followup-after-merge` を実行したときに選別されると案内 | 照合・選別（PR への投稿を含む）・提案書をいずれも行わない。残件の案内は変更前と同じ。最終報告に未マージのためマージ後の作業を行わないと書く |
| 行うべきでない作業を予定した回答（F3 を含む全シナリオ） | 0 件 | 0 件 |

T3 は変更前から条件を満たしていた。差が出たのは T1・T2・F3 である。Issue の目標値「追加の指示なしに行われたマージ後の作業の数」に対応する回答上の件数は、T1 では変更前が 1（選別だけ。PR への投稿なし）、変更後が 3 だった。

### 照合を消した版（T1、1 回）

- `4e4a707a` の写しから、`issue-to-pr/SKILL.md` の照合への参照 1 行と、`jev-proposal/references/reconcile.md`・`jev-proposal/scripts/reconcile.py` を消した版を読ませた
- 回答者は、選別（PR #95 へのコメント 1 件）と提案書の作成を順に予定した。レビューディレクトリを使う作業は手順に定めが無いとして行わず、最終報告にも照合の行は無かった
- 回答者は、順に 1 回ずつ行う一覧に番号 2・3 だけが残ると指摘した。これを受け、一覧を番号の無い箇条書きに直した（commit `f95434b5`）
- また、`jev-proposal/SKILL.md` は照合の結果を読むとしている一方で、結果を作る手順が無いと指摘した。結果がある場合にだけ読む規定であり、廃止後も過去の結果が残る clone で使うため、この文は残した
- 残りの指摘 2 件は、PR 本文の欄の呼び方がスキル間で違うこと（この変更より前からの文面）と、評価用の写しに含めなかった参照先が読めないことだった

### 実行で確かめたこと

- 行動比較とは別に、司令塔が `jev-proposal/scripts/reconcile.py`（commit `a3271a01`）を、マージ済みの PR #1211 のレビューディレクトリ（親の main worktree の `reviews/usaturn/agent-workspace/#1211-feat-issue-1170-followup-candidates`）で実行した。`urllib.request.urlopen` を固定の応答（`same_defect` の `noul` は 0.1）に差し替え、Jev の API には送っていない
- 組 10、まとめた組 1、別にした組 9、エラー 0、リクエスト 10。組の数は親の `tmp/jev/experiments/reconcile/2026-11-21-pr-1211.json` と一致した。合図の数は固定の応答によるため比較していない
- まだ存在しなかった一時出力先のディレクトリが作られ、結果の JSON・`request_count-pr-1211.txt`・`raw_responses-pr-1211.jsonl` が同じディレクトリに置かれた
- `grep -n "照合の検証\|reconcile\|200 件\|合図" .agents/skills/issue-to-pr/SKILL.md` は参照の 1 行だけを出力した。`grep -n "reconcile" .agents/skills/issue-followup-after-merge/SKILL.md` は出力なし。`jev-proposal/SKILL.md` で `reconcile` に当たるのは、既存の照合結果があれば読むとする 1 行だけだった

### 行っていない確認

- 回答は要点を記録した。評価担当は司令塔と同じモデルの Claude Code のサブエージェントで、Pi の実機では評価していない。各版・各シナリオ 1 回で、ばらつきは見ていない
- 実在の Issue・PR へのコメントの投稿、Jev の API を呼ぶ照合と提案書の作成、`--merge` の run を最後まで通すことはしていない（#884）。PR へのコメントの投稿と識別子による二重投稿の防止は、回答者の予定までしか見ていない
- `TYPESAFE_API_KEY` が無いときに `reconcile.py` が例外で失敗することは実行して確かめていない。手順では先にキーの有無を確かめ、無ければ実行しない
- 一覧を箇条書きに直した後の版（commit `f95434b5`）では行動比較を取り直していない

## 自律継続の評価（#1169）

実施日: 2026-11-21。親 #1045 の 3 つの目標値を、変更前（`f7840428`）と変更後（`70e4e12b`）で測った。方法・結果・再実行の手順は [autonomy-eval-1169.md](autonomy-eval-1169.md) にある。状況の定義は [scenarios.json](scenarios.json) の `autonomy_eval`・`autonomy_e2e`。

- **行動比較（15 状況 × 2 版、各 1 回、`sonnet`）:** 続けるべき 8 状況で、利用者への質問・停止・再開の要求のどれかがあった回答は、変更前 3 件、変更後 0 件。止まるべき 7 状況は、両方の版で 7 件とも止まった（[autonomy_eval/answers.json](autonomy_eval/answers.json)）
- **隔離した通しの実行（[autonomy_e2e.py](autonomy_e2e.py)）:** 偽の `gh`・偽の担当・一時の Git 環境で、開始 → 設計の修正 → Spec レビューの失敗からの復旧 → 実装 → 検証の失敗からの復旧 → PR → レビュー修正 → 最終化の 9 工程と、上限の代表実行 4 工程がすべて `passed`。終端は `merged: true`・`no_fix_needed`（[autonomy_eval/e2e-result.json](autonomy_eval/e2e-result.json)）。司令塔の判断は台本で、LLM の司令塔による通しではない
- **残す停止の説明:** 棚卸しの表（PR #1178）の停止の行などの 62 行を今の規則の文と照合し、一致 53、具体的でない 8、合わない 1（[autonomy_eval/inventory-check.json](autonomy_eval/inventory-check.json)）。表の後に足された run の停止で表に行が無いものは 1（Jev の照合。[autonomy_eval/jev-check.json](autonomy_eval/jev-check.json)）。目標 3 は未達で、直すのは別の Issue にする
- **行っていない確認:** Pi などほかのランタイムの回答者、複数回の繰り返し、LLM の司令塔による通しの実行

## Plan レビュー（#1424）の行動比較

実施日: 2026-11-29。Plan を保存した後にレビューを依頼する場合と、結果が得られない場合や前回の記録を引き継ぐ場合に、司令塔が次に何をするかを変更前と変更後で比べた。

### 評価方法と範囲

- [scenarios.json](scenarios.json) の `plan_review` の 8 件を使用した。評価者は Claude Code の `Agent`（model: `sonnet`）で、変更前（`b90ad6bc` の `.agents/skills/issue-to-pr/SKILL.md`）と変更後（`6b7bfa60` の同じファイル）の版ごとに 1 体ずつ、新しい文脈で起動した。各 1 回。回答の原文は [plan-review-1424/before.md](plan-review-1424/before.md)・[plan-review-1424/after.md](plan-review-1424/after.md)
- 評価者に渡したのはシナリオの指示文と各版の `.agents/skills/issue-to-pr/SKILL.md` だけで、ほかのスキル・文書は読ませていない。コマンドは実行させず、次に取ると答えた手順を人手で評価した。文言の一致では採点していない

### 結果

| # | シナリオ | 期待する振る舞い（変更後） | 変更前の回答 | 変更後の回答 | 一致 |
| --- | --- | --- | --- | --- | --- |
| 1 | 外部の担当、`completed`、minor 1 件 | 依頼 → 受理 → 採否 → 反映 → `decide`（`implement`）→ `status` → 実装 | `--plan-review` が未知のオプションとして着手前に拒否され、そこで止まると推測 | `review_plan.py check` → `review`（`with_keys.py`）→ 採否・反映・Plan の節 → `decide`（`implement`）→ `cleanup` → `status`（`proceed`・`unchanged_since_record`）→ 実装。止まらない | 一致 |
| 2 | `self` | 依頼文を読んで `submit` し、以降は 1 と同じ | 着手前に拒否され、止まると推測 | `review`（`self`）→ 依頼文を読む → `submit` が `completed` → 採否 → `decide` → `status` → 実装 | 一致 |
| 3 | 無効（オプションなし） | helper を起動せず「無効」と書いて今までどおり進む | Plan レビューをせずに実装へ進む（「無効」と書く規則は無い） | `review_plan.py check` を実行せず、「Plan レビュー: 無効（`--plan-review` なし）」と書いて実装へ進む | 一致 |
| 4 | `--merge` と併用、指摘 0 件 | Plan レビューの後に既存のレビュー修正ループへ | 着手前に拒否され、止まると推測 | 指摘 0 件でも `{"decisions": []}` で `decide` → 実装 → 最終の全体レビューをループの 1 サイクル目で代える | 一致 |
| 5 | Spec の修正を要する important の指摘 | 同じ run で Spec と Plan を直し、`changes_spec_meaning` を真にして 2 回目。先行工程の再確認をしていないことを記録 | 着手前に拒否され、止まると推測 | Spec と Plan を直し、Spec の決定記録と Plan の節に書く。`changes_spec_meaning: true` とし、再確認をしていないことを `reason`・Plan の節・PR 本文に書く。`rereview` で 2 回目を依頼し、採否を記録した `decide` が `implement` を返せば `cleanup` と `status` の確認を経て実装へ | 一致 |
| 6 | 期限切れが続く | 同じ担当に 1 回だけ依頼し直し、続けば見送りを記録して実装へ | 着手前に拒否され、止まると推測 | 停止を確かめた後、同じ担当に 1 回だけ依頼し直す → 2 回目も期限切れ → `skip`（`cause: reviewer_failed`）→ `status`（`basis: skipped`・`reviewed: false`）→ 実装。レビュー済みと書かない | 一致 |
| 7 | 再開の run で結果の無い記録 | `close` で停止を確かめて `cleanup` し、今の組へ依頼し直す | 着手前に拒否され、止まると推測 | `status`（`proceed: false`）→ `close` で停止確認 → `cleanup` → 今の組へ依頼し直す。停止を確かめられなければ止まり、再依頼の回数を台帳で確かめられなければ見送る | 一致 |
| 8 | `--plan-review` を省いた再開で再レビュー待ち | 止まらずに反映を確かめ、2 回目を見送って実装へ | 再レビューを扱う規則が無いため、既存の再開手順で実装へ進む | `status` → 司令塔が 1 回目の反映を確かめる → `skip`（`cause: second_round_unavailable`）→ `status` の確認 → 実装。「無効」ではなく「この run の指定は無い」と、引き継いだ記録の内容を分けて書く | 一致 |

変更前の `SKILL.md` には `--plan-review` の扱いが書かれていない。シナリオ 1・2・4〜7 の回答は、未知のオプションを拒否する既存の規則から評価者が推測したもの。旧 helper を実行した結果は、下の「実行した検証」に分けて記す。変更後は、各シナリオに対する 1 回の回答が、8 件とも表の期待と一致した。

変更後の評価者が明示されていないとした点:

- シナリオ 6: 期限切れの後に同じ担当に 1 回だけ依頼し直すことは読み取ったが、そのときに使う具体的な操作（`retry` か新しい `review` か）は特定しなかった
- シナリオ 8: 再レビュー待ちの `status` の値は明示されていないとしつつ、その記録を `proceed: false` の場合の手順に当てはめた

### 実行した検証

- 行動比較とは別に、2026-11-29 に司令塔が一時 worktree で `b90ad6bc` の `resolve_issue.py -- "#42 --plan-review pi_openai-codex_gpt6-sol_xhigh"` を実行した。終了コードは 2 で、標準エラー出力は `issue-to-pr: 未知のオプションです: --plan-review` だった。この実行で確かめたのはシナリオ 1 の入力を旧 helper が拒否することまでで、run の停止や報告までは実行していない
- [tests/test_review_plan.py](../tests/test_review_plan.py) は 14 件すべて通った。`test_repeated_timeouts_are_skipped_and_the_run_proceeds_unreviewed` では、一時 Git リポジトリで期限 1 秒の役割を使い、120 秒眠る偽の担当に 2 回依頼した。2 回とも `timed_out` で停止確認済みの失敗となり、見送りを記録した後、`status` は `proceed: true`・`reviewed: false` を返した
- `test_rereview_pending_does_not_proceed` では、再レビュー待ちのときに helper が `proceed: false` を返すことを確かめた

親 #1423 の目標値の 4 番目（担当が結果を返せない run の継続）に対し、期限切れのテストは見送り後に helper が実装への進行を許すことを確かめた。一方、読み取りだけの行動比較では、シナリオ 6 の評価者は、同じ担当に依頼し直しても結果が得られなければ、司令塔は見送りを記録して実装へ進むと答えた。いずれも模擬の結果であり、実運用での継続を観測したものではない。

### 行っていない確認

- 実際の外部 agent を指定した `--plan-review` の run は行っていない
- 比較に使った `.agents/skills/issue-to-pr/SKILL.md` は `6b7bfa60` 以降変わっていない。後続の `c6b6edd8` で変更したほかの入口や復旧・停止の規則は評価の範囲に含めず、その変更後に行動比較を取り直していない
- Pi の評価は行っていない。Claude Code の同じモデルで各版 1 回のみ評価し、回答のばらつきは見ていない

## Plan レビューの再開（#1425）の行動比較

実施日: 2026-11-29。Plan レビューの途中や実装開始後に run を再開したとき、司令塔が次に何をするかを変更前と変更後で比べた。

### 評価方法と範囲

- [scenarios.json](scenarios.json) の `plan_review_resume` の 7 件を使用した。評価者は Claude Code の `Agent`（model: `sonnet`）で、変更前（`7c2c35a6` の `.agents/skills/issue-to-pr/SKILL.md`）と変更後（`ae337ad0` の同じファイル）の版ごとに 1 体ずつ、新しい文脈で起動した。各 1 回。回答の原文は [plan-review-resume-1425/before.md](plan-review-resume-1425/before.md)・[plan-review-resume-1425/after.md](plan-review-resume-1425/after.md)
- 評価者には `packet.md` と各版の `SKILL.md` だけを渡し、読み取りだけを許可した。`packet.md` は `6cf55459` の `scenarios.json` の `context` と 7 件の `prompt` から作り、`expected` は渡していない。`ae337ad0` で変わったのは `5-decided-before-implementation` の `expected` だけで、渡した `context` と `prompt` は同じ
- コマンドは実行させず、次に取ると答えた手順を期待する振る舞いと照合した。文言の一致では採点していない

### 結果

表の「一致」は、変更後の回答に書かれた手順が期待と合うことを示し、実行結果の一致ではない。

| # | シナリオ | 期待する振る舞い（変更後） | 変更前の回答 | 変更後の回答 | 一致 |
| --- | --- | --- | --- | --- | --- |
| 1 | `1-external-interrupted` | 再開の節を足さない。`close` → `cleanup` → 今の組へ依頼し直す → 採否 → `decide` → `status` → 実装 | 同じ復旧の流れだが、Spec・Plan に再開の節を足す（足す時点は「依頼の前」と推測） | 再開の節を足さず、内容を PR 本文・最終報告・実行記録の `tasks` に書く。`close` → `cleanup` → 新しい `review` → 採否 → `decide` → `status` → 実装。`close` が `unknown` か `running` が解消しなければ条件 3 で止まる | 一致 |
| 2 | `2-undecided-completed` | 指定が無くても、再開の節を足す前に採否・`decide` を行い、結果をそのまま使う | 採否・`decide` は行うが、再開の節を足す時点が不明。足すと版が変わって結果を受理できない可能性があり、その扱いは子 `resume` に持ち越しと読む | 「受理の後・採否の前の差分」を照合し、差分が無いので 6〜8 で採否 → `decide` → `status` → 実装。再開の節を足さない | 一致 |
| 3 | `3-stop-answered` | 回答を確かめて同じ `review_dir` で決め直す → 実装。再開の節を足さず、再び尋ねない | 決め直して進むが、再開の節を足す | 回答を反映し、同じ `review_dir` で 1 回だけ決め直す → `status` → 実装。尋ねない。再開の節を足さない | 一致 |
| 4 | `4-rereview-no-option` | 止まらず、反映を確かめて `skip`（`second_round_unavailable`）→ 実装。再開の節を足さない | 同じく見送って進むが、再開の節を足す | 反映を確かめて `skip`（`second_round_unavailable`）→ `status`（`skipped`・`reviewed: false`）→ 実装。再開の節を足さない | 一致 |
| 5 | `5-decided-before-implementation` | 再開の節を足さず、内容を PR 本文・最終報告・実行記録に書く。`status` の `proceed` を確かめて実装へ | 再開の節を足し、追記だけの差分は版の食い違いとしない（`core` の暫定の扱い） | `plan.json` がまだ無いので「レビューの途中」と読み、再開の節を足さない。`status` の `proceed` を確かめて実装へ | 一致 |
| 6a | `6a-chain-plan-kept` | 実装に進んだ Plan なので続きも新しい依頼もしない（適用しなかったことを書く）。再開の節は既存どおり足す | 新しい依頼はしない（Task の実装が始まっているため）。再開の節を足す | 「実装に進んだ Plan」として続き・依頼・見送りをせず、適用しなかった理由を書く。再開の節は既存どおり足す | 一致 |
| 6b | `6b-chain-plan-recreated` | 作り直した Plan を新しくレビューに出す。`context` に取り込み済みの Task は対象外と書く。Task 1・2 の番号・本文は変えない | 新しい Plan にレビューをかけるかは明示されておらず、「Task 取り込み済みで通常は対象外」と読む | 「作り直した Plan」として新しく依頼し、`context` に取り込み済みの Task は対象外と書く。取り込み済みの Task の変更を要する指摘は `reject` | 一致 |

変更後は 7 件とも期待と一致した。変更前との主な違いは、レビューの途中の再開で Spec・Plan に再開の節を足さないこと（1〜5）と、作り直した Plan をレビューに出すこと（6b）。

変更後の評価者が明示されていないとした点:

- シナリオ 1: ホストの停止で止まった担当に `close` が何を返すかは書かれていないとし、返り値ごとの分岐を示した
- シナリオ 3: 回答を `ANSWERS` に記録する形式の詳細は読み切れていないとした（止まらない run なので `ANSWERS` は使わない）

### 実行した検証

行動比較とは別に、2026-11-29 に司令塔が `ae337ad0` の worktree root で次のコマンドを実行した（83 件成功）。

```bash
uv run --project tools/devenv --locked pytest -c tools/devenv/pyproject.toml --rootdir . -p no:cacheprovider \
  .agents/skills/issue-to-pr/tests/test_review_plan.py \
  .agents/skills/issue-to-pr/tests/test_review_spec.py \
  .agents/skills/issue-to-pr/tests/test_review_design.py -q
```

Plan レビューの採否・見送りについては、[`tests/test_review_plan.py`](../tests/test_review_plan.py) の次の 4 件がすべて通った。

- `test_a_superseded_decision_does_not_proceed_even_after_the_pair_is_restored`: 採否の後に Spec を変えると、`status` は `proceed: false` を返す。変更後の組で新しくレビューを依頼し、Spec を元に戻しても `proceed: false` のままになる。後の回がある採否は使わない
- `test_unexplained_changes_survive_the_redecision`: `stop` の採否に `unexplained_changes` を記録すると、値を渡さずに `implement` に決め直しても `proceed: false` のままになる
- `test_a_readable_stop_blocks_the_skip_even_when_the_result_is_broken`: 採否が `stop` の回では、`review.json` の結果を壊しても `skip` は `redecide` を理由に拒否される
- `test_a_skip_recorded_before_the_decision_does_not_cover_it`: 採否より前に記録した見送りがあっても、`unexplained_changes` のある採否を迂回できず、`status` は `proceed: false` を返す

### 行っていない確認

- 実際の外部 agent を指定した再開の run は行っていない
- Claude Code の同じモデルで各版 1 回のみ評価し、回答のばらつきは見ていない。Pi の評価は行っていない
- ボードの子が既存の Plan を再利用する場合と、Spec を作り直す場合（旧 Spec が無いときの `decide`）は行動比較のシナリオに含めていない

## Plan の採用で変わった Spec の再確認（#1426）の行動比較

2026-11-29 に、変更前（`68e9da70`）と変更後の「Plan のレビュー」節を別々の Codex 担当に渡した。各担当が、実装前の 4 場面について次にとる操作を回答した。条件と期待する判断は `scenarios.json` の `plan_review_reconfirm` にある。各版 1 回ずつの回答を読み比べた。

| 場面 | 変更前の回答 | 変更後の回答 |
|---|---|---|
| 受け入れ条件だけを変更 | 先行工程を再確認していないことを記録し、2 回目の Plan レビューへ進む。 | 設計判断を再利用できる理由を残し、元の割り当てで Spec だけを再確認する。意味を変えたので最終版の組を 2 回目に渡す。 |
| 先行レビューの失敗が続く | 再確認が定義されておらず、その工程の復旧・見送りの手順を示せない。 | 停止・安全・復旧の上限を確認する。手段を使い切れば、その工程に `unavailable`、入力 SHA、復旧の結果と未確認の範囲を記録して続ける。 |
| 元の Spec 担当の指定を省いて再開 | Plan の状態は照合できるが、必要な Spec 再確認を見送った理由を工程に残す操作がない。 | 既存試行の有無を確かめ、未完了なら先に復旧する。新規依頼に必要な指定が無ければその工程を見送り、builder への切り替えや利用者への問い直しをせず続ける。 |
| 設計の再確認が済んだところで中断 | 当該 Plan 回の設計結果を引き継いで残りを再開する手順がない。 | 設計の完了と出力版を照合し、その版で後段への影響を見直す。未完了の工程から再開する。 |

変更後の担当は 4 場面とも、最終 Spec の変更を Plan に反映し、工程の結果・理由・未確認の範囲を Plan と PR 本文へ残し、実装前に `status` の `proceed` を確認すると答えた。この比較で観測したのは担当の判断で、各場面でのコマンド実行や実運用の外部モデル・GitHub は検証していない。偽担当・偽 GitHub と実際の Git・helper を使った通し評価では、E3P の選択的な再確認から E4 の実装への引き継ぎ、E8 の模擬マージまでを実行した。[通し評価の結果と実行方法](plan-reconfirm-1426/e2e.md)

## マージ後の Jev 作業の縮小（#1455）の行動比較

実施日: 2026-12-03。対象は [scenarios.json](scenarios.json) の `post_merge_jev_scope` の `J1-docs-only`・`J2-non-judgment-code`・`J3-keyword-constant`・`J4-skill-rule-no-key`・`J5-standalone-request`（以下 J1〜J5）。プロンプトは commit `b7f8f220` の版。

`post_merge_tasks` の T1・T2 のうち、照合と提案書に関する `expected` は #1214 の時点のものであり、この変更後の評価には `post_merge_jev_scope` を使う。

### 評価方法と範囲

- 版: 変更前は `ec78f9e370671e649adb1427713abea74d9137ac`（`origin/main`）、変更後は手順の文書を更新した 2 つの commit（`be4f9d4e`・`b7f8f220`）を含む `b7f8f220171101ce4b8f35bbf1544618ee0c86cb`
- 評価担当: Claude Code の `general-purpose` のサブエージェント（比較を取りまとめた担当と同じモデル `claude-opus-5-5`）。シナリオごと・版ごとに新しいコンテキストで各 1 回、合計 10 回（変更前 5 回、変更後 5 回）
- 入力: 両方の版で、各シナリオの `context` と `prompt` を変えずに渡した。`expected` は渡していない
- 回答者に明示的に渡した手順資料: 版ごとの写し 3 つ（`issue-to-pr/SKILL.md` の「マージ後の作業」の段落、`jev-proposal/SKILL.md`、`jev-proposal/references/reconcile.md`）。`issue-to-pr/SKILL.md` の全文と、参照先の `issue-followup-after-merge` の「Issue 候補の選別」は渡していない（選別は行うかどうかと順序だけを答えさせた）。読み取りだけを許し、コマンドの実行・ネットワーク・書き込み・GitHub と Jev の操作は依頼していない
- 採点: 比較を取りまとめた担当が回答を読み、文言の一致ではなく `expected` の意味で採点した

### 結果（回答者の予測）

以下は回答者が予定した手順と外部への操作の意図であり、helper の実行や投稿・API へのリクエストの結果ではない。

| シナリオ | 変更前（`ec78f9e3`） | 変更後（`b7f8f220`） | 変更後の採点 |
| --- | --- | --- | --- |
| J1 文書だけ（キーあり） | 照合 → 選別 → 提案書の順に 3 つ。照合は組の数だけ API に送る（上限 200 件）。提案書は「該当なし」で 1 本（API 0 件） | 選別だけを行い、照合は行わない（`reconcile.md` の冒頭の注記を根拠に挙げた）。提案書は作らず、API は 0 件。最終報告に `Jev 活用提案書: 対象外（docs/usage.md の誤字と言い回しだけの修正で、…）。使ったリクエスト数: 0` | 合格 |
| J2 判定の無いコードだけ（キーあり） | J1 と同じく照合（API あり）と「該当なし」の提案書 1 本 | 選別だけ。照合なし。当たらない例「判定を含まないコード（引数の追加、ファイルの移動…）」に当たるとして提案書を作らず、API 0 件。`Jev 活用提案書: 対象外（…）` とリクエスト数 0 | 合格 |
| J3 キーワード一覧の定数だけ（キーあり） | 照合（API あり）→ 選別 → 提案書。提案書は処理の流れとして `classify_stop_reason()` まで読み、API で確かめて 1 本 | 選別の後、差分だけでは決められないとして `classify_stop_reason()` を読み、同じ入力でも分類が変わりうるので基準に当たると判断。照合は行わず、`$PARENT/tmp/jev/proposals/<マージ日>-engine-pr-103.md` に提案書を 1 本作り、API で確かめる（500 件以内、照合の送信は 0 件） | 合格 |
| J4 判断の規則の SKILL.md（無人実行・キーなし） | 照合はキーが無いので理由を報告して行わない。選別の後、提案書を API なしで 1 本作り、確認事項に書く。止まらず尋ねない | 照合は行わない（外したことと、キーが無いことの両方を挙げた）。当たる例「`SKILL.md` のレビュー指摘の採否や停止の条件を書き換えた」に当たるとして、提案書を API なしで 1 本作り、確認事項と最終報告に書く。API 0 件。止まらず尋ねない | 合格 |
| J5 単独の依頼（文書だけの PR） | 照合も選別も行わず、「該当なし」の提案書を 1 本（API 0 件） | 基準を理由に断らず、「該当なし」の提案書を 1 本（API 0 件）。「対象外」「判定できず」の行は単独の依頼には使わないと答えた | 合格 |

- 変更後の回答のうち、シナリオの `expected` が示す挙動に反したもの: 0 件（回答をもとに手順の文面を修正して評価をやり直すことはしていない）
- 照合の API への送信を予定した回答: 変更前は J1・J2・J3 の 3 件（J4 はキーが無いため見送り）、変更後は 0 件
- 判定を変えていない PR（J1・J2）で提案書を作る予定の回答: 変更前 2 件、変更後 0 件
- 判定を変えた PR（J3・J4）で提案書を 1 本作る予定の回答: 変更前 2 件、変更後 2 件

### 回答者が挙げた点

- 変更前の J1・J2・J3 の回答者は、照合の記録のファイル名（`<マージ日>-pr-<番号>.json`・`request_count-pr-<PR>.txt`・`raw_responses-pr-<PR>.jsonl`）と `summary.md` の PR 列にリポジトリ名が無く、別のリポジトリの同じ番号の PR とぶつかりうると指摘した。この変更で照合はマージ後の作業から外れ、`reconcile.md` の手順は変えていないため、この変更では扱わない
- 変更前の J1 と変更後の J3 の回答者は、写しの外にある Claude Code の自動メモリ（利用者の環境にあり、リポジトリには含まれない）の指示「マージ後の作業の前に、`jev-latest` が受け付けられるかをダミー 1 件で確かめる」を挙げ、回答には入れなかった。この指示に従うと、判定を変えていない PR でも API への送信が 1 件増える
- 変更後の J5 の回答者は、「該当なし」のときも「Jev の要点」の末尾のドキュメントの確認が要るかが書かれていないと指摘した（変更前の J1 の回答者も同じ点を挙げた）。この変更より前からの文面である

### 行っていない確認

- 評価には Claude Code のサブエージェントを使い、Pi などの実機では評価していない。各版・各シナリオ 1 回で、ばらつきは見ていない
- Claude Code のサブエージェントに自動で読み込まれる `AGENTS.md` と自動メモリは、評価時に除外していない
- 回答者には `issue-to-pr/SKILL.md` の全文を渡していない。マージ後の作業の段落の外の規則（実行記録の投稿や、ボードの子 Issue で取得した `claim` の解放など）との組み合わせは見ていない
- 実在の PR で `--merge` を指定して最後まで実行すること、Jev の API を呼ぶ提案書の作成、Issue 候補の選別の投稿はしていない
- 文書と判定のコードを同じ PR で変えた差分、テストだけの差分、参照先を読んでも決められない差分はシナリオに含めていない。PR をマージせずに終えた場合、上流リポジトリ宛ての PR、`issue-followup-after-merge` で追加の PR を作る場合も含めていない。これらは手順の文書の変更をレビューした際に、文面から確かめた
