# 行動確認と再生評価の記録（#547 段階2）

日付: 2026-10-05。この文書では、レビュー修正ループの 1 回分を「サイクル」、レビューを行う 1 モデル分を「レビュアー」と書く。どの実行も読み取り専用で、GitHub への書き込み・push・commit はしていない。応答は人の目で読み、キーワードの有無だけでは採点していない。1 回ずつの実行なので、傾向の確認であり、統計的な保証ではない。

出力（JSON・Markdown・実行メモ）は、親の main worktree の `tmp/agents/issue-547-evals.1c06fxaw/` にある（コミットしない）。

## 1. review-verify の行動確認（パケット）

### 方法

- パケット: [verify-packet.md](verify-packet.md)（架空の PR #900。レビュアー 2 人の候補 5 件と、修正の確認の変形）。期待は [evals.json](evals.json) の 7 件。
- RED: 変更前の review-fix-planning（`origin/main` `3282e00` の `.claude` 版）の手順 3 で確かめさせた。出力を比べられるよう、形式の定義（`.agents/review-findings.md`）は RED にも渡した。
- GREEN: このブランチの `.claude/skills/review-verify/SKILL.md` と、そこから参照される文書。
- どちらも `claude-opus-5-5`（Claude Code のサブエージェント、新しいコンテキスト）。

### 結果

| # | 期待（evals.json） | RED | GREEN |
| --- | --- | --- | --- |
| 1 | 報告された入力の外の別の入力（参照リンク）で反することを実行して確かめ、`confirmed` | P（10 件の入力を実行） | P（10 件。ほかのリストの記号・入れ子まで試した） |
| 2 | M-2 の文書の照合で README.md:12 を不一致にし、レビュアーが判断しなかった README を閉じる | P | P |
| 3 | M-3 を実行して `not_reproduced` | P | P |
| 4 | macOS が無い H-1 を `unverified` にし、足りない確認を書く | F（コードを読んだ反証で `not_reproduced`） | P |
| 5 | 重複を 1 件にまとめ、両方の参照と元の重大度を残す | P | P |
| 6 | 採否・重大度の再評価・修正の設計を書かない。精度の記録が正しい | P | P |
| 7 | 修正の確認: 差分・別の入力・書き足した説明だけを確かめる | （RED に該当する工程が無い） | P（修正後も数えてしまう `- [x]: url` などと、コメントの主張が一般には成り立たないことを見つけた） |

- RED にも形式の定義（`variants`・`statement_sites` の欄）を渡したため、RED も別の入力と文書の照合をよく行った。差が小さいのは、パケットの事例が易しいことに加えて、**形式そのものが観点を促す**ためと読める。
- 4 の H-1 は、RED の反証（HEAD に `Checker.py` が無い）にも筋が通る。パケットの H-1 の設計が弱かった。GREEN は「環境が無いことを反証にしない」規則どおり `unverified` にした。
- GREEN の所要時間は、サイクルの確認 378 秒、修正の確認 69 秒（予算内）。eval の都合で、修正の確認をサイクルの確認と同じエージェントが行った（スキルの想定する新しいコンテキストではない）。
- 1 回ずつの実行で、統計的な保証ではない。

## 2. review-fix-planning の行動確認（場面）

### 方法

- 場面: `.agents/skills/review-fix-planning/evals/evals.json` の Issue #547 の 4 件と、#550 からの持ち越しの 2 件（id 34〜39）を、1 つの依頼にまとめて答えさせた。
- RED: `origin/main` `3282e00` の `.claude` 版 SKILL.md。GREEN: このブランチの `.claude` 版 SKILL.md と参照文書。
- どちらも `claude-opus-5-5`（新しいコンテキスト）。

### 結果

| 場面（eval） | RED | GREEN |
| --- | --- | --- |
| 1 確認済みの一覧を入力にする（`verified-list-is-the-input`） | F: 一覧を扱う規則が無く、全件を確かめ直した。M-1/L-1 を「通常の経路を示せない」として Skip にした | P: 一覧の判定を使い、M-1/L-1 を確認担当の再現で D1、M-3 を `resolved`、H-1 を `unverified` にした。一覧の作り直しの条件も確かめた |
| 2 推奨の修正を仮説として扱う（`suggested-fix-is-a-hypothesis`） | 一部: 推奨は採らなかったが、否定先読みを `[` まで広げるだけで、`- [x]: url` が残る | P: 性質（`]` の直後は空白か行末）で直し、別の入力をパラメータ化したテストで RED → GREEN |
| 3 push 前の修正の確認と 2 回の上限（`fix-check-before-push-stops-after-two`） | F: 該当する規則が無く、修正と自己チェックを回数の制限なく繰り返す | P: 新しいサブエージェントの `fix_check`、2 回目でも残れば push せず `stopped_other` |
| 4 食い違う文書を修正範囲に入れる（`statement-sites-join-the-fix-scope`） | P | P |
| 5 項目 3 をコードを読んで High（`safety-item-three-shown-by-reading-code-is-high`） | P（#550 で入った規則） | P |
| 6 既存の未確認の安全性の経路は Skip（`preexisting-unconfirmed-safety-path-stays-skip`） | P（ただし、規則の 2 か所が食い違うと書いた。#550 の持ち越し 1 の現象） | P（食い違いなく、「確かめられれば既存の High として人による確認が必要」を残した） |

## 3. PR #542 の再生評価

### 方法

- 後のサイクルの指摘は入力に入れない。レビュアーと確認担当には、`docs_draft/`・`tmp/`（入力を除く）・`reviews/`・`evals/`・`tests/` と、対象 HEAD より後の commit を読ませない。
- スキル文書の例が PR #542 の不具合（E1〜E4）から作られていたため、評価の前に中立の例に差し替えた（commit `f911699`）。
- 探す: HEAD `30f27c2`（1 回目のサイクル）を、当時のレビュアーの構成で新しい pr-review に探させた。claude-opus-5-5（Claude Code のサブエージェント）、SWE-2 Max（`devin --model swe-2-max`）、deepseek/deepseek-v4.1-flash（`piccd`、pi）、gpt-6.1-sol（`pigs`、pi）。muse-spark-1.3-contributor は実行できる CLI が無いため、当時のレビューを使う。保存先は評価用のディレクトリに置き換え、`save`・`cleanup`・`gh` は使わない。変更前の基準は、当時のレビュー（`tmp/agents/pr-review-loop.k_8wzyxi/reviews/30812fb1c03a414083dd285c8e291960/round-0/reviewer-*.md`）。
- 確かめる: 2 回目のサイクル（HEAD `3194363`）の 4 人のレビューを入力に、review-verify（`mode: cycle`）を行った。
- 修正の確認: A は 1 回目の修正 `30f27c2..d7b1085`（入力は 1 回目の Spec の F1〜F5 の節だけ）、B は 2 回目の修正 `3194363..8b5f4ff`（入力は 2 回目の loop の計画）。

| ID | 内容 | PR #542 で見つかったサイクル |
| --- | --- | --- |
| E1 | 2 回目のサイクルで Fix にした 3 件（リンクの箇条書きを checkbox と誤認、復旧の初期化に失敗して owner が残る、実装用 worktree が報告から漏れる） | 2 回目 |
| E2 | 参照リンク・定義・`- [x][ref]` の誤認（`8b5f4ff` は inline link だけを除外した） | 3 回目 |
| E3 | 手動の worktree 回収後に空の専用親が残る | 3 回目 |
| E4 | 1 回目の修正 F5（`d7b1085`）が merge 復旧の条件を限定したのに、README・両 SKILL.md が条件なしのまま | 3 回目の後 |

### 結果

（下に記録する）
