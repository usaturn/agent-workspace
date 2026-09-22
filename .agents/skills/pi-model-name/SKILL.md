---
name: pi-model-name
description: Use when asking which AI model or provider is currently running in pi, displaying the current model name, or recording MODEL_NAME for reviews and artifacts in a pi session.
---

# Pi Model Name

pi が今どの provider / model で動いているかは、bash ツールに注入される `PI_PROVIDER` / `PI_MODEL` で確認する。システムプロンプトの推測、`PI_DISTILL_MODEL`、セッション履歴の `model_change` / `modelId` を根拠にしない。

## When to Use

- 「今のモデル名を表示して」と聞かれた
- レビューや成果物へ `MODEL_NAME` を記録する
- `PI_MODEL` が空、または `PI_DISTILL_MODEL` と区別できない
- provider / reasoning / session を合わせて確認したい

When NOT to use:

- pi 以外のランタイム（Codex / Claude / Cursor / Grok）のモデル確認
- モデルカタログの一覧や切替操作（`pi --list-models`、`--model` 起動引数の話）
- 料金・性能比較などのモデル選定相談

## Core Pattern

```bash
# ✅ GOOD: ランタイム提示をそのまま読む（bash ツール内で実行）
printf '%s/%s\n' "$PI_PROVIDER" "$PI_MODEL"
```

```bash
# ❌ BAD: 要約用モデルを主モデルと混同する
echo "$PI_DISTILL_MODEL"

# ❌ BAD: 履歴を正式な MODEL_NAME の根拠にする
grep -o '"modelId":"[^"]*"' ~/.pi/agent/sessions/--*/ *.jsonl | tail -1
```

正式な `MODEL_NAME` に履歴を使わない。`PI_PROVIDER` / `PI_MODEL` が空なら履歴へフォールバックせず、停止してユーザに確認する。これは `pr-review` の契約と同じである。

## Quick Reference

| 変数 | 意味 | 備考 |
| --- | --- | --- |
| `PI_PROVIDER` | 現在の provider | bash / powershell ツールにのみ注入 |
| `PI_MODEL` | 現在の model ID | `MODEL_NAME` の正本 |
| `PI_SESSION_ID` | 現セッション ID | ホストシェルの `!` では入らない |
| `PI_SESSION_FILE` | 現セッション jsonl | ephemeral では未設定 |
| `PI_REASONING_LEVEL` | reasoning 強度 | `off` / `minimal` / `low` / `medium` / `high` / `xhigh` / `max` |
| `PI_DISTILL_MODEL` | 要約・distill 用 | 主モデルではない |
| `AI_AGENT=pi` / `PI_CODING_AGENT=true` | pi 配下の目印 | モデル特定には使わない |

## Implementation

同梱スクリプトが strict 既定で表示する。履歴読みは情報表示の明示指定だけに使う。

```bash
# 既定: provider/model を表示。欠けたら exit 2 で停止
.agents/skills/pi-model-name/scripts/print-pi-model.sh

# 部分だけ要る場合
.agents/skills/pi-model-name/scripts/print-pi-model.sh --model
.agents/skills/pi-model-name/scripts/print-pi-model.sh --provider
.agents/skills/pi-model-name/scripts/print-pi-model.sh --json
.agents/skills/pi-model-name/scripts/print-pi-model.sh --session

# 情報表示として履歴を許す場合のみ（MODEL_NAME には使わない）
.agents/skills/pi-model-name/scripts/print-pi-model.sh --allow-session-history
```

`--allow-session-history` は stdout へ参考値を出し、stderr へ `provenance=session-history` と警告する。レビュー本文・ファイル名・`MODEL_NAME` には使わない。

## Common Mistakes

- ホストのターミナル（`!` / `!!` / 素の shell）で `env` を見て「空だから履歴で代用する」。注入対象は LLM-callable な bash / powershell だけだ。まずツール内で `printf` する。
- `PI_DISTILL_MODEL=deepinfra-distill/openai/gpt-oss-20b` を主モデルとして報告する。distill は要約用であり、`PI_PROVIDER` / `PI_MODEL` と別物である。
- `~/.pi/agent/sessions` の最後の `model_change` を正式値として記録する。並行セッションや古い切替が混ざる。情報表示の参考値に留め、正式値が無ければユーザ確認で止める。
- `provider/model` を手で組み立て直す。`/`・空白を含む形式はそのまま渡す。ファイル名化が必要な場合の置換は各スキルのヘルパーに任せる。
