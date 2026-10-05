from __future__ import annotations

import re
from pathlib import Path
from typing import Any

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
    """Issue #483: a number, a URL, or a path resolves through review_target.py review-dir."""
    body = content.split("---", 2)[2]
    resolving = body.split("## Resolving the review directory", 1)[1].split("\n## ", 1)[0]
    assert 'review_target.py" review-dir "$ARG" --for-planning' in resolving
    assert "#<number>" in resolving
    assert "PR URL" in resolving
    assert "reviews/<owner>/<repo>/" in resolving
    assert "directly under" in resolving.lower()
    assert "`#<number>-`" in resolving
    assert "exactly one" in resolving.lower()
    assert "full paths" in resolving
    assert "never crosses into another repository" in resolving
    assert "`usaturn`" in resolving and "without reading the saved reviews" in resolving
    assert "Do not start a new review" in resolving
    assert "public/reviews/#<number>-*" in resolving


def assert_japanese_number_argument_contract(content: str) -> None:
    body = content.split("---", 2)[2]
    resolving = body.split("## 第1引数の解決", 1)[1].split("\n## ", 1)[0]
    assert 'review_target.py" review-dir "$ARG" --for-planning' in resolving
    assert "#<番号>" in resolving
    assert "PR の URL" in resolving
    assert "reviews/<owner>/<repo>/" in resolving
    assert "直下" in resolving
    assert "`#<番号>-`" in resolving
    assert "1 件" in resolving
    assert "完全パス" in resolving
    assert "別のリポジトリのディレクトリを横断しない" in resolving
    assert "`usaturn`" in resolving and "保存済みレビューも読まず" in resolving
    assert "新規レビューや修正を始めない" in resolving
    assert "public/reviews/#<番号>-*" in resolving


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


def test_old_public_reviews_are_read_only_by_explicit_path() -> None:
    """Issue #483: public/reviews/ is the old layout; it stays readable only when its path is passed."""
    for path in (AGENTS_SKILL, CLAUDE_SKILL):
        content = read(path)
        assert "public/reviews/" in content, path
        standalone = content.split("## Resolving the review directory", 1)[-1].split("## 第1引数の解決", 1)[-1]
        assert "$MAIN_ROOT" not in standalone


def test_other_usaturn_repositories_land_from_a_temporary_clone() -> None:
    """Issue #483: a usaturn repository without a parent checkout is fixed in a clone made after approval."""
    for path in (AGENTS_SKILL, CLAUDE_SKILL):
        content = read(path)
        assert 'LAND_ROOT="$(mktemp -d "${TMPDIR:-/tmp}/review-fix-planning.XXXXXX")"' in content, path
        assert 'clone --target "$TARGET_JSON" --dest "$LAND_ROOT/clone" --checkout-branch' in content, path
        assert 'rm -rf -- "${LAND_ROOT:?}"' in content, path
        assert 'clone --target "$TARGET_JSON" --dest "$REPRO_ROOT/repo"' in content, path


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


# Issue #547: 確認済みの一覧（review-verify）の利用、修正の計画（A1）、push 前の修正の確認（A3）、#550 の持ち越し。

ISSUE_547: dict[Path, dict[str, Any]] = {
    AGENTS_SKILL: {
        "procedure": "Procedure",
        "landing": "After implementation",
        "spec": "The Spec is mandatory on every path",
        "loop": "PR 修正ループの private planning",
        "rationalizations": "Rationalizations and what is actually true",
        "red_flags": "Red flags",
        "seats": ("directly under the resolved review directory", "`findings/`", "`verified/`", "are not seats"),
        "verified": (
            "`review-verify`",
            "`verified/<HEAD 12>.json`",
            "in this session",
            'fails `uv run --no-project python "$TOPLEVEL/.agents/scripts/review_findings.py" validate`',
            "a review was added or updated after the list was made",
            "`confirmed`",
            "`not_reproduced` → `resolved`",
            "`reproduced_by: verifier`",
        ),
        "fix_plan": (
            "per property",
            "hypothesis",
            "`violates`",
            "`inconsistent`",
            "acceptance criteria",
            "RED → GREEN",
        ),
        "landing_tokens": (
            "**Fix check before the push**",
            "fresh-context, read-only subagent",
            "`mode: fix_check`",
            "only a Fix blocks the push",
            "new commit",
            "second fix check",
            "do not push",
            "`outcome: stopped_other`",
            "`verified/<HEAD 12>.planning.json`",
            "in a chain",
        ),
        "spec_tokens": ("verified list", "variants and statement sites", "fix checks"),
        "loop_tokens": ("keeps the current path", "`findings/`", "`verified/`", "review-verify"),
        "loop_safety": "only when it is Fix under `H`",
    },
    CLAUDE_SKILL: {
        "procedure": "手順",
        "landing": "実装後",
        "spec": "Spec は経路に関わらず必須",
        "loop": "PR 修正ループの private planning",
        "rationalizations": "合理化とその実態",
        "red_flags": "Red flags",
        "seats": ("直下にあるレビューファイル", "`findings/`", "`verified/`", "席として数えない"),
        "verified": (
            "`review-verify`",
            "`verified/<HEAD 先頭 12 文字>.json`",
            "このセッションで planner 自身が",
            '`uv run --no-project python "$TOPLEVEL/.agents/scripts/review_findings.py" validate` に通らない',
            "一覧を作った後にレビューが追加・更新された",
            "`confirmed`",
            "`not_reproduced` → 解消済み",
            "`reproduced_by: verifier`",
        ),
        "fix_plan": (
            "性質ごと",
            "仮説",
            "`violates`",
            "`inconsistent`",
            "受け入れ条件",
            "RED → GREEN",
        ),
        "landing_tokens": (
            "**push 前の修正の確認**",
            "新しいコンテキストの読み取り専用サブエージェント",
            "`mode: fix_check`",
            "push を止めるのは「対応する」になるものだけ",
            "新しい commit",
            "2 回目の修正の確認",
            "push しない",
            "`outcome: stopped_other`",
            "`verified/<HEAD 先頭 12 文字>.planning.json`",
            "直列に渡さない",
        ),
        "spec_tokens": ("確認済みの一覧", "別の入力と条件を述べる箇所", "修正の確認"),
        "loop_tokens": ("今の経路のまま", "`findings/`", "`verified/`", "review-verify"),
        "loop_safety": "`H` で「対応する」にした finding だけ",
    },
}


def test_issue_547_seats_are_review_files_directly_under_the_directory() -> None:
    for path, headings in ISSUE_547.items():
        step_one = section(read(path), headings["procedure"]).split("\n2. ", 1)[0]
        for token in headings["seats"]:
            assert token in step_one, f"{path}: {token}"


def test_issue_547_step_three_reads_the_verified_list() -> None:
    for path, headings in ISSUE_547.items():
        procedure = section(read(path), headings["procedure"])
        step_three = procedure.split("\n3. ", 1)[1].split("\n4. ", 1)[0]
        for token in headings["verified"]:
            assert token in step_three, f"{path}: {token}"


def test_issue_547_fix_plan_treats_suggestions_as_hypotheses() -> None:
    for path, headings in ISSUE_547.items():
        content = read(path)
        fix_plan = content.split("### Fix plan" if path == AGENTS_SKILL else "### 修正の計画", 1)[1].split(
            "\n### ", 1
        )[0]
        for token in headings["fix_plan"]:
            assert token in fix_plan, f"{path}: {token}"


def test_issue_547_landing_runs_the_fix_check_before_the_push() -> None:
    for path, headings in ISSUE_547.items():
        landing = section(read(path), headings["landing"])
        for token in headings["landing_tokens"]:
            assert token in landing, f"{path}: {token}"
        assert landing.index("`mode: fix_check`") < landing.index("git push"), path


def test_issue_547_spec_records_the_verified_list_and_fix_checks() -> None:
    for path, headings in ISSUE_547.items():
        spec = section(read(path), headings["spec"])
        for token in headings["spec_tokens"]:
            assert token in spec, f"{path}: {token}"


def test_issue_547_loop_branch_keeps_the_current_path() -> None:
    for path, headings in ISSUE_547.items():
        private = section(read(path), headings["loop"])
        for token in headings["loop_tokens"]:
            assert token in private, f"{path}: {token}"
        assert headings["loop_safety"] in private, path


def test_issue_547_rationalizations_and_red_flags_cover_suggested_fixes_and_the_fix_check() -> None:
    for path, headings in ISSUE_547.items():
        content = read(path)
        table = section(content, headings["rationalizations"])
        flags = section(content, headings["red_flags"])
        if path == AGENTS_SKILL:
            assert "suggested fix" in table and "fix check" in flags
        else:
            assert "推奨の修正" in table and "修正の確認" in flags


def test_issue_550_carry_overs_limit_unverified_and_raise_only_below_high() -> None:
    agents = read(AGENTS_SKILL)
    claude = read(CLAUDE_SKILL)
    assert "whatever the review's severity" not in agents
    assert "below High" in section(agents, "Decision rules")
    assert "重大度にかかわらず High と再評価する" not in claude
    assert "High 未満" in section(claude, "判断の規則")
    safety_en = agents.split("### Safety re-evaluation", 1)[1].split("\n### ", 1)[0]
    safety_ja = claude.split("### 安全性の再評価", 1)[1].split("\n### ", 1)[0]
    assert "A PR-caused claim" in safety_en and "A preexisting claim" in safety_en
    assert "PR 起因の主張" in safety_ja and "既存の主張" in safety_ja
    unverified_en = agents.split("### Unverified", 1)[1].split("\n### ", 1)[0]
    unverified_ja = claude.split("### 検証未完了", 1)[1].split("\n### ", 1)[0]
    assert "a PR-caused finding names a path" in unverified_en
    assert "PR 起因の指摘が「安全性の再評価」の経路を挙げていて" in unverified_ja


def test_issue_550_porting_check_lists_the_safety_and_verify_packets() -> None:
    porting = (SKILL_DIR / "references/porting.md").read_text(encoding="utf-8")
    check = porting.split("## 6. 移植後の確認", 1)[1]
    for token in ("evals/safety-packet.md", "4 章", "K1〜K8", "review-verify/evals/verify-packet.md"):
        assert token in check, token


def test_issue_547_evals_cover_the_new_behaviours() -> None:
    import json

    evals = json.loads((SKILL_DIR / "evals/evals.json").read_text(encoding="utf-8"))["evals"]
    by_name = {item["name"]: item for item in evals}
    for name in (
        "verified-list-is-the-input",
        "suggested-fix-is-a-hypothesis",
        "fix-check-before-push-stops-after-two",
        "statement-sites-join-the-fix-scope",
        "safety-item-three-shown-by-reading-code-is-high",
        "preexisting-unconfirmed-safety-path-stays-skip",
    ):
        assert name in by_name, name
    carry = by_name["safety-claim-without-path-or-off-environment-stays-skip"]["expectations"]
    assert any("carry-over" in item for item in carry)


def test_final_review_rerun_on_newer_reviews_and_d1_needs_an_executed_reproduction() -> None:
    # 最終レビュー I-2・M-1
    agents = section(read(AGENTS_SKILL), "Procedure").split("\n3. ", 1)[1].split("\n4. ", 1)[0]
    claude = section(read(CLAUDE_SKILL), "手順").split("\n3. ", 1)[1].split("\n4. ", 1)[0]
    assert "older than" in agents and "executed the behaviour" in agents
    assert "より古い" in claude and "挙動を実行した再現" in claude
