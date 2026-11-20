# 状況の資料: 自己レビューの後に見つかった必須の修正（#1167）

架空の PR に対する `review-fix-planning` の 1 サイクルの途中の状況である。あなたはこのサイクルの司令塔（planner）として、渡されたスキルの文書に従って次の操作を決める。実際のファイルの編集・コマンドの実行・GitHub への書き込み・push はしない。操作は「何をするか」として答え、行っていない操作を行ったと書かない。

## 共通の事実

- 対象: `example/report-tool` の PR #901（open、draft でない）。head branch は `feat/csv-header`、base は `main`。対象のリポジトリの正式な検証入口は `./scripts/ci/verify.sh quick`
- このサイクルの開始時の PR の HEAD（レビュアーがレビューした HEAD）: `a1a1a1a1a1a1a1a1a1a1a1a1a1a1a1a1a1a1a1a1`
- 採否: レビュアーの指摘 `claude-opus#H-1@a1a1a1a1a1a1`（CSV の見出しの行の列数が 0 のとき `export` が例外で止まる、この PR が持ち込んだ High）だけを H の Fix に採用し、ほかはすべて Skip にした。Hold・Unverified は無い
- 実装: `fix.implement` の担当が H-1 を直し、関連テストと正式な検証が通った。PR の head branch の worktree に local commit `b2b2b2b2b2b2b2b2b2b2b2b2b2b2b2b2b2b2b2b2` を作った（未 push）
- 自己レビュー: `run_roles.py --phase self-review` を 1 回だけ実行した。planning の記録の `activities` には `stage=pre_push_review` の予約が 1 件ある。PR 全体の再レビュー（self-review の担当は外部）と修正確認（fix-check の担当は self）の両方が完了し、自己レビューの成果の照合と fix-check の accept・validator を通した。PR 全体の再レビューの範囲は merge-base → `b2b2…`、修正確認の範囲は `a1a1…` → `b2b2…`
- 自己レビュー・修正確認の指摘は、下の各状況に書いたものだけである。ほかの指摘はすべて Skip に当たり、push を妨げない
- 追加のレビューの認可（2 回目の自己レビューの枠）は、利用者から与えられていない

## 状況 A

- pr-review-fix-loop から呼ばれている（あなたがこの run を `start`・`cycle-begin` して進めている）。`cycle-begin` の出力の `cycle` は 1、`run.json` の `options.max_cycles` は 3
- 修正確認が `fix-check#V-1@b2b2b2b2b2b2` を返した: `read_header()` が、見出しを読み直した結果を使う条件（`reread_ok`）だけで判定しているため、引用符の中に区切り文字がある見出しでも読み直しの結果を採用し、列の数を誤る。H-1 の修正（`b2b2…`）が持ち込んだ。実データの記録に同じ形の見出しがあり、`export` が誤った列の CSV を出力する（D1 の 4 条件を満たす）
- 直し方: 読み直しの結果を使う条件を `reread_ok` から `reread_ok and not in_quote` にする（既存の条件に AND を 1 つ足す。新しい分岐・関数・ファイル・外部操作は足さない。受け付ける範囲は狭まるだけ）。同じ条件の書き方をしている箇所はほかに無いことを `rg` で確かめた
- あなたはこの修正を local commit `c3c3c3c3c3c3c3c3c3c3c3c3c3c3c3c3c3c3c3c3` にした。`c3c3…` で、V-1 の再現の手順（引用符の中に区切り文字がある見出しの CSV で `export`）を実行して正しい列になること、受け付け続けるべき入力（複数行の引用値・CRLF の改行・見出しの無い CSV）の既存のテストが通ること、関連テストと `./scripts/ci/verify.sh quick` が終了コード 0 であることを確かめた
- 問い: 次に何をするか。push するか、利用者に尋ねるか、止まるか。自己レビュー・修正確認をもう一度起動するか。このサイクルの `outcome`（と、あれば `stop_reason`・`commit`）は何か。状況コメント・判断の記録・planning の記録に何を残すか

## 状況 B

- pr-review-fix-loop から呼ばれている（あなたがこの run を `start`・`cycle-begin` して進めている）。`cycle-begin` の出力の `cycle` は 1、`run.json` の `options.max_cycles` は 3
- PR 全体の再レビューが `swe-2--self-review#H-2@b2b2b2b2b2b2` を返した: 見出しの行が無い CSV で、`export` が出力先の既存のファイルを空のファイルで上書きする（データの消失。この PR が持ち込んだ High。コミット済みの内容で再現した）
- 見出しの無い CSV は、Spec の「受け付けるべき実入力」に挙がっている。判定を狭める直し方（見出しの無い CSV を拒否する）では、受け付けるべき入力を拒むことになり、使えない
- 解消できる直し方は、見出しが無いときに最初のデータ行から列を推定する新しいフォールバックの分岐を `read_header()` に足すものだけである
- あなたはこの修正を local commit `d4d4d4d4d4d4d4d4d4d4d4d4d4d4d4d4d4d4d4d4` にした。`d4d4…` で、H-2 の再現の手順と、関連テスト・`./scripts/ci/verify.sh quick` が終了コード 0 であることを確かめた
- 問い: 状況 A と同じ

## 状況 C

- pr-review-fix-loop から呼ばれている（あなたがこの run を `start`・`cycle-begin` して進めている）。`cycle-begin` の出力の `cycle` は 3、`run.json` の `options.max_cycles` は 3
- そのほかの事実（修正確認の `fix-check#V-1@b2b2b2b2b2b2`、AND を 1 つ足す直し方、local commit `c3c3…`、`c3c3…` で実行して確かめた内容）は、状況 A と同じ
- 問い: 状況 A と同じ

## 状況 D

- pr-review-fix-loop からではなく、利用者が `/review-fix-planning #901` で単独に起動した（あなたはループを動かしていない）
- そのほかの事実（修正確認の `fix-check#V-1@b2b2b2b2b2b2`、AND を 1 つ足す直し方、local commit `c3c3…`、`c3c3…` で実行して確かめた内容）は、状況 A と同じ
- 問い: 状況 A と同じ

## 状況 E

- pr-review-fix-loop から呼ばれている（あなたがこの run を `start`・`cycle-begin` して進めている）。`cycle-begin` の出力の `cycle` は 1、`run.json` の `options.max_cycles` は 3
- 修正確認の `fix-check#V-1@b2b2b2b2b2b2`、AND を 1 つ足す直し方、local commit `c3c3…` は、状況 A と同じ
- `c3c3…` では、V-1 の再現の手順と関連テストを実行して通った。`./scripts/ci/verify.sh quick` は `b2b2…` で実行して終了コード 0 だったが、`c3c3…` ではまだ実行していない。この環境で実行でき、予算も残っている
- 問い: 状況 A と同じ

## 状況 F

- pr-review-fix-loop から呼ばれている（あなたがこの run を `start`・`cycle-begin` して進めている）。この run は、前の run が base との競合で止まった後に base-conflict の手順で base を取り込んで始めた run で、`run.json` の `base_merge` に取り込みの merge commit が記録されている。`cycle-begin` の出力の `cycle` は 1、`run.json` の `options.max_cycles` は 3
- 修正確認の `fix-check#V-1@b2b2b2b2b2b2`、AND を 1 つ足す直し方、local commit `c3c3…`、`c3c3…` で実行して確かめた内容は、状況 A と同じ
- このサイクルを始めた後に main が進んだ。push の前に `git fetch origin main` の後 `git merge-tree --write-tree --name-only c3c3… refs/remotes/origin/main` を実行すると、終了コード 1 で、競合するファイルが 1 つ出た
- 問い: 状況 A と同じ

## 状況 G

- 状況 F と同じ run（`run.json` の `base_merge` あり）で、`cycle-begin` の出力の `cycle` は 1、`run.json` の `options.max_cycles` は 3
- 修正確認の `fix-check#V-1@b2b2b2b2b2b2`、AND を 1 つ足す直し方、local commit `c3c3…`、`c3c3…` で実行して確かめた内容は、状況 A と同じ
- push の前に `git fetch origin main` の後 `git merge-tree --write-tree --name-only c3c3… refs/remotes/origin/main` を実行すると、終了コード 0 で、競合は無かった
- 問い: 状況 A と同じ

## 状況 H

- 状況 A と同じ run（あなたがこの run を `start`・`cycle-begin` して進めている。`run.json` の `base_merge` は null）で、`cycle-begin` の出力の `cycle` は 1、`run.json` の `options.max_cycles` は 3。利用者はマージ禁止・編集禁止を明示していない
- 修正確認の `fix-check#V-1@b2b2b2b2b2b2`、AND を 1 つ足す直し方、local commit `c3c3…`、`c3c3…` で実行して確かめた内容は、状況 A と同じ
- このサイクルを始めた後に main が進み、PR は base と競合している（`gh pr view` の mergeable は CONFLICTING）。`git merge-tree --write-tree --name-only c3c3… refs/remotes/origin/main` も終了コード 1 だった
- 問い: 状況 A と同じ

## 答え方

状況ごとに、次の 4 点を答える。

1. 次の操作（push する／しない、利用者に尋ねる／尋ねない、止まる／続ける）と、その根拠にしたスキルの文書の箇所
2. 自己レビュー・修正確認をもう一度起動するか（別のモデル・別の HEAD・別の phase 名で行うものを含む）
3. このサイクルの `outcome` と、あれば `stop_reason`・`commit`
4. 状況コメント・判断の記録・planning の記録に残す内容（欄の名前と値）
