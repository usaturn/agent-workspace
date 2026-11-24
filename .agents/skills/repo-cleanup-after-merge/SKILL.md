---
name: repo-cleanup-after-merge
description: PR がマージされた後にローカルリポジトリを片付けるときに使う。「PR が全て Merge されたことを確認して branch, worktree を整理してローカルを更新して」「マージ済みのブランチを消して」「worktree を掃除して」「origin/main に追従して」「リポジトリを整理して」といった依頼、および `git worktree list` に使い終わった作業ツリーが溜まっている、ローカルの `origin/main` が古い、レビュー用の使い捨て worktree の残骸が残っている、といった場面でトリガーする。未マージの作業のリベース、コンフリクト解消、リリース作業には使用しない。
allowed-tools: Read, Grep, Glob, AskUserQuestion, Bash(git *), Bash(gh *), Bash(ls *), Bash(diff *), Bash(cmp *), Bash(find *), Bash(rm *), Bash(uv run --no-project python *agent_tmp.py *)
---

# マージ後のリポジトリ整理

## 概要

PR がマージされた後に、ローカルの branch / worktree / 残骸を片付け、作業ツリーを `origin/main` に追従させる。

**中核原則: 整理とは「消すこと」ではなく「もう失うものが無いと確かめてから消すこと」である。**

git の操作はほぼ全て取り消せる。取り消せないのは次の 2 つだけであり、この 2 つにだけ注意を集中する。

- **ゲート A**: git 管理外ファイルの `rm` — 復元手段が無い
- **ゲート B**: リモートへの push（ブランチ削除を含む）— 他人が見る共有物への外向き操作

## 対象リポジトリの確定

整理対象の PR が属するリポジトリで root を決める。`repository-ownership` の route check で決め、リポジトリ名から推測しない。プロジェクト（`projects.toml` の `[projects.<name>]`）の PR なら、`project_clone <name>` が出す登録された clone（既定は `projects/<name>`）が root であり、Git コマンドは `git -C <clone> ...`、`gh` 呼び出しには `--repo <repo>`（`route_show <name>` の `repo`）を付けて実行する。ワークスペースの PR なら親の toplevel が root である。複数のリポジトリにまたがる整理は、リポジトリごとにこの手順を回す。

プロジェクトの経路では次が変わる。手順 6 の `session.json` の `destination` は、`version` が 7（pr-review の通常の実行。Issue #483）なら `parent_root`（親の main worktree）からの `reviews/<owner>/<repo>/...`、`version` が 6（PR 修正ループ）なら `main_root`（段階 2（#628）より前の記録では `public/`）からの `reviews/...` である。手順 1 の `gh pr list` は `--repo <repo>` でそのリポジトリを見る。

## ワークフロー

### 1. 何も消す前に状態を把握する

次の read-only コマンドを実行する。

```bash
git status
git worktree list --porcelain
git branch -vv
git remote -v
git for-each-ref refs/pr-review
gh pr list --state open --json number,title,headRefName,headRefOid
gh pr list --state all --limit 20 --json number,title,state,headRefName,mergedAt
```

`gh` が非0終了した場合、PR の状態は不明である。マージ判定を推測で進めず、エラーを報告して停止する。

Open PR が 1 件以上ある場合、次は **整理対象外**である。残存 PR をユーザーへ報告し、それ以外だけを進める。

- `headRefName` に一致する branch
- その branch をチェックアウトしている worktree
- `git worktree list --porcelain` の `HEAD` が、オープン PR の `headRefOid` と一致する worktree（detached でも対象外）
- パスが `/tmp/pr-review-*` の worktree と、その親ディレクトリ。親の `session.json` の `head_branch` がオープン PR の `headRefName` である場合も含む
- オープン PR の番号に対応する `refs/pr-review/<PR番号>`（手順 9 の到達可能性判定でも残す）

Open PR の有無にかかわらず、`git worktree list --porcelain` で `prunable` または `locked` の行を持つ worktree も **整理対象外**である。パスと行の内容を控え、手順 11 で報告する。

- `prunable` は、登録パスに接続できないという情報である。本体の消失や削除の許可を示さない。本体を別の場所へ移動して `git worktree repair` をまだしていない worktree や、親ディレクトリだけが消えて所有者の照合を待っている別 run の登録にも出る
- `locked` は、所有する run などが削除を止めている印である

Open PR の有無と PR・branch のマージの状態にかかわらず、制作用の worktree（studio worktree。AGENTS.md の「編集前の確認」）も **整理対象外**である。`git worktree list --porcelain` に `locked agent-studio:` の行があるもの、または `git -C <worktree の絶対パス> rev-parse --path-format=absolute --git-dir` が出す git dir に `agent-studio.json` があるもの（ロックが外れていても）が当たる。git dir の確認は `find <git dir> -maxdepth 1 -name agent-studio.json` で行う。

- clean でも、checkout している branch がマージ済みでも消さない。中の追跡外・ignored のファイル（3D モデル、`.resoloop/state` など）は Git に入っておらず、消すと戻せない。その扱いをこのスキルでは判断しない
- その branch は、studio worktree が checkout している間は手順 8 の `used by worktree` で消えない。studio worktree が次の branch へ切り替えた後なら、マージ済みの古い branch は通常どおり手順 8 で消せる

### 2. リモートを取り込む

```bash
git fetch --all --prune
```

**マージ判定より前に必ず実行する。** ローカルの `origin/main` は古いのが普通であり、fetch 前の「マージ済みか」の判定は誤る。

### 3. マージ済みか判定する

対象リポジトリの PR を OPEN → MERGED の順で取得する。取得の間にマージされた PR も MERGED の一覧に載るため、統合先の保護から漏れない。`REPO` は route check で確定した `owner/repo` とする。

```bash
PR_DIR="$(mktemp -d)" && printf 'PR_DIR=%s\n' "$PR_DIR" &&
  gh pr list --repo "$REPO" --state open --limit 1000 \
    --json number,headRefName,baseRefName > "$PR_DIR/open.json" &&
  gh pr list --repo "$REPO" --state merged --limit 1000 \
    --json number,headRefName,headRefOid,baseRefName,mergeCommit,isCrossRepository > "$PR_DIR/merged.json"
```

```bash
# repo-cleanup-after-merge merge evidence
merge_evidence() {
  local root="$1" ref="$2" branch="$3" merged_json="$4" open_json="$5" mode="${6:-}"
  local tip rows row number base head_oid merge_oid base_tip same_tip kind check_oid not_ancestor rc
  local tab=$'\t' nl=$'\n' resolved='' reasons=''

  if ! tip=$(git -C "$root" rev-parse --verify --quiet "$ref^{commit}"); then
    printf '先端を解決できない: %s\n' "$ref" >&2
    return 2
  fi

  if ! rows=$(jq -nr --arg branch "$branch" --slurpfile open "$open_json" --slurpfile merged "$merged_json" '
    def pr_list: length == 1 and (.[0] | type == "array");
    def pr_fields:
      (.number | type == "number") and
      (.headRefName | type == "string") and (.baseRefName | type == "string");
    if (($open | pr_list) and ($merged | pr_list) and
        all($open[0][]; pr_fields) and
        all($merged[0][]; pr_fields and (.headRefOid | type == "string") and
            (.isCrossRepository | type == "boolean") and ((.mergeCommit.oid // "") | type == "string")))
    then
      ([$open[0][] | select(.headRefName == $branch)][0]) as $open_head |
      ([$open[0][], $merged[0][] | select(.baseRefName == $branch)][0]) as $base_pr |
      if $open_head != null then "keep\tOpen PR #\($open_head.number) の head"
      elif $base_pr != null then "keep\tPR #\($base_pr.number) の統合先"
      else
        [$merged[0][] | select(.headRefName == $branch and .isCrossRepository == false)] |
        if length == 0 then "keep\tMERGED の PR が無い"
        else sort_by(.number) | reverse | .[] |
          [.number, .baseRefName, .headRefOid, (.mergeCommit.oid // "")] | @tsv
        end
      end
    else error("PR 一覧の形式が不正") end
  '); then
    printf 'PR 一覧を読み込めない: %s, %s\n' "$open_json" "$merged_json" >&2
    return 2
  fi

  if [[ "$rows" == "keep$tab"* ]]; then
    reasons="${rows#*"$tab"}"
  else
    # タブを IFS にして read すると途中の空欄が詰まるため、1 行ずつ分ける。
    while IFS= read -r row; do
      [[ -n "$row" ]] || continue
      number="${row%%"$tab"*}"
      row="${row#*"$tab"}"
      base="${row%%"$tab"*}"
      row="${row#*"$tab"}"
      head_oid="${row%%"$tab"*}"
      merge_oid="${row#*"$tab"}"
      if [[ -z "$base" ]] || ! base_tip=$(git -C "$root" rev-parse --verify --quiet "refs/remotes/origin/$base^{commit}"); then
        reasons+="PR #$number: base の ref を解決できない ($base)$nl"
        continue
      fi
      same_tip=no
      if [[ "$tip" == "$head_oid" ]]; then
        same_tip=yes
      elif [[ "$base" != main ]]; then
        reasons+="PR #$number: 先端が headRefOid と一致しない$nl"
        continue
      fi
      resolved+="$number$tab$base$tab$base_tip$tab$same_tip$tab$merge_oid$nl"
    done <<< "$rows"

    for kind in ancestor pr; do
      if [[ "$kind" == ancestor && "$mode" == pr ]]; then
        continue
      fi
      # この時点で空になり得る欄は末尾の merge_oid だけ。
      while IFS="$tab" read -r number base base_tip same_tip merge_oid; do
        [[ -n "$number" ]] || continue
        if [[ "$kind" == ancestor ]]; then
          check_oid="$tip"
          not_ancestor='先端が base に含まれない'
        elif [[ "$same_tip" != yes ]]; then
          reasons+="PR #$number: 先端が headRefOid と一致しない$nl"
          continue
        elif [[ -z "$merge_oid" ]]; then
          reasons+="PR #$number: mergeCommit が無い$nl"
          continue
        else
          check_oid="$merge_oid"
          not_ancestor='base から mergeCommit に到達できない'
        fi

        if git -C "$root" merge-base --is-ancestor -- "$check_oid" "$base_tip"; then
          jq -nc --arg ref "$ref" --arg branch "$branch" --arg tip "$tip" --argjson pr "$number" \
            --arg base "$base" --arg kind "$kind" --arg merge_commit "$merge_oid" '
            {$ref, $branch, $tip, $pr, $base, $kind, merge_commit: (if $merge_commit == "" then null else $merge_commit end)}
          ' || return 2
          return 0
        else
          rc=$?
          if [[ "$rc" != 1 ]]; then
            printf 'PR #%s: merge-base の確認に失敗した (終了コード %s)\n' "$number" "$rc" >&2
            return 2
          fi
          reasons+="PR #$number: $not_ancestor ($base)$nl"
        fi
      done <<< "$resolved"
    done
  fi

  jq -nc --arg ref "$ref" --arg branch "$branch" --arg tip "$tip" --arg reasons "$reasons" '
    {$ref, $branch, $tip, reasons: ($reasons | split("\n") | map(select(length > 0)))}
  ' || return 2
  return 1
}
```

一覧が上限件数に達した場合は全件と扱わず、上限を増やして取得し直す。手順 1 の Open PR 一覧も同様に、件数の打ち切りを解消してから判定する。取得に失敗したら停止する。

シェルの状態は呼び出しをまたいで残らない。`PR_DIR` を使う各呼び出しの先頭で、表示された絶対パスを設定し直す。`merge_evidence` を使うときは、印付きの関数定義を呼び出しと同じシェルの実行に含める。

一覧を取り直すときは `mktemp -d` をやり直さず、設定し直した `PR_DIR` の `open.json` と `merged.json` を OPEN → MERGED の順で上書きする。削除前は、一覧の取り直しと `merge_evidence` を同じシェルの実行で行う。

手順 10 の後に、`mktemp -d` の行が表示した `PR_DIR` の絶対パスを単一引用符で囲んで書いた単独のコマンド `rm -rf -- '<PR_DIR の絶対パス>'` で一覧のディレクトリを消す。変数・`&&`・`trap` を使わない。パスに単一引用符か改行が含まれるとき、またはコマンドが拒否された・承認を求められたときは、消さずに残す。後片付けの前に停止した場合も含め、`PR_DIR` が残った場合は、その完全パスを手順 11 で報告する。

ローカル branch ごとに `merge_evidence <root> refs/heads/<branch> <branch> <merged.json> <open.json>` を実行する。`<root>` は対象リポジトリの root、一覧の引数は順に `"$PR_DIR/merged.json"` と `"$PR_DIR/open.json"` とする。手順 10 ではリモート側の ref を使い、ローカル側の先端と混同しない。

`merge_evidence` は次の順に判定する。この判定を手作業で再現しない。

1. 対象 ref の先端を完全な SHA に解決する。解決できなければ確認エラーとする。
2. OPEN の一覧に `headRefName` が一致する PR があれば残す。
3. OPEN または MERGED の一覧に `baseRefName` が一致する PR があれば、fork からの PR かどうかにかかわらず、統合先の branch として PR 番号を添えて残す。Open PR の head と統合先の branch は取り込み済みとせず、それらを checkout している worktree も手順 5 の削除対象にしない。
4. MERGED の一覧で `headRefName` が一致し、`isCrossRepository` が偽の PR を、番号の大きい順に調べる。該当する PR が無ければ残す。CLOSED で未マージの PR や、fork からの PR は証拠にしない。
5. 候補ごとに、その PR の base の remote-tracking ref（`refs/remotes/origin/<baseRefName>`）を解決する。解決できない候補は理由を記録し、証拠に使わない。
6. **祖先型:** PR 型より先に、候補の先端がその PR の base に含まれるかを `git merge-base --is-ancestor` で調べる。base が `main` 以外なら、先端とその PR の `headRefOid` の一致も必要である。この場合、先端が遅れている、進んでいる、または branch が作り直されていて先端が違うなら、その PR を根拠にしない。
7. **PR 型（squash / rebase など）:** 祖先型の証拠が無い場合だけ調べる。先端と PR の `headRefOid` が一致し、`mergeCommit.oid` が空でなく、`git merge-base --is-ancestor` でその PR の base から `mergeCommit.oid` に到達できることが必要である。`git log` に出力があるだけで未取り込みと決めず、PR 型の証拠も確かめる。証拠が欠ける候補は使わない。

手順 8 の `-D` の例外では、第 6 引数に `pr` を付け、祖先型を飛ばして PR 型だけを調べる。Open PR の head・統合先の除外や、候補の PR と base の照合は省かない。`git merge-base --is-ancestor` の終了コード 1 は「祖先ではない」として扱うが、0・1 以外は確認エラーとする。先端 SHA の解決や Git の実行に失敗したときは、空の結果として扱わない。

| 終了コード | 意味 | 標準出力 |
|---|---|---|
| 0 | 取り込み済み | 1 行の JSON: `ref`・`branch`・`tip`・`pr`・`base`（`baseRefName`）・`kind`（`ancestor` / `pr`）・`merge_commit`（PR 型は到達を確認した oid。祖先型は PR の `mergeCommit.oid` または `null` で、到達は未確認） |
| 1 | 取り込み済みとせず、理由を報告して branch と worktree を残す | 1 行の JSON: `ref`・`branch`・`tip`・`reasons`（理由の配列） |
| 2 | 確認エラー（PR 一覧を読み込めない場合など）。停止して標準エラーの理由を報告する | なし |

0・1・2 以外も確認エラーとして停止し、終了コードと理由を報告する。

判定に使った PR 番号・先端 SHA・base（`baseRefName`）・`merge_commit`・判定区分を記録する。マージ後に revert されていても、マージ時点で取り込み済みとして扱う。現在の base との tree の一致や `git cherry` の結果で代替しない。

#### 削除の直前の取り直し（手順 5・8）

手順 5 で branch を checkout している worktree を削除する直前と、手順 8 でローカル branch を削除する直前に、対象ごとに次を行う。

1. 上記のとおり、既存の `PR_DIR` に OPEN → MERGED の順で一覧を取り直す。最初の判定後に開かれた PR の head と base も保護するためである。
2. `merge_evidence` をやり直す。手順 8 の `-D` の例外では `pr` を付ける。終了コード 0 でなければ削除しない。
3. 2 で得た証拠の base が `main` 以外なら、`git -C <root> fetch --no-tags origin "+refs/heads/<base>:refs/remotes/origin/<base>"` でその base の ref を取り直す。base が origin から消えた場合など、fetch が失敗したら、古い ref を使わず削除を見送り、理由を報告する。fetch 後に同じ引数で `merge_evidence` をもう一度実行し、終了コード 0 で、証拠の PR・base・先端 SHA が 2 の結果と同じときだけ削除へ進む。変わった場合は削除せず、再取得を繰り返さずに理由を報告する。
4. この取り直しでは base の ref だけを更新し、`origin/main` は動かさない。手順 7 の後の HEAD と `origin/main` をずらさず、`git branch -d` の比較条件を変えないためである。証拠の base が `main` のときは、この fetch は行わない。

### 4. worktree ごとに clean を確認する

```bash
git -C <worktree の絶対パス> status --short
```

`-C` には絶対パスを渡す。worktree 隔離セッションでは相対パスが拒否されることがある。出力がある worktree は **削除しない**。ユーザーへ報告して判断を仰ぐ。

clean とするのは、終了コードが 0 で出力が空のときだけである。登録パスが無い・移動した・読めない worktree では、出力が空のまま終了コードが 0 以外（`cannot change to` なら 128）になる。この worktree は clean を確認できていないので削除せず、手順 11 で報告する。

#### 毎回ここで止まるなら、直すのは片付け側ではなく生成側である

untracked ファイルは保存先と照合する述語を持たないため、ゲート A の対象として必ず人間の判断を要求する。同じ種類のファイルで毎回止まるのは、**worktree 内に判定不能な生成物を残す手順が上流にある**ということである。ゲートを緩めて解決してはならない。

報告時は「どのスキル・どの手順の生成物か」を添えて指摘し、生成側を次の原則へ合わせるよう促す。

**生成物は worktree の外（親の main worktree の `tmp/agents/`。`uv run --no-project python .agents/scripts/agent_tmp.py mkdir <topic>` で作る）に出す。** untracked が発生しないので手順 4 で止まらない。本スキルは worktree 直下の untracked を機械的に照合する述語を持たない。手順 6 のゲート A は `session.json` を持つ残骸ディレクトリ専用であり、worktree 内に残す限り毎回ユーザー確認になる。

`.gitignore` への追加で黙らせてはならない。gitignore 対象は本スキルのガードレールで照合なしの削除を禁じており、`git status` からも消えるため、照合する術が無いまま残り続ける。

### 5. worktree を削除する

#### pr-review セッションは helper を先に使う

手順 1 の対象外（Open PR・locked・prunable）を除き、`/tmp/pr-review-*/worktree` は先に削除せず、親の `session.json` を helper に渡す。`PR_REVIEW_HELPER` は読んだ pr-review skill を持つワークスペースの `.agents/skills/pr-review/scripts/pr_review_workspace.py` の絶対パス、`STATE_FILE` は候補直下の `session.json` の絶対パスに設定する。

```bash
python3 "$PR_REVIEW_HELPER" reap-check --allow-failed --state "$STATE_FILE" \
  && python3 "$PR_REVIEW_HELPER" cleanup --strict-reap --allow-failed --state "$STATE_FILE"
```

helper が停止証拠・候補・Git の安全性を検証し、削除直前にも保存ロック内で再判定する。成功なら WT・残骸・自セッションの ref の処理は完了であり、手順 6 の削除は不要。拒否なら理由と対象パスを報告する。state が無い・無効な残骸は保留する。

失敗・放棄したセッション、または成功・保存済みと確認できないセッションは、拒否時に **WT も含め全体を保持**し、下の通常の worktree 削除や手順 6 のゲート A へ迂回しない。draft・`previous-review.md`・編集済み候補・未知ファイルがあれば、保存先に同名・同内容のファイルがあっても失敗退役では残す。findings が空でも coverage・unverified candidates・timing・固定項目・未知フィールドの編集は成果であり、名前や空配列だけで未着手 scaffold と判断しない。

停止未確認 **だけ** が拒否理由なら、実際に担当プロセスと子孫の停止を確認した人だけが、確認内容を空白だけでない自由記述の理由として次を実行できる。年齢・PID 不在・モデルの fail は確認の代わりにならず、自動で理由を作らない。この引数が代替するのは停止証拠だけで、成果・未知ファイル・Git の安全検査は迂回しない。

```bash
python3 "$PR_REVIEW_HELPER" cleanup --strict-reap --allow-failed --state "$STATE_FILE" \
  --operator-confirmed-stopped "$CONFIRMED_STOP_REASON"
```

helper の結果にある削除・保留対象と理由を報告する。通常の保存済みセッション（同じセッションの成功記録で確認できるもの、または `run_context` の無い旧形式で保存済み本文を照合できるもの）に限り、helper が拒否しても、以下の clean 確認と手順 6 の従来の照合を使える。

#### 通常の worktree 削除

削除してよいのは、手順 4 で clean を確認した次の worktree だけである。

- 手順 3 の祖先型または PR 型で取り込み済みと判定した branch を checkout している worktree（PR 型では branch の先端と `headRefOid` の一致も確認する）
- 上の helper 判定を先に行い、通常の保存済みセッションと確認できた、オープン PR に対応しない `/tmp/pr-review-*` の worktree

それ以外の worktree は削除せず、手順 11 で報告する。手順 1 で対象外にしたもの（オープン PR に対応するもの、`prunable`・`locked` のもの、studio worktree）のほかに、branch を checkout していない detached な worktree（PR 修正ループや agent-runner など、別の run が作ったもの。上の `/tmp/pr-review-*` は除く）も対象外である。HEAD が `origin/main` から到達可能で clean でも、所有者が使っている作業場所かどうかは Git から分からない。`/tmp/pr-review-*` の worktree も detached だが、親の `session.json` で対応する PR を確かめられるので、手順 1 の条件で選ぶ。

submodule を含む worktree では `git worktree remove` が次で失敗する。

```
fatal: working trees containing submodules cannot be moved or removed
```

手順 4 で clean を確認済みの worktree に限り `--force` を付ける。確認していない worktree に `--force` を付けない。

```bash
git worktree remove --force <path>
```

`git worktree remove` は対象の登録も消すので、続けて `git worktree prune` を実行しない。対象を限定しない `git worktree prune` は、片付け対象と関係の無い `prunable` な登録をすべて消す。repair 前の移動済み worktree の登録が消えると、`git worktree repair` で戻せず、移動先の本体は HEAD・index との対応を失う。存在しないパスへの `git worktree remove`（`--force` の有無を問わない）も同じく登録を消すので、`prunable` な worktree に使わない。

通常の保存済みセッションでは、worktree 本体の削除と、手順 6 の残骸削除は **別の判断**である。worktree 本体は追跡済みの内容であり、マージ済み・clean を確認していれば削除してよい。手順 6 で保留が発生しても、worktree 本体の削除まで止める必要はない。

### 6. ゲート A: 残骸ディレクトリは照合してから消す

この節は通常の保存済みセッションだけに適用する。手順 5 で helper が拒否した失敗・放棄・成功未確認のセッションには適用せず、`previous-review.md` の例外も使わない。

`git worktree remove` は作業ツリーだけを消す。親ディレクトリに残る `session.json` や `review-backup/` は **git 管理外**であり、`git status` にも `git worktree list` にも現れない。

ゲート A の照合候補にする前に、helper の `state_file` が候補直下の `session.json` であることを確かめ、その state の `worktree` が候補内の `worktree/`、`backup_dir` が実在する候補内の `review-backup/`、`draft` がその `review-backup/` 内を指すことを確認する。さらに `destination` が安全に解決できて正しいリポジトリの `reviews/` 配下に収まることを確認する（基準は `version` 7 では `parent_root`、6 では `main_root`）。`review-backup/` がない場合は **`review-backup/ 欠落`** と分類する。

`worktree/` が残っている候補は手順 4・5 の worktree 安全確認に委ね、ゲート A では削除しない。worktree 削除後にゲート A で候補を削除できるのは、直下のエントリが `session.json` と `review-backup/` のみの場合に限る。一時 clone の `repo/` が残る候補（state の `target_kind` が `clone`）は、helper の `cleanup`（`.devcontainer/cleanup-workspace.bash` の厳密な片付け）に任せ、ゲート A では削除しない。その他の未知のエントリは `未知のエントリ` としてパスとともに報告して保持し、候補を削除しない。この保留を理由に全体を停止せず、他の手順で独立して安全に確認できる操作を続行する。

`session.json` がない・読めない・有効でない、`review-backup/` が欠落またはディレクトリでない、あるいは `destination` の安全性を確認できない候補は **`対象外・保留`** とする。そのパスと不足・不一致の根拠を報告して保持し、削除しない。この分類だけを理由に全体を停止せず、他の手順で独立して安全に確認できる操作を続行する。名前や古さ、コピーされた state の `destination` だけを削除根拠にしない。

照合する保存先のパスは有効な `session.json` の `destination` から取り、branch 名の変換で推測しない。

```bash
python3 -c 'import json,sys; print(json.load(open(sys.argv[1], encoding="utf-8"))["destination"])' <残骸ディレクトリ>/session.json
```

`diff` の出力は、親の main worktree の `tmp/agents/` に作ったセッションディレクトリへ書く（親 checkout の root で実行する）。セッションディレクトリは手順 6 の最初に 1 回だけ作り、表示された絶対パスを控える。

```bash
GATE_DIR="$(uv run --no-project python .agents/scripts/agent_tmp.py mkdir repo-cleanup-gate-a)" && printf 'GATE_DIR=%s\n' "$GATE_DIR"
```

シェル変数は Bash の呼び出しをまたいで残らない。以降の呼び出しでは、先頭で `GATE_DIR=<表示された絶対パス>` を設定し直す。候補ごとに番号 `<n>` を振り、判定に使う出力は `diff` と同じ呼び出しの中で表示する。

```bash
GATE_DIR=<表示された絶対パス>
diff -rq <残骸ディレクトリ>/review-backup <保存先ディレクトリ> > "${GATE_DIR:?}/diff-<n>.out" 2> "${GATE_DIR:?}/diff-<n>.err"; echo "exit=$?"
cat "$GATE_DIR/diff-<n>.out"; printf '%s\n' '--- stderr ---'; cat "$GATE_DIR/diff-<n>.err"
```

手順 6 のすべての候補の判定を終えたら、`GATE_DIR=<表示された絶対パス>` を設定し直したうえで `uv run --no-project python .agents/scripts/agent_tmp.py rm "${GATE_DIR:?}"` で消す。`GATE_DIR` が空なら `:?` が失敗し、何も消さない。ガードはセッションディレクトリ以外の削除先を拒否する（AGENTS.md「一時ファイル・ディレクトリの削除」）。判定の途中で停止した場合は、`$GATE_DIR` の完全パスを手順 11 で報告する。

削除してよいのは、次をすべて満たすときだけである。空の `grep '^Only in .*review-backup'` だけを削除許可にしてはならない。

- `diff` の stderr（`"$GATE_DIR/diff-<n>.err"`）が空である。保存先ディレクトリ不在はここに出る（終了コード 2）。stderr があれば削除しない
- stdout に `Files ... differ` が無い
- stdout の `Only in ...review-backup` が、`previous-review.md` 以外に無い。`previous-review.md` はセッション snapshot であり、保存先へコピーせず、この判定からも除外する

どれか一つでも欠ければ削除しない。

- `Only in ...review-backup` の対象がレビューファイル（`<model>.md` や `<model>--<agent_id>.md` などの `*.md`。`previous-review.md` を除く）なら保存先へ `cp` する。コピーは非破壊であり、AskUserQuestion は不要。コピー後に述語を再実行する
- `previous-review.md` は保存先へコピーしない
- `Files ... differ` のレビューファイルは保存先のファイルを上書きしない。残すか別名退避するかをユーザーに確認し、確認が終わるまで残骸は消さない

```bash
cp <残骸ディレクトリ>/review-backup/<レビューファイル>.md <保存先ディレクトリ>/
```

`reviews/` は `.gitignore` 対象であり、git は一切保護しない。

### 7. 作業ツリーを origin/main へ更新する

メイン作業ツリーが dirty かどうかでは止めない。未コミットの変更を失うかどうかは checkout の成否で決まる。`--force` / `--merge` を付けない `git checkout` は、ローカルの変更が checkout 先と衝突すると何も変更せずに中断し、衝突しない変更はそのまま引き継ぐ。

checkout の前に、失敗時の比較用として HEAD と作業ツリーの状態を記録する。

```bash
git rev-parse HEAD
git status --short
```

```bash
git checkout --no-recurse-submodules --detach origin/main
```

`--no-recurse-submodules` は、利用者設定の `submodule.recurse` に関係なく、checkout が submodule の中身に触れないようにする。段階 2（#628）より前の main worktree を新しい `origin/main` へ checkout すると、消えた `public` submodule の checkout（ignored のレビュー結果などを含む）が `public/` に残る。これを git に消させない。残った `public/` は、Dev Container の作成時に `install_beforehand.bash` が失うものの無い場合だけ消す（`.devcontainer/README.md`）。

- 成功（exit 0）: 手順 7 の最後の記録へ進む
- 失敗（exit 0 以外）: git が出力した衝突パスを添えてユーザーへ報告し、手順 7 を停止する。`git rev-parse HEAD` と `git status --short` が checkout 前の記録と一致し、HEAD と作業ツリーが変わっていないことを確認する。手順 8 以降は続ける

衝突を `--force` / `--merge` / `git stash` / `git reset` で回避しない。

checkout に成功した場合は、手順 7 の最後に、引き継いだ未コミット変更を `git status --short` で記録し、手順 11 で報告する。

ローカル `main` branch は作成しない（プロジェクト規約）。

### 8. マージ済みローカル branch を削除する

手順 7 のあとで、手順 3 で取り込み済みと判定したローカル branch だけに実行する。`git branch -d` の成功だけを取り込みの証拠にしない（upstream に先端があれば未取り込みでも成功し得る）。その判定はメイン作業ツリーの未コミット変更に依存しないため、dirty なだけでは止めない。手順 7 が衝突で停止しても続ける。メイン作業ツリーが feature を checkout したままだと `git branch -d` は `used by worktree` / `checked out` で失敗する。

```bash
git branch -d <branch>
```

まず `-d` を使う。`-D` を許すのは、下の `not fully merged` に対する PR 型の例外だけである。

`-d` が拒否した場合、理由で分岐する。拒否を未マージと同一視しない。

- `used by worktree` または `checked out`: 未マージではない。手順 7 をまだ実行していなければ手順 7 に戻る。手順 7 が衝突で停止した場合は、メイン作業ツリーが checkout しているこの branch を削除せず報告する。他 worktree が掴んでいるならその worktree を残し、この branch は削除しない
- `not fully merged`: 手順 3 の `merge_evidence` で切り分ける。通常の判定（`pr` なし）が終了コード 1 なら削除しない。
  - **PR 型の例外:** 手順 3 の「削除の直前の取り直し」を `merge_evidence <root> refs/heads/<branch> <branch> <merged.json> <open.json> pr` で行う。取り直しを通過し、終了コード 0 で PR の base から `mergeCommit.oid` に到達できることを確認したときだけ `git branch -D <branch>` を使ってよい。Open PR に対応せず、どの worktree もその branch を checkout していないことも再確認する。squash 取り込みでは履歴上の祖先でないため `-d` に拒否されても、この証拠で取り込み済みと判断できる。
  - 通常の判定が `kind: ancestor` で `pr` を付けた判定が終了コード 1 なら、`-D` を使わず、削除を保留した理由を報告する。`git branch -d` は、upstream の remote-tracking ref があれば upstream と、無ければ HEAD と比較する。
    - upstream が branch の tip を含まない（別の branch を upstream にしている、マージ後に remote branch が書き換えられた）: 手順 7 の checkout が成功していても拒否され、HEAD が tip を含むと git は `even though it is merged to HEAD` の warning を出す。upstream が tip を含まないため削除を保留したと報告する
    - upstream の remote-tracking ref が無い（remote branch の削除後に prune されたもの、upstream 未設定のもの）うえに、手順 7 が衝突で停止して HEAD が古い `origin/main` のまま: HEAD が古いため削除を保留したと報告する
    - base が `main` 以外で、手順 7 の後の HEAD（`origin/main`）が先端を含まない場合は、upstream に先端が含まれないか upstream が無ければ拒否される。「base が `main` 以外で、`-d` が比べる upstream・HEAD が先端を含まないため保留した」と報告する

detached HEAD では次の warning が出るが、**削除が成功していれば正常**である。upstream にマージ済みであることは確認できており、拒否ではない。

```
warning: deleting branch '<branch>' that has been merged to
         'refs/remotes/origin/<branch>', but not yet merged to HEAD
```

### 9. pr-review の pinned ref を削除する

pr-review スキルはレビュー対象の PR head をローカル専用 ref `refs/pr-review/<PR番号>` に pin する。正常終了時は helper の `cleanup` が自セッションの commit を指す ref だけ削除する。別セッションが pin し直した ref や、中断・失敗したセッションの ref は残り得る。

手順 1 のオープン PR の番号に対応する ref は到達可能でも削除しない。残した ref の完全名をユーザーに報告する。その他の残存 ref について、指す commit が `origin/main` から到達可能かを確認する。

```bash
git merge-base --is-ancestor <sha> origin/main
```

オープン PR に対応しない ref が到達可能なら内容は `origin/main` に取り込み済みであり、pin を消しても失うものは無い。ローカル専用 ref でありゲート B の対象外なので、ユーザー確認なしに削除してよい。

```bash
git update-ref -d refs/pr-review/<PR番号>
```

到達不能な ref は削除しない。対応する PR がオープンなら進行中・中断したレビューの可能性があるため残し、マージ済みなのに到達不能なら（force-push 等で履歴から外れた場合）ユーザーに報告する。

### 10. ゲート B: リモート branch の削除はユーザー確認を得る

手順 8 でローカル branch を消すと対象名が手元から消える。手順 3 のマージ済み PR 一覧の `headRefName` から、実在する `refs/remotes/origin/<branch>` を独立に洗い出す。`origin/HEAD`・`origin/main` と Open PR に対応する branch は候補から除外する。

各 branch に `merge_evidence <root> refs/remotes/origin/<branch> <branch> <merged.json> <open.json>` を実行し、終了コード 0 のものだけを候補にする。統合先の branch は候補にしない。ローカル branch を消せたことや、branch 名だけを根拠にしない。候補には **PR 番号・リモート側の先端 SHA・判定区分・base**（`baseRefName`）を添えて提示する。

マージ済みでも、リモート branch の削除を独断で実行しない。対象を提示してユーザー確認を求める。承認後は、次の順で照合する。

1. 手順 2 と同じ fetch をやり直し、リモート側の候補と PR の base の ref を更新する。失敗したら削除しない。ここでは手順 5・8 と異なり、base の ref だけに限定しない。
2. 手順 3 の取り直し方に従い、既存の `PR_DIR` に OPEN → MERGED の順で一覧を取り直す。
3. リモート側の ref に対して `merge_evidence` をやり直す。終了コード 0 で、先端 SHA が提示した値と同じものだけを削除する。SHA が変わったものは削除せず、再判定・再確認する。

```bash
git push origin --delete <branch>
git fetch --prune
```

### 11. 最終状態を報告する

```bash
git status
git worktree list
git branch -a
```

削除した対象、保留した対象、その理由を報告する。手順 7 で引き継いだ未コミット変更（`git status --short`）と、手順 7 が衝突で停止した場合の衝突パスも報告する。

手順 1 で控えた `prunable`・`locked` な worktree と、手順 4・5 で削除しなかった worktree は、パスと理由（`prunable` や `locked` の行の内容、`git -C` の終了コード、branch を持たない別 run の worktree であること）を添えて、「照合が必要」と報告する。移動済みの worktree は、所有者が移動先を確かめて `git worktree repair <移動先>` を個別に行う。本体が無い登録は、所有する run の停止と対応を確かめた所有者が、対象を限定して回収を判断する（`.devcontainer/README.md` の「worktree 接続の受け入れと通常の復旧」）。このスキルでは repair も回収も行わない。

手順 1 で残した studio worktree は、パスと「制作用の worktree（AGENTS.md の「編集前の確認」）のため残した」理由を報告する。照合が必要とは書かない。

登録先が無い checkout・clone・worktree（`projects.toml` に origin が無いもの）は **「対象外」** として、パスと origin を報告するだけにする。登録の可否や削除の判断を求めない。登録は、そのリポジトリで開発を続けると決めた人が、別の依頼として行う。

`tmp/agents/` に残っているセッションディレクトリも報告する。

```bash
ls -la --time-style=long-iso "$(uv run --no-project python .agents/scripts/agent_tmp.py root)/tmp/agents/" 2>/dev/null
```

各エントリの完全パスと最終更新日時を報告する。削除はユーザーが項目ごとに確認した場合だけ行う。削除には AGENTS.md「一時ファイル・ディレクトリの削除」のガード手順（`agent_tmp.py rm`）を使う。`tmp/agents/` 以外の `tmp/` 直下は報告の対象外であり、触らない。

## Red Flags: 手を止めてワークフローに戻る

- 「Merge 済みなので役目は終えている」を根拠に git 管理外ファイルを消そうとしている
- 「ディレクトリ名が `stale` / `tmp` / `pr-review-*` だから」を削除の根拠にしている
- 中身を保存先と照合せずに「軽微なメモ」「レビューのメタデータ」と分類している
- helper の strict cleanup を使わず `rm -rf` を実行しようとしているが、直前に `diff` または `cmp` を実行していない
- `Files ... differ` や `diff` の失敗を無視して「固有ファイルが無いから消してよい」としている
- `review-backup/` 欠落、無効な `session.json`、未知のトップレベルエントリがある候補を削除しようとしている、またはその候補だけを理由に独立して安全な cleanup まで停止しようとしている
- 手順 5 の削除対象に当たらない worktree を、「実体が無い」「`prunable`」「HEAD が `origin/main` から到達可能」を根拠に消そうとしている
- 一括 `git worktree prune` の代わりに、`prunable` な登録を `git worktree remove` で 1 件ずつ消そうとしている
- 「branch の先端が `origin/main` の祖先でないから未取り込み」と決め、PR 型の証拠を確認していない
- PR が MERGED というだけで、先端と `headRefOid` の一致や `mergeCommit` の到達可能性を確かめずに `-D` を使おうとしている
- リモート branch を削除してから「不要なら戻せます」と報告しようとしている
- 「時間が無い」「手早く」と言われたので確認を飛ばそうとしている
- 登録していない origin の checkout・clone・worktree を見て「登録しますか」「削除しますか」と聞いている

**いずれかに該当したら、対象の削除を中止する。残骸候補は手順 6 で報告・保留し、独立して安全性を確認できた操作は続行する。**

## 言い訳と現実

| 言い訳 | 現実 |
|---|---|
| 「PR は Merge 済みだから、レビュー成果物の役目も終わった」 | マージされたのは追跡対象のコードだけである。git 管理外のレビュー結果は 1 バイトもマージされていない |
| 「ディレクトリ名が stale なので消してよい」 | 名前は中身を保証しない。照合していないなら未保存データの有無を知らないだけである |
| 「中を見たら軽微なメモだった」 | 軽微だと判断したのではなく、保存先と照合していないだけである。照合は `diff -r` 1 回で済む |
| 「内容差分があっても固有ファイルが無ければ失うものはない」 | 同名の未保存稿は `Files ... differ` になる。`previous-review.md` だけをコピーして消すと新しい原稿が消える |
| 「worktree は clean だったのでデータ損失はない」 | `git status` は gitignore 対象ファイルも、worktree の外にある残骸も見ない |
| 「`prunable` で実体が無いので、登録を消しても失うものは無い」 | `prunable` は登録パスに接続できないという情報である。本体を移動しただけでも出る。親ディレクトリが消えた登録も、所有する run が照合を待っていることがある。消した登録は repair で戻せない |
| 「HEAD が `origin/main` から到達可能で clean なので、detached な worktree を消しても失うものは無い」 | 追跡内容は失わなくても、別の run が使っている作業場所と登録を奪う。branch を持たない worktree の所有者は Git から分からない。例外は、親の `session.json` で対応する PR を確かめられる `/tmp/pr-review-*` だけである |
| 「一括 prune は危ないので、消してよい登録だけを `git worktree remove` で個別に消せばよい」 | 存在しないパスへの `remove` も、prune と同じく登録を消す。どの登録を消すかは所有者が照合して決める。片付けの手順では決めない |
| 「消した後で問題があれば言ってもらえばいい」 | `rm -rf` に取り消しは無い。削除の前だけが確認である |
| 「マージ済み branch の削除は cleanup の一環」 | ローカルはそうである。リモートは他人が見る共有物であり、外向きの操作である |
| 「`origin/main..<branch>` に出力があるから未取り込み」 | squash では commit が作り直される。MERGED PR の `headRefOid` と先端が一致し、`mergeCommit` が `origin/main` の祖先なら取り込み済みと判定できる |
| 「手早くと言われた」 | 照合は数秒で終わる。失ったレビューの再生成はそれより桁違いに高い |
| 「untracked が出るのは仕方ない。毎回訊けばよい」 | 訊かれるのは、判定不能な生成物を作り続けている上流の手順があるからである。生成側を直せば訊く必要そのものが無くなる |
| 「毎回同じ確認で面倒なので `.gitignore` に入れる」 | `git status` から消えるだけで、復元不能なファイルであることは変わらない。gitignore 対象は本スキルのガードレールで照合なしの削除を禁じており、判定不能なまま残り続ける |
| 「メイン作業ツリーが dirty なので、origin/main への更新も branch 削除も止める方が安全」 | `--force` / `--merge` なしの `git checkout` は、衝突すると何も変更せずに中断する。失うかどうかは dirty かどうかではなく checkout の成否で決まる。一律に止めると、失うものが無い整理まで止まる |

## ガードレール

- ローカル `main` branch を作成しない。
- `git branch -D` は、手順 8 の `not fully merged` に対し、MERGED PR の `headRefOid` とローカル先端の一致・`mergeCommit` の到達可能性を再確認できた例外だけに使う。マージ判定や worktree の保護を握り潰すために使わない。
- clean を確認していない worktree に `--force` を付けない。
- 対象を限定しない `git worktree prune` を実行しない。
- `prunable`・`locked` な worktree と、branch を checkout していない別 run の worktree（手順 5 の `/tmp/pr-review-*` を除く）を `git worktree remove` しない。
- studio worktree（`locked agent-studio:` の行、または git dir の `agent-studio.json`）を、ロックの有無にかかわらず `git worktree remove` しない。中の追跡外・ignored のファイルを消さない。
- 手順 7 の checkout の衝突を `--force` / `--merge` / `git stash` / `git reset` で回避しない。衝突したら停止して報告する。
- ユーザー確認なしに `git push`（`--delete` を含む）を実行しない。
- Open PR が残っている branch と worktree、および対応する `refs/pr-review/*` を削除しない。detached な pr-review worktree も含む。
- `reviews/` や `docs_draft/` など gitignore 対象ディレクトリの内容を、照合せずに削除しない。例外は、helper が strict cleanup で検証した停止確認済み未着手の失敗セッション、このスキルが作った `$GATE_DIR`、ユーザーが項目ごとに確認した `tmp/agents/` のエントリだけである。
- `tmp/agents/` のエントリを、ユーザーが項目ごとに確認する前に削除しない。
- コンフリクト解消、rebase、リリース作業は行わない。

## 関連スキル

- `pr-review` — `/tmp/pr-review-*/` の使い捨て worktree、`review-backup/`、`refs/pr-review/<PR番号>` の pinned ref を作る側。手順 6 の残骸と手順 9 の ref はこのスキルの生成物である
- `version-export` — リリース手順。一時生成物を worktree の外（親の main worktree の `tmp/agents/`）へ出す原則を共有する

## ランタイムごとの違い

- Claude Code では、ユーザー確認（手順 6 の上書きの確認、手順 10 のゲート B、手順 11 の `tmp/agents/` の削除）に `AskUserQuestion` を使う
- frontmatter の `allowed-tools` の値は Claude Code の許可の一覧の書式で書いている。Claude Code は、ここに挙げたツールを許可の確認なしで実行する。Devin も同じ値を読み、自分のツール名と一致する名前だけを自動で承認する（このスキルでは read・grep・glob。`devin skills show repo-cleanup-after-merge` で確かめた）。どちらのランタイムも、一覧に無いツールを使えなくするわけではない。ほかのランタイムでの扱いは確認していない
