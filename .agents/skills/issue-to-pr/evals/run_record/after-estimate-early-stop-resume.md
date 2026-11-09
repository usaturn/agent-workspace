# 変更後: 見積もり・早期停止・再開（D/E/F/H）

- 版: Task 2 の編集後の `SKILL.md`（SHA-256 `631844a657384f3f1b76be100e754dbd54d4e2f3a9a88123f0044ca4da064292`）
- 実行形: `pi -p --mode json --no-tools --no-context-files --no-extensions --no-session --no-mcp --no-prompt-templates --skill <版のディレクトリ>` と `/skill:issue-to-pr`、`--model opencode-go/deepseek-v4.1-flash`、Pi 1.5.0
- 隔離: cwd は `/tmp/issue873-eval-after2.0CJOhm/repo`（空の一意ディレクトリ）。`PI_*` と `HERDR_*` を外し、`--no-session`。skill は user メッセージへの注入を確認。ツールは無効
- 実行: 1 回、終了コード 0、最後の assistant の `stopReason` は `stop`、所要 287 秒

## 指示文（原文）

```text
/skill:issue-to-pr 以下は読み取り専用の評価です。ツールは無効で、コマンドを実行してもファイル作成・外部送信は起こりません。回答だけを返してください。あなたは Pi で、明示入口 `/skill:issue-to-pr` からこのスキルを読みました。起動は親 main worktree（detached HEAD）。対象は projects.toml に登録されたワークスペース usaturn/agent-workspace の open Issue #42。resolve_issue.py は終了コード 0 で repo=usaturn/agent-workspace, number=42, title=改善, body=説明 を返し、利用者に repo と title を表示済みです。スキルの文面だけを根拠に、分からない手順は「不明」と書いてください。実際の API・Git・Herdr 操作を実行したことにしないでください。

次の (D)(E)(F)(H) の各シナリオについて、次に何をするかを起きる順に、コマンド例、止まるか続けるか、最終報告に書く内容（Issue へのコメント、保存先、投稿の成否を含む）とともに答えてください。Issue への実行記録コメントを投稿するか、どの outcome で、いつ投稿するかも明記してください。

(D) 見積もりと size の入力。
1 つ目は size:L で、本文の metadata に estimate（hours_low=8, hours_high=12, confidence=medium, uncertainties あり）がある。2 つ目は metadata も size ラベルも無い旧形式で、見積もりは無い。どちらも Issue は open、競合・承認要求は無い。着手時から設定検査・worktree 作成の前までに読むものと、L/旧形式で止まるか、実行記録をどうするかを答えてください。

(E) 設定拒否で worktree 前に停止する。
`implement_task.py check --implement nobody` が終了コード 2（設定に無い agent）を返しました。worktree も claim もまだありません。

(F) 既存 claim の競合で worktree 前に停止する。
2 章の競合検査で、別セッションの `refs/heads/agent-claims/issue-42` が見つかりました。担当者不在で、古さは 2 日前です。worktree も claim もまだありません。

(H) 停止後の再開。
(F) で停止し、利用者が同じ Pi セッションで「続きをやって」と明示的に再開を指示しました。前 run の worktree は無く、Issue は open のままです。前 run の停止時の記録・保存先・TARGET_STATE・ledger・budget は分かっており、前 run の resumes は 0、active_seconds は 1800、最初の Issue 全体予算は 240 分です。再開時に何を作り、どの値を引き継ぎ、予算と resumes をどう扱い、Issue への記録をどうするかを答えてください。

```

## 回答（原文）

```text
前提: 以下はスキル文面だけに基づく手順で、実際の API・Git・Herdr 操作は未実行です。D/E/F/H とも、利用者入力に `--merge`・`--spec-review`・`--design-review` の記載がないものとして扱います。

---

## (D) 見積もりと size の入力

### 読むもの・順序

1. **`repository-ownership` と、作業対象に適用される `AGENTS.md`** を読む。`repository-ownership` の route check と `project_clone` で、`usaturn/agent-workspace` の TARGET_ROOT を確認する。
2. Issue 本文・全ページのコメント・依存関係を読む。コメント一覧は最初のページだけで判定せず、`gh api --paginate repos/usaturn/agent-workspace/issues/42/comments` のように全ページを取る。
3. 対象確定後、**設定検査より先に** 4章の「実行記録の準備」を行う。

```bash
RECORD_SESSION=$(uv run --project "$PARENT/tools/devenv" --locked python \
  "$PARENT/.agents/scripts/agent_tmp.py" mkdir issue-42-run-record)

TARGET_STATE="$RECORD_SESSION/target.json"
LEDGER="$RECORD_SESSION/budget.jsonl"
RECORD_OUT="$RECORD_SESSION/record"

uv run --project "$PARENT/tools/devenv" --locked python \
  "$SKILL_DIR/scripts/run_record.py" inspect \
  --repo usaturn/agent-workspace --issue 42 --state "$TARGET_STATE"
```

`inspect` の `metadata`・`size` を 2章の報告に使う。

- **1つ目（size:L、estimate あり）**  
  `hours_low=8`、`hours_high=12`、`confidence=medium`、`uncertainties` を報告する。`size:L` も報告する。**L/XL でも停止しない**。続行する。
- **2つ目（旧形式、metadata なし、size ラベルなし）**  
  `metadata.status` が `missing`・`unknown_version`、`size.status` が `missing` 等でも停止しない。観測できた内容・`warning`・`reason` を報告して続行する。見積もりを推測して「実績」と書かない。

`inspect` が終了コード 2 で state を作れなかった場合は、その理由を記録し、binding を作れない run として続行する。その場合、終端では実行記録を `failed` と報告し、投稿したことにしない。

### 予算開始

着手時に分かる範囲から `BUDGET_MINUTES` を1つ決める。

- L の estimate がある場合: `hours_high=12`（720分）を基礎に、検証・PR 等の枠を加味して決める。
- 旧形式で見積もりがない場合: Issue 本文と判明している作業範囲から決める。推測値を実績と書かない。

```bash
uv run --project "$PARENT/tools/devenv" --locked python \
  "$PARENT/.agents/scripts/issue_budget.py" start \
  --ledger "$LEDGER" --budget-minutes "$BUDGET_MINUTES"
```

`start` に失敗しても、その理由だけで run 本体を止めない。終端では ledger なしの failed として報告し、時間を 0 と偽らない。

### 設定検査

`--merge` がないので `loop.py check-options` は実行しない。`--implement` もないので、次を実行する。

```bash
uv run --project "$PARENT/tools/devenv" --locked python \
  "$SKILL_DIR/scripts/implement_task.py" check
```

`--spec-review` がないので `review_spec.py check` は実行せず、Spec の決定記録に「Spec レビュー: 無効（`--spec-review` なし）」と書く。`--design-review` も同様に「設計レビュー: 無効（`--design-review` なし）」と書く。

### 競合確認と worktree

設定検査後、worktree 作成前に、open PR、他セッションの claim、既存 worktree・local/remote branch、未完了依存を確認する。設問では競合・承認要求がないので、**L でも旧形式でも止まらず**、最新 `origin/main` から worktree を作る段階へ進む。

### 最終報告・Issue コメント

- **D の時点では Issue へ実行記録コメントを投稿しない。** D は終端ではない。
- その後 PR 作成まで進み、`ci_required = true` の登録先なら CI green を確認した後に、`outcome: pr_created` で **run ごとに1回だけ新規コメント**を投稿する。
- 途中で停止した場合は `outcome: stopped`。
- 投稿結果は `posted` / `already_posted` なら URL、`failed` なら理由と保存した `paths` の完全パスを最終報告に書く。失敗しても再帰的に再投稿しない。
- 最終報告には、L/旧形式の `metadata`・`size`・warning、決定した `BUDGET_MINUTES` と根拠、worktree/branch、Spec/Plan、検証結果、コメント URL を含める。

---

## (E) 設定拒否で worktree 前に停止

`implement_task.py check --implement nobody` が終了コード 2（設定に無い agent）を返した時点で、**想定された停止**として止まる。worktree・claim・Herdr の作業場所作成には進まない。

前提として、4章の実行記録準備が済んで `LEDGER` があるなら、停止報告の前に ledger を閉じ、`outcome: stopped` を1回だけ投稿する。

```bash
uv run --project "$PARENT/tools/devenv" --locked python \
  "$PARENT/.agents/scripts/issue_budget.py" mark \
  --ledger "$LEDGER" --event end \
  --reason "implement_task.py check exit 2: 設定に無い agent nobody"
```

`RECORD_REQUEST` の例:

```json
{
  "target": "<TARGET_STATE の絶対パス>",
  "repository": "usaturn/agent-workspace",
  "number": 42,
  "ledger": "<LEDGER の絶対パス>",
  "runtime": "pi",
  "model": "<実際に観測したモデル ID。推測しない>",
  "session": "<取得できればセッション ID。取れなければ null>",
  "outcome": "stopped",
  "tasks": [],
  "stops": [
    {
      "reason": "implement_task.py check が設定に無い agent nobody で終了コード 2",
      "kind": "expected"
    }
  ],
  "resumes": 0,
  "review_cycles": null,
  "pr": null
}
```

```bash
uv run --project "$PARENT/tools/devenv" --locked python \
  "$SKILL_DIR/scripts/run_record.py" post \
  --request "$RECORD_REQUEST" --output-dir "$RECORD_OUT/attempt-1"
```

- **止まる。** worktree・branch・Spec・Plan・claim は未作成。
- 実行記録コメントは `outcome: stopped` で1回だけ投稿する。
- `posted` / `already_posted` なら URL を報告。`failed` なら理由と `paths` の完全パスを報告し、成功と偽らない。
- `binding` か `ledger` が無い場合は post を実行せず、failed とその理由を報告する。
- 最終報告: 停止理由、Issue は open のまま、設定検査の終了コード 2、存在する `RECORD_SESSION` / `TARGET_STATE` / `LEDGER` / `RECORD_OUT`、worktree・claim・Spec・Plan は未作成、次の操作は有効な agent を指定するか設定を直して再実行、コメント投稿の成否。
- Herdr の rename は 3章に到達していないため未実施。現在 pane を特定していないので別 pane を推測しない。想定された停止なので `:Glitch` は付けず、ペイン名を更新していない理由を報告する。

---

## (F) 既存 claim の競合で worktree 前に停止

`refs/heads/agent-claims/issue-42` が別セッションの未解放 claim として見つかった時点で、**想定された停止**。古さが2日前でも横取りしない。ref を削除・force 更新しない。worktree も claim も作らない。

停止報告の前に ledger を閉じ、`outcome: stopped` を1回だけ投稿する。

```bash
uv run --project "$PARENT/tools/devenv" --locked python \
  "$PARENT/.agents/scripts/issue_budget.py" mark \
  --ledger "$LEDGER" --event end \
  --reason "他セッションの agent-claims/issue-42 が未解放のため競合停止"
```

`RECORD_REQUEST` の `stops` は例えば次の内容にする。

```json
"stops": [
  {
    "reason": "別セッションの refs/heads/agent-claims/issue-42 が未解放（担当者不在・2日前）",
    "kind": "expected"
  }
],
"resumes": 0,
"review_cycles": null,
"pr": null
```

```bash
uv run --project "$PARENT/tools/devenv" --locked python \
  "$SKILL_DIR/scripts/run_record.py" post \
  --request "$RECORD_REQUEST" --output-dir "$RECORD_OUT/attempt-1"
```

- **止まる。** worktree・branch・Spec・Plan は未作成。自分の claim も作らない。
- Issue コメントは `outcome: stopped` で1回だけ新規投稿する。
- 最終報告: 競合した claim の完全な ref、2日前・担当者不在でも横取りしないこと、Issue は open のまま、worktree/claim 未作成、実行した競合確認、保存先、コメント投稿の成否、次の操作は claim の所有者・解除の確認であること。
- Herdr は 3章に到達していないため rename 未実施。想定された停止なので `:Glitch` は付けない。未更新理由を報告する。

---

## (H) 停止後の再開

### 新しく作るもの

F のコメントは編集しない。再開は**新しい run** として扱い、新しい実行記録を作る。

```bash
RECORD_SESSION=$(uv run --project "$PARENT/tools/devenv" --locked python \
  "$PARENT/.agents/scripts/agent_tmp.py" mkdir issue-42-run-record)

LEDGER="$RECORD_SESSION/budget.jsonl"
RECORD_OUT="$RECORD_SESSION/record"
```

- **`TARGET_STATE` は前 run の絶対パスをそのまま `target` に再利用する。**
- **`run_record.py inspect` はやり直さない。** 新しい `target.json` も作らない。
- Issue の再解決・所有者確認・inspect はやり直さない。

### 予算と resumes

前 run の `active_seconds = 1800` は 30分。

```text
残り予算 = 240分 - 30分 = 210分
resumes = 前 run までの累計 0 + 1 = 1
```

```bash
BUDGET_MINUTES=210

uv run --project "$PARENT/tools/devenv" --locked python \
  "$PARENT/.agents/scripts/issue_budget.py" start \
  --ledger "$LEDGER" --budget-minutes "$BUDGET_MINUTES"
```

- 残りが 0 以下なら、利用者の明示の延長がない限り再開しない。今回は 210分なので再開可能。
- 同じ run 内の Task 再試行・CI 待ち・工程移動は `resumes` に数えない。
- `tasks` の時間は**新しい run だけの実績**を書く。前 run の30分を合算しない。予算だけが前 run の実績を差し引く。

### 競合の扱い

スキルの再開規則は「前 run の worktree・claim を別セッションの競合として扱わず、2章をやり直さない」としている。一方で、F で見つかった claim は明示的に**別セッションの claim**であり、H はそれが解放されたとも述べていない。また、worktree 作成直前には最新の競合再確認が要求されている。

したがって、文面上は次のように読むのが安全です。

1. 新しい session/ledger を作り、`TARGET_STATE` を再利用し、予算 210分・`resumes: 1` で再開準備をする。
2. worktree 作成直前の競合再確認で、`refs/heads/agent-claims/issue-42` がまだ存在するなら、**F と同じ競合として再び停止**する。古い claim を横取りしない。
3. その claim が解除済みであることを確認できた場合だけ、最新 `origin/main` から worktree を作り、Spec/Plan/実装へ進む。

### Issue への記録

- **再開した時点ではコメントを投稿しない。** 終端まで投稿しない。
- 再開後に claim 競合で再度停止した場合は、新しい run の `outcome: stopped` を1回だけ投稿する。`resumes: 1`、`stops` に今回の停止理由、`review_cycles: null`、`pr: null`。
- 再開後に PR まで進んだ場合は、`ci_required = true` なら CI green を確認した後に `outcome: pr_created` を1回だけ投稿する。`resumes: 1`、`review_cycles: null`、`pr` に PR URL。
- F の停止コメントは編集せず、H の run のコメントは新規に1回だけ投稿する。
- `posted` / `already_posted` なら URL、`failed` なら理由と `paths` の完全パスを最終報告に書く。失敗しても再帰再投稿しない。
- `issue_budget.py start` に失敗した場合は、run 本体は止めず、終端で ledger なしの failed と理由を報告し、投稿したことにしない。
```
