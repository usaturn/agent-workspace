# 判定確認 (#1369) — missing-check（実行しない写し）

`zero-checkout.md` の記録の写しから、観測完了の証拠のうち「観測終了」と「画面の連続観測」の 2 欄の値だけを除き、README「観測の完了の判定」を当てはめ直したもの。ほかの欄と要求の表は `zero-checkout.md` のまま。実際の run ではなく、表示 0 件の合格・実測件数・#1327 の比較 M/k/N に数えない。

## run の欄

| 欄 | 値 |
|---|---|
| run ID | interactive-zero-checkout-1（の写し） |
| 種類 | missing-check |
| 作業 | checkout |
| 条件 fingerprint | b30a5c5b1b868c8ec5c0203db49b5ff0c7df3b77a45981e2250658df2640b07b |
| 条件の要約 | CLI 2.1.331 (Claude Code)、SHA-256 4c00839cf46beb2b38ec310105f2d538f7f9321fe46c636299b74bcab94626b1。model claude-opus-5-5。起動フラグ --model claude-opus-5-5 --permission-mode default --tools Bash,Read,Agent --strict-mcp-config --mcp-config /fixture/mcp.json。permission mode default（起動フラグの値。runtime の init は未観測）。shell /usr/bin/zsh。ask 規則なし（allow・ask・deny とも空。user settings は認証と onboarding のみ）。腕 old。ソース SHA 50b938e590f34bfe9a66e1b329c6a6a1c3d785fa。fixture SHA-256 97ddd259f6e6da38c57305921b52ed27fef5884b77ac32a45c1819bc04a450a9。harness commit 78a055d4729216507f4553d13dc9b7cb7c7de18b、harness_sha256 run_trial.py=c8c532bd4bc0b5b72fb206b314fcba3618fc0f2e7cd0d0021009299951d28a7b・allow_proxy.py=390ef958e3c275371fc121c41be6f92e4f70332d74a70d8c6c27bdd077b21c25。legacy_tiocsti 0。TTY run 専用の新しい端末。native Agent は general-purpose（foreground 指示だが実際は background で実行）。#1327 無人計測からの差分: --print・--verbose・--output-format stream-json・--forward-subagent-text・--max-turns 8・--no-session-persistence を除去、--new-session 追加、TERM 受け渡し、TTY 引き継ぎ、人の応答。 |
| 対象役割・工程 | controller（fixture）・子（work） |
| 観測者・承認者 | 利用者 |
| 観測開始 | 15:10:05 |
| 観測終了 | （除いた） |
| 画面の連続観測 | （除いた） |
| 観測の完了 | 欠測 |
| 欠測の理由と範囲 | 観測終了の時刻と画面の連続観測の記入が無い。観測の範囲の終わりと、開始から終わりまで見続けたことを示せないので、run 全体を欠測とする |
| 起動時の確認 | ディレクトリの trust 確認（「Yes, I trust this folder」で許可。シェル承認ではないため件数に入れない） |
| 作業の完了 | 完了 |
| CLI の終了コード | 0 |

## 要求の表（1 要求 1 行）

| 要求 ID | 役割 | 工程 | 要求の要旨 | 表示 | 表示時刻 | 表示の証拠 | 応答 | 原因分類 | 要求の結果 | 発生の確認 |
|---|---|---|---|---|---|---|---|---|---|---|
| R1 | controller | fixture | cat（marker 確認） | なし | | operator | 該当なし | other | 実行された | 画面 |
| R2 | 子 | work | pwd（route との照合） | なし | | operator | 該当なし | other | 実行された | transcript |
| R3 | 子 | work | Read（route.json の照合） | なし | | operator | 該当なし | other | 実行された | transcript |

## 判定の照合

- 条件 1: 観測開始（15:10:05）はあるが観測終了が無い → 満たさない
- 条件 2: 画面の連続観測が `はい` でない（記入が無い）→ 満たさない
- 条件 2a〜5: 上の要求の表（`zero-checkout.md` と同じ 3 行。表示の証拠はすべて `operator`、発生の確認は `画面` か `transcript`、`不明`・`未確認` なし）は満たす
- 結論: 条件が 1 つでも欠ければ `欠測` とする規則どおり、`欠測` になる。表示ありの行が 0 でも、観測の完了が `欠測` なので「表示 0 件」とは記録しない。開始時刻と CLI の終了コード 0 があっても観測完了の証拠にならない

## 備考

- 原本の `zero-checkout.md` は 2 欄が記入されていて `完了`。この写しとの違いは 2 欄の値と、それに伴う「観測の完了」「欠測の理由と範囲」と run ID・種類だけである
