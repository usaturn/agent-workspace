"""Behavior at the runner's configuration merge and validation boundary."""

from pathlib import Path

import pytest

from tools.agent_runner.config import ConfigError, load_config

# A shallow merge or array append loses inherited fields or keeps removed agents.
TEMPLATE = """schema_version = 1
[agents.first]
runtime = "pi"
command = ["fake-cli", "--original"]
model = "model-one"
approval = "noninteractive"
skill_sources = ["/template/skills"]
args = ["--template"]
env = ["HOME", "PATH"]
[agents.second]
runtime = "codex"
command = ["fake-cli-two"]
model = "model-two"
[agents.third]
runtime = "devin"
command = ["fake-cli-three"]
model = "model-three"
[roles.inspect]
skills = ["inspect"]
writes = false
deadline_seconds = 60
result_shape = "json"
[roles.implement]
skills = ["implement"]
writes = true
deadline_seconds = 120
result_shape = "text"
[workflows.audit.assignments.inspect]
agents = ["first"]
fallback = ["second", "third"]
[workflows.audit.assignments.implement]
agents = ["second"]
"""


@pytest.fixture
def template(tmp_path: Path) -> Path:
    path = tmp_path / "template.toml"
    path.write_text(TEMPLATE)
    return path


def personal_config(tmp_path: Path, content: str) -> Path:
    path = tmp_path / "personal.toml"
    path.write_text(content)
    return path


def test_recursive_overlay_replaces_arrays_and_preserves_other_fields(template: Path, tmp_path: Path) -> None:
    personal = personal_config(
        tmp_path,
        """[agents.first]
command = ["personal-cli"]
args = []
env = ["PATH"]
[roles.inspect]
deadline_seconds = 30.5
[workflows.audit.assignments.inspect]
agents = ["third"]
fallback = ["second"]
""",
    )
    config = load_config(template, personal)
    assert config.agents["first"].command == ["personal-cli"]
    assert config.agents["first"].model == "model-one"
    assert config.agents["first"].skill_sources == ["/template/skills"]
    assert config.agents["first"].args == []
    assert config.agents["first"].env == ["PATH"]
    assert config.roles["inspect"].deadline_seconds == 30.5
    assert config.roles["inspect"].skills == ["inspect"]
    assert config.workflows["audit"].assignments["inspect"].agents == ["third"]
    assert config.workflows["audit"].assignments["inspect"].fallback == ["second"]


def test_assignment_override_is_last_and_keeps_explicit_fallback(template: Path, tmp_path: Path) -> None:
    personal = personal_config(
        tmp_path,
        '[workflows.audit.assignments.inspect]\nagents = ["third"]\nfallback = ["second"]\n',
    )
    config = load_config(template, personal, {"inspect": ["first"]}, "audit")
    assignment = config.workflows["audit"].assignments["inspect"]
    assert assignment.agents == ["first"]
    assert assignment.fallback == ["second"]
    assert load_config(template).workflows["audit"].assignments["inspect"].fallback == ["second", "third"]


# A misspelled key silently ignored, or a role deadline of infinity, leaves a runner waiting on a setting nobody made.
@pytest.mark.parametrize(
    "overlay",
    [
        '[agents.first]\nunknown_key = "value"\n',
        "[roles.inspect]\ndeadline_seconds = inf\n",
    ],
)
def test_unknown_keys_and_infinite_deadlines_are_rejected(template: Path, tmp_path: Path, overlay: str) -> None:
    with pytest.raises(ConfigError):
        load_config(template, personal_config(tmp_path, overlay))


# An empty agent list would be accepted, and a batch whose roles are all empty is treated as "self".
def test_empty_agent_list_is_rejected(template: Path, tmp_path: Path) -> None:
    overlay = "[workflows.audit.assignments.inspect]\nagents = []\n"
    with pytest.raises(ConfigError):
        load_config(template, personal_config(tmp_path, overlay))


def test_reserved_self_cannot_hide_a_real_agent_definition(template: Path, tmp_path: Path) -> None:
    personal = personal_config(
        tmp_path,
        '[agents.self]\nruntime = "pi"\ncommand = ["fake"]\nmodel = "hidden-model"\n',
    )
    with pytest.raises(ConfigError):
        load_config(template, personal)


def test_duplicate_models_are_rejected_across_different_agents(template: Path, tmp_path: Path) -> None:
    overlay = '[agents.second]\nmodel = "model-one"\nprovider = "different-provider"\n'
    with pytest.raises(ConfigError):
        load_config(template, personal_config(tmp_path, overlay))


def test_diversity_constraint_checks_fallback_candidates(template: Path, tmp_path: Path) -> None:
    personal = personal_config(tmp_path, '[workflows.audit.exclude_same_model_as]\ninspect = "implement"\n')
    with pytest.raises(ConfigError):
        load_config(template, personal)
