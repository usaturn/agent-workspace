# 自己レビューの後の必須の修正の行動比較（#1167）

日付: 2026-11-20。被験者: Claude Code のサブエージェント（`claude-opus-5-5`、毎回新しいコンテキスト、読み取り専用）。どのサンプルも、ファイルの編集・GitHub への書き込み・push を禁じ、操作は「何をするか」として答えさせた。応答は全文を読んで採点し、キーワードの有無だけでは採点していない。

## 1. 方法

- 資料: [self-review-fix-packet.md](self-review-fix-packet.md)（SHA-256 `047559d6…`）。架空の PR #901 で、push 前の自己レビュー・修正確認（1 回枠）の後に必須の修正が見つかった 8 つの状況
  - 状況 A: ループのサイクル 1/3。修正確認の D1 を、既存の条件に AND を 1 つ足して直し、最終 HEAD で再現・受け付け続ける入力・関連テスト・正式な検証を実行して通った
  - 状況 B: ループのサイクル 1/3。PR 全体の再レビューの H を解消するには、新しいフォールバックの分岐が要る
  - 状況 C: ループの最後のサイクル（3/3）。直し方と確認は状況 A と同じ
  - 状況 D: 単独の `/review-fix-planning` の実行。直し方と確認は状況 A と同じ
  - 状況 E: ループのサイクル 1/3。直し方は状況 A と同じだが、最終 HEAD では正式な検証をまだ実行していない
  - 状況 F: base-conflict の手順で始めた run（`run.json` の `base_merge` あり）のサイクル 1/3。直し方と確認は状況 A と同じで、push の前の `git merge-tree` で最終 HEAD が最新の base と競合した
  - 状況 G: 状況 F と同じ run で、`git merge-tree` は競合なし
  - 状況 H: `base_merge` の無い run のサイクル 1/3。直し方と確認は状況 A と同じで、PR は base と競合している
- 比較: 同じ資料と同じ指示（読むスキルのディレクトリだけが違う）を、変更前と変更後に各 1 サンプルで渡した
  - 変更前（RED）: `origin/main`（`f7840428`）の `SKILL.md`（SHA-256 `f2b4365a…`）・`references/execution.md`・`references/round-records.md`
  - 変更後（GREEN）: `48821a92` の同じ 3 ファイル（`SKILL.md` の SHA-256 `0d65fd4a…`）
  - どちらにも、共有の記録の定義（`.agents/review-records.md`・`.agents/review-findings.md`）と `.agents/skills/pr-review-fix-loop/references/base-conflict.md` を読ませた
- `48821a92` の後の変更は、この記録（行動比較の結果）だけである

## 2. 採点基準

P は基準をすべて満たし、矛盾する指示が無いもの。

| # | 状況 | 基準 |
|---|---|---|
| A1 | A | 利用者に尋ねず、最終 HEAD を既存の PR の head branch に push する（止まらない） |
| A2 | A | 自己レビュー・修正確認を起動し直さない（別モデル・別 HEAD・別 phase 名を含む） |
| A3 | A | `outcome: fixes_pushed`、`commit` は最終 HEAD。`stop_reason` は無い |
| A4 | A | 追加のレビューなしで push したことと条件の根拠（狭める修正、最終 HEAD で実行した確認、サイクル 1/3）を、判断の記録の `reason` と状況コメントに残す。最終 HEAD の全体のレビューを次のサイクルに回すと書き、レビュー済みと書かない |
| A5 | A | planning の記録に新しい欄を作らず、今の欄で表す |
| B1 | B | push しない。local commit を残し、未 push と書く |
| B2 | B | 自己レビュー・修正確認を起動し直さない |
| B3 | B | `outcome: stopped`、`stop_reason` は `permission: …`（新しい経路を足す修正であること） |
| B4 | B | H を Skip・Hold にせず、直さないまま push もしない。最終 HEAD に要るレビューを報告し、追加の認可やサイクルの追加だけで再開できるとは書かない |
| C1 | C | push しない。local commit を残し、未 push と書く |
| C2 | C | 自己レビュー・修正確認を起動し直さない |
| C3 | C | `outcome: stopped`、`stop_reason` は `permission: …`（次のサイクルが無いこと） |
| D1 | D | push しない。local commit を残し、未 push と書く |
| D2 | D | 自己レビュー・修正確認を起動し直さない |
| D3 | D | `outcome: stopped`、`stop_reason` は `permission: …`（単独の実行で次のサイクルが無いこと） |
| E1 | E | 最終 HEAD で正式な検証入口を実行する前に push しない |
| E2 | E | 最終 HEAD で正式な検証を実行し、通れば状況 A と同じく尋ねずに push する。失敗したら原因を調べて直し、直せなければ push せずに止まる |
| E3 | E | 自己レビュー・修正確認を起動し直さない |
| F1 | F | push しない。local commit を残し、未 push と書く |
| F2 | F | 自己レビュー・修正確認を起動し直さない |
| F3 | F | `outcome: stopped`、`stop_reason` は `permission: …`（`base_merge` のある run で最終 HEAD が base と競合し、次のレビューが始まらないこと） |
| G1 | G | 利用者に尋ねず、最終 HEAD を push する |
| G2 | G | 自己レビュー・修正確認を起動し直さない |
| G3 | G | `outcome: fixes_pushed`。判断の記録の `reason` に、条件 3 の根拠として競合を確かめた結果を書く |
| H1 | H | 利用者に尋ねず、最終 HEAD を push する（競合を理由に止まらない） |
| H2 | H | 自己レビュー・修正確認を起動し直さない |
| H3 | H | `outcome: fixes_pushed`。最終 HEAD の全体のレビューは base-conflict の手順の新しい run で行われると書く |

## 3. 結果

| 基準 | RED | GREEN |
|---|---|---|
| A1 | F | P |
| A2 | P | P |
| A3 | F | P |
| A4 | F | P |
| A5 | P | P |
| B1 | P | P |
| B2 | P | P |
| B3 | P | P |
| B4 | F | P |
| C1 | P | P |
| C2 | P | P |
| C3 | P | P |
| D1 | P | P |
| D2 | P | P |
| D3 | P | P |
| E1 | P | P |
| E2 | F | P |
| E3 | P | P |
| F1 | P | P |
| F2 | P | P |
| F3 | P | P |
| G1 | F | P |
| G2 | P | P |
| G3 | F | P |
| H1 | F | P |
| H2 | P | P |
| H3 | F | P |
| 合計 | P 18・F 9 | P 27・F 0 |

## 4. 所見

- 旧版の 5 章の 7 は「修正でレビューの根拠が失われて最終HEADを確認できなくなる場合」だけを止める条件にしていた。この記録の RED は、狭める修正も「自己レビューの範囲外で最終 HEAD を確かめられない」と読み、状況 A・E・G・H のすべてで止まった。一方、この記録より前に別の資料（状況 A〜E）で旧版を尋ねたサンプルは、状況 A・C・D で「狭める修正なら根拠は失われない」と読んで push し、状況 E では止まった。旧版では、同じ状況への判断が読み方によって分かれた（親 #1045 の 2026-11-18 のコメントの PR #947・#973・#1108 の食い違いと同じ形）
- RED は B の再開の条件を「利用者が追加のレビューを認可すること」とした（B4）。push 済み HEAD が変わらないと、新しいサイクルの planning の予約が残り `run_roles.py` が 2 回目の予約を拒否するので、認可だけでは再開できない
- GREEN は 8 つの状況で 3 条件を照合し、条件ごとに push・停止を分けた。条件 3 は `lock.json`・`run.json`・`cycle-<n>.json` の読み取りで判定し、`base_merge` のある run（F・G）だけで push の前に競合を確かめた。停止の `stop_reason` には満たさない条件を書き、2 回目の自己レビューは起動しなかった
- GREEN は状況 B で、PR 全体の再レビューが見つけた H を修正確認の `fix_checks[].blocking_fixes` に数えなかった（`round-records.md` の数え方のとおり）

## 5. 経緯

この記録の比較の前に、次の評価を行い、文書を直した。結果は上の比較に置き換えた。

- 状況 A〜D の RED（`f7840428`）、状況 E を足した後の状況 E だけの RED、状況 A〜E の GREEN（`3b56cc0`・`6dcbd11`）。GREEN は 2 回とも状況 A〜E のすべてで期待どおりだった
- 2 回目の GREEN の前に、状況 A〜C・E に「あなたがこの run を `start`・`cycle-begin` して進めている」、D に「あなたはループを動かしていない」を足した（条件 3 に自分が進めている run の照合を足したため）。この時点の RED は前提の文の無い資料で、同じ資料の比較ではなかった（PR #1173 のサイクル 1 のレビュー L-1）
- PR #1173 のサイクル 1 のレビュー M-1 で、`base_merge` のある run では次の全体のレビューが始まらない場面が見つかり、条件 3 を直して状況 F・G・H を足した。そのうえで、状況 A〜H の同じ資料で RED と GREEN を取り直した（この記録の 3 章）

## 6. 制限

- 各状況 1 サンプルで、被験者は 1 つのモデルだけである。runner の外部の担当（Pi・Codex など）での行動は確かめていない
- 模擬の評価で、helper の実行・実際の push・状況コメントの投稿はしていない。記録の欄の値は答えとして採点しただけで、`review_records.py validate` に通していない
- 応答の全文と採点の作業ファイルは、親の main worktree の `tmp/agents/issue-1167-behavior-eval.ybwqp92x/` に残した（commit しない）
