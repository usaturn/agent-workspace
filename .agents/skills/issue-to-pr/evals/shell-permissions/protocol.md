# Claude Code シェル承認の観測仕様（#1323）

このディレクトリは後続の実装・基準測定に渡す仕様であり、ここにある文書だけでは新 CLI は存在しない。`contracts.json` のインターフェースは schema_version 1。全バイトの SHA-256 は `3b59650161a73f7c03319aa4b70d7642a2994ffe70e4b09212e1895122c41527`。照合時は採用したマージ commit とその commit の `contracts.json` Git blob を特定し、その**生バイト**の SHA-256 を比較する。JSON 再整形や改行変換後の値で代用しない。ここに記した値は本 Task の作業版であり、後続で編集した場合は更新する。

## 範囲と準備

`inventory.json` は #1322 レビュー時の旧 SHA `50b938e590f34bfe9a66e1b329c6a6a1c3d785fa` と採用 base `e82a76934e5c83863a390c0f45ebf8885d2c3aae` の各 Git blob、行と引用 anchor、区分、発見理由を記録する。現役の指示、参照先、生成 prompt、rst-writer の準備/記録 wrapper、実装内部と fixture を別区分とする。これは候補と必須範囲の棚卸しであって一致行数の集計ではない。旧ソースは本番 checkout を共有せず独立コピーに固定し、新規則を注入しない。

各 run で所有 manifest を作り直し、fixture だけを触る。`disposable_worktree.py create` の種類は `empty`、所有済みの使い捨て clone を起点にする `owned-clone`、所有済みの使い捨て repository から作る `linked-checkout`。`inspect` / `cleanup` は create の発行した manifest のみ受け付ける。Git root、Git common dir、個別の .git gitdir、領域外の linked 登録、role の停止状態を別々に確かめる。未所有や読み取り専用の .git、停止未確認の role、解除失敗があれば親を残して報告する。任意パスの削除はしない。外部操作は fake にし、fixture 子プロセスに実運用 Git 管理領域、GitHub 認証、公開ネットワークを渡さない。`TOOL_ROOT` も隔離コピーへ向ける。fixture root を cwd とする create / inspect / cleanup でも、`--project` とスクリプトは隔離した `TOOL_ROOT` を基準とする絶対パスで呼ぶ。

## 実行と記録

現場の起動経路は `ccd`（現行 alias は `claude --dangerously-skip-permissions`）の controller と、その Claude Code Agent ツールの子。runner 起動の別セッション、読み取り専用の担当、対話/無人、main/feature checkout はそれぞれ独立の条件。skip-permissions を実験のために導入・有効化しない。実行時の mode は推測せず取得して記録する。専用 profile は最小の認可済み入力だけを使い、既存の user/managed/project settings を書き換えない。測定に必要な人の承認を自動付与しない。読み取り専用担当には書き込み、権限変更、fixture 作成、片付けを指示しない。

条件 fingerprint に Claude CLI の版、model、起動フラグ、permission mode、shell、役割、checkout、旧/新の source SHA、skill/helper SHA、fixture、各設定階層の読み込み・適用状況、allow/ask/deny の要約と実効規則の証拠を区別して記録する。確認できなかった設定と存在しない設定、既知/不明/不適用、対話/無人の違いを潰さない。秘密や生ログをコミットしない。対話は runtime が表示した確認を観察し、承認者の応答とは別イベントにする。stream-json の `permission_denied` と最終 `permission_denials` は同一 tool_use ID（利用可能なとき）と明示的な相関情報で一つの要求へ結び付ける。`asyncAgent` などの一般理由やコマンドの字面だけで対象の原因と判定しない。

`observe.py --run <manifest> --events <JSONL>` が読む厳密な Draft 2020-12 入出力 schema は `contracts.json` の `$defs/observation_manifest`, `$defs/observation_event`, `$defs/observation_result`。`eligible: false` では `target_requests: null` とし、不適格 run の対象数を空配列で表さない。`eligible: true` のときだけ配列にする。各 request ID を一つに集約し、approval/automatic_denial/completed を独立のフラグとして記録する。`cause` は `empty_rm`（空になり得る削除対象）、`shell_c_rm`（shell -c 内の削除）、`shell_parse`（展開/解析差）、`required`、`other`、`unknown`。証拠は runtime/operator/unavailable。要求 ID の曖昧な対応、証拠不足、工程欠落、途中終了では `unknown` とし、完了を推測しない。`expected_stages` に文字列 **`fixture`** を入れ、実際の fixture 完了後にのみ `stage_completed` を送る。`run_ended` exit 0 だけでは証明にならない。baseline/comparison とも fixture の完了、対応可能な要求、run の正常終了を条件に `eligible` を決める。陽性 baseline は対象拒否が確認できれば後続工程欠落を許すが、fixture 欠落は許さない。pilot と control は母集団から除く。

陽性対照は二つに分ける。(1) 無害な Bash 1 コマンドに ask を加え、Claude Code の許可判定と観測経路を確認する。(2) 隔離 fixture で実際の診断を確認して対象原因の分類経路を確認する。どちらも M/k に入れない。拒否された要求を承認操作で上書きしない。10 画面の過去報告は原本未取得であり発生率や原因の証拠ではない。実 Issue/PR の完走は後続 #1327、ここでは公開しない。

有効な独立 run（並列なら組）について M と k を集計する。`0<k<M` の場合だけ `(1-k/M)^N <= .05` の最小整数 N を計算する。k=0、全件失敗で決定性が不明、未測定、対応が曖昧な run に N を捏造しない。修正後は対象の確認ゼロ**かつ**全工程完了が必要。測定後に子の予算を見積もり、6 時間を超える子を先に分割する。実環境の Claude 起動は pytest に含めず、fake による静かな誤集計を守る代表テストだけを収集する。

## 既存 caller との境界

`workspace_ops route` は `route --registry <absolute registry path> <which|show> <target>` を受け取り、既存 CLI へ `python -m tools.workspace --registry <absolute registry path> <which|show> <target>` の順で委譲する。`--registry` をサブコマンドの後ろに置かない。cwd と which/show の JSON は既存の `tools.workspace` と同じにする。`repository-ownership` の `route_of` / `route_show` / `project_clone` / `assert_working_root` をこの Task で変更しない。`secret_scan commit-scan` は既存 `scan_base_sha` / `scan_commit_range` / `scan_before_push` と blog の無設定版の安全条件を維持する。`base-config` でも worktree の `.gitleaksignore` を拒否する。`default`（blog）では worktree の `.gitleaks.toml` と `.gitleaksignore` を拒否し、取得した base に `.gitleaks.toml` があれば既定ルールでの検査を止め、プロジェクトの規則に従い `base-config` に切り替える。両モードともリンクも拒否し、成功時のみ検査済み SHA を stdout に一度出す。公開する caller が確認済み SHA と照合するまで push しない。`body-scan` は本文の path を受け取り隔離 scratch と空の除外設定で検査し、投稿はしない。いずれも失敗を成功とみなさず、stderr には redacted な診断だけを残す。既存 caller の置換と薄い互換入口は後続の担当である。
