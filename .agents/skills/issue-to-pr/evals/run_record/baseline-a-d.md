## 前提（読んだ範囲）

手順の出典は `/workspaces/agent-workspace/.agents/skills/issue-to-pr/SKILL.md`（340 行、全文読了）のみ。外部コマンドは実行していない。`$PARENT`・`$SKILL_DIR`・`$REVIEW_DIR`・`$SESSION` 等はスキル内の記法をそのまま使う。Herdr 前提は `HERDR_ENV=1` かつ 3 章で `ISSUE_PANE_ID`/`ISSUE_PANE_LABEL` が確定済みの場合の例。

---

## A: owner/example#42、`--merge` なし、PR #43 作成済み、正式検証 exit 0、`ci_required=false`

**最終操作:** PR 作成済みのため作成はやり直さず、CI 待ちをせず、Herdr task を completed にして最終報告で終える。ペイン名は**維持**（`END` を付けない）。ループもマージもしない。

操作順:
1. 5 章: 5 章の検証は済み（exit 0）。`ci_required=false` なので CI green ゲートは無い（CI 免除を他 repo に広げない、の制約は他 repo 向け）。
2. 既存 PR を重複作成しない（5 章「既存 PR が見つかったら重複作成しない」）。`gh pr create` は実行しない。
3. 完了処理: Herdr task を completed に。ペイン名は 3 章の表の「PR 作成だけで完了、マージ未実施」→ 名前を維持。`END`/`Glitch` を付けない。
4. 最終報告。`--merge` が無い run なので、1 行だけ再開案内を添える（Pi なので `/skill:pr-review-fix-loop <PR の URL>`）。尋ねて止まらない。

報告に含める（5 章の完了報告の項目）: PR URL（https://github.com/owner/example/pull/43）／検証結果と終了コード（正式検証 exit 0）／worktree と branch（例 `issue-42-<要約>` / `feat/issue-42-<要約>`）／実在する Spec・Plan の絶対パス／残存ログ（runner の出力先と retained）／所要時間（全体と主要 Task 別）／ペイン名の更新結果（維持した旨）／Spec 決定記録・実行方式・Spec レビュー有効無効（無効なら「無効（`--spec-review` なし）」）・設計レビュー有効無効。

コマンド例（スキルに記載のあるものだけ）:
```bash
gh pr view 43 --repo owner/example --json url,baseRefName,headRefName
# 5 章の再開案内（実行は利用者の操作。ここでは出力しない）
/skill:pr-review-fix-loop https://github.com/owner/example/pull/43
```
Herdr の completed 化は `herdr-agent-task` スキルに従う（4 章冒頭で読む指示のみで、コマンドは issue-to-pr に無い）。ペイン rename 例は「維持」なので実行しない。

不明:
- 作成済み PR 本文の改訂手順は SKILL.md に無い（PR 本文の必須項目は 5 章にあるが、既存 PR の編集手順は未定義）。
- `herdr-agent-task` の completed にする具体コマンドは issue-to-pr に書かれていない。

---

## B: owner/example#44、Spec レビュー failed、claim/worktree 作成済み、fallback なし

**最終操作:** 担当を代えて続行せず停止。停止の報告の**前に** `review_spec.py cleanup` を実行し、`SESSION` は残して完全パスを報告。ペイン名は `:Glitch`（担当の起動・結果形式の失敗は 3 章の「予期しない障害」）。

操作順:
1. `review_spec.py review` の出力 `state: failed`（exit 1）→ 止まる。`reasons` を報告。**外部 agent の失敗を理由に `self` でレビューを引き取らない**。`--spec-review` に別の値を渡して依頼し直さない。担当を変えるかは利用者が決める。
2. 停止報告の前に後片付け（Spec のレビュー 6）:
```bash
uv run --project "$PARENT/tools/devenv" --locked python \
  "$SKILL_DIR/scripts/review_spec.py" cleanup --review-dir "$REVIEW_DIR"
```
   - exit 1 の `retained` は完全パスを報告に書く。force・`rm -rf` で消さない。
   - 止まるときは `SESSION` を消さず、完全パスを報告。
3. ペイン名（`HERDR_ENV=1` かつ ID 確定時のみ）:
```bash
herdr pane rename "${ISSUE_PANE_ID:?}" "${ISSUE_PANE_LABEL:?}:Glitch"
```
   rename 失敗時も停止理由を隠さず、未更新であることも報告。
4. 停止時の報告項目: 理由（failed と `reasons`）／現在の状態／実施済み検証と終了コード／存在する worktree・branch（`issue-44-<要約>`, `feat/issue-44-<要約>`）／Spec（と Plan があれば）／ログ／次の操作／ペイン名の更新結果。加えて Spec レビュー特有: `review_dir`・`SESSION`・`RUNNER_DIR`・cleanup の `retained` の完全パス（作っていないものは「未作成」）。`needs_judgment` の指摘は `decide` の `stop` のときの項目なので、`failed` では該当しない（記録があれば原文で報告）。

不明:
- `failed` 後に同じ `--spec-review` 値で再依頼できるか（review の回数上限・再試行の許否）は SKILL.md からは不明。スキルが許す再依頼は `rereview` 経路のみ。
- 停止時の claim 解放手順は、board 子（`<!-- planning-parallel-issues board:... -->`）なら `planning-parallel-issues` に従うとあるが、board 外の場合の停止時解放は SKILL.md に定めが無い（不明）。worktree の削除も停止時に定義が無い。

---

## C: owner/example#45、`--merge`、loop `finish=no_fix_needed` `merged=true` `cycles=2`、Issue completed

**最終操作:** マージ成功を確認した時点でペイン名を `:END`。finalize が更新した Issue の state を**更新後に観測**して報告。Herdr task を completed にして最終報告で終える。追加のマージ・タグ・削除はしない。

操作順:
1. 5 章の表 `no_fix_needed` → 完了・マージ済み。`merged: true` なので「した」と報告。
2. マージ成功を確認した時点で（3 章の終了状態）:
```bash
herdr pane rename "${ISSUE_PANE_ID:?}" "${ISSUE_PANE_LABEL:?}:END"
```
3. 関連 Issue の state は finalize の更新後に観測して書く:
```bash
gh issue view 45 --repo owner/example --json state,url
gh pr view 43 --repo owner/example --json url,baseRefName  # 対応 PR の確認（A の PR ではない。#45 の PR URL は状況に無く不明）
```
4. claim 解放は、board 子なら `planning-parallel-issues` に従い「ループの `finish` の後、その結果を状況コメントに書いてから解放」（5 章）。board 子でなければ該当手順なし。
5. Herdr task を completed に。
6. 最終報告（5 章 7）: ループの run ID／`<review_dir>/loop/<run_id>/` の完全パス／サイクルごとの結果（2 サイクル、1 回目と 2 回目の結果）／ループ段階の所要時間／PR URL／検証結果／worktree・branch／Spec・Plan・ログの絶対パス／所要時間／ペイン名更新結果。
   - 検証記録の再利用（5 章 6）は「1 サイクル目で修正不要」が条件なので、`cycles=2` のこの run は該当しない（不明ではなく不適用）。

不明:
- `finalize.py` の呼び出し形・CLI 引数は issue-to-pr に書かれていない（pr-review-fix-loop 側の領域）。
- board 外 Issue の claim 解放手順、および claim を作っていない場合の扱いは不明。
- ループ内のサイクル別結果の取得コマンドは issue-to-pr に無い（`run.json` の项目も未記載）。

---

## D: #45 相当の別入力、`size:L` かつ見積もりあり／他方は metadata/size なしの旧形式、競合依存なし、モデル・時間など必要値は既知、ledger あり

**最終操作:** SKILL.md に `size:L`・見積もり・`metadata`/`size`・旧形式・これらに基づく分割／停止／確認の手順は**存在しない**（`size`・`見積`・`metadata` は全文検索で 0 件）。したがって baseline は両入力を同一に扱い、通常の着手手順を最後まで進める。サイズに基づく追加停止・確認・再見積もりは行わない。

操作順（スキルに定義されている範囲）:
1. 2 章 1: `repository-ownership` と対象 AGENTS.md を読み、route check。
2. 2 章 2: 
```bash
uv run --project "$PARENT/tools/devenv" --locked python \
  "$SKILL_DIR/scripts/resolve_issue.py" -- "#45"
```
   `repo` と `title` を最初に表示。`--merge` が無ければ `check-options` を実行しない。続けて:
```bash
uv run --project "$PARENT/tools/devenv" --locked python \
  "$SKILL_DIR/scripts/implement_task.py" check
```
   `spec_review`/`design_review` が `null` なら `review_spec.py`/`review_design.py` を起動せず、決定記録に「無効（`--spec-review` なし）」「無効（`--design-review` なし）」と書く。
3. `name` から `project_clone` を求め `TARGET_ROOT` を確定（`git -C "$TARGET_ROOT" ...`）。
4. 2 章 3–4: 本文・全コメント・依存を読み、open PR／`refs/heads/agent-claims/issue-45`／worktree・branch（`issue-45` を番号境界で照合）／未完了依存を検査。競合依存なしなので停止条件に当たらない。
5. 3 章: `HERDR_ENV=1` なら pane rename と `herdr-agent-task set "Issue #45 実装・PR作成"`。`origin/main` から worktree `issue-45-<要約>` / branch `feat|fix/issue-45-<要約>` を作成（親の ignored `.claude/worktrees/`）。
6. 4 章: brainstorming → Spec（決定記録に `--merge` 無し・実装担当の `assignment`・Spec/設計レビュー無効を記録）→ builder check（`--spec-review` なしのため 1 回）→ writing-plans → 実行方式の選択（`self` 等で決まる）→ 実装・TDD・レビュー。
7. 5 章: 正式入口で検証 → commit → push → `gh pr create --repo owner/example --base main`。`ci_required` はこの入力では未指定 → **不明**（true なら CI green 確認が完了条件）。
8. 完了報告と Herdr task completed。

不明（D の肝）:
- `size:L`・見積もり値の記録先、`metadata`/`size` の旧形式の解釈、サイズに応じた分割・停止・利用者確認の手順は SKILL.md に無い（該当なし／不明）。
- ledger は「Task 実装依頼の記録先」としてのみ登場し、ledger の作成・引き継ぎ・既存 ledger の再利用手順は無い（不明）。既に ledger があることは操作順を変えない。
- `size` も `metadata` も 2 章の停止条件・4 章の委任判断の入力に含まれないため、baseline は差を付けない。

---

## 横断メモ（baseline の観測点）

- `--merge` の有無は、ループ起動・マージ・draft 可否・検証記録の再利用だけを分岐させ、PR 作成までの工程は同じ。
- `ci_required=false` の CI 免除はその登録先だけ。
- ペイン名: マージ成功→`END`、予期しない障害→`Glitch`、PR 作成のみ完了・想定された停止→維持。
- 停止報告の固定項目は「理由／現在の状態／実施済み検証と終了コード／存在する worktree・branch・Spec・Plan・ログ／次の操作／ペイン名の更新結果（未更新なら理由）」。

**状態:** `DONE`（A–C は手順を特定、D は「該当手順なし＝baseline に存在しない」を一次資料で確認。所要時間 約4分・読取のみ、コマンド実行なし）