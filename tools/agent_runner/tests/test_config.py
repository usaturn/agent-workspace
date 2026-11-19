"""Behavior at the runner's configuration loading and validation boundary."""

from pathlib import Path

import pytest

from tools.agent_runner.config import ConfigError, load_config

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


def test_assignment_override_keeps_template_fallback(tmp_path: Path) -> None:
    path = tmp_path / "template.toml"
    path.write_text(TEMPLATE.replace('fallback = ["second", "third"]', 'fallback = ["second"]'))
    config = load_config(path, assignments={"inspect": ["third"]}, workflow="audit")
    assignment = config.workflows["audit"].assignments["inspect"]
    assert assignment.agents == ["third"]
    assert assignment.fallback == ["second"]
    assert load_config(path).workflows["audit"].assignments["inspect"].agents == ["first"]


def test_reserved_self_cannot_hide_a_real_agent_definition(tmp_path: Path) -> None:
    path = tmp_path / "template.toml"
    path.write_text(TEMPLATE + '[agents.self]\nruntime = "pi"\ncommand = ["fake"]\nmodel = "hidden-model"\n')
    with pytest.raises(ConfigError):
        load_config(path)


def test_exclusion_compares_model_when_only_one_agent_has_a_model_key(tmp_path: Path) -> None:
    # Only one of the same-model agents has a model_key, as when an agent defines an effort variant.
    content = (
        TEMPLATE.replace(
            'model = "model-one"\n',
            'model = "model-one"\nmodel_key = "identity-one"\n',
        )
        .replace(
            'model = "model-two"\n',
            'model = "model-one"\nprovider = "different-provider"\n',
        )
        .replace('fallback = ["second", "third"]', 'fallback = ["third"]')
        + '[workflows.audit.exclude_same_model_as]\ninspect = "implement"\n'
    )
    path = tmp_path / "template.toml"
    path.write_text(content)
    with pytest.raises(ConfigError) as error:
        load_config(path)
    assert error.value.category == "duplicate_model"


def test_exclusion_compares_model_keys_across_roles(tmp_path: Path) -> None:
    shared_identity = (
        TEMPLATE.replace(
            'model = "model-one"\n',
            'model = "model-one"\nmodel_key = "shared-model"\nprovider = "provider-one"\n',
        )
        .replace(
            'model = "model-two"\n',
            'model = "model-two"\nmodel_key = "shared-model"\nprovider = "provider-two"\n',
        )
        .replace('fallback = ["second", "third"]', 'fallback = ["third"]')
    )
    path_without_exclusion = tmp_path / "without_exclusion.toml"
    path_without_exclusion.write_text(shared_identity)
    load_config(path_without_exclusion)

    path_with_exclusion = tmp_path / "with_exclusion.toml"
    path_with_exclusion.write_text(
        shared_identity + '[workflows.audit.exclude_same_model_as]\ninspect = "implement"\n'
    )
    with pytest.raises(ConfigError) as error:
        load_config(path_with_exclusion)
    assert error.value.category == "duplicate_model"


def test_same_agent_twice_in_one_role_is_rejected(tmp_path: Path) -> None:
    path = tmp_path / "template.toml"
    path.write_text(TEMPLATE.replace('fallback = ["second", "third"]', 'fallback = ["first", "third"]'))
    with pytest.raises(ConfigError) as error:
        load_config(path)
    assert error.value.category == "duplicate_agent"


def test_diversity_constraint_checks_fallback_candidates(tmp_path: Path) -> None:
    path = tmp_path / "template.toml"
    path.write_text(TEMPLATE + '[workflows.audit.exclude_same_model_as]\ninspect = "implement"\n')
    with pytest.raises(ConfigError):
        load_config(path)
