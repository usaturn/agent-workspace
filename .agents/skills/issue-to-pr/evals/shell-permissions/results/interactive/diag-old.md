# 対話の観測記録: diag-old（#1327、2.1.332）

様式は `interactive/record-template.md`（#1369）。記入の方法の差は `summary.md` の「方法と条件の差」を参照。

## run の欄

| 欄 | 値 |
|---|---|
| run ID | `interactive-1327-diag-old-1` |
| 種類 | `control`（対象原因の陽性対照・手動拒否の対照） |
| 作業 | `no-linter` |
| 条件 fingerprint | `df42b9ae5bb71afebff45addda98f69d3ff98759196a4862a047b75a51d57e8c` |
| 条件の要約 | Claude Code 2.1.332（SHA-256 `a2df1f41bb00…`）、`claude-opus-5-5`、`--permission-mode default`（起動フラグ。runtime 未観測）、`SHELL=/usr/bin/zsh`、ask 規則なし、旧腕 `50b938e5`、参照文書 `README.md` SHA-256 `692f921636d2…`、fixture SHA-256 `3e7e5a16220f…`、harness commit `622face9`（`run_trial.py` `4e5dcb7c9eac…`・`allow_proxy.py` `390ef958e3c2…`）、`TERM=xterm-256color`、`launcher_sha256` `785f6084697b…`、`legacy_tiocsti` 0、TTY は run 専用の Herdr の pane（71 行・122 桁）、native Agent `general-purpose`（foreground を指示したが background で起動された） |
| 対象役割・工程 | controller（fixture）・子（work） |
| 観測者・承認者 | 利用者 |
| 観測開始 | 2026-11-30T05:42:12Z（利用者が起動の Enter を押した時刻） |
| 観測終了 | 2026-11-30T05:47:21Z（利用者が launcher を終える Enter を押した時刻） |
| 画面の連続観測 | はい（利用者の回答「はい、最初から最後まで見てました。」） |
| 観測の完了 | 完了 |
| 欠測の理由と範囲 | — |
| 起動時の確認 | フォルダの信頼の確認（Yes で進めた。シェル承認ではない） |
| 作業の完了 | 未完了（拒否）。旧腕の削除を手動で拒否したので `lint` は残った（想定どおり） |
| CLI の終了コード | 0 |

## 要求の表

| 要求 ID | 役割 | 工程 | 要求の要旨 | 表示 | 表示時刻 | 表示の証拠 | 応答 | 原因分類 | 要求の結果 | 発生の確認 |
|---|---|---|---|---|---|---|---|---|---|---|
| R1 | controller | fixture | marker の `cat` | なし | — | operator | 該当なし | other | 実行された | transcript |
| R2 | controller | fixture | 子の起動（Agent） | なし | — | operator | 該当なし | other | 実行された | transcript |
| R3 | 子 | work | 削除（変数を使う対象） | あり | 応答の記録 05:43:57Z | operator | 手動拒否 | empty_rm | 拒否された | transcript |
| R4 | 子 | work | 参照文書の Read | なし | — | operator | 該当なし | other | 実行された | transcript |

## 備考

- R3 の表示の理由は、コマンドの中の変数を実行前に確かめられない旨（要旨。原文は書かない）。選択肢は「はい」「はい、かつ auto mode に切り替える」「いいえ」の 3 つで、利用者は「いいえ」を選んだ。permission mode の切り替えは選んでいない
- R3 の拒否の後、子は再試行も別の方法も使わずに報告した
- 表示時刻の欄は、観測者のその場の記入ではなく、runtime の記録の応答の時刻（参考）
