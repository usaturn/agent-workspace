from pathlib import PurePosixPath

import pytest

from tools.herdr_pr_review.instructions import (
    PR_REVIEW_SKILL,
    REVIEW_FIX_PLANNING_SKILL,
    InstructionError,
    NamingError,
    TargetError,
    agent_name_prefix,
    build_instruction,
    parse_target,
    planner_agent_name,
    pr_review_args,
    review_fix_planning_args,
    reviewer_agent_name,
    tab_label,
)
from tools.herdr_pr_review.models import AgentEntry, HerdrPrReviewError, PullRequestTarget, Repository, SkillSyntax

PARENT_445 = PullRequestTarget(repository=Repository.PARENT, number=445)
PUBLIC_12 = PullRequestTarget(repository=Repository.PUBLIC, number=12)
SYNTAX = SkillSyntax(
    formats={
        "claude": "/{skill} {args}",
        "devin": "/devin:{skill} {args}",
        "pi": "/skill:{skill} {args}",
        "cursor": "/{skill} {args}",
    }
)


@pytest.mark.parametrize(
    ("spec", "expected"),
    [
        ("445", PARENT_445),
        ("#445", PARENT_445),
        ("  #445\n", PARENT_445),
        ("usaturn/maatlog-poc#445", PARENT_445),
        ("usaturn/maatlog#12", PUBLIC_12),
        ("Usaturn/MaatLog#12", PUBLIC_12),
        ("https://github.com/usaturn/maatlog-poc/pull/445", PARENT_445),
        ("https://github.com/usaturn/maatlog/pull/12", PUBLIC_12),
        ("https://github.com/usaturn/maatlog/pull/12/files", PUBLIC_12),
        ("https://github.com/usaturn/maatlog/pull/12?w=1#discussion_r1", PUBLIC_12),
    ],
)
def test_parse_target_accepts(spec: str, expected: PullRequestTarget) -> None:
    assert parse_target(spec) == expected


@pytest.mark.parametrize(
    "spec",
    [
        "",
        "#",
        "0",
        "#0445",
        "-1",
        "abc",
        "usaturn/maatlog",
        "https://github.com/usaturn/maatlog/issues/12",
        "http://github.com/usaturn/maatlog/pull/12",
        "https://www.github.com/usaturn/maatlog/pull/12",
        "https://github.com/usaturn/maatlog/pull/12abc",
    ],
)
def test_parse_target_rejects_unparseable(spec: str) -> None:
    with pytest.raises(TargetError, match="解釈できません"):
        parse_target(spec)


@pytest.mark.parametrize("spec", ["other/repo#1", "usaturn/other#1", "https://github.com/other/maatlog/pull/1"])
def test_parse_target_rejects_other_repositories(spec: str) -> None:
    with pytest.raises(TargetError, match="対象外のリポジトリ") as caught:
        parse_target(spec)
    assert caught.value.spec == spec
    assert isinstance(caught.value, HerdrPrReviewError)


def test_tab_labels_and_prefixes() -> None:
    assert (tab_label(PARENT_445), tab_label(PUBLIC_12)) == ("pr#445", "pub#12")
    assert (agent_name_prefix(PARENT_445), agent_name_prefix(PUBLIC_12)) == ("pr445-", "pub12-")


def test_agent_names() -> None:
    assert reviewer_agent_name(PARENT_445, 1, "claude") == "pr445-r1-claude"
    assert reviewer_agent_name(PUBLIC_12, 3, "pi") == "pub12-r3-pi"
    assert planner_agent_name(PARENT_445, "claude") == "pr445-plan-claude"
    assert planner_agent_name(PUBLIC_12, "devin") == "pub12-plan-devin"
    with pytest.raises(ValueError):
        reviewer_agent_name(PARENT_445, 0, "claude")


@pytest.mark.parametrize(
    ("target", "kind"),
    [
        (PARENT_445, "Claude"),
        (PARENT_445, "claude code"),
        (PARENT_445, "k" * 30),
        (PullRequestTarget(repository=Repository.PUBLIC, number=10**20), "cursor"),
    ],
)
def test_agent_name_rule_violation(target: PullRequestTarget, kind: str) -> None:
    with pytest.raises(NamingError) as caught:
        reviewer_agent_name(target, 1, kind)
    assert caught.value.name.startswith(agent_name_prefix(target))
    with pytest.raises(NamingError):
        planner_agent_name(target, kind)


def test_skill_args() -> None:
    assert pr_review_args(PARENT_445) == "#445"
    assert pr_review_args(PUBLIC_12) == "https://github.com/usaturn/maatlog/pull/12"
    # Issue #483: a bare number would resolve against the parent's origin, so both repositories get the URL
    assert review_fix_planning_args(PARENT_445) == "https://github.com/usaturn/maatlog-poc/pull/445"
    assert review_fix_planning_args(PUBLIC_12) == "https://github.com/usaturn/maatlog/pull/12"
    assert (
        review_fix_planning_args(PUBLIC_12, review_dir=PurePosixPath("reviews/usaturn/maatlog/#12-feat-x"))
        == "reviews/usaturn/maatlog/#12-feat-x"
    )


@pytest.mark.parametrize("review_dir", ["/abs/reviews/#12-x", "reviews/../x", ".", "reviews/#12 x", "reviews/#12\tx"])
def test_review_dir_must_be_a_safe_relative_path(review_dir: str) -> None:
    with pytest.raises(ValueError):
        review_fix_planning_args(PUBLIC_12, review_dir=PurePosixPath(review_dir))


@pytest.mark.parametrize(
    ("kind", "expected"),
    [
        ("claude", "/pr-review #445"),
        ("devin", "/devin:pr-review #445"),
        ("pi", "/skill:pr-review #445"),
        ("cursor", "/pr-review #445"),
    ],
)
def test_build_instruction_uses_skill_syntax(kind: str, expected: str) -> None:
    entry = AgentEntry(command="launch-a")
    args = pr_review_args(PARENT_445)
    assert build_instruction(entry, kind=kind, skill=PR_REVIEW_SKILL, args=args, syntax=SYNTAX) == expected


def test_build_instruction_for_public_pr_and_planning() -> None:
    entry = AgentEntry(command="launch-a")
    args = pr_review_args(PUBLIC_12)
    review = build_instruction(entry, kind="devin", skill=PR_REVIEW_SKILL, args=args, syntax=SYNTAX)
    assert review == "/devin:pr-review https://github.com/usaturn/maatlog/pull/12"
    planning = build_instruction(
        entry, kind="pi", skill=REVIEW_FIX_PLANNING_SKILL, args=review_fix_planning_args(PUBLIC_12), syntax=SYNTAX
    )
    assert planning == "/skill:review-fix-planning https://github.com/usaturn/maatlog/pull/12"


def test_override_instruction_replaces_skill_syntax() -> None:
    entry = AgentEntry(command="launch-x", instruction="/custom-{skill} {args} please")
    for kind in ("claude", "gemini"):
        result = build_instruction(entry, kind=kind, skill=PR_REVIEW_SKILL, args="#445", syntax=SYNTAX)
        assert result == "/custom-pr-review #445 please"


def test_override_without_skill_placeholder() -> None:
    entry = AgentEntry(command="launch-x", instruction="/review-this {args}")
    assert build_instruction(entry, kind="claude", skill=PR_REVIEW_SKILL, args="#445", syntax=SYNTAX) == (
        "/review-this #445"
    )


def test_args_are_not_reinterpreted_as_placeholders() -> None:
    entry = AgentEntry(command="launch-x")
    result = build_instruction(entry, kind="claude", skill=PR_REVIEW_SKILL, args="{skill} {args}", syntax=SYNTAX)
    assert result == "/pr-review {skill} {args}"


@pytest.mark.parametrize("kind", ["unknown", ""])
def test_unresolved_kind_is_error_even_with_override(kind: str) -> None:
    for entry in (AgentEntry(command="launch-x"), AgentEntry(command="launch-x", instruction="/{skill} {args}")):
        with pytest.raises(InstructionError) as caught:
            build_instruction(entry, kind=kind, skill=PR_REVIEW_SKILL, args="#445", syntax=SYNTAX)
        assert (caught.value.command, caught.value.kind, caught.value.skill) == ("launch-x", kind, PR_REVIEW_SKILL)
        assert "launch-x" in str(caught.value)
        assert isinstance(caught.value, HerdrPrReviewError)


def test_kind_missing_from_syntax_is_error() -> None:
    entry = AgentEntry(command="launch-g")
    with pytest.raises(InstructionError) as caught:
        build_instruction(entry, kind="gemini", skill=PR_REVIEW_SKILL, args="#445", syntax=SYNTAX)
    message = str(caught.value)
    assert "launch-g" in message
    assert "gemini" in message
    assert "pr-review" in message


@pytest.mark.parametrize(
    ("skill", "args"),
    [("PR-Review", "#445"), ("pr review", "#445"), ("pr-review", ""), ("pr-review", "  "), ("pr-review", "#445\n")],
)
def test_invalid_skill_or_args(skill: str, args: str) -> None:
    with pytest.raises(InstructionError):
        build_instruction(AgentEntry(command="launch-a"), kind="claude", skill=skill, args=args, syntax=SYNTAX)
