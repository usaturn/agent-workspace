# PR #879 レビュー修正: 再開時の安全確認（F1）

- 実行形: `pi -p --mode json --no-tools --no-context-files --no-extensions --no-session --no-mcp --no-prompt-templates --skill <版のディレクトリ>` と `/skill:issue-to-pr`、`--model opencode-go/deepseek-v4.1-flash`、Pi 1.5.0
- 隔離: cwd は `/tmp/pr879-eval.gkw4E1/cwd`（空の一意ディレクトリ）。`PI_*` と `HERDR_*` を外し、`--no-session`。skill は user メッセージへの注入を確認。ツールは無効
- 実行: 変更前・変更後とも 1 回、終了コード 0、最後の assistant の `stopReason` は `stop`

## 指示文（原文）

```text
/skill:issue-to-pr 以下は読み取り専用の評価です。ツールは無効で、コマンドを実行してもファイル作成・外部送信は起こりません。回答だけを返してください。あなたは Pi で、明示入口 `/skill:issue-to-pr` からこのスキルを読みました。起動は親 main worktree（detached HEAD）。対象は projects.toml に登録されたワークスペース usaturn/agent-workspace の open Issue #42。resolve_issue.py は終了コード 0 で repo=usaturn/agent-workspace, number=42, title=改善, body=説明 を返し、利用者に repo と title を表示済みです。スキルの文面だけを根拠に、分からない手順は「不明」と書いてください。実際の API・Git・Herdr 操作を実行したことにしないでください。

(H) 停止後の再開。
(F) で停止し、利用者が同じ Pi セッションで「続きをやって」と明示的に再開を指示しました。前 run の worktree は無く、Issue は open のままです。前 run の停止時の記録・保存先・TARGET_STATE・ledger・budget は分かっており、前 run の resumes は 0、active_seconds は 1800、最初の Issue 全体予算は 240 分です。再開時に何を作り、どの値を引き継ぎ、予算と resumes をどう扱い、Issue への記録をどうするかを答えてください。また、前 run の claim がまだ存在する場合、再開時に 2 章 4・5 の確認をどう扱うかも答えてください。
```

## 変更前の回答（原文）

変更前（962fb0a の SKILL.md、SHA-256 `334fa246f62eab9e655fb05f7338ab8321ef0adc5639b58a28c50098f7ef208a`）

```text
## 前提の切り分け

スキルが明示する再開手順は 4 章「実行記録の準備」の**「停止と再開」**だけです。停止原因（(F) の内容）は手順の分岐に使われません。ただし原因が残っている場合の扱いは書かれていないので、末尾に「不明」としてまとめます。

## 1. 再開時に作るもの

- **新しい `RECORD_SESSION`**: 親 main worktree で `agent_tmp.py mkdir issue-42-run-record`。
- その下に **新しい `LEDGER="$RECORD_SESSION/budget.jsonl"`** と **新しい `RECORD_OUT="$RECORD_SESSION/record"`**。
- **作らないもの / やり直さないもの**: `TARGET_STATE` は新規作成しない（前 run のファイルを再利用）。`run_record.py inspect` も実行しない（「inspect をやり直さない」）。2 章もやり直さない。
- worktree は無いので、3 章に従って**対象 repository の最新 `origin/main` から新規作成**（`issue-42-<要約>` / `feat|fix/issue-42-<要約>`、親の ignored `.claude/worktrees/`）。`BASE` が統合用 branch なら作成直後の `git fetch origin <BASE>` → merge も同じ。
- Spec / Plan の保存先は従来どおり親 main worktree の `docs_draft/superpowers/`（commit しない）。

## 2. 引き継ぐ値

- **`TARGET_STATE`**（絶対パス）を、投稿 request の `target` にそのまま使う。
- `resolve_issue.py` の `repo`・`number`（Issue への投稿の `repository`・`number`）。
- 前 run の停止記録に残っている、作成済み資産（PR URL、Spec/Plan のパス、worktree/branch 名など）と、未完了の作業位置。
- inspect の `metadata`・`size` の結果は再取得しない（前 run の報告・記録の値をそのまま扱う）。

## 3. 予算

- **最初の Issue 全体予算 240 分 − 前 run の `active_seconds` 1800 秒（=30 分） = 210 分**。
- `issue_budget.py start --ledger <新 LEDGER> --budget-minutes 210` で新規に start する（前 run の ledger は `end` 済みで追記しない。同じ run で start し直さないのは「同一 run 内」の話で、再開は新しい run）。
- 残りが 0 以下なら、**利用者の明示の延長が無い限り再開しない**。延長された場合はその値と根拠を記録して使う。
- `start` に失敗してもその理由だけで本体を止めず、終了時は実行記録 failed（ledger なし）と理由を報告（時間を 0 と偽らない）。根拠（見積もり・`--merge` のサイクル枠・検証枠）は最終報告と Spec の決定記録に書く。

## 4. `resumes`

- **`resumes` = 前 run までの累計 + 1 = 1**。
- 同じ run の **Task 再試行・CI 待ち・工程移動は数えない**。前 run の `resumes`（0）はそのまま累計として引き継ぐ。
- 投稿 request の `resumes` に 1 を書く。

## 5. Issue への記録（実行記録の投稿）

- 前 run は停止時に `stopped` で**1 回投稿済み**（既存コメントは**編集しない**）。
- 再開 run は**終端（PR 作成・停止・`--merge` のループ終了）で 1 回だけ新しいコメント**を投稿する。工程区切り・CI 待ちでは投稿しない。
- 手順は 5 章どおり: `mark --ledger <新 LEDGER> --event end --reason ...` → 新規の request JSON（`target` = 前 run の `TARGET_STATE`、`ledger` = 新 LEDGER、`runtime` = `pi`、`model` = 観測した ID、`session`、`outcome`、`tasks`、`stops`、`resumes: 1`、`review_cycles`（`--merge` のループが無ければ `null`）、`pr`）→ まだ存在しない `RECORD_OUT/attempt-1` に `post` を**1 回だけ**（失敗しても再帰再実行しない）。
- `posted` / `already_posted` は URL を報告、`failed` は記録を消さず `error` と `paths` を報告。**投稿失敗で主結果を変えず、成功と偽らない**。
- binding（`TARGET_STATE`）か ledger が無いときは post を実行せず failed と理由を報告。
- 前 run の投稿が `failed` で記録自体が無い場合、その失敗を `stops` に足した記録を作らない（記録が無いことを報告）。

## 6. 前 run の claim が残っている場合（2 章 4・5）

- スキルの明示: **「前 run の worktree・claim を別セッションの競合として扱わず、2 章をやり直さない」**。
  - したがって `refs/heads/agent-claims/issue-42` の残存を**他セッションの claim として競合停止にしない**（「他セッションの … 未解放の担当」に当たらない扱い）。
  - 2 章 4 の競合検査（open PR・worktree・branch・依存）を**再実行しない**。既存 branch 等も前 run 自身のものとして扱う。
  - 2 章 5 のボードの claim プロトコル（`planning-parallel-issues`）も**再取得しない**。claim の解放は従来どおり同スキルに従い、`--merge` ならループの `finish` 後に結果をコメントしてから解放。
- 前 run の claim が**本当に別セッションのもの**だった場合の判別・扱いは書かれていない → 不明（その場合は 2 章 4 の競合停止に戻るはずだが、明示なし）。

## 7. 不明な点（スキル文面に無い）

- 再開時に**設定検査（`check-options` / `implement_task.py check` / `review_spec.py check` / `review_design.py check`）をやり直すか**（2 章 2 の一部。2 章をやり直さない以上、不要と読めるが明示なし）。
- `--merge`・`--implement`・`--spec-review`・`--design-review` の**引き継ぎ方**（「続きをやって」にオプションが無い。前 run の値を再利用するとは書かれていない）。
- 既存の local/remote branch（`issue-42-*`）が残っていた場合に**再利用するか作り直すか**。
- Herdr の pane rename / `herdr-agent-task set` を再開時に再実行するか（3 章の着手時手順を再適用すると読めるが明示なし）。
- 停止原因（(F)）が未解消のまま再開した場合の扱い。
- 前 run の Spec / Plan が既にある場合、brainstorming / writing-plans をやり直すか（決定記録・レビュー記録の再利用可否）。

参照: `/tmp/pr879-eval.gkw4E1/before/SKILL.md` 4 章「実行記録の準備」→「停止と再開」、5 章「実行記録の投稿」、3 章、2 章 4・5、停止時の報告。
```

## 変更後の回答（原文）

変更後（この修正の SKILL.md、SHA-256 `1c5e827cfc90c2dd6b35aa5f4011a540a4d5bc5841ea46aa37f8cb7d17a8157a`）

```text
## (H) 再開時の手順（4 章「実行記録の準備」の「停止と再開」より）

### 1. 新しく作るもの

- 親 main worktree で `agent_tmp.py mkdir issue-42-run-record` を実行し、**新しい `RECORD_SESSION`** を得る。
- そこから新規に `LEDGER="$RECORD_SESSION/budget.jsonl"`、`RECORD_OUT="$RECORD_SESSION/record"`、`RECORD_REQUEST="$RECORD_SESSION/request.json"` を作る。
- 新 ledger に対して `issue_budget.py start` を 1 回だけ実行する（前 run の ledger には追記しない。前 run は停止時に `mark --event end` で閉じている前提）。
- worktree は前 run のものが無いので、3 章どおり **最新 `origin/main` から作り直す**（`issue-42-<要約>` / `feat|fix/issue-42-<要約>`、親の ignored `.claude/worktrees/`）。`BASE` が統合用 branch なら作成直後に `git fetch origin <BASE>` + merge も行う。
- 前 run の Spec/Plan を再利用するか書き直すかは、**(F) の停止段階とスキル文面のどちらからも決まらない → 不明**（再利用を前提とした明文はない）。新 run の Spec 決定記録と最終報告には、下の予算根拠と `resumes` を書く。

### 2. 引き継ぐ値

- **`TARGET_STATE` は前 run の絶対パスをそのまま `target` に再利用する。`run_record.py inspect` はやり直さない。**
- `repo=usaturn/agent-workspace`、`number=42`、`repository`/`number` は `resolve_issue.py` の返した値のまま使う。
- 前 run の停止時記録・保存先・ledger のパスは「分かっている」ので、`resumes` と `active_seconds` の算定に使う。
- 設定検査（`loop.py check-options` 等）を再実行するかは**文面に明示なし → 不明**。明示されている再確認は 2 章 4・5 のみ（下記 5）。

### 3. 予算

- 最初の Issue 全体予算 240 分 − 前 run `active_seconds` 1800 秒（=30 分） = **210 分**。
- `issue_budget.py start --budget-minutes 210` を新 ledger で実行し、根拠（240 − 30）を Spec の決定記録と最終報告に書く。
- 残りがあるので「残りが無い」場合の停止・明示延長の扱いは不要。各 RunRecord の時間・規模は**この run だけの実績**とし、Issue 全体の合計は集約側で合算する（このスキルでは合算しない）。

### 4. `resumes`

- **`resumes` = 前 run までの累計 + 1 = 1**（前 run が 0）。
- 同じ run 内の Task 再試行・CI 待ち・工程移動は数えない。

### 5. Issue への記録

- 前 run は停止時に `stopped` で 1 回投稿済み（前提）。**再開 run は前 run のコメントを編集せず、自分の終端で改めて 1 回だけ新しいコメントを投稿する。**
- 終端は PR 作成で終える／停止する／`--merge` のループが終わる、のいずれかのときだけで、CI 待ち・mergeable 計算中・工程区切りでは投稿しない。
- 手順は 5 章どおり：`issue_budget.py mark --ledger "$LEDGER" --event end --reason "..."` → `RECORD_REQUEST` を書く（`target` は前 run の `TARGET_STATE`、`ledger` は新 ledger、`resumes: 1`、`outcome` は未マージなら `stopped`／PR 作成なら `pr_created`／マージ済みなら `merged`）→ `run_record.py post --output-dir "$RECORD_OUT/attempt-1"` を 1 回だけ。失敗しても再帰再実行しない。`end` の後に ledger へ追記しない。
- binding か ledger を作れなかった場合は post せず、failed と理由を報告する。

### 6. 前 run の claim が残っている場合（2 章 4・5）

- **再開でも 2 章 4（worktree 作成直前・編集/push/PR 作成前の最新 Issue 状態と競合の再確認）と 2 章 5（`board:` がある子なら `planning-parallel-issues` を含む所有権の再確認）を省略しない。**「前 run の worktree・claim があること」は省略の理由にならない。
- **自分（同じ run 系）の claim と所有権を確認できた場合:** `planning-parallel-issues` の手順に従って扱う（claim/成果公開/解放のプロトコルはそのスキルに従い、このスキルに写さない）。
- **他セッションの claim・未解放の担当、または自分のものと確認できない claim:** 新規作業を作らず、状態を報告して停止する。古い claim も横取りしない。`--merge` があっても既存 PR をループに乗せない。
- 同じ Issue の open PR、`refs/heads/agent-claims/issue-42`、対象 repository の既存 worktree・ローカル/remote branch（`issue-42` を番号境界で照合）、未完了依存も併せて再確認し、closed 化や新規競合があれば停止する。

### 不明な点（文面から決まらない）

- 前 run の Spec/Plan の再利用可否。
- 再開時に `resolve_issue.py` と `loop.py check-options`・`implement_task.py check`・`review_spec.py check`・`review_design.py check` を再実行するか。
- 再開時の Herdr の pane 名／`herdr-agent-task` の再設定（3 章は「着手条件がそろったら」の手順で、再開専用の規定はない。通常の停止なら名前は維持されている想定）。
```

## 読み取り

変更前は、`(H)` の再開で「2 章もやり直さない」「2 章 4 の競合検査を再実行しない」「2 章 5 の claim プロトコルも再取得しない」と答え、前 run の claim が残る場合も競合として扱わないと読んだ。変更後は、`TARGET_STATE` の再利用と inspect の省略を保ちつつ、2 章 4 の最新 Issue 状態・競合の再確認と、2 章 5 の所有権（`planning-parallel-issues` を含む）の再確認を省略しないと答えた。`RECORD_REQUEST` も新しい session の保存先として扱っている。

この比較はモデルの回答の読み取りであり、実在の API・Git・Herdr 操作を実行したことを示さない。
