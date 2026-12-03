# エージェントの起動を計測し、作業時間を調べる

## 直接起動を計測する

Dev Container のセットアップ後、新しい対話 zsh で、計測したいコマンドの前に `agent-time --` を付ける。通常どおり起動すればセッションの記録は作られない。

```zsh
agent-time -- codex --version
agent-time --agent claude --model opus -- claude --model opus
```

最初の `--` が区切りになる。手前の `--agent` と `--model` は集計用のラベルで、区切りの後ろの引数はそのまま CLI に届く。2つ目の例で Claude がモデルを選ぶのは後ろの `--model opus`。ラベルを省くと agent は実行ファイルの名前、model は未観測になる。

| 起動名 | 新しい zsh から計測した結果 |
|---|---|
| `codex` | PATH 上の実行ファイルを呼び出せる。`codex --version` の出力と終了コードは通常起動と一致した。 |
| `pi*`・`claude-*-exec`・`agy` | PATH 上の実ファイルなら引数付きで指定できる。例えば `agent-time -- pigod --version`。手元の実体は `whence -p pigod` で確認できる。 |
| `cod`・`ccdd`・`ccd` | 前二者は zsh 関数、`ccd` は alias。確認した環境では同名の実ファイルがなく、3つとも起動結果は 127 だった。 |

`whence -w 名前` でシェルの定義、`whence -p 名前` で PATH 上の実ファイルを調べられる。両方に同じ名前があると、計測付きでは実ファイルが動く。関数が補うオプションや環境変数も必要なら、その設定を行う外部ランチャーと引数を指定する。

## 知りたい時間に合わせて集計する

以下はワークスペースのルートから実行する。feature worktree からも実行できる。保存場所を指す `parent` は親の main worktree のルートで、登録プロジェクトの clone は不要。数値を引用するときは取得日、入力、単位、標本数 `n` と欠損を添える。以下の数値は2026年12月1日（日本時間）に確認した例で、`n < 5` は参考値として扱う。

### 1. Issue 対応に使った能動時間（分）

GitHub の Issue とコメントを抽出し、その日の JSONL を保存してから集計する。抽出には対象リポジトリを読める `gh` の認証が必要。既に取得した JSONL があるときは集計だけを実行できる。

```sh
out=$(uv run --no-project python .agents/scripts/agent_tmp.py mkdir agent-metrics)
input="$out/issues-$(date -u +%F).jsonl"
uv run --project tools/devenv --locked python .agents/skills/issue-authoring/scripts/extract_issues.py --repo usaturn/agent-workspace > "$input" &&
  uv run --project tools/devenv --locked python .agents/scripts/run_record_stats.py "$input"
```

1件は issue-to-pr の1回の実行。能動時間は ledger が記録した利用者待ちとホスト再起動の区間を除く。2026年11月29日取得の入力では679 Issue 中425件に有効な実行記録がなく、抽出できた384実行の能動時間は中央値68.66分（欠損0）だった。`stopped` はその実行が止まったことを示す。Issue の最終状態は別に確認する。

### 2. agent-runner の1試行の時間（秒）

保存した BatchResult の JSON ファイルを1つ以上渡す。例は PR #1445 の2回のレビューで、別の PR を調べるときは手元の `review-result.json` に置き換える。

```sh
parent=$(uv run --no-project python .agents/scripts/agent_tmp.py root)
run="$parent/reviews/usaturn/agent-workspace/#1445-feat-issue-1435-session-stats/loop/4fe84c164d4744f5b09edf3ad4d8a154"
uv run --project tools/devenv --locked python -m tools.agent_runner.batch_stats \
  "$run/cycle-1/review-result.json" "$run/cycle-2/review-result.json"
```

上の2ファイルでは6試行の経過時間が観測され、中央値511.39秒（欠損0）。再試行は別の試行として数える。並行した試行の秒数を足しても、バッチ全体の所要時間にはならない。

### 3. 直接起動したセッションの経過時間（秒）

```sh
uv run --no-project python .agents/scripts/agent_session_stats.py
```

入力を省くと C1 の保存先を読む。既定は親の main worktree の `tmp/agents/agent-sessions/`。特定の記録だけを調べるときは、コマンドの末尾にセッション JSON のパスを渡す。保存先を切り替える場合は、計測と集計に同じ絶対パスの `AGENT_SESSION_DIR` を指定する。

経過時間には対話中の利用者待ちが含まれる。`finished`・`incomplete`・`spawn_failed` の件数を先に見て、時間と終了結果の分母は終了を観測できたセッションで読む。上の `codex --version` の単一記録では `finished` が1件、時間の欠損0、終了コード0だった。model は未指定なので未観測。終了コードは CLI の終了結果で、依頼した作業を達成したかどうかは示さない。

記録の書き込みに失敗しても C1 はコマンドの実行を続ける。開始時刻の UTC 日付で30日前の当日までを保持し、それより古い直接起動の記録は次の計測開始時に片付ける。

C1 はシグナルを子へ転送せず、子の終了を待ってから記録を閉じる。Ctrl-C のように端末から前景のプロセスへ送るシグナルは、子にも届く。C1 の PID だけに SIGTERM を送っても C1 は終了せず、子の終了を待ち続けるので、セッションを止めるときは子のプロセスに送る。C1 だけが SIGKILL などで終わると子の終了を観測できず、その記録は `incomplete` のまま残る。

### 4. PR レビューの工程別の時間（秒）

```sh
parent=$(uv run --no-project python .agents/scripts/agent_tmp.py root)
uv run --no-project python .agents/scripts/review_findings.py stats \
  "$parent/reviews/usaturn/agent-workspace/#1445-feat-issue-1435-session-stats"
```

PR ごとのディレクトリを入力にする。`runs.total.seconds` には準備・レビュー・保存・後片付けなどの工程ごとに、観測した秒数の合計と計測件数がある。#1445 の例では7実行中7件にレビュー時間があり（欠損0）、合計4171.03秒だった。担当が並行した場合も、それぞれの時間を含む。[集計項目の定義](review-findings.md#72-実行記録の集計runs)

### 5. 工程ごとのトークン数

`issue-to-pr` の run を 1 つ選び、その run に属する記録だけを `token_stats` に渡す。`RECORD_SESSION` は対象の run の実行記録ディレクトリ。再開は別の run なので、同じ Issue やブランチでも前回の記録は混ぜない。コマンドはファイルがどの run に属するかまでは確認しない。

| 工程 | 渡すファイル | 対象の run の記録を選ぶ方法 |
|---|---|---|
| 設計・Spec・Plan レビュー | Spec の隣の `<stem>.design-review/`・`<stem>.spec-review/`、Plan の隣の `<stem>.plan-review/` にある `review-<k>/review.json` | 同じ `review-<k>/` の `request.json` の `created_at` が run の期間に入るものを選ぶ。期間は `issue_budget.py show --ledger "$RECORD_SESSION/budget.jsonl"` の `started_at` から、それに `wall_seconds` を加えた終了時刻まで |
| 実装 | `IMPLEMENT_SESSION` 直下の `*.record.json`（`TASK_RECORD`） | `IMPLEMENT_SESSION/plan.json` の `record_session` が対象の `RECORD_SESSION` の絶対パスと一致するものを選ぶ。再開で同じ値を使う `worktree` や `branch` では区別しない |
| レビュー修正ループ | 各ループの `cycle-<n>.json` | `RECORD_SESSION/loop-chain.jsonl` の `run_dir` にあるサイクルの記録を選ぶ。各ファイルから修正の試行と、レビューの初回・再実行の batch をたどるので、`review-result.json` や `rerun-result.json` を別に渡さない |

ワークスペースのルートで実行する。下のパスを選んだ記録に置き換える。工程名は任意で、ファイルが複数あれば同じ `--stage` の工程名の後に並べる。実施していない工程は指定しない。

```sh
uv run --project tools/devenv --locked python -m tools.agent_runner.token_stats \
  --stage '設計レビュー' /path/to/spec.design-review/review-1/review.json \
  --stage 'Spec レビュー' /path/to/spec.spec-review/review-1/review.json \
  --stage 'Plan レビュー' /path/to/plan.plan-review/review-1/review.json \
  --stage '実装' /path/to/implement/task-1-attempt-1.record.json \
  --stage 'レビュー修正ループ' /path/to/loop/run-id/cycle-1.json /path/to/loop/run-id/cycle-2.json
```

出力は工程ごとの `stages` と全工程の `total` を持つ JSON。`attempts` は試行数（fallback も別の試行）、`measured` は計測できた試行数、`unmeasured` は理由別の未計測件数。各トークン数の `sum` は値が取れた試行だけの合計で、`n` はその試行数。キャッシュの内訳と入出力とで `n` が異なることがあり、`n` が 0 なら `sum` は `null`（未計測）になる。同じファイルや同じ batch（`run_id` が一致）を複数回渡した場合、ファイルが読めない場合、試行数を確定できない場合は、終了コード 2 で止まり、部分的な合計は出さない。起動した外部レビューの batch がない記録や、計画の途中で止まったサイクルの記録（`state` が `planning` で `planning` が `null`）では、試行数を確定できない。ただし、起動の前に止まり、同じ `review-<k>/` の `close.json` の `check.evidence` が `not_launched` の外部レビューは、試行 0 件として数える。

| runner の未計測理由 | 意味 |
|---|---|
| `not_supported` | adapter がトークン数の読み取りに対応していない |
| `not_reported` | ランタイムの出力から、計測に必要な値を取得できなかった |
| `not_collected` | 起動の失敗などで、試行の結果からトークン数を収集できなかった |
| `not_recorded` | 試行の記録に `token_usage` がない（導入前の記録や、結果が得られず観測した試行だけを保全した記録など） |

| runner のランタイム | 読む出力 | 入力・出力 | キャッシュの読み出し・書き込み |
|---|---|---|---|
| `claude-code` | 最後の `result` の `usage`。`usage` は主ループだけの数なので、同じ `result` に `modelUsage` がないか、その合計と一致しない試行（サブエージェントや compaction の分がある場合など）は `not_reported` | `input_tokens` にキャッシュの読み出し・書き込みを加えた合計、`output_tokens` | `cache_read_input_tokens`・`cache_creation_input_tokens`（両方必須） |
| `pi` | 最後が `agent_settled`（`aborted` が `false`）で、Pi 1.7.0 の `docs/json.md` に照らして別のモデル呼び出しを含まない種類のイベントだけで構成される出力から、assistant の `message_end` の `message.usage` を合計する。期限切れ・中断などで途中で終わった出力や、`compaction_*`・`auto_retry_*`・`summarization_retry_*`・同文書にない種類のイベントを含む出力は `not_reported`。assistant の `message_end` の `stopReason` が終わりの値（`stop`・`length`・`toolUse`）でない場合（`error`・`aborted`・`deferred` など）や、toolResult など assistant 以外の `message_end` に `usage` がある場合も `not_reported`。`entry_appended` の `entry` がモデルの使用量のエントリ（種類が `usage`・`compaction`・`branch_summary` のいずれか、または `usage` を持つもの。Pi のキャッシュ維持の UsageEntry など）の場合も `not_reported`。assistant の `message_end` の `usage` の 4 つの数がすべて 0 の場合（プロバイダーが使用量を報告しなかった呼び出し）も `not_reported` | `input`・`cacheRead`・`cacheWrite` の合計、`output` の合計 | `cacheRead`・`cacheWrite` の合計（両方必須） |
| `devin` | `export.json`（ATIF）の `final_metrics` | キャッシュ込みの `total_prompt_tokens`、`total_completion_tokens` | `total_cached_tokens`（なければ `null`）・書き込みは未取得（`null`） |
| `codex`・`cursor`・`agy` | adapter は読み取らない | 未計測（`not_supported`） | 未計測（`not_supported`） |

必要な値がそろわない試行や、出力が途中で終わった試行は、一部の数だけ足さず、試行全体を `not_reported` にする。どのランタイムでも、入力・出力がどちらも 0 の値は計測済みにせず `not_reported` にする（モデル呼び出しの計測が無く、ランタイムが初期値を出しただけの出力。claude-code の起動時エラーなど）。`token_stats` の `measured` / `attempts` は、こうした試行も分母に含めた計測率である。計測率の目標値の分母は、トークン数を出力するランタイムの試行から、上の表の判定の条件（途中で終わった出力、別のモデル呼び出しを含みうる種類のイベント、使用量のエントリを運ぶ `entry_appended`、終わりの値でない `stopReason`、assistant 以外の `usage`、claude-code の `modelUsage` の欠けか不一致）で `not_reported` になった試行だけを除いたものとする。値の欠け、数として読めない値、すべて 0 の値（プロバイダーが報告しなかった、またはモデル呼び出しの計測が無い）による `not_reported` は分母に残す。外す試行は、runner の結果の試行の `state`（`timed_out`・`interrupted` などは途中で終わった試行）と、その試行の `stdout.log`（pi ではイベントの種類、`entry_appended` のエントリの種類、assistant の `stopReason`）で確かめる。`stdout.log` が残っていない `not_reported` の試行（PR 修正ループはサイクルの後に runner の出力を消す）は、理由を確かめられない試行として分母に残す。評価には、外した試行と理由を確かめられなかった試行の件数と理由を分けて書く。`codex`・`cursor`・`agy` はランタイム自体がトークン数を出力するか確認していない。分母から外す場合は、未確認であることを明記する。

**司令塔の分は別に読む。** `token_stats` に含まれるのは runner の試行だけ。`self` のレビューや `record-self` の記録は runner の試行 0 件として扱う。司令塔自身の分は Issue の実行記録の `controller_tokens` を見る。Claude Code の場合は、本体のセッション記録のうち `started_at` から `ended_at` までの assistant 行の `usage` を合計し、入出力とキャッシュの読み出し・書き込みを記録する。`model` が `<synthetic>` の行（Claude Code が API を呼ばずに作る行）は数えない。`usage` の 4 つの数がすべて 0 の行（使用量が報告されなかった呼び出し）が期間内にあれば、部分的な合計を出さず `not_reported` にする。別 run の分、ledger の開始前・終了後の分、司令塔が起動したサブエージェントの分、本体のセッション記録の assistant 行に残らない呼び出し（自動 compaction の要約）は含まない。Claude Code 以外は `runtime_unsupported`、セッション ID がないか使えない場合は `session_unknown`、対応する記録を 1 つに特定できないか読めない場合は `log_unavailable`、対象期間のトークン数を確定できない場合は `not_reported`。`controller_tokens` 自体が `null`（またはキーがない）なら、この項目を足す前の記録。

Issue の能動時間、runner の試行時間、直接起動の経過時間は母集団が異なる。合算せず、それぞれの入力で中央値を読む。トークン数はこの節の記録で確認できるが、エージェント内部の個々のシェルコマンドの時間、LLM の応答待ち、費用は、これらの集計からは分からない。
