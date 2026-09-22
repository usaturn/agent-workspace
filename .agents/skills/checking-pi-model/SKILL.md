---
name: checking-pi-model
description: Use when a pi session must state which AI model and provider it is running — asked「現在のAIモデル名を表示せよ」「どのモデルで動いてる?」, after a model switch, or before writing a model identifier into a review, report, or artifact. pi ランタイム専用。
---

# Checking the Current Pi Model

## 概要

pi は「いま選択されているモデル」をそのセッション自身の JSONL に `model_change` として書き、シェルツールがセッション環境を注入するハーネスでは `PI_MODEL` / `PI_PROVIDER` が実行中の値を返す。

**根拠にしてよいのは、このセッション自身の記録だけだっちゃ** — 自分の env か、自分のセッション JSONL。他のセッションのログ、兄弟エージェントの meta/artifacts、`settings.json` の既定値、システムプロンプトのモデル一覧、`ps` の起動引数は、どれも「このセッションが今どのモデルか」の根拠にならない。

## 手順

```bash
# checking-pi-model: report the model of the session that is asking
MODEL_SCRIPT="$(git rev-parse --show-toplevel)/.agents/skills/checking-pi-model/scripts/current_pi_model.py"
python3 "$MODEL_SCRIPT" "$@"
```

- テキスト出力で `provider/model`、`source`、`session`、`selected`、`observed`、`reasoning` を確認する
- 機械可読が要るときは `--json`、特定セッションを調べるときだけ `--session-file PATH`
- 終了コード: 0=確定、2=未確定または矛盾、1=使い方の誤り

公開リポジトリ側の worktree（`.agents` を持たない）から実行する場合は、親 checkout の絶対パスのスクリプトを指定する。

## 出力の読み方

| フィールド | 意味 |
| --- | --- |
| `provider` / `model` | 報告に使う値。`meta/...` のような prefix も含めてそのまま使う |
| `source` | `shell-env`（実行時変数）/ `session-file` 系（セッション JSONL）/ `session-file-inferred`（推測） |
| `selected` | セッションの `model_change`。現在選択されているモデル |
| `observed` | 直近 assistant メッセージの `provider`/`model`。実際に応答したモデル |
| `reasoning_level` | 現在の reasoning level |
| `conflicts` / `candidates` | 矛盾の内容と、推測時に他に存在した候補セッション |

`selected` と `observed` が食い違うときは、`selected_at` と `observed_at` の前後関係を見る。`observed` が古ければ切り替え前の応答なので無視してよい。

## 確定できないとき

`source` が `session-file-inferred`、または `model` が未解決なら、**答えを断定しない**。候補を1つ選んで報告するのは、他のセッションのモデルを自分のモデルとして報告するのと同じことになる。

順に試す: 同ディレクトリでツール呼び出しを1回はさむと、そのコマンド行がセッション JSONL に書かれ、スクリプトが自動同定できる（同じコマンドをもう一度実行する）。子エージェントなら `PI_SUBAGENT_SESSION` が自分のセッションを指す。それでも決まらなければ、`--json` の `candidates` と起動時刻を材料にユーザーへ確認する。

スクリプトが使えないときは、同じ根拠を直接読む: 自分の env か、自分のセッション JSONL のヘッダ `id`・`cwd`・`parentSession` と最後の `model_change`・直近 assistant メッセージ。親セッションや兄弟セッションの JSONL を読むのは根拠にならないので、代わりに `--session-file` で自分と確認できたファイルだけを読む。

## よくある間違い

- mtime が最新の jsonl を自分のセッションと決めつける（同じ cwd で複数セッションが同時に動く）
- 兄弟エージェントの meta/artifacts、他セッションの `model_change` を根拠にする
- `settings.json` / `models-store.json` の既定値や、モデル一覧から答える
- `ps` の pi 起動引数（`--model`）を根拠にする（起動時の値で、切り替えを反映しない）
- `provider/model` の `/` や prefix を削る・言い換える

## 適用範囲

pi ランタイム専用。Claude Code や Codex では各ランタイムの提示を使う（pr-review の `MODEL_NAME` 規約はそのまま）。

参考: pi docs `docs/environment-variables.md`（シェルツールの `PI_*`）、`docs/session-format.md`（`model_change` と assistant メッセージの `provider`/`model`/`responseModel`）。
