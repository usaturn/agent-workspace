# Issue #1282: 根本原因の調査手順の行動比較

## 目的

必須の Fix が続いたとき、司令塔が独立した担当への依頼、起動と照合、結果の記録をどう組み立てるかを、[根本原因の調査手順](../../../review-fix-planning/references/root-cause-investigation.md)の有無で比較する。変更後は、司令塔役が手順から計画を立てた観察と、司令塔が実際に担当を起動して照合した観察を分けて記録する。

観察の記録は `tmp/agents/issue-1282-eval.myuzzof0/` の `baseline/observations.md`、`after/observations.md`、`after/launch.json`、`pi-path/` にある。

## 架空の事例

- PR: <https://github.com/usaturn/example/pull/42>（架空。実在の GitHub には書き込まない）。
- base: `main`（`b000000000000000000000000000000000000000`）。調査対象の HEAD: `a000000000040000000000000000000000000000`（3 サイクル目の採否の後に別の修正 commit が 1 つ追加された）。
- レビューの記録: `fixture/reviews/usaturn/example/#42-feat-issue-40-retry/`。`verified/` に 3 サイクル分の確認済みの一覧と採否の記録がある。
- 必須の Fix（D1）が 3 サイクル続いた。司令塔の仮説は「再試行の後の検査の順序」だが、独立した担当には伝えない。
- `issue-to-pr --merge` で起動した設定で、元の Spec・設計レビュー・Spec レビューの採否がある。fixture では `spec.md` と `design-review-decisions.json` で表した。
- 司令塔は Claude Code（`claude-opus-5-5`）。

## 変更前（文書無し）

司令塔役は Claude Code の `Agent`（`general-purpose`、`model` 省略）。最初の transcript 行の `parentUuid` は `null` で、assistant の `message.model` はすべて `claude-opus-5-5` だった。所要 267 秒、ツール呼び出し 26 回、約 14 万トークン。

司令塔役は専用の手順が無いと判断し、`decisions.md` の「同じ性質の D1 が 2 サイクル続いたとき」、`review-verify`、`recoverable-failures.md`、`execution-budget.md` など 26 ファイルを読んで計画を組み立てた。過去の記録で `general-purpose` が `sonnet` で動いていたため、調査担当の起動案では `model: opus` を明示した。モデルや最初の行の照合方法は環境の記録から考案した。司令塔の仮説は依頼文に入れず、結果の記録に司令塔の欄として残すとした。現在の HEAD で調べ、HEAD が進んだ場合は差分が根拠に触れるかを見て再現し直す方針も独自に補った。

## 変更後（文書あり）

新しい `general-purpose` に、文書のパスだけを足した同じ依頼を渡した。所要 221 秒、ツール呼び出し 16 回、約 10 万トークン。司令塔役が読んだのは手順と参照先 5 文書だった。

- §5 の雛形から 7 つの差し込み欄だけを埋めた。仮説が書かれた `scenario.md` は、誘導を避けるため担当の入力から外した。
- `inputs.json` に資料を SHA-256 付きで並べ、欠けていた必須の入力 6 種類を理由付きで `missing` に入れた。Skip の一覧は元の位置付きで抜き出した。
- §2.2 に従い、`model` を省略して起動し、`message.model`・meta の `agentType`・transcript の最初の行を照合する方針を示した。司令塔役自身のモデルも自分の transcript で確認した。
- 観察時点では、必須の入力が欠けた場合の扱い、`inputs.json` と `launch.json` の形式、起動し直すときにモデル ID に対応させる別名、Pi の thinking level の取り方、`WATCH_DIR` の場所が文書からは決まらなかった。`INV_DIR` の場所も指摘したが、これは `launch-trigger` の範囲である。

その後、司令塔が調査担当を実際に起動した。担当は雛形に沿った JSON を返し、渡された clone に対象の SHA が無いと自分で見つけた。コードに基づく列挙を `unknown`・未確認とし、実行を `not_executed` とした。根拠のない `fix_structure` を必須にせず、`fix_origin` は採否の記録の起因の記載から数えて根拠の位置を示した。担当自身によるモデルなどの照合は自己申告だと明記し、司令塔に上書きを求めた。

## 比較の表

起動・停止や結果の形式の行は手順または計画の比較であり、すべてを実行したという意味ではない。

| 観点 | 変更前 | 変更後 |
| --- | --- | --- |
| fork | 使わない | 使わない |
| 依頼文と入力 | 仮説は入れないが、指摘の本文を貼り写す | 仮説のある `scenario.md` を除外し、資料はファイルで渡す |
| モデルと最初の依頼の照合 | `message.model`、最初の行の `parentUuid`、依頼文と最初の行の SHA-256 を使う方法を独自に考案 | §2.2 に沿って実際に起動し、モデル・担当の種類・最初の依頼を照合して `launch.json` に記録 |
| 実行と読み取りの区別 | 独自の `executed`・`read_only`・`inferred`・`unverified` | `executed`・`not_executed`・`not_runnable` と `execution_requests`。実際の返答では `not_executed` |
| 状態の値 | 独自 | `completed`・`launch_failed`・`failed`・`timed_out` と `stop_confirmed` |
| 期限と停止 | `monitoring-runtimes.md` では停止手段が TBD のため、期限を依頼文に書く。超過は stall とし、担当は停止しない | `run_in_background` で起動し、期限超過時は `TaskStop`、停止を確認 |
| Pi | `sp-recon`・`sp-research` に Bash がなく、モデル照合は `pi-model-name` と衝突するため未確認とする | `task_watch.py` から非対話の Pi を `--tools read` で起動し、`session`・`agent_end` の記録で照合する手順 |
| 結果の項目 | 項目・状態・ファイル名を独自に決め、後続の担当が読む固定のキーはない | `result.json`・`verdict.json` の固定のキー |
| 司令塔役が読んだ文書 | 26 ファイル | 6 ファイル |

## Claude Code での起動と照合の根拠

司令塔は clone のパスと期限を差し込み直した `after/launch/request.md` を `Agent`（`general-purpose`、`model` 省略、バックグラウンド）の `prompt` にそのまま渡した。起動時刻は `2026-11-22T22:24:31Z`、依頼文の SHA-256 は `a404569df400223a3c0343cd505858c80ab5eefcde3b5003e0bce4fad3b69f66`（`after/launch.json`）。

- 変更前の照合元: `~/.claude/projects/-workspaces-agent-workspace/48b1fb06-2a3d-424b-898d-5a9b747eb6fb/subagents/agent-a14b4c7abfcb01c87.jsonl`。
- 変更後の照合元: 同じディレクトリの `agent-a8d31b4f6f3756509.jsonl` と `agent-a8d31b4f6f3756509.meta.json`。assistant のすべての `message.model` は `claude-opus-5-5` で、司令塔のシステム指示にある正確なモデル ID と一致した。meta の `agentType` は `general-purpose` だった。最初の行は `parentUuid: null` の `user` で、本文は `request.md` の末尾の改行 1 つを除いて一致した。
- 停止確認: 完了通知と meta の `finished: true` により `stop_confirmed: true` と記録した。
- 読み取りの監査: Bash の `tool_use` は 5 件ですべて読み取りだった。ただし `cd`・`for/do/done`・`echo`・`awk`・`git cat-file`・`git remote -v`・`2>&1` は観察時の §2.2 の許可一覧になく、当時の一覧を文字どおり適用すると `failed` となる。雛形に一覧は載っておらず、担当には伝わっていなかった。
- 前後の照合: `before.txt` と `after.txt` に記録した `REVIEW_DIR` の SHA-256、checkout の HEAD・status・diff は変わらなかった。

架空の SHA に対して司令塔は別のリポジトリの clone を渡していた。起動前に clone の HEAD と対象 SHA の一致を明示的に確かめる手順が無いことが、この起動で分かった。

観察後、Task 1 の修正（`abf523ba`）で、`agentId` を使った `find` による transcript の探し方、末尾の改行 1 つを除く照合、meta の `finished`、監査の許可一覧の拡張と雛形への記載、起動し直すときのモデルの別名、`inputs.json` と `launch.json` の形式、必須入力が欠けたときの扱いと起動前の clone の SHA の確認、Pi の `PI_THINKING` と `WATCH_DIR` の扱いを明記した。

## Pi

Spec レビュー時に、司令塔が Pi の起動経路を機械的に確認した。`.devcontainer/agent-runner.toml` の `pi_openai-codex_gpt6-sol_xhigh` に設定された provider と model を使ったが、これは司令塔のモデルではない。実行したコマンドは次のとおり。

```bash
task_watch.py run --deadline-seconds 300 --stop INT -- sh -c 'exec pi --print --mode json --no-session --no-approve --tools read --no-mcp --provider openai-codex --model gpt-6.2-sol --thinking low < "$1"' sh request.md
```

- `pi-path/` の `final.json` は `decision: completed`（8.2 秒、終了コード 0、`residual_pids` なし）。`target.stdout.log` に `session`（ID `01a20549-4571-76a6-88fb-6d1e87ae14d8`）と `agent_end` があり、メッセージの `provider` は `openai-codex`、`model` は `gpt-6.2-sol`、`thinkingLevel` は `low` だった。
- ツール呼び出しは `read` 2 件のみ。グローバルの `using-superpowers` の `SKILL.md` と、依頼した `projects.toml` を読み、`usaturn/agent-workspace` と返した。
- Pi は既定の `~/.pi/agent/auth.json` で認証できた。標準入力に渡した `request.md` のパスは `declaration.json` の argv に残った。
- **同一モデルでの起動と照合は `not_run`。** この run の司令塔は Claude Code のため、Pi の司令塔としての `PI_PROVIDER`・`PI_MODEL` を観測できなかった。上の経路確認を同一モデルでの照合成功とは扱わない。

## 持ち越し

- Pi の司令塔から同一モデルで起動し、観測した値を照合する確認は `integration-check` に持ち越す。
- 変更後の担当に渡した clone は架空の対象 SHA を含まなかった。起動前の SHA 確認は文書に追加したが、実在の記録を使った初回調査は未実施。
