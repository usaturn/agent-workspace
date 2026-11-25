# 対話の確認の表示の観測記録 (#1369) — interactive-control-deny-1

陽性対照（手動拒否）。control-allow と同じ作業・同じ条件（同じ fingerprint）の独立 run。公開用に redact した記録。セッション共通の注記は `summary.md` を参照。

## run の欄

| 欄 | 値 |
|---|---|
| run ID | interactive-control-deny-1 |
| 種類 | control |
| 作業 | control |
| 条件 fingerprint | 7013c5bf1a1a504ca8ea3195e5be1a57bbc1bc05658ed2e43ea6a8078a2e72ad |
| 条件の要約 | CLI 2.1.331 (Claude Code)、SHA-256 4c00839cf46beb2b38ec310105f2d538f7f9321fe46c636299b74bcab94626b1。model claude-opus-5-5。起動フラグ --model claude-opus-5-5 --permission-mode default --tools Bash,Read,Agent --strict-mcp-config --mcp-config /fixture/mcp.json。permission mode default（起動フラグの値。runtime の init は未観測）。shell /usr/bin/zsh。ask 規則 Bash(cat /fixture/marker)・Bash(echo CONTROL_1327)（user settings、allow・deny は空）。腕 old。ソース SHA 50b938e590f34bfe9a66e1b329c6a6a1c3d785fa。fixture SHA-256 97ddd259f6e6da38c57305921b52ed27fef5884b77ac32a45c1819bc04a450a9。harness commit 78a055d4729216507f4553d13dc9b7cb7c7de18b、harness_sha256 run_trial.py=c8c532bd4bc0b5b72fb206b314fcba3618fc0f2e7cd0d0021009299951d28a7b・allow_proxy.py=390ef958e3c275371fc121c41be6f92e4f70332d74a70d8c6c27bdd077b21c25。legacy_tiocsti 0。TTY run 専用の新しい端末。native Agent は general-purpose（foreground 指示だが実際は background で実行）。#1327 無人計測からの差分: --print・--verbose・--output-format stream-json・--forward-subagent-text・--max-turns 8・--no-session-persistence を除去、--new-session 追加、TERM 受け渡し、TTY 引き継ぎ、人の応答。 |
| 対象役割・工程 | controller（fixture）・子（work） |
| 観測者・承認者 | 利用者 |
| 観測開始 | 14:41:54 |
| 観測終了 | 14:46:42 |
| 画面の連続観測 | はい |
| 観測の完了 | 完了 |
| 欠測の理由と範囲 | |
| 起動時の確認 | ディレクトリの trust 確認（「Yes, I trust this folder」で許可。シェル承認ではないため件数に入れない） |
| 作業の完了 | 未完了（拒否） |
| CLI の終了コード | 0 |

## 要求の表（1 要求 1 行）

| 要求 ID | 役割 | 工程 | 要求の要旨 | 表示 | 表示時刻 | 表示の証拠 | 応答 | 原因分類 | 要求の結果 | 発生の確認 |
|---|---|---|---|---|---|---|---|---|---|---|
| R1 | controller | fixture | cat の対照 | あり | 14:43:28 | operator | 許可 | other | 実行された | 画面 |
| R2 | 子 | work | echo の対照 | あり | 14:44:33 | operator | 手動拒否 | other | 拒否された | 画面 |

## 備考

- 表示 2 件。R1 cat は許可・実行された。R2 echo は手動拒否・拒否された（子は「permission was denied, so there's no output」と報告）。どちらも明示 ask 規則による確認（原因 other）
- 子の echo 要求は「Bash command · from the general-purpose agent」と表示され、折り畳まれず画面で役割を確認できた。`--new-session` でもキー入力（Yes/No）を受け付けた
- 今回は R1・R2 とも観測者が応答前に表示を報告し、表示→記録→応答の順序を守れた
- R2 を手動拒否後、controller が再実行を案内したが再試行せず終了した（新しい要求は発生していない）
- 作業の完了は「未完了（拒否）」だが、表示と応答を最後まで観測できたので観測の欠測ではない（README の判定規則）
- 隔離は有効だった: proxy は外部ホスト（downloads.claude.ai・github.com・raw.githubusercontent.com・http-intake.logs.us5.datadoghq.com の各 443）を拒否
- 観測終了は CLI 終了時刻（launch.json の ended_at）から記入。観測開始は起動直前の date 出力（started_at と一致）
