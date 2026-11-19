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


def test_duplicate_models_are_rejected_across_different_agents(tmp_path: Path) -> None:
    # Only one of the same-model agents has a model_key, as when an agent defines an effort variant.
    content = TEMPLATE.replace(
        'model = "model-one"\n',
        'model = "model-one"\nmodel_key = "identity-one"\n',
    ).replace(
        'model = "model-two"\n',
        'model = "model-one"\nprovider = "different-provider"\n',
    )
    path = tmp_path / "template.toml"
    path.write_text(content)
    with pytest.raises(ConfigError) as error:
        load_config(path)
    assert error.value.category == "duplicate_model"


def test_model_identity_key_rejects_provider_aliases(tmp_path: Path) -> None:
    distinct = TEMPLATE.replace(
        'model = "model-one"\n',
        'model = "model-one"\nprovider = "provider-one"\n',
    ).replace(
        'model = "model-two"\n',
        'model = "model-two"\nprovider = "provider-two"\n',
    )
    path = tmp_path / "template.toml"
    path.write_text(distinct)
    load_config(path)
    # Put the same identity on both agents without changing their provider/model values.
    shared_identity = distinct.replace("provider =", 'model_key = "shared-model"\nprovider =')
    path.write_text(shared_identity)
    with pytest.raises(ConfigError) as error:
        load_config(path)
    assert error.value.category == "duplicate_model"


def test_diversity_constraint_checks_fallback_candidates(tmp_path: Path) -> None:
    path = tmp_path / "template.toml"
    path.write_text(TEMPLATE + '[workflows.audit.exclude_same_model_as]\ninspect = "implement"\n')
    with pytest.raises(ConfigError):
        load_config(path)
