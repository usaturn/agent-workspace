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
