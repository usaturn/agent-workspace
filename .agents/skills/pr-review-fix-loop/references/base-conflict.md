# base の取り込みの手順（base-conflict）

PR が base と競合して止まったときに、司令塔が base の取り込み・解消・検証・push・新しい run の開始まで進む手順である。手順の本体はこのファイルに置き、呼ぶ側（pr-review-fix-loop の SKILL.md、issue-to-pr の SKILL.md、review-fix-planning の `references/execution.md`）は差分だけを書く。

- 実行するのは司令塔（あなた）である。取り込み・解消・追随（6 節）を修正の runner 担当（`fix.implement`）に任せない。runner の取り込みは `allowed_files` の中の fast-forward commit を前提にし、base 側の変更を含む merge commit は担当ファイルの外の変更になるためである。
- 解消の commit は、新しい run の 1 サイクル目のレビュアーを必ず通ってからマージされる（10 節）。これがマージの前の関門である。
- base は PR の `baseRefName` を使う。`main` を決め打ちしない（統合用の branch に向けた PR でも成り立つ）。
- 競合しない base の進み（`mergeable: true` で `mergeable_state` が `clean`・`behind`・`blocked` など）には取り込みを求めない。今までどおり進む。

## 1. 手順に入る条件

次の (1)・(2) の両方を満たすときだけ、この手順に入る。停止理由の文言で分岐しない。

1. 停止の原因が競合である:
   - `cycle-begin` が終了コード 4・`stage: base_conflict` を返した、または
   - finalize の結果の `blocked_by` が `base_conflict` である（`mergeable: CONFLICTING` の停止だけがこの項目を持つ）。
2. 停止の後に読み直した PR が競合している: 次の出力の `mergeable` が `CONFLICTING`。

```bash
gh pr view <PR> --repo <repo> --json mergeable,mergeStateStatus,baseRefName,headRefOid
```

読み直しの結果ごとの扱い:

| `mergeable` | 扱い |
| --- | --- |
| `CONFLICTING` | 条件 2 を満たす。`baseRefName`・`headRefOid` を記録して進む |
| `UNKNOWN` | GitHub が計算中である。少し待って読み直す（`monitoring-long-tasks` で期限を決める）。期限までに `UNKNOWN` が解消しなければ、手順に入らず停止として報告する |
| `MERGEABLE` | 競合は解消している。手順に入らず、既存の停止の扱いのまま報告する |

競合した base の SHA はここでは読まない。`baseRefOid` は base の今の先端ではなく、PR の head を最後に push した時点の base のままのことがあるため（PR #1093・#1147 で観測）、5 節で fetch した `origin/<baseRefName>` から読む。

(1)・(2) を満たしても、次の場合は取り込まない:

- 利用者が「マージ禁止」「編集禁止」を明示した起動である。取り込まずに止まる。
- run が `fixes_pushed`（`ended_by: cycle_limit`）で終わった。競合していても手順に入らず、マージしていない未完了として既存どおり報告し、報告に `mergeable` を書く（続けるかは利用者が決める）。`cycle-begin` の上限の判定と競合の検出の順序は変えない。
- 同じ起動の中の取り込みが上限に達している。上限は 3 回である。この起動で始めた run のうち `run.json` に `base_merge` がある run の数（この起動の中で、取り込みから新しい run の開始まで行った回数）を数え、3 なら取り込まずに止まって利用者に戻す（11 節）。
  - 起動は、issue-to-pr の 1 回の run、または利用者が起動した `/pr-review-fix-loop` の 1 回の起動である。利用者が新しく起動したとき（`/pr-review-fix-loop` の再実行、issue-to-pr の再開）は 0 から数える。issue-to-pr の再開でも、予算は前の run からの残りのままである（3 節）。
  - 6 節の「base が進んでいたとき」のやり直し（解消の前に戻し、merge commit を残しても push してもいない）と、6 節の「取り込むものが無かったとき」は数えない。
  - 前の取り込みで始めた run が 1 サイクル目の `cycle-begin` でまた競合して（レビュアーを起動せずに）終わった場合も、上限の中なら取り込む。前の取り込みは、次の run のレビュアーが確かめる（10 節）。
- その他の `stopped`（権限・環境の障害、全レビュアーの失敗など）。PR が競合していても取り込まない。

## 2. finalize が止まったサイクルの記録

finalize が `blocked_by: base_conflict` で止まった場合（`no_fix_needed` のサイクルが `stopped` になる）、結果の `comment` の有無で 2 つの経路に分ける。review-fix-planning はサイクルの中で base を取り込まず、`stopped` で終える。

- **投稿の前に止まった（結果に `comment` が無い）**: このサイクルの判断の記録は PR にまだ無い。review-fix-planning の「作業終了前のPR投稿」の手順（`upsert_pr_comment.py`）で、同じ `round` の `stopped` の記録を投稿してから、`--finalize-result` を付けずに `cycle-end` を呼ぶ。
  - `stop_reason`: `external: PR が base（<baseRefName> <記録した base の SHA の 12 桁>）と競合している（mergeable=CONFLICTING）`
  - 「作業結果」に競合した base とファイルを書く。投稿の前に次の先行の調査で base の SHA と競合するファイルの一覧を調べる。
    1. `repository-ownership` で PR のリポジトリの checkout（`TARGET_ROOT`。issue-to-pr の run ではその `TARGET_ROOT`、単独起動では 4 節と同じ決め方）を決めてから調べる。現在地の checkout で調べない。
    2. `git -C "$TARGET_ROOT" fetch origin <baseRefName>` の後、`git -C "$TARGET_ROOT" rev-parse --verify refs/remotes/origin/<baseRefName>` の結果を `BASE_SHA` として記録する（5 節と同じ取り方）。
    3. 競合するファイルは、現在地の `HEAD` ではなく 1 節で読んだ `headRefOid` に対して `git -C "$TARGET_ROOT" merge-tree --write-tree --name-only <headRefOid> "$BASE_SHA"` で求める。`headRefOid` の commit が `TARGET_ROOT` に無ければ、先に `git -C "$TARGET_ROOT" fetch origin <headRefName>` で取る。
    4. どれかが失敗したら、取れた値と取れなかった理由で停止の記録を投稿し、`cycle-end` まで進めてサイクルを終える（先行の調査の失敗で、停止したサイクルの記録と終了を妨げない）。SHA が取れなかったときの `stop_reason` は `external: PR が base（<baseRefName>、SHA は未取得: <理由>）と競合している（mergeable=CONFLICTING）` とし、古い SHA などで埋めない。接頭辞は `external:` のままにする（止まった原因は PR と base の競合であり、SHA が取れなかったことは記録の補足であるため）。
  - 投稿した停止理由の SHA は、`STOP_BASE_SHA` として `BASE_SHA` とは別に控える（6 節のやり直しで `BASE_SHA` を読み直しても、投稿済みの値を失わないため）。先行の調査で記録した `BASE_SHA` と競合するファイルの一覧は、5 節でそのまま使い、5 節では fetch し直さない（例外は 6 節のやり直しだけで、そのときは fetch して `BASE_SHA` と一覧を読み直し、`STOP_BASE_SHA` は保持する）。SHA を取れなかった場合は 5 節で取り直し、そこでも取れなければ取り込みに進まずに止まる。
  - 投稿できなければ、その記録を `cycle-end --record-file` に渡す。
- **投稿の後に止まった（結果に `comment` がある）**: `no_fix_needed` の記録は投稿済みである。既存どおり `cycle-end --finalize-result` がサイクルを `stopped` にする。投稿済みのコメントは書き換えない。競合した base とファイルは、新しい run の 1 サイクル目の状況コメントの「レビュー状況」に書く（10 節）。

`cycle-begin` が `base_conflict` で止まった場合は、サイクルを作らず、このサイクルの判断が無いため状況コメントを投稿しない。`next` の `finish --abort` で終える。

## 3. 予算の確認（issue-to-pr の run のときだけ）

issue-to-pr の run では、取り込みのたびに、その取り込み（merge）を始める前に、残りの予算を 1 回確認する。push の後に予算で止まらない。

- 見込み = その run で記録した正式検証の所要時間 ＋ 15 分（取り込み・検証）＋ 60 分（1 サイクル分: レビュー 45 分＋計画・修正 15 分）。正式検証の所要時間は、PR の前の検証の記録またはループのサイクルの正式検証の記録から読む。記録から読めなければ、予算不足として扱う（レビュー前の merge commit を PR に残さない）。
- 残りの予算は `.agents/execution-budget.md` の数え方（`issue_budget.py show --ledger <ledger>`）で求める。予算は issue-to-pr の run の予算で、取り込みのたびに延長・リセットしない。
- 残りが見込みに満たなければ、取り込まず・push せずに止まって報告する（報告に見込みと残りの予算を書く）。
- push の後は必ず新しい run を始める（push した merge commit をレビューに通すため）。取り込み・検証が見込みを超えて予算を超えたときは、新しい run を続け、予算の超過を最終報告に書く。

単独起動の `/pr-review-fix-loop` に予算の確認は無い。

## 4. 作業する worktree

親の main worktree・登録された clone・レビュー用の detached worktree では merge しない。

- **issue-to-pr の run**: その run の feature worktree を使う。取り込みの前に、`implement_task.py isolate --repository <feature worktree> --adopted <PR の HEAD（headRefOid）> --branch <headRefName> --git-root <対象の checkout（TARGET_ROOT）>` で採用した SHA と照合し、出力の `worktree` を作業する worktree にする（ずれが無ければ今の worktree のまま。外部の変更は隔離して残す）。`--adopted` の PR の HEAD は `PUSHED_SHA` と一致することを確かめた値である。隔離に失敗したら（exit 1）安全境界として止まる。単独起動ではこの照合を行わない。helper は issue-to-pr の `.agents/skills/issue-to-pr/scripts/implement_task.py`（親の main worktree）を使う。
- **単独起動**: 先に `repository-ownership` で PR のリポジトリの checkout（`TARGET_ROOT`。ワークスペースなら親の main worktree、プロジェクトなら `project_clone <name>` の登録された clone）を決める。下の探索・fetch・worktree の作成は、すべて `git -C "$TARGET_ROOT"` で行う。
  1. `git worktree list --porcelain` から、branch が PR の head branch（`headRefName`）で、HEAD が PR の HEAD（`headRefOid`）と一致する linked worktree を探す。
  2. 見つかり、`git status --porcelain` が空なら、それを使う。
  3. branch と HEAD が一致するが `git status --porcelain` が空でない worktree は使わず、止まって報告する（他の作業の未 commit の変更を巻き込まない）。
  4. 一致する worktree が無ければ、`git fetch origin <headRefName>` の後で、親の `.claude/worktrees/` の下の存在しないパスに `git worktree add --detach <path> origin/<headRefName>` で新しい worktree を作る。ローカル branch を作らないので、既存の同名の branch と衝突しない。

作業する worktree が決まったら、その root に移って以降の工程を行う。取り込みの前に、その root で次を確かめる。どれかを満たさなければ止まる。

```bash
assert_working_root <name>   # repository-ownership の関数。name か owner/repo
git rev-parse --show-toplevel
git remote get-url origin
git branch --show-current    # detached なら空
git rev-parse HEAD           # headRefOid と一致する
git status --porcelain       # 空
```

単独起動で作った worktreeは、ループの終わり（マージ・停止）の後も消さず、完全パスを報告する（片付けは repo-cleanup-after-merge が行う）。

## 5. 競合するファイルと base の記録

取り込み前の PR の HEAD（1 節の `headRefOid`）を記録する。7 節の戻し方の照合に使う。

```bash
git fetch origin <baseRefName>
BASE_SHA="$(git rev-parse --verify refs/remotes/origin/<baseRefName>)"
git merge-tree --write-tree --name-only HEAD "$BASE_SHA"
```

- `git merge-tree` には `BASE_SHA` を渡し、記録した SHA に対する競合するファイルの一覧を求める。作業ツリーは変えない。終了コード 0 は競合なし、1 は競合ありで、出力に競合するファイルの一覧が含まれる。その他の終了コードは障害として止まる。ファイルの一覧を記録・報告用に控える。
- 競合した base の ref は `baseRefName`、SHA は fetch の直後に読んだ `BASE_SHA`（完全な SHA）である。2 節の停止理由・10 節の状況コメント・11 節の報告は、この記録を使う。2 節の先行の調査で記録した場合は、fetch・`git merge-tree` をやり直さずにその記録を使う（先行の調査は 4 節で確かめた worktree の HEAD と同じ `headRefOid` に対して求めている）。先行の調査で SHA を取れなかった場合はここで取り直し、それでも取れなければ取り込みに進まずに止まる。例外として 6 節のやり直しでは、必ず fetch して `BASE_SHA` と一覧を読み直す。
- `refs/remotes/origin/<baseRefName>` と完全な名前で読むのは、`origin/<baseRefName>` と同じ名前のローカルの branch・tag があると短い名前がそちらに解決されるためである（`repository-ownership` の `scan_before_push` と同じ扱い）。

## 6. 取り込みと解消

merge の直前に `git rev-parse --symbolic-full-name origin/<baseRefName>`（merge と同じ短い名前）を読み、出力が `refs/remotes/origin/<baseRefName>` そのものかを確かめる。一致したら `git rev-parse --verify refs/remotes/origin/<baseRefName>` を読み、記録した `BASE_SHA` と比べる。

- 出力が `refs/remotes/origin/<baseRefName>` でない場合（別の ref 名になる、または同名の ref があって ambiguous のエラーになる。ambiguous のときは標準エラーに警告とエラーを出し、標準出力は空で終了コードは 0 のままなので、終了コードではなく出力で判定する）は、同名のローカルの branch・tag（`refs/origin/<baseRefName>` など、短い名前を別の ref に解決させるものを含む）がある。fetch し直しても直らないため、merge せずに止まる（11 節）。
- 出力が一致し、完全な名前の値が `BASE_SHA` と違う場合は、5 節（または 2 節の先行の調査）の後にほかの fetch が `origin/<baseRefName>` を進めている（remote-tracking ref は同じリポジトリのすべての worktree で共有される）。merge せずに、下の「base が進んでいたとき」に従う。

```bash
git merge --no-ff origin/<baseRefName>
```

merge の直後に、取り込むものの有無と取り込んだ base を照合する。

- **取り込むものが無かったとき**: `MERGE_HEAD` が無く、HEAD が 5 節で記録した取り込み前の PR の HEAD のまま（`git merge` が「Already up to date」で終わり、`--no-ff` でも merge commit を作らないため `HEAD^2` は読めない）なら、`BASE_SHA` は既に PR の HEAD に含まれている。競合は残っていないため、戻すものも push するものも無い。取り込みを終え、1 節の `MERGEABLE` と同じく既存の停止の扱いのまま報告する（記録した `BASE_SHA` と、取り込むものが無かったことを書く）。
- **取り込むものがあったとき**: 解消を始める前に、競合で止まったときは `git rev-parse MERGE_HEAD`、競合無く完了したときは `git rev-parse HEAD^2` を `BASE_SHA` と比べる。違えば（直前の照合と merge の間に進んだ）、解消を始めずに 7 節の戻し方で戻し、下の「base が進んでいたとき」に従う。

競合の箇所（hunk）ごとに、次の 3 つに分類して解消する。どちらかの側の変更を黙って捨てない。

| 分類 | 条件 | 扱い |
| --- | --- | --- |
| 機械的 | 両側の変更を、どちらの文・コードも書き換えずにそのまま残せる（並べる順序だけを決める。例: 同じ表に別々の行を足した、同じ節に別々の項目を足した） | 両方を残して解消する |
| つなぎ | 両側の変更の意味をどちらも変えずに残すため、どちらの側にも無い文・コードを少し足す必要がある（例: 両側が同じ文の別々の箇所を書き換え、1 文にまとめ直す）。片側が改名・移動したもの自体の中身をもう片側が変えたが、改名・移動の前後の対応が両側の差分から明らか（git が改名として検出した、移動先に同じ内容がある、同じ行の別々の箇所を変えた など）で、改名・移動を保ったまま、もう片側の変更をその先に組み合わせられる場合も含む（例: 同じ 1 行の関数定義で、片側が関数名だけを、もう片側が戻り値だけを変えた。新しい名前ともう片側の戻り値を両方残す） | 行ってよい。足した・組み合わせた箇所をすべて merge commit のメッセージと新しい run の 1 サイクル目の状況コメントに列挙する |
| 追随 | base 側が削除・改名・移動・引数や形の変更をしたもの（関数・CLI のオプション・設定のキー・ファイルのパス・文書の参照先など）を、PR 側が足した・変えた行が古い形のまま使っていて（呼ぶ・参照する・オプションを渡す）、その PR 側の行を base の新しい形に合わせれば、base 側の変更と PR の目的（PR 本文・Issue が述べる変更）をどちらも保てる。git の競合が出ない自動の merge でも起きる（解消の後の静的検査・正式検証の失敗で見つかる） | 行ってよい。直すのは PR の差分の行（`git diff "$BASE_SHA"...<取り込み前の PR の HEAD>` が足した・変えた行。PR が足したファイルを含む）だけで、PR が足した行を消す・書き換えることを含む。base 側が入れた変更と、PR の差分に無い箇所は変えない。直した箇所は merge commit に含め、すべて merge commit のメッセージと新しい run の 1 サイクル目の状況コメントに列挙する（下の「追随の修正」） |
| 食い違い | 次のどれかに当たる: 両側が同じ規則・条件・値を別々の意味に変えた。片側が消したもの自体の中身を、もう片側が変えた。片側が改名・移動したもの自体の中身をもう片側が変え、改名・移動の前後の対応が差分から決まらない。PR 側の行を base の新しい形に合わせると PR の目的を保てない（PR の目的が、base 側が消したものに依っている など）。どちらかの側の変更を捨てないと解消できない。正式検証を通すのに、base 側の変更か PR の差分に無い箇所の修正が要る（例: PR が関数の引数を変え、base 側が古い引数で呼ぶ箇所を足した） | 止まる |

食い違いが 1 箇所でもあれば push せず、競合のファイル・箇所・両側の変更の要点を報告して止まる（7 節・11 節）。

すべて機械的・つなぎ・追随で解消できたら、解消したファイルを stage して merge commit を作る。メッセージに、つなぎで足した・組み合わせた箇所と、追随で直した箇所を分けて列挙する。取り込む変更があれば、競合無く完了した場合も `--no-ff` で merge commit が作られる。取り込むものが無い（Already up to date）ときは作られない（上の分岐）。

**追随の修正**:

- 追随が要る箇所は、競合の箇所を解消した後（merge commit の前）に見つかることも、merge commit を作った後の静的検査・正式検証（8 節の 3）の失敗で見つかることもある。正式検証の前に、両側が変えた Python のファイルの静的検査（ワークスペースでは AGENTS.md の「環境側の検証」の設定ファイルを指定した ruff・pyright）と関連テストを実行して、先に見つけてよい。
- merge commit を作る前に見つかったら、その修正を同じ merge commit に含める。
- merge commit を作った後に見つかったら、merge commit が未 push である（`git ls-remote origin refs/heads/<headRefName>` が取り込み前の PR の HEAD のまま）ことを確かめてから、直した PR 側のファイルだけを stage し、`git commit --amend` で merge commit を直す（メッセージに追随で直した箇所を足す。親は変わらない）。未 push を確かめられなければ直さずに止まる（11 節）。push した merge commit は直さない（12 節）。
- 直した後は、8 節の 1・2 を直した後の merge commit に対してやり直し、正式検証（8 節の 3）は最後の HEAD（直した後の merge commit）で行う。
- 1 回の取り込みの中で、追随で直して正式検証をやり直すのは 2 回まで。やり直した後も、競合の箇所の直しと追随で解消できない失敗が残れば、食い違いとして 7 節で戻して止まる。
- 直した箇所は `git show --remerge-diff <merge commit>` に現れる。新しい run のレビュアーが remerge-diff を読んで確かめる（10 節）。

**base が進んでいたとき**: 5 節（fetch・記録・`git merge-tree`）から 1 回だけやり直し、新しい先端を取り込む。このやり直しは、5 節の「2 節の先行の調査の記録を再利用し、fetch し直さない」の例外である。必ず fetch し、`BASE_SHA` と競合するファイルの一覧を読み直す（読み直さないと古い `BASE_SHA` のまま照合して再び一致しない）。2 節で控えた `STOP_BASE_SHA` は読み直さずに保持する。2 回目も一致しなければ止まる（11 節）。

- このやり直しは、取り込みを解消の前に戻しており merge commit を残しても push してもいないため、1 節の取り込みの回数に数えない。
- 停止理由をまだ投稿していない（2 節の「投稿の後に止まった」経路と、`cycle-begin` の停止の経路）場合は、やり直した記録をそのまま使う。
- 2 節の先行の調査の SHA を停止理由として投稿済みの場合は、投稿済みの停止理由は書き換えず、10 節の状況コメントに、停止理由に書いた SHA（`STOP_BASE_SHA`）と取り込んだ SHA（やり直した後の `BASE_SHA`）の両方を書き、停止理由の後に base が進んだことを明示する。競合するファイルの一覧は、実際に取り込んだ `BASE_SHA` に対するもの（やり直した 5 節の `git merge-tree` の一覧）を書き、停止理由の時点の一覧と違えばその違いも書く。

## 7. 戻し方

時点で分ける。`git reset --hard` は使わない。

- **merge commit の前（`MERGE_HEAD` がある）**: `git merge --abort` で戻す。
- **merge commit を作った後（正式検証の失敗など。6 節の追随で `--amend` した merge commit も同じ）**: `HEAD^1` が 5 節で記録した取り込み前の PR の HEAD と一致し、merge commit が未 push である（`git ls-remote origin refs/heads/<headRefName>` が取り込み前の HEAD のまま）ことを確かめてから、`git reset --keep <取り込み前の PR の HEAD>` で戻す。`--keep` は未 commit の変更があれば拒否する。戻した後の HEAD と `git status --porcelain` を報告に書く。確かめられなければ戻さず、merge commit の SHA と未 push であることを報告する。
- **push の後に食い違いに気付いた**: 戻さない（force push をしない）。新しい run のレビューの指摘として扱う。

## 8. push の前の確認

push の前に、すべてを確かめる。

1. **競合の印の残りが無いこと**: merge commit の前に、`git diff --name-only --diff-filter=U` が空であること（未解消のファイルが無い）と、5 節で控えた競合したファイルに対して `git grep -n -E '^(<{7,}|>{7,}|\|{7,})( |$)' -- <競合したファイル>` が何も出さないことを確かめる。この検査は、diff3・zdiff3 の共通祖先の印 `|||||||` と、gitattributes の `conflict-marker-size` で長さが 7 でない印も対象にする。`=======` は reStructuredText の見出しにも使うので、印の検査に使わない。commit の後も、同じ `git grep` を merge commit の内容に対して行う（`git grep -n -E '^(<{7,}|>{7,}|\|{7,})( |$)' HEAD -- <競合したファイル>`）。6 節の追随で merge commit を直したときは、直した後の merge commit に対して行う。
2. **解消の内容の記録**: `git show --remerge-diff <merge commit>` の出力を親の `tmp/agents/` に保存する（6 節の追随で merge commit を直したときは、直した後の merge commit の出力を保存する）。セッションディレクトリは `agent_tmp.py mkdir` で作り、その中にログを置く。完全パスは最終報告まで残す。

```bash
SESSION="$(uv run --no-project python "$TOOL_ROOT/.agents/scripts/agent_tmp.py" mkdir base-conflict-pr<PR>)"
git show --remerge-diff <merge commit> > "$SESSION/remerge-diff.log"
```

3. **登録先の正式な検証**: worktree の root で実行し、終了コード 0 を確かめる。ワークスペースは `./scripts/ci/verify-devenv.sh`、プロジェクトは登録先の `verify`（選び方は `.agents/projects/<name>.md`）。検証した HEAD・終了コード・所要時間・ログの完全パス（親の `tmp/agents/` に置く）を記録する。失敗が 6 節の追随（PR の差分の行だけの修正）で解消できるなら、6 節の「追随の修正」のとおり merge commit を直し、最後の HEAD で検証をやり直す。競合の箇所の直しと追随で解消できなければ食い違いである（6 節）。7 節で戻して止まる。
4. **公開前の秘密検査（秘密検査を要する登録先だけ）**: commit 後・push 前に `repository-ownership` の `scan_before_push <name>` を実行する。マージ commit で入った内容も検査する。検査範囲は `origin/main..HEAD` である。統合用の branch は `main` から作られるので、この範囲は `origin/<base>..HEAD` を含み、検査の漏れは起きない。検査した commit SHA をそのまま push に使う。base 設定が無い登録先は、その規則の検査手順（`scan_commit_range` を使う）に従う。検査を緩めない。

## 9. push

```bash
git push origin HEAD:refs/heads/<headRefName>
```

- fast-forward だけである。force push はしない。fast-forward でないと拒否されたら、止まって報告する。
- 秘密検査を行った場合は、`scan_before_push` が返した SHA をそのまま push する（`git push origin <検査した SHA>:refs/heads/<headRefName>`）。検査後に変わった HEAD を push しない。
- push の後、remote の HEAD を `git ls-remote origin refs/heads/<headRefName>` で読み戻し、push した merge commit と一致することを確かめる（`gh pr view <PR> --repo <repo> --json headRefOid` でも確かめられる）。
- issue-to-pr の run では、push した SHA を `PUSHED_SHA` として記録する（issue-to-pr の SKILL.md の 5 章）。

## 10. 新しい run

push の後は、同じ起動（issue-to-pr の run、または利用者が起動した `/pr-review-fix-loop` の 1 回の起動）の中で、必ず新しい run を `start` から 1 つ始める（push した merge commit をレビューに通すため）。その run がまた競合で止まったら、1 節の上限まで、この手順を 1 節から繰り返す。

- オプションは最初の run と同じもの（利用者が書いたものだけ。issue-to-pr は `--issue-number` も同じ）に、`--base-merge <merge commit の完全な SHA>` を足す。`--max-cycles` を計算し直して足さない。利用者が書いていないオプションを足さない。
- `--base-merge` は `--issue-number` と同じく、司令塔がこの手順で渡す内部の文脈である。issue-to-pr の `loop_args` には足さず、`check-options` の対象でもない。
- `start` は、値が完全な SHA で、対象リポジトリにある 2 つの親を持つ commit で、PR の HEAD の祖先（HEAD 自身を含む）であることを GitHub API で確かめる（親の checkout は対象リポジトリの commit を持たないことがあるため、ローカルの git ではなく API で読む）。違えば終了コード 2 で止まる。`reason` を伝えて止まり、別の値を推測しない。
- 検査を通った値は `run.json` の `base_merge`（`commit` と `parents`）に保存し、その run のすべてのサイクルのレビュアーへの依頼文に入れる（merge commit は PR に残るため）。
- `base_merge` のある run の 1 サイクル目は、同じ HEAD のレビューの成果がレビューディレクトリにあっても再利用しない（`review.mode` は `run`）。未照合の agy の成果の検出は `--fresh-review` と同じく行う。レビュアーは PR 全体の差分に加えて、`git rev-list --first-parent --merges <base_merge.commit> --not <base_merge.parents[1]>` が出す merge commit のすべてについて、`git show --remerge-diff <commit>` と 2 つの親（1 つ目が feature 側、2 つ目が base 側）を読み、競合の箇所で両側の変更が残っているか、追随で直した箇所が PR の差分の行だけを base の新しい形に合わせたもので、base 側の変更と PR の差分に無い箇所を変えていないかを確かめる。これがマージの前の関門である。
  - この式が出すのは PR の first-parent の履歴にある merge commit すべてで、最新の `base_merge.commit`、前の run が 1 サイクル目の `cycle-begin` の競合でレビューを経ずに終わった取り込み、前の起動・手動の取り込みを含む。base 以外の branch を取り込んだ merge commit が含まれることもあるが、多めに出た分も読む。件数は 1 節の上限では決まらない（上限は 1 回の起動の中の回数で、取り込みは起動をまたいで branch に積まれる）ので、出力をすべて読む。
- 新しい run の 1 サイクル目の状況コメントの「レビュー状況」に、merge commit・競合したファイル・つなぎで足した・組み合わせた箇所・追随で直した箇所を書く。前の取り込みで始めた run が状況コメントを投稿しないまま（1 サイクル目の `cycle-begin` の競合で）終わったときは、状況コメントにまだ書いていないその取り込みの同じ項目も、ここにまとめて書く。前のサイクルの記録が投稿済みだった場合（2 節の後者の経路）は、競合した base の ref と SHA（5 節の記録）もここに書く。2 節の先行の調査で停止理由を投稿した後に 6 節でやり直した場合は、停止理由に書いた SHA（`STOP_BASE_SHA`）と取り込んだ SHA（やり直した後の `BASE_SHA`）の両方を書き、停止理由の後に base が進んだことを明示する（競合するファイルの一覧は `BASE_SHA` に対するものを書き、停止理由の時点と違えばその違いも書く）。2 節の先行の調査で SHA を取れずに停止理由を投稿した場合は、5 節で取り直した SHA をここに書く。
- CI が必須の登録先では、push の後の CI を新しい run の finalize がこれまでどおり確かめる（`wait_for: ci`）。省略しない。
- issue-to-pr の run では、ループの終端は最後の run の `finish` とする。実行記録の投稿は run 全体で 1 回のまま、`review_cycles` はすべての run の成功した `finish` の `result.cycles` の和である。報告にはすべての run ID と run のディレクトリ、各取り込みの merge commit の SHA を書く（詳細は issue-to-pr の SKILL.md に従う）。
- 同じ起動の中の取り込みが 1 節の上限に達した後に競合で止まったら、取り込まずに止まって利用者に戻す（1 節）。

## 11. 止まるときの報告

手順のどこかで止まるときは、次を報告する。停止理由は `.agents/review-records.md` の書式（`permission|environment|external: <具体的な障害>`）に従う。

- 競合した base の ref と SHA（5 節の記録。記録の前に止まったときは未記録と書く）。6 節の照合で止まったときは、記録した SHA と、`git rev-parse --symbolic-full-name origin/<baseRefName>` の出力（またはエラー）・完全な名前（`refs/remotes/origin/<baseRefName>`）の値・取り込もうとした SHA（`MERGE_HEAD`・`HEAD^2`）のうち読めた値を書く
- 競合のファイル・箇所・両側の変更の要点（食い違いで止まるとき）
- 現在の HEAD と `git status --porcelain`
- merge commit を作った場合はその SHA と未 push かどうか。戻した場合は戻した後の HEAD と `git status --porcelain`
- 残した worktree・ログ（セッションディレクトリ・remerge-diff のログ・検証のログ）の完全パス。単独起動で作った worktree は消さない
- 予算で止まった場合は、見込みと残りの予算
- 上限で止まった場合は、この起動の取り込みの回数と、各取り込みの merge commit の SHA、すべての run ID と run のディレクトリ
- 追随で直した箇所。食い違いで止まったときは、追随で直せなかった失敗と、直すのに要る箇所（base 側の変更か、PR の差分に無い箇所か）

## 12. 禁止

- force push・rebase・admin マージ・新しい PR の作成
- 競合の解消を自動の解消（AI）に任せきりにすること。司令塔が 6 節の分類で解消し、食い違いは止まる
- どちらかの側の変更を捨てて解消すること
- 追随の名目で、base 側が入れた変更と PR の差分に無い箇所を変えること
- 親の main worktree・登録された clone・レビュー用の detached worktree での merge
- `git reset --hard`、push した merge commit を戻すこと・`--amend` で直すこと
- 競合しない PR への base の取り込み、1 節の上限を超える取り込み、オプションの計算し直し・書き足し
