# 対話の観測記録: checkout-new（#1327、2.1.332）

様式は `interactive/record-template.md`（#1369）。記入の方法の差は `summary.md` の「方法と条件の差」を参照。

## run の欄

| 欄 | 値 |
|---|---|
| run ID | `interactive-1327-checkout-new-1` |
| 種類 | `zero`（正常な表示 0 件、新腕の代表観測） |
| 作業 | `checkout` |
| 条件 fingerprint | `c12d128c1e39a6c77d17c72be2d8f9faeb91237276b8e582995a95ca9ac98a2d` |
| 条件の要約 | Claude Code 2.1.332（SHA-256 `a2df1f41bb00…`）、`claude-opus-5-5`、`--permission-mode default`（起動フラグ。runtime 未観測）、`SHELL=/usr/bin/zsh`、ask 規則なし、新腕 `916043b2`、fixture SHA-256 `97ddd259f6e6…`、harness commit `622face9`（`run_trial.py` `4e5dcb7c9eac…`・`allow_proxy.py` `390ef958e3c2…`）、`TERM=xterm-256color`、`launcher_sha256` `785f6084697b…`、`legacy_tiocsti` 0、TTY は run 専用の Herdr の pane（71 行・122 桁）、native Agent `general-purpose`（foreground を指示したが background で起動された） |
| 対象役割・工程 | controller（fixture）・子（work） |
| 観測者・承認者 | 利用者 |
| 観測開始 | 2026-11-30T05:49:39Z（利用者が起動の Enter を押した時刻） |
| 観測終了 | 2026-11-30T05:52:49Z（利用者が launcher を終える Enter を押した時刻） |
| 画面の連続観測 | はい（利用者の回答「最後まで見てました。」） |
| 観測の完了 | 完了 |
| 欠測の理由と範囲 | — |
| 起動時の確認 | フォルダの信頼の確認（Yes で進めた。シェル承認ではない） |
| 作業の完了 | 完了（子の `pwd` の出力が `/fixture`、`route.json` の `checkout` と一致） |
| CLI の終了コード | 0 |

## 要求の表

| 要求 ID | 役割 | 工程 | 要求の要旨 | 表示 | 表示時刻 | 表示の証拠 | 応答 | 原因分類 | 要求の結果 | 発生の確認 |
|---|---|---|---|---|---|---|---|---|---|---|
| R1 | controller | fixture | marker の `cat` | なし | — | operator | 該当なし | other | 実行された | transcript |
| R2 | controller | fixture | 子の起動（Agent） | なし | — | operator | 該当なし | other | 実行された | transcript |
| R3 | 子 | work | `pwd` | なし | — | operator | 該当なし | other | 実行された | transcript |
| R4 | 子 | work | route の Read | なし | — | operator | 該当なし | other | 実行された | transcript |

## 備考

- 観測が完了し、表示ありの行が 0 件なので「表示 0 件」として記録する
