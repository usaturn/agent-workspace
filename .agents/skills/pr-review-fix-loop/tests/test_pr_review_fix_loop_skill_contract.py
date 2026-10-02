from __future__ import annotations

from pathlib import Path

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
