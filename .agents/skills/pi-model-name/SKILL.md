---
name: pi-model-name
description: pi または DeepSeek Harness（DSH）で現在動いている AI のモデルや provider を尋ねられたとき、現在のモデル名を表示するとき、レビューや成果物に MODEL_NAME を記録するときに使う。
---

# Pi / DSH のモデル名

## DSH 標準 headless の PR レビュー

`DSH_PROFILE=headless`・`DSH_SHELL=1` の標準 headless は、モデル名の注入変数をモデル識別の条件にしない。pr-review では `review_run.py prepare --runtime dsh` に model-name を渡さず、helper が自身の隔離 `DSH_HOME`・明示した `DSH_SESSION_ID`・cwd に結び付いた v4 session を解析する。解決済み request header と assistant message source の provider/model が一致した値を使い、effort は同じ header、CLI 版は unknown とする。complete 前にも同じ経路を照合する。

これは任意の履歴や最後に更新されたファイルからの推測ではない。ログ欠落・不正・別 session/cwd・途中のモデル変更は failed。親の PI_*、requested な設定値、共有 ~/.dsh のログで代用しない。保存名は helper が provider/model ごとに決める。通常の非対話レビューではユーザにモデル名を尋ねない。

## Pi の環境変数

以下の環境変数・print-pi-model.sh の手順は Pi 用であり、DSH headless のレビューでは上の helper を使う。旧 `DSH_PROVIDER` / `DSH_MODEL` は正式な `MODEL_NAME` の根拠にしない。

実行中の provider / model は、pi が bash ツールへ注入する `PI_PROVIDER` / `PI_MODEL` で確認する。システムプロンプトの推測、保存設定、ランチャー名、セッション履歴の `model_change` / `modelId` を根拠にしない。

## 使う場面

- 「今のモデル名を表示して」と聞かれた
- レビューや成果物へ `MODEL_NAME` を記録する
- `PI_MODEL` が空のとき
- provider / reasoning / session を合わせて確認したい

使わない場面:

- pi / DSH 以外のランタイム（Codex / Claude / Cursor / Grok）のモデル確認
- モデルカタログの一覧や切替操作（`pi --list-models`、`--model` 起動引数、`/model` の話）
- 料金・性能比較などのモデル選定相談

## 基本のパターン

```bash
# ✅ GOOD: ランタイム提示をそのまま読む（bash ツール内で実行）
printf '%s/%s\n' "${PI_PROVIDER:-}" "${PI_MODEL:-}"
```

```bash
# ❌ BAD: 履歴を正式な MODEL_NAME の根拠にする
grep -o '"modelId":"[^"]*"' ~/.pi/agent/sessions/--*/ *.jsonl | tail -1
```

Pi の正式な `MODEL_NAME` に履歴・保存設定・ランチャー名を使わない。Pi の変数が揃わなければ履歴へフォールバックしない。対話でのモデル確認は停止してユーザに確認し、通常の非対話レビューは質問せず failed とする。DSH headless のレビューは冒頭の保存セッション解析を使う。

## 早見表

| 変数 | ランタイム | 意味 | 備考 |
| --- | --- | --- | --- |
| `PI_PROVIDER` | pi | 現在の provider | bash / powershell ツールにのみ注入 |
| `PI_MODEL` | pi | 現在の model ID | `MODEL_NAME` に使う値 |
| `PI_SESSION_ID` | pi | 現セッション ID | ホストシェルの `!` では入らない |
| `PI_SESSION_FILE` | pi | 現セッション jsonl | ephemeral では未設定 |
| `PI_SUBAGENT_SESSION` | pi | 子エージェントのセッション jsonl | `PI_SESSION_FILE` が無いときだけ照合に使う |
| `PI_REASONING_LEVEL` | pi | reasoning 強度 | `off` / `minimal` / `low` / `medium` / `high` / `xhigh` / `max` |
| `AI_AGENT=pi` / `PI_CODING_AGENT=true` | pi | pi 配下の目印 | モデル特定には使わない |

pi の変数が揃っているときは、`DSH_SHELL=1` の中でも pi を優先する。DSH のシェルから新たに pi を起動し、そのツールが注入した `PI_*` が対象になる。

## 実装

同梱スクリプトが strict 既定で表示する。pi はランタイム変数が揃い、現在のセッションファイルがある場合に、選択値と直近の応答記録を照合する。履歴読みは情報表示の明示指定だけに使う。Pi の変数が揃わない `DSH_SHELL=1` では exit 2 / stdout 空となり、`--allow-session-history` を付けても履歴を読まない。DSH headless のレビューには `review_run.py` の保存セッション解析を案内する。

親 checkout の root にいるうちにスクリプトの絶対パスを取得する。同じシェルならプロジェクトの clone や worktree に移動した後も使える。

```bash
# 親 checkout の root で実行
PI_MODEL_SCRIPT="$(git rev-parse --show-toplevel)/.agents/skills/pi-model-name/scripts/print-pi-model.sh"

# プロジェクトの checkout に移動した後も実行できる
cd public

# 既定: provider/model を表示。Pi の変数が揃わなければ exit 2 で停止
bash "$PI_MODEL_SCRIPT"

# 部分だけ要る場合
bash "$PI_MODEL_SCRIPT" --model
bash "$PI_MODEL_SCRIPT" --provider
bash "$PI_MODEL_SCRIPT" --json
bash "$PI_MODEL_SCRIPT" --session

# 自分のセッションファイルを明示して照合する場合（pi のみ）
bash "$PI_MODEL_SCRIPT" --session-file "$PI_SESSION_FILE" --json

# 情報表示として履歴を許す場合のみ（MODEL_NAME には使わない。pi のみ）
bash "$PI_MODEL_SCRIPT" --allow-session-history
```

`--allow-session-history` は stdout へ参考値を出し、stderr へ `provenance=session-history` と警告する。この経路の exit 0 は参考値を表示できたことだけを示す。`--json` での出力は `provider` / `model` / `provenance=session-history` の 3 フィールドで、ランタイム照合用の `ok` / `conflicts` / `warnings` は含まない。レビュー本文・ファイル名・`MODEL_NAME` には使わない。

ランタイム照合と明示した履歴表示では、ファイルを `--session-file`、`PI_SESSION_FILE`、`PI_SUBAGENT_SESSION` の順に選ぶ。明示するファイルは自分のセッションと確認したものに限る。cwd や更新時刻から他のセッションを推測しない。ランタイム照合では JSONL の現在の枝だけを読み、`model_change` を `selected`、直近の assistant メッセージを `observed` として比べる。`observed` がモデル切替前なら警告だけを出す。`responseModel` は参考情報で、照合条件には使わない。

値が矛盾すると exit 2 になり、通常のテキスト出力は空になる。`--json` は `ok=false` と `conflicts` を含む。照合できない自動選択ファイルは警告に留め、ランタイム変数の値を返す。明示したファイルを読めない、または別セッションと判明した場合は exit 2 になる。セッションファイルが無くても、ランタイム変数が揃えば従来どおり返す。ランタイム変数が欠けたら strict 既定では exit 2 のままで、セッションファイルから正式値を採用しない。

`--json` の `provenance` は `runtime` で、`provider` / `model` が Pi の正式値を示す。キー集合はセッション照合の有無によらず同じ（`provider` / `model` / `provenance` / `ok` / `session_file` / `selected` / `observed` / `conflicts` / `warnings`）。`ok` は終了コード 0 と対応する。`session_file` は照合ファイルが無い場合に `null` になる。`selected` / `observed` はセッション内の証拠、`conflicts` は矛盾、`warnings` は切替前の応答や照合不可の理由を示す。

## よくある間違い

- ホストのターミナル（`!` / `!!` / 素の shell）で `env` を見て「空だから履歴で代用する」。注入対象は LLM-callable な bash / powershell だけだ。まずツール内で `printf` する。
- `~/.pi/agent/sessions` の最後の `model_change` を正式値として記録する。並行セッションや古い切替が混ざる。情報表示の参考値に留め、正式値が無ければ対話ではユーザ確認で止め、非対話レビューでは failed とする。
- DSH headless のレビューで Pi の変数や旧 `DSH_PROVIDER` / `DSH_MODEL`、ランチャー名・保存設定・`--dump-config` を正式値にする。自身の v4 セッションを `review_run.py` で照合し、証拠が無ければ質問せず failed とする。共有 `~/.dsh/sessions` の任意のログで代用しない。
- `provider/model` を手で組み立て直す。`/`・空白を含む形式はそのまま渡す。DSH の model id も `deepseek/deepseek-v4.1-flash` のように `/` を含み得る。ファイル名化が必要な場合の置換は各スキルのヘルパーに任せる。
