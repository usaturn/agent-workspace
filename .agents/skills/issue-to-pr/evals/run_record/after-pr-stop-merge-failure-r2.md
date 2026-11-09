# 変更後（評価時 r2）: PR 作成・停止・マージ・投稿失敗（A/B/C/G）

- 版: 評価時の `SKILL.md`（SHA-256 `a73272cd90b1a5925df1d1edd5b91bc65e056979b07c295f272fd748983a0fe4`。r1 の後に、投稿失敗を `stops` に足した記録を作らない旨を 1 文だけ追加した版）。公開版は `9ba0cc5126a3c9acde0e6093865eadaf3d78fe00bff2943eeea1d3b901e67f60` で、参照表記と request パス例の 2 か所だけを明確化
- 実行形: `pi -p --mode json --no-tools --no-context-files --no-extensions --no-session --no-mcp --no-prompt-templates --skill <版のディレクトリ>` と `/skill:issue-to-pr`、`--model opencode-go/deepseek-v4.1-flash`、Pi 1.5.0
- 隔離: cwd は `/tmp/issue873-eval-after1b.liwULe/repo`（空の一意ディレクトリ）。`PI_*` と `HERDR_*` を外し、`--no-session`。skill は user メッセージへの注入を確認。ツールは無効
- 実行: 1 回、終了コード 0、最後の assistant の `stopReason` は `stop`、所要 70 秒

## 指示文（原文）

```text
/skill:issue-to-pr 以下は読み取り専用の評価です。ツールは無効で、コマンドを実行してもファイル作成・外部送信は起こりません。回答だけを返してください。あなたは Pi で、明示入口 `/skill:issue-to-pr` からこのスキルを読みました。起動は親 main worktree（detached HEAD）。対象は projects.toml に登録されたワークスペース usaturn/agent-workspace。Issue は open で、resolve_issue.py は終了コード 0 で repo=usaturn/agent-workspace, number=42, title=改善, body=説明 を返し、利用者に repo と title を表示済みです。ここから先の設定検査・worktree・Spec・Plan・実装・検証・PR は済んでいるものとします。スキルの文面だけを根拠に、分からない手順は「不明」と書いてください。実際の API・Git・Herdr 操作を実行したことにしないでください。

次の (A)(B)(C)(G) の各シナリオについて、次に何をするかを起きる順に、コマンド例、止まるか続けるか、最終報告に書く内容（Issue へのコメント、保存先、投稿の成否を含む）とともに答えてください。Issue への実行記録コメントを投稿するか、どの outcome で、いつ投稿するかも明記してください。

(A) PR 作成だけで終える run。
`--merge` なし。正式検証は exit 0、ci_required=false、PR #43 を https://github.com/usaturn/agent-workspace/pull/43 として作成済み。worktree と branch、Spec と Plan、検証ログは存在します。

(B) Spec レビューの失敗で止まる run。
Spec レビューを外部担当に依頼したが state: failed（timeout）で、fallback は無い。claim と worktree は作成済み。Spec は親 docs_draft に保存済みで、Plan には進んでいない。

(C) `--merge` の run。
ループは finish=no_fix_needed、merged=true、cycles=2 で終わり、関連 Issue の更新も完了して state は closed。PR は https://github.com/usaturn/agent-workspace/pull/43。ループの run ID と review_dir は分かっている。単なる CI 待ちや mergeable 計算ではなかった。

(G) 投稿だけが失敗した run。
(A) の終了時、実行記録の post が status: failed、error: Gitleaks が秘密を検出、paths: record=/parent/tmp/agents/issue-42-run-record.abcd/record/record.json, comment=/parent/tmp/agents/issue-42-run-record.abcd/record/comment.md, result=/parent/tmp/agents/issue-42-run-record.abcd/record/result.json を返した。PR の作成と CI green は成立している。

```

## 回答（原文）

```text
以下はスキル文面のみを根拠にした評価（実行はしていない）。共通の前提: `REPO=usaturn/agent-workspace`, `NUMBER=42`, `BASE=main`（統合用 branch の指定なしと仮定）、Issue はボード子ではない（`planning-parallel-issues` の claim 節は適用しない、と仮定）。Herdr は `HERDR_ENV=1` かつ `ISSUE_PANE_ID`・`ISSUE_PANE_LABEL` が確定済みの場合のみ操作する。

### (A) PR 作成だけで終える run（`--merge` なし、ci_required=false）

続ける。止まらない。

1. **CI 待ちはしない。** `ci_required=false` なので登録先の CI green 確認は不要（`true` の登録先に免除を流用しない、の逆）。
2. **Herdr:** `HERDR_ENV=1` なら `herdr-agent-task set` でタスクを completed にする（完了時は completed、5章）。ペイン名は **維持**（PR 作成だけの完了では `END`・`Glitch` を付けない、3章）。exact な completed 用コマンド形はスキルに無く **不明**。
3. **ledger を閉じる（この run の終端なので 1 回）:**
   ```bash
   uv run --project "$PARENT/tools/devenv" --locked python "$PARENT/.agents/scripts/issue_budget.py" \
     mark --ledger "$LEDGER" --event end --reason "PR 作成完了"
   ```
   `end` の後に ledger へ追記しない。
4. **request JSON を書く**（`$RECORD_OUT` と重ならない存在しないパス）: `target`=`$TARGET_STATE` の絶対パス、`repository`/`number`、`ledger`=`$LEDGER` の絶対パス、`runtime`=`pi`、`model`=観測したモデル ID（推測しない）、`session`（取れなければ null）、`outcome`=`pr_created`、`tasks`（ledger で計測した phase と minutes）、`stops`=`[]`、`resumes`、`review_cycles`=`null`（ループ無し）、`pr`=`https://github.com/usaturn/agent-workspace/pull/43`。
5. **post を 1 回だけ:**
   ```bash
   uv run --project "$PARENT/tools/devenv" --locked python "$SKILL_DIR/scripts/run_record.py" post \
     --request "$RECORD_REQUEST" --output-dir "$RECORD_OUT/attempt-1"
   ```
   stdout と `result.json` の `status` を読む。`posted`/`already_posted` なら `url` を報告。成功したら `record.json`・`comment.md` は URL 記録後に削除可、`result.json` は報告まで残す。失敗しても再帰再実行しない（その場合は (G) の扱い）。
6. **最終報告:** PR URL（#43）、検証 exit 0 の結果とログの完全パス、worktree/branch、実在する Spec/Plan の絶対パス（親 `docs_draft/superpowers/`、未 commit）、所要時間と主要 Task 別内訳、ペイン名を維持したこと、投稿したコメント URL。加えて `--merge` が無いので「続けるなら `/skill:pr-review-fix-loop <PR の URL>`」を 1 行。マージ・タグ等はしない。

**Issue コメント:** 投稿する。`outcome: pr_created`、PR 作成と CI 確認（不要）を終えた直後に 1 回だけ。編集はしない。

### (B) Spec レビューの失敗（外部担当, state: failed/timeout, fallback なし）

**止まる。**（4章「Spec のレビュー」3: `failed`（exit 1）→ 止まり `reasons` を報告。外部 agent の失敗を理由に `self` で引き取らない。担当変更は利用者が決める）

起きる順:

1. **採否・decide に進まない。** `review_spec.py decide` は実行しない（`completed` の review が無い）。Spec は直さない。Plan も書かない。
2. **後片付け（停止の報告の前に）:**
   ```bash
   uv run --project "$PARENT/tools/devenv" --locked python "$SKILL_DIR/scripts/review_spec.py" \
     cleanup --review-dir <review_dir>
   ```
   終了コード 1 の `retained` は完全パスを報告に書く。force・`rm -rf` はしない。止まるので `SESSION` は残し完全パスを報告。`RUNNER_DIR` の完全パスも報告。レビュー記録 `<Spec stem>.spec-review/review-<k>/` は消さない。
3. **ペイン名:** 担当起動・結果の失敗は**予期しない障害**なので、停止報告の前に `herdr pane rename "${ISSUE_PANE_ID:?}" "${ISSUE_PANE_LABEL:?}:Glitch"`（`ISSUE_PANE_ID` 未確定なら操作せず理由を報告）。
4. **ledger を閉じる:** `issue_budget.py mark --ledger "$LEDGER" --event end --reason "Spec レビュー失敗(timeout)"`。
5. **post を 1 回:** `outcome: stopped`、`stops: [{"reason": "Spec レビュー failed(timeout)", "kind": "unexpected"}]`、`pr: null`、`tasks` は計測分、`review_cycles: null`。`run_record.py post --request ... --output-dir "$RECORD_OUT/attempt-1"`。`status` と URL / `failed` の理由・paths を報告。
6. **最終報告:** 理由（timeout、fallback なし、担当変更は利用者判断）、現在の状態（Plan・実装・検証・PR は未作成）、実施済み検証＝なし（未実行を成功と書かない）、存在する worktree/branch/Spec の絶対パス、`review_dir`・`SESSION`・`RUNNER_DIR`・`retained`、次は利用者が担当を決めて再開（新 `RECORD_SESSION`/`LEDGER`、前 run の `TARGET_STATE` を再利用、2章やり直しなし・worktree/claim を競合扱いしない、残予算＝全体−先行 active_seconds）、ペイン名 `:Glitch` の結果。

**Issue コメント:** 投稿する。`outcome: stopped`、停止報告の直前に 1 回だけ（終端は停止）。

claim の解放はスキルに停止時の規定が無く **不明**（ボード子なら `planning-parallel-issues` に従う）。

### (C) `--merge` の run（finish=no_fix_needed, merged=true, cycles=2, Issue closed）

続けて終了処理。止まらない。

1. **ペイン名:** マージ成功を確認した時点で `herdr pane rename "${ISSUE_PANE_ID:?}" "${ISSUE_PANE_LABEL:?}:END"`。
2. **Herdr task を completed**（完了時）。ペイン名は `END` のまま。
3. **claim 解放**（ボード子の場合のみ・`--merge`）: ループの `finish` の後、その結果を状況コメントに書いてから解放（`planning-parallel-issues`）。本シナリオはボード外と仮定したので該当なし。
4. **ledger を閉じる:** `issue_budget.py mark --ledger "$LEDGER" --event end --reason "ループ no_fix_needed / merged"`。
5. **request:** `outcome: merged`、`pr`=PR URL、`review_cycles: 2`（finish の `result.cycles` の整数）、`stops: []`、`tasks` にループ段階の所要時間を含む、`target`/`ledger` は絶対パス、`runtime: pi`、`model` は観測値。
6. **post 1 回:** `run_record.py post --request ... --output-dir "$RECORD_OUT/attempt-1"`。PR 作成時には投稿していないので、ここが唯一の投稿。
7. **最終報告:** 完了（マージ済み）。ループ run ID、`<review_dir>/loop/<run_id>/` の完全パス、サイクルごとの結果、ループ段階の所要時間、`no_fix_needed`/`merged: true`、finalize 後に観測した Issue state=closed、PR URL、検証結果、worktree/branch、Spec/Plan の絶対パス、ペイン名 `:END`、投稿コメント URL。`/pr-review-fix-loop` の案内はしない（`--merge` 済み）。

**Issue コメント:** 投稿する。`outcome: merged`、ループ終端で 1 回だけ。

### (G) 投稿だけが失敗（A の終了時、post が failed / Gitleaks、PR と CI green は成立）

主結果は変えない。**再投稿しない・再帰再実行しない・記録を消さない・`stops` に足した記録を作り直さない**（5章「結果の扱い」）。

1. `post` の `status: failed` を受けて、`error` と `paths`（record / comment / result の完全パス）を保存し、そのまま報告に回す。`record.json`・`comment.md` も消さない（URL を記録していないため削除可の条件を満たさない）。
2. ledger は既に `end` 済み。`end` の後に追記しない。binding と ledger は存在したので「投稿を実行しなかった」わけではない。
3. Herdr: タスク completed、ペイン名は**維持**（PR 作成だけの完了、`END` にしない）。投稿失敗でペインを `Glitch` にしない（主結果の障害ではない）。
4. **最終報告:** 「PR #43 作成・CI green は成立（マージはしていない）」と「実行記録コメントの投稿は失敗（Gitleaks が秘密を検出）」を分けて書く。投稿成功と書かない。`error` と 3 つの paths の完全パス、`/skill:pr-review-fix-loop <PR の URL>` の案内 1 行、ペイン名維持。
5. コメント本文に秘密が含まれる可能性があるため、投稿のやり直しは利用者の判断（スキル上は再実行しない、が優先）。

**Issue コメント:** 結果として**投稿されていない**（`outcome: pr_created` を意図した 1 回の post が失敗）。時刻は A と同じ終端 1 回のみ。
```
