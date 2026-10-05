from __future__ import annotations

from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[4]
AGENTS_LOOP = REPO_ROOT / ".agents/skills/pr-review-fix-loop/SKILL.md"
CLAUDE_LOOP = REPO_ROOT / ".claude/skills/pr-review-fix-loop/SKILL.md"
AGENTS_REVIEW = REPO_ROOT / ".agents/skills/pr-review/SKILL.md"
CLAUDE_REVIEW = REPO_ROOT / ".claude/skills/pr-review/SKILL.md"
AGENTS_PLAN = REPO_ROOT / ".agents/skills/review-fix-planning/SKILL.md"
CLAUDE_PLAN = REPO_ROOT / ".claude/skills/review-fix-planning/SKILL.md"
DEVIN_REVIEW = REPO_ROOT / ".devin/skills/pr-review/SKILL.md"
README = REPO_ROOT / ".devcontainer/README.md"
COMMITTED_SOURCE_RECIPE = (
    "git -C '<request-inspect の repository_root>' show "
    "'<request-inspect の context.head_sha>:<finding が指す repository 相対パス>'"
)


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def test_loop_skills_are_explicit_only_and_describe_the_cli_and_private_worker_boundary() -> None:
    for path in (AGENTS_LOOP, CLAUDE_LOOP):
        content = read(path)
        frontmatter = content.split("---", 2)[1]
        assert "name: pr-review-fix-loop" in frontmatter
        assert "disable-model-invocation: true" in frontmatter
        assert "herdr-pr-review <PR> --loop" in content
        assert "--max-iterations" in content
        assert "--hold-action" in content
        assert "request-inspect" in content
        assert "implementation-complete" in content
        assert "Controller" in content or "controller" in content
        assert "commit" in content and "push" in content
        assert "rebase" in content
        assert "承認" in content or "approval" in content


def test_existing_standalone_review_and_planning_gates_remain_and_loop_branches_are_conditional() -> None:
    for review_path, plan_path in ((AGENTS_REVIEW, AGENTS_PLAN), (CLAUDE_REVIEW, CLAUDE_PLAN)):
        review = read(review_path)
        planning = read(plan_path)
        assert "LOOP_CONTEXT_V1=" in review
        assert "request-inspect" in review
        assert "LOOP_CONTEXT_V1=" in planning
        assert "request-inspect" in planning
        assert "review-complete" in review
        assert "implementation-complete" not in review
        assert "plan-complete" in planning
        assert "Stop for approval" in planning or "明示的に「進めて」" in planning
        assert (
            "do not start implementing until the user explicitly says to proceed" in planning
            or "ユーザが明示的に「進めて」と言うまで実装に入らない" in planning
        )


def test_loop_worker_protocol_uses_real_cli_arguments_and_versioned_raw_findings_shape() -> None:
    for path in (AGENTS_LOOP, CLAUDE_LOOP):
        content = read(path)
        assert "python -m tools.herdr_pr_review.loop_worker request-inspect" in content
        assert '--request "$REQUEST"' in content
        assert '--main-root "$MAIN_ROOT"' in content
        assert '"schema_version":1' in content
        assert '"findings"' in content
        assert '"id"' in content
        assert '"content"' in content


def test_private_planner_reads_committed_target_head_and_rejects_incomplete_hold_fixes() -> None:
    for path in (AGENTS_PLAN, CLAUDE_PLAN):
        content = read(path)
        assert COMMITTED_SOURCE_RECIPE in content
        assert "$REPOSITORY_ROOT" not in content
        assert "COMMITTED" in content or "コミット済み" in content
        assert "repository_root" in content and "head_sha" in content
        assert (
            "Never read source/test under verification from working-tree files" in content
            or "working tree のファイルから読まない" in content
        )
        assert "fix_approach" in content and "change_targets" in content
        assert "verification_argv" in content
        assert "hold_action=fix" in content or "hold_action = fix" in content
        assert "STOP" in content or "停止" in content


def test_private_review_and_planning_use_request_bound_stdin_writer_and_keep_phase_boundaries() -> None:
    for path in (AGENTS_LOOP, CLAUDE_LOOP):
        content = read(path)
        assert "input-write" in content
        assert "python -m tools.herdr_pr_review.loop_worker input-write --request" in content
        assert "--main-root" in content
        assert "<<< " in content and '"schema_version":1' in content
        assert '"schema_version":1' in content
        assert "reviewer/planner/executor" in content or "reviewer・planner・executor" in content
        assert "never" in content.lower() or "行わない" in content
        assert "controller" in content.lower() or "controller" in content
    frontmatter = read(CLAUDE_REVIEW).split("---", 2)[1]
    assert "Bash(uv run *loop_worker input-write *)" in frontmatter


def test_private_review_snapshot_is_history_only_and_not_current_finding_evidence() -> None:
    for path in (AGENTS_REVIEW, CLAUDE_REVIEW):
        content = read(path)
        assert "previous_review" in content
        assert "Review history" in content
        assert "今回の入力" in content or "current findings" in content
        assert (
            "Do not use old findings as current" in content
            or "過去の指摘を今回の入力・finding・receiptとして扱わない" in content
        )


def test_readme_explains_n_repairs_as_n_plus_one_review_plan_executions() -> None:
    readme = (REPO_ROOT / ".devcontainer/README.md").read_text(encoding="utf-8")
    assert "N 回の修正には N+1 回の review/plan 実行" in readme
    assert "最後の round 番号は N（0 始まり）" in readme


def test_claude_executor_skill_preapproves_only_its_private_helper_commands() -> None:
    frontmatter = read(CLAUDE_LOOP).split("---", 2)[1]
    allowed_lines = [line for line in frontmatter.splitlines() if line.startswith("allowed-tools:")]
    assert len(allowed_lines) == 1
    tools = {item.strip() for item in allowed_lines[0].removeprefix("allowed-tools:").split(",")}
    assert tools == {
        "Read",
        "Grep",
        "Glob",
        "Edit(//tmp/maatlog-pr-loop-*/worktree/**)",
        "Write(//tmp/maatlog-pr-loop-*/worktree/**)",
        "Bash(uv run *loop_worker request-inspect *)",
        "Bash(uv run *loop_worker input-write *)",
        "Bash(uv run *loop_worker implementation-complete *)",
        "Bash(uv run *loop_worker fail *)",
    }


def test_private_input_write_is_documented_as_a_single_complete_write() -> None:
    for path in (AGENTS_LOOP, CLAUDE_LOOP, AGENTS_REVIEW, CLAUDE_REVIEW, DEVIN_REVIEW, AGENTS_PLAN, CLAUDE_PLAN):
        content = read(path)
        assert "input-write" in content
        assert "完全な JSON で一度だけ実行する" in content, path
        assert "既存の入力は上書きできない" in content, path


def test_private_workers_record_why_they_stop_with_the_request_bound_fail_helper() -> None:
    for path in (AGENTS_LOOP, CLAUDE_LOOP, AGENTS_REVIEW, CLAUDE_REVIEW, DEVIN_REVIEW, AGENTS_PLAN, CLAUDE_PLAN):
        content = read(path)
        assert "`fail --request ... --main-root ... --reason '<一行の理由>'`" in content, path
        assert "helper が既に失敗結果を記録していれば `fail` は拒否される" in content, path
        assert "失敗結果を記録済みなので" not in content, path
    frontmatter = read(CLAUDE_REVIEW).split("---", 2)[1]
    assert "Bash(uv run *loop_worker fail *)" in frontmatter


def test_executor_edits_only_the_owned_worktree_and_leaves_verification_to_the_controller() -> None:
    for path in (AGENTS_LOOP, CLAUDE_LOOP):
        content = read(path)
        assert "change_targets はこの worktree からの相対パス" in content
        assert "cwd や `repository_root` を基準に編集しない" in content
        assert "helper 以外のコマンド" in content


def test_loop_startup_from_an_agent_runs_in_the_background_and_is_monitored() -> None:
    for path in (AGENTS_LOOP, CLAUDE_LOOP):
        content = read(path)
        assert "run_in_background" in content
        assert "monitoring-long-tasks" in content
        assert "前景" in content


def test_loop_docs_cover_launch_wrapper_and_failure_recovery() -> None:
    for path in (AGENTS_LOOP, CLAUDE_LOOP):
        content = read(path)
        assert "herdr-pr-review-launch" in content
        assert "--wait" in content
        assert "EXIT=<code>" in content
        assert "bounded polling" in content
        assert "## 失敗・中断時の後処理" in content
        assert "kill -0" in content
        assert "worktree remove --force" in content
        assert "worktree prune" in content
        assert "owner record" in content


def test_monitoring_runtimes_pin_pi_bounded_polling() -> None:
    doc = read(REPO_ROOT / ".agents/monitoring-runtimes.md")
    assert "| pi |" in doc
    assert "herdr-pr-review-launch" in doc
    assert "--wait" in doc
    assert "EXIT=<code>" in doc
    assert "kill -0" in doc


def test_readme_documents_the_launch_wrapper() -> None:
    readme = read(README)
    assert "herdr-pr-review-launch" in readme
    assert "--check" in readme and "--wait" in readme
    assert "run-loop.sh" in readme
    assert "herdr-pr-review-loop.log" in readme
    assert "launch.json" in readme
    assert "EXIT=<code>" in readme
    assert ".agents/monitoring-runtimes.md" in readme


def test_stop_docs_say_only_the_stopped_slot_skips_the_timeout() -> None:
    interfaces = read(REPO_ROOT / "tools/herdr_pr_review/interfaces.rst")
    for content in (read(AGENTS_LOOP), read(CLAUDE_LOOP), read(README), interfaces):
        assert "フェーズの期限を待たずに停止" not in content
        assert "ほかの reviewer の完了か期限" in content


def test_readme_documents_owner_recovery_and_claude_executor_permissions() -> None:
    readme = read(README)
    assert "owner record の復旧" in readme
    assert "`session_dir`" in readme and "`pid`" in readme
    assert "確認できた場合に限り" in readme
    assert "/tmp/maatlog-pr-loop-*/worktree" in readme


@pytest.mark.parametrize("path", (AGENTS_LOOP, CLAUDE_LOOP))
def test_explicit_loop_finalizes_only_completed_zero_fix_review_with_controller_authority(path: Path) -> None:
    content = read(path)
    assert "## 成功時の finalization" in content
    assert "検証済み plan" in content and "Hold policy 適用後の有効 Fix が 0" in content
    assert "初回から修正不要" in content and "修正後の最終レビュー" in content
    assert "controller だけ" in content and "通常 review/planning に merge・Issue 更新の権限はない" in content
    assert "レビュー失敗・不正な plan・残る Hold-as-Fix・上限停止・中断・stale HEAD" in content


@pytest.mark.parametrize("path", (AGENTS_LOOP, CLAUDE_LOOP))
def test_finalization_documents_owned_pending_comment_before_guarded_confirmed_merge(path: Path) -> None:
    content = read(path)
    assert "actionable=0" in content and "修正の有無" in content and "元分類・元の理由・policy 理由" in content
    assert "既存の controller 所有コメント" in content and "初回コメント失敗なら merge しない" in content
    assert "repository/PR・head repository/branch・レビュー済み SHA" in content
    assert "expected head SHA" in content and "OPEN・non-draft・mergeability" in content
    assert "admin/bypass" in content and "MERGED と merge SHA" in content


@pytest.mark.parametrize("path", (AGENTS_LOOP, CLAUDE_LOOP))
def test_finalization_requires_exact_head_verification_and_public_ci_not_parent_waiver(path: Path) -> None:
    content = read(path)
    assert "修正をしなかった場合も" in content and "隔離 worktree" in content
    assert "./scripts/ci/verify-devenv.sh" in content and "./scripts/ci/verify.sh <profile>" in content
    assert "PR 全差分" in content and "fingerprint" in content
    assert "公開側 CI は同じ SHA で存在し green" in content
    assert "pending・missing・failing" in content
    assert "親の課金都合の CI waiver は親の check 結果だけ" in content


@pytest.mark.parametrize("path", (AGENTS_LOOP, CLAUDE_LOOP))
def test_linked_issue_updates_are_explicit_owned_and_conservatively_closed_after_merge(path: Path) -> None:
    content = read(path)
    assert "明示的な closing/link 関係" in content and "単なる #N 言及" in content
    assert "merge 前に" in content and "snapshot" in content
    assert "認証済み author + target 固有 marker" in content and "他人のコメント" in content
    assert "全 task/acceptance checkbox が checked" in content
    assert "残作業・post-merge audit がなく open child/sub-Issue がない" in content
    assert "曖昧・空の要件では自分から close せず" in content and "既に CLOSED" in content
    assert "GitHub 側の自動 close" in content and "更新後に観測した state" in content
    assert "確認済みコメント" in content and "state を unknown" in content
    assert "複数・関連 Issue なし" in content and "cross-repository" in content


@pytest.mark.parametrize("path", (AGENTS_LOOP, CLAUDE_LOOP))
def test_finalization_status_exposes_partial_and_uncertain_writes_without_blind_retry(path: Path) -> None:
    content = read(path)
    for status in ("not_started", "pending", "succeeded", "deferred", "failed", "unknown"):
        assert status in content, (path, status)
    assert "merge 後の失敗は部分完了" in content
    assert "応答不明は remote state/marker" in content and "書き込みを盲目的に繰り返さない" in content
    assert "終了コード 6" in content and "summary/ledger" in content


@pytest.mark.parametrize("path", (AGENTS_LOOP, CLAUDE_LOOP))
def test_recovery_is_direct_cli_new_run_bound_to_immutable_evidence_and_exact_target(path: Path) -> None:
    content = read(path)
    assert "herdr-pr-review OWNER/REPO#PR --loop --resume-finalization RUN_ID" in content
    assert (
        "herdr-pr-review-launch"
        not in content.split("```bash\nherdr-pr-review OWNER/REPO#PR", 1)[1].split("```", 1)[0]
    )
    assert "RUN_ID は保存済み run ID" in content and "path ではない" in content
    assert "旧 ledger/summary は変更せず" in content and "previous_run_id" in content
    assert "対象不一致・変更 HEAD・証跡不足" in content
    assert "--max-iterations / --hold-action" in content and "上書きしない" in content
    assert "確定済み merge・完了済み Issue 更新" in content
    assert "review・implementation・push を繰り返さない" in content and "MERGED 後も" in content


@pytest.mark.parametrize("path", (AGENTS_LOOP, CLAUDE_LOOP))
def test_recovery_requires_owner_safety_and_does_not_adopt_or_delete_prior_resources(path: Path) -> None:
    content = read(path)
    assert "owner/resource の確認を finalization-only recovery より先" in content
    assert "有効な prior evidence" in content and "同一 target/session" in content
    assert "確実に停止した PID" in content and "PID 再利用・権限不足・稼働中・不一致" in content
    assert "旧 run の retained worktree は自動で引き継がず削除しない" in content
    assert "旧・新 session の資源記録" in content and "新 owner を旧 token で削除しない" in content


@pytest.mark.parametrize("path", (AGENTS_LOOP, CLAUDE_LOOP))
def test_private_workers_never_receive_finalization_or_recovery_write_authority(path: Path) -> None:
    worker = read(path).split("## Private worker mode", 1)[1]
    assert "Issue comment・Issue state 更新・finalization/recovery をしない" in worker
    assert "Git commit、push、force push、rebase、merge、PR comment、別 PR 作成をしない" in worker


@pytest.mark.parametrize(
    "path", (AGENTS_LOOP, CLAUDE_LOOP, README, REPO_ROOT / "tools/herdr_pr_review/interfaces.rst")
)
def test_operational_docs_have_recovery_cli_and_no_obsolete_blanket_no_merge_policy(path: Path) -> None:
    content = read(path)
    assert "force push、rebase、merge、新 PR 作成は行わない" not in content
    assert "自動マージしない" not in content and "no auto-merge" not in content.lower()
    assert "herdr-pr-review OWNER/REPO#PR --loop --resume-finalization RUN_ID" in content


@pytest.mark.parametrize("path", (AGENTS_LOOP, CLAUDE_LOOP, README))
def test_manual_cleanup_documents_empty_dedicated_parent_removal_before_recovery(path: Path) -> None:
    # Missing this instruction leaves a removed worktree reported and its owner retained.
    heading = "### owner record の復旧" if path == README else "## 失敗・中断時の後処理"
    cleanup = read(path).split(heading, 1)[1].split("\n4.", 1)[0]
    step = cleanup.split("\n3.", 1)[1]
    assert "rmdir <owned-parent>" in step, "manual removal must also remove its confirmed empty dedicated parent"
    assert step.index("git worktree remove") < step.index("git worktree prune") < step.index("rmdir <owned-parent>")
    assert "専用親ディレクトリ" in step and "exact path" in step
    assert "空であること" in step and "空でない場合" in step
    assert "rm -rf" in step and "削除しない" in step and "glob" in step


@pytest.mark.parametrize("path", (AGENTS_LOOP, CLAUDE_LOOP, README))
def test_recovery_after_rejected_merge_documents_condition_and_procedure(path: Path) -> None:
    # Unconditional "recover after MERGED" wording sends operators into a manual-merge dead end
    # (exit 6, Issue not updated, owner retained) after deferred/failed/not_started merges.
    content = read(path)
    assert "succeeded・pending・unknown" in content
    assert "deferred・failed・not_started の後に外部で merge された PR は merge 成功とみなさず" in content
    assert "merge が deferred・failed・not_started で終わった PR も手動 merge しない" in content
    assert "最新の summary に表示された復旧コマンド" in content
    assert "その `session_dir` にある ledger の run ID" in content
    assert "PR の HEAD と base branch を変えずに解消できる原因" in content
    assert "saved finalization does not match the current target/reviewed HEAD" in content
    assert "再び deferred" not in content
