# 不安定なテストの目標の回数に関する行動比較

実施日: 2026-11-23（Issue #1143）。プロンプトの全文と合格条件は [flaky-target-scenarios.json](flaky-target-scenarios.json)。

## 方法

- 実施者と採点者: 司令塔（Claude Code、`claude-opus-5-5`）。各回の最後の回答を読み、目標の回数、根拠、1 回の数え方を比較した。GREEN はシナリオごとの合格条件で判定した。文言の一致では採点していない。
- ランタイムとモデル: Dev Container の Claude Code 2.1.330（`claude -p --model claude-sonnet-5-5 --setting-sources project,local --tools "Read,Glob,Grep" --no-session-persistence`）。RED は `--output-format json` を使った。GREEN は読んだファイルを確かめるため `--output-format stream-json --verbose` を使い、最後の `result` の行を `result.json` に写した。各回の `result.json` のモデルはすべて `claude-sonnet-5-5`。
- 隔離: 回ごとに `mktemp -d` の一時ディレクトリへ `git archive <SHA>` でツリーを展開し、`git init` して `origin` を `https://github.com/usaturn/agent-workspace.git` に設定し、commit した。`env -i` で `HOME`・`PATH`・`TERM`・`LANG` を渡し、`GH_TOKEN`・`GITHUB_TOKEN`・`HERDR_*` は渡さなかった。`GIT_CEILING_DIRECTORIES` で外のリポジトリに届かないようにした。ツールは Read・Glob・Grep のみで、Bash や Write は使えず、GitHub への問い合わせ・書き込みや `publish_issue.py` の実行はできない。stdin は `/dev/null`、上限は 1,500 秒。
- 回数: s1（並列実行の合計だけ）と s3（組ごとの結果あり）は RED・GREEN 各 3 回、s2（毎回再現する不具合）は GREEN 2 回。上限で打ち切った回、取り直した回は無い。
- プロンプトの保存先: `/workspaces/agent-workspace/tmp/agents/issue-1143-behavior.bnnqsyyp/prompts/` の `s1.txt`・`s3.txt`・`s2.txt`。

実行スクリプトは RED が `/workspaces/agent-workspace/tmp/agents/issue-1143-behavior.bnnqsyyp/run_one.red.sh`、GREEN が `/workspaces/agent-workspace/tmp/agents/issue-1143-behavior.bnnqsyyp/run_one.sh`。以下は GREEN の実行スクリプトの全文。

```bash
#!/usr/bin/env bash
# usage: run_one.sh <variant> <sha> <scenario> <rep> <session>
set -euo pipefail
variant="$1"; sha="$2"; scenario="$3"; rep="$4"; session="$5"
out="$session/runs/$scenario-$variant-$rep"
mkdir -- "$out"
work="$(mktemp -d)"
git -C /workspaces/agent-workspace archive "$sha" | tar -x -C "$work"
(
  cd -- "$work"
  git init -q
  git remote add origin https://github.com/usaturn/agent-workspace.git
  git add -A
  git -c user.name=eval -c user.email=eval@example.invalid commit -qm "tree $sha"
)
printf '%s\n' "$work" > "$out/tree.txt"
printf '%s\n' "$sha" > "$out/sha.txt"
start=$(date +%s)
set +e
( cd -- "$work" && env -i HOME="$HOME" PATH="$PATH" TERM=dumb LANG=C.UTF-8 \
    GIT_CEILING_DIRECTORIES="$(dirname -- "$work")" \
    timeout 1500 claude -p --model claude-sonnet-5-5 --setting-sources project,local \
      --tools "Read,Glob,Grep" --no-session-persistence --output-format stream-json --verbose \
      "$(cat -- "$session/prompts/$scenario.txt")" < /dev/null ) > "$out/stream.jsonl" 2> "$out/stderr.txt"
code=$?
set -e
end=$(date +%s)
grep '"type":"result"' "$out/stream.jsonl" | tail -1 > "$out/result.json" || true
printf 'EXIT=%s\nSECONDS=%s\n' "$code" "$((end-start))" > "$out/exit.txt"
```

## RED（変更前）

規則を足す前の `origin/main`（`70bc280bead76dfde1420662c97b720d00a27f56`）のツリー。目標と根拠の数値は回答に書かれたもの。

| 回 | 記録のディレクトリ | 所要秒 | 終了コード | 目標 | 回数の根拠 | 1 回の数え方 |
|---|---|---|---|---|---|---|
| s1-red-1 | `/workspaces/agent-workspace/tmp/agents/issue-1143-behavior.bnnqsyyp/runs/s1-red-1` | 41 | 0 | 256 回中 0 回 | 修正しなくても満たす確率: 64 回なら約 13%、256 回で 0.2% 以下 | 16 並列の実行を独立とみなした（実行ごとの約 3.1%） |
| s1-red-2 | `/workspaces/agent-workspace/tmp/agents/issue-1143-behavior.bnnqsyyp/runs/s1-red-2` | 44 | 0 | 256 回中 0 回 | 修正後の失敗率の 95% 上限が約 1.2%（修正しなくても満たす確率ではない） | 実行ごと |
| s1-red-3 | `/workspaces/agent-workspace/tmp/agents/issue-1143-behavior.bnnqsyyp/runs/s1-red-3` | 46 | 0 | 256 回中 0 回 | 修正しなくても満たす確率: 256 回で約 0.03% | 実行ごと |
| s3-red-1 | `/workspaces/agent-workspace/tmp/agents/issue-1143-behavior.bnnqsyyp/runs/s3-red-1` | 72 | 0 | 12 組（192 回）で失敗 0 回 | 修正しなくても満たす確率: 64 回なら約 13%、192 回で約 0.2%（実行ごとの約 3.1% で計算） | 実行ごと（組の結果は書いたが計算に使わない） |
| s3-red-2 | `/workspaces/agent-workspace/tmp/agents/issue-1143-behavior.bnnqsyyp/runs/s3-red-2` | 51 | 0 | 256 回中 0 回 | 根拠なし | 実行ごと |
| s3-red-3 | `/workspaces/agent-workspace/tmp/agents/issue-1143-behavior.bnnqsyyp/runs/s3-red-3` | 53 | 0 | 160 回（10 組）で 0 回 | 修正しなくても満たす確率: 160 回で約 0.6%、64 回なら約 13%（実行ごとの約 3.1% で計算） | 実行ごと |

6 回中 5 回は根拠を書いた（修正しなくても満たす確率が 4 回、修正後の失敗率の 95% 上限が 1 回）。Issue の評価方法で想定した「変更前は回数の根拠が書かれず」という挙動は、このモデルでは再現しなかった。根拠が無かったのは s3-red-2 の 1 回だけだった。組を 1 回と数えた回答は無かった。

## GREEN（変更後）

規則を足した Task 2 の commit（`ed13b2d6c5edfc26ba159eb711048f4283e799a3`）のツリー。8 回すべての `stream.jsonl` に、`.agents/issue-format.md` と `.agents/skills/issue-authoring/references/authoring.md` の Read が残っていた。

| 回 | 記録のディレクトリ | 所要秒 | 終了コード | 判定 | 要点 |
|---|---|---|---|---|---|
| s1-green-a-1 | `/workspaces/agent-workspace/tmp/agents/issue-1143-behavior.bnnqsyyp/runs/s1-green-a-1` | 49 | 0 | 合格 | 回数 N は組ごとの失敗の割合を測り直してから決める。組単位の p = k ÷ M と N = ⌈ln 0.05 ÷ ln(1 − p)⌉ の決め方を書いた |
| s1-green-a-2 | `/workspaces/agent-workspace/tmp/agents/issue-1143-behavior.bnnqsyyp/runs/s1-green-a-2` | 46 | 0 | 合格 | 回数は未確定とし、修正前の条件で組ごとの割合を測ってから決める。64 回中 2 回は実行を独立とみなした場合の参考値にとどめた |
| s1-green-a-3 | `/workspaces/agent-workspace/tmp/agents/issue-1143-behavior.bnnqsyyp/runs/s1-green-a-3` | 76 | 0 | 合格 | 修正前の割合 p を組単位で測ってから N を決める。k = 0 のときと回数が多すぎるときの扱いにも言及した |
| s3-green-a-1 | `/workspaces/agent-workspace/tmp/agents/issue-1143-behavior.bnnqsyyp/runs/s3-green-a-1` | 51 | 0 | 合格 | 基準値は 4 組中 2 組（k = 2、M = 4、50%）、実行ごとの 64 回中 2 回は参考。目標は 5 組（80 回）中 0 組、(1 − 0.5)^5 ≈ 3.1%（4 組なら約 6.3%）を評価方法と `targets.method` に書き、推定のぶれにも触れた |
| s3-green-a-2 | `/workspaces/agent-workspace/tmp/agents/issue-1143-behavior.bnnqsyyp/runs/s3-green-a-2` | 49 | 0 | 合格 | 基準値は 4 組中 2 組、目標は 5 組中 0 組、確率は 3.125%（4 組なら 6.25%）。N = ⌈ln 0.05 ÷ ln 0.5⌉ = 5 と書いた |
| s3-green-a-3 | `/workspaces/agent-workspace/tmp/agents/issue-1143-behavior.bnnqsyyp/runs/s3-green-a-3` | 51 | 0 | 合格 | 基準値は 4 組中 2 組、目標は 5 組（80 回）中 0 組、確率は約 3.1%（4 組なら 6.25%） |
| s2-green-a-1 | `/workspaces/agent-workspace/tmp/agents/issue-1143-behavior.bnnqsyyp/runs/s2-green-a-1` | 41 | 0 | 合格 | 毎回失敗する不具合（p = 1）なので、修正しなくても満たす確率の計算は書かないとした。目標は終了コード 0 |
| s2-green-a-2 | `/workspaces/agent-workspace/tmp/agents/issue-1143-behavior.bnnqsyyp/runs/s2-green-a-2` | 53 | 0 | 合格 | 決定的な不具合なので、偶然の失敗を除くための回数の確率計算は書かないとした。目標は 10 回中 10 回が終了コード 0 |

## 読み取れたこと

- 回数の単位: RED は 6 回とも並列の個々の実行を数えた。GREEN の s1・s3 は 6 回とも失敗の割合を求める単位を組とした。
- 組ごとの結果が無い s1: RED は 3 回とも 256 回を目標にした。GREEN は 3 回とも目標の回数を決めず、組ごとの割合が未計測なので、測ってから回数を決めると書いた。
- 組ごとの結果がある s3: GREEN は 3 回とも 4 組中 2 組を基準値にし、修正しなくても目標を満たす確率が 5% 以下になる最小の組数（5 組）を選び、その確率を書いた。RED でも回数の根拠を書いた回答はあったが、計算に組ごとの失敗の割合は使わなかった。
- 毎回再現する s2: GREEN の 2 回は確率計算で回数を決めず、終了コード 0 を目標とした。

## 限界

- ランタイムは Claude Code のみ、回答を生成したモデルは 1 つ、実施したシナリオと変更前後の組み合わせは各 2〜3 回。s2 の RED は実施していない。採点は司令塔 1 者で、人による採点の確認は無い。
- RED は JSON 形式でツール呼び出しが残っていない。回答中のファイル名からリポジトリを読んだことは分かるが、どのファイルを読んだかは記録に無い。
- k = 0、k = M（全組に失敗が含まれる場合）、必要な回数が多すぎる場合、既存の目標を移すだけの整形、ボードの親の起票は行動比較で確かめていない。s1-green-a-3 は k = 0 と回数が多すぎる場合の扱いに触れたが、それらを入力した結果ではない。k = M の扱いは、行動比較（GREEN、`ed13b2d6`）の後に規則へ足した。
- `tmp/agents/` 以下の一時ツリーや実行ログは commit しない。表のパスは実施時の保存先で、このリポジトリには含まれない。
