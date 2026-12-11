# base の取り込みの手順（base-conflict）

PR が base と競合して止まったときに、司令塔が base の取り込み・解消・検証・push・新しい run の開始まで進む手順である。手順の本体はこのファイルに置き、呼ぶ側（pr-review-fix-loop の SKILL.md、issue-to-pr の SKILL.md、review-fix-planning の `references/execution.md`）は差分だけを書く。

- 実行するのは司令塔（あなた）である。取り込み・解消・追随（6 節）を修正の runner 担当（`fix.implement`）に任せない。runner の取り込みは `allowed_files` の中の fast-forward commit を前提にし、base 側の変更を含む merge commit は担当ファイルの外の変更になるためである。
- 解消の commit は、新しい run の 1 サイクル目のレビュアーを必ず通ってからマージされる（10 節）。これがマージの前の関門である。
- base は PR の `baseRefName` を使う。`main` を決め打ちしない（統合用の branch に向けた PR でも成り立つ）。
- 競合しない base の進み（`mergeable: true` で `mergeable_state` が `clean`・`behind`・`blocked` など）には取り込みを求めない。今までどおり進む。
- 最終停止は、[共通規則（`.agents/recoverable-failures.md`）](../../../recoverable-failures.md) の判定手順で原因と残る手段を確かめてから決める。本文の「最終停止の条件」の番号は同文書を指す。git・helper の非 0 の終了や `finish --abort` だけで作業全体を終えない。`rejection` があれば `target`・`errors`（全件）・`preserved`・`next_operations` を読み、なければ `reasons`・`reason`・`stage`・`next` や標準エラー・ログから、拒否された対象・原因・保全された成果・次に取れる操作を確かめる。その箇所の手順で続ける。

## 1. 手順に入る条件

停止の原因が競合の場合（下の条件 1）、最初に利用者の明示の禁止を確かめる。「マージ禁止」は PR のマージと PR の branch への base の取り込み（merge commit の作成と push）の両方を、「編集禁止」は PR の branch への commit・push を禁じる。どちらかがあれば、下の `UNKNOWN`・`MERGEABLE` の経路にも進まず、finalize の再実行・新しい run の開始・取り込み・push を行わない（最終停止の条件 4: 利用者の明示の禁止）。読み取りだけの照合は行ってよい。報告には `mergeable` と、読み取りの照合で分かった競合するファイルを書く。

次の (1)・(2) を両方満たし、利用者の明示の禁止が無いときだけ取り込みに進む。停止理由の文言で分岐しない。

1. 停止の原因が競合である:
   - `cycle-begin` が終了コード 4・`stage: base_conflict` を返した、または
   - finalize の結果の `blocked_by` が `base_conflict` である（`mergeable: CONFLICTING` の停止だけがこの項目を持つ）。

   `fixes_pushed`（`ended_by: cycle_limit`）なら、競合していてもこの手順には入らない。サイクルの上限なので、SKILL.md の「終わり方」、issue-to-pr の run では issue-to-pr の SKILL.md 5 章の 8 にも従い、この手順では判断を足さない。報告には `mergeable` を書く。`cycle-begin` の上限の判定と競合の検出の順序は変えない。

   その他の `stopped`（権限・環境の障害、全レビュアーの失敗など）では、PR が競合していてもこの手順で取り込まない。SKILL.md の「止まったとき」と共通規則に従って、その原因を直して続ける。その後の run が競合で止まれば、1 節から入る。

2. 停止の後に読み直した PR が競合している: 次の出力の `mergeable` が `CONFLICTING`、または 5 節の規則に従ったローカルの判定で競合ありと確認した。

```bash
gh pr view <PR> --repo <repo> --json mergeable,mergeStateStatus,baseRefName,headRefName,headRefOid
```

読み取りに失敗したら標準エラーを読み、PR・リポジトリの指定の誤りは直し、一時的な失敗は間をおいて 1 回読み直す。人の認証・権限が実際に必要なら最終停止の条件 2、読み直しても対象や HEAD を確定できなければ最終停止の条件 3 とし、取り込まない。

止まった run のディレクトリ（`start` の出力の `run_dir`）に `merge-target.json`（issue-to-pr から `--merge-into` 付きで始めた run が持つ照合先の記録）があるときは、読み直した `baseRefName` がその `base` と一致する場合だけ、下の取り込みへ進む。違えば、取り込み・push をせず、PR の向き先（base）も書き換えずに止まる（最終停止の条件 3）。9 節の push の直前にも同じ照合を行う。記録が無い run（単独起動など）は照合せず、従来どおり進む。

- **`CONFLICTING`**: 条件 2 を満たす。`baseRefName`・`headRefName`・`headRefOid` を記録して進む。
- **`UNKNOWN`**: `monitoring-long-tasks` で期限を決め、30 秒・1 分・2 分・4 分（計 7.5 分）の間隔で読み直す。期限まで `UNKNOWN` なら、`repository-ownership` で `TARGET_ROOT` を決め、5 節の手順で base を fetch して `BASE_SHA` を記録する。その checkout で `headRefOid` と `BASE_SHA` を 5 節の「ローカルの競合判定」で照合する。競合ありなら `UNKNOWN` が続いたことと判定に使った SHA・結果を記録し、条件 2 を満たすとして進む。競合なしなら下の `MERGEABLE` と同じに扱う。
  - fetch・SHA の読み取りに失敗したら 5 節の原因ごとの照合を行う。判定不能のときのやり直しも 5 節に従う。
  - 5 節の照合でも SHA が取れないか、ローカルで判定できない場合は、競合があると仮定して 5 節の一覧を省く経路には進まない。さらに 5 分待って `gh pr view` をもう 1 回実行し、`CONFLICTING` なら条件 2 を満たすとして進み、`MERGEABLE` なら下の扱いに従う。先に読んだ HEAD や base の ref が変わっていれば、新しい入力を使う。それでも `UNKNOWN` なら、照合し直しても競合の有無を決められず別の手段が残らないので、取り込まずに止まる（最終停止の条件 1）。
- **`MERGEABLE`**: 競合は解消している。取り込みではなく、止まった run を閉じ、同じ起動で新しい run を `start` から始めて通常のレビュー・計画・最終化に戻す。
  1. `blocked_by: base_conflict` の finalize は同じ記録で再実行せず、2 節の手順でサイクルを閉じる。停止理由には finalize が観測した `CONFLICTING` と停止時の SHA が未取得であることを書き、読み直しで得た SHA と競合なしの結果は「作業結果」に分けて書く。
  2. `start` の前に `status --run <run_dir>` の `state`・`next`・`lock_owner` を読む。サイクルを閉じてもロックは解放されない。閉じていない run は `next` の `finish` で閉じ、ロックの解放を確かめる。`cycle-begin` の拒否でサイクルが無い場合は、2 節のとおり拒否の出力の `next`（`finish --abort`）で閉じる。`ended`・`abandoned` なら `finish` を重ねず、`status` でロックが無いことを確かめる。
     - `finish` が終了コード 3（`state`）なら `reason` と `status` を照合し、既に閉じていれば重ねず、まだなら状態に合う `next` を使う。終了コード 7（`resources`）または 3（`interrupted_repair`）でロックを保持したら、SKILL.md の「止まったとき」に従い、停止の事実を確かめて `recover --run <run_dir> --operator-confirmed-stopped "<確かめた事実>"` を実行し、`status` でロックの解放を確かめる。`status`・`recover` の拒否は `reason`・`stage` と照合し、指定の誤りなら直し、既に閉じた run なら `status` で解放だけを確かめる。停止やロックの解放を確かめられなければ、新しい run を始めずに資源とロックを残して止まる（最終停止の条件 3）。他の run のロックは消さない。
  3. `start` のオプションは最初の run と同じ。HEAD が同じなら SKILL.md の規則どおりレビューの成果を再利用できる。未レビューの取り込みがあれば 10 節のとおり `--base-merge` を引き継ぐ。この再開は取り込みの回数に数えない。HEAD が変わっていれば SKILL.md の「最終化の停止」の、新しい commit が push されたときの `start` に従う（issue-to-pr の run は先に 4 節の `PUSHED_SHA` との照合を行う）。
  - この節の `MERGEABLE` と 6 節の「取り込むものが無かったとき」で取り込まずに始め直すのは、合わせて同じ起動で 1 回まで。9 節で他の push のために公開できずに戻した単独起動の取り込みは、下の取り込みの上限に数え、この回数には数えない。上限に達した後に再び `base_conflict` で止まり、読み直しが `MERGEABLE` なら、上の 1・2 で run を閉じてロックの解放を確かめた後、3 の `start` の代わりに、上と同様に 5 節の「ローカルの競合判定」を行う（同じ入力の判定結果が既にあれば使う）。競合ありなら条件 2 を満たすとして進む。競合なしなら、照合後も同じ停止が続き、取り込みも再開もできないので止まる（最終停止の条件 1）。判定できない場合も上のローカル判定のやり直しと GitHub の再照合を行う。`CONFLICTING` なら進み、競合を確かめられず別の手段が残らなければ取り込まずに止まる（最終停止の条件 1）。

`baseRefOid` は base の今の先端ではなく、PR の head を最後に push した時点の base のままのことがあるため（PR #1093・#1147 で観測）、使わない。base の SHA は、上のローカル判定や 2 節・5 節で fetch した `refs/remotes/origin/<baseRefName>` から読む。

取り込みの上限は同じ起動で 3 回である。取り込んでも再び競合する場合や、他の push のために取り込みを公開できない場合に、無人の起動が取り込みと新しい run を繰り返し続けないようにする。issue-to-pr の run では 3 節の予算が先に底をつくこともある。

- この起動で始めた run のディレクトリを控え、各 `run.json` の `base_merge.commit` を重複なしで数える。同じ取り込みを引き継いだ run は重ねて数えない。控えていない run や `run.json` を読めない run は、それぞれ別の取り込みを 1 回ずつ行ったものとして数える。単独起動では、9 節で他の push のために公開できずに戻した取り込みも、司令塔が 1 件につき 1 回と控え、run をまたいで引き継ぎ、この合計に足す。合計が 3 以上なら、同じ起動での取り込みの上限に達したため、次の取り込みは行わずに止まる（最終停止の条件 1、11 節）。
  - 起動は、issue-to-pr の 1 回の run、または利用者が起動した `/pr-review-fix-loop` の 1 回の起動である。利用者が新しく起動したとき（`/pr-review-fix-loop` の再実行、issue-to-pr の再開）は 0 から数える。issue-to-pr の再開でも、予算は前の run からの残りのままである（3 節）。
  - 6 節の「base が進んでいたとき」のやり直し（merge commit を branch に残さず push もしていない）と、6 節の「取り込むものが無かったとき」は数えない。
  - 前の取り込みで始めた run が 1 サイクル目の `cycle-begin` でまた競合して（レビュアーを起動せずに）終わった場合も、上限の中なら取り込む。前の取り込みは、次の run のレビュアーが確かめる（10 節）。

## 2. finalize が止まったサイクルの記録

finalize が `blocked_by: base_conflict` で止まった場合（`no_fix_needed` のサイクルが `stopped` になる）、結果の `comment` の有無で 2 つの経路に分ける。review-fix-planning はサイクルの中で base を取り込まず、`stopped` で終える。1 節の禁止の確認が先である。`status --run <run_dir>` でサイクルが閉じていないことを確かめてから記録する。閉じていれば記録を重ねず、run の状態とロックだけを確かめる。

- **投稿の前に止まった（結果に `comment` が無い）**: このサイクルの判断の記録は PR にまだ無い。review-fix-planning の「作業終了前のPR投稿」の手順（`upsert_pr_comment.py`）で、同じ `round` の `stopped` の記録を投稿してから、`--finalize-result` を付けずに `cycle-end` を呼ぶ。
  - 投稿の前に、次の先行の調査で base の SHA とローカルの競合判定の結果を控える。1 節で同じ組合せの判定を済ませていれば、その SHA と結果を使う。
    1. `repository-ownership` で PR のリポジトリの checkout（`TARGET_ROOT`。issue-to-pr の run ではその `TARGET_ROOT`、単独起動では 4 節と同じ決め方）を決めてから調べる。現在地の checkout で調べない。
    2. `TARGET_ROOT` で 5 節と同じく base を fetch して `BASE_SHA` を記録する。
    3. 現在地の `HEAD` ではなく、1 節で読んだ `headRefOid` と `BASE_SHA` を使い、`TARGET_ROOT` で 5 節の「ローカルの競合判定」に従う。
  - `stop_reason` は finalize が止まったときの観測（`mergeable=CONFLICTING`）に基づいて書く。finalize の停止結果には base の SHA が無い。後から読んだ SHA を、停止時に観測した値としては書かない。
    - 読み直しが `MERGEABLE`、またはローカルで競合なしなら、`external: finalize が base（<baseRefName>、停止の時点の SHA は未取得）との競合（mergeable=CONFLICTING）で止まった` と書く。「作業結果」に、競合なしとした判定の出所（GitHub またはローカル）と、後で読んだ `BASE_SHA`・`headRefOid` を分けて記録する。GitHub の判定に後から取得した SHA を結び付けず、ローカルの判定結果も得ていれば、使った SHA とともに別に書く。`STOP_BASE_SHA` には控えない。
    - 読み直しでも競合が続き、ローカルの判定でその組合せの競合を確かめたなら、`external: finalize が base との競合（mergeable=CONFLICTING、停止時の base の SHA は未取得）で止まった。再照合でも base（<baseRefName> <BASE_SHA の 12 桁>）との競合を確認した` と書く。「作業結果」に判定に使った完全な SHA と競合するファイルを書き、停止理由に書いた再照合時の `BASE_SHA` だけを `STOP_BASE_SHA` として別に控える。
    - 調査に失敗したら、上の判定が得られていても「作業結果」に取れた値と取れなかった理由を記録する。競合を確認できた組合せが無ければ、停止時の SHA は未取得と書く。再照合で base の SHA 自体が取れなければ、停止理由にも `SHA は未取得: <理由>` と書き、古い値で埋めない。接頭辞は `external:` のままにし、調査の失敗を理由に投稿や `cycle-end` を見送らない。
  - 取り込みに進む場合は、先行の調査で記録した `BASE_SHA` と判定の結果を 5 節で使う。SHA や判定結果が取れなかった場合はサイクルを閉じるまで取り直さず、取り込みに進むときに 5 節の手順で取り直す。
  - 投稿できなければ、結果と標準エラーを読み、成否が不明なら共通規則の (f) の読み取りで同じサイクルの記録を照合する。投稿を重ねず、既存の記録があれば使い、投稿できなければ記録を保存して `cycle-end --record-file` に渡す。
- **投稿の後に止まった（結果に `comment` がある）**: `no_fix_needed` の記録は投稿済みである。既存どおり `cycle-end --finalize-result` がサイクルを `stopped` にする。投稿済みのコメントは書き換えない。競合した base とファイルは、新しい run の 1 サイクル目の状況コメントの「レビュー状況」に書く（10 節）。

どちらの経路でも `cycle-end` が拒否されたら、出力と `status --run <run_dir>` の `cycles`・`result`・`next` を照合する。既に閉じたサイクルは閉じ直さず、まだなら拒否の原因（引数や渡した記録など）を直して同じサイクルの `cycle-end` に戻る。記録を保全しても状態や記録の整合を確認できなければ最終停止の条件 3。サイクルを閉じた後は、1 節の `status`・`finish` の手順で run を閉じ、ロックの解放を確かめる。

`cycle-begin` が `base_conflict` で止まった場合は、サイクルを作らず、このサイクルの判断が無いため状況コメントを投稿しない。利用者の明示の禁止の有無にかかわらず、まだ閉じていなければ `next` の `finish --abort` で run を閉じ、ロックの解放を確かめる（既に閉じている場合や `finish` が拒否された場合は 1 節の `status`・`finish` の手順に従う）。禁止があれば 1 節のとおり止まり、無ければ作業全体を終えずに 1 節から続ける。

## 3. 予算の確認（issue-to-pr の run のときだけ）

issue-to-pr の run では、取り込みのたびに、その取り込み（merge）を始める前に、残りの予算を確認する。予算を理由に、push した merge commit をレビューせずに終えない。

- 見込み = 登録が求める検証の所要時間 ＋ 15 分（取り込み・検証）＋ 60 分（1 サイクル分: レビュー 45 分＋計画・修正 15 分）。`required_checks` がある場合は、同じ PR の `local_verify` の実測時間（指定がなければ 0）と必須チェックの経過時間を足す。CI は照合済み HEAD のチェック名と run/job URL を確かめ、最初の開始から最後の完了までを測る。並行ジョブの時間を重ねて足さない。時刻がない、または進行中なら未計測として下の「所要時間をどの記録からも読めなければ」に従う。ローカル時間にはその入口を実行したログを使う。`required_checks` がない場合の所要時間は、PR の前の正式検証の記録、ループのサイクルの正式検証の記録（`--checks-file` に渡した記録）、親の `tmp/agents/` に残る検証ログと所要時間の記録の順に読む。同じリポジトリ・PR 番号、同じ検証の入口（プロファイルを含む）で、検証した HEAD または run の識別子を記録したものだけを使う。記録内の PR 番号と HEAD の SHA（issue-to-pr の 5 章の「検証した HEAD」またはループの検証記録の HEAD。run の識別子なら対応する記録）を照合し、確かめられない記録や別の PR の記録は使わない。
- 残りの予算は `.agents/execution-budget.md` の数え方（`issue_budget.py show --ledger <ledger>`）で求める。予算は issue-to-pr の run の予算で、取り込みのたびに延長・リセットしない。
- 残りが見込みに満たなければ、実際の総予算の残りで取り込み後の検証と 1 サイクルのレビューを終えられないため、取り込まず・push せずに止まる（最終停止の条件 1）。merge commit は作らない。見込みと残りの予算を報告し、利用者が予算の延長を明示したら、その値で確認し直す。
- 所要時間をどの記録からも読めなければ、それだけで予算不足とはしない。残りが 75 分以上か確かめ、足りなければ上と同じ理由で取り込まずに止まる（最終停止の条件 1）。足りれば 4 節の照合を通した feature worktree で 6 節の取り込みを行い、push はせず、8 節の 3 で指定されたローカル工程だけを実測する。ローカル工程なしなら 0 と記録し、CI の経過時間は push 後に確認する。計測のためだけに検証を追加せず、検証の時間に上限を設けたり途中で止めたりしない（`monitoring-long-tasks`）。
  - 8 節のローカル工程を確認した時点と 9 節の push の直前に、残りが 1 サイクル分（60 分）以上あるかを確かめる。検証が長引いた場合も、足りなければ push せずに 7 節で戻して止まる（最終停止の条件 1: レビューを終える予算が足りない）。
  - 記録と報告では、見込みを記録から読めず取り込み後の検証で測ったことと、実際に残りの予算が足りなかったことを分ける。実行したローカル工程の所要時間・終了コード・ログの完全パスを記録する。ローカル工程がない場合は、その旨と照合した HEAD を記録する。
- push の後は 9 節の照合を経て新しい run を始める（push した merge commit をレビューに通すため）。取り込み・検証が見込みを超えて予算を超えたときも、push 済みなら予算だけを理由にレビューを取りやめず、予算の超過を最終報告に書く。

単独起動の `/pr-review-fix-loop` に予算の確認は無い。

## 4. 作業する worktree

親の main worktree・登録された clone・レビュー用の detached worktree では merge しない。

- **issue-to-pr の run**: その run の feature worktree を使う。取り込みの前に、`implement_task.py isolate --repository <feature worktree> --adopted <PR の HEAD（headRefOid）> --branch <headRefName> --git-root <対象の checkout（TARGET_ROOT）>` で採用した SHA と照合し、出力の `worktree` を作業する worktree にする（ずれが無ければ今の worktree のまま。外部の変更は隔離して残す）。`--adopted` に渡す前に `gh pr view` の `headRefOid` と `PUSHED_SHA` を照合する。一致しなければ、外部の commit が入った HEAD を採用せず、issue-to-pr の SKILL.md の「採用した SHA との照合と隔離」のとおり止まる（最終停止の条件 3）。単独起動では `PUSHED_SHA` との照合を行わない。helper は issue-to-pr の `.agents/skills/issue-to-pr/scripts/implement_task.py`（親の main worktree）を使う。
  - 終了コード 2（入力の誤り）は出力を読み、`--adopted`・`--branch`（`headRefName`）・`--git-root`（`TARGET_ROOT`）を照合して直し、隔離が行われていないことを確かめて 1 回だけ `isolate` をやり直す（共通規則の (a)）。正しい入力でも拒否され、隔離に使える正規の経路が無ければ最終停止の条件 5。
  - 終了コード 1（隔離の失敗）は出力の `stage`・`reason`・作った ref と worktree を記録し、外部の変更を分けて保全できないため止まる（最終停止の条件 3）。
- **単独起動**: 先に `repository-ownership` で PR のリポジトリの checkout（`TARGET_ROOT`。ワークスペースなら親の main worktree、プロジェクトなら `project_clone <name>` の登録された clone）を決める。下の探索・fetch・worktree の作成は、すべて `git -C "$TARGET_ROOT"` で行う。
  1. `git worktree list --porcelain` から、branch が PR の head branch（`headRefName`）で、HEAD が PR の HEAD（`headRefOid`）と一致する linked worktree を探す。
  2. 見つかり、`git status --porcelain` が空なら、それを使う。
  3. branch と HEAD が一致しても `git status --porcelain` が空でなければ、その worktree には触れずに残し、完全パスを報告する。他の作業の未 commit の変更を巻き込まないよう、次の手順で新しい worktree を作る。
  4. 使える worktree が無ければ、`git fetch origin <headRefName>` の後、`git rev-parse --verify refs/remotes/origin/<headRefName>` が `headRefOid` と一致することを確かめる。違えば PR を読み直して 1 節からやり直す。一致すれば、親の `.claude/worktrees/` の下の存在しないパスに `git worktree add --detach <path> <headRefOid>` で新しい worktree を作る。ローカル branch を作らないので、既存の同名の branch と衝突しない。

作業する worktree が決まったら、その root に移って以降の工程を行う。取り込みの前に、その root で次を確かめる。

```bash
assert_working_root <name>   # repository-ownership の関数。name か owner/repo
git rev-parse --show-toplevel
git remote get-url origin
git branch --show-current    # detached なら空
git rev-parse HEAD           # headRefOid と一致する
git status --porcelain       # 空
```

照合に通らなければ、確認ごとに原因を分ける。

- root・現在地が違うなら、選んだ worktree の root に移って同じ確認をやり直す。
- `assert_working_root` が登録に無い origin または別の登録先を示したら、その checkout は対象外である。`git remote get-url origin` と登録を照合し、正しい worktree を選び直す。選べるものが無ければ取り込まずに止まる（最終停止の条件 4: 登録された対象の範囲内で作業できない）。
- `HEAD` が `headRefOid` と違うなら、`gh pr view` で PR を読み直す。issue-to-pr の run は `PUSHED_SHA` と照合し、一致した場合だけ再度 `isolate` で作業場所を照合する。単独起動では新しい HEAD で 1 節からやり直す。
- `git status --porcelain` が空でなければ、その worktree には触れずに残し、上の手順どおり新しい worktree を用意して確認し直す（issue-to-pr の run は `isolate` で隔離する）。

単独起動で作った worktree は、ループの終わり（マージ・停止）の後も消さず、完全パスを報告する（片付けは repo-cleanup-after-merge が行う）。

## 5. 競合するファイルと base の記録

取り込み前の PR の HEAD（1 節の `headRefOid`）を記録する。7 節の戻し方の照合に使う。`git fetch origin <baseRefName>` に成功したら、`git rev-parse --verify refs/remotes/origin/<baseRefName>` で完全な `BASE_SHA` を記録する。

**ローカルの競合判定**（1・2・6 節でも共通）:

1. 判定する checkout で、両方の完全な SHA を `git cat-file -e <headRefOid>^{commit}` と `git cat-file -e "$BASE_SHA^{commit}"` で照合する。commit が無ければ head は `git fetch origin <headRefName>`、base は `git fetch origin <baseRefName>` で取得する。取得した側の `refs/remotes/origin/<headRefName>` または `refs/remotes/origin/<baseRefName>` を `git rev-parse --verify` で読み、それぞれ記録した SHA と一致することを確かめ、もう一度 commit を照合する。取得できない、SHA が一致しない、または commit を参照できない場合は判定不能とし、古い値を使ったり別の SHA に差し替えたりしない。6 節で先端を判定するときは、ここでいう `BASE_SHA` に `CURRENT_BASE_SHA` を使う。
2. 両方を照合できたら `git merge-tree --write-tree --name-only <headRefOid> "$BASE_SHA"` を実行し、終了コード・標準出力・標準エラーを分けて読む。作業ツリーは変えない。
   - **競合なし**: 終了コード 0。
   - **競合あり**: 終了コード 1 で、標準出力の 1 行目が tree の完全な OID（リポジトリのハッシュ形式に合う桁数の 16 進数で、`git cat-file -t <OID>` が `tree` を返す）である。判定に使った SHA、ファイル一覧（1 行目の後、診断を区切る空行まで）、診断（Informational messages）の `CONFLICT` の行とそこに出るパスを記録する。ディレクトリの移動に伴う競合など、ファイル一覧が空でも競合ありとする。
   - **判定不能**: 上のどちらでもない。終了コード 1 でも標準出力が空か、1 行目が tree の完全な OID でなければ競合ありとみなさない。判定不能なら出力を読み、入力の写し違いなど直せる原因を直し、同じ入力の組合せを照合して 1 回やり直す。

取り込み前の照合では、2 節の先行の調査で取れた `BASE_SHA` と判定結果を、4 節で照合した HEAD と同じ組合せに限り再利用する。取れなかった SHA・判定結果はこの節の手順で取り直す。6 節からやり直すときは再利用せず fetch から行う。10 節の状況コメントと 11 節の報告にはこの節の記録を使い、2 節で控えた `STOP_BASE_SHA` があれば取り込みの `BASE_SHA` とは区別する。

- 競合なしなら、その組合せの SHA と結果を記録し、6 節の merge に進まず 1 節の `MERGEABLE` と同じ手順・再開の上限に従う。先の競合判定だけを理由に取り込まない。
- commit が取れないか SHA が一致しないため判定できない場合は、`gh pr view` で対象を照合し直す。HEAD や base の ref が変わっていたら 1 節からやり直す（issue-to-pr の HEAD は先に 4 節の `PUSHED_SHA` と照合する）。人の認証・権限が必要なら最終停止の条件 2。再照合しても取り込みの対象を確定できなければ 6 節へ進まず止まる（最終停止の条件 3）。
- 両方の commit を照合できたが、tree の完全な OID が無いなど上の規則で判定不能の場合は、1 節で競合を確認済みの場合に限り、理由を記録して 6 節の merge の直後に未解消のファイルと競合の診断を控える。`UNKNOWN` のままでローカルでも競合を確認できていない場合は、1 節の再照合に戻る。
- base の SHA を取れないときは fetch・`rev-parse` の標準エラーを読み、失敗した fetch の前の値は使わない。ネットワーク・5xx・タイムアウトなど一時的な失敗なら間をおいて fetch から 1 回やり直す。`origin` に `baseRefName` の branch が無ければ `gh pr view` で PR を読み直し、変わっていれば新しい base で 1 節からやり直す。認証・権限の拒否で人の操作が必要なら最終停止の条件 2。それ以外で、base が変わっていないのに branch が無い、または再照合しても SHA を確定できない場合は、どの工程で SHA を読んでいたかで分ける。1 節のローカル判定中なら、取り込みには進まず、1 節の 5 分後の `gh pr view` による再照合に進む。取り込む対象の照合中なら、対象を確定できないため取り込まずに止まる（最終停止の条件 3）。
- `refs/remotes/origin/<baseRefName>` と完全な名前で読むのは、`origin/<baseRefName>` と同じ名前のローカルの branch・tag があると短い名前がそちらに解決されるためである（`repository-ownership` の `scan_before_push` と同じ扱い）。

## 6. 取り込みと解消

merge の直前に `git rev-parse --verify refs/remotes/origin/<baseRefName>` を読み、記録した `BASE_SHA` と比べる。値が違えば、5 節（または 2 節の先行の調査）の後にほかの fetch で先端が変わったため、下の「base が進んでいたとき」に従う（remote-tracking ref は同じリポジトリのすべての worktree で共有される）。読めなければ 5 節の base の SHA が取れないときの手順に戻る。

merge には記録した完全な `BASE_SHA` を渡し、短い名前 `origin/<baseRefName>` は使わない。同名のローカルの branch・tag などがあっても消したり変更したりせず、報告に書く。merge commit のメッセージの 1 行目は `Merge <baseRefName> (<BASE_SHA の 12 桁>) into <headRefName>` とする。

```bash
git merge --no-ff -m "<メッセージ>" "$BASE_SHA"
```

merge の直後に、取り込むものの有無と取り込んだ base を照合する。

- **取り込むものが無かったとき**: `git merge` が成功して「Already up to date」と出力し、`MERGE_HEAD` が無く、HEAD が 5 節で記録した取り込み前の PR の HEAD のままなら、`BASE_SHA` は既に PR の HEAD に含まれている。競合は残っていないため、戻すものも push するものも無い。記録した `BASE_SHA` と、取り込むものが無かったことを書く。1 節の `MERGEABLE` の 1・2 と同じく、前の run を閉じてロックの解放を確かめる。取り込まずに始め直す回数が残っていれば、同じ手順の 3 の `start` から始める（取り込みの回数には数えない）。既に始め直していれば、`BASE_SHA` が PR の HEAD に含まれると照合できても同じ競合停止が続いているため、新しい run を始めずに止まる（最終停止の条件 1）。
- **取り込むものがあったとき**: 解消を始める前に、競合で止まったときは `git rev-parse MERGE_HEAD`、競合無く完了したときは `git rev-parse HEAD^2` を `BASE_SHA` と比べる。違えば解消を始めず、7 節で戻して 5 節からやり直す（戻せることを確かめてから）。続けて違えば取り込んだ commit を確定できないため、push せずに止まる（最終停止の条件 3）。競合で止まったなら、解消前に `git diff --name-only --diff-filter=U` の結果と、merge の出力にある `CONFLICT` の診断の行・パスを別々に控える。競合なく完了したなら、取り込んだ SHA と競合なしの結果を記録し、検証や push には進まず、未 push の merge commit を 7 節で戻して 1 節の `MERGEABLE` と同じ手順・再開の上限に従う。
- **競合以外で merge に失敗したとき**: 標準エラー・`MERGE_HEAD`・HEAD・`git status --porcelain` を読み、続けられる merge があるかを確かめる。入力や作業場所の誤りなら、途中の merge があれば 7 節で戻して 4・5 節で照合をやり直す。状態や所有を確定できないか、安全に戻せなければ worktree を残して止まる（最終停止の条件 3）。状態を照合できても、原因を直してやり直した結果が同じで他の手段が残らないなら最終停止の条件 1。

5 節で控えたファイルと merge 直後の未解消のファイルに加え、一覧の有無にかかわらず、記録した `CONFLICT` の診断に出るパスも競合の箇所として扱う。競合の箇所ごとに次の分類で解消し、どちらかの側の変更を黙って捨てない。merge が `MERGE_HEAD` を残して止まり、未解消のファイルが無い場合も、診断に出た箇所の分類と解消を済ませてから merge commit を作る。

| 分類 | 条件 | 扱い |
| --- | --- | --- |
| 機械的 | 両側の変更を、どちらの文・コードも書き換えずにそのまま残せる（並べる順序だけを決める。例: 同じ表に別々の行を足した、同じ節に別々の項目を足した） | 両方を残して解消する |
| つなぎ | 両側の変更の意味をどちらも変えずに残すため、どちらの側にも無い文・コードを少し足す必要がある（例: 両側が同じ文の別々の箇所を書き換え、1 文にまとめ直す）。片側が改名・移動したもの自体の中身をもう片側が変えたが、改名・移動の前後の対応が両側の差分から明らか（git が改名として検出した、移動先に同じ内容がある、同じ行の別々の箇所を変えた など）で、改名・移動を保ったまま、もう片側の変更をその先に組み合わせられる場合も含む（例: 同じ 1 行の関数定義で、片側が関数名だけを、もう片側が戻り値だけを変えた。新しい名前ともう片側の戻り値を両方残す） | 行ってよい。足した・組み合わせた箇所をすべて merge commit のメッセージと新しい run の 1 サイクル目の状況コメントに列挙する |
| 追随 | base 側が削除・改名・移動・引数や形の変更をしたもの（関数・CLI のオプション・設定のキー・ファイルのパス・文書の参照先など）を、PR 側が足した・変えた行が古い形のまま使っていて（呼ぶ・参照する・オプションを渡す）、その PR 側の行を base の新しい形に合わせれば、base 側の変更と PR の目的（PR 本文・Issue が述べる変更）をどちらも保てる。git の競合が出ない自動の merge でも起きる（解消の後の静的検査・正式検証の失敗で見つかる） | 行ってよい。直すのは PR の差分の行（`git diff "$BASE_SHA"...<取り込み前の PR の HEAD>` が足した・変えた行。PR が足したファイルを含む）だけで、PR が足した行を消す・書き換えることを含む。base 側が入れた変更と、PR の差分に無い箇所は変えない。直した箇所は merge commit に含め、すべて merge commit のメッセージと新しい run の 1 サイクル目の状況コメントに列挙する（下の「追随の修正」） |
| 食い違い | 次のどれかに当たる: 両側が同じ規則・条件・値を別々の意味に変えた。片側が消したもの自体の中身を、もう片側が変えた。片側が改名・移動したもの自体の中身をもう片側が変え、改名・移動の前後の対応が差分から決まらない。PR 側の行を base の新しい形に合わせると PR の目的を保てない（PR の目的が、base 側が消したものに依っている など）。どちらかの側の変更を捨てないと解消できない。正式検証を通すのに、base 側の変更か PR の差分に無い箇所の修正が要る（例: PR が関数の引数を変え、base 側が古い引数で呼ぶ箇所を足した） | 下の手順で戻して止まる（最終停止の条件 4） |

食い違いが 1 箇所でもあれば push せず、merge commit を作る前なら `git merge --abort`、作った後なら 7 節で戻す。機械的・つなぎ・追随の範囲では両側の変更を保てず、片側の変更の破棄か base 側または PR の差分に無い箇所の変更が必要なため止まる（最終停止の条件 4）。12 節の禁止と 10 節のレビューの関門はこの範囲を前提にする。どちらの意味を採るかが利用者に留保された判断なら最終停止の条件 2 も書く。競合のファイル・箇所・両側の変更の要点を報告する（11 節）。

すべて機械的・つなぎ・追随で解消できたら、解消したファイルを stage して merge commit を作る。メッセージに、つなぎで足した・組み合わせた箇所と、追随で直した箇所を分けて列挙する。取り込む変更があれば、競合無く完了した場合も `--no-ff` で merge commit が作られる。取り込むものが無い（Already up to date）ときは作られない（上の分岐）。

**追随の修正**:

- 追随が要る箇所は、競合の箇所を解消した後（merge commit の前）に見つかることも、merge commit を作った後の静的検査・正式検証（8 節の 3）の失敗で見つかることもある。正式検証の前に、両側が変えた Python のファイルの静的検査（ワークスペースでは AGENTS.md の「環境側の検証」の設定ファイルを指定した ruff・pyright）と関連テストを実行して、先に見つけてよい。
- merge commit を作る前に見つかったら、その修正を同じ merge commit に含める。
- merge commit を作った後に見つかったら、7 節の照合で merge commit が未 push で、かつ `git ls-remote origin refs/heads/<headRefName>` が取り込み前の PR の HEAD のままの場合だけ直す。直した PR 側のファイルだけを stage し、`git commit --amend` で merge commit を直す（メッセージに追随で直した箇所を足す。親は変わらない）。先端が違えば直さず、9 節の remote の先端が変わっていたときの照合に従う。読めない場合も 9 節のとおり。push した merge commit は直さない（12 節）。
- 直した後は、8 節の 1・2 を直した後の merge commit に対してやり直し、正式検証（8 節の 3）は最後の HEAD（直した後の merge commit）で行う。
- 1 回の取り込みで、解消・追随を直して正式検証をやり直すのは 4 回まで。前のやり直しより失敗する検査が減ったか、失敗が別の原因に変わったなら続ける。同じ検査が同じ理由で 2 回続けて失敗したら、残りの回数があっても無進捗として打ち切る。打ち切りまたは 4 回の上限で失敗が残れば、7 節で戻して止まる（最終停止の条件 1）。8 節の 3 の一時的な失敗の再実行はこの回数に数えない。
- 直した箇所は `git show --remerge-diff <merge commit>` に現れる。新しい run のレビュアーが remerge-diff を読んで確かめる（10 節）。

**base が進んでいたとき**: 先端が進んだ場合も、force push などで巻き戻った場合も、完全な ref の値が `BASE_SHA` と違えば、1 回の取り込みにつき 2 回まで 5 節（fetch・記録・ローカルの競合判定）からやり直す。2 節の先行の調査の記録は再利用せず、必ず fetch し、`BASE_SHA` と判定結果を取り直す。2 節で `STOP_BASE_SHA` を控えていれば保持する。2 回やり直しても直前に読んだ先端が `BASE_SHA` と違う場合は、その先端の完全な SHA を `CURRENT_BASE_SHA` として控え、`git merge-base --is-ancestor "$BASE_SHA" "$CURRENT_BASE_SHA"` で照合する。共有 ref を引き直さず、照合とローカルの競合判定には同じ先端の SHA を使う。

- 終了コード 0（先端に `BASE_SHA` が含まれる）なら、記録した `BASE_SHA` を SHA で取り込んで続ける。取り込んだ SHA と照合した先端を記録する。その後の先端との競合は新しい run の `cycle-begin` で確かめ、競合していれば 1 節の上限の中で再び取り込む。
- 終了コード 1（巻き戻し・履歴の書き換えで先端に `BASE_SHA` が含まれない）なら、記録した `BASE_SHA` は取り込まない。取り込み前の PR の HEAD と `CURRENT_BASE_SHA` を使い、5 節の「ローカルの競合判定」に従う。競合なしなら、判定に使った 2 つの SHA と結果を記録して 1 節の `MERGEABLE` と同じ手順・再開の上限に従う。競合ありなら、判定に使った 2 つの SHA と競合するファイルを記録する。取り直しの上限に達した後に他の操作による履歴の書き換えを検出し、取り込む base を確定できないため、取り込まずに止まる（最終停止の条件 3）。5 節の照合でも判定できなければ、先行の一覧を省いて merge する経路には進まず、最新の組合せで競合を確かめられないため取り込まずに止まる（最終停止の条件 3）。
- 祖先の照合が 0・1 以外なら、標準エラーを読み、入力や commit の有無を照合して 1 回やり直す。それでも祖先関係を確かめられなければ、記録した SHA を取り込んでよいか確定できないため止まる（最終停止の条件 3）。

- このやり直しは、merge commit を branch に残さず push もしていないため、1 節の取り込みの回数に数えない。
- 停止理由をまだ投稿していない（2 節の「投稿の後に止まった」経路と、`cycle-begin` の停止の経路）場合は、やり直した記録をそのまま使う。
- 投稿済みの停止理由は書き換えない。`STOP_BASE_SHA` があり、取り込んだ `BASE_SHA` と異なる場合は、10 節の状況コメントに両方を書き、停止理由に記録した再照合の後に base の先端が変わったことを明示する。競合するファイルの一覧は、実際に取り込んだ `BASE_SHA` に対するもの（やり直した 5 節の判定の一覧、または merge の直後に控えた未解消のファイルの一覧）を書き、停止の記録に書いた一覧と違えばその違いも書く。

## 7. 戻し方

時点で分ける。`git reset --hard` は使わない。

- **merge commit の前（`MERGE_HEAD` がある）**: `git merge --abort` で戻す。失敗したら標準エラー・HEAD・`git status --porcelain` を読み、安全に戻せる状態かを確認する。戻せなければ、他の変更を失わないよう worktree をそのまま残して止まる（最終停止の条件 3）。
- **merge commit を作った後（正式検証の失敗など。6 節の追随で `--amend` した merge commit も同じ）**: `HEAD^1` が 5 節で記録した取り込み前の PR の HEAD と一致し、merge commit が未 push であることを確かめてから、`git reset --keep <取り込み前の PR の HEAD>` で戻す。戻した後の HEAD と `git status --porcelain` を報告に書く。
  - `git ls-remote origin refs/heads/<headRefName>` の先端が取り込み前の HEAD のままなら未 push と判断する。先端が変わっていれば、`git fetch origin <headRefName>` でその先端を取得し、`git merge-base --is-ancestor <merge commit> <先端>` が終了コード 1（含まない）なら未 push と判断する。取得した SHA が照合した先端と一致することを確かめる。終了コード 0（含む）なら公開済みであり、戻さない。終了コード 1 と照合エラーを混同しない。既に公開済みと分かっている merge commit は、先端が後から変わっても戻さない。
  - 読み取りの一時的な失敗は間をおいて 1 回読み直す。`HEAD^1` の一致や未 push を確かめられない、または `--keep` が未 commit の変更を保護するため拒否した場合は、安全に戻せないので止まる（最終停止の条件 3）。無理に戻さず、merge commit の SHA と公開済み・未 push・不明のどれか、標準エラー、残した worktree を報告する。
- **push の後に食い違いに気付いた**: 戻さない（force push をしない）。新しい run のレビューの指摘として扱う。

## 8. push の前の確認

push の前に、すべてを確かめる。

1. **競合の印の残りが無いこと**: merge commit の前に、`git diff --name-only --diff-filter=U` が空であること（未解消のファイルが無い）を確かめる。5・6 節で控えたファイル一覧と `CONFLICT` の診断に出たパスのうち、検査対象にファイルとして存在するものに対して `git grep -n -E '^(<{7,}|>{7,}|\|{7,})( |$)' -- <対象ファイル>` が何も出さないことを確かめる。ファイルが 1 つも無ければ印の検査は行わないが、一覧が空でも 6 節の分類と解消は省かない。この検査は、diff3・zdiff3 の共通祖先の印 `|||||||` と、gitattributes の `conflict-marker-size` で長さが 7 でない印も対象にする。`=======` は reStructuredText の見出しにも使うので、印の検査に使わない。commit の後も、同じ `git grep` を merge commit 内の対象ファイルに対して行う（`git grep -n -E '^(<{7,}|>{7,}|\|{7,})( |$)' HEAD -- <対象ファイル>`）。6 節の追随で merge commit を直したときは、直した後の merge commit に対して行う。未解消のファイルや印が残っていれば、6 節の分類で解消し直し、この項目からやり直す。merge commit の後なら 6 節の「追随の修正」と同じ未 push の照合を行ってから `git commit --amend` する。
2. **解消の内容の記録**: `git show --remerge-diff <merge commit>` の出力を親の `tmp/agents/` に保存する（6 節の追随で merge commit を直したときは、直した後の merge commit の出力を保存する）。セッションディレクトリは `agent_tmp.py mkdir` で作り、その中にログを置く。完全パスは最終報告まで残す。

```bash
SESSION="$(uv run --no-project python "$TOOL_ROOT/.agents/scripts/agent_tmp.py" mkdir base-conflict-pr<PR>)"
git show --remerge-diff <merge commit> > "$SESSION/remerge-diff.log"
```

3. **取り込み後のローカル検証**: clean な merge commit の完全な SHA を `VERIFIED_SHA` に控える。AGENTS.md「PR の検証」に従い、`required_checks` がなければ登録の `verify`、あれば指定された `local_verify` だけを実行する。実行した HEAD・argv・終了コード 0・所要時間・親の `tmp/agents/` のログを記録する。必須チェックのみならこの段階のローカル工程はなく、照合済みの `VERIFIED_SHA` を 9 節の push に使う。3 節の所要時間を記録から読めなかった場合は、検証終了時に残りの予算を確認する。60 分未満なら、レビューを終える予算が足りないため、3 節のとおり push せず 7 節で戻して止まる（最終停止の条件 1）。
   - 失敗したらログの該当箇所を読み、共通規則の (e) に従って原因を切り分ける。
     1. ネットワーク・外部サービス・資源不足・検証プロセスの期限切れなど、変更と関係のない一時的な原因なら、同じ入力で正式検証を 1 回やり直す。6 節の解消・追随のやり直しには数えない。失敗が残れば、再実行を重ねずログを読み直して原因を切り分ける。同じ一時的な失敗が続き、別の是正も残らなければ、7 節で戻して止まる（最終停止の条件 1）。
     2. 司令塔が組み合わせた箇所が壊れていれば解消し直す。6 節の「追随の修正」と同じ未 push の照合を行い、`git commit --amend` してこの節の 1・2 からやり直し、修正後の HEAD で正式検証を行う。6 節のやり直しに数える。
     3. 追随が必要なら 6 節の「追随の修正」に従い、PR の差分の行だけを直して検証し直す。6 節のやり直しに数える。
     4. いずれでもなければ `mktemp -d` の一時ディレクトリに `git worktree add --detach <一時ディレクトリ内のパス> "$BASE_SHA"` で比較用 worktree を作る。同じ検証の入口・プロファイルを実行してログを比べ、用が済んだら `git worktree remove <一時 worktree>` で外す。同じ検査が同じ理由で失敗したら、base 自身の失敗（V2）である。
        - 共通規則の「どの分類でも止まるもの」の V2 に従い、先に失敗箇所を他者の open の PR・claim が扱っていないか照合し、次に直し方の選択が利用者に留保されていないか確かめる。当たれば 7 節で戻して止まる（他者の作業に手を入れずに直せないなら最終停止の条件 3、利用者の判断が必要なら 2）。
        - どちらでもなくても、この手順では直さない。base 側または PR の差分に無い箇所の変更が要り、12 節の禁止と 10 節のレビューの関門が定める範囲の外である（最終停止の条件 4）。同じ PR で直せる V2 でも、直すのは修正の担当（`fix.implement`）であって、司令塔が代わりに直すことはしない。`run_roles.py` で修正を依頼できるのは review-fix-planning のサイクルの中だけで、今の版には run と run の間から依頼する経路が無い。検証が通らない merge commit は push して次の run に渡すこともできない（最終停止の条件 5）。この場合は、足すべき修正依頼の経路と再検証を持ち越しに書く。
        - 5 節と同じく `git fetch origin <baseRefName>` の後に `refs/remotes/origin/<baseRefName>` を読み直す。fetch・SHA の読み取りに失敗したら 5 節の原因ごとの照合を行い、base が変わって 1 節に戻る場合も、5 節の最終停止の条件 2・3 に当たる場合も、先に 7 節で戻す。先端を読み直せて `BASE_SHA` から進んでいて 6 節の「base が進んでいたとき」の回数が残っていれば、7 節で戻して 5 節からやり直す。base のやり直しには数えるが、取り込みの回数には数えない。先端が進んでいないか、やり直しを使い切ったなら、base の修正を待つほかに正規の手段が無いため、7 節で戻して止まる（上記の最終停止の条件 4・5）。
     5. base だけでは失敗せず、解消・追随の範囲で直せない（base 側の変更か PR の差分に無い箇所の修正が要る）なら、6 節の食い違いとして 7 節で戻して止まる（最終停止の条件 4）。
   - 検証は省かず、入口やプロファイルを軽いものに変えない。
4. **公開前の秘密検査（秘密検査を要する登録先だけ）**: commit 後・push 前に `repository-ownership` の `scan_before_push <name> origin <baseRefName>` を実行する。マージ commit で入った内容も検査する。検査範囲は、PR の base（`origin/<baseRefName>`）から HEAD までである。`main` 以外の base に向けた PR も、その base を渡して検査する。検査した commit SHA をそのまま push に使う。base 設定が無い登録先は、その規則の検査手順（`scan_commit_range` を使う）に従う。検査を緩めない。
   - 検出したら場所で分ける。秘密の中身は報告・ログ・コメントに写さず、ファイル・行・規則の ID だけを控える。司令塔が解消・つなぎ・追随で足した行なら、6 節の「追随の修正」と同じ未 push の照合を行い、その行を直して `git commit --amend` する。この節の 1〜3 からやり直し、秘密検査を再実行する。それ以外（PR の既存の commit や base 側の内容）なら、公開済みかどうかにかかわらず漏えいの疑いがあるため、push せずに 7 節で戻して止まる（最終停止の条件 3）。
   - 検査を実行できなければ `scan_before_push` の出力を読み、`GIT_TRACE` などの診断の出力、設定の警告、`.gitleaksignore` の存在など、`repository-ownership` が案内する原因を直し、検査を緩めずに 1 回やり直す。原因を直せないか、やり直しても検査できなければ、秘密が無いことを確かめられないため push せずに止まる（最終停止の条件 3）。

## 9. push

3 節の所要時間を記録から読めなかった場合は、push の直前にも残りが 60 分以上あることを確かめる。足りなければ 3 節のとおり push せず、7 節で戻して止まる（最終停止の条件 1: レビューを終える予算が足りない）。

run のディレクトリに `merge-target.json` があるときは、push の直前に `gh pr view <PR> --repo <repo> --json baseRefName` で `baseRefName` を読み直し、その `base` と一致することを確かめる。違えば push せず、7 節で戻して止まる（最終停止の条件 3）。PR の向き先は書き換えない。記録が無い run は照合しない。

8 節で確定した merge commit の `VERIFIED_SHA`、その worktree の `WORKTREE`、PR の `headRefName` を記録した `HEAD_BRANCH` を使う。秘密検査を行った場合は、検査が返した `SCANNED_SHA` と `VERIFIED_SHA` の一致を確認してから実行する。

```bash
uv run --project "$TOOL_ROOT/tools/devenv" --locked python "$TOOL_ROOT/.agents/scripts/push_verified_sha.py" \
  --checkout "$WORKTREE" --sha "$VERIFIED_SHA" --branch "$HEAD_BRANCH"
```

- fast-forward だけである。force push はしない。
- push が拒否されたとき（fast-forward でない場合など）や成否が不明なときは、共通規則の (f) に従い、書き込みを重ねる前に `git ls-remote origin refs/heads/<headRefName>` で先端を読む。先端が別の SHA なら `git fetch origin <headRefName>` で取得し、`refs/remotes/origin/<headRefName>` が読んだ先端と一致することを確かめてから、`git merge-base --is-ancestor <merge commit> refs/remotes/origin/<headRefName>` で照合する。終了コード 0 は含む、1 は含まない。それ以外は照合できていない。6 節の `--amend` 前に先端の変化を見つけた場合もこの照合に従う。その照合で取り込み前の HEAD のままだと確認できたら 6 節の修正に戻る（まだ push の検査が済んでいないため、ここで push しない）。訂正して push をやり直す場合も、3 節・8 節の確認を通した同じ merge commit を使う。再度拒否されたら表で照合し直し、同じ訂正は繰り返さない。

| 先端 | 次の操作 |
| --- | --- |
| push しようとした SHA | push 済みとして記録し、push を重ねずに読み戻しへ進む。 |
| 取り込み前の PR の HEAD のまま | remote は変わっていない。拒否の標準エラーを読み、渡した ref・SHA の誤りなら、検証済みの SHA と正しい ref に直して非 force の push を 1 回だけやり直す。権限・branch protection・pre-receive hook で拒否されたら、出力を記録し、迂回や再 push はせずに 7 節で戻す。人の権限・承認が必要なら最終停止の条件 2、hook などの拒否の原因が確認できず安全な公開経路が無ければ最終停止の条件 3。訂正後も同じ拒否が続き、別の手段が残らなければ 7 節で戻して止まる（最終停止の条件 1）。 |
| ほかの SHA で、merge commit を含む | push の後に他の push が重なった。merge commit は公開済み・未レビューなので、戻さず、push し直さない。issue-to-pr の run では merge commit の SHA を `PUSHED_SHA` として記録し、`gh pr view` の `headRefOid` と照合する。一致しなければ外部の HEAD を採用せず、issue-to-pr の SKILL.md のとおり止まる（最終停止の条件 3）。単独起動では、公開済みの merge commit を `--base-merge` に渡して 10 節の `start` から始める（取り込み 1 回）。 |
| ほかの SHA で、merge commit を含まない | merge commit は push せず、7 節の未 push の照合を経て戻す。issue-to-pr の run では `gh pr view` の `headRefOid` が `PUSHED_SHA` と違えば、外部の HEAD を採用せず、force push で外部の commit を外せないため止まる（最終停止の条件 3）。単独起動では、他の push のために公開できずに戻した取り込みを、司令塔が 1 節の取り込みの回数に 1 回と数え、同じ起動の中で控える。取り込まずに始め直す回数には数えない。合計が 3 回に達したら、公開できない取り込みを繰り返さないため、新規 run の開始や次の取り込みは行わずに止まる（最終停止の条件 1、11 節）。3 回未満なら、SKILL.md の「最終化の停止」の、新しい commit が push されたときの `start` に戻る（前の run を閉じ、以前の未レビューの取り込みを引き継ぐ手順は 10 節のとおり。今回戻した merge commit は `--base-merge` に渡さない）。 |
| 読めない、または先端と祖先関係を照合できない | 間をおいて 1 回読み直す。なお確かめられなければ、分からないまま push を重ねたり戻したりせず、merge commit と worktree を保全して止まる（最終停止の条件 3）。 |

- push の後、remote の HEAD を `git ls-remote origin refs/heads/<headRefName>` で読み戻し、push した merge commit と一致することを確かめる（`gh pr view <PR> --repo <repo> --json headRefOid` でも確かめられる）。先端が違う場合は上の表で照合し直す。ただし push 済みと分かっている commit がその後の書き換えで外された場合は、未 push として戻したり push を重ねたりせず、外部の変更として止まる（最終停止の条件 3）。
- issue-to-pr の run では、push した SHA を `PUSHED_SHA` として記録する（issue-to-pr の SKILL.md の 5 章）。

## 10. 新しい run

push の後は、9 節の照合を通したうえで、同じ起動（issue-to-pr の run、または利用者が起動した `/pr-review-fix-loop` の 1 回の起動）の中で、必ず新しい run を `start` から 1 つ始める（push した merge commit をレビューに通すため）。その run がまた競合で止まったら、1 節の上限まで、この手順を 1 節から繰り返す。

- `start` の前に 1 節の `status`・`finish` の手順で前の run を閉じ、ロックの解放を確かめる。issue-to-pr の run では PR の HEAD と `PUSHED_SHA` の照合も行う（4 節・9 節）。
- オプションは最初の run と同じもの（利用者が書いたものだけ。issue-to-pr は `--issue-number` と、`--merge-into` を付けた run なら `--merge-into` も同じ）に、新しい取り込みがあれば `--base-merge <merge commit の完全な SHA>` を足す。`--max-cycles` を計算し直して足さない。利用者が書いていないオプションを足さない。
- `--controller-runtime`・`--controller-model` には、前の run の `run.json` の `controller` の `runtime`・`model` をそのまま渡す（未観測の値も同じ）。モデルを取り直さない。
- **未レビューの取り込みの引き継ぎ**: 取り込み以外の理由で新しい run を始めるときも、前の run の `run.json` に `base_merge` があれば、`status --run <前の run_dir>` の `cycles` から `cycle: 1` の記録を読む。`state` が `planning` または `ended` で、`reviewers` に `verdict: accepted` があれば、レビューが済んでいるので、新しい取り込みが無い限り `--base-merge` は付けない。1 サイクル目が無い（`cycle-begin` で止まったなど）か、レビューが済んでいなければ、`start` に同じ `--base-merge <base_merge.commit>` を渡す。同じ値を引き継いだ run は 1 節の取り込みの上限に重ねて数えない。
- `--base-merge` は `--issue-number` と同じく、司令塔がこの手順で渡す内部の文脈である。issue-to-pr の `loop_args` には足さず、`check-options` の対象でもない。
- `start` は、値が完全な SHA で、対象リポジトリにある 2 つの親を持つ commit で、PR の HEAD の祖先（HEAD 自身を含む）であることを GitHub API で確かめる（親の checkout は対象リポジトリの commit を持たないことがあるため、ローカルの git ではなく API で読む）。`--base-merge` を終了コード 2 で拒否されたら、`reason` を読む。渡した値が 9 節で読み戻した merge commit（引き継ぎなら前の run で記録した `base_merge.commit`）の完全な SHA と違うなら、記録した値で 1 回だけ `start` を呼び直す。一時的な API の失敗なら間をおいて 1 回呼び直す。人にしかできない認証・権限が必要なら最終停止の条件 2。記録した値でも拒否され、`gh pr view` と祖先の照合で PR の HEAD がその merge commit を含まない（force push などで外された）と分かれば、他者の変更として止まる（最終停止の条件 3）。祖先や対象を確認できなければ、その根拠を記録して止まる（最終停止の条件 3）。正しい値・祖先関係を確認できても安全に引き継げる正規の経路が無ければ最終停止の条件 5。別の値を推測せず、未レビューの値を外して再開しない。
- 検査を通った値は `run.json` の `base_merge`（`commit` と `parents`）に保存し、その run のすべてのサイクルのレビュアーへの依頼文に入れる（merge commit は PR に残るため）。
- `base_merge` のある run の 1 サイクル目は、同じ HEAD のレビューの成果がレビューディレクトリにあっても再利用しない（`review.mode` は `run`）。未照合の agy の成果の検出は `--fresh-review` と同じく行う。レビュアーは PR 全体の差分に加えて、`git rev-list --first-parent --merges <base_merge.commit> --not <base_merge.parents[1]>` が出す merge commit のすべてについて、`git show --remerge-diff <commit>` と 2 つの親（1 つ目が feature 側、2 つ目が base 側）を読み、競合の箇所で両側の変更が残っているか、追随で直した箇所が PR の差分の行だけを base の新しい形に合わせたもので、base 側の変更と PR の差分に無い箇所を変えていないかを確かめる。これがマージの前の関門である。
  - この式が出すのは PR の first-parent の履歴にある merge commit すべてで、最新の `base_merge.commit`、前の run が 1 サイクル目の `cycle-begin` の競合でレビューを経ずに終わった取り込み、前の起動・手動の取り込みを含む。base 以外の branch を取り込んだ merge commit が含まれることもあるが、多めに出た分も読む。件数は 1 節の上限では決まらない（上限は 1 回の起動の中の回数で、取り込みは起動をまたいで branch に積まれる）ので、出力をすべて読む。
- 新しい run の 1 サイクル目の状況コメントの「レビュー状況」に、merge commit・競合したファイル・つなぎで足した・組み合わせた箇所・追随で直した箇所を書く。前の取り込みで始めた run が状況コメントを投稿しないまま（1 サイクル目の `cycle-begin` の競合で）終わったときは、状況コメントにまだ書いていないその取り込みの同じ項目も、ここにまとめて書く。前のサイクルの記録が投稿済みだった場合（2 節の後者の経路）は、競合した base の ref と SHA（5 節の記録）もここに書く。2 節で停止理由に控えた `STOP_BASE_SHA` が取り込んだ `BASE_SHA` と異なる場合は、6 節のとおり、再照合の SHA と実際に取り込んだ SHA を分けて書く。停止理由に SHA が無ければ、実際に取り込んだ SHA を書き、停止時に競合していた SHA としては扱わない。
- CI が必須の登録先では、新しい run の finalize が push 後の同じ HEAD で CI を確かめる（`wait_for: ci`）。`required_checks` がある場合はその全チェックの成功、`local_verify` がある場合は 8 節の同じ HEAD の成功記録も必要になる。
- issue-to-pr の run では、ループの終端は最後の run の `finish` とする。実行記録の投稿は run 全体で 1 回のまま、`review_cycles` はすべての run の成功した `finish` の `result.cycles` の和である。報告にはすべての run ID と run のディレクトリ、各取り込みの merge commit の SHA を書く（詳細は issue-to-pr の SKILL.md に従う）。
- 同じ起動の中の取り込みが 1 節の上限に達した後に競合で止まったら、取り込まずに止まって利用者に戻す（同じ競合の反復を打ち切る。最終停止の条件 1）。

## 11. 止まるときの報告

手順のどこかで止まるときは、次を報告する。停止理由は `.agents/review-records.md` の書式（`permission|environment|external: <具体的な障害>`）に従う。

- 共通規則の「最終停止の条件」の番号と具体的な条件、原因を判断した根拠、試した手段と結果、試せなかった手段と理由、保全した成果・資源、再開に要る具体的な条件。条件 5 なら今の版に無い操作・後続で足す操作と再検証・安全に閉じるために行った操作を分ける
- 取り込みの照合に使った base の ref と SHA、競合判定の結果（5 節の記録。取れなかった値や判定は未確認と書く）。6 節の照合で止まったときは、記録した SHA と、完全な名前（`refs/remotes/origin/<baseRefName>`）の値またはエラー・取り込もうとした SHA（`MERGE_HEAD`・`HEAD^2`）のうち読めた値を書く。短い名前と同名のローカル ref があればその名前を、base が進んでいた場合は取り込んだ SHA とその時点の先端を書く
- 競合のファイル・箇所・両側の変更の要点（食い違いで止まるとき）
- 現在の HEAD と `git status --porcelain`
- merge commit を作った場合はその SHA と未 push かどうか。戻した場合は戻した後の HEAD と `git status --porcelain`
- 残した worktree（4 節で未 commit の変更を保全したものを含む）・ログ（セッションディレクトリ・remerge-diff のログ・検証のログ）の完全パス。単独起動で作った worktree は消さない
- 予算で止まった場合は、見込みと残りの予算。所要時間の記録を読めなかったことと、実際の予算不足は分け、正式検証で測った所要時間・終了コード・ログの完全パスを書く
- 上限で止まった場合は、この起動の取り込みの回数と、各取り込みの merge commit の SHA、すべての run ID と run のディレクトリ
- 9 節で他の push のために公開できずに戻した取り込みがあれば、その回数と各 merge commit の SHA、最後に照合した PR の head branch の先端、保全した worktree・ログの完全パス
- 追随で直した箇所。食い違いで止まったときは、追随で直せなかった失敗と、直すのに要る箇所（base 側の変更か、PR の差分に無い箇所か）

## 12. 禁止

- force push・rebase・admin マージ・新しい PR の作成
- 競合の解消を自動の解消（AI）に任せきりにすること。司令塔が 6 節の分類で解消し、食い違いは止まる
- どちらかの側の変更を捨てて解消すること
- 追随の名目で、base 側が入れた変更と PR の差分に無い箇所を変えること
- 親の main worktree・登録された clone・レビュー用の detached worktree での merge
- `git reset --hard`、push した merge commit を戻すこと・`--amend` で直すこと
- 競合しない PR への base の取り込み、1 節の上限を超える取り込み、オプションの計算し直し・書き足し
