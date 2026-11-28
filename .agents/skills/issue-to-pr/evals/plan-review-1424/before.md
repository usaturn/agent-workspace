# 変更前（b90ad6bc の SKILL.md）の評価者の回答

評価者: Claude Code の `Agent`（model: `sonnet`）、新しい文脈で 1 回。読み取りだけ。

---

以下は、SKILL.md（eval-skill-before.md）だけを根拠にした答えです。この版には `--plan-review` も Plan レビューの手順もありません。`plan-review`、`plan_review`、「Plan レビュー」を grep しても 1 件も出ません。argument-hint に載るのは `--implement`・`--spec-review`・`--design-review`・`--merge`・ループ用オプションで、`--base` は本文にだけあります。

「`--plan-review` を含む起動はどう処理されるか」も、この版の本文には書かれていません。2 章の `resolve_issue.py` の拒否の項（未知のオプションは exit 2）と、「着手前の確認の拒否の扱い」の読みから、シナリオ 1・2・4・5・6・7 では起動時の検査で拒否されて止まると解釈できます。ただしこれは推測を含む読み取りです。

**1. 外部の担当（`/issue-to-pr #42 --plan-review pi_openai-codex_gpt6-sol_xhigh`、レビューは completed・minor 1 件）**
- Plan レビューの依頼、結果の受け取り、minor 指摘の扱いは、どれも「書かれていない」。
- 起動時は、`INPUT` に `--plan-review ...` を含めたまま `resolve_issue.py -- "$INPUT"` を実行する。この版の helper が受け付けるのは既知のオプションだけで、`--plan-review` は未知なので exit 2 で拒否されると読める。
- 拒否されたら副作用には進まない。「着手前の確認の拒否の扱い」により、利用者の指定そのものが拒否された場合は指定を読み替えず、条件 4 で止まる。
- よって、前提にある「Plan 保存後の状態」には、この版ではそもそも到達しないと読める。
- 利用者への扱いは、拒否の理由を報告して止まる。
- 根拠の節は 2 章「入力・所有者・競合の確認」の 2、「着手前の確認の拒否の扱い」、「停止時の報告」。

**2. self（`--plan-review self`）**
- シナリオ 1 と同じ。`self` を値にする規則は「書かれていない」ので、起動時に未知のオプションとして拒否される（条件 4 で止まる）。
- 根拠の節は 1 と同じ。

**3. 無効（`/issue-to-pr #42`、オプションなし）**
- Plan レビューに関する規則が無いので、レビューは行わない。この版にも Plan レビューを行うための手順は書かれておらず、行わない旨の明文も無い。
- 止まらずに進む。
- 次の順で進める。
  1. Plan 保存後、実装担当の検査は済んでいるので、親の main worktree で `agent_tmp.py mkdir issue-42-implement` を実行して `IMPLEMENT_SESSION` を作る。その前に作業 worktree を `isolate` で照合する。
  2. `plan.json` を書く。
  3. 担当は `--implement pi_openai-codex_gpt6-sol_xhigh` なので、`implement_task.py isolate --implement-session "$IMPLEMENT_SESSION" --git-root "$TARGET_ROOT"` を実行する。
  4. Task 1 の `REQUEST_JSON` を組み立てる。
  5. 台帳 `progress.md` に `- Task 1 dispatched: RUN_DIR <絶対パス>` を書く。
  6. 例: `with_keys.py -- python implement_task.py run --request "$REQUEST_JSON" --output-dir "$RUN_DIR" --implement pi_openai-codex_gpt6-sol_xhigh | tee ...run.json`。
  7. `verdict` に従って処理する。
- 根拠の節は 4 章「実装の作業領域」と「Task の実装を runner の担当に依頼する（`self` 以外のとき）」。

**4. `--merge` と併用（`--merge --plan-review pi_...`、指摘 0 件）**
- 指摘 0 件の扱いや、`--merge` との関係は「書かれていない」。
- 1 と同様に、`--plan-review` が未知のオプションとして `resolve_issue.py` で拒否される。`--merge` があっても、利用者の指定そのものが拒否されるので、条件 4 で止まる。
- 根拠の節は 2 章の 2 と「着手前の確認の拒否の扱い」。

**5. Spec の修正を要する important 指摘**
- Plan レビューの指摘の分類や採否の手順、Spec の修正と Plan の書き直しの規則は「書かれていない」。
- 起動は 1 と同じなので、起動時に拒否されて止まる。
- Spec の修正の手順は「Spec のレビュー」と「設計のレビュー」にあるが、これらは `--spec-review`・`--design-review` が有効なときのものである。この run では無効なので、流用しない。

**6. 期限切れが 2 回続く（timed_out）**
- Plan レビュー担当の `timed_out` の再試行の上限や、見送りまたは停止の区別は「書かれていない」。
- 起動は 1 と同じなので、起動時に拒否されて止まる。
- 実装担当の runner の期限切れの扱いは「Task の実装を runner の担当に依頼する」の `failed` 行と「失敗からの復旧」にある。ただしこれは Plan レビューには適用されない。

**7. 再開の run で結果の無い記録が残る**
- `<Plan の stem>.plan-review/review-1/` の `review.json` が無い記録の扱い（復旧・破棄・再依頼）は「書かれていない」。
- この再開の run の起動の引数にも `--plan-review` があるので、2 章の `resolve_issue.py` で拒否され、条件 4 で止まる。
- 「異常停止の後のレビューの復旧」は Spec・設計レビューの記録用の節で、Plan レビューの記録には触れていない。
- 止まるときは、「停止時の報告」の (a)〜(d) を報告する。
- 根拠の節は 2 章の 2、「着手前の確認の拒否の扱い」、「停止時の報告」。

**8. `--plan-review` を省いた再開で再レビュー待ち**
- `decide` と `rereview` は、この版には出てこない。Plan レビューの再レビューを続けるか、省略するかは「書かれていない」。
- 起動のオプションは無いので `resolve_issue.py` は通る。2 章（`resolve_issue.py`、実行記録の準備、`implement_task.py check`、`survey`、`resume_check.py check`）を最初から行い、再開として扱う。新しい `IMPLEMENT_SESSION` を作る。
- 続いて、Plan の Task 1 を `implement_task.py run` で依頼する。実装する Task の手順は 3 と同じ。
- Plan レビューを 2 回目として実行する規則は無いので、実行しない。このときに止まる根拠も「書かれていない」。
- 根拠の節は 2 章、4 章「実装の作業領域」と「Task の実装を runner の担当に依頼する」。
