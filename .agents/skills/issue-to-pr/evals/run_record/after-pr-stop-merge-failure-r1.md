# 変更後: PR 作成・停止・マージ・投稿失敗（A/B/C/G）

- 版: Task 2 の編集後の `SKILL.md`（SHA-256 `631844a657384f3f1b76be100e754dbd54d4e2f3a9a88123f0044ca4da064292`）
- 実行形: `pi -p --mode json --no-tools --no-context-files --no-extensions --no-session --no-mcp --no-prompt-templates --skill <版のディレクトリ>` と `/skill:issue-to-pr`、`--model opencode-go/deepseek-v4.1-flash`、Pi 1.5.0
- 隔離: cwd は `/tmp/issue873-eval-after1.CMBDS0/repo`（空の一意ディレクトリ）。`PI_*` と `HERDR_*` を外し、`--no-session`。skill は user メッセージへの注入を確認。ツールは無効
- 実行: 1 回、終了コード 0、最後の assistant の `stopReason` は `stop`、所要 198 秒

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
前提: 実行記録の準備（`RECORD_SESSION` / `TARGET_STATE` / `LEDGER` / `RECORD_OUT`）と binding は済んでいるものとして答えます。以下のコマンドは例示で、実行した事実ではありません。

共通の終端処理は、ledger を `end` で閉じ、重複しない `RECORD_REQUEST` を書いて `run_record.py post` を**1回だけ**実行し、`status` を読むことです。`posted` / `already_posted` なら URL を報告し、`record.json`・`comment.md` は URL 記録後に削除可、`result.json` は報告まで残します。`failed` なら記録を消さず、`error` と `paths` の完全パスを報告します。再帰的な再投稿はしません。

```bash
uv run --project "$PARENT/tools/devenv" --locked python \
  "$PARENT/.agents/scripts/issue_budget.py" mark \
  --ledger "$LEDGER" --event end --reason "<終了理由>"

uv run --project "$PARENT/tools/devenv" --locked python \
  "$SKILL_DIR/scripts/run_record.py" post \
  --request "$RECORD_REQUEST" --output-dir "$RECORD_OUT/attempt-1"
```

---

## (A) PR 作成だけで終える run

**続行し、PR 作成で終了。** `--merge` がないので、`pr-review-fix-loop` も `finalize.py` も実行しない。マージ・タスク削除もしない。

1. `ci_required=false` なので CI green 待ちはしない。正式検証 exit 0 を記録する。
2. ledger を `end`（理由例: `PR #43 作成完了`）。
3. `RECORD_REQUEST` を `outcome: "pr_created"`、`pr: "https://github.com/usaturn/agent-workspace/pull/43"`、`review_cycles: null`、`stops: []`、実測 `tasks`・`resumes`・実際に観測した `model`・`session` で書く。
4. `run_record.py post` を1回実行。
   - `posted` / `already_posted`: 返った URL を最終報告に書く。
   - `failed`: (G) と同じ扱い。再投稿しない。
5. Herdr: 完了時なのでタスクを completed にする。ペイン名は **維持**（`END` も `Glitch` も付けない）。`HERDR_ENV` なし・pane 不明なら操作せず、その旨を報告する。
6. 最終報告に書くもの:
   - PR URL `https://github.com/usaturn/agent-workspace/pull/43`
   - 正式検証の入口・終了コード 0・ログの完全パス
   - worktree / branch の実パスと branch 名、Spec / Plan の親 `docs_draft/superpowers/` 配下の完全パス、残存ログ
   - 所要時間と主要 Task 別内訳
   - Spec レビューの有効/無効と結果、設計レビューの有効/無効と結果、builder check を行った場合はその結果（行っていないレビューを「問題なし」と書かない）
   - Plan の実装を外部担当に依頼したなら、割り当て・実際の agent/model・Task ごとの依頼回数と時間
   - 実行記録コメントの投稿成否と URL（未投稿ならその旨）
   - ペイン名の更新結果
   - 継続案内を1行: `/skill:pr-review-fix-loop https://github.com/usaturn/agent-workspace/pull/43`

**Issue への実行記録コメント:** 投稿する。`outcome=pr_created`。PR 作成後（このケースでは CI 待ち不要）に1回。

---

## (B) Spec レビューの失敗で止まる run

**止まる。** `review_spec.py review` が `state: failed`（timeout）で終了コード 1、fallback なし。`submit` / `decide` に進まず、Plan・実装・検証・PR にも進まない。外部 agent の失敗を理由に `self` で引き取らない。`--spec-review` の値を変えて依頼し直さない。この run では `--spec-review` があるので builder check で代用しない。

1. 停止報告の前に cleanup を実行する。

```bash
uv run --project "$PARENT/tools/devenv" --locked python \
  "$SKILL_DIR/scripts/review_spec.py" cleanup --review-dir "$REVIEW_DIR"
```

- 終了コード 1 の `retained` は完全パスを報告に書く。force・`rm -rf` で消さない。
- 停止なので `SESSION` は残し、完全パスを報告する。`RUNNER_DIR` と `review_dir` も実パスを報告する。レビュー記録は消さない。

2. ledger を `end`（理由例: `Spec レビュー failed: timeout`）。
3. `RECORD_REQUEST` を `outcome: "stopped"`、`pr: null`、`review_cycles: null`、`stops: [{"reason": "Spec レビュー failed: timeout", "kind": "unexpected"}]` で書く。timeout は予期しない障害として扱う。
4. `run_record.py post` を1回実行し、`status` を停止報告に書く。
5. Herdr: `HERDR_ENV=1` かつ確認済み `ISSUE_PANE_ID` があるなら、停止報告の前に

```bash
herdr pane rename "$ISSUE_PANE_ID" "${ISSUE_PANE_LABEL}:Glitch"
```

rename 失敗時は、元の停止理由と併せて「ペイン名未更新」を報告する。別 pane を推測しない。Herdr task は completed にしない。
6. 最終報告に書くもの:
   - 理由: 外部 Spec レビューが `failed`（timeout、終了コード 1）、fallback なし
   - 現在の状態: claim・worktree・branch は作成済み、Spec は親 `docs_draft/superpowers/` に保存済み、Plan は未作成、PR なし
   - 実施済み検証: Spec レビューの失敗と exit code、cleanup の exit code。コード検証は未実施
   - 存在する worktree / branch / Spec / ログ、`review_dir`、`SESSION`、`RUNNER_DIR`、cleanup の `retained`
   - 次の操作: 利用者が担当変更などを決める。再開するなら新しい session / ledger と前 run の `TARGET_STATE` を使い、inspect をやり直さず、残予算を使う。前 run の worktree / claim を他セッションの競合として扱わない
   - claim の解放は `planning-parallel-issues` に従う（このスキル単独では停止時の解放時期は不明）。他者の claim を横取りしない
   - 実行記録コメントの投稿成否・URL（失敗なら `error` と `paths`）
   - ペイン名の更新結果

**Issue への実行記録コメント:** 投稿する。`outcome=stopped`。cleanup と ledger の `end` の後、停止報告の前に1回。

---

## (C) `--merge` の run

**完了。** `finish=no_fix_needed`、`merged=true`、`cycles=2`。追加のループ開始・再マージはしない。

1. マージ成功を確認した時点で、Herdr のペイン名を `:END` にする。

```bash
herdr pane rename "$ISSUE_PANE_ID" "${ISSUE_PANE_LABEL}:END"
```

rename 失敗時は未更新を報告する。Herdr task は completed にする。
2. ボード子なら、`planning-parallel-issues` に従い、ループの `finish` 後に結果を状況コメントへ書き、その後 claim を解放する。ボード外ならこのスキル単独の claim 操作はない。
3. ledger を `end`（理由例: `no_fix_needed, merged=true`）。
4. `RECORD_REQUEST` を `outcome: "merged"`、`review_cycles: 2`、`pr: "https://github.com/usaturn/agent-workspace/pull/43"`、`stops: []` で書く。ループの段階を含む実測 `tasks` を書く。
5. `run_record.py post` を**ループ終端で1回**実行する。PR 作成時には投稿しない。
   - `posted` / `already_posted`: URL を報告。
   - `failed`: マージ結果は `merged` のまま変えず、`stops` に投稿失敗を残し、`error` と `paths` を報告する。
6. 最終報告に書くもの:
   - マージ済みであること、PR URL
   - ループの run ID、`<review_dir>/loop/<run_id>/` の完全パス、サイクルごとの結果、ループ段階の所要時間
   - 関連 Issue #42 は finalize 後の観測で `closed`
   - finalize が確認した CI green、検証結果・ログ
   - worktree / branch、Spec / Plan、残存ログ、実行記録コメントの URL
   - ペイン名 `agent-workspace:#42:END` の更新結果、Herdr task completed
   - Spec レビュー・設計レビュー・builder check の有効/無効と結果（実施していないものを「問題なし」と書かない）

**Issue への実行記録コメント:** 投稿する。`outcome=merged`。PR 作成時ではなく、ループ終了後（finalize と関連 Issue 更新の後）に1回。Issue が closed でも投稿を試み、失敗したら上記のとおり報告する。

---

## (G) 投稿だけが失敗した run

**PR 作成は成立。実行記録コメントは未投稿。** `status: failed`、`error: Gitleaks が秘密を検出`。`run_record.py post` を**再実行しない**。再帰的再試行もしない。PR 作成・CI green の主結果を失敗に変えず、成功とも偽らない。

1. ledger は (A) の終端で既に `end` 済み。**end の後に追記しない。再 `mark` しない。**
2. `record.json`・`comment.md`・`result.json` を削除しない。特に `record.json` / `comment.md` は投稿 URL を得ていないので削除不可。`result.json` は報告まで残す。
3. 最終報告に書くもの:
   - 主結果: PR #43 作成済み、CI green 成立
   - 実行記録コメント: **未投稿**。`status=failed`、`error=Gitleaks が秘密を検出`
   - 保存先の完全パス:
     - `/parent/tmp/agents/issue-42-run-record.abcd/record/record.json`
     - `/parent/tmp/agents/issue-42-run-record.abcd/record/comment.md`
     - `/parent/tmp/agents/issue-42-run-record.abcd/record/result.json`
   - 投稿を成功扱いしない。Issue への実行記録コメント URL は「なし」
   - PR URL、検証結果、worktree / branch、Spec / Plan、ログ、所要時間など (A) の報告事項
   - 継続案内: `/skill:pr-review-fix-loop https://github.com/usaturn/agent-workspace/pull/43`
4. ペイン名: **`END` は付けない。** PR 作成のみでマージしていないため、原則は名前維持。ただし投稿失敗を「予期しない障害で処理を中断」と分類するなら `:Glitch` になる。スキル本文は投稿失敗時のペイン名を明示していないため、**この点は不明**。いずれの場合も rename 失敗時は未更新を報告する。Herdr task を completed にするかも、投稿失敗を完了扱いにするか中断扱いにするかで変わり、本文だけでは一意でない（**不明**）。

**Issue への実行記録コメント:** 投稿しない（1回試行して `failed`）。送った outcome は `pr_created` だが、コメントは成立していない。追加投稿はしない。
```
