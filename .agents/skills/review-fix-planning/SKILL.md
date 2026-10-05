---
name: review-fix-planning
description: Use when handed a directory of review results (e.g. `reviews/<owner>/<repo>/#<number>-<branch>/`, a PR number `#<number>` of the parent repository, or a PR URL) and asked for a fix plan, a disposition for the findings, or which findings to act on — including requests like "read the reviews and plan the fixes", "only pick up the valid findings", or "consolidate these multi-model reviews" — or when implementing or landing already-approved review-fix work for a reviewed branch or PR
---

# Review Fix Planning

Select the findings that are still alive at the current HEAD, decide for each whether **this PR** has to fix it, then reach a fix plan through a Spec and an explicit approval.

**Core principles:**

- A review is advice about a past HEAD. A finding that does not reproduce against current code is not a finding.
- Validity and adoption are separate decisions. A valid finding is fixed in this PR only when it meets a criterion in **Decision rules**; every other finding is recorded with its reason and carried over.
- Zero findings is not the end condition. A round ends by **Ending a round**, and every round's decisions are recorded on the PR for the next round.

## PR 修正ループの private planning request

`LOOP_CONTEXT_V1=` と controller request / canonical parent main root の両方を含む指示だけがこの private 分岐に入る。This branch keeps the current path: it reads the manifest and the review artifacts, not `findings/` or `verified/`, and does not run review-verify or the fix check (Issue #547; loop integration is a separate Issue).marker が無い standalone planning は以下の承認ゲートを含む従来手順をそのまま使う。

1. controller が提示した `python -m tools.herdr_pr_review.loop_worker request-inspect --request "$REQUEST" --main-root "$MAIN_ROOT"` を含む完全な `uv run ...` command を最初に実行する。成功 JSON の role=`planner` と run/round/phase/repository/PR/HEAD を marker・依頼と照合する。不一致、stale、所有者検証失敗なら停止し、レビューdirectoryの探索や user approval で代替しない。
   - 成功 JSON の `repository_root` と `context.head_sha` を使い、指摘の根拠となる各 source/test を COMMITTED（コミット済み）対象コードから読む。各対象 path ごとに、値を埋めた次の 1 行の command で読む。変数代入や複数行の command にしない。reviewer の助言だけで採否を決めない:

     ```bash
     git -C '<request-inspect の repository_root>' show '<request-inspect の context.head_sha>:<finding が指す repository 相対パス>'
     ```

     Never read source/test under verification from working-tree files. 利用者の primary files を編集しない。挙動再現が必要な場合だけ、HEAD が同じと確認できる controller-owned registered repro worktree を使う。所有・登録・HEAD を確認できない repro workspace は使わず停止する。
2. 確認後、request-inspect が返した `manifest_path` の manifest（当該 round の finding の ID・内容・出典）と、そこから参照される当該 round のレビュー成果物だけを使う。全 finding を manifest の順序・ID・source のまま一つずつ分類し、`reason` に元分類の根拠、`decision_reason` に採否の理由を残す。古い review files、別モデルの結果、current request に無い ID を足さない。
   - 採否は下記の **Decision rules** で決める。元分類 `fix` にしてよいのは基準 `H` か `D1` を満たす finding だけで、`decision_reason` の先頭に `H:` か `D1:` を書く。`D1:` では、reviewer の `content` にある再現の記録（コマンド・場所・条件・結果）、利用経路、結果の種類、PR 起因の 4 条件を確かめた結果を書く。**Safety re-evaluation** で High にした finding は、`H` で Fix にするもの（元分類 `fix`）だけ（only when it is Fix under `H`）`H: 安全性 <項目の番号>:` で始め、レビューの重大度と、示した経路（入口・入力・環境・渡る先や書き換える先）を書く。既存の問題として `skip` にするものは `H:` で始めない。
   - 元分類 `hold` は Decision rules の Hold の範囲（PR 起因の、数行で除ける潜在バグ）だけにする。`hold_action=fix` で Fix になるため、Skip・Resolved・検証未完了を `hold` にしない。
   - 成立すれば `H` か `D1` になるのに必要な確認が終わらない finding があれば、分類を作らず、下記の `fail` を `--reason '確認不足: <ID>: <足りない確認>'` で一度だけ実行して停止する（loop の入力には検証未完了の分類が無い）。
   - loop はまだ判断の記録を読み書きしないので、前の巡の判断の引き継ぎと状況コメントの投稿はしない（引き継ぎは別 Issue の対応まで行わない）。
3. Controller request が指定する input JSON は `{"schema_version":1,"findings":[...]}`。各 finding は必ず `id`、`original_disposition` (`resolved` / `fix` / `hold` / `skip`)、`reason`、`decision_reason` を含める。入力キーはこの 4 つと下記の Fix details（`fix_approach`・`change_targets`・`verification`・`verification_argv`）だけであり、`source` などこれ以外のキーを入力に含めない（出典と内容は helper が manifest から付ける）。元分類が `fix` の指摘と、元分類が `hold` でも有効な `hold_action=fix` により最終 Fix になる指摘は、どちらも安全で具体的な `fix_approach`、`change_targets`、`verification`、`verification_argv` を必須とする。`change_targets` は repository 相対パスの配列、`verification` は検証内容を説明する文字列、`verification_argv` は argv 配列の配列とし shell string にしない。対象や関連検証を COMMITTED 対象コードから具体化できない、または安全な検証 command を定義できない場合は、詳細を作り上げず STOP する。最終 disposition が Fix でない指摘に実装 details を付けない。`final_disposition` や Spec path を作らず、Hold 変換と Spec 生成は helper に任せる。
4. incoming path に直接 Write/Edit せず、controller が提示した request-bound `input-write` command に shell-safe に single-quote した JSON の here-string で JSON を標準入力から渡す。input-write は完全な JSON で一度だけ実行する。既存の入力は上書きできないため、拒否されたら再実行せず停止する。stale / invalid / escaping request の拒否は helper に任せ、拒否されたら停止する。その後、controller が提示した `plan-complete --request ... --main-root ... --findings ...` を一度実行する。helper が current manifest coverage / finding order / schema / Hold policy を再検証し、canonical `docs_draft/superpowers/` Spec と typed plan を保存する。結果を controller へ返したら終了する。安全な Fix や検証を定義できない、request-inspect が一致しない、input-write が拒否したなど、成果を作らずに停止するときは、controller が提示した `fail --request ... --main-root ... --reason '<一行の理由>'` を一度だけ実行してから停止する。plan-complete が拒否した場合も、入力を作り直さず再実行もせずに同じ `fail` を一度だけ実行して停止する。helper が既に失敗結果を記録していれば `fail` は拒否されるので、それ以上何もしない。
5. この分岐は自動実装ループが明示的に許可した private phase であり、standalone の「Spec 提示後にユーザ承認まで待つ」手順を適用しない。ただし planner 自身はコードを編集せず commit/push も行わない。採用された Fix を実装するのは別の controller 起動 executor だけである。

## Resolving the review directory

The first argument is a review directory path, a PR number (`#<number>` or `<number>`: a PR of the parent repository's `origin`), or a PR URL (a PR of that repository). Put the first argument (trimmed) in `ARG` and resolve it before starting the procedure, from the parent checkout:

```bash
TOPLEVEL="$(git rev-parse --show-toplevel)"
TARGET_JSON=$(uv run --no-project python "$TOPLEVEL/.agents/scripts/review_target.py" review-dir "$ARG" --for-planning)
```

- **Owner:** only PRs of `usaturn` repositories are handled. For any other owner the helper stops with exit 10 before it queries GitHub; report that the PR is out of scope and stop, without reading the saved reviews or touching the repository.
- A number or a PR URL looks only at directories directly under `<parent main worktree>/reviews/<owner>/<repo>/` of the PR's repository whose name starts with `#<number>-` (the number followed by a hyphen, e.g. `reviews/usaturn/maatlog-poc/#300-fix-issue-299-pr-review-budget/`). The search never crosses into another repository's directory.
- Exactly one match → that directory is the review directory.
- No match → stop and report that the PR exists but has no saved review (exit 8). When the PR's old-layout directory exists (`reviews/#<number>-*` for the parent, `public/reviews/#<number>-*` for `usaturn/maatlog`), the message names it; use it only when the user passes that path. Do not start a new review or a fix because no review is saved.
- Multiple matches → stop, list the candidates' full paths, and ask the user to pass the path (exit 9).
- A path keeps its meaning: the review directory. The helper identifies the PR from the path (`reviews/<owner>/<repo>/#<number>-*`, or the old layouts `reviews/#<number>-*` and `public/reviews/#<number>-*`) or from the `pr` of `findings/*.json`, and checks the directory name against the PR's head branch. If it cannot identify the PR safely, stop (exit 11).
- Exits 3–7 (no such PR, no such repository or no access, authentication, API failure, unusable parent checkout): report stderr and stop. A failed lookup is never "the PR does not exist".
- Take `REVIEW_DIR` (`.review_dir`), `PR_REPO` (`.repository`), `PR_NUMBER` (`.number`), `PR_URL` (`.url`), and `TARGET_REPO_ROOT` (`.target_root`) from the JSON; never infer the repository from a directory name yourself. `TARGET_REPO_ROOT` is the parent toplevel for `usaturn/maatlog-poc`, the verified `public/` checkout for `usaturn/maatlog`, and `null` for any other `usaturn` repository (step 3 and **After implementation** make temporary clones).

## Procedure

If the request is only to land already-approved, already-implemented review-fix work (no new triage), skip steps 1–7. Confirm the reviewed branch / PR with `git` / `gh`, then run **After implementation**.

Otherwise, create one task per procedure item using the runtime's plan/todo facility (for Codex, use `update_plan`) before starting.

1. **Fix the scope and the seats** — read every review file (`<model>.md`) directly under the resolved review directory. The `findings/` and `verified/` subdirectories hold the candidates and the verified lists (`.agents/review-findings.md`); they are not seats. Review artifacts are often gitignored and uncommitted (this repository's `reviews/` is), but anything inside the given directory is valid input regardless of its Git tracking state. For each review file record its seat: the file name, the model and runtime from its `- レビュアー:` line (an old-format file without it: the file name, runtime `unknown`, and why), the HEAD and Mode of the last `## Review history` row, and the Merge recommendation. Multiple generations of HEAD are the norm.
2. **Identify the current HEAD and the prior decisions** — confirm the tip of the reviewed branch / PR with `git` / `gh`. The reviewed PR's repository comes from **Resolving the review directory**: `PR_REPO` is its `owner/name`, `PR_URL` pins every `gh` call to it, and `TARGET_REPO_ROOT` is where Git operations run. Skill helpers such as `upsert_pr_comment.py` exist only in the parent repository, so resolve them from `$TOPLEVEL`, never `$TARGET_REPO_ROOT`. Then read the decisions already recorded on the PR (`references/round-records.md` §1):

   ```bash
   gh api --paginate --slurp "repos/$PR_REPO/issues/$PR_NUMBER/comments" \
     | uv run --no-project python "$TOPLEVEL/.agents/scripts/review_records.py" fold --repo "$PR_REPO" --pr "$PR_NUMBER"
   ```

   If this fails, stop and report the comment ID and the problem: decisions cannot be carried over. This round's number is the largest recorded round + 1 (1 when there is none). This round's reviewed HEAD is the HEAD the re-run seats reviewed. A seat whose last Review history HEAD is older is a stale seat: its Approve is not an approval of the current HEAD, its decided findings are carried over, and only its undecided findings are verified.
3. **Verify each finding against COMMITTED content at the current HEAD, through the verified list** — the `review-verify` skill verifies every seat's candidates and writes `verified/<HEAD 12>.json` (`mode: cycle`; format in `.agents/review-findings.md`). Run review-verify yourself, in this session (do not add another subagent to a chain), when any of these holds: there is no `verified/<HEAD 12>.json` for the current HEAD; it fails `uv run --no-project python "$TOPLEVEL/.agents/scripts/review_findings.py" validate`; or its `inputs` do not match the review files of this round's re-run seats, or the list file is older than a review file of the current HEAD (a review was added or updated after the list was made). A list you re-run replaces the old one. Then read its verdicts:

   - `confirmed` → goes on to **Decision rules**. The reproduction is the verifier's: a D1 record writes `reproduced_by: verifier` and copies it into `d1.reproduction`. D1 condition 1 accepts it only when the verifier executed the behaviour; a record that only read code or documents is not a reproduction.
   - `not_reproduced` → `resolved`, with the list's basis.
   - `unverified` → `unverified` when the decision depends on it, otherwise Skip (**Unverified**).

   The list carries the facts the rules need (PR relation against the base, variants, statement sites, safety paths). You still decide D1 conditions 2–3, severity, and adoption. When a decision needs a check the list does not hold, check it yourself the same way: read with `git show <HEAD>:<path>`. A committed source or test blob at `REVIEWED_HEAD` for a cited path is valid verification evidence. For a behavioural check, reproduce in an isolated worktree whose path and reviewed HEAD are separate arguments:

   When `TARGET_REPO_ROOT` is `null`, clone right after creating `$REPRO_ROOT` (before `worktree add`) and use the clone; the teardown removes it with `$REPRO_ROOT`:

   ```bash
   uv run --no-project python "$TOPLEVEL/.agents/scripts/review_target.py" clone --target "$TARGET_JSON" --dest "$REPRO_ROOT/repo"
   TARGET_REPO_ROOT="$REPRO_ROOT/repo"
   ```

   ```bash
   REPRO_ROOT="$(mktemp -d "${TMPDIR:-/tmp}/review-fix-planning.XXXXXX")"
   WT="$REPRO_ROOT/worktree"
   git -C "$TARGET_REPO_ROOT" worktree add --detach "$WT" "$REVIEWED_HEAD"
   test "$(git -C "$WT" rev-parse HEAD)" = "$(git -C "$TARGET_REPO_ROOT" rev-parse "$REVIEWED_HEAD^{commit}")"
   ```

   `WT` is a unique temporary path outside the main checkout. If the SHA does not match, stop and do not use that worktree as evidence. Anything that does not reproduce drops to "resolved".

   Also settle, per finding, what **Decision rules** needs: the PR relation against the base (`git merge-base` with the PR base; the commit that brought the code in; whether the base behaves the same), the D1 conditions for a reproduced finding, and the same-cause sites for a finding headed to Fix. When a check cannot be completed, keep the gap; do not turn it into "did not reproduce".

   **Never read the source/test under verification from working-tree files.** A working tree may carry someone's uncommitted changes and will produce false "already fixed" verdicts. This misjudgement has actually occurred. This constrains verification evidence only; it does not apply to reading the review artifacts that are the input.

   **Containment:** Put every temporary file this session creates for verification (HEAD notes, logs, pytest output, scratch) under `$REPRO_ROOT`. Do not create `review-fix-planning-*`, `review-fix-planning-*.txt`, or hyphenated names such as `review-fix-planning-wt` / `review-fix-planning-head` / `review-fix-planning-repro-root` directly in `${TMPDIR:-/tmp}`. The only path at that root is the directory `mktemp` returned. `$REPRO_ROOT` is the working area of a disposable worktree, so it stays under `/tmp` (see "コミットしないファイルの置き場所" in CLAUDE.md). Anything you still need after teardown goes into the Spec, not into `$REPRO_ROOT`.

   **Teardown (end of step 3):** After every finding that needed `$WT` has been verified, remove this session's worktree and then the parent directory. Do not wait until spec writing or approval. If you need to re-verify later, create a new `mktemp` directory; do not reuse a removed one.

   ```bash
   git -C "$TARGET_REPO_ROOT" worktree remove --force "$WT" && rm -rf -- "$REPRO_ROOT"
   ```

   If `worktree remove` fails, do not `rm -rf` the parent (that would leave git's worktree registration pointing at a missing path). Stop, report the full paths of `$WT` and `$REPRO_ROOT`, and leave the directory for `.devcontainer/cleanup-workspace.bash`. Do not hand-assemble `rm -rf` without `worktree remove`.
4. **Decide every finding** with **Decision rules**, carrying over the prior decisions.
5. **Invoke `superpowers:brainstorming`** — bring the triage to it, let it classify the path (spike / bounded / architectural), and work the design in that path's style.
6. **Write the Spec** — always, whatever the path (see below).
7. **End the round** — pick the outcome with **Ending a round**.
   - Fix or Hold left → **Stop for approval**: present the Spec and do not start implementing until the user explicitly says to proceed (`awaiting_approval`; posting the status comment now is optional (任意)). After that implementation is done, follow **After implementation**.
   - `no_fix_needed` or a `stopped_*` outcome → post the round's status comment now (required) and finish. There is nothing to approve: no implementation approval wait, no empty commit.

## After implementation

This section runs only after the user has explicitly approved the Spec and the Fix items are implemented. Planning still stops at step 7. It also runs when a later request is only to land that already-approved, already-implemented work. When implementing, create one task per recipe step.

**Landing recipe — do this, in this order:**

1. Confirm the PR head is still the HEAD the plan was made for. If it moved, re-check the moved range against the Spec before going on; if you cannot, stop.
2. Run **only the tests related to the implementation**: the verification method recorded per Fix item in the Spec, tests that cover the files you changed, and tests added as part of the Fix.
3. Self-check before the push, only for the points that apply to the adopted changes, and write the result in the Spec: it stops where intended when a declared precondition fails; a failing step does not carry on against the wrong target; no same-kind site is left unfixed and no two places now state different things; no unadopted finding, feature, or unrelated improvement slipped in.
4. If the tests fail: fix them. Do not commit.
5. `git fetch origin` and confirm the reviewed branch tip. If the related tests pass: commit on the reviewed branch (the existing PR's head) — one commit per round as a rule, plus the commits that fix what the fix check finds. Not `main`. Not a new `*-review-fixes` branch. Do not rewrite or force-push existing commits to reduce their number.
6. **Fix check before the push** — ask one fresh-context, read-only subagent to run `review-verify` in `mode: fix_check` on the local commit: `from` is the pushed PR head, `to` is the local HEAD; pass the working directory (`TARGET_REPO_ROOT`, or the temporary clone below), the review directory, the Fix IDs, and the verified list. Decide what it reports with **Decision rules**; refer to a problem the fix check found itself (empty `sources`) as `fix-check#V-<n>@<first 12 of to>` in the decision records (review-records section 2.1); only a Fix blocks the push. If one does, fix it in this round, run the related tests, add a new commit (do not rewrite the unpushed commits), and run the fix check again. If a second fix check still leaves a Fix, do not push: stop, report the remaining Fix and where the local commits are, and post this round's status comment with `outcome: stopped_other` and the reason in `stop_reason`. A runtime that cannot start and stop a subagent runs the fix check itself and says so in the Spec.
7. `git push` that branch to the **existing PR**. Confirm the push succeeded. If it is rejected, rebase or merge, re-run the related tests, and push again. Do not open a new PR. Do not present the `finishing-a-development-branch` menu.
8. Run **PR status comment before finishing** with `outcome: fixes_pushed` and the pushed `commit` before reporting completion. Then write `verified/<HEAD 12>.planning.json` (`kind: "planning"`): the seconds spent deciding, fixing, and on each fix check, the fix-check files, the outcome, and the comment ID.

**A `usaturn` repository without a checkout in the parent** (`TARGET_REPO_ROOT` is `null`): after the approval, make a temporary clone of the PR's head branch and run this recipe there. Do not make it before the approval, and do not keep a clone while waiting for it. Shell variables do not survive the approval wait: set `TARGET_JSON` again by running the **Resolving the review directory** command with the review directory's path.

```bash
LAND_ROOT="$(mktemp -d "${TMPDIR:-/tmp}/review-fix-planning.XXXXXX")"
uv run --no-project python "$TOPLEVEL/.agents/scripts/review_target.py" clone --target "$TARGET_JSON" --dest "$LAND_ROOT/clone" --checkout-branch
```

Commit in `$LAND_ROOT/clone`, give it to the fix check as the working directory, and push with `git -C "$LAND_ROOT/clone" push origin HEAD`. A PR from a fork stops the clone (exit 12): report it and stop. After the push and this round's status comment succeed, remove it with `rm -rf -- "${LAND_ROOT:?}"`; if a step fails, keep it and report its full path.

If there is no open PR for the reviewed branch, stop and report. Do not create one unless the user asks. Do not post a comment either.

**Time:** do not hand investigation, debugging, implementation, and review to separate subagents in a chain. Use a subagent only for the fix check (for its independence) and for implementing independent Fix items in parallel.

**This section is the standing commit/push instruction.** Do not wait for a second "commit" or "push". 「進めて」 approved implementation; this recipe lands it.

**Not a landing gate:** the full verifier of the reviewed PR's repository (`./scripts/ci/verify.sh full` in `usaturn/maatlog`, `./scripts/ci/verify-devenv.sh` in `usaturn/maatlog-poc`; CI still runs it on the existing PR), the whole suite, `superpowers:verification-before-completion`'s full-suite rule, `superpowers:finishing-a-development-branch`.

Example: Spec verification named `uv run pytest tests/theme/test_rail.py` — an application change, so the reviewed PR is `usaturn/maatlog` #142 and `TARGET_REPO_ROOT` is the verified `public/` checkout. That file plus tests covering the CSS you changed pass. Commit on `feature/issue-102-author-right-rail` and `git -C "$TARGET_REPO_ROOT" push origin HEAD` to the public PR, with `PR_REPO=usaturn/maatlog` for the status comment. Do not run `./scripts/ci/verify.sh full` first. Do not open `feature/issue-102-review-fixes`. After the push, update this round's status comment on that same PR.

A parent environment PR works the same way on the parent route: `PR_REPO=usaturn/maatlog-poc`, `TARGET_REPO_ROOT` is the parent toplevel, and the parent's full verifier `./scripts/ci/verify-devenv.sh` is likewise not a landing gate.

## PR status comment before finishing

The purpose of this comment is only a durable record for later agents and reviewers: the next round's reviewers and planner read its record as their input. It is not a stall remedy for waiting on completion notices; stalls are the monitor's (Monitor / PID) problem.

The comment must stand alone: a reader with only the PR can understand the decisions without the Spec.

**One comment per round, carrying the round's record.** The record is review-records v1 (format: `.agents/review-records.md` §6–7). Build it, check it, and post it with `references/round-records.md`. The helper puts this agent's marker `<!-- review-fix-planning:agent:<id> -->` on line 1, the round marker on line 2, and the record block at the end; you write only the body below. Never edit another round's comment or another agent's comment.

| Round outcome | Status comment |
| --- | --- |
| `fixes_pushed` | Required, after the push |
| `no_fix_needed`, `stopped_*` | Required |
| `awaiting_approval` | Optional (任意). If posted, update the same round's comment after approval and push |

**Do not post** when the reviewed branch has no open PR. As elsewhere, do not create one; report in chat and stop.

**Repository:** set `PR_REPO` to the `owner/name` holding the reviewed PR. The helper never infers it from the working directory, so a PR number alone cannot reach the wrong repository.

**Model identifier:** set `MODEL_NAME` to the exact identifier the runtime presents (the record's `planner.model`). Do not guess from filenames or family names. If it cannot be obtained, stop and ask instead of posting.

**Write the comment in Japanese.** Use only these three headings, in this order. Do not paste the full Spec. On an early stop, write what is known and mark unfinished sections as `未実施`. A landing-only request still summarises the approved Spec under レビュー状況 and 作業判断; do not re-verify. When the round ends without anything left to fix, write 「今回の方針で追加修正する項目はない」; never write that all findings were resolved while Skip remains.

```markdown
## review-fix-planning（<MODEL_NAME>）

対象 PR: #<N>（`<branch>`） / 巡: <n> / レビュー対象 HEAD: `<sha>` / 現行 HEAD: `<sha>`

### レビュー状況
- 席構成: 表（レビューファイル・モデル・ランタイム・レビュー HEAD・Mode・この巡で再実行・Merge recommendation）
- 入力から外したファイルと理由（この巡で再実行されていない席など）
- 前の巡の判断: N 件（巡 <n> まで）
- 分類: 解消済み N / 対応する N / 判断保留 N / 対応しない N / 検証未完了 N（計 N。うち引き継ぎ N）

### 作業判断
- 対応する: 判断 ID（`@<検出時 HEAD>` まで）— 基準（H / D1 / N）— 一行
- 判断保留: あるなら一行。ユーザが選んだ結果
- 対応しない: 全件を判断 ID・一行の理由・見直す条件で記載する（件数要約のみにしない。引き継いだものは「（引き継ぎ）」、持ち越し先があれば書く）
- 解消済み: 件数と代表根拠
- 検証未完了: 件数と足りない確認
- 同種箇所の確認: Fix ごとの範囲と結果
- 要確認: 既存の Critical / High があれば、影響と持ち越し先（人による確認が必要）

### 作業結果
- このターン: 計画のみ | push 済み | 途中停止
- Spec: `<path>`（gitignore 対象でローカルにしか無い）または未作成
- commit / push: `<sha>` またはしていない
- 巡の結果: <outcome の表示> — 理由
- 次: 承認待ち | 次の巡のレビュー | 完了（今回の方針で追加修正する項目はない） | 停止理由
```

```bash
TOPLEVEL="$(git rev-parse --show-toplevel)"   # run from the parent checkout
HELPER="$TOPLEVEL/.agents/skills/review-fix-planning/scripts/upsert_pr_comment.py"
uv run --no-project python "$HELPER" --pr "$PR_NUMBER" --repo "$PR_REPO" --model-name "$MODEL_NAME" \
  --records-file "$ROUND_JSON" <<EOF
## review-fix-planning（$MODEL_NAME）

対象 PR: #$PR_NUMBER（\`$HEAD_BRANCH\`） / 巡: $ROUND / レビュー対象 HEAD: \`$REVIEWED_HEAD\` / 現行 HEAD: \`$HEAD_SHA\`

### レビュー状況
...
### 作業判断
...
### 作業結果
...
EOF
```

The helper validates the record, checks that the PR is open and its head is the round's HEAD (`commit` for `fixes_pushed`, otherwise `reviewed_head`), checks the record against every other trusted record, and then creates this round's comment or updates the one comment whose first two lines are this agent's marker and this round's marker. Do not use `gh pr comment --edit-last`; that would overwrite another agent sharing the same GitHub account. If the helper fails (exit 64), read stderr: correct the record when the problem is in it, otherwise stop and report. Never fall back to a post without `--records-file` or to a hand-built `gh` call. Two comments for the same round are also a stop.

## Decision rules

Decide validity and adoption separately. Record for every finding:

| Item | Content |
| --- | --- |
| Identity | `<review file>#<finding ID>@<detection HEAD>` — the same ID in another seat is a different finding |
| Verified against | Repository, PR, current HEAD, and the base commit compared with |
| Validity | Holds at current HEAD / confirmed resolved / verification not finished |
| PR relation | `introduced` (the PR brought it in) / `surfaced` (the PR exposed a latent defect of existing code) / `preexisting` / `unknown`. Do not judge by "is the bad line in the diff" alone; reproducing today does not make it PR-caused |
| Change kind | Defect fix / feature / spec change / optional improvement |
| Severity | The review's Severity, and a re-evaluated one with its reason |
| Adoption | State, criterion, and reason |

| State | What belongs here | Criterion |
| --- | --- | --- |
| **Resolved** (`resolved`) | Verified against current HEAD and does not reproduce or hold. Add a one-line basis (commit, line) | — |
| **Fix** (`fix`), required | Holds at current HEAD, PR-caused (`introduced` / `surfaced`), and Critical or High — a re-evaluated severity counts only with its stated impact | `H` |
| **Fix** (`fix`), required | Meets all four D1 conditions below, whatever the severity label | `D1` |
| **Fix** (`fix`), additional | The user named this finding for this PR. Record why, the scope, and the verification, and keep it apart from the required fixes | `N` |
| **Hold** (`hold`) | A PR-caused latent bug confirmed in committed code that a few lines remove and that does not yet break the normal usage path. This only. Offer it in one line and let the user choose | — |
| **Unverified** (`unverified`) | Would meet `H` or `D1` if it holds, but a required check could not be completed | — |
| **Skip** (`skip`) | Everything else. Write a one-line reason and the condition for revisiting it | — |

**Skip is the default.** Anything failing `H`, `D1`, and `N` lands there unless it fits Hold or Unverified exactly.

- **Medium, Low, Info** are Skip even when PR-caused, except under `D1`, `N`, or a raise to High by **Safety re-evaluation** below. "It is a small fix", "it is only docs", "it only adds a test", "several models flagged it" are not reasons to adopt.
- **A blanket instruction is not `N`.** 「レビューに対応して」「進めて」 approve work, not every finding or feature. `N` needs the user to identify the finding.
- **Re-evaluating severity** is allowed with the impact that justifies it; record the original, the new value, and why in the Spec. Never raise a severity only to adopt the finding. Re-evaluate a safety impact by the criteria in **Safety re-evaluation**, not finding by finding.
- **Preexisting problems** are not Fix because they reproduce today. A preexisting Critical / High is never hidden as "out of scope": record its impact and carry-over, and report it as needing human confirmation in the status comment and in chat.
- **Features, spec extensions, future-proofing, optional improvements** are Skip whatever the severity, recorded as separate Issue / PR candidates. Widening the PR needs the user's explicit approval of that scope change; a normal approval does not imply it.
- **Questions of intended behaviour** ("which behaviour is correct?") are Skip with the question left as one Spec line — not Hold, and do not ask the user.
- **Compatibility that only affects third-party themes or downstream users** is Skip when the first-party path is self-consistent. A question a repository policy file (CLAUDE.md and friends) has settled is Skip, citing that policy.
- **A wrong statement or a removed regression guard is not a criterion by itself.** Judge it by its consequence with `H`, `D1`, Hold, or Skip.
- **Carry-over:** a Skip worth tracking gets a carry-over (an existing Issue first, otherwise a one-line candidate with content, impact, source, and why not now). Create Issues only when the user allows; a failed carry-over never extends the fix loop.

### Unverified

- A failed command, a missing environment, a timeout, or unread code is not "did not reproduce" and not "resolved".
- Use `unverified` only when the decision depends on the missing fact (it would be `H` or `D1`). A finding that would stay Skip even if it holds is Skip; say so in the reason.
- For a Medium, Low, or Info finding that means only these two:
  - it claims a stop or a wrong result on the normal usage path, and the reproduction that would settle D1 could not be finished (by the reviewer or by you);
  - a PR-caused finding names a path under **Safety re-evaluation**, and confirming that path could not be finished.

  When the claim itself is off the normal usage path, or of a result kind that fits neither, it is Skip.
- Never put it in Resolved, Skip, or Hold, and never let `hold_action=fix` adopt it.
- Fix items can still be planned and landed. While `unverified` remains, the round cannot end as `no_fix_needed`; with no Fix left it ends as `stopped_insufficient_verification`, listing the missing checks.

### D1

The user's decision D1 (`.agents/review-records.md` §5): a finding meeting all four conditions is Fix whatever its severity label. Confirm them against committed content at the current HEAD.

1. **A reproduction record exists** — the reviewer's `再現: 実行した` with its command, place, conditions, and result, or your own reproduction in the isolated worktree. A record from an older HEAD counts only after `git diff` shows the involved paths unchanged, or after you re-run it. Inference is not reproduction.
2. **The usage path is normal** — entry, input, and environment are all within ordinary use (a documented entry; inputs real use produces; the supported environment as it really is, without settings it does not have).
3. **The result is a stop or a wrong result** — a slower run, a late notice, or more logs are not.
4. **PR-caused** — `introduced` or `surfaced`.

Write `d1` in the record (`references/round-records.md` §3). A finding without a reproduction record is never D1.

### Safety re-evaluation

The user's decision on #534 (option C): D1 stays as it is; a safety impact is handled by re-evaluating the severity.

Raise a finding whose review severity is below High to High (a Critical stays Critical) when committed content at the current HEAD shows that on the normal usage path:

1. credentials or secrets reach a party not meant to receive them (a child process, a log, an external service, a PR comment, ...);
2. something outside the intended scope (the worktree, the target repository, the designated directory) is rewritten or deleted;
3. a permission check or a pre-write check can be bypassed.

"Shows" means you name the entry, the input, the environment, and where the secret goes or what gets written (for 3, the check that is bypassed), and you confirm that path by reading the committed code or by running it. Running a reproduction is not required. Speculation that names no path does not count. For these three items, an input the normal path accepts without a check (a path from a plan or a review, an environment variable the README has you set, ...) counts as an input real use produces.

- In the Spec, write the review's severity, `High`, the item, and the path. In the record, `severity` is `High` and `reason` carries `安全性 <item number>:` and the path. Only a decision that is Fix under `H` starts its `reason` with `H: 安全性 <item number>:` (the same prefix in every runtime).
- A re-evaluated High follows the same rules as any High: PR-caused → Fix under `H`; preexisting → Skip with its impact, carry-over, and the report that it needs human confirmation.
- A claim that names no path (speculation, a future change) or needs settings the supported environment does not have is not re-evaluated; judge it at its original severity.
- A PR-caused claim (one that would be Fix under `H` once confirmed) that names such a path but whose confirmation could not be finished is `unverified`, with the missing check. Re-evaluate only after the check, so its `severity` stays the review's value.
- A preexisting claim whose path could not be confirmed is Skip at the review's severity: record the missing check, and that if confirmed it would be a preexisting High needing human confirmation.
- A finding that also meets all four D1 conditions may be Fix under either criterion; record the one you used.

### Hold

Hold is only the few-line latent-bug fix offered for the user's choice. Never Hold: findings not adopted only because their severity is low (maintainability, docs, performance), findings whose truth is unverified, features or decisions about intended behaviour, preexisting problems unrelated to the PR, and findings that meet **Safety re-evaluation** (judge them as High). The loop's `hold_action=fix` applies to Hold only, so Hold must never become a back door for Skip, Resolved, or Unverified findings.

### Same cause

- The same problem from several seats is one decision whose sources keep every original ID. The number of votes is not evidence of severity.
- Before fixing a finding, find the other sites with the same cause. Limit the search to that cause and its direct reach (the PR diff and the callers and callees involved). Use the reviewer's `同種箇所` when present, after confirming it at the current HEAD; otherwise state the property, range, search command, and result yourself. This is the only search beyond what the reviews raised.
- Apply these same rules to any preexisting site you find; do not grow the search into unrelated bugs or repository-wide cleanup.

### Fix plan

- Plan only the change that removes the defect and the check that prevents its return. Prefer checking a precondition once and stopping over adding the same guard to every step; compare removing or simplifying existing machinery with adding a new branch or mechanism.
- Do not add another copy of an existing rule: align with the existing implementation or merge the copies. Do not duplicate one judgement across README, skills, and scripts; do not grow this into scripting every document or a new shared framework.
- A change that claims "the same rule" or "equivalent" includes a test that shows they agree.
- A change that adds a rejection or a check lists, in the Spec, the real inputs that must keep being accepted (multi-line free text, a different submodule state, ...) and tests them.
- Do not drop a needed test to make the change smaller; cover same-kind cases in one parametrised test where possible.
- Per Fix, the plan states the cause and sites, the changes adopted and the changes not added, the verification, and the same-cause range with its result.
- Read every finding before planning, and plan per property (the verified list's merged findings), not per symptom.
- Treat a suggested fix or a reviewer's recommended wording as a hypothesis: before adopting it, confirm it works for every variant the list marks `violates` and keeps the ones marked `holds`.
- Put every variant marked `violates` and every statement site marked `inconsistent` into the Fix's change targets and acceptance criteria. If you leave one `unchecked`, say why in the Spec.
- For each Fix, watch a test fail before the change and pass after it (RED → GREEN).

### Prior decisions and re-raised findings

- `skip` is inherited. Re-evaluate it only with new evidence (`.agents/review-records.md` §8.2): a reproduction not in the record, a reproduction showing another usage path or result, a code change that alters the conditions, or the user's instruction. New wording, another seat raising it, or a higher severity label is not new evidence.
- A previous round's `fix` is always re-checked at the fixed HEAD: resolved → `resolved` (changed), still there → `fix` (inherited, keeping its `d1`).
- A `resolved` finding that reproduces again is a regression (`changed`).
- A defect introduced by a previous fix is a new PR-caused decision under the same rules; never drop it as "a second-round finding".

## Ending a round

| Situation | `outcome` |
| --- | --- |
| Fix or Hold is left and waits for the user's approval | `awaiting_approval` |
| The approved Fix items are implemented and pushed | `fixes_pushed` |
| The required checks are complete and nothing is left to fix in this round | `no_fix_needed` |
| No Fix is left, and an unverified finding or a required re-review remains | `stopped_insufficient_verification` |
| The caller's limit on fix rounds (the user's instruction or the loop setting) is reached | `stopped_iteration_limit` |
| No progress: the same `fix` is still unresolved after two `fixes_pushed` rounds | `stopped_no_progress` |
| Any other stop | `stopped_other` |

- A verified Critical / High (`H`) or a `D1` left means the round is not `no_fix_needed`.
- With none of those, an important unverified candidate, an unre-verified finding, a missing required check, or a substantial unread area is still insufficient verification. When a re-run seat says `Needs manual verification`, confirm each of its reasons has a decision.
- A stale seat's Approve is not an approval of the current HEAD. A round with no re-run seat cannot end as `no_fix_needed`, and the helper refuses a record whose HEAD is not the PR head.
- After `fixes_pushed`, do not report the review as complete until the fixed HEAD has been reviewed.
- Ending means leaving the fix loop for the merge decision. It is not a GitHub approval, a CI result, or any other merge condition, and this skill never merges.
- A round with zero Fix writes a short Spec with the decisions and their reasons, posts its status comment, and stops. Do not design new fixes for it, do not wait for an implementation approval, and do not commit.
- An unselected Hold keeps waiting for the user's choice; never mark it done or out of scope silently.
- The limit belongs to the caller; this skill keeps no counter of its own.

## The Spec is mandatory on every path

`superpowers:brainstorming` says bounded and spike paths need no Spec. **Here the user's instruction wins: write a Spec on all three paths.**

- Location: follow the repository's own rule (in this repository, `"$(uv run --no-project python "$TOPLEVEL/.agents/scripts/agent_tmp.py" root)/docs_draft/superpowers/"` — always the parent's main worktree; in a session started from a linked worktree, `$TOPLEVEL` is that worktree, so never write directly under `$TOPLEVEL/docs_draft/`; a Spec must never go under `$TARGET_REPO_ROOT` (for `usaturn/maatlog` it is `public/`; for another repository it is a temporary clone), because that is the public repository's checkout and not a place for the parent's development artifacts)
- Naming: `YYYY-MM-DD-<topic>-review-fixes-design.md`
- Required contents:
  - Every finding and its state (drop none), and which decision each source belongs to
  - Per finding: the PR relation and its basis (the base commit compared with), the change kind, the review's severity and any re-evaluation, the state with its criterion and reason
  - Required Fix items apart from additional ones (`N`, a Hold the user chose)
  - Decisions inherited, and decisions changed with why
  - Unverified findings and the missing checks
  - Per Fix: approach, verification, same-cause range and result, and the changes not added
  - The round's outcome and why the round ended or stopped
  - Carry-over candidates and existing Issues
  - The seat table, the planner's model, and the URL of the posted status comment
  - The path brainstorming classified
  - The verified list used (file name) and its count per verdict
  - Per Fix: how its variants and statement sites were handled
  - The fix checks: how many, their files, and what each found

## Scope

Work only on the resolved review directory and the branch / PR it reviews.

- **Do not go read uncommitted changes in other worktrees or branches.** If you find them, keep them out of the plan
- Do not go hunting for problems the reviews did not raise; the only exception is the limited same-cause check in **Decision rules**
- Implementation comes after approval. Do not edit product code during planning
- After implementation, land on the reviewed PR. Do not open a second PR
- Post the round's status comment on the reviewed existing PR when **PR status comment before finishing** requires it. Do not open a second PR

## Porting

The decision rules and **Ending a round** do not depend on this repository. Step 2's routing, the review directory locations, the Spec location, and the examples do. To move the skill to another repository, follow `references/porting.md`.

## Rationalizations and what is actually true

| Excuse | Reality |
|---|---|
| "It is bounded, so no Spec" | The user's instruction outranks the skill. Write one on all three paths |
| "The reviewer's suggested fix makes the reported input pass, so adopt it" | A suggested fix is a hypothesis. Check it against every variant the verified list marks `violates` |
| "The fix is small; the fix check is overhead" | A fix that adds a condition can leave documents stating the old one. The fix check costs minutes; a missed one costs another round |
| "I presented the whole plan, so approval is implied" | Presenting is not approving. Wait for an explicit go-ahead |
| "It reproduces at HEAD, so it is a Fix" | Reproducing shows validity. A preexisting problem is Skip with carry-over; check the base |
| "The docstring is factually wrong, so fix it" | A wrong statement is judged by its consequence. A Low doc finding is Skip |
| "One line of docs is not over-fixing" | Docs are work too. Without `H`, `D1`, or `N` it goes to Skip |
| "It needs a design call, but it is only one extra test" | Adding a test is work. If a call is needed, ask for the call |
| "I cannot verify this High, so Skip it" | That hides a missing check. Mark it `unverified`; with no Fix left, stop as insufficient verification |
| "The user said 進めて, so take everything" | Only a finding the user named is `N` |
| "It is Medium, but bad enough to call High" | Re-evaluate only with the impact that justifies it, never to adopt |
| "Safety is not a D1 result kind, so this Medium stays Skip" | If it fits one of the three items of Safety re-evaluation and you can show the path, it is High; decide it under `H` |
| "Secrets might leak, so call it High" | Without the entry, input, environment, and destination it is not re-evaluated; judge it at its original severity |
| "It only happens when `../` comes in, so it is a latent bug for Hold" | An input the normal path accepts without a check is an input real use produces. A write outside the scope is High by item 2 |
| "There were already changes in another worktree, so let me build on them" | A diff of unknown provenance is out of scope. Look only at what you were given |
| "Four models flagged it, so obviously fix it" | The basis is the criterion and its evidence, not vote count |
| "I can design this myself, so skip brainstorming" | Path classification and the approval gate live in brainstorming |
| "The working tree shows it fixed, so it is resolved" | That may be someone's uncommitted diff. Confirm with `git show <HEAD>:<path>` |
| "The earlier Approve covers this HEAD" | A stale seat's Approve is about an older HEAD. It approves nothing now |
| "Nothing is left, so all findings are resolved" | Write 「今回の方針で追加修正する項目はない」; Skip findings are still there |
| "Fixing the required-template contract solves it at the root" | Third-party compatibility work. If policy settled it, skip it |
| "It is a question of intended behaviour, so let me ask" | Hold is for few-line latent-bug fixes. Behaviour questions go to Skip plus one Spec line |
| "進めて is implementation only, not commit/push" | This section is the commit/push instruction. After related tests pass, land |
| "Related tests are not enough; CLAUDE.md wants verify.sh full" | Local landing gate is related tests. Full verify is CI on the existing PR |
| "Don't commit unless the user types commit" | This section is that instruction for this workflow |
| "Present the finishing-a-development-branch menu" | Do not. Push to the existing PR |
| "Review fixes get their own PR / that's how #144 did it" | Push to the existing reviewed PR. Extra `*-review-fixes` PRs are out |
| "The extra review-fixes branch already exists, throwing it away is waste" | Sunk cost. Land on the reviewed PR's head branch |
| "The plan is enough in chat" | The next round reads the record on the PR. Rounds that end must post |
| "Nothing was implemented, so I should not post" | `no_fix_needed` and `stopped_*` rounds must post; only `awaiting_approval` is optional |
| "I already pushed, so a comment is unnecessary" | Leaving results on the PR is part of landing |
| "The records post failed, so post without the record" | Never fall back. Fix the record or stop and report |
| "--edit-last is enough" | That overwrites another agent sharing the same GitHub account. Update only this round's comment from this agent |

## Red flags — stop and return to the procedure

- You are about to push without the fix check, or after a second fix check that still leaves a Fix
- You are reading a review's own words instead of the verified list's verdict for a finding the list covers
- You cannot state the Spec's path
- You cannot state the reproduction steps for something you put in Fix
- A finding or review artifact brought in from outside the resolved review directory, or an uncommitted source/test file, is load-bearing as verification evidence (review artifacts inside the resolved directory are valid input whatever their tracking state)
- You are about to implement without the user's explicit go-ahead
- For a finding placed in Fix / 対応する, you cannot show which of `H`, `D1`, or `N` it satisfies and the evidence
- A preexisting finding is in Fix, or a Medium / Low / Info is in Fix without `D1`, `N`, or a safety re-evaluation
- A finding raised to High for safety, and you cannot name its item and path (entry, input, environment, destination)
- An unverified finding is in Resolved, Skip, or Hold
- A Resolved verdict rests on a working-tree file
- Hold contains a question about intended behaviour, a feature, or a finding kept only because its severity is low
- You are about to record `no_fix_needed` while a Fix, Hold, or unverified decision remains
- You are about to write that all findings were resolved while Skip remains
- You are about to run `./scripts/ci/verify.sh full` or `./scripts/ci/verify-devenv.sh` as a condition of commit/push
- You are about to open a new PR for the review fixes, or push a `*-review-fixes` branch
- You are about to present the `finishing-a-development-branch` menu
- You are waiting for a second "commit" / "push" after related tests passed
- You are about to commit with failing related tests
- You are about to write `review-fix-planning-*` directly under `${TMPDIR:-/tmp}`
- You are about to skip `worktree remove` and only `rm -rf` (breaks git registration)
- You are about to leave `$REPRO_ROOT` in place after step 3
- You are about to use a hyphenated name (`review-fix-planning-wt`, `-head`, `-repro-root`) instead of `mktemp`
- You are about to end a round as `fixes_pushed`, `no_fix_needed`, or `stopped_*` while the reviewed PR is open and no status comment was posted
- You are about to post without `--records-file`, or with a hand-built `gh` call, after the helper refused a record
- You are about to use `gh pr comment --edit-last`
- You are about to edit another agent's PR comment or another round's comment
