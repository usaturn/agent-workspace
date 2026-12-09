"""Adapter protocol and fixed-name discovery; no concrete runtime is bundled."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from importlib import import_module
from pathlib import Path
from typing import Literal, Protocol, runtime_checkable

from tools.agent_runner.models import Agent, CollectionDiagnostic, Identity, Receipt, Request, Role, State, TokenUsage

ResponseError = Literal["response_missing", "json_object", "response_empty", "response_not_completed"]
JsonReason = Literal["no_candidate", "malformed_candidate", "malformed_container", "not_object"]


@dataclass(slots=True)
class ResponseSink:
    """Hold response details for the current attempt before runner redaction."""

    text: str | None = None
    error: ResponseError | None = None
    json_reason: JsonReason | None = None


@dataclass(frozen=True, slots=True)
class AdapterContext:
    request: Request
    agent: Agent
    role: Role
    work_dir: Path
    receipt_path: Path
    environment: Mapping[str, str] | None = None
    response_sink: ResponseSink = field(default_factory=ResponseSink)


@dataclass(frozen=True, slots=True)
class LaunchSpec:
    argv: tuple[str, ...]
    stdin: bytes
    env: dict[str, str] = field(default_factory=dict[str, str])


@dataclass(frozen=True, slots=True)
class Capabilities:
    noninteractive: bool = True
    stdin: bool = True


@dataclass(frozen=True, slots=True)
class AdapterOutcome:
    receipt: Receipt | None = None
    identity: Identity = field(default_factory=Identity)
    state: State | None = None
    # An earlier classification before adapter checks; never used to decide state.
    reported_state: State | None = None
    # Tool names observed as denied; reference only, never used to decide state or fallback.
    denied_tools: list[str] = field(default_factory=list[str])
    # Finite collection classifications; reference only, never used to decide state or fallback.
    collection_diagnostic: CollectionDiagnostic | None = None
    # Usage is reference only, never used to decide state or fallback.
    token_usage: TokenUsage = field(default_factory=lambda: TokenUsage(unmeasured_reason="not_supported"))


def token_count(value: object) -> int | None:
    """Use only nonnegative integer counts from runtime output, never booleans."""
    return value if type(value) is int and value >= 0 else None


@runtime_checkable
class Adapter(Protocol):
    capabilities: Capabilities

    def prepare(self, context: AdapterContext) -> LaunchSpec: ...

    def collect(self, context: AdapterContext, stdout_path: Path, stderr_path: Path) -> AdapterOutcome: ...


_MODULES = {
    "claude-code": "claude_code",
    "devin": "devin",
    "pi": "pi",
    "codex": "codex",
    "cursor": "cursor",
    "agy": "agy",
    "muse": "muse",
}


class UnsupportedRuntime(Exception):
    """Safe error for unknown, absent, or unusable adapters."""

    def __init__(self) -> None:
        super().__init__("agent-runner runtime is unsupported")


def module_name(runtime: str) -> str:
    """Return only a known full module name; runtime cannot supply an import path."""
    suffix = _MODULES.get(runtime)
    if suffix is None:
        raise UnsupportedRuntime()
    return f"tools.agent_runner.adapters.{suffix}"


def load_adapter(runtime: str) -> Adapter:
    """Load a module's ADAPTER, hiding import diagnostics that may contain secrets."""
    name = module_name(runtime)
    try:
        module = import_module(name)
        adapter: object = getattr(module, "ADAPTER", None)
        capabilities: object = getattr(adapter, "capabilities", None)
        if (
            not isinstance(capabilities, Capabilities)
            or not isinstance(adapter, Adapter)
            or not callable(adapter.prepare)
            or not callable(adapter.collect)
        ):
            raise UnsupportedRuntime()
    except Exception:
        raise UnsupportedRuntime() from None
    return adapter


def runtime_supported(runtime: str) -> bool:
    """Check/list helper: whether a usable adapter is currently installed."""
    try:
        load_adapter(runtime)
    except UnsupportedRuntime:
        return False
    return True
