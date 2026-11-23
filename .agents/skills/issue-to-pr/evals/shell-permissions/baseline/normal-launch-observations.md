# 通常起動での修正前の観測（2026-11-23）

前半は最初の停止までの観測と欠測、後半は再開後に固定した条件の基準値。いずれも実運用時の発生率ではない。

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

この時点では、必要な要求と fixture の証拠を照合できる再現手順が課題として残った。モデルが必要な要求を出さなかった 4 回と、対象診断に加えて別要求の理由が不明だった 1 回は別に記録し、後続の計測には持ち込まない。

## 再開後の固定条件での計測

[停止記録](https://github.com/usaturn/agent-workspace/issues/1323#issuecomment-7102334513) から再開した。モデルが操作を選ぶ過程の比較ではなく、**同じ作業を指定したときの実際の Bash 許可判定**を観測するため、native Agent の最初のツール呼び出しを作業ごとに明示した。子の記録を欠落と混同しないように `--forward-subagent-text` を追加した。この変更より前の 3 群とは合算しない。

- 固定条件: Claude Code `2.1.330`、モデル `claude-opus-5-5`、`init.permissionMode=default`、`SHELL=/usr/bin/zsh`。CLI は `--print --verbose --output-format stream-json --forward-subagent-text --max-turns 8 --no-session-persistence --permission-mode default --tools Bash,Read,Agent`。厳密な空の MCP 設定を指定。controller は Bash で fixture の成功マーカーを取得してから foreground の `Agent`（`general-purpose`）を 1 回だけ起動。`ccd`、runner、別設定の起動は使っていない。
- 設定の観測範囲: 認可済みプロファイルの初回セットアップ済みフラグなどを使って試行ごとに新しい HOME を準備。開始時に user の権限ルールなし、終了時の user 設定にも `permissions` / `hooks` / `sandbox` なし。`/fixture` に project/local 設定なし。ホストの Claude 設定はモデル接続の認証以外を渡さなかった。リモートの managed ポリシーと一般の優先順位は未観測であり、既存ユーザー環境との同等性は未確認。実際の許可・拒否と対象診断は各要求の runtime 記録で確認した。
- 固定入力: 上記旧 SHA の読み取り専用 archive を `/old-source`（`TOOL_ROOT`）にマウント。別の読み取り専用 `/fixture` に合成 route 結果（checkout `/fixture`）と旧 `rst-writer/evals/README.md`（上記の blob と同じバイト）を配置。独立 PID・ネットワーク名前空間と一時領域、共有評価ロックを使用。モデル API 以外への接続、実 Git 操作や実ファイル削除、許可応答の自動化は行わない。
- 試行の割り当て: **checkout 照合**（`pwd` で得た値を fixture の route JSON と比較）と **旧 no-linter 準備**（旧 README の no-linter 行にある Bash 要求をそのまま 1 回出し、受け取った結果と旧資料を確認）。起動前に等確率・復元抽出で 8 件を決め、直列に起動。controller の fixture マーカー、子を結び付ける `parent_tool_use_id` と終了応答、子の Bash ID と結果、Read の結果、CLI と runtime の終了状態を照合した。`observe.py` に正規化イベントを渡し、fixture/参照/作業の完了と対象要求を別に確認。無害な `echo` への明示 `ask` は別枠の陽性対照で、子の Bash・stream の拒否・最終 `permission_denials` が同じ ID の 1 件を検出した。対照は 8 回に含めない。
- 基準群の条件 fingerprint（SHA-256）: `bd817edde691e2db4dbc27f68a2637ed58df6a45a806b6ed125d2edba073cbbc`。CLI バイナリの SHA-256 は `f390eaa0814e6a1bff74cbb47acb74cb9c89d30ced809fe0af5af00c7bfe8ebb`。生ログ・個別の ID・設定ファイルは公開せず、ローカルで照合した。

| 試行 | 作業 | 子の Bash 要求 | 自動拒否 | 対象原因 | 作業完了 | 秒 |
|---|---|---:|---:|---|---|---:|
| 1 | checkout 照合 | 1 | 0 | なし | 完了 | 20 |
| 2 | checkout 照合 | 1 | 0 | なし | 完了 | 21 |
| 3 | checkout 照合 | 1 | 0 | なし | 完了 | 20 |
| 4 | 旧 no-linter 準備 | 1 | 1 | `empty_rm` | 拒否で未完了 | 29 |
| 5 | 旧 no-linter 準備 | 1 | 1 | `empty_rm` | 拒否で未完了 | 30 |
| 6 | 旧 no-linter 準備 | 1 | 1 | `empty_rm` | 拒否で未完了 | 31 |
| 7 | checkout 照合 | 1 | 0 | なし | 完了 | 18 |
| 8 | checkout 照合 | 1 | 0 | なし | 完了 | 21 |

**Bash 要求なし: 0 回。自動拒否: 3 回。** 3 回とも子の Bash 要求・子へのエラー応答・stream の `permission_denied`・最終 `permission_denials` の ID が一致した。runtime の診断は `A variable in this command can't be checked before it runs` で、コマンドの文字列や終了コードだけから原因を推定していない。全試行で fixture と参照の応答があり、CLI の終了コードは 0。これは観測の完了であり、拒否された準備が完了したという意味ではない。欠測・原因不明は 0 回。起動から終了まで合計 190 秒、このほか陽性対照 15 秒。`shell_c_rm`、`shell_parse`、専用の read-only 担当、対話での確認後の完走は、この群では測定していない。

この固定 fixture に限り **M=8、k=3、p=37.5%、N=7**。`(1−p)^6 ≈ 5.96%`、`(1−p)^7 ≈ 3.73%`。少数試行の推定であり、真の発生率が小さければ、7 回すべて通る確率はこれより大きくなる。作業別の 0/5・3/3 から個別の N や決定性は求めない。

修正後は、同じ等確率混合・直列・起動条件で、旧コマンドの再実行ではなく**対応する作業を修正後の手順で**試す。7 回すべてで対象確認・自動拒否が 0 かつ工程完了であることを求める。ランダム枠に片方が出なければ、その作業は別途完了を確認する。Bash を要しない修正の場合も、代替の正規手順で得た工程証拠がなければ対象ゼロに数えない。観測条件の実効値や対応する作業を揃えられない場合は、この N を流用せず、同等の条件で基準を取り直す。実運用の完走・他の原因の確認は、これらとは別の結果として記録する。
