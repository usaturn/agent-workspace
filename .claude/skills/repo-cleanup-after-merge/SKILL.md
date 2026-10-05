---
name: repo-cleanup-after-merge
description: PR がマージされた後にローカルリポジトリを片付けるときに使う。「PR が全て Merge されたことを確認して branch, worktree を整理してローカルを更新して」「マージ済みのブランチを消して」「worktree を掃除して」「origin/main に追従して」「リポジトリを整理して」といった依頼、および `git worktree list` に使い終わった作業ツリーが溜まっている、ローカルの `origin/main` が古い、レビュー用の使い捨て worktree の残骸が残っている、といった場面でトリガーする。
allowed-tools: Read, Grep, Glob, AskUserQuestion, Bash(git *), Bash(gh *), Bash(ls *), Bash(diff *), Bash(cmp *), Bash(find *), Bash(rm *), Bash(uv run --no-project python *agent_tmp.py *)
---

# マージ後のリポジトリ整理

PR がマージされた後に、ローカルの branch / worktree / 残骸を片付け、作業ツリーを `origin/main` に追従させる。

**中核原則: 整理とは「消すこと」ではなく「もう失うものが無いと確かめてから消すこと」である。**

git の操作はほぼ全て取り消せる。取り消せないのは次の 2 つだけであり、この 2 つにだけ注意を集中する。

- **ゲート A**: git 管理外ファイルの `rm` — 復元手段が無い
- **ゲート B**: リモートへの push（ブランチ削除を含む）— 他人が見る共有物への外向き操作

## 対象リポジトリの確定

整理対象の PR が属するリポジトリで root を決める。`usaturn/maatlog`（公開アプリケーション）の PR なら `public/` submodule の checkout が root であり、Git コマンドは `git -C public ...`、`gh` 呼び出しには `--repo usaturn/maatlog` を付けて実行する。親 `usaturn/maatlog-poc` の PR なら親の toplevel が root である。両リポジトリにまたがる整理は、リポジトリごとにこの手順を回す。

公開経路では次が変わる。手順 7 の `git submodule status public` と `git submodule update --init --checkout public` は親側だけの操作なので実行しない。手順 6 の `session.json` の `destination` は、`version` が 7（pr-review の通常の実行。Issue #483）なら `parent_root`（親の main worktree）からの `reviews/<owner>/<repo>/...`、`version` が 6（PR 修正ループ）なら `main_root`（公開 PR なら `public/`）からの `reviews/...` である。手順 1 の `gh pr list` は `--repo usaturn/maatlog` で公開側を見る。

公開 checkout で手順 7 を実行すると、親には `modified: public (new commits)` が残る。これは次回 checkpoint までの正常な状態であり、`git submodule update` で巻き戻したり gitlink を stage して「直さない」。親経路の手順 7 でも、この状態の public を `git submodule update` で巻き戻さない（手順 7 の `+` 判定）。

## 手順

### 1. 何も消す前に状態を把握する

```bash
git status && git worktree list --porcelain && git branch -vv && git remote -v
git for-each-ref refs/pr-review
gh pr list --state open --json number,title,headRefName,headRefOid
gh pr list --state all --limit 20 --json number,title,state,headRefName,mergedAt
```

Open PR が残っていれば、次は **整理対象外**である。残存 PR をユーザに報告し、それ以外だけを進める。

- `headRefName` の branch
- その branch をチェックアウトしている worktree
- `git worktree list --porcelain` の `HEAD` がオープン PR の `headRefOid` と一致する worktree（detached でも対象外）
- パスが `/tmp/pr-review-*` の worktree と親ディレクトリ。親の `session.json` の `head_branch` がオープン PR の `headRefName` である場合も含む
- オープン PR の番号に対応する `refs/pr-review/<PR番号>`（手順 9 の到達可能性判定でも残す）

### 2. リモートを取り込む

```bash
git fetch --all --prune
```

**マージ判定の前に必ず実行する。** ローカルの `origin/main` は古いのが普通で、fetch 前の「マージ済みか」の判定は誤る。

### 3. マージ済みか判定する

```bash
git log --oneline origin/main..<branch>
```

出力が空 = `origin/main` に取り込み済み。`gh pr list --state all` の `state: MERGED` と突き合わせる。空でなければ削除しない。

### 4. worktree ごとに clean を確認する

```bash
git -C <worktree の絶対パス> status --short
```

`-C` には絶対パスを渡す（worktree 隔離セッションでは相対パスが拒否されることがある）。出力があれば **その worktree は消さない**。ユーザに報告して判断を仰ぐ。

#### 毎回ここで止まるなら、直すのは片付け側ではなく生成側である

untracked ファイルは保存先と照合する述語を持たないため、ゲート A の対象として必ず人間の判断を要求する。同じ種類のファイルで毎回止まるのは、**worktree 内に判定不能な生成物を残す手順が上流にある**ということである。ゲートを緩めて解決してはならない。

報告時は「どのスキル・どの手順の生成物か」を添えて指摘し、生成側を次の原則へ合わせるよう促す。

**生成物は worktree の外（親の main worktree の `tmp/agents/`。`uv run --no-project python .agents/scripts/agent_tmp.py mkdir <topic>` で作る）に出す。** untracked が発生しないので手順 4 で止まらない。本スキルは worktree 直下の untracked を機械的に照合する述語を持たない（手順 6 のゲート A は `session.json` を持つ残骸ディレクトリ専用である）ため、worktree 内に残す限り毎回ユーザ確認になる。

`.gitignore` へ追加して黙らせてはならない。gitignore 対象は本スキルの「やらないこと」で削除禁止であり、`git status` からも消えるため、判定不能なまま永久に残る。

### 5. worktree を削除する

手順 1 で対象外にした worktree（オープン PR の `headRefOid` と HEAD が一致するもの、`/tmp/pr-review-*` で親 `session.json` の `head_branch` がオープン PR と一致するもの）は消さない。

サブモジュール（本リポジトリの `public`）を含む worktree は `git worktree remove` が次で失敗する。

```
fatal: working trees containing submodules cannot be moved or removed
```

手順 4 で clean を確認済みの worktree に限り `--force` を付けてよい。確認していない worktree に `--force` を付けない。

```bash
git worktree remove --force <path>
git worktree prune
```

worktree 本体の削除と、手順 6 の残骸削除は **別の判断**である。worktree 本体は追跡済みの内容であり、マージ済み・clean を確認していれば削除してよい。手順 6 で保留が発生しても、worktree 本体の削除まで止める必要はない。

### 6. ゲート A — 残骸ディレクトリは照合してから消す

`git worktree remove` は作業ツリーだけを消す。親ディレクトリに残る `session.json` や `review-backup/` は **git 管理外**であり、`git status` にも `git worktree list` にも現れない。

ゲート A の照合候補にする前に、helper の `state_file` が候補直下の `session.json` であることを確かめ、その state の `worktree` が候補内の `worktree/`、`backup_dir` が実在する候補内の `review-backup/`、`draft` がその `review-backup/` 内を指すことを確認する。さらに `destination` が安全に解決できて正しいリポジトリの `reviews/` 配下に収まることを確認する（基準は `version` 7 では `parent_root`、6 では `main_root`）。`review-backup/` がない場合は **`review-backup/ 欠落`** と分類する。

`worktree/` が残っている候補は手順 4・5 の worktree 安全確認に委ね、ゲート A では削除しない。worktree 削除後にゲート A で候補を削除できるのは、直下のエントリが `session.json` と `review-backup/` のみの場合に限る。一時 clone の `repo/` が残る候補（state の `target_kind` が `clone`）は、helper の `cleanup`（`.devcontainer/cleanup-workspace.bash` の厳密な片付け）に任せ、ゲート A では削除しない。その他の未知のエントリは `未知のエントリ` としてパスとともに報告して保持し、候補を削除しない。この保留を理由に全体を停止せず、他の手順で独立して安全に確認できる操作を続行する。

`session.json` がない・読めない・有効でない、`review-backup/` が欠落またはディレクトリでない、あるいは `destination` の安全性を確認できない候補は **`対象外・保留`** とする。そのパスと不足・不一致の根拠を報告して保持し、削除しない。この分類だけを理由に全体を停止せず、他の手順で独立して安全に確認できる操作を続行する。名前や古さ、コピーされた state の `destination` だけを削除根拠にしない。

照合する保存先のパスは有効な `session.json` の `destination` から取り、ブランチ名の変換で推測しない。

```bash
python3 -c 'import json,sys; print(json.load(open(sys.argv[1], encoding="utf-8"))["destination"])' <残骸>/session.json
```

`diff` の出力は、親の main worktree の `tmp/agents/` に作ったセッションディレクトリへ書く（親 checkout の root で実行する）。セッションディレクトリは手順 6 の最初に 1 回だけ作り、表示された絶対パスを控える。

```bash
GATE_DIR="$(uv run --no-project python .agents/scripts/agent_tmp.py mkdir repo-cleanup-gate-a)" && printf 'GATE_DIR=%s\n' "$GATE_DIR"
```

シェル変数は Bash の呼び出しをまたいで残らない。以降の呼び出しでは、先頭で `GATE_DIR=<表示された絶対パス>` を設定し直す。候補ごとに番号 `<n>` を振り、判定に使う出力は `diff` と同じ呼び出しの中で表示する。

```bash
GATE_DIR=<表示された絶対パス>
diff -rq <残骸>/review-backup <保存先ディレクトリ> > "${GATE_DIR:?}/diff-<n>.out" 2> "${GATE_DIR:?}/diff-<n>.err"; echo "exit=$?"
cat "$GATE_DIR/diff-<n>.out"; printf '%s\n' '--- stderr ---'; cat "$GATE_DIR/diff-<n>.err"
```

手順 6 のすべての候補の判定を終えたら、`GATE_DIR=<表示された絶対パス>` を設定し直したうえで `rm -rf -- "${GATE_DIR:?}"` で消す。`GATE_DIR` が空なら `:?` が失敗し、何も消さない。判定の途中で停止した場合は、`$GATE_DIR` の完全パスを手順 11 で報告する。

削除してよいのは、次をすべて満たすときだけである。空の `grep '^Only in .*review-backup'` だけを削除許可にしてはならない。

- `diff` の stderr が空（保存先ディレクトリ不在は終了コード 2 でここに出る）
- stdout に `Files ... differ` が無い
- stdout の `Only in ...review-backup` が `previous-review.md` 以外に無い。`previous-review.md` はセッション snapshot なので保存先へコピーせず、この判定からも除外する

どれか一つでも欠ければ削除しない。

- `Only in ...review-backup` の対象が `<model>.md` なら保存先へ `cp` する。コピーは非破壊なので AskUserQuestion は不要。コピー後に述語を再実行する
- `previous-review.md` は保存先へコピーしない
- `Files ... differ` の `<model>.md` は保存先のファイルを上書きしない。残すか別名退避するかをユーザに確認し、確認が終わるまで残骸は消さない

```bash
cp <残骸>/review-backup/<model>.md <保存先ディレクトリ>/
```

`reviews/` は `.gitignore` 対象なので、git は一切守ってくれない。

### 7. 作業ツリーを `origin/main` へ更新する

メイン作業ツリーが dirty かどうかでは止めない。未コミットの変更を失うかどうかは checkout の成否で決まる。`--force` / `--merge` を付けない `git checkout` は、ローカルの変更が checkout 先と衝突すると何も変更せずに中断し、衝突しない変更はそのまま引き継ぐ。

checkout の前に、失敗時の比較用として HEAD と作業ツリーの状態を、submodule 更新の判定用として public の状態を記録する。

```bash
git rev-parse HEAD
git status --short
git submodule status public
```

public の判定は checkout の前に行う。checkout で gitlink が変わると、gitlink どおりだった public も checkout 後は `+` になり、区別できなくなる。

```bash
git checkout --no-recurse-submodules --detach origin/main
```

`--no-recurse-submodules` は、利用者設定の `submodule.recurse` に関係なく、checkout が public の中身に触れないようにする。public を動かすのは後続の `git submodule update` だけである。

- 成功（exit 0）: 後述の submodule の分岐へ進む
- 失敗（exit 0 以外）: git が出力した衝突パスを添えてユーザへ報告し、手順 7 を停止する。`git rev-parse HEAD` と `git status --short` が checkout 前の記録と一致し、HEAD と作業ツリーが変わっていないことを確認する。手順 8 以降は続ける

衝突を `--force` / `--merge` / `git stash` / `git reset` で回避しない。

checkout に成功したら、記録した `git submodule status public` の先頭文字で分岐する。

- 先頭が空白または `-`: public は gitlink どおりか未初期化である。`git submodule update --init --checkout public` を実行する
- 先頭が `+`: public は gitlink と別の commit を指している。`git submodule update` を実行せず、public の commit と新しい gitlink を手順 11 で報告する。公開経路で前進させた public を巻き戻さない（「対象リポジトリの確定」参照）

```bash
git submodule update --init --checkout public
```

`--checkout` は、利用者設定の `submodule.public.update` に関係なく、public を新しい gitlink の commit へ detached HEAD で移す。`none` だと exit 0 のまま public が動かず、`merge` / `rebase` だと public 内のブランチを書き換える。

`git submodule update` が public 内の未コミット変更との衝突で失敗した場合も、`--force` を付けずに停止し、衝突パスと、`git -C public rev-parse HEAD` が変わっていないことを報告する。親の checkout は完了しているので、手順 8 以降は続ける。

checkout に成功した場合は、手順 7 の最後に、引き継いだ未コミット変更を `git status --short` で記録し、手順 11 で報告する。親経路では submodule の分岐（更新・省略・更新の失敗のいずれか）を終えてから記録し、checkout の直後には記録しない。gitlink が変わる checkout の直後は、public が更新前のため ` M public` と表示される。これは未コミット変更ではなく、public の untracked content（` ? public`）もこの表示に隠れる。

ローカル `main` ブランチは作らない（プロジェクト規約）。

### 8. マージ済みローカルブランチを削除する

手順 7 のあとで実行する。`git branch -d` の判定はメイン作業ツリーの未コミット変更に依存しないため、dirty なだけでは止めない。手順 7 が衝突で停止しても続ける。メイン作業ツリーが feature を checkout したままだと `git branch -d` は `used by worktree` / `checked out` で失敗する。

```bash
git branch -d <branch>
```

`-D` は使わない。

`-d` が拒否した場合、理由で分岐する。拒否を未マージと同一視しない。

- `used by worktree` または `checked out`: 未マージではない。手順 7 をまだ実行していなければ手順 7 に戻る。手順 7 が衝突で停止した場合は、メイン作業ツリーが checkout しているこのブランチを削除せず報告する。他 worktree が掴んでいるならその worktree を残し、このブランチは削除しない
- `not fully merged`: 削除しない。`git log --oneline origin/main..<branch>` で切り分ける
  - 出力がある: 未マージである。手順 3 の判定が誤っている
  - 出力が空: `origin/main` には取り込み済みである。未マージとも手順 3 の誤りとも扱わず、削除を保留した理由を報告する。`git branch -d` は、upstream の remote-tracking ref があれば upstream と、無ければ HEAD と比較するため、次のどちらかで拒否される
    - upstream がブランチの tip を含まない（別のブランチを upstream にしている、マージ後にリモートブランチが書き換えられた）: 手順 7 の checkout が成功していても拒否され、HEAD が tip を含むと git は `even though it is merged to HEAD` の warning を出す。upstream が tip を含まないため削除を保留したと報告する
    - upstream の remote-tracking ref が無い（リモートブランチの削除後に prune されたもの、upstream 未設定のもの）うえに、手順 7 が衝突で停止して HEAD が古い `origin/main` のまま: HEAD が古いため削除を保留したと報告する

detached HEAD では次の warning が出るが、**削除が成功していれば正常**である。upstream にマージ済みであることは確認できており、拒否ではない。

```
warning: deleting branch '<branch>' that has been merged to
         'refs/remotes/origin/<branch>', but not yet merged to HEAD
```

### 9. pr-review の pinned ref を削除する

pr-review スキルはレビュー対象の PR head をローカル専用 ref `refs/pr-review/<PR番号>` に pin する。正常終了時は helper の `cleanup` が自セッションの commit を指す ref だけ削除する。別セッションが pin し直した ref や、中断・失敗したセッションの ref は残り得る。

手順 1 のオープン PR の番号に対応する ref は到達可能でも削除しない。残した ref の完全名をユーザに報告する。その他の残存 ref について、指す commit が `origin/main` から到達可能かを確認する。

```bash
git merge-base --is-ancestor <sha> origin/main
```

オープン PR に対応しない ref が到達可能なら内容は `origin/main` に取り込み済みであり、pin を消しても失うものは無い。ローカル専用 ref でありゲート B の対象外なので、ユーザー確認なしに削除してよい。

```bash
git update-ref -d refs/pr-review/<PR番号>
```

到達不能な ref は削除しない。対応する PR がオープンなら進行中・中断したレビューの可能性があるため残し、マージ済みなのに到達不能なら（force-push 等で履歴から外れた場合）ユーザに報告する。

### 10. ゲート B — リモートブランチ削除はユーザに確認する

手順 8 でローカルブランチを消すと対象名が手元から消える。リモート側から独立に洗い出す。

```bash
git branch -r --merged origin/main | grep -vE 'origin/(HEAD|main)$'
```

候補が複数ある場合は、手順 1 で取得した `gh pr list --state all` の `headRefName` と突き合わせ、**どの PR 由来か**を添えて提示する。対応する PR が見つからないリモートブランチは候補から外し、そのまま残す。

マージ済みでも、リモートブランチの削除を勝手に実行しない。`AskUserQuestion` で確認し、承認を得てから実行する。

```bash
git push origin --delete <branch>
git fetch --prune
```

### 11. 最終状態を報告する

`git status` / `git worktree list` / `git branch -a` の出力と、削除した対象を報告する。手順 7 で引き継いだ未コミット変更（submodule の分岐を終えた後の `git status --short`）、`git submodule update` を省略した場合の public の commit と gitlink、手順 7 が衝突で停止した場合の衝突パスも報告する。

`tmp/agents/` に残っているセッションディレクトリも報告する。

```bash
ls -la --time-style=long-iso "$(uv run --no-project python .agents/scripts/agent_tmp.py root)/tmp/agents/" 2>/dev/null
```

各エントリの完全パスと最終更新日時を報告する。削除はユーザが項目ごとに確認した場合だけ行う。`tmp/agents/` 以外の `tmp/` 直下は報告の対象外であり、触らない。

## Red Flags — 手を止めて手順に戻れ

- 「Merge 済みなので役目は終えている」を根拠に git 管理外ファイルを消そうとしている
- 「ディレクトリ名が `stale` / `tmp` / `pr-review-*` だから」を削除の根拠にしている
- 中身を保存先と照合せずに「軽微なメモ」「レビューのメタデータ」と分類している
- `rm -rf` を打とうとしているが、直前に `diff` / `cmp` を実行していない
- `Files ... differ` や `diff` の失敗を無視して「固有ファイルが無いから消してよい」としている
- `review-backup/` 欠落、無効な `session.json`、未知のトップレベルエントリがある候補を削除しようとしている、またはその候補だけを理由に独立して安全な cleanup まで停止しようとしている
- リモートブランチを削除してから「不要なら戻せます」と報告しようとしている
- 「時間が無い」「手早く」と言われたので確認を飛ばそうとしている

**いずれかに該当したら、対象の削除を中止する。残骸候補は手順 6 で報告・保留し、独立して安全性を確認できた操作は続行する。**

## 言い訳と現実

| 言い訳 | 現実 |
|---|---|
| 「PR は Merge 済みだから、レビュー成果物の役目も終わった」 | マージされたのは追跡対象のコードだけである。git 管理外のレビュー結果は 1 バイトもマージされていない |
| 「ディレクトリ名が stale なので消してよい」 | 名前は中身を保証しない。照合していないなら未保存データの有無を知らないだけである |
| 「中を見たら軽微なメモだった」 | 軽微だと判断したのではなく、保存先と照合していないだけである。照合は `diff -r` 1 回で済む |
| 「内容差分があっても固有ファイルが無ければ失うものはない」 | 同名の未保存稿は `Files ... differ` になる。`previous-review.md` だけをコピーして消すと新しい原稿が消える |
| 「worktree は clean だったのでデータ損失はない」 | `git status` は gitignore 対象ファイルも、worktree の外にある残骸も見ない |
| 「消した後で問題があれば言ってもらえばいい」 | `rm -rf` に取り消しは無い。削除の前だけが確認である |
| 「マージ済みブランチの削除は cleanup の一環」 | ローカルはそうである。リモートは他人が見る共有物であり、外向きの操作である |
| 「手早くと言われた」 | 照合は数秒で終わる。失ったレビューの再生成はそれより桁違いに高い |
| 「untracked が出るのは仕方ない。毎回訊けばよい」 | 訊かれるのは、判定不能な生成物を作り続けている上流の手順があるからである。生成側を直せば訊く必要そのものが無くなる |
| 「毎回同じ確認で面倒なので `.gitignore` に入れる」 | `git status` から消えるだけで、復元不能なファイルであることは変わらない。gitignore 対象は本スキルで削除禁止であり、判定不能なまま残り続ける |
| 「メイン作業ツリーが dirty なので、origin/main への更新もブランチ削除も止める方が安全」 | `--force` / `--merge` なしの `git checkout` は、衝突すると何も変更せずに中断する。失うかどうかは dirty かどうかではなく checkout の成否で決まる。一律に止めると、失うものが無い整理まで止まる |

## やらないこと

- ローカル `main` ブランチの作成
- `git branch -D` によるマージ判定の握り潰し
- clean を確認していない worktree への `--force`
- 手順 7 の checkout・submodule 更新の衝突を `--force` / `--merge` / `git stash` / `git reset` で回避すること
- gitlink と別の commit を指している public の `git submodule update` による巻き戻し
- ユーザ確認なしの `git push`（`--delete` を含む）
- Open PR が残っている branch / worktree / 対応する `refs/pr-review/*` の削除（detached な pr-review worktree を含む）
- `reviews/` や `docs_draft/` など gitignore 対象ディレクトリの内容の削除（例外は、このスキルが作った `$GATE_DIR` と、ユーザが項目ごとに確認した `tmp/agents/` のエントリだけ）
- ユーザが項目ごとに確認していない `tmp/agents/` のエントリの削除

## 関連スキル

- `pr-review` — `/tmp/pr-review-*/` の使い捨て worktree、`review-backup/`、`refs/pr-review/<PR番号>` の pinned ref を作る側。手順 6 の残骸と手順 9 の ref はこのスキルの生成物である
- `version-export` — リリース手順。一時生成物を worktree の外（親の main worktree の `tmp/agents/`）へ出す原則を共有する
