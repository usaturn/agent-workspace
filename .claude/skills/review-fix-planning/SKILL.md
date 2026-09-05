---
name: review-fix-planning
description: レビュー結果が格納されたディレクトリ（例 `reviews/ブランチ名/`、`docs/reviews/main/`）を渡されて、修正計画・対応方針・指摘の取捨選択を求められたときに使う。「レビュー結果を確認して修正計画をたてて」「妥当な指摘だけ拾って直したい」「指摘のどれに対応するか決めたい」「複数モデルのレビューをまとめて」などの依頼が該当する。承認済みの review-fix 作業を実装する／対象ブランチへ着地させる依頼も該当する
allowed-tools: Read, Grep, Glob, Skill, Bash(git *), Bash(gh *), Bash(mktemp *), Bash(rm *), Bash(test *), Bash(uv run *), Bash(./scripts/ci/*), Write(docs_draft/superpowers/**), Edit(docs_draft/superpowers/**)
---

# レビュー指摘の選別と修正計画

複数モデルのレビュー結果から、**現行 HEAD でまだ生きている指摘だけ**を選び、Spec と承認を経て修正計画にする。

**中核原則: レビューは過去の HEAD に対する助言である。現行コードで再現しない指摘は指摘ではない。**

## 手順

依頼が承認済み Spec の実装完了／着地のみで、新しい選別を求めていないなら、手順 1–7 を再実行しない。レビュー対象のブランチ／PR を `git` / `gh` で確認してから **実装後** の着地レシピだけを実行する。

それ以外は、各項目を TodoWrite のタスクにしてから開始する。

1. **範囲を固定する** — 指定されたレビューディレクトリ配下の全ファイルを読む。各ファイル冒頭の「対象 HEAD」を記録する。複数世代が混在するのが普通である。レビュー成果物は gitignore 対象で未コミットのことがある（本リポジトリの `reviews/` がそうである）が、指定ディレクトリ内であれば Git の追跡状態にかかわらず正規の入力である。
2. **現行 HEAD を特定する** — レビュー対象のブランチ／PR の現在の先端を `git` / `gh` で確認する。
3. **各指摘を現行 HEAD の「コミット済み」内容で検証する** — `git show <HEAD>:<path>` で読む。指摘された path の `REVIEWED_HEAD` にある committed source/test blob は検証根拠として許可する。挙動の指摘は、path と reviewed HEAD を別引数にした隔離 worktree で再現する:

   ```bash
   REPRO_ROOT="$(mktemp -d "${TMPDIR:-/tmp}/review-fix-planning.XXXXXX")"
   WT="$REPRO_ROOT/worktree"
   git -C "$MAIN_ROOT" worktree add --detach "$WT" "$REVIEWED_HEAD"
   test "$(git -C "$WT" rev-parse HEAD)" = "$(git -C "$MAIN_ROOT" rev-parse "$REVIEWED_HEAD^{commit}")"
   ```

   `WT` はメイン checkout 外の一意な一時 path とする。SHA が一致しなければその worktree を根拠に使わず停止する。再現しないものは「解消済み」に落とす。

   **検証対象の source/test を working tree のファイルから読まない。** 手元の作業ツリーには誰かの未コミット変更が入っていることがあり、「もう直っている」という誤判定を生む。実際にこの誤判定は起きている。これは検証根拠の制約であり、入力であるレビュー成果物の読み取りには適用しない。

   **閉じ込め:** このセッションが検証のために作る一時ファイル（HEAD メモ、ログ、pytest 出力、スクラッチ）はすべて `$REPRO_ROOT` 配下に置く。`${TMPDIR:-/tmp}` 直下へ `review-fix-planning-*`、`review-fix-planning-*.txt`、ハイフン区切り名（`review-fix-planning-wt` / `review-fix-planning-head` / `review-fix-planning-repro-root`）を作らない。そのルートに置いてよいのは `mktemp` が返したディレクトリだけである。

   **teardown（手順 3 の終わり）:** `$WT` を使う検証がすべて終わったら、このセッションの worktree を外し、続けて親ディレクトリを消す。Spec 作成や承認待ちまで残さない。あとで再検証が必要なら新しい `mktemp` を作る。消したディレクトリは再利用しない。

   ```bash
   git -C "$MAIN_ROOT" worktree remove --force "$WT" && rm -rf -- "$REPRO_ROOT"
   ```

   `worktree remove` が失敗したら親を `rm -rf` しない（git の worktree 登録が欠けたパスを指す）。停止し、`$WT` と `$REPRO_ROOT` の完全パスを報告する。残りは `.devcontainer/cleanup-workspace.bash` に委ねる。`worktree remove` 無しで `rm -rf` だけを組み立てない。
4. **下記「分類の契約」に従って全指摘を 4 区分に振り分ける。**
5. **`superpowers:brainstorming` を呼ぶ** — 選別結果を持って経路（spike / bounded / architectural）を判定させ、その経路の作法で設計を詰める。
6. **Spec を書く** — 経路に関わらず必ず書く（下記「Spec は経路に関わらず必須」）。
7. **承認を得て停止する** — Spec を提示し、ユーザが明示的に「進めて」と言うまで実装に入らない。実装が終わったら **実装後** に従う。

## 実装後

この節は、ユーザが Spec を明示承認し、対応する項目を実装し終えたあとだけ実行する。計画は手順 7 で止まる。後続の依頼が、その承認済み実装の着地だけである場合もこの節を実行する。実装に入ったら、下記レシピの各段をタスクにする。

**着地レシピ — この順で行う:**

1. **実装に関連したテスト** だけを走らせる。Spec の各「対応する」項目に書いた検証方法、変更ファイルをカバーするテスト、今回の Fix で追加したテスト。
2. 失敗したら直す。commit しない。
3. `git fetch origin` し、レビュー対象ブランチの先端を確認する。関連テストが通ったら、レビュー対象ブランチ（既存 PR の head）へ commit する。`main` ではない。新しい `*-review-fixes` ブランチでもない。
4. そのブランチを **既存 PR** へ `git push` する。push の成功を確認する。reject されたら rebase または merge し、関連テストを再走してから再度 push する。新しい PR を開かない。`finishing-a-development-branch` のメニューを出さない。

レビュー対象ブランチに open な PR が無いなら、作らず停止して報告する。ユーザが作れと言うまで作らない。

**この節が commit / push の常設指示である。** 二度目の「commit」「push」を待たない。「進めて」は実装の承認であり、このレシピが着地である。

**着地ゲートにしないもの:** `./scripts/ci/verify.sh full`（既存 PR の CI がまだ走る）、スイート全体、`superpowers:verification-before-completion` のフルスイート、`superpowers:finishing-a-development-branch`。

例: Spec の検証が `uv run pytest tests/theme/test_rail.py`。そのファイルと、変更した CSS をカバーするテストが通る。`feature/issue-102-author-right-rail` に commit し、PR #142 へ `git push origin HEAD`。先に `./scripts/ci/verify.sh full` は走らせない。`feature/issue-102-review-fixes` は開かない。

## 分類の契約

全指摘をこの 4 区分のいずれかに置き、区分ごとの件数を出す。どの指摘もいずれか 1 つに属する。

| 区分 | ここに入れてよいもの |
|---|---|
| **解消済み** | 現行 HEAD のコードで検証し、再現しないと確認できたもの。根拠（コミット・該当行）を 1 行添える |
| **対応する** | 次の 4 つのいずれかを満たすものだけ:<br>(a) 現行 HEAD で再現を確認した誤動作<br>(b) 現行 HEAD で事実誤認と確認できた記述（コード内コメント・ドキュメント）<br>(c) 理由なく削除された回帰ガードの復元<br>(d) ユーザがその指摘を名指しで依頼した |
| **判断保留** | 上記を満たさないが、**修正が数行で済み潜在バグを消す**もの。これに限る。1 行で提示してユーザに選ばせる |
| **対応しない** | それ以外すべて。理由を 1 行書く |

**「対応しない」が既定である。** (a)〜(d) を満たさないものは全てここに入る。ドキュメント追記もテスト追加も対応である — 軽いから足しておく、をしない。

既定で「対応しない」に入る典型:

- **仕様・設計の是非**（「どちらの挙動が正しいか」）— 判断保留にしてユーザに問わない。「対応しない」に置き、論点を Spec に 1 行残す
- **第三者テーマ・外部利用者の互換性のみに影響するもの** — 公式の経路が一貫していれば対応しない
- 将来の保険、性能の過剰近似、Info 級の記載漏れ

リポジトリの方針ファイル（CLAUDE.md 等）が既に決着させている論点は「対応しない」に置き、その方針を根拠として引く。

## Spec は経路に関わらず必須

`superpowers:brainstorming` は bounded / spike 経路では Spec 不要と書いているが、**このスキルではユーザ指示が優先し、3 経路すべてで Spec を書く。**

- 配置: CLAUDE.md の規定に従う（本リポジトリでは `$MAIN_ROOT/docs_draft/superpowers/`）
- 命名: `YYYY-MM-DD-<topic>-review-fixes-design.md`
- 必須の中身:
  - 全指摘の一覧と 4 区分の振り分け（1 件も落とさない）
  - 「解消済み」「対応しない」それぞれの根拠 1 行
  - 「対応する」項目ごとの修正方針と検証方法
  - brainstorming が判定した経路名

## スコープ

指定されたレビューディレクトリと、そのレビューが対象とするブランチ／PR だけを扱う。

- **他の worktree やブランチの未コミット差分を読みに行かない。** 見つけても計画に取り込まない
- レビューに挙がっていない問題を新たに探しに行かない
- 実装は承認後。計画フェーズでプロダクトコードを編集しない
- 実装後はレビュー対象の既存 PR に載せる。第二の PR を開かない

## 合理化とその実態

| 言い訳 | 実態 |
|---|---|
| 「bounded だから Spec は要らない」 | ユーザ指示がスキルに優先する。3 経路すべてで書く |
| 「計画を全文提示したので承認は不要」 | 提示は承認ではない。明示的な「進めて」を待つ |
| 「ドキュメント 1 行なら過剰対応ではない」 | ドキュメントも対応。(a)〜(d) を満たさなければ「対応しない」 |
| 「要設計判断だがテストを 1 本足すだけなら」 | テスト追加も対応。判断が要るなら判断を仰ぐ |
| 「別 worktree に既に差分があったので活かす」 | 誰の何か分からない差分は範囲外。指定された範囲だけを見る |
| 「4 モデルが指摘しているので当然対応する」 | 票数ではなく現行 HEAD での再現が根拠 |
| 「brainstorming は自分で設計できるので省く」 | 経路判定と承認ゲートを持つのは brainstorming 側 |
| 「working tree を見たら直っていたので解消済み」 | それは誰かの未コミット差分かもしれない。`git show <HEAD>:<path>` で確かめる |
| 「必須テンプレートの契約を直せば根本解決する」 | 第三者互換の作り込み。方針ファイルが決着させているなら対応しない |
| 「仕様の是非なのでユーザに聞こう」 | 判断保留は潜在バグの数行修正だけ。仕様論点は「対応しない」＋ Spec に 1 行 |
| 「進めては実装許可であり commit/push の許可ではない」 | この節が commit/push の指示である。関連テストが通ったら着地する |
| 「関連テストでは足りない。CLAUDE.md は verify.sh full が入口」 | ローカルの着地ゲートは実装に関連したテスト。full verify は既存 PR の CI |
| 「ユーザが commit と打つまで commit しない」 | このワークフローではこの節がその指示である |
| 「finishing-a-development-branch のメニューを出す」 | 出さない。既存 PR に push する |
| 「レビュー修正は別 PR。#144 がそうだった」 | レビュー対象の既存 PR に push する。`*-review-fixes` の追加 PR はしない |
| 「すでに review-fixes ブランチがある。捨てるのは無駄」 | サンクコスト。レビュー対象 PR の head ブランチに載せる |

## Red flags — 止まって手順に戻る

- Spec ファイルのパスを言えない
- 「対応する」に入れた項目の再現手順を言えない
- 指定 review directory 外から持ち込んだ finding / review artifact、または未コミットの source/test ファイルが検証根拠になっている（指定 review directory 内のレビュー成果物は追跡状態にかかわらず正規の入力である）
- ユーザの「進めて」を受け取らないまま実装を始めようとしている
- Fix / 対応する に置いた finding ごとに、(a)〜(d) のどれを満たすかと根拠を示せない
- 「解消済み」の根拠が working tree のファイルである
- 判断保留に仕様・設計の質問が入っている
- commit/push の条件として `./scripts/ci/verify.sh full` を走らせようとしている
- レビュー修正のために新しい PR を開こうとしている、または `*-review-fixes` ブランチへ push しようとしている
- `finishing-a-development-branch` のメニューを出そうとしている
- 実装に関連したテストが通ったあと、二度目の「commit」「push」を待っている
- 実装に関連したテストが失敗したまま commit しようとしている
- `${TMPDIR:-/tmp}` 直下へ `review-fix-planning-*` を書こうとしている
- `worktree remove` を飛ばして `rm -rf` だけしようとしている
- 手順 3 のあと `$REPRO_ROOT` を残そうとしている
- mktemp ではなくハイフン区切り名（`review-fix-planning-wt` / `-head` / `-repro-root`）を使おうとしている
