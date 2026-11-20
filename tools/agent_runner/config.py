"""TOML configuration loading and semantic validation without exposing configuration values."""

import os
import re
import tomllib
from copy import deepcopy
from pathlib import Path
from typing import cast

from pydantic import ValidationError

from tools.agent_runner.models import Agent, Config

_CATEGORIES = frozenset(
    {
        "schema_version",
        "unknown_key",
        "invalid_type",
        "invalid_value",
        "invalid_reference",
        "duplicate_agent",
        "duplicate_model",
        "config_io",
        "invalid_toml",
        "nested_invocation",
        "invalid_config",
    }
)


class ConfigError(Exception):
    """A stable category, never a path, value, validation detail, or original error."""

    def __init__(self, category: str) -> None:
        self.category = category if category in _CATEGORIES else "invalid_config"
        super().__init__(f"agent-runner configuration error: {self.category}")


# controller=0, child=1, grandchild=2. An agent at this depth cannot start the runner.
MAX_DEPTH = 2


def check_depth() -> int:
    """Return the caller's depth; reject disallowed or malformed values, including those beyond the int digit limit."""
    depth = os.environ.get("AGENT_RUNNER_DEPTH", "")
    if not depth:
        return 0
    if re.fullmatch(r"[0-9]+", depth) is None:
        raise ConfigError("nested_invocation")
    try:
        caller_depth = int(depth)
    except ValueError:
        raise ConfigError("nested_invocation") from None
    if caller_depth >= MAX_DEPTH:
        raise ConfigError("nested_invocation")
    return caller_depth


def _read(path: Path) -> dict[str, object]:
    try:
        with path.open("rb") as stream:
            return tomllib.load(stream)
    except tomllib.TOMLDecodeError, UnicodeDecodeError:
        raise ConfigError("invalid_toml") from None
    except OSError:
        raise ConfigError("config_io") from None


def _override(data: dict[str, object], assignments: dict[str, list[str]], workflow: str | None) -> None:
    workflows = data.get("workflows")
    roles = data.get("roles")
    if (
        workflow is None
        or not isinstance(workflows, dict)
        or workflow not in workflows
        or not isinstance(roles, dict)
        or any(role not in roles for role in assignments)
    ):
        raise ConfigError("invalid_reference")
    workflows = cast(dict[str, object], workflows)
    selected = workflows[workflow]
    if not isinstance(selected, dict):
        raise ConfigError("invalid_type")
    selected = cast(dict[str, object], selected)
    existing = selected.setdefault("assignments", {})
    if not isinstance(existing, dict):
        raise ConfigError("invalid_type")
    existing = cast(dict[str, object], existing)
    for role, agents in assignments.items():
        previous = existing.get(role, {})
        if not isinstance(previous, dict):
            raise ConfigError("invalid_type")
        replacement = deepcopy(cast(dict[str, object], previous))
        replacement["agents"] = deepcopy(agents)
        existing[role] = replacement


def _validation_category(error: ValidationError) -> str:
    details = error.errors(include_url=False, include_context=False, include_input=False)
    if any(detail["loc"] == ("schema_version",) for detail in details):
        return "schema_version"
    if any(detail["type"] == "extra_forbidden" for detail in details):
        return "unknown_key"
    if any(detail["type"].endswith("_type") or detail["type"] == "missing" for detail in details):
        return "invalid_type"
    return "invalid_value"


def _model_identities(agent: Agent) -> set[str]:
    # model_key adds a match without replacing model, so cross-role exclusions still detect the same model.
    if agent.model_key is None:
        return {agent.model}
    return {agent.model, agent.model_key}


def _validate_references(config: Config) -> None:
    for workflow in config.workflows.values():
        models_by_role: dict[str, set[str]] = {}
        for role, assignment in workflow.assignments.items():
            if role not in config.roles:
                raise ConfigError("invalid_reference")
            seen_agents: set[str] = set()
            models: set[str] = set()
            for agent_name in assignment.agents + assignment.fallback:
                if agent_name == "self":
                    continue
                if agent_name in seen_agents:
                    raise ConfigError("duplicate_agent")
                seen_agents.add(agent_name)
                agent = config.agents.get(agent_name)
                if agent is None:
                    raise ConfigError("invalid_reference")
                models |= _model_identities(agent)
            models_by_role[role] = models
        for role, other in workflow.exclude_same_model_as.items():
            if role not in models_by_role or other not in models_by_role:
                raise ConfigError("invalid_reference")
            if models_by_role[role] & models_by_role[other]:
                raise ConfigError("duplicate_model")


def validate_config(config: Config, workflow: str | None = None) -> Config:
    """Revalidate mutable API instances and all semantic references."""
    try:
        validated = Config.model_validate(config.model_dump(warnings=False))
    except ValidationError:
        raise ConfigError("invalid_config") from None
    if workflow is not None and workflow not in validated.workflows:
        raise ConfigError("invalid_reference")
    _validate_references(validated)
    return validated


def load_config(
    template: Path,
    *,
    assignments: dict[str, list[str]] | None = None,
    workflow: str | None = None,
) -> Config:
    """Load template < assignment overrides, then validate the final form."""
    data = _read(template)
    if assignments:
        _override(data, assignments, workflow)
    try:
        config = Config.model_validate(data)
    except ValidationError as error:
        raise ConfigError(_validation_category(error)) from None
    return validate_config(config, workflow)
