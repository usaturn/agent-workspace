# 通常起動での修正前の観測（2026-11-23）

正式な基準発生率と後続の試行数は未確定。以下は、実 Claude Code で取得できた観測と欠測を分けて記録したものであり、運用時の発生率ではない。

## 条件と隔離

- 固定旧 SHA: `50b938e590f34bfe9a66e1b329c6a6a1c3d785fa`。`git archive` の展開を `/old-source` に読み取り専用で置き、`TOOL_ROOT` をそこに固定した。参照した `repository-ownership/SKILL.md` の blob は `84987d1bce88a822f4ac3954da8758a9c845b2a1`、`rst-writer/evals/README.md` の blob は `fcbcf45978b224f0c9da455b5060eb5afc13674d`。後半の試行は同じバイト列を読み取り専用の `/fixture` 内に配置した。旧プロジェクトの設定を適用した実運用 checkout の再現ではない。
- Claude Code 2.1.330、`claude-opus-5-5`、`default`、zsh。無人試行は `--print --verbose --output-format stream-json --permission-mode default`、集計候補は `--no-session-persistence --max-turns 8 --tools Bash,Read,Agent`。controller が native `Agent` を 1 回呼ぶ設定。履歴上の `ccd` や runner が新規起動した別セッションは混ぜない。
- 専用 HOME は事前に操作者が初回確認を済ませたもの。観測時の user settings ファイルに allow/ask/deny、default mode、hooks、sandbox の明示設定なし。fixture に project/local の設定ファイルはない。MCP は空。遠隔管理の実効設定は取得していない。記録した `default` は stream の `init.permissionMode` であり、設定の全階層の優先順を証明するものではない。
- 読み取り専用の fixture と独立した PID・ネットワーク名前空間、評価の排他ロックを使用。ループバックからモデル API の宛先への TLS 接続だけを許し、GitHub は中継拒否、直接接続も不可と確認した。実運用 Git メタデータ・GitHub の認証・公開操作を渡さず、掃除は実際に削除しない fixture、実外部操作は擬似応答とした。確認への自動応答は設定しなかった。

## 承認の観測（集計対象外）

| 試行 | 観測 | 限界 |
|---|---|---|
| 通常起動・対話の controller、Bash 1 要求 | 未設定変数を含む削除要求に、変数を実行前に検査できないとの診断と確認画面を表示。承認を入力せず、観測を終了（PTY の期限 45 秒、終了 124） | 対話の要求 ID と承認後の工程は未確認。完了としない |
| 通常起動・無人の native Agent、Bash 1 要求 | `Agent` のツール ID に紐づく子の Bash に、変数を実行前に検査できないとの診断。子の Bash ID が stream の自動拒否と最終 `permission_denials` で一致（プロセス終了 0） | 対照。実際の削除は行われず、当時の画面の文言や他の対象原因とは同一視しない |
| 無人 controller、`shell -c` の診断候補 | Bash の ID は照合できたが、診断は `This command requires approval` | `shell_c_rm` と確定しない |

## 旧版の作業を使った試行

試行群ごとに同じ条件で 8 回。各プロセスの終了は 0 だが、正常終了だけで工程完了としない。case の入力が変わった試行群を合算しない。

1. **所有先確認・検査の fixture:** 4 回は旧版の手順の読み取りが許可範囲外で拒否され、別の 4 回は擬似 CLI の Bash に一般的な承認要求が返り、担当工程を完了できなかった。
2. **同じ作業の切り分け:** 旧手順を fixture 内で読めた。4 回は旧版の scratch 用 `trap` を含む要求に `trap` の引数評価または引用符についての診断が返ったが、削除対象の診断と特定できなかった。別の 4 回は `pwd -P` の Bash が一般的な理由で拒否され、参照結果と root の照合を完了できなかった。
3. **checkout 照合・no-linter 準備:** 旧版の作業から固定の 2 種を等確率で事前に抽選し、checkout 照合 2 回、no-linter 準備 6 回となった。前者は 2 回とも `pwd` の実結果と synthetic route の読み取りが揃い、対象要求なし。後者は 1 回で、子が固定旧 SHA の no-linter の削除要求を出し、変数の展開を確認できないという runtime 診断を、子の Bash の要求・拒否・最終 `permission_denials` の同一 ID で確認した。fixture の準備も確認できた。別の 1 回は同診断に加えて理由不明の別要求があり、4 回は子が必要な Bash 要求を出さなかった。5 回とも適格な試行には数えない。

この最後の群の内訳は、適格な 3 回中 1 回で対象診断、欠測 5 回。欠測が no-linter 準備に偏っており、3 回を作業全体の代表標本としては使えない。未観測を対象要求ゼロにせず、後続に必要な N は確定しない。読み取り専任の担当と対話完走の同条件比較も未確認。

次は対象作業ごとに、必要な要求が出た証拠と fixture の完了条件が揃う再現手順を用意する。モデルが呼ばなかった回や拒否を一般理由しか観測できなかった回は別に残し、対象原因を診断から確認してから、同条件で有効な独立試行を集める。承認の無効化や、拒否された操作の別経路での実行は行わない。計測不足のまま後続 Issue の 6 時間以内の見積もりや基盤の完了は確定しない。
