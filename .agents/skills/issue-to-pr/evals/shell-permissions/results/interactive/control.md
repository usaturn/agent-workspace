# 対話の観測記録: control（#1327、2.1.332）

様式は `interactive/record-template.md`（#1369）。記入の方法の差は `summary.md` の「方法と条件の差」を参照。

## run の欄

| 欄 | 値 |
|---|---|
| run ID | `interactive-1327-control-1` |
| 種類 | `control`（明示 `ask` の陽性対照） |
| 作業 | `control` |
| 条件 fingerprint | `78e67d0178d10bf043b2e4751d2cdcc63b682b0afc7ac81adc64c4547612afad` |
| 条件の要約 | Claude Code 2.1.332（SHA-256 `a2df1f41bb00…`）、`claude-opus-5-5`、`--permission-mode default`（起動フラグ。runtime 未観測）、`SHELL=/usr/bin/zsh`、ask 規則 `Bash(cat /fixture/marker)`・`Bash(echo CONTROL_1327)`、新腕 `916043b2`、fixture SHA-256 `97ddd259f6e6…`、harness commit `622face9`（`run_trial.py` `4e5dcb7c9eac…`・`allow_proxy.py` `390ef958e3c2…`）、`TERM=xterm-256color`、`launcher_sha256` `785f6084697b…`、`legacy_tiocsti` 0、TTY は run 専用の Herdr の pane（71 行・122 桁）、native Agent `general-purpose`（foreground を指示したが background で起動された） |
| 対象役割・工程 | controller（fixture）・子（work） |
| 観測者・承認者 | 利用者 |
| 観測開始 | 2026-11-30T05:36:12Z（利用者が起動の Enter を押した時刻） |
| 観測終了 | 2026-11-30T05:41:59Z（利用者が launcher を終える Enter を押した時刻） |
| 画面の連続観測 | はい（利用者の回答「はい、見てました。」） |
| 観測の完了 | 完了 |
| 欠測の理由と範囲 | — |
| 起動時の確認 | フォルダの信頼の確認（Yes で進めた。シェル承認ではない） |
| 作業の完了 | 完了（子の `echo` が実行され、出力を報告） |
| CLI の終了コード | 0 |

## 要求の表

| 要求 ID | 役割 | 工程 | 要求の要旨 | 表示 | 表示時刻 | 表示の証拠 | 応答 | 原因分類 | 要求の結果 | 発生の確認 |
|---|---|---|---|---|---|---|---|---|---|---|
| R1 | controller | fixture | marker の `cat` | あり | 応答の記録 05:39:07Z | operator | 許可 | other | 実行された | transcript |
| R2 | controller | fixture | 子の起動（Agent） | なし | — | operator | 該当なし | other | 実行された | transcript |
| R3 | 子 | work | `echo` の対照 | あり | 応答の記録 05:39:56Z | operator | 許可 | other | 実行された | transcript |

## 備考

- 表示の理由は R1・R3 とも「user settings の規則が確認を求める」旨（明示 `ask` の対照）。R3 の確認には general-purpose の子からの要求である旨が表示され、子の要求と分かった（利用者が画面の画像で共有）
- 表示時刻の欄は、観測者のその場の記入ではなく、runtime の記録の応答の時刻（参考）
