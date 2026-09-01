---
name: repo-cleanup-after-merge
description: Use when ユーザーが、PR がマージされた後のローカルリポジトリの片付けを依頼する場合。マージ済み branch の削除、使い終わった worktree の整理、レビュー用の使い捨て worktree の残骸の掃除、作業ツリーの origin/main への追従が対象。未マージの作業のリベース、コンフリクト解消、リリース作業には使用しない。
---

# マージ後のリポジトリ整理

## 概要

PR がマージされた後に、ローカルの branch / worktree / 残骸を片付け、作業ツリーを `origin/main` に追従させる。

**中核原則: 整理とは「消すこと」ではなく「もう失うものが無いと確かめてから消すこと」である。**

git の操作はほぼ全て取り消せる。取り消せないのは次の 2 つだけであり、この 2 つにだけ注意を集中する。

- **ゲート A**: git 管理外ファイルの `rm` — 復元手段が無い
- **ゲート B**: リモートへの push（ブランチ削除を含む）— 他人が見る共有物への外向き操作

## ワークフロー

### 1. 何も消す前に状態を把握する

次の read-only コマンドを実行する。

```bash
git status
git worktree list
git branch -vv
git remote -v
gh pr list --state open --json number,title,headRefName
gh pr list --state all --limit 20 --json number,title,state,headRefName,mergedAt
```

`gh` が非0終了した場合、PR の状態は不明である。マージ判定を推測で進めず、エラーを報告して停止する。

Open PR が 1 件以上ある場合、その `headRefName` に一致する branch と、その branch をチェックアウトしている worktree は **整理対象外**である。残存 PR をユーザーへ報告し、それ以外だけを進める。

### 2. リモートを取り込む

```bash
git fetch --all --prune
```

**マージ判定より前に必ず実行する。** ローカルの `origin/main` は古いのが普通であり、fetch 前の「マージ済みか」の判定は誤る。

### 3. マージ済みか判定する

branch ごとに次を実行する。

```bash
git log --oneline origin/main..<branch>
```

- 出力が空: `origin/main` に取り込み済みである。`gh pr list --state all` の対応する要素が `"state": "MERGED"` であることも確認する。
- 出力がある: 未取り込みである。この branch と対応する worktree は削除しない。

### 4. worktree ごとに clean を確認する

```bash
git -C <worktree の絶対パス> status --short
```

`-C` には絶対パスを渡す。worktree 隔離セッションでは相対パスが拒否されることがある。出力がある worktree は **削除しない**。ユーザーへ報告して判断を仰ぐ。

### 5. worktree を削除する

submodule（本リポジトリの `public`）を含む worktree では `git worktree remove` が次で失敗する。

```
fatal: working trees containing submodules cannot be moved or removed
```

手順 4 で clean を確認済みの worktree に限り `--force` を付ける。確認していない worktree に `--force` を付けない。

```bash
git worktree remove --force <path>
git worktree prune
```

worktree 本体の削除と、手順 6 の残骸削除は **別の判断**である。worktree 本体は追跡済みの内容であり、マージ済み・clean を確認していれば削除してよい。手順 6 で保留が発生しても、worktree 本体の削除まで止める必要はない。

### 6. ゲート A: 残骸ディレクトリは照合してから消す

`git worktree remove` は作業ツリーだけを消す。親ディレクトリに残る `session.json` や `review-backup/` は **git 管理外**であり、`git status` にも `git worktree list` にも現れない。

削除の前に、正本と照合する。危険なのは **残骸側にしか存在しないファイル** だけである。正本側にしか存在しないファイル（他モデルのレビュー等）は無関係であり、無視してよい。

```bash
diff -rq <残骸ディレクトリ>/review-backup <正本ディレクトリ> | grep '^Only in .*review-backup'
```

- **出力が空: 削除してよい。** 内容差分があっても、残骸側に固有ファイルが無ければ失うものは無い。念のため `diff -r` で中身も確認する。
- **1 行でも出力される: まず正本へコピーする。** コピーは非破壊であり、ユーザー確認を必要としない。コピー後に述語を再実行し、出力が空になってから削除する。

```bash
cp <残骸ディレクトリ>/review-backup/<固有ファイル> <正本ディレクトリ>/
```

正本の場所を特定できない場合に限り、削除せずユーザーへ判断を仰いで停止する。**「消してよいか」を尋ねる前に、まず退避を試みる。**

本リポジトリのレビュー成果物の正本は `reviews/<変換後ブランチ名>/` である。変換規則は **branch 名の `/` を `-` に置換** する（`fix/issue-76` → `reviews/fix-issue-76/`）。推測せず実在を確認する。

```bash
ls reviews/
```

`reviews/` は `.gitignore` 対象であり、git は一切保護しない。

### 7. マージ済みローカル branch を削除する

```bash
git branch -d <branch>
```

`-D` は使わない。`-d` が **拒否した** 場合は未マージであり、手順 3 の判定が誤っている。

detached HEAD では次の warning が出るが、**削除が成功していれば正常**である。upstream にマージ済みであることは確認できており、拒否ではない。

```
warning: deleting branch '<branch>' that has been merged to
         'refs/remotes/origin/<branch>', but not yet merged to HEAD
```

### 8. 作業ツリーを origin/main へ更新する

```bash
git checkout --detach origin/main
git submodule update --init public
```

ローカル `main` branch は作成しない（プロジェクト規約）。

### 9. ゲート B: リモート branch の削除はユーザー確認を得る

手順 7 でローカル branch を消すと対象名が手元から消える。リモート側から独立に洗い出す。

```bash
git branch -r --merged origin/main | grep -vE 'origin/(HEAD|main)$'
```

候補が複数ある場合は、手順 1 で取得した `gh pr list --state all` の `headRefName` と突き合わせ、**どの PR 由来か**を添えて提示する。対応する PR が見つからないリモート branch は候補から外し、そのまま残す。

マージ済みでも、リモート branch の削除を独断で実行しない。対象を提示してユーザー確認を求め、承認を得てから実行する。

```bash
git push origin --delete <branch>
git fetch --prune
```

### 10. 最終状態を報告する

```bash
git status
git worktree list
git branch -a
```

削除した対象、保留した対象、その理由を報告する。

## Red Flags: 手を止めてワークフローに戻る

- 「Merge 済みなので役目は終えている」を根拠に git 管理外ファイルを消そうとしている
- 「ディレクトリ名が `stale` / `tmp` / `pr-review-*` だから」を削除の根拠にしている
- 中身を正本と照合せずに「軽微なメモ」「レビューのメタデータ」と分類している
- `rm -rf` を実行しようとしているが、直前に `diff` または `cmp` を実行していない
- リモート branch を削除してから「不要なら戻せます」と報告しようとしている
- 「時間が無い」「手早く」と言われたので確認を飛ばそうとしている

**いずれかに該当したら、削除を中止して手順 6 または 9 に戻る。**

## 言い訳と現実

| 言い訳 | 現実 |
|---|---|
| 「PR は Merge 済みだから、レビュー成果物の役目も終わった」 | マージされたのは追跡対象のコードだけである。git 管理外のレビュー結果は 1 バイトもマージされていない |
| 「ディレクトリ名が stale なので消してよい」 | 名前は中身を保証しない。照合していないなら未保存データの有無を知らないだけである |
| 「中を見たら軽微なメモだった」 | 軽微だと判断したのではなく、正本と照合していないだけである。照合は `diff -r` 1 回で済む |
| 「worktree は clean だったのでデータ損失はない」 | `git status` は gitignore 対象ファイルも、worktree の外にある残骸も見ない |
| 「消した後で問題があれば言ってもらえばいい」 | `rm -rf` に取り消しは無い。削除の前だけが確認である |
| 「マージ済み branch の削除は cleanup の一環」 | ローカルはそうである。リモートは他人が見る共有物であり、外向きの操作である |
| 「手早くと言われた」 | 照合は数秒で終わる。失ったレビューの再生成はそれより桁違いに高い |

## ガードレール

- ローカル `main` branch を作成しない。
- `git branch -D` でマージ判定を握り潰さない。
- clean を確認していない worktree に `--force` を付けない。
- ユーザー確認なしに `git push`（`--delete` を含む）を実行しない。
- Open PR が残っている branch と worktree を削除しない。
- `reviews/` や `docs_draft/` など gitignore 対象ディレクトリの内容を、照合せずに削除しない。
- コンフリクト解消、rebase、リリース作業は行わない。

## 関連スキル

- `pr-review` — `/tmp/pr-review-*/` の使い捨て worktree と `review-backup/` を作る側。手順 6 の残骸はこのスキルの生成物である
