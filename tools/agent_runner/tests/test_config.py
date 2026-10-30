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


def test_reserved_self_cannot_hide_a_real_agent_definition(template: Path, tmp_path: Path) -> None:
    personal = personal_config(
        tmp_path,
        '[agents.self]\nruntime = "pi"\ncommand = ["fake"]\nmodel = "hidden-model"\n',
    )
    with pytest.raises(ConfigError):
        load_config(template, personal)


def test_duplicate_models_are_rejected_across_different_agents(template: Path, tmp_path: Path) -> None:
    # Only one of the same-model agents has a model_key, as when a personal overlay adds an effort variant.
    overlay = (
        '[agents.first]\nmodel_key = "identity-one"\n'
        '[agents.second]\nmodel = "model-one"\nprovider = "different-provider"\n'
    )
    with pytest.raises(ConfigError) as error:
        load_config(template, personal_config(tmp_path, overlay))
    assert error.value.category == "duplicate_model"


def test_model_identity_key_rejects_provider_aliases(template: Path, tmp_path: Path) -> None:
    overlay = '[agents.first]\nprovider = "provider-one"\n[agents.second]\nprovider = "provider-two"\n'
    load_config(template, personal_config(tmp_path, overlay))
    # Put the same identity on both agents without changing their provider/model values.
    shared_identity = overlay.replace("provider =", 'model_key = "shared-model"\nprovider =')
    with pytest.raises(ConfigError) as error:
        load_config(template, personal_config(tmp_path, shared_identity))
    assert error.value.category == "duplicate_model"


def test_diversity_constraint_checks_fallback_candidates(template: Path, tmp_path: Path) -> None:
    personal = personal_config(tmp_path, '[workflows.audit.exclude_same_model_as]\ninspect = "implement"\n')
    with pytest.raises(ConfigError):
        load_config(template, personal)
