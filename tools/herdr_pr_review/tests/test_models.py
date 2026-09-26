import pytest
from pydantic import ValidationError

import tools.herdr_pr_review as package
from tools.herdr_pr_review.models import (
    MAX_REVIEWERS,
    AgentEntry,
    HerdrPrReviewError,
    PullRequestTarget,
    Repository,
    ReviewConfig,
    RunConflictError,
    SkillSyntax,
    contains_control_character,
)


def test_package_imports() -> None:
    assert package.__all__ == []
    assert package.__doc__ is not None
    assert "herdr-pr-review" in package.__doc__


@pytest.mark.parametrize(
    ("value", "expected"),
    [("ok", False), ("日本語", False), ("a\nb", True), ("a\tb", True), ("a\x7fb", True), ("a\x85b", True)],
)
def test_contains_control_character(value: str, expected: bool) -> None:
    assert contains_control_character(value) is expected


def test_agent_entry_accepts_plain_command_string() -> None:
    assert AgentEntry.model_validate("launch-a") == AgentEntry(command="launch-a", instruction=None)


def test_agent_entry_accepts_table_with_instruction() -> None:
    entry = AgentEntry.model_validate({"command": "launch-a", "instruction": "/{skill} {args}"})
    assert (entry.command, entry.instruction) == ("launch-a", "/{skill} {args}")
    assert AgentEntry(command="launch-a", instruction="/review-this {args}").instruction == "/review-this {args}"


@pytest.mark.parametrize(
    "data",
    [
        "",
        "   ",
        "launch\nnext",
        {"instruction": "/{skill} {args}"},
        {"command": "launch-a", "extra": 1},
        {"command": "launch-a", "instruction": "/review"},
        {"command": "launch-a", "instruction": "/{skill} {args} {model}"},
        {"command": "launch-a", "instruction": "/{skill} {{args}}"},
        {"command": "launch-a", "instruction": "{} {args}"},
        {"command": "launch-a", "instruction": "/{skill} {args}\n"},
        {"command": "launch-a", "instruction": "   "},
    ],
)
def test_agent_entry_rejects_invalid(data: object) -> None:
    with pytest.raises(ValidationError):
        AgentEntry.model_validate(data)


def _config(**overrides: object) -> dict[str, object]:
    data: dict[str, object] = {"reviewers": ["launch-a", "launch-b"], "planner": "launch-a"}
    data.update(overrides)
    return data


def test_review_config_defaults() -> None:
    config = ReviewConfig.model_validate(_config())
    assert [entry.command for entry in config.reviewers] == ["launch-a", "launch-b"]
    assert config.planner == AgentEntry(command="launch-a")
    assert (config.detect_timeout_seconds, config.review_timeout_seconds) == (120, 3600)


def test_review_config_accepts_duplicates_up_to_the_limit() -> None:
    config = ReviewConfig.model_validate(
        _config(reviewers=["launch-a"] * MAX_REVIEWERS, detect_timeout_seconds=1, review_timeout_seconds=86400)
    )
    assert len(config.reviewers) == MAX_REVIEWERS == 8
    assert (config.detect_timeout_seconds, config.review_timeout_seconds) == (1, 86400)


@pytest.mark.parametrize(
    "overrides",
    [
        {"reviewers": []},
        {"reviewers": ["launch-a"] * (MAX_REVIEWERS + 1)},
        {"reviewers": "launch-a"},
        {"planner": None},
        {"reviewer": ["typo"]},
        {"detect_timeout_seconds": 0},
        {"detect_timeout_seconds": 3601},
        {"detect_timeout_seconds": 1.5},
        {"detect_timeout_seconds": True},
        {"review_timeout_seconds": 86401},
        {"review_timeout_seconds": "60"},
    ],
)
def test_review_config_rejects_invalid(overrides: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        ReviewConfig.model_validate(_config(**overrides))


def test_review_config_requires_planner() -> None:
    with pytest.raises(ValidationError):
        ReviewConfig.model_validate({"reviewers": ["launch-a"]})


def test_skill_syntax_accepts_valid_table() -> None:
    syntax = SkillSyntax(formats={"claude": "/{skill} {args}", "my-agent_2": "/x:{skill} {args}"})
    assert syntax.formats["my-agent_2"] == "/x:{skill} {args}"


@pytest.mark.parametrize(
    "formats",
    [
        {},
        {"unknown": "/{skill} {args}"},
        {"Claude": "/{skill} {args}"},
        {"2agent": "/{skill} {args}"},
        {"claude": "/{skill}"},
        {"claude": "/review {args}"},
        {"claude": "/{skill} {args} {extra}"},
        {"claude": "/{skill}\t{args}"},
    ],
)
def test_skill_syntax_rejects_invalid(formats: dict[str, str]) -> None:
    with pytest.raises(ValidationError):
        SkillSyntax(formats=formats)


def test_pull_request_target() -> None:
    target = PullRequestTarget(repository=Repository.PUBLIC, number=12)
    assert (target.repository, target.number) == ("usaturn/maatlog", 12)
    assert Repository.PARENT == "usaturn/maatlog-poc"
    for data in ({"repository": "usaturn/maatlog", "number": 0}, {"repository": "usaturn/maatlog", "number": "12"}):
        with pytest.raises(ValidationError):
            PullRequestTarget.model_validate(data)
    with pytest.raises(ValidationError):
        PullRequestTarget.model_validate({"repository": "other/repo", "number": 1})


def test_run_conflict_error_lists_conflicts() -> None:
    error = RunConflictError(tab_label="pr#445", agent_names=["pr445-r1-claude"])
    assert isinstance(error, HerdrPrReviewError)
    assert (error.tab_label, error.agent_names) == ("pr#445", ("pr445-r1-claude",))
    assert "pr#445" in str(error)
    assert "pr445-r1-claude" in str(error)
    with pytest.raises(ValueError):
        RunConflictError(tab_label=None, agent_names=[])
