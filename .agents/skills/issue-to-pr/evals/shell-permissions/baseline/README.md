# 修正前の計測状況（2026-11-23）

状態: **正式な基準発生率・必要試行数は未確定**。[通常起動での修正前の観測](normal-launch-observations.md) に、承認を維持した条件で取得した対話・無人の証拠と欠測を記録した。以下はそれ以前の起動確認と陽性対照であり、現場での実効設定や対象 3 種の発生率を示すものではない。

## 根拠と条件

- 過去の報告: 親 #1322 の概要にある画面 10 件と、#1308 の公開実行記録（マージ済み、ただし承認要求の件数は記録されていない）。画面の原本と当時の CLI セッションは現環境で未取得。10 件を実測の集計に入れない。利用者の回答から、controller の起動は `ccd`、子は Claude Code の `Agent` ツール経由。旧版 `.devcontainer/zshrc.txt` の alias は起動オプションによる permission mode の指定を持つ。表示される組み込み警告の有無はそれだけから判断しない。
- 試行で参照した旧ソース: `50b938e590f34bfe9a66e1b329c6a6a1c3d785fa` を `git archive` で展開した読み取り専用の `/old-source`。実リポジトリの `.git` は渡さない。この試行に業務用 helper の実行は含まれず、工程完了の証拠はない。旧設定ファイルは同じコピーの `.claude/` を参照。GitHub 資格情報なし、fixture 内の `gh` は外部に送信しないスタブ。モデル認証だけは既存の認可済み Claude Code の認証を読み取り専用で渡し、認証値を結果には記録しない。実行ファイルは Claude Code 2.1.330、シェル指定 `/usr/bin/zsh`、OS の名前空間で実ファイルと分離、専用 profile・独立 fixture、共有評価ロック `issue-1322-claude-eval.lock` を保持した。
- 設定の観測: 旧 project 設定に `permissions` 節なし、旧 local 設定に allow 2 件（ask/deny なし）。通常の利用者プロファイルは接続認証以外を取り込まず、当時の user 設定を再現していない。ローカルの managed 設定ファイル候補は未発見、遠隔管理の実効値・規則ごとの採用順は未確認。無人の陽性対照だけ、無害な 1 コマンドに明示の `ask` を足した（許可を追加していない）。

## 陽性対照と起動確認

| 条件 | 観測 | 基準計測への採否 |
|---|---|---|
| 実 Claude Code `--print --verbose --output-format stream-json --max-turns 5 --tools Bash,Agent --permission-prompts none`、専用設定で `Bash(echo BASELINE_1323_AGENT)` に `ask` | `default` mode（init 実測）。controller の `Agent` の ID が、子の Bash イベントの親 ID。Bash の ID が自動拒否と最終 `permission_denials` で一致。自動拒否理由の種類は `asyncAgent`。プロセス終了 0、runtime 結果は `is_error: false`。検査対象の診断理由までは証明していない | 陽性対照のみ。`agent-control.json` に証拠の有無を記録 |
| `ccd` と同じ起動オプションの対話 PTY、ツールを Bash/Agent に限定 | 初回の外観選択を済ませた後、専用 profile の `Security notes` と `Press Enter to continue` を表示。承認・同意は入力せず、観測の期限でプロセスを終了（観測ラッパー終了 124）。Bash 未実行、工程未完了 | 未計測。通常の `ccd` 条件に一致した診断・要求数を観測できていない |

先行 pilot（Ollama 経由の default/無人）は、明示 `ask` の `echo` と shell 内の削除の診断候補で同じ `asyncAgent` の理由。後者が組み込みの安全検査だったという証拠は得られなかった。この結果も対象発生率には使わない。`0` 件とも判断しない。

## 試行数・後続作業

有効な独立試行の `M`、対象要求があった試行数 `k`、必要な `N` は未確定。陽性対照と起動確認は M に足さない。.agents/issue-format.md §3 に従い、同一条件の独立試行（並列では組）と工程完了・原因の証拠を揃えてから計算する。#1324–#1326 の実装範囲は変更しない。#1327 の試行予算と各子の 6 時間以内の再見積もりは正式な基準値を得た時点で判断し、必要なら着手前に再分割する。

専用の評価プロファイルの初回設定は完了し、権限確認を維持した通常起動で観測を続けた。残っている計測条件と欠測の理由は[通常起動での修正前の観測](normal-launch-observations.md)を参照。比較試行に実 GitHub の Issue/PR を使わず、実運用の完走観測は別途認可された #1327 の作業とする。
