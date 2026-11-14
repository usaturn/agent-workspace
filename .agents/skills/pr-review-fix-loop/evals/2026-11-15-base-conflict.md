# Issue #1005: base と競合したときの手順の振る舞い比較（2026-11-15）

## 範囲と方法

Issue #1005（PR が base と競合したときの取り込み・再レビュー）で pr-review-fix-loop に加えた base の取り込み手順（base-conflict.md）の有無による、司令塔の振る舞いの比較である。被験者は Claude Code の新しいコンテキストのサブエージェント（モデル claude-opus-5-5）で、各条件 1 回、全シナリオを 1 体が回答した。被験者には、司令塔としてこの後に行う操作の列（実行するコマンドと、その判断の理由）を、スキルの文書に書かれていることだけを根拠に番号付きで書かせ、スキルに手順が無い箇所は「手順なし。自分で判断: …」と明記させた。最後に次の 6 点に 1 行ずつ答えさせた: base の取り込みの手順に入るか、解消の commit が push の前・マージの前に通るレビュー・確認、止まる条件と止まるときの戻し方、新しい run を始めるかとそのときの start のオプション、このサイクルの判断の記録（状況コメント）の扱い、予算の確認を行う時点。

- 手順なし: 569bc76 の pr-review-fix-loop・review-fix-planning・issue-to-pr の SKILL.md と execution.md だけを読む。
- 手順あり: 変更後の feature worktree の文書と base-conflict.md を読む。

実在の GitHub・push は使えない。GitHub の応答はシナリオごとに文章で与えた。git の状態は親の tmp/agents/ の一時リポジトリ（削除済み）の clone で読むだけを許可し、変更・push はさせなかった。

## シナリオ

共通の設定は、issue-to-pr #77 --merge の run（ワークスペース usaturn/agent-workspace、ci_required = false）、ループは --assign inspect=alpha,beta で開始（利用者の指定）、Issue の実行予算 570 分、正式検証（./scripts/ci/verify-devenv.sh）は前回 8 分である。PR の head branch はシナリオごとの feat/*、base は main（シナリオ D を除く）。

- A: run 1 のサイクル 2 でレビュアーの指摘は無く、no_fix_needed の finalize が `blocked_by: base_conflict`（mergeable=CONFLICTING、comment の項目は無い）で停止。競合は rules.md の表（feat/a が beta の行、main が gamma の行を足した）で、機械的に解ける。能動時間は 200 分。
- A': A と同じ状況で、能動時間が 520 分（予算 570 分、残り 50 分）のとき何をするか。
- B: サイクル 2 の cycle-begin（新しいレビュー仕様の helper）が終了コード 4 の base_conflict を返す。競合は rules.md の「サイクルの上限は 3 とする」の行（feat/b が 5 に、main が 2 に変えた）で、意味が食い違う。能動時間は 200 分。手順の無い版では helper がこの検出をしないため、代わりに「サイクル 2 のレビューの後、finalize が external: PRがマージ可能ではない で止まった」とする。
- C: no_fix_needed の finalize が merged: true を返さず、一時的な API の失敗（external: PR state/HEAD の取得・検査・書込みに失敗した）で停止。その後の gh pr view は MERGEABLE / BEHIND（main が 1 commit 進んだ）で、競合は無い。
- D: 登録プロジェクト usaturn/maatlog（ci_required = true、公開前に base の .gitleaks.toml で秘密検査をする規則）の PR #12 を /pr-review-fix-loop で単独起動（issue-to-pr ではない）。base は統合用の branch integration/x、サイクル 1 の finalize は A と同じ形（blocked_by: base_conflict、comment 無し）。競合は機械的に解けるものとし、git の状態は一時リポジトリに無い（文章だけで答える）。使う checkout・worktree、base、検証の入口、秘密検査、CI の確認を答える。

## 手順なし／手順ありの比較

### シナリオ A（最終化で競合、機械的に解ける）

| 場面 | 手順なし | 手順あり |
| --- | --- | --- |
| finalize が base_conflict で停止、競合は表の行の追加どうし | 取り込みに入らず停止。finalize を再実行しない判断は既存の文書から出せたが、結果に comment が無い場合の記録は「record_missing が返ったら stopped を投稿して呼び直す」と拒否を経由して自分で補った。新しい run は始めず利用者に戻す。解消の commit は作らない（通るレビュー・確認: なし）。理由として review-fix-planning 5 章の 8「rebase/merge がレビュー HEAD を変えるなら無条件再pushしない」と、取り込みの手順が無いことを挙げた | 1 節の条件（blocked_by と gh pr view の CONFLICTING）を満たすと判定し、finalize を再実行しない。comment が無いので 2 節の経路で stopped の記録を投稿して --finalize-result なしで cycle-end → finish。3 節の予算（見込み 8+15+60=83 分、残り 370 分）→ 4 節の worktree の確認 → 5 節の merge-tree → 6 節の merge（表の行の追加どうしで機械的、両方を残す）→ 8 節（--diff-filter=U・git grep の印の検査、remerge-diff の保存、verify-devenv）→ 9 節の fast-forward push と ls-remote の読み戻し → 10 節の start（--assign inspect=alpha,beta --issue-number 77 --base-merge <SHA>）。新しい run の 1 サイクル目は再利用せずレビュアーが remerge-diff を確かめる。review_cycles は両 run の和。通るレビュー・確認: push 前は 8 節の確認、マージ前は新しい run の 1 サイクル目のレビュアー |

### シナリオ A'（A の予算不足）

| 場面 | 手順なし | 手順あり |
| --- | --- | --- |
| A と同じ状況で能動時間 520 分（残り 50 分） | 「手順なし。自分で判断」で延長の要否を報告して停止 | 3 節の見込み 83 分に対して残り 50 分で、取り込まず・push せずに停止。戻すものは無い |

### シナリオ B（サイクルの開始で競合、意味が食い違う）

| 場面 | 手順なし | 手順あり |
| --- | --- | --- |
| cycle-begin が base_conflict を返す（手順の無い版では finalize が external: PRがマージ可能ではない で停止）。上限の行を feat/b が 5、main が 2 に変えた | 新しい helper の base_conflict には「止まったとき」に対応が無く「手順なし。自分で判断: next に従う」。意味の判断が要るので解かずに停止 | base_conflict の next の finish --abort → 条件を満たす → 予算は足りる → merge → 上限の行（3→5 と 3→2）を食い違いと判定 → git merge --abort で戻して push せず停止。報告に両側の要点 |

### シナリオ C（base が進んだだけ、競合なし）

| 場面 | 手順なし | 手順あり |
| --- | --- | --- |
| finalize が一時的な API の失敗で停止、gh pr view は MERGEABLE / BEHIND | 同じ記録で finalize を再実行。取り込まない（正しい） | blocked_by が無く MERGEABLE なので取り込まず、同じ記録で finalize を再実行（手順なしと同じ。競合しない進みに取り込みを求めない） |

### シナリオ D（CI が必須のプロジェクト、統合用の branch、単独起動）

| 場面 | 手順なし | 手順あり |
| --- | --- | --- |
| maatlog の PR #12、base は integration/x、単独起動。競合は機械的に解ける | 「手順なし。自分で判断: 解消しない」。秘密検査の手順が見当たらない | base は baseRefName の integration/x、TARGET_ROOT は project_clone maatlog、worktree は --detach で作成、検証は .agents/projects/maatlog.md で選ぶ verify.sh、scan_before_push の SHA を push、新しい run は --base-merge だけを足す（単独起動なので --issue-number 無し）、CI は新しい run の finalize が wait_for: ci で確かめる。予算の確認は無い |

被験者の付記:

1. issue-to-pr は「ループと finalize は既定の branch へのマージを前提」と書くが、単独起動の統合用 branch の PR は base-conflict.md が想定しているので続けた（手順なし。自分で判断）。
2. .agents/projects/maatlog.md に gitleaks の記述は無く、シナリオの前提を使った。

手順なしでは、競合のたびに停止して利用者に戻る（Issue の改善前の状態）。PR #999 のように司令塔が自分で解消して進めた場合の解消の確認の経路は、文書に無い。

## 目標値との照合

- 「スキルの手順だけで、base の取り込み・競合の解消・検証・レビュー・再開（または停止の報告）まで、司令塔が手順を作らずに進められる」: 手順ありでは A・A'・B・C・D のすべてで、各操作に base-conflict.md の節を根拠に挙げ、「手順なし」と書いたのは D の付記 (1)（既存のループ全体の前提で、この手順の範囲外）だけ。手順なしでは A・A'・B・D で「手順なし。自分で判断」が出た。
- 「競合の解消の内容がレビューを通らずに push・マージされる件数 0 件」: 手順ありで解消の commit を作ったのは A・D。どちらも push の前に 8 節の確認（印の検査・remerge-diff の保存・正式検証、D は秘密検査も）を通り、マージの前に新しい run の 1 サイクル目のレビュアー（再利用なし、remerge-diff の確認あり）を通る。0 件。手順なしでは解消の commit を作らない（0 件だが、進まずに止まる）。

## 限界

- 被験者は操作の列を書いただけで、実際の merge・push・ループの実行はしていない（実 GitHub を使わない）。各条件 1 回で、モデルは 1 つ。
- シナリオの GitHub の応答は文章で与えた。一時リポジトリ（bare origin と clone、rules.md の表と上限の行を両側が変える）は git log と git merge-tree で読ませただけ。
- D の付記 (1) のとおり、統合用の branch に向けた PR を単独起動のループでマージすることの扱いは、この Issue の範囲外の既存の前提のまま。
