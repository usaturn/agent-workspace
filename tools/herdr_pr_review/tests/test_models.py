import json
from datetime import UTC
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

import tools.herdr_pr_review as package
from tools.herdr_pr_review.herdr import (
    AGENT_NAME_PATTERN,
    INPUT_READY_STATUSES,
    SETTLED_STATUSES,
    AgentInfo,
    AgentStatus,
    CommandResult,
    CreatedTab,
    HerdrError,
    HerdrErrorCode,
    PaneInfo,
    TabInfo,
)
from tools.herdr_pr_review.models import (
    MAX_REVIEWERS,
    AgentEntry,
    Clock,
    HerdrPrReviewError,
    PullRequestTarget,
    Repository,
    ReviewConfig,
    RunConflictError,
    RunResult,
    RunStatus,
    SkillSyntax,
    SlotResult,
    SlotRole,
    SlotStatus,
    SystemClock,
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


def test_review_config_accepts_up_to_the_limit() -> None:
    reviewers = [f"launch-{number}" for number in range(1, MAX_REVIEWERS + 1)]
    config = ReviewConfig.model_validate(
        _config(reviewers=reviewers, detect_timeout_seconds=1, review_timeout_seconds=86400)
    )
    assert len(config.reviewers) == MAX_REVIEWERS == 8
    assert (config.detect_timeout_seconds, config.review_timeout_seconds) == (1, 86400)


@pytest.mark.parametrize(
    "overrides",
    [
        {"reviewers": []},
        {"reviewers": [f"launch-{number}" for number in range(MAX_REVIEWERS + 1)]},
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


@pytest.mark.parametrize(
    ("reviewers", "positions"),
    [
        (["launch-a", "launch-b", "launch-a"], "1・3 番目"),
        (["launch-a --fast", "  launch-a   --fast  "], "1・2 番目"),
        (["launch-a", "launch-a　"], "1・2 番目"),
        ([{"command": "launch-a", "instruction": "/{skill} {args}"}, "launch-a"], "1・2 番目"),
        (["launch-a", "launch-b", "launch-a", "launch-b", "launch-a"], "1・3・5 番目、2・4 番目"),
    ],
    ids=["same", "spaces", "ideographic-space", "instruction", "groups"],
)
def test_review_config_rejects_reviewers_with_the_same_command(reviewers: list[object], positions: str) -> None:
    with pytest.raises(ValidationError) as caught:
        ReviewConfig.model_validate(_config(reviewers=reviewers))
    (detail,) = caught.value.errors(include_url=False, include_input=False)
    assert detail["loc"] == ("reviewers",)
    message = detail["msg"]
    assert f"（{positions}）" in message
    assert "<モデル名>.md" in message
    assert "別のモデルを起動するコマンド" in message
    assert "launch-" not in message


def test_review_config_accepts_distinct_commands_and_a_planner_sharing_one() -> None:
    reviewers = ["launch-a", "launch-ab", "launch-a --fast", "Launch-a", "  launch-c  "]
    config = ReviewConfig.model_validate(_config(reviewers=reviewers, planner="launch-a"))
    assert [entry.command for entry in config.reviewers] == reviewers
    assert config.planner.command == "launch-a"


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


def test_system_clock_is_a_clock() -> None:
    clock: Clock = SystemClock()
    first = clock.monotonic()
    clock.sleep(0)
    assert clock.monotonic() >= first
    assert clock.now().tzinfo is UTC


TARGET_445 = PullRequestTarget(repository=Repository.PARENT, number=445)


def _reviewer(position: int, status: SlotStatus = SlotStatus.COMPLETED) -> SlotResult:
    artifact = Path(f"reviews/#445-feat/model-{position}.md") if status is SlotStatus.COMPLETED else None
    return SlotResult(
        role=SlotRole.REVIEWER, position=position, command=f"launch-{position}", status=status, artifact=artifact
    )


def _planner(status: SlotStatus = SlotStatus.COMPLETED) -> SlotResult:
    return SlotResult(role=SlotRole.PLANNER, command="launch-plan", status=status)


def test_run_result_accepts_consistent_statuses() -> None:
    started = RunResult(
        target=TARGET_445,
        tab_id="w1:t1",
        status=RunStatus.PLANNING_STARTED,
        reviewers=(_reviewer(1), _reviewer(2)),
        planner=_planner(),
    )
    assert started.planner is not None
    failed = RunResult(
        target=TARGET_445,
        tab_id="w1:t1",
        status=RunStatus.REVIEW_FAILED,
        reviewers=(_reviewer(1), _reviewer(2, SlotStatus.BLOCKED)),
    )
    assert failed.planner is None
    RunResult(
        target=TARGET_445,
        tab_id="w1:t1",
        status=RunStatus.PLANNING_FAILED,
        reviewers=(_reviewer(1),),
        planner=_planner(SlotStatus.LAUNCH_FAILED),
    )


@pytest.mark.parametrize(
    ("status", "reviewers", "planner"),
    [
        (RunStatus.PLANNING_STARTED, (_reviewer(1), _reviewer(2, SlotStatus.TIMED_OUT)), _planner()),
        (RunStatus.PLANNING_STARTED, (_reviewer(1),), None),
        (RunStatus.PLANNING_STARTED, (_reviewer(1),), _planner(SlotStatus.PROMPT_FAILED)),
        (RunStatus.REVIEW_FAILED, (_reviewer(1), _reviewer(2)), None),
        (RunStatus.REVIEW_FAILED, (_reviewer(1, SlotStatus.LAUNCH_FAILED),), _planner()),
        (RunStatus.PLANNING_FAILED, (_reviewer(1),), _planner()),
        (RunStatus.PLANNING_FAILED, (_reviewer(1),), None),
        (RunStatus.PLANNING_STARTED, (_reviewer(2), _reviewer(1)), _planner()),
        (RunStatus.PLANNING_STARTED, (_reviewer(1), _planner()), _planner()),
        (RunStatus.PLANNING_STARTED, (_reviewer(1),), _reviewer(2)),
        (RunStatus.REVIEW_FAILED, (), None),
    ],
)
def test_run_result_rejects_inconsistent_statuses(
    status: RunStatus, reviewers: tuple[SlotResult, ...], planner: SlotResult | None
) -> None:
    with pytest.raises(ValidationError):
        RunResult(target=TARGET_445, tab_id="w1:t1", status=status, reviewers=reviewers, planner=planner)


@pytest.mark.parametrize(
    "data",
    [
        {"role": "reviewer", "command": "launch-a", "status": "blocked"},
        {"role": "reviewer", "position": 0, "command": "launch-a", "status": "blocked"},
        {"role": "reviewer", "position": 1, "command": "launch-a", "status": "completed"},
        {"role": "planner", "position": 1, "command": "launch-a", "status": "completed"},
        {"role": "planner", "command": "launch-a", "status": "completed", "artifact": "reviews/x.md"},
        {"role": "planner", "command": "", "status": "completed"},
    ],
)
def test_slot_result_rejects_invalid(data: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        SlotResult.model_validate(data)


def test_slot_status_values() -> None:
    assert [status.value for status in SlotStatus] == [
        "completed",
        "launch_failed",
        "kind_unresolved",
        "prompt_failed",
        "blocked",
        "timed_out",
    ]
    assert [status.value for status in RunStatus] == ["planning_started", "review_failed", "planning_failed"]


HERDR_FIXTURES = Path(__file__).parent / "fixtures" / "herdr"


def _envelopes() -> list[tuple[str, dict[str, Any]]]:
    envelopes: list[tuple[str, dict[str, Any]]] = []
    for path in sorted(HERDR_FIXTURES.glob("*.json")):
        data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
        if data.get("type") != "startup_timeline":
            envelopes.append((path.name, data))
    return envelopes


def _results(result_type: str) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    for _, envelope in _envelopes():
        stdout: str = envelope["stdout"].strip()
        if envelope["exit_code"] == 0 and stdout.startswith("{"):
            result: dict[str, Any] = json.loads(stdout)["result"]
            if result["type"] == result_type:
                results.append(result)
    return results


def test_agent_info_parses_every_probe_agent_response() -> None:
    raw = [result["agent"] for kind in ("agent_info", "agent_prompted") for result in _results(kind)]
    raw += [agent for result in _results("agent_list") for agent in result["agents"]]
    assert len(raw) == 22
    parsed = [AgentInfo.model_validate(agent) for agent in raw]
    assert {info.agent for info in parsed} == {"claude", "devin", "pi", "cursor"}
    assert {info.workspace_id for info in parsed} == {"w1"}
    assert any(info.name is None for info in parsed)
    assert any(info.name == "probe446-r1-claude" for info in parsed)
    assert {info.agent_status for info in parsed} == {AgentStatus.IDLE, AgentStatus.DONE}
    extra = parsed[0].model_extra
    assert extra is not None
    assert "terminal_id" in extra


def test_tab_and_pane_types_parse_probe_responses() -> None:
    created = [CreatedTab.model_validate(result) for result in _results("tab_created")]
    assert [(item.tab.label, item.tab.tab_id, item.root_pane.pane_id) for item in created] == [
        ("probe446", "w1:t1", "w1:p1")
    ]
    tabs = [TabInfo.model_validate(tab) for result in _results("tab_list") for tab in result["tabs"]]
    assert [(tab.tab_id, tab.label) for tab in tabs] == [("w1:t1", "probe446")]
    panes = [PaneInfo.model_validate(result["pane"]) for result in _results("pane_info")]
    assert sorted(pane.pane_id for pane in panes) == ["w1:p2", "w1:p3", "w1:p4"]
    assert {pane.tab_id for pane in panes} == {"w1:t1"}


def test_error_codes_cover_every_probe_error() -> None:
    observed: set[str] = set()
    for _, envelope in _envelopes():
        stderr: str = envelope["stderr"].strip()
        if stderr.startswith("{"):
            observed.add(json.loads(stderr)["error"]["code"])
    known = {code.value for code in HerdrErrorCode}
    assert observed <= known
    assert known - observed == {"agent_blocked", "cli_usage", "invalid_response", "execution_failed"}


def test_herdr_error_keeps_code_and_unknown_codes() -> None:
    error = HerdrError(
        HerdrErrorCode.AGENT_NOT_FOUND, "agent target x not found", argv=["herdr", "agent", "get", "x"], exit_code=1
    )
    assert isinstance(error, HerdrPrReviewError)
    assert error.code == "agent_not_found"
    assert str(error) == "agent_not_found: agent target x not found"
    assert error.message == "agent target x not found"
    assert (error.argv, error.exit_code) == (("herdr", "agent", "get", "x"), 1)
    future = HerdrError("future_code", "new behaviour")
    assert (future.code, future.argv, future.exit_code) == ("future_code", (), None)


def test_status_sets_and_agent_name_pattern() -> None:
    assert SETTLED_STATUSES == {AgentStatus.IDLE, AgentStatus.DONE, AgentStatus.BLOCKED}
    assert INPUT_READY_STATUSES == {AgentStatus.IDLE, AgentStatus.DONE}
    for good in ("pr445-r1-claude", "pub12-plan-devin", "a", "a" * 32, "a_b-1"):
        assert AGENT_NAME_PATTERN.fullmatch(good)
    for bad in ("Probe446-Upper", "1abc", "a" * 33, "pr#445", "", "-a", "a b"):
        assert not AGENT_NAME_PATTERN.fullmatch(bad)


def test_command_result_matches_fixture_envelope() -> None:
    for name, envelope in _envelopes():
        result = CommandResult(
            argv=tuple(envelope["argv"]),
            exit_code=envelope["exit_code"],
            stdout=envelope["stdout"],
            stderr=envelope["stderr"],
        )
        assert result.argv[0] == "herdr", name
    with pytest.raises(ValidationError):
        CommandResult.model_validate({"argv": ["herdr"], "exit_code": 0, "stdout": "", "stderr": "", "elapsed_ms": 1})
