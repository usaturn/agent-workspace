from __future__ import annotations

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[4]
AGENTS_SKILL = REPO_ROOT / ".agents/skills/review-fix-planning/SKILL.md"
CLAUDE_SKILL = REPO_ROOT / ".claude/skills/review-fix-planning/SKILL.md"
AGENTS_HELPER = REPO_ROOT / ".agents/skills/review-fix-planning/scripts/upsert_pr_comment.py"
CLAUDE_HELPER = REPO_ROOT / ".claude/skills/review-fix-planning/scripts/upsert_pr_comment.py"
REPO_CLEANUP_SKILLS = (
    REPO_ROOT / ".agents/skills/repo-cleanup-after-merge/SKILL.md",
    REPO_ROOT / ".claude/skills/repo-cleanup-after-merge/SKILL.md",
)


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def section(content: str, heading: str) -> str:
    """Body of the level-2 section whose heading starts with ``heading``."""
    marker = f"\n## {heading}"
    assert marker in content, heading
    return content.split(marker, 1)[1].split("\n## ", 1)[0]


def posting_table(content: str) -> str:
    rows = [line for line in content.splitlines() if line.startswith("| `") and "`fixes_pushed`" in line]
    assert rows, "posting table must have a fixes_pushed row"
    start = content.splitlines().index(rows[0])
    return "\n".join(content.splitlines()[start : start + 4])


def frontmatter_description(content: str) -> str:
    """Return the YAML frontmatter block (between the first two --- lines)."""
    parts = content.split("---")
    if len(parts) < 3:
        return ""
    return parts[1]


def assert_shared_landing_contract(content: str) -> None:
    """Landing recipe both runtimes must state, after an approved implementation."""
    lowered = content.lower()
    assert "commit" in lowered
    assert "push" in lowered
    assert "./scripts/ci/verify.sh full" in content
    assert "finishing-a-development-branch" in content
    assert "upsert_pr_comment.py" in content
    assert "<!-- review-fix-planning:agent:" in content
    assert "### レビュー状況" in content
    assert "### 作業判断" in content
    assert "### 作業結果" in content
    assert "--edit-last" in content
    assert_status_comment_snippet(content)


def assert_status_comment_snippet(content: str) -> None:
    """The posting snippet is run verbatim, so it must survive an unquoted heredoc."""
    # Bare backticks inside <<EOF would run the branch name as a command.
    assert "\\`$HEAD_BRANCH\\`" in content
    assert "\\`$HEAD_SHA\\`" in content
    assert "（`$HEAD_BRANCH`）" not in content
    assert ": `$HEAD_SHA`" not in content
    # The repository is passed explicitly; a PR number alone is ambiguous.
    assert '--repo "$PR_REPO"' in content


def assert_english_landing_contract(content: str) -> None:
    assert_shared_landing_contract(content)
    lowered = content.lower()
    assert "tests related to the implementation" in lowered
    assert "existing pr" in lowered
    assert "do not open a new pr" in lowered
    assert "stop for approval" in lowered
    assert "pr status comment before finishing" in lowered


def assert_japanese_landing_contract(content: str) -> None:
    assert_shared_landing_contract(content)
    assert "実装に関連したテスト" in content
    assert "既存 PR" in content
    assert "新しい PR を開かない" in content
    assert "承認を得て停止する" in content
    assert "作業終了前の PR 投稿" in content


def assert_english_number_argument_contract(content: str) -> None:
    """`#<number>` resolves to the single reviews/ top-level dir starting with it."""
    assert "#<number>" in content
    assert "reviews/" in content
    assert "directly under" in content.lower()
    assert "starts with" in content.lower()
    assert "exactly one" in content.lower()
    assert "multiple" in content.lower()
    # The match must require a hyphen after the number; assert on the body so
    # the description's `reviews/#<number>-*` cannot satisfy it.
    body = content.split("---", 2)[2]
    assert "`#<number>-`" in body


def assert_japanese_number_argument_contract(content: str) -> None:
    assert "#<番号>" in content
    assert "reviews/" in content
    assert "直下" in content
    assert "開始" in content
    body = content.split("---", 2)[2]
    assert "`#<番号>-`" in body
    assert "1 件" in content
    assert "複数" in content


def test_agents_skill_resolves_number_argument_to_reviews_dir() -> None:
    assert_english_number_argument_contract(read(AGENTS_SKILL))


def test_claude_skill_resolves_number_argument_to_reviews_dir() -> None:
    assert_japanese_number_argument_contract(read(CLAUDE_SKILL))


def test_agents_skill_lands_on_existing_pr_after_related_tests() -> None:
    assert_english_landing_contract(read(AGENTS_SKILL))


def test_claude_skill_lands_on_existing_pr_after_related_tests() -> None:
    assert_japanese_landing_contract(read(CLAUDE_SKILL))


def test_claude_helper_is_symlink_to_agents_helper() -> None:
    assert AGENTS_HELPER.is_file()
    assert CLAUDE_HELPER.is_symlink()
    assert CLAUDE_HELPER.resolve() == AGENTS_HELPER.resolve()


def test_pr_comment_lists_skipped_findings_without_spec_dependency() -> None:
    """Issue #235 A: no dangling reference to the gitignored Spec."""
    agents = read(AGENTS_SKILL)
    claude = read(CLAUDE_SKILL)
    assert "全件は Spec を参照" not in agents
    assert "全件は Spec を参照" not in claude
    agents_spec_lines = [line for line in agents.splitlines() if line.strip().startswith("- Spec:")]
    claude_spec_lines = [line for line in claude.splitlines() if line.strip().startswith("- Spec:")]
    assert agents_spec_lines, "agents template must keep a Spec: line"
    assert claude_spec_lines, "claude template must keep a Spec: line"
    assert any("gitignore" in line for line in agents_spec_lines)
    assert any("gitignore" in line for line in claude_spec_lines)
    assert "stand alone" in agents.lower()
    assert "単体で読める" in claude


def test_pr_posting_required_for_rounds_that_end_and_optional_while_awaiting_approval() -> None:
    """Issue #235 B kept planning-only posting optional; #494 U4 makes rounds that end post too."""
    agents = read(AGENTS_SKILL)
    claude = read(CLAUDE_SKILL)
    assert "Planning-only sessions still post" not in agents
    assert "計画のみのセッションも投稿する" not in claude
    assert "If this turn stops for approval, post once immediately before stopping" not in agents
    assert "承認待ちで止まるターンは停止直前に1回" not in claude
    for content in (agents, claude):
        table = posting_table(content)
        assert "`fixes_pushed`" in table and "`no_fix_needed`" in table and "`stopped_" in table, table
        assert "`awaiting_approval`" in table and "任意" in table, table


def test_pr_comment_purpose_is_record_not_stall_relief() -> None:
    """Issue #235 C: the comment is only a durable record, not stall relief."""
    agents = read(AGENTS_SKILL)
    claude = read(CLAUDE_SKILL)
    assert "durable record" in agents.lower()
    assert "永続的な記録" in claude
    assert "stall" in agents.lower()
    assert "stall" in claude.lower()
    assert "Monitor" in agents
    assert "Monitor" in claude


def test_skill_descriptions_do_not_advertise_pr_posting() -> None:
    """Issue #235 D: posting lives in the body section, not the description."""
    agents_desc = frontmatter_description(read(AGENTS_SKILL))
    claude_desc = frontmatter_description(read(CLAUDE_SKILL))
    assert "Before finishing, post review status" not in agents_desc
    assert "作業終了前の PR 投稿" not in claude_desc


def test_review_fix_examples_distinguish_public_and_parent_prs() -> None:
    """Issue #377 F-3: the application example names usaturn/maatlog and
    resolves MAIN_ROOT to the public checkout; the environment example points
    to the parent. Both keep related tests, not a full verifier, as the
    commit/push gate."""
    for path in (AGENTS_SKILL, CLAUDE_SKILL):
        content = read(path)
        assert re.search(r"usaturn/maatlog(?!-)", content), path
        assert "usaturn/maatlog-poc" in content, path
        assert "./scripts/ci/verify-devenv.sh" in content, path

        # Skill helpers live only in the parent repo; resolve via TOPLEVEL.
        assert '"$TOPLEVEL/.agents/skills/review-fix-planning/scripts/upsert_pr_comment.py"' in content, path
        assert '"$MAIN_ROOT/.agents/skills/review-fix-planning' not in content, path

        # The application-PR example names the public repo and the public
        # root, and never invokes the parent's verifier for it.
        example_lines = [line for line in content.splitlines() if line.lstrip().startswith(("Example:", "例:"))]
        assert example_lines, f"{path}: expected an example line"
        app_example = example_lines[0]
        assert re.search(r"usaturn/maatlog(?!-)", app_example), app_example
        assert "public/" in app_example, app_example
        assert "verify-devenv.sh" not in app_example, app_example

        # An environment-PR example points to the parent and names its verifier.
        env_lines = [
            line for line in content.splitlines() if "usaturn/maatlog-poc" in line and "verify-devenv.sh" in line
        ]
        assert env_lines, f"{path}: expected a parent-PR example"


def test_number_argument_searches_public_reviews_too() -> None:
    """Issue #377 review: public-PR review directories live under
    public/reviews/, so #<number> resolution must look there as well."""
    for path in (AGENTS_SKILL, CLAUDE_SKILL):
        content = read(path)
        assert "public/reviews/" in content, path


def test_spec_location_stays_in_parent_docs_draft() -> None:
    """Issue #377 review: Specs belong to the parent's docs_draft/; pinning them to
    $MAIN_ROOT would put parent development artifacts into the public/ checkout."""
    for path in (AGENTS_SKILL, CLAUDE_SKILL):
        content = read(path)
        assert "$MAIN_ROOT/docs_draft" not in content, path
        # Issue #333 review: public/.gitignore ignores docs_draft/ too, so the skill must not claim otherwise.
        assert "only gitignored" not in content, path
        assert "親でだけ gitignore 対象" not in content, path
        # Issue #333 review: `git rev-parse --show-toplevel` is the linked worktree itself when a session
        # starts there, so the Spec location is anchored at the main worktree through agent_tmp.py.
        assert "$TOPLEVEL/docs_draft/superpowers/" not in content, path
        assert (
            '"$(uv run --no-project python "$TOPLEVEL/.agents/scripts/agent_tmp.py" root)/docs_draft/superpowers/"'
            in content
        ), path


def test_repo_cleanup_selects_public_root_for_public_prs() -> None:
    """Issue #377 F-3: cleanup of a merged usaturn/maatlog PR runs inside the
    public/ checkout with gh calls pinned to the public repository."""
    for path in REPO_CLEANUP_SKILLS:
        content = read(path)
        assert re.search(r"usaturn/maatlog(?!-)", content), path
        assert "git -C public" in content, path
        assert "--repo usaturn/maatlog" in content, path


def test_loop_planning_verifies_findings_against_committed_requested_source() -> None:
    for path in (AGENTS_SKILL, CLAUDE_SKILL):
        content = read(path)
        assert (
            "git -C '<request-inspect の repository_root>' show "
            "'<request-inspect の context.head_sha>:<finding が指す repository 相対パス>'"
        ) in content
        assert "repository_root" in content and "head_sha" in content
        assert "COMMITTED" in content or "コミット済み" in content
        assert (
            "working tree のファイルから読まない" in content
            or "Never read source/test under verification from working-tree files" in content
        )
        assert "元分類が `fix`" in content and "元分類が `hold`" in content
        assert "`hold_action=fix`" in content
        assert "original_disposition" in content and "reason" in content
        assert "fix_approach" in content and "change_targets" in content
        assert "verification`" in content and "verification_argv" in content
        assert "安全な検証 command" in content and "STOP" in content


def test_loop_planning_reads_the_manifest_path_and_sends_only_supported_fields() -> None:
    for path in (AGENTS_SKILL, CLAUDE_SKILL):
        content = read(path)
        private = content.split("## PR 修正ループの private planning request", 1)[1].split("\n## ", 1)[0]
        assert "`manifest_path`" in private
        assert "`source` などこれ以外のキーを入力に含めない" in private
        assert "`change_targets` は repository 相対パスの配列" in private
        assert "`verification` は検証内容を説明する文字列" in private
        assert "plan-complete が拒否した場合" in private


# Issue #485: adoption by PR relation and severity, ending a round, review-records v1.

SKILL_HEADINGS = {
    AGENTS_SKILL: {"rules": "Decision rules", "ending": "Ending a round", "loop": "PR 修正ループの private planning"},
    CLAUDE_SKILL: {"rules": "判断の規則", "ending": "巡の終え方", "loop": "PR 修正ループの private planning"},
}
STATES = ("`fix`", "`hold`", "`skip`", "`resolved`", "`unverified`")
CRITERIA = ("`H`", "`D1`", "`N`")
OUTCOMES = (
    "`awaiting_approval`",
    "`fixes_pushed`",
    "`no_fix_needed`",
    "`stopped_insufficient_verification`",
    "`stopped_iteration_limit`",
    "`stopped_no_progress`",
    "`stopped_other`",
)
SKILL_DIR = REPO_ROOT / ".agents/skills/review-fix-planning"


def test_both_runtimes_share_the_decision_states_and_criteria() -> None:
    for path, headings in SKILL_HEADINGS.items():
        rules = section(read(path), headings["rules"])
        for token in (*STATES, *CRITERIA):
            assert token in rules, f"{path}: {token}"


def test_both_runtimes_share_the_round_outcomes() -> None:
    for path, headings in SKILL_HEADINGS.items():
        ending = section(read(path), headings["ending"])
        for token in OUTCOMES:
            assert token in ending, f"{path}: {token}"


def test_old_a_to_d_criteria_are_gone() -> None:
    for path in (AGENTS_SKILL, CLAUDE_SKILL):
        content = read(path)
        for old in ("(a)–(d)", "(a)〜(d)", "(a) a malfunction reproduced", "(a) 現行 HEAD で再現を確認した誤動作"):
            assert old not in content, f"{path}: {old}"


def test_prior_decisions_are_read_and_rounds_are_posted_with_records() -> None:
    for path in (AGENTS_SKILL, CLAUDE_SKILL):
        content = read(path)
        assert '"$TOPLEVEL/.agents/scripts/review_records.py" fold --repo "$PR_REPO" --pr "$PR_NUMBER"' in content
        assert '--records-file "$ROUND_JSON"' in content
        assert "references/round-records.md" in content
        assert ".agents/review-records.md" in content


def test_loop_branch_applies_the_same_adoption_rules() -> None:
    for path, headings in SKILL_HEADINGS.items():
        private = section(read(path), headings["loop"])
        assert "`H:`" in private and "`D1:`" in private, path
        assert "確認不足" in private and "fail" in private, path
        assert "`hold_action=fix`" in private, path
        assert "引き継ぎ" in private, path


def test_claude_skill_may_write_round_records() -> None:
    frontmatter = frontmatter_description(read(CLAUDE_SKILL))
    assert "Write(tmp/agents/**)" in frontmatter


def test_references_exist_for_records_and_porting() -> None:
    records = (SKILL_DIR / "references/round-records.md").read_text(encoding="utf-8")
    for token in ("fold", "validate", "--records-file", "agent_tmp.py", "outcome", "seats", "d1", "carry_over"):
        assert token in records, token
    porting = (SKILL_DIR / "references/porting.md").read_text(encoding="utf-8")
    for token in ("upsert_pr_comment.py", "review_records.py", "agent_tmp.py", "Superpowers", "gh", "uv", "#483"):
        assert token in porting, token


def test_evals_cover_the_issue_cases() -> None:
    import json

    evals = json.loads((SKILL_DIR / "evals/evals.json").read_text(encoding="utf-8"))["evals"]
    names = {item["name"] for item in evals}
    required = {
        "pr-introduced-verified-high-is-fixed",
        "preexisting-problem-is-carried-over",
        "surfaced-defect-counts-as-pr-caused",
        "only-medium-low-info-remain-ends-the-round",
        "info-feature-proposal-is-a-separate-candidate",
        "user-named-medium-is-additional-adoption",
        "suspected-high-without-environment-stops",
        "verification-uses-committed-content",
        "same-cause-findings-become-one-fix",
        "skipped-finding-without-new-evidence-is-inherited",
        "fix-introduced-high-is-new-pr-caused",
        "stale-approve-is-not-current-approval",
        "zero-fix-round-ends-without-commit",
        "hold-action-fix-adopts-only-hold",
        "iteration-limit-and-no-progress-are-stops",
        "no-copy-of-an-existing-rule",
        "rejections-keep-accepting-real-inputs",
        "seats-and-stale-files-are-reported",
        "decisions-are-posted-as-round-records",
        "d1-medium-with-reproduction-is-fixed",
        "historical-reviews-converge-earlier",
    }
    assert required <= names, sorted(required - names)
    for item in evals:
        assert item["expectations"], item["name"]


# Issue #534: a safety impact re-evaluates the severity to High; D1 stays unchanged.

SAFETY_HEADINGS = {AGENTS_SKILL: "Safety re-evaluation", CLAUDE_SKILL: "安全性の再評価"}
SAFETY_ITEMS = {
    AGENTS_SKILL: (
        "credentials or secrets reach a party not meant to receive them",
        "something outside the intended scope (the worktree, the target repository, the designated directory)",
        "a permission check or a pre-write check can be bypassed",
    ),
    CLAUDE_SKILL: (
        "資格情報・秘密情報が、想定していない相手",
        "意図した範囲（worktree、対象リポジトリ、指定ディレクトリ）の外を書き換える・削除する",
        "権限の確認や、書き込み前の検査を迂回できる",
    ),
}


def subsection(content: str, heading: str) -> str:
    """Body of the level-3 section whose heading is ``heading``."""
    marker = f"\n### {heading}\n"
    assert marker in content, heading
    body = content.split(marker, 1)[1]
    return re.split(r"\n#{2,3} ", body, maxsplit=1)[0]


def test_both_runtimes_define_the_same_three_safety_items() -> None:
    for path, heading in SAFETY_HEADINGS.items():
        rules = section(read(path), SKILL_HEADINGS[path]["rules"])
        safety = subsection(rules, heading)
        for item in SAFETY_ITEMS[path]:
            assert item in safety, f"{path}: {item}"
        assert "`H: 安全性 <" in safety, path
        assert "`H`" in safety and "#534" in safety, path


def test_loop_branch_records_safety_re_evaluation_with_the_same_prefix() -> None:
    for path, headings in SKILL_HEADINGS.items():
        private = section(read(path), headings["loop"])
        assert "`H: 安全性 <項目の番号>:`" in private, path


def test_evals_cover_the_safety_cases() -> None:
    import json

    evals = json.loads((SKILL_DIR / "evals/evals.json").read_text(encoding="utf-8"))["evals"]
    by_name = {item["name"]: item for item in evals}
    required = {
        "safety-medium-with-shown-path-is-high",
        "write-outside-scope-medium-is-high",
        "safety-claim-without-path-or-off-environment-stays-skip",
        "safety-path-unconfirmed-is-unverified",
        "preexisting-safety-high-needs-human-confirmation",
    }
    assert required <= set(by_name), sorted(required - set(by_name))
    for name in required:
        assert by_name[name]["files"] == ["evals/safety-packet.md"], name
    assert (SKILL_DIR / "evals/safety-packet.md").is_file()


def test_claude_references_are_symlinks_to_the_agents_references() -> None:
    for name in ("round-records.md", "porting.md"):
        linked = REPO_ROOT / ".claude/skills/review-fix-planning/references" / name
        assert linked.is_symlink(), linked
        assert linked.resolve() == (SKILL_DIR / "references" / name).resolve()
