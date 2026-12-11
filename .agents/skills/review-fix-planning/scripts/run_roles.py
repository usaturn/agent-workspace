"""設定の修正役割、または一度だけのPR全体レビューと修正確認を実行する。

successは応答の回収であり修正の合格ではない。selfは返された依頼を司令塔が実行する。
fix-checkの成果は既存review-verify dispatcherのacceptで別途検査して受け取る。
"""

import argparse
import fcntl
import hashlib
import importlib.util
import json
import os
import re
import secrets
import shlex
import stat
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Generator, Mapping, Sequence
from contextlib import ExitStack, chdir, contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import IO, Any, Literal, NotRequired, TypedDict, cast
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, ValidationError, field_validator

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT))

from tools.agent_runner import (  # noqa: E402
    Assignment,
    Config,
    ConfigError,
    RunnerError,
    Workflow,
    liveness,
    load_config,
    run_workflow,
)
from tools.agent_runner.adapters import Adapter, AdapterContext, AdapterOutcome, LaunchSpec, load_adapter  # noqa: E402
from tools.agent_runner.config import validate_config  # noqa: E402
from tools.agent_runner.environ import secret_values  # noqa: E402
from tools.agent_runner.models import (  # noqa: E402
    Attempt,
    BatchResult,
    CheckoutAudit,
    Payload,
    Request,
    Result,
    Runtime,
)
from tools.agent_runner.workspace import (  # noqa: E402
    CheckoutAuditError,
    WorkspaceError,
    blocks_acceptance,
    git_common_dir,
    require_auditable_checkouts,
    resolve_revision,
)


def load_module(name: str, path: Path) -> Any:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    # implement_task.py の dataclass・pydantic が自分のモジュールで型を解決できるよう、実行の前に登録する
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def _load(name: str, path: Path) -> Any:
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


controllers = _load("planning_roles_controller_runtimes", ROOT / ".agents/scripts/controller_runtimes.py")
verifier = load_module("planning_fix_dispatch", ROOT / ".agents/skills/review-verify/scripts/dispatch.py")
findings = verifier.load_review_findings()
review_target = load_module("planning_review_target", ROOT / ".agents/scripts/review_target.py")
review_entry = load_module("planning_review_run", ROOT / ".agents/skills/pr-review/scripts/review_run.py")
review_identity = load_module("planning_review_identity", ROOT / ".agents/skills/pr-review/scripts/review_identity.py")
implement_task = load_module(
    "planning_roles_implement_task", ROOT / ".agents/skills/issue-to-pr/scripts/implement_task.py"
)
secret_scan = load_module("planning_secret_scan", ROOT / ".agents/scripts/secret_scan.py")

LOCK_SCHEMA = "review-fix-planning/review-lock/v1"
RESERVATION_SCHEMA = "review-fix-planning/self-review-reservation/v1"
RECOVERY_SCHEMA = "review-fix-planning/self-review-recovery/v1"
REEMISSION_SCHEMA = "review-fix-planning/self-review-reemission/v1"


class RoleInputError(ValueError):
    """run_roles自身の入力の誤り。文は値・パスを含まない固定の文で、stderrにそのまま出す。"""


Cause = Literal[
    "request",
    "assign",
    "config",
    "output_dir",
    "fix_input",
    "planning",
    "staging",
    "checkout",
    "environment",
    "reservation_own",
    "reservation_other",
    "reservation_unrecorded",
    "lock_active",
    "lock_stale_own",
    "lock_stale_other",
    "lock_unknown",
    "recovery_input",
    "recovery_limit",
    "recovery_unavailable",
    "reemission",
    "reemission_limit",
]
Stage = Literal[
    "config",
    "controller",
    "request",
    "revision",
    "output_dir",
    "prompt",
    "checkout_audit",
    "write_exceptions",
    "fix_context",
    "staging",
    "planning",
    "reservation",
    "recovery",
    "reemission",
    "launch",
]


class RefusalError(TypedDict):
    check: str
    location: str
    message: str
    cause: Cause
    expected: NotRequired[str]
    actual: NotRequired[str]


class RoleRefusal(RoleInputError):
    def __init__(
        self,
        stage: Stage,
        errors: Sequence[RefusalError],
        *,
        operations: Sequence[dict[str, str]] = (),
        preserved: Sequence[dict[str, str]] = (),
    ) -> None:
        super().__init__(errors[0]["message"])
        self.stage: Stage = stage
        self.errors = list(errors)
        self.operations = list(operations)
        self.preserved = list(preserved)


@dataclass
class Progress:
    stage: Stage = "config"
    reservation: Literal["untouched", "consumed", "recovery_recorded", "unknown"] = "untouched"
    launched: bool = False
    stale_lock: Path | None = None


def _schema_refusal(error: ValidationError, stage: Literal["request", "fix_context"]) -> RoleRefusal:
    cause: Literal["request", "fix_input"] = "request" if stage == "request" else "fix_input"
    return RoleRefusal(
        stage,
        [
            {
                "check": f"{cause}.schema",
                "location": ".".join(map(str, detail["loc"])) or cause,
                "message": detail["msg"],
                "cause": cause,
            }
            for detail in error.errors(include_input=False, include_url=False, include_context=False)
        ],
    )


class PullRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    repository: str
    number: int

    @field_validator("repository")
    @classmethod
    def slug(cls, value: str) -> str:
        if re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", value) is None:
            raise ValueError("invalid repository slug")
        return value

    @field_validator("number")
    @classmethod
    def positive(cls, value: int) -> int:
        if value < 1:
            raise ValueError("PR number must be positive")
        return value


class RoleInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    repository: str
    source_head: str
    revision: str
    pr: PullRequest
    prompt: dict[str, str]

    @field_validator("repository")
    @classmethod
    def absolute(cls, value: str) -> str:
        if not Path(value).is_absolute():
            raise ValueError("repository must be absolute")
        return value

    @field_validator("source_head", "revision")
    @classmethod
    def commit(cls, value: str) -> str:
        if re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", value) is None:
            raise ValueError("source_head/revision must be full hashes")
        return value


def project(config: Config, phase: str) -> Config:
    """fallbackと投影内の制約を維持する。投影外の依存を黙って捨てない。"""
    if phase not in {"implement", "self-review"}:
        raise RoleInputError("unknown phase")
    config = validate_config(config, "fix")
    roles = ("implement",) if phase == "implement" else ("self-review", "fix-check")
    workflow = config.workflows["fix"]
    for name in roles:
        role = config.roles.get(name)
        assignment = workflow.assignments.get(name)
        if role is None or assignment is None:
            raise ConfigError("invalid_reference")
        if role.writes != (name == "implement") or role.result_shape != "json" or len(assignment.agents) != 1:
            raise ConfigError("invalid_config")
    constraints = {name: other for name, other in workflow.exclude_same_model_as.items() if name in roles}
    if any(other not in roles for other in constraints.values()):
        raise ConfigError("invalid_reference")
    selected = config.model_copy(deep=True)
    selected.workflows = {
        "fix": Workflow(
            assignments={name: workflow.assignments[name] for name in roles}, exclude_same_model_as=constraints
        )
    }
    if phase == "self-review":
        selected.roles["fix-check"].deadline_seconds = min(selected.roles["fix-check"].deadline_seconds, 1800)
    return validate_config(selected, "fix")


# pr-review の prepare を実行する役割。fix-check は review-verify の helper を使うので prepare 対応の検査の対象外
PREPARE_REVIEW_ROLES = frozenset({"inspect", "self-review"})


def _prepare_unsupported_agents(config: Config, workflow: str, role: str) -> list[str]:
    """役割の一次担当か fallback（self を除く）にいる、prepare 非対応 runtime の担当。fallback は self の後も見る。"""
    assignment = config.workflows[workflow].assignments[role]
    return [
        name
        for name in assignment.agents + assignment.fallback
        if name != "self" and config.agents[name].runtime not in review_entry.PREPARE_RUNTIMES
    ]


class _ReviewAgentError(RoleInputError):
    """loop の既存の表示と、run_roles の構造化診断を分けて持つ。"""

    def __init__(self, reason: str, *, location: str, message: str) -> None:
        super().__init__(reason)
        self.location = location
        self.message = message


def reject_review_agents(config: Config, workflow: str, roles: Sequence[str]) -> None:
    """helper を実行する役割を、完了できない担当に割り当てた設定を、起動・1 回枠の予約の前に拒否する。

    独立した 2 つの検査:
    - codex は writes=false の役割を read-only の sandbox で起動し、uv のキャッシュ・一時ディレクトリ・保存先のどこにも
      書けないので、pr-review・review-verify の helper を起動できない（#731、判定は review-verify の dispatch.py）。
      渡されたすべての役割が対象。fallback も起動されうるので見る。
    - inspect・self-review は pr-review の prepare を実行するので、helper の prepare 対応
      （review_run.py の PREPARE_RUNTIMES）外の runtime の担当を一次担当・fallback とも拒否する（#971）。
      fix-check はこの検査の対象外。loop の start も、inspect と self-review・fix-check の割り当てをこの関数で止める。
    """
    rejected = [role for role in roles if verifier.assigned_read_only_sandbox(config, workflow, role)]
    if rejected:
        locations: list[str] = []
        for role in rejected:
            assignment = config.workflows[workflow].assignments[role]
            agents = [
                name
                for name in assignment.agents + assignment.fallback
                if name != "self" and config.agents[name].runtime in verifier.READ_ONLY_SANDBOX_RUNTIMES
            ]
            locations.append(f"{role}: {', '.join(agents)}")
        raise _ReviewAgentError(
            f"{'/'.join(rejected)} cannot be assigned to a codex runtime agent (primary or fallback): codex runs "
            "writes=false roles in its read-only sandbox, where uv and the pr-review/review-verify helpers cannot "
            "write their cache, temporary or output files",
            location="; ".join(locations),
            message="the assigned codex runtime cannot run the review helpers in its read-only sandbox",
        )
    unsupported = {
        role: _prepare_unsupported_agents(config, workflow, role) for role in roles if role in PREPARE_REVIEW_ROLES
    }
    rejected = [role for role, agents in unsupported.items() if agents]
    if rejected:
        detail = "; ".join(f"{role}: {', '.join(unsupported[role])}" for role in rejected)
        raise _ReviewAgentError(
            f"{'/'.join(rejected)} cannot be assigned to an agent whose runtime is outside pr-review prepare "
            f"support (primary or fallback): {detail}. The review helper would stop after the run started or the "
            "one-time reservation was consumed",
            location=detail,
            message="the assigned runtime is outside pr-review prepare support",
        )


def _select_config(config: Config, phase: str) -> Config:
    selected = project(config, phase)
    if phase == "self-review":
        reject_review_agents(selected, "fix", ("self-review", "fix-check"))
    return selected


def _config_cause(template: Path, phase: str) -> Literal["assign", "config"]:
    try:
        _select_config(load_config(template, assignments=None, workflow="fix"), phase)
    except ConfigError, RoleInputError:
        return "config"
    return "assign"


def read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        raise RoleInputError("invalid JSON input") from None


def _read_input_json(path: Path, stage: Literal["request", "fix_context"]) -> Any:
    try:
        return read_json(path)
    except (OSError, ValueError) as error:
        cause: Cause = "request" if stage == "request" else "fix_input"
        raise RoleRefusal(
            stage,
            [{"check": type(error).__name__, "location": str(path), "message": failure_reason(error), "cause": cause}],
        ) from None


def _require_planning_path(path: Path) -> None:
    if not path.is_absolute() or path.is_symlink():
        raise RoleInputError("planning_file must be absolute and not a symlink")
    try:
        regular = stat.S_ISREG(path.lstat().st_mode)
    except FileNotFoundError, NotADirectoryError:
        regular = False
    if not regular:
        raise RoleInputError(
            "planning_file must be an existing file; create the provisional v2 planning before launching"
        )


def _planning_document(path: Path, content: bytes, data: RoleInput) -> dict[str, Any]:
    errors: list[RefusalError] = []
    raw = None
    try:
        raw = _json_object(json.loads(content))
        planning = findings.validate_document(raw)
    except findings.FindingsError, ValueError:
        planning = None
    if planning is None or planning.get("schema") != "review-findings/v2" or planning.get("kind") != "planning":
        errors.append(_review_error("planning.document", path, "planning", "Expected a complete v2 planning document"))
    if raw is not None:
        for key, expected in (("pr", data.pr.model_dump()), ("reviewed_head", data.source_head)):
            if raw.get(key) != expected:
                errors.append(
                    _review_error(f"planning.{key}", path, "planning", f"Planning {key} differs from the request")
                )
    if path.name != f"{data.source_head[:12]}.planning.json":
        errors.append(_review_error("planning.name", path, "planning", "Expected the planning name for source_head"))
    if path.parent.name != "verified":
        errors.append(_review_error("planning.parent", path, "planning", "Expected the verified directory"))
    if errors:
        raise RoleRefusal("planning", errors)
    assert planning is not None
    return planning


def _json_object(value: Any) -> dict[str, Any] | None:
    return cast(dict[str, Any], value) if isinstance(value, dict) else None


def _all_attempts_stopped(results: Any) -> bool:
    """前回の roles.json の試行がすべて停止確認済みか。形が読めない場合も確認済みとしない。"""
    if not isinstance(results, list):
        return False
    for raw_result in cast(list[Any], results):
        result = _json_object(raw_result)
        if result is None:
            return False
        attempts = result.get("attempts")
        if not isinstance(attempts, list):
            return False
        for raw_attempt in cast(list[Any], attempts):
            attempt = _json_object(raw_attempt)
            if attempt is None or attempt.get("stop_confirmed") is not True:
                return False
    return True


def _assignment_record(assignments: Mapping[str, Assignment]) -> dict[str, dict[str, list[str]]]:
    return {
        role: {"agents": list(assignments[role].agents), "fallback": list(assignments[role].fallback)}
        for role in ("self-review", "fix-check")
    }


def _link_evidence(
    path: Path,
    record: Mapping[str, Any],
    *,
    prefix: str,
    exists_error: RoleRefusal,
    on_link: Callable[[], None] | None = None,
) -> None:
    """JSON を一時ファイルに書いてから os.link で置く。置き先が既にあれば失敗する（途中状態を残さない）。"""
    temporary: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=path.parent, prefix=prefix, delete=False
        ) as stream:
            temporary = Path(stream.name)
            stream.write(json.dumps(record, ensure_ascii=False, indent=2) + "\n")
            stream.flush()
            os.fsync(stream.fileno())
        try:
            os.link(temporary, path)
        except FileExistsError:
            raise exists_error from None
        if on_link is not None:
            on_link()
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def _sidecar(planning: Path, suffix: str) -> Path:
    return planning.with_name(f"{planning.name}.{suffix}")


def _review_error(check: str, path: Path, cause: Cause, message: str) -> RefusalError:
    return {"check": check, "location": str(path), "message": message, "cause": cause}


_WAIT_FOR_HELPER = {
    "operation": "先行の helper が終わるのを待つ",
    "when": "実行中の helper が終わったとき",
    "effect": "同じコマンドを 1 回だけ実行し直す。helper が予約・lock を照合し直す。",
}
_CONFIRM_OWNER = {
    "operation": "保存した自分の記録から前の ROUND_DIR を照合する",
    "when": "自分が作ったと示せる ROUND_DIR が記録の owner_id と一致するときだけ",
    "effect": "その ROUND_DIR を --owner に付けて再実行する。拒否の出力や証跡の owner_id をそのまま使わない。",
}


@contextmanager
def _guard(planning: Path) -> Generator[None]:
    guard = _sidecar(planning, "review-guard")
    fd = os.open(guard, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise OSError("planning guard is not a regular file")
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RoleRefusal(
                "reservation",
                [_review_error("reservation.guard", guard, "lock_active", "The planning guard is held")],
                operations=[_WAIT_FOR_HELPER],
            ) from None
        yield
    finally:
        os.close(fd)


def _helper_stopped(process: object) -> Literal["stopped", "running", "unknown"]:
    try:
        recorded = liveness.ProcessStamp.model_validate(process)
        current = liveness.current_stamp()
        if current.boot_id != recorded.boot_id:
            return "stopped"
        if current.pid_namespace != recorded.pid_namespace:
            return "unknown"
        if current == recorded:
            return "running"
        # Use the runner's stat parser so PID reuse and zombies are treated consistently.
        starttime = liveness._live_starttime(Path(f"/proc/{recorded.pid}"))
        if starttime == recorded.starttime:
            return "running"
    except ValidationError, OSError:
        return "unknown"
    return "stopped"


def _request_identity(data: RoleInput) -> dict[str, Any]:
    return {"pr": data.pr.model_dump(), "source_head": data.source_head, "revision": data.revision}


def _matches_request(record: Mapping[str, Any], data: RoleInput) -> bool:
    return all(record.get(key) == value for key, value in _request_identity(data).items())


def _valid_owner(owner: object) -> bool:
    return isinstance(owner, str) and 0 < len(owner) <= 512 and owner.splitlines() == [owner]


def _record_owner(record: Mapping[str, Any]) -> str | None:
    owner = record.get("owner_id")
    return owner if isinstance(owner, str) and _valid_owner(owner) else None


def _owner_record(owner: str | None) -> dict[str, Any]:
    return {"owner_id": owner, "process": liveness.current_stamp().model_dump()}


@contextmanager
def _open_record(path: Path) -> Generator[tuple[IO[bytes], os.stat_result]]:
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        identity = os.fstat(stream.fileno())
        if not stat.S_ISREG(identity.st_mode):
            raise OSError("expected a regular record file")
        yield stream, identity


def _read_evidence(path: Path) -> dict[str, Any] | None:
    try:
        with _open_record(path) as (stream, _):
            evidence = _json_object(json.load(stream))
    except OSError, ValueError:
        return None
    return evidence if evidence is not None and evidence.get("schema") == RESERVATION_SCHEMA else None


def _evidence_output(record: Mapping[str, Any]) -> str | None:
    output = record.get("output_dir")
    if not isinstance(output, str) or "\x00" in output or not Path(output).is_absolute():
        return None
    return output


def _retry_recovery(output: str) -> dict[str, str]:
    return {
        "operation": f"--recover-from {shlex.quote(output)} を指定する",
        "when": "証跡の出力先を参照し、新しい出力先と独立した staging を用意できるとき",
        "effect": "1 回だけ実行し直す。未実施かは helper が判定する。",
    }


def _refuse_existing_reservation(
    path: Path, data: RoleInput, assignment_record: Mapping[str, Any], owner: str | None, reserved: bool
) -> None:
    reservation = _sidecar(path, "reservation")
    recovery = _sidecar(path, "recovery")
    if not os.path.lexists(reservation):
        if reserved:
            raise RoleRefusal(
                "reservation",
                [
                    _review_error(
                        "reservation.evidence", reservation, "reservation_unrecorded", "Reservation has no evidence"
                    )
                ],
            )
        if os.path.lexists(recovery):
            raise RoleRefusal(
                "reservation",
                [
                    _review_error(
                        "reservation.recovery", recovery, "recovery_limit", "A recovery record already exists"
                    )
                ],
            )
        return
    evidence = _read_evidence(reservation)
    recorded_owner = _record_owner(evidence) if evidence is not None else None
    if (
        evidence is None
        or recorded_owner is None
        or (owner is not None and owner != recorded_owner)
        or not _matches_request(evidence, data)
        or evidence.get("assignments") != assignment_record
    ):
        raise RoleRefusal(
            "reservation",
            [
                _review_error(
                    "reservation.evidence",
                    reservation,
                    "reservation_other",
                    "Reservation ownership or request does not match",
                )
            ],
        )
    if owner is None:
        error = _review_error(
            "reservation.owner", reservation, "reservation_own", "Reservation ownership is not confirmed"
        )
        error["actual"] = recorded_owner
        raise RoleRefusal("reservation", [error], operations=[_CONFIRM_OWNER])
    if os.path.lexists(recovery):
        raise RoleRefusal(
            "reservation",
            [_review_error("reservation.recovery", recovery, "recovery_limit", "A recovery record already exists")],
        )
    stopped = _helper_stopped(evidence.get("process"))
    output = _evidence_output(evidence)
    operations = [_WAIT_FOR_HELPER] if stopped == "running" else []
    if reserved and stopped == "stopped" and output is not None:
        operations = [_retry_recovery(output)]
    error = _review_error(
        "reservation.evidence", reservation, "reservation_own", "An owned reservation already exists"
    )
    error["actual"] = stopped
    raise RoleRefusal("reservation", [error], operations=operations)


def _unknown_lock(lock: Path) -> RoleRefusal:
    return RoleRefusal(
        "reservation",
        [_review_error("reservation.lock", lock, "lock_unknown", "The review lock or its helper cannot be verified")],
    )


@contextmanager
def _stopped_owned_lock(lock: Path, data: RoleInput, owner: str | None) -> Generator[os.stat_result]:
    # Keep the fd open until the caller has finished checking or moving this inode.
    with _open_lock(lock) as (record, identity):
        stopped = _helper_stopped(record.get("process"))
        if stopped == "unknown":
            raise _unknown_lock(lock)
        if stopped == "running":
            raise RoleRefusal(
                "reservation",
                [_review_error("reservation.lock", lock, "lock_active", "The review lock's helper is still running")],
                operations=[_WAIT_FOR_HELPER],
            )
        recorded_owner = _record_owner(record)
        if (
            recorded_owner is None
            or (owner is not None and owner != recorded_owner)
            or not _matches_request(record, data)
        ):
            raise RoleRefusal(
                "reservation",
                [
                    _review_error(
                        "reservation.lock",
                        lock,
                        "lock_stale_other",
                        "The review lock's ownership or request does not match",
                    )
                ],
            )
        if owner is None:
            error = _review_error(
                "reservation.owner", lock, "lock_stale_own", "Review lock ownership is not confirmed"
            )
            error["actual"] = recorded_owner
            raise RoleRefusal("reservation", [error], operations=[_CONFIRM_OWNER])
        yield identity


@contextmanager
def _open_lock(lock: Path) -> Generator[tuple[dict[str, Any], os.stat_result]]:
    # Translate only errors from opening and reading the record, not errors thrown by the caller.
    with ExitStack() as stack:
        try:
            stream, identity = stack.enter_context(_open_record(lock))
            record = _json_object(json.load(stream))
        except OSError, ValueError:
            raise _unknown_lock(lock) from None
        if record is None or record.get("schema") != LOCK_SCHEMA:
            raise _unknown_lock(lock)
        yield record, identity


def _same_inode(path: Path, identity: os.stat_result) -> bool:
    try:
        current = path.lstat()
    except FileNotFoundError:
        return False
    return (current.st_dev, current.st_ino) == (identity.st_dev, identity.st_ino)


def _retire_lock(lock: Path, identity: os.stat_result) -> Path:
    while True:
        stale = lock.with_name(f"{lock.name}.stale-{int(time.time())}-{secrets.token_hex(4)}")
        if not os.path.lexists(stale):
            break
    if not _same_inode(lock, identity):
        raise _unknown_lock(lock)
    os.rename(lock, stale)
    return stale


@contextmanager
def _review_lock(
    path: Path,
    data: RoleInput,
    output_dir: Path,
    *,
    assignment_record: Mapping[str, Any],
    reserved: bool,
    owner: str | None,
    release_stale_lock: bool,
    progress: Progress,
) -> Generator[dict[str, Any]]:
    lock = _sidecar(path, "review-lock")
    while True:
        try:
            fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError:
            with _stopped_owned_lock(lock, data, owner) as identity:
                _refuse_existing_reservation(path, data, assignment_record, owner, reserved)
                if not release_stale_lock:
                    raise RoleRefusal(
                        "reservation",
                        [
                            _review_error(
                                "reservation.lock",
                                lock,
                                "lock_stale_own",
                                "The owned review lock's helper has stopped",
                            )
                        ],
                        operations=[
                            {
                                "operation": "--release-stale-lock を付ける",
                                "when": "同じ依頼と所有 ID で未予約のとき",
                                "effect": "helper が照合し直し、lock を削除せず退避してから予約する。",
                            }
                        ],
                    ) from None
                progress.stale_lock = _retire_lock(lock, identity)
        else:
            break
    with os.fdopen(fd, "w", encoding="utf-8") as stream:
        identity = os.fstat(stream.fileno())
        try:
            owner_record = _owner_record(owner)
            json.dump(
                {
                    "schema": LOCK_SCHEMA,
                    **owner_record,
                    **_request_identity(data),
                    "output_dir": str(output_dir.absolute()),
                    "created_at": datetime.now(UTC).isoformat(),
                },
                stream,
                ensure_ascii=False,
            )
            stream.flush()
            os.fsync(stream.fileno())
            yield owner_record
        finally:
            if _same_inode(lock, identity):
                lock.unlink()


def _consume_reservation(path: Path, planning: dict[str, Any], progress: Progress) -> bytes:
    planning["activities"].append(
        {"stage": "pre_push_review", "actor": planning["planner"], "seconds": None, "waiting_seconds": None}
    )
    findings.validate_document(planning)
    written = (json.dumps(planning, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    temporary: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb", dir=path.parent, prefix=".review-reserve-", delete=False
        ) as stream:
            temporary = Path(stream.name)
            stream.write(written)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        progress.reservation = "consumed"
        temporary = None
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    return written


def reserve_review(
    path: Path,
    data: RoleInput,
    output_dir: Path,
    *,
    assignments: Mapping[str, Assignment],
    owner: str | None = None,
    release_stale_lock: bool = False,
    progress: Progress | None = None,
) -> None:
    """planning を置き換えてから証跡を置く。途中で失敗したら「予約あり・証跡なし」で止まる。"""
    if progress is None:
        progress = Progress()
    progress.stage = "planning"
    _require_planning_path(path)
    with _guard(path):
        _require_planning_path(path)
        before = path.read_bytes()
        planning = _planning_document(path, before, data)
        progress.stage = "reservation"
        assignment_record = _assignment_record(assignments)
        reserved = any(activity["stage"] == "pre_push_review" for activity in planning["activities"])
        reservation = _sidecar(path, "reservation")
        with _review_lock(
            path,
            data,
            output_dir,
            assignment_record=assignment_record,
            reserved=reserved,
            owner=owner,
            release_stale_lock=release_stale_lock,
            progress=progress,
        ) as owner_record:
            _refuse_existing_reservation(path, data, assignment_record, owner, reserved)
            written = _consume_reservation(path, planning, progress)
            _link_evidence(
                reservation,
                {
                    "schema": RESERVATION_SCHEMA,
                    **owner_record,
                    **_request_identity(data),
                    "output_dir": str(output_dir.absolute()),
                    "planning_sha256_before": hashlib.sha256(before).hexdigest(),
                    "planning_sha256_after": hashlib.sha256(written).hexdigest(),
                    "assignments": assignment_record,
                    "reserved_at": datetime.now(UTC).isoformat(),
                },
                prefix=".review-reservation-",
                exists_error=RoleRefusal(
                    "reservation",
                    [
                        _review_error(
                            "reservation.evidence",
                            reservation,
                            "reservation_other",
                            "Reservation evidence already exists",
                        )
                    ],
                ),
            )


def _has_blocking_audit(raw: object) -> bool:
    """前回の batch の checkout_audit に受け取りを止める所見があるか。読めない記録は止める側にする。"""
    if not isinstance(raw, list):
        return True
    try:
        return any(blocks_acceptance(CheckoutAudit.model_validate(item)) for item in cast(list[object], raw))
    except ValidationError:
        return True


def _recovery_refusal(
    check: str, path: Path, cause: Cause, message: str, *, operations: Sequence[dict[str, str]] = ()
) -> RoleRefusal:
    return RoleRefusal("recovery", [_review_error(f"recovery.{check}", path, cause, message)], operations=operations)


def _recovery_evidence(
    path: Path,
    recovery: Path,
    data: RoleInput,
    assignments: Mapping[str, Assignment],
    owner: str | None,
    recover_from: Path,
    planning_bytes: bytes,
) -> dict[str, Any]:
    evidence = _read_evidence(path)
    if evidence is None:
        raise _recovery_refusal(
            "evidence", path, "recovery_unavailable", "Reservation evidence is absent or unreadable"
        )
    recorded_owner = _record_owner(evidence)
    if recorded_owner is None or (owner is not None and owner != recorded_owner):
        raise _recovery_refusal("owner", path, "reservation_other", "Reservation ownership does not match")
    if owner is None:
        error = _review_error("recovery.owner", path, "recovery_input", "Reservation ownership is not confirmed")
        error["actual"] = recorded_owner
        raise RoleRefusal("recovery", [error], operations=[_CONFIRM_OWNER])
    if os.path.lexists(recovery):
        raise _recovery_refusal("record", recovery, "recovery_limit", "A recovery record already exists")
    stopped = _helper_stopped(evidence.get("process"))
    if stopped != "stopped":
        raise _recovery_refusal(
            "process",
            path,
            "recovery_unavailable",
            "The reservation helper's stop is not confirmed",
            operations=[_WAIT_FOR_HELPER] if stopped == "running" else [],
        )
    if not _matches_request(evidence, data) or evidence.get("assignments") != _assignment_record(assignments):
        raise _recovery_refusal(
            "request",
            path,
            "recovery_input",
            "The reservation request or assignments differ",
            operations=[
                {
                    "operation": "依頼と --assign を証跡の値に戻す",
                    "when": "予約時の値を確認でき、予約後に意図して変更した値ではないときだけ",
                    "effect": "予約時の値で同じコマンドを実行し直す。意図して変えた値なら戻さない。",
                }
            ],
        )
    if hashlib.sha256(planning_bytes).hexdigest() != evidence.get("planning_sha256_after"):
        raise _recovery_refusal("planning", path, "recovery_unavailable", "Planning changed after the reservation")
    previous_output = _evidence_output(evidence)
    if previous_output is None:
        raise _recovery_refusal("output_dir", path, "recovery_unavailable", "The recorded output directory is invalid")
    if previous_output != str(recover_from.absolute()):
        raise _recovery_refusal(
            "output_dir",
            path,
            "recovery_input",
            "The previous output directory differs from the reservation",
            operations=[_retry_recovery(previous_output)],
        )
    return evidence


def _output_ancestor(path: Path) -> tuple[Path, int | None]:
    """Return the nearest existing ancestor and its followed mode (None for a broken link)."""
    for parent in path.absolute().parents:
        try:
            mode = parent.lstat().st_mode
        except FileNotFoundError, NotADirectoryError:
            continue
        if stat.S_ISLNK(mode):
            try:
                mode = parent.stat().st_mode
            except FileNotFoundError, NotADirectoryError:
                return parent, None
        return parent, mode
    raise FileNotFoundError("cannot find an existing output ancestor")


def _previous_attempt_entries(previous: Path) -> list[Path]:
    try:
        entries = list(previous.iterdir())
    except FileNotFoundError:
        if not os.path.lexists(previous):
            return []
        raise
    except NotADirectoryError:
        # 古い予約の出力先がファイルの下なら、出力先自体を作れなかった。
        _, mode = _output_ancestor(previous)
        if mode is not None and stat.S_ISREG(mode):
            return []
        raise
    # Path.glob() suppresses scan errors; recovery must not treat unreadable entries as an empty run.
    attempts: list[Path] = []
    for entry in entries:
        if stat.S_ISDIR(entry.stat().st_mode):
            attempts.extend(child for child in entry.iterdir() if child.name.startswith("attempt-"))
    return sorted(attempts)


def _preparation_failures_only(batch: dict[str, Any] | None) -> bool:
    """全試行が停止確認済みで、CLI を起動する前の準備でだけ付く診断を持つか（状態は問わない）。"""
    results = batch.get("results") if batch is not None else None
    if not isinstance(results, list) or not _all_attempts_stopped(results):
        return False
    attempts = [attempt for result in cast(list[dict[str, Any]], results) for attempt in result["attempts"]]
    return bool(attempts) and all(attempt.get("preparation_diagnostic") is not None for attempt in attempts)


# runner の準備（試行のディレクトリの作成と prepare_worktree）だけが作るエントリ。
# CLI を起動する直前に request.json、起動後に stdout.log・stderr.log を書くので、それ以外は起動の形跡とみなす。
_PREPARATION_FILES = re.compile(r"worktree|worktree\.(?:stdout|stderr)(?:\.try-[1-9][0-9]*)?\.log")


def _launch_evidence(attempts: Sequence[Path], batch: Mapping[str, Any]) -> str | None:
    """ディスクの試行のディレクトリに起動の形跡が無いかを、記録と独立に確かめる。

    ディスクの試行は記録の work_dir の親の部分集合でなければならない（記録にあってディスクに無いのは、
    試行のディレクトリの作成に失敗した試行）。形跡があれば "launch_evidence"、確かめられなければ
    "launch_unverified"、無いと確かめられたら None。
    """
    recorded: set[str] = set()
    for result in cast(list[dict[str, Any]], batch["results"]):
        for attempt in cast(list[dict[str, Any]], result["attempts"]):
            work_dir = attempt.get("work_dir")
            if not isinstance(work_dir, str) or not Path(work_dir).is_absolute():
                return "launch_unverified"
            recorded.add(os.path.abspath(Path(work_dir).parent))
    for path in attempts:
        if os.path.abspath(path) not in recorded:
            return "launch_unverified"
        try:
            if not stat.S_ISDIR(path.lstat().st_mode):
                return "launch_unverified"
            names = [entry.name for entry in path.iterdir()]
        except OSError:
            return "launch_unverified"
        if any(_PREPARATION_FILES.fullmatch(name) is None for name in names):
            return "launch_evidence"
    return None


def _previous_run(previous: Path, attempts: Sequence[Path], data: RoleInput) -> tuple[bytes | None, list[str] | None]:
    roles_path = previous / "roles.json"
    roles_bytes = None
    roles = None
    has_roles = os.path.lexists(roles_path)
    if has_roles:
        try:
            with _open_record(roles_path) as (stream, _):
                roles_bytes = stream.read()
            roles = _json_object(json.loads(roles_bytes))
        except OSError, ValueError:
            pass  # Diagnose below; an unreadable record never overrides the attempt limit.
    batch = _json_object(roles.get("batch")) if roles is not None else None
    if attempts:
        prepared_only = batch is not None and _preparation_failures_only(batch)
        evidence = _launch_evidence(attempts, batch) if prepared_only else None
        if not prepared_only or evidence is not None:
            error = _review_error(
                "recovery.attempts", previous, "recovery_limit", "The previous run has attempt entries"
            )
            if prepared_only and evidence is not None:
                error["expected"] = "preparation_failed_only"
                error["actual"] = evidence
            raise RoleRefusal(
                "recovery", [error], preserved=[{"kind": "attempt", "path": str(path)} for path in attempts]
            )
    if roles is None:
        if has_roles:
            raise _recovery_refusal(
                "roles", roles_path, "recovery_unavailable", "The previous roles.json cannot be read"
            )
        return None, None
    request = _json_object(roles.get("request"))
    if (
        request is None
        or batch is None
        or not _matches_request(request, data)
        or roles.get("review_changes") != []
        or batch.get("outside_changes") != []
        or _has_blocking_audit(batch.get("checkout_audit"))
    ):
        raise _recovery_refusal(
            "roles",
            roles_path,
            "recovery_unavailable",
            "The previous roles.json does not describe an unperformed review",
        )
    if not _all_attempts_stopped(batch.get("results")):
        raise _recovery_refusal(
            "roles", roles_path, "recovery_unavailable", "The previous run has an attempt whose stop is not confirmed"
        )
    self_prompts = _json_object(roles.get("self_prompts"))
    return roles_bytes, list(self_prompts) if self_prompts is not None else None


def _check_recovery_lock(lock: Path, data: RoleInput, owner: str | None) -> None:
    if not os.path.lexists(lock):
        return
    # Recovery checks the same ownership and liveness as reservation, but never moves the lock.
    try:
        with _stopped_owned_lock(lock, data, owner) as identity:
            if not _same_inode(lock, identity):
                raise _unknown_lock(lock)
    except RoleRefusal as error:
        causes: dict[Cause, Cause] = {"lock_stale_own": "recovery_input", "lock_stale_other": "reservation_other"}
        errors: list[RefusalError] = [
            {
                **item,
                "check": "recovery." + item["check"].removeprefix("reservation."),
                "cause": causes.get(item["cause"], "recovery_unavailable"),
            }
            for item in error.errors
        ]
        raise RoleRefusal("recovery", errors, operations=error.operations, preserved=error.preserved) from None


def _recover_review(
    planning_file: Path,
    data: RoleInput,
    output_dir: Path,
    recover_from: Path,
    assignments: Mapping[str, Assignment],
    *,
    owner: str | None = None,
    progress: Progress | None = None,
) -> Path:
    """所有・停止・未実施を照合してから、planning を変えずに 1 回だけ復旧の記録を置く。"""
    tracked = progress if progress is not None else Progress()
    tracked.stage = "planning"
    _require_planning_path(planning_file)
    with _guard(planning_file):
        _require_planning_path(planning_file)
        content = planning_file.read_bytes()
        planning = _planning_document(planning_file, content, data)
        tracked.stage = "recovery"
        if output_dir.resolve() == recover_from.resolve():
            raise _recovery_output_conflict(output_dir)
        reserved = sum(activity["stage"] == "pre_push_review" for activity in planning["activities"])
        _check_recovery_lock(_sidecar(planning_file, "review-lock"), data, owner)
        if reserved > 1:
            raise _recovery_refusal(
                "planning", planning_file, "recovery_unavailable", "Planning has more than one reservation"
            )
        recovery = _sidecar(planning_file, "recovery")
        evidence = None
        if reserved:
            evidence = _recovery_evidence(
                _sidecar(planning_file, "reservation"), recovery, data, assignments, owner, recover_from, content
            )
        try:
            attempts = _previous_attempt_entries(recover_from)
        except OSError:
            raise _recovery_refusal(
                "attempts",
                recover_from,
                "recovery_unavailable" if reserved else "planning",
                "The previous output cannot be checked",
            ) from None
        if evidence is None:
            if attempts or os.path.lexists(recover_from / "roles.json"):
                raise _recovery_refusal(
                    "planning", planning_file, "planning", "Planning has no reservation but previous output exists"
                )
            raise _recovery_refusal(
                "planning",
                planning_file,
                "recovery_input",
                "Planning has no reservation and there is no previous run record",
                operations=[
                    {
                        "operation": "--recover-from を外す",
                        "when": "所定の planning に予約が無く、前回の run の記録が無いとき",
                        "effect": "通常どおり実行する。helper が予約を照合し直す。",
                    }
                ],
            )
        roles_bytes, pending_self = _previous_run(recover_from, attempts, data)

        def record_linked() -> None:
            tracked.reservation = "recovery_recorded"

        _link_evidence(
            recovery,
            {
                "schema": RECOVERY_SCHEMA,
                **_owner_record(owner),
                **_request_identity(data),
                "reservation": evidence,
                "previous": {
                    "output_dir": str(recover_from.absolute()),
                    "roles_sha256": hashlib.sha256(roles_bytes).hexdigest() if roles_bytes is not None else None,
                    "pending_self": pending_self,
                },
                "reason": "not_launched",
                "output_dir": str(output_dir.absolute()),
                "recorded_at": datetime.now(UTC).isoformat(),
            },
            prefix=".review-recovery-",
            exists_error=_recovery_refusal("record", recovery, "recovery_limit", "A recovery record already exists"),
            on_link=record_linked,
        )
    return recovery


def write_exceptions(config: Config, data: RoleInput) -> tuple[str, ...]:
    """外部の担当に割り当てた self-review・fix-check の書き込み。runner の作業範囲の指示への例外として渡す。

    self は起動しないので求めない（既定の流れを変えない）。runner は workflow のすべての役割に同じ一覧を付けるので、
    各行の末尾にその役割を書く。self-review は未 push の commit を ``--source-root`` で pr-review に渡すので、
    helper の Git の書き込み先は RoleInput.repository の共有ディレクトリになる。保存先はブランチ名を知らないので
    ``#<PR>-*`` のパターンにする。
    """
    lines: list[str] = []
    if verifier.assigned_externally(config, "self-review"):
        try:
            parent = review_target.default_parent_root()
            reviews = review_target.repository_reviews_root(parent, data.pr.repository)
            helper = review_entry.helper_write_exceptions(
                tool_root=ROOT,
                parent=parent,
                parent_git=git_common_dir(parent),
                review_dir=f"{reviews}/#{data.pr.number}-*",
                number=data.pr.number,
                source_git=git_common_dir(Path(data.repository)),
            )
        except review_target.TargetError, WorkspaceError:
            raise RoleInputError(
                "self-review write exceptions need the parent main worktree and its Git data"
            ) from None
        lines += [f"{line} (self-review role only)" for line in helper]
    if verifier.assigned_externally(config, "fix-check"):
        lines += [
            f"{line} (fix-check role only)" for line in verifier.fix_check_write_exceptions(Path(data.repository))
        ]
        lines.append(
            "fix-check-result.json in the parent directory of your work worktree "
            "(<output_dir>/<request id>/attempt-<n>/fix-check-result.json): write it once with the JSON the role "
            "prompt describes; never write any other file there (fix-check role only)"
        )
    return tuple(lines)


def fix_context(request: Mapping[str, Any] | Path, data: RoleInput, config: Config) -> dict[str, Any]:
    try:
        fixed = verifier.FixInput.model_validate(
            _read_input_json(request, "fix_context") if isinstance(request, Path) else request
        )
    except ValidationError as error:
        raise _schema_refusal(error, "fix_context") from None
    errors: list[RefusalError] = []
    try:
        expected_repo = Path(data.repository).resolve()
        actual_repo = Path(fixed.repository).resolve()
    except OSError, ValueError:
        errors.append(
            {
                "check": "fix_input.match",
                "location": "fix_input.repository",
                "message": "fix_input repository cannot be resolved for comparison",
                "cause": "fix_input",
            }
        )
        # 比較できなかった repository は別に報告し、残りの欄を照合する。
        expected_repo = actual_repo = None
    for field, expected, actual in (
        ("repository", expected_repo, actual_repo),
        ("from", data.source_head, fixed.from_),
        ("to", data.revision, fixed.to),
    ):
        if actual != expected:
            errors.append(
                {
                    "check": "fix_input.match",
                    "location": f"fix_input.{field}",
                    "message": "fix_input field does not match the request",
                    "cause": "fix_input",
                    "expected": str(expected),
                    "actual": str(actual),
                }
            )
    verified: dict[str, Any] | None = None
    verified_error: str | None = None
    try:
        verified = findings.validate_document(read_json(Path(fixed.verified_file)))
    except OSError, ValueError, findings.FindingsError:
        verified_error = "verified_file must be a readable, valid review-findings document"
    else:
        assert verified is not None
        if verified["kind"] != "verified":
            verified_error = "verified_file must contain a verified document"
        elif verified["pr"] != data.pr.model_dump() or verified["reviewed_head"] != data.source_head:
            verified_error = "verified_file PR/source_head mismatch"
    if verified_error is not None:
        errors.append(
            {
                "check": "fix_input.verified_file",
                "location": fixed.verified_file,
                "message": verified_error,
                "cause": "fix_input",
            }
        )
    review_dir = Path(fixed.review_dir)
    try:
        mode = review_dir.lstat().st_mode
        non_directory = not (stat.S_ISDIR(mode) or stat.S_ISLNK(mode))
    except FileNotFoundError:
        non_directory = False
    except NotADirectoryError:
        non_directory = True
    if non_directory:
        errors.append(
            {
                "check": "fix_input.review_dir",
                "location": "fix_input.review_dir",
                "message": "review_dir must be a directory",
                "cause": "fix_input",
            }
        )
    else:
        try:
            verifier.check_review_directories(review_dir)
        except ValueError:
            errors.append(
                {
                    "check": "fix_input.review_dir",
                    "location": str(review_dir),
                    "message": "review_dir and verified must not be symlinks",
                    "cause": "fix_input",
                }
            )
        else:
            verified_dir = review_dir / "verified"
            try:
                mode = verified_dir.lstat().st_mode
            except FileNotFoundError:
                pass  # 未作成なら公開時に作る。
            else:
                if not (stat.S_ISDIR(mode) or stat.S_ISLNK(mode)):
                    errors.append(
                        {
                            "check": "fix_input.review_dir",
                            "location": str(verified_dir),
                            "message": "verified must be a directory",
                            "cause": "fix_input",
                        }
                    )
    if errors:
        raise RoleRefusal("fix_context", errors)
    assert verified is not None
    skill_bytes = verifier.SKILL.read_bytes()
    return {
        "request": fixed.model_dump(by_alias=True),
        "verified": verified,
        "skill": {"path": ".agents/skills/review-verify/SKILL.md", "sha256": hashlib.sha256(skill_bytes).hexdigest()},
        "time_limits": verifier.time_limits(datetime.now(UTC), int(config.roles["fix-check"].deadline_seconds)),
        "tool_root": str(ROOT),
        "skill_dir": str(verifier.SKILL.parent),
        "review_snapshot": verifier.snapshot_review(review_dir),
        "skill_body": skill_bytes.decode("utf-8"),
    }


_ROLE_SHAPES: dict[str, Callable[[Mapping[str, Any]], bool]] = {
    "self-review": lambda payload: (
        payload["status"] in ("success", "failed") if "status" in payload else isinstance(payload.get("cleanup"), str)
    ),
    "fix-check": lambda payload: isinstance(payload.get("verified"), dict),
}
_COLLECTED_ROLE: ContextVar[str | None] = ContextVar("collected_role", default=None)


class _RoleAwareAdapter:
    def __init__(self, inner: Adapter, secrets: set[str] | None = None) -> None:
        self._inner = inner
        self._secrets = secrets
        self.capabilities = inner.capabilities

    def prepare(self, context: AdapterContext) -> LaunchSpec:
        spec = self._inner.prepare(context)
        # 起動した process の環境に加えて、各試行の LaunchSpec.env の秘密の実値も起動側のメモリにだけ集める。
        if self._secrets is not None:
            self._secrets.update(secret_values(dict(spec.env)))
        return spec

    def collect(self, context: AdapterContext, stdout_path: Path, stderr_path: Path) -> AdapterOutcome:
        # runner は collect の直後、同じ coroutine で payload_check を呼ぶ。
        _COLLECTED_ROLE.set(context.request.role)
        return self._inner.collect(context, stdout_path, stderr_path)


def _role_payload_check(payload: Payload) -> bool:
    role = _COLLECTED_ROLE.get()
    check = _ROLE_SHAPES.get(role) if role is not None else None
    return check is not None and isinstance(payload, dict) and check(payload)


def _self_review_directory(payload: Payload, data: RoleInput, planning: Path) -> tuple[Path | None, list[Path]]:
    root = review_target.repository_reviews_root(review_target.default_parent_root(), data.pr.repository)
    directories = cast(list[Path], review_target.numbered_directories(root, data.pr.number))
    if isinstance(payload, dict):
        try:
            return cast(
                Path, review_identity.self_review_dir(payload, reviews_root=root, pr_number=data.pr.number)
            ), directories
        except ValueError, OSError, RuntimeError:
            pass
    fallback = planning.parent.parent.resolve()
    return next((path for path in directories if path.resolve() == fallback), None), directories


def _recovery_target(
    result: Result,
    runtime: Runtime,
    outside_changes: Sequence[str],
    *,
    data: RoleInput,
    review_dir: Path,
    run_id: str,
) -> Attempt | None:
    """回収対象は、停止済みで報告だけを失った最後の試行に限る。

    invalid_result（最終応答を受け取ったが形が合わない）は、応答に成功を仮定しないため、元の依頼の
    実行記録が成果 2 件を裏付けたときだけ候補にする（ループの _rerun_feedback と同じ照合）。
    """
    attempt = result.attempts[-1] if result.attempts else None
    recoverable = {"response_failed", "invalid_result", "missing_result"}
    if (
        attempt is None
        or review_identity.requires_runner_identity(runtime)
        or outside_changes
        or result.state not in recoverable
        or attempt.state not in recoverable
        or attempt.exit_code != 0
        or not all(item.stop_confirmed for item in result.attempts)
        or attempt.request_path is None
        or (isinstance(attempt.payload, dict) and "status" in attempt.payload)
    ):
        return None
    try:
        request_bytes = attempt.request_path.read_bytes()
        Request.model_validate_json(request_bytes)
    except OSError, ValueError:
        return None
    if "invalid_result" in {result.state, attempt.state}:
        evidence = review_identity.attempt_run_evidence(
            attempt.request_path,
            request_sha256=hashlib.sha256(request_bytes).hexdigest(),
            binding={
                "run_id": run_id,
                "request_id": result.request_id,
                "agent_id": attempt.agent_id,
                "role": "self-review",
            },
            review_dir=review_dir,
            repository=data.pr.repository,
            pr_number=data.pr.number,
            pr_head=data.source_head,
            reviewed_head=data.revision,
        )
        if len(evidence) != 2:
            return None
    return attempt


def _unvalidated_artifacts(
    result: Result, directories: Sequence[Path], verified: tuple[Attempt, frozenset[Path]] | None
) -> set[Path]:
    """この PR の候補ディレクトリ全件に、停止済み失敗試行の未照合の成果の検査を適用する。"""
    leftover: set[Path] = set()
    for directory in directories:
        leftover.update(review_identity.stopped_failed_artifacts(result, review_dir=directory, verified=verified))
    return leftover


def _receive_self_review(
    result: Result,
    runtime: Runtime,
    data: RoleInput,
    planning_file: Path,
    outside_changes: Sequence[str],
    sensitive_paths: set[Path],
    *,
    run_id: str,
) -> dict[str, Any]:
    entry: dict[str, Any] = {
        "request_id": result.request_id,
        "actual_agent": result.actual_agent,
        "verdict": "rejected",
        "payload": None,
        "supplemented": None,
        "recovered": None,
        "review_file": None,
        "review_sha256": None,
        "findings_file": None,
        "findings_sha256": None,
        "reemitted": None,
        "problems": [],
        "preserved": [],
        "supplementable": [],
        "warnings": [],
    }
    problems: list[dict[str, Any]] = []
    preserved: set[Path] = set()
    supplementable: list[dict[str, Any]] = []

    def problem(stage: str, field: str, message: str) -> None:
        problems.append({"stage": stage, "field": field, "message": message, "pinned": False})

    last_payload = result.attempts[-1].payload if result.attempts else None
    target: Attempt | None = None
    supplement: Any = None
    assumed = {"cleanup": "success", "reason": None}
    recovered = False
    try:
        review_dir, directories = _self_review_directory(last_payload, data, planning_file)
        if review_dir is None:
            problem("artifacts", "review_file", "この PR の self-review の保存先を確定できない")
        else:
            target = review_identity.supplement_target(result)
            if target is None:
                target = _recovery_target(
                    result, runtime, outside_changes, data=data, review_dir=review_dir, run_id=run_id
                )
                recovered = target is not None
            if target is None:
                problem("runner", "state", f"self-review を照合できる試行が無い（runner: {result.state}）")
            else:
                try:
                    supplement = review_identity.supplement_payload(
                        target.model_copy(update={"payload": assumed}) if recovered else target,
                        actual_agent=result.actual_agent,
                        review_dir=review_dir,
                        repository=data.pr.repository,
                        pr_number=data.pr.number,
                        pr_head=data.source_head,
                        reviewed_head=data.revision,
                        tool_commit=None,
                    )
                except review_identity.PayloadRejected as error:
                    problems.extend(item.as_dict() for item in error.problems)
                    supplementable.extend(item.as_dict() for item in error.supplementable)
                    preserved.update(error.preserved)
                else:
                    supplementable.extend(item.as_dict() for item in supplement.fields)
                    preserved.update((supplement.review, supplement.candidates))
                    if recovered and (
                        supplement.run_record is None or not any(item.field == "status" for item in supplement.fields)
                    ):
                        problem("artifacts", "run_record", "実行記録から self-review の status を回収できない")
        if sensitive_paths:
            problem("runner", "sensitive_paths", "機密情報が残っている可能性のある試行がある")
            preserved.update(sensitive_paths)

        # 回収時も、payload を差し替えた写しではなく attempts 内の試行を渡す。
        verified = (
            (target, frozenset({supplement.review.resolve(), supplement.candidates.resolve()}))
            if target is not None and supplement is not None and not problems
            else None
        )
        leftover = _unvalidated_artifacts(result, directories, verified)
        if leftover:
            names = ", ".join(path.name for path in sorted(leftover))
            problem("artifacts", "preserved", f"停止確認済みの試行が未照合の成果を残している: {names}")
            preserved.update(leftover)

        if not problems and target is not None and supplement is not None and review_dir is not None:
            review_identity.validate_accepted(
                result,
                supplement,
                runtime=runtime,
                repository=data.pr.repository,
                pr_number=data.pr.number,
                pr_head=data.source_head,
                reviewed_head=data.revision,
                review_dir=review_dir,
            )
            warnings: list[str] = []
            if supplement.payload.get("cleanup") != "success":
                warnings.append("pr-review の後片付けが success ではない。残ったパスを確かめる")
            if recovered:
                warnings.append("runner が受け取れなかった self-review の報告を実行記録から回収した")
            record = supplement.record()
            entry.update(
                verdict="accepted",
                payload=supplement.payload,
                supplemented=record,
                recovered={"runner_state": result.state, "assumed": assumed, "run_record": str(supplement.run_record)}
                if recovered
                else None,
                review_file=str(supplement.review),
                review_sha256=record["review_sha256"]
                if record
                else hashlib.sha256(supplement.review.read_bytes()).hexdigest(),
                findings_file=str(supplement.candidates),
                findings_sha256=record["findings_sha256"]
                if record
                else hashlib.sha256(supplement.candidates.read_bytes()).hexdigest(),
                warnings=warnings,
            )
            return entry
    except (OSError, ValueError, RuntimeError, review_target.TargetError, WorkspaceError) as error:
        problem("artifacts", "self-review", str(error))
        # 保存先の決定など、漏えいの検査より先に例外が出た場合もパスを残す。
        preserved.update(sensitive_paths)

    entry.update(problems=problems, preserved=[str(path) for path in sorted(preserved)], supplementable=supplementable)
    return entry


def _validate_self_review(
    batch: BatchResult, selected: Config, data: RoleInput, planning_file: Path
) -> tuple[BatchResult, list[dict[str, Any]], list[dict[str, Any]]]:
    """外部 self-review を照合し、拒否した結果は runner が成功とした場合だけ状態を変更する。"""
    errors: list[dict[str, Any]] = []
    self_review: list[dict[str, Any]] = []
    results: list[Result] = []
    sensitive_paths = {path for item in batch.results for attempt in item.attempts for path in attempt.sensitive_paths}
    for result in batch.results:
        if result.role == "self-review" and result.state != "self":
            entry = _receive_self_review(
                result,
                selected.agents[result.actual_agent].runtime,
                data,
                planning_file,
                batch.outside_changes,
                sensitive_paths,
                run_id=batch.run_id,
            )
            self_review.append(entry)
            if entry["verdict"] == "rejected":
                errors.append(
                    {
                        "request_id": result.request_id,
                        "actual_agent": result.actual_agent,
                        "reason": entry["problems"][0]["message"],
                    }
                )
                if result.state == "success":
                    result = result.model_copy(update={"state": "invalid_result"})
        results.append(result)
    if not errors:
        return batch, errors, self_review
    successful = sum(item.state in {"success", "self"} for item in results)
    state = "success" if successful == len(results) else "partial_success" if successful else "failed"
    return batch.model_copy(update={"results": results, "state": state}), errors, self_review


def _accepted_self_review_ids(self_review: Sequence[Mapping[str, Any]]) -> set[str]:
    return {str(entry["request_id"]) for entry in self_review if entry["verdict"] == "accepted"}


def _is_accepted_self_review(result: Result, accepted: set[str]) -> bool:
    return result.role == "self-review" and result.request_id in accepted


def _is_saved_fix_check(result: Result, saved_fix_check: str | None) -> bool:
    """保存結果の受け取り条件を満たし、回収済みとして数える fix-check の結果か。"""
    return saved_fix_check is not None and result.role == "fix-check" and result.request_id == saved_fix_check


def _attach_self_review_runner(batch: BatchResult, self_review: Sequence[Mapping[str, Any]]) -> dict[str, Any] | None:
    """受理した外部 self-review の同じ attempt の runner 観測を pr-review の実行記録へ追記する。

    受け入れは返却前の照合で決まっており、attach は受け入れ条件の代用ではない。追記の失敗で受理は覆らない
    （観測の無い記録は再利用の照合で止まる）。却下した成果には追記せず、再利用の根拠を与えない。
    """
    accepted = _accepted_self_review_ids(self_review)
    results = [item for item in batch.results if _is_accepted_self_review(item, accepted)]
    if not results:
        return None
    try:
        parent = review_target.default_parent_root()
        result_path = batch.artifact_dir / "self-review-result.json"
        result_path.write_text(batch.model_copy(update={"results": results}).model_dump_json(), encoding="utf-8")
        return cast(dict[str, Any], review_identity.record.attach_runner(result_path, parent))
    except (
        OSError,
        ValueError,
        RuntimeError,
        TypeError,
        KeyError,
        subprocess.SubprocessError,
        review_target.TargetError,
    ) as error:
        return {"status": "failed", "reason": str(error)}


def _attempts_stopped(batch: BatchResult) -> bool:
    return all(attempt.stop_confirmed for result in batch.results for attempt in result.attempts)


def _saved_result_contains_secret(value: Any, secrets: set[str]) -> bool:
    """デコードした JSON のすべての文字列（キーと値）に秘密の実値が部分文字列として含まれるか。"""
    stack = [value]
    while stack:
        item = stack.pop()
        if isinstance(item, str):
            if any(secret in item for secret in secrets):
                return True
        elif isinstance(item, dict):
            members = cast(dict[str, Any], item)
            stack.extend(members.keys())
            stack.extend(members.values())
        elif isinstance(item, list):
            stack.extend(cast(list[Any], item))
    return False


def _inspect_saved_fix_check(
    result: Result,
    *,
    token: str,
    secrets: set[str],
    config: Config,
    skill: Mapping[str, str],
    run_id: str,
    data: Any,
    input_verified: Mapping[str, Any],
) -> dict[str, Any]:
    """fix-check の保存結果を起動側で検査し、receipt の saved_result の記録を作る。

    試行を新しい順に調べ、試行ごとに先に実測の verifier を作る。作れなければ理由を skipped に残して
    次へ進む。作れたらその verifier を accept と共有の候補ごとの受け取り条件（evaluate_saved_candidate:
    試行・ファイル・binding・実測の verifier を適用した本文の検査）に渡し、すべて通る最初の試行を選ぶ
    （ファイルの無い試行は記録しない）。秘密の検査（runner の実値・gitleaks）は選んだ試行の
    本文（照合用メタデータ token・request_sha256 を除く）だけを対象にし、ハッシュは読んだファイル全体の
    バイト列で計算する。選んだ本文に秘密があれば先行へ戻らず batch 全体の停止にする。内容と秘密の値は
    記録せず、使えないときは理由だけを unavailable に残す。
    """
    skipped: list[dict[str, Any]] = []
    record: dict[str, Any] = {
        "token": token,
        "file_name": verifier.SAVED_RESULT_FILE,
        "path": None,
        "sha256": None,
        "checked": [],
        "unavailable": None,
        "attempt": None,
        "verifier": None,
        "skipped": skipped,
    }
    saw_file = False
    chosen: tuple[int, Path, dict[str, Any], bytes, dict[str, Any]] | None = None
    for number in range(len(result.attempts), 0, -1):
        attempt = result.attempts[number - 1]
        request_path = attempt.request_path
        if request_path is None:
            continue
        if not (request_path.parent / verifier.SAVED_RESULT_FILE).exists():
            continue
        saw_file = True
        observed = verifier.attempt_verifier(attempt, config, skill, run_id=run_id, request_id=result.request_id)
        if observed is None:
            skipped.append({"attempt": number, "reason": "no observed verifier for the attempt"})
            continue
        outcome = verifier.evaluate_saved_candidate(
            attempt.model_dump(mode="json"),
            run_id=run_id,
            request_id=result.request_id,
            token=token,
            data=data,
            input_verified=input_verified,
            observed=observed,
        )
        if isinstance(outcome, list):
            skipped.append({"attempt": number, "reason": "; ".join(cast(list[str], outcome))})
            continue
        body, content = outcome
        chosen = (number, request_path.parent / verifier.SAVED_RESULT_FILE, body, content, observed)
        break
    if chosen is None:
        record["unavailable"] = "no eligible saved result" if saw_file else "no saved result"
        return record
    number, path, body, content, observed = chosen
    record["attempt"] = number
    record["path"] = str(path.absolute())
    record["verifier"] = observed
    record["sha256"] = hashlib.sha256(content).hexdigest()
    record["checked"].append("runner_secrets")
    if _saved_result_contains_secret(body, secrets):
        record["unavailable"] = "runner secret value found"
        return record
    # body_scan と同じく、本文を一時ディレクトリに置いて gitleaks を 1 回起動する。照合用メタデータは
    # 起動側が作った値なので検査の対象にしない（正規の保存結果を誤検出で拒否しないため）。
    scanned_content = json.dumps(body, ensure_ascii=False).encode("utf-8")
    with tempfile.TemporaryDirectory() as temp, chdir(temp):
        scanned = secret_scan.scan([scanned_content], workdir=Path(temp), argv=None, timeout=120)
    record["checked"].append("gitleaks")
    if scanned.failed or scanned.flagged:
        record["unavailable"] = "gitleaks"
    return record


def _run_exit_code(
    phase: str,
    batch: BatchResult,
    self_review: Sequence[Mapping[str, Any]],
    review_changes: list[str] | None,
    *,
    reemission: bool = False,
    saved_fix_check: str | None = None,
) -> int:
    accepted = _accepted_self_review_ids(self_review)
    collected = all(
        result.state in {"self", "success"}
        or _is_accepted_self_review(result, accepted)
        or _is_saved_fix_check(result, saved_fix_check)
        for result in batch.results
    )
    if (
        collected
        and _attempts_stopped(batch)
        and not batch.outside_changes
        and (phase == "implement" or reemission or review_changes == [])
    ):
        return 0
    return 1


def _attempt_commit(attempt: Attempt, revision: str) -> dict[str, str] | None:
    work_dir = attempt.work_dir
    if not attempt.stop_confirmed or work_dir is None:
        return None
    try:
        # worktree が消えていた場合は、上位の checkout の HEAD を試行の成果として記録しない。
        if work_dir.is_symlink() or not (work_dir / ".git").is_file():
            return None
        commit = resolve_revision(work_dir)
    except WorkspaceError, OSError, ValueError:
        return None
    if commit == revision:
        return None
    return {"kind": "attempt_commit", "path": str(work_dir), "commit": commit}


def _allows_reemission_state(attempt: Attempt, runtime: str | None) -> bool:
    if runtime == "muse":
        return attempt.state == "success"
    return attempt.state in {"success", "response_failed", "invalid_result", "missing_result"}


def _rejection_operations(
    phase: str,
    batch: BatchResult,
    review_changes: list[str] | None,
    *,
    config: Config,
    has_attempt_commit: bool,
    has_sensitive_paths: bool,
    self_review: Sequence[Mapping[str, Any]] = (),
    planning_file: Path | None = None,
) -> list[dict[str, str]]:
    operations: list[dict[str, str]] = []
    safe_to_continue = _attempts_stopped(batch) and not batch.outside_changes and not has_sensitive_paths
    if phase == "implement" and safe_to_continue:
        if has_attempt_commit:
            operations.append(
                {
                    "operation": "取り込み（execution.md 1 節の外部成果の統合）",
                    "when": "実 Request/Result・対象差分・関連検証を照合し、採用した Fix を満たすと確認できたとき",
                    "effect": "確認できた試行の commit を取り込む。報告の欄は推測で作らない",
                }
            )
        operations.append(
            {
                "operation": "run_roles.py --phase implement",
                "when": "取り込める commit が無い、または作業が残るとき。認証・承認待ちは人の操作を確認し、"
                "利用者が中止した場合は再開しない。同じ signature の機械的な再依頼は 1 回まで",
                "effect": "新しい implement-<n> で同じ担当に再依頼する。rejection.errors の全件、求める結果の項目"
                "（execution.md 1 節）、原文の保存先、再利用できる commit、残る作業を依頼に書く",
            }
        )
    if (
        phase == "self-review"
        and safe_to_continue
        and review_changes == []
        and not any(batch.artifact_dir.glob("*/attempt-*"))
    ):
        operations.append(
            {
                "operation": "run_roles.py --phase self-review --recover-from <artifact_dir>",
                "when": "出力先に */attempt-* が無く、予約の証跡から未実施と helper が判定できるとき",
                "effect": "元の予約を使い、新しい出力先で未実施の run を 1 回だけ復旧する",
            }
        )
    if (
        phase == "self-review"
        and safe_to_continue
        and any(entry["verdict"] == "rejected" for entry in self_review)
        and any(
            result.role == "self-review"
            and result.state != "self"
            and result.attempts
            and _allows_reemission_state(result.attempts[-1], config.agents[result.actual_agent].runtime)
            for result in batch.results
        )
        and planning_file is not None
        and not os.path.lexists(_sidecar(planning_file, "reemission"))
    ):
        operations.append(
            {
                "operation": "run_roles.py --phase self-review --reemit-report-from <artifact_dir>",
                "when": "最後の試行が停止確認済み・終了コード 0 で、成果 2 件を保存し終えた実行記録があり、"
                "予約が 1 件のままのとき（helper が起動前に照合する）",
                "effect": "同じ担当に報告だけを 1 回出し直させ、元の試行の成果として照合する。"
                "予約を足さず、レビューをやり直さない",
            }
        )
    operations.append(
        {
            "operation": "cleanup_roles.py --run-dir <artifact_dir>",
            "when": "結果を記録し、停止・所有・監査・隔離を確認した後",
            "effect": "保全条件を満たした worktree だけ登録解除する。原文と診断は残す",
        }
    )
    return operations


def _rejection(
    phase: str,
    batch: BatchResult,
    data: RoleInput,
    self_review: Sequence[Mapping[str, Any]],
    review_changes: list[str] | None,
    roles_path: Path,
    planning_file: Path | None = None,
    *,
    config: Config,
    reemission: bool = False,
    saved_fix_check: str | None = None,
) -> dict[str, Any] | None:
    exit_code = _run_exit_code(
        phase, batch, self_review, review_changes, reemission=reemission, saved_fix_check=saved_fix_check
    )
    if exit_code != 1:
        return None

    errors: list[dict[str, Any]] = []
    preserved: list[dict[str, str]] = []
    sensitive_paths: set[Path] = set()
    accepted = _accepted_self_review_ids(self_review)
    for result in batch.results:
        location = f"{result.role}:{result.request_id}"
        review_accepted = _is_accepted_self_review(result, accepted)
        recovered = _is_saved_fix_check(result, saved_fix_check)
        failed = result.state not in {"self", "success"}
        if failed and not review_accepted and not recovered:
            errors.append(
                {
                    "check": "runner.state",
                    "location": location,
                    "message": "役割の結果が成功ではない",
                    "actual": result.state,
                }
            )
        for number, attempt in enumerate(result.attempts, 1):
            attempt_name = f"attempt-{number}"
            attempt_location = f"{location}:{attempt_name}"
            sensitive_paths.update(attempt.sensitive_paths)
            attempt_failed = attempt.state not in {"self", "success"}
            if attempt_failed and not review_accepted and not recovered:
                errors.append(
                    {
                        "check": "runner.state",
                        "location": attempt_location,
                        "message": "担当の試行が成功ではない",
                        "actual": attempt.state,
                    }
                )
            if not attempt.stop_confirmed:
                errors.append(
                    {
                        "check": "runner.stop",
                        "location": attempt_location,
                        "message": "担当の試行の停止を確認できない",
                        "expected": True,
                        "actual": False,
                    }
                )
            if attempt_failed or not attempt.stop_confirmed or (failed and number == len(result.attempts)):
                # 照合で受理しても試行の原文は残し、work_dir の親ではなく runner の保存先を示す。
                directory = batch.artifact_dir / result.request_id / attempt_name
                if not directory.is_symlink() and directory.is_dir():
                    preserved.append({"kind": "attempt_dir", "path": str(directory)})
            commit = _attempt_commit(attempt, data.revision)
            if commit is not None:
                preserved.append(commit)

    artifacts: set[str] = set()
    for entry in self_review:
        for problem in entry["problems"]:
            errors.append(
                {
                    "check": f"payload.{problem['stage']}",
                    "location": f"self-review:{entry['request_id']}:{problem['field']}",
                    "message": problem["message"],
                }
            )
        artifacts.update(entry["preserved"])
    preserved.extend({"kind": "artifact", "path": path} for path in sorted(artifacts))
    preserved.append({"kind": "roles_json", "path": str(roles_path)})
    errors.extend(
        {"check": "runner.sensitive_paths", "location": str(path), "message": "機密情報が残っている可能性がある"}
        for path in sorted(sensitive_paths)
    )
    errors.extend(
        {"check": "outside_changes", "location": path, "message": "対象外の checkout を監査できない"}
        for path in batch.outside_changes
    )
    errors.extend(
        {"check": "review_changes", "location": path, "message": "fix-check の staging を無変更と確認できない"}
        for path in review_changes or ()
    )
    return {
        "scope": "recovery_required",
        "target": {"kind": "run_roles", "phase": phase, "path": str(roles_path), "revision": data.revision},
        "errors": errors,
        "preserved": preserved,
        "next_operations": _rejection_operations(
            phase,
            batch,
            review_changes,
            config=config,
            has_attempt_commit=any(item["kind"] == "attempt_commit" for item in preserved),
            has_sensitive_paths=bool(sensitive_paths),
            self_review=self_review,
            planning_file=planning_file,
        ),
    }


def _supplemented_output(self_review: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    output: list[dict[str, Any]] = []
    for entry in self_review:
        supplement = _json_object(entry["supplemented"])
        recovered = bool(entry["recovered"])
        if supplement or recovered:
            output.append(
                {
                    "role": "self-review",
                    "request_id": entry["request_id"],
                    "fields": [item["field"] for item in supplement["fields"]] if supplement else [],
                    "recovered": recovered,
                }
            )
    return output


def _recovery_output_conflict(output_dir: Path) -> RoleRefusal:
    return _recovery_refusal(
        "output_dir",
        output_dir,
        "recovery_input",
        "Recovery requires a different output directory",
        operations=[_PRELAUNCH_OPERATIONS["output_dir"]],
    )


def _validate_run_inputs(
    data: RoleInput,
    roles: Sequence[str],
    output_dir: Path,
    progress: Progress,
    *,
    recover_from: Path | None = None,
) -> dict[str, str]:
    errors: list[RefusalError] = []
    progress.stage = "revision"
    repository = Path(data.repository)
    for field, expected, ref in (
        ("revision", data.revision, data.revision),
        ("source_head", data.source_head, data.source_head),
        ("repository.HEAD", data.revision, "HEAD"),
    ):
        try:
            actual = resolve_revision(repository, ref)
        except WorkspaceError, OSError, ValueError:
            actual = None
        if actual != expected:
            if actual is None:
                message = "repository/revisions cannot be resolved"
            elif ref == "HEAD":
                message = "repository must be the checkout whose HEAD is revision: the worktree holding the fixes"
            else:
                message = "revision is not a commit"
            errors.append(
                {
                    "check": "revision.commit" if ref != "HEAD" else "revision.head",
                    "location": field,
                    "message": message,
                    "cause": "request",
                    "expected": expected,
                    "actual": actual if actual is not None else "unresolved",
                }
            )
    first_stage: Stage | None = "revision" if errors else None

    progress.stage = "output_dir"
    operations: list[dict[str, str]] = []
    if recover_from is not None and output_dir.resolve() == recover_from.resolve():
        conflict = _recovery_output_conflict(output_dir)
        first_stage = first_stage or conflict.stage
        errors.extend(conflict.errors)
        operations.extend(conflict.operations)
    else:
        try:
            output_dir.lstat()
        except FileNotFoundError, NotADirectoryError:
            parent = output_dir.parent
            if not parent.is_dir():
                first_stage = first_stage or "output_dir"
                errors.append(
                    {
                        "check": "output_dir.parent",
                        "location": str(parent),
                        "message": "output directory parent must be an existing directory",
                        "cause": "output_dir",
                    }
                )
        else:
            first_stage = first_stage or "output_dir"
            errors.append(
                {
                    "check": "output_dir.new",
                    "location": str(output_dir),
                    "message": "output directory must be new",
                    "cause": "output_dir",
                    "actual": "previous run_roles output" if (output_dir / "roles.json").is_file() else "exists",
                }
            )

    progress.stage = "prompt"
    # 選んだ役割だけを、内容を出力せずに検査する。
    role_prompts: dict[str, str] = {}
    for role in roles:
        if not data.prompt.get(role, "").strip():
            first_stage = first_stage or "prompt"  # ty: ignore[invalid-assignment]  # ループ内で ty が Stage を str に広げる
            errors.append(
                {
                    "check": "prompt.required",
                    "location": f"prompt.{role}",
                    "message": "each selected role needs a complete prompt",
                    "cause": "request",
                }
            )
        else:
            role_prompts[role] = data.prompt[role]
    if first_stage is not None:
        raise RoleRefusal(cast(Stage, first_stage), errors, operations=operations)
    return role_prompts


def _validate_owner_options(phase: str, owner: str | None, release_stale_lock: bool) -> None:
    errors: list[RefusalError] = []
    operations: list[dict[str, str]] = []
    if owner is not None and not _valid_owner(owner):
        errors.append(
            {
                "check": "owner",
                "location": "--owner",
                "cause": "request",
                "message": "--owner must be a nonempty single line of at most 512 characters",
            }
        )
        operations.append(
            {
                "operation": "--owner に自分の記録にある ROUND_DIR を 1 行で指定する",
                "when": "自分が作ったと確認できる ROUND_DIR があり、512 文字以内のとき",
                "effect": "訂正した引数で再実行する。",
            }
        )
    if release_stale_lock and phase != "self-review":
        errors.append(
            {
                "check": "release_stale_lock",
                "location": "--release-stale-lock",
                "cause": "request",
                "message": "--release-stale-lock is only valid with --phase self-review",
            }
        )
        operations.append(
            {
                "operation": "--release-stale-lock を外す",
                "when": "--phase implement を実行するとき",
                "effect": "lock を退避せず、修正の依頼を実行する。",
            }
        )
    if errors:
        raise RoleRefusal("request", errors, operations=operations)


def run(
    config: Config,
    phase: str,
    request: Mapping[str, Any] | Path,
    output_dir: Path,
    *,
    planning_file: Path | None = None,
    fix_input: Mapping[str, Any] | Path | None = None,
    recover_from: Path | None = None,
    owner: str | None = None,
    release_stale_lock: bool = False,
    adapter_loader: Callable[[str], Adapter] = load_adapter,
    progress: Progress | None = None,
) -> BatchResult:
    if progress is None:
        progress = Progress()
    _validate_owner_options(phase, owner, release_stale_lock)
    if recover_from is not None and phase != "self-review":
        raise RoleRefusal(
            "recovery",
            [
                {
                    "check": "recovery.phase",
                    "location": "--recover-from",
                    "message": "--recover-from is only valid with --phase self-review",
                    "cause": "recovery_input",
                }
            ],
        )
    progress.stage = "config"
    selected = _select_config(config, phase)
    progress.stage = "request"
    try:
        data = RoleInput.model_validate(_read_input_json(request, "request") if isinstance(request, Path) else request)
    except ValidationError as error:
        raise _schema_refusal(error, "request") from None
    repository = Path(data.repository)
    role_prompts = _validate_run_inputs(
        data,
        tuple(selected.workflows["fix"].assignments),
        output_dir,
        progress,
        recover_from=recover_from,
    )
    progress.stage = "checkout_audit"
    require_auditable_checkouts(repository)
    # 1 回枠の予約より前に求める。求められなければ枠を消費せずに止まる
    progress.stage = "write_exceptions"
    exceptions = write_exceptions(selected, data) if phase == "self-review" else ()
    progress.stage = "fix_context"
    if phase == "implement" and isinstance(fix_input, Path):
        _read_input_json(fix_input, "fix_context")
    context = None
    recovery: Path | None = None
    token: str | None = None
    if phase == "self-review":
        if fix_input is None:
            raise RoleInputError("self-review requires fix_input")
        context = fix_context(fix_input, data, selected)
        if planning_file is None:
            progress.stage = "planning"
            raise RoleInputError("self-review requires planning_file")
        # 予約・復旧の記録の前に止める（#891）。planning も出力先も fix-check の review_dir の外に置く
        progress.stage = "staging"
        review_root = Path(context["request"]["review_dir"]).resolve()
        staging_errors: list[RefusalError] = [
            {
                "check": "staging.outside_review_dir",
                "location": str(path),
                "message": "planning_file and output_dir must be outside the fix-check review_dir",
                "cause": "staging",
            }
            for path in (planning_file, output_dir)
            if path.resolve().is_relative_to(review_root)
        ]
        if staging_errors:
            raise RoleRefusal("staging", staging_errors)
        role_prompts["self-review"] += (
            f"\nReview the whole PR from its base to revision {data.revision} "
            f"with pr-review --review-commit {data.revision}; do not narrow the review to the adopted fixes. "
            "fix-check separately checks source_head..revision."
        )
        attached = {key: value for key, value in context.items() if key not in {"review_snapshot", "skill_body"}}
        role_prompts["fix-check"] += (
            "\nUse review-verify mode fix_check with exactly the supplied seven input fields. "
            "Use only committed from/to in the runner worktree, "
            "never target code from the original checkout/tool_root. "
            "No nested agent, GitHub writes, push, commit, repair, network probes, or caller review_dir writes. "
            "Use Python 3.14+; prepare and verify fake commands with tool_root's shared fake preflight procedure "
            "(.agents/review-fake-preflight.md) and helper before execution, and never fall back to real CLIs. "
            "Observe time_limits between checks; record remaining unchecked checks and return before deadline_at. "
            "Run statement-candidates into unique temporary storage. Preserve all tool candidates/claims/terms; "
            "only append discoveries. "
            "Return exactly {verified: fix_check document, inventory: unchanged tool sidecar}. "
            "The caller attaches observed identity and validates/publishes; do not invent it. "
            "Use statement_candidates.file=<to first 12>.statement-candidates.json.\n"
            + json.dumps(attached, ensure_ascii=False)
            + "\nApplied skill:\n"
            + context["skill_body"]
        )
        if verifier.assigned_externally(selected, "fix-check"):
            token = uuid4().hex
            role_prompts["fix-check"] += (
                "\nBefore your final response, write the same JSON object, with two extra keys "
                f'"token": "{token}" and "request_sha256": <SHA-256 hex of the request.json in the parent '
                "directory of your work worktree>, to fix-check-result.json in that same parent directory, "
                "once, with no other content. Then return the final response as usual. "
                "If you cannot return the final response, the caller can still check that file."
            )
        if recover_from is not None:
            recovery = _recover_review(
                planning_file,
                data,
                output_dir,
                recover_from,
                selected.workflows["fix"].assignments,
                owner=owner,
                progress=progress,
            )
        else:
            reserve_review(
                planning_file,
                data,
                output_dir,
                assignments=selected.workflows["fix"].assignments,
                owner=owner,
                release_stale_lock=release_stale_lock,
                progress=progress,
            )
    for role in role_prompts:
        external = role != "implement" and verifier.assigned_externally(selected, role)
        role_prompts[role] += "\n" + implement_task.shell_command_rules("exceptions" if external else "writer")
    prompt = (
        "Perform ONLY the instruction for your actual Request.role from role_prompts. "
        "Never execute another role or invoke another agent. These prompts are independent complete inputs. "
        "Return the JSON required by your role; success of collection is not approval.\n"
        + json.dumps(
            {
                "pr": data.pr.model_dump(),
                "source_head": data.source_head,
                "revision": data.revision,
                "role_prompts": role_prompts,
            },
            ensure_ascii=False,
        )
    )
    secrets: set[str] = set(secret_values(dict(os.environ))) if phase == "self-review" else set()
    progress.stage = "launch"
    progress.launched = True
    batch = run_workflow(
        selected,
        "fix",
        prompt,
        repository,
        revision=data.revision,
        concurrency=1 if phase == "implement" else 2,
        output_dir=output_dir,
        adapter_loader=(lambda runtime: _RoleAwareAdapter(adapter_loader(runtime), secrets))
        if phase == "self-review"
        else adapter_loader,
        write_exceptions=exceptions,
        payload_check=_role_payload_check if phase == "self-review" else None,
        references=[f"https://github.com/{data.pr.repository}/pull/{data.pr.number}"],
    )
    identity_errors: list[dict[str, Any]] = []
    self_review: list[dict[str, Any]] = []
    attachment: dict[str, Any] | None = None
    if phase == "self-review":
        assert planning_file is not None
        batch, identity_errors, self_review = _validate_self_review(batch, selected, data, planning_file)
        attachment = _attach_self_review_runner(batch, self_review)
    stopped = _attempts_stopped(batch)
    changes = (
        verifier.review_changes(Path(context["request"]["review_dir"]), context["review_snapshot"])
        if context is not None and stopped
        else None
    )
    self_prompts = {result.role: role_prompts[result.role] for result in batch.results if result.state == "self"}
    # 保存結果の検査は rejection の計算より前に行う。候補ごとの受け取り条件（本文の検査を含む）は
    # evaluate_saved_candidate で accept と共有する。保存結果から回収できた fix-check は、終了コードと
    # rejection では失敗に数えない（runner の記録は書き換えない）。最終応答が success なら保存候補を読まない。
    fixed_batch: BatchResult | None = None
    saved_result: dict[str, Any] | None = None
    saved_fix_check: str | None = None
    if context is not None:
        fixed_results = [result for result in batch.results if result.role == "fix-check"]
        state = (
            "failed"
            if not stopped or not fixed_results
            else "self"
            if fixed_results[0].state == "self"
            else "success"
            if fixed_results[0].state == "success"
            else "failed"
        )
        fixed_batch = batch.model_copy(
            update={
                "state": state,
                "results": fixed_results,
                "assignments": {"fix-check": batch.assignments["fix-check"]},
            }
        )
        if (
            token is not None
            and stopped
            and not batch.outside_changes
            and len(fixed_results) == 1
            and state == "failed"
        ):
            saved_result = _inspect_saved_fix_check(
                fixed_results[0],
                token=token,
                secrets=secrets,
                config=selected,
                skill=context["skill"],
                run_id=batch.run_id,
                data=verifier.FixInput.model_validate(context["request"]),
                input_verified=context["verified"],
            )
            payload, _, _ = verifier.saved_result_payload(
                {"saved_result": saved_result, "request": context["request"], "verified": context["verified"]},
                fixed_batch.model_dump(mode="json"),
            )
            if payload is not None:
                saved_fix_check = fixed_results[0].request_id
    roles_path = batch.artifact_dir / "roles.json"
    rejection = _rejection(
        phase,
        batch,
        data,
        self_review,
        changes,
        roles_path,
        planning_file,
        config=selected,
        saved_fix_check=saved_fix_check,
    )
    if rejection is not None and changes and context is not None:
        rejection["preserved"].append({"kind": "review_staging", "path": context["request"]["review_dir"]})
    summary = {
        "request": data.model_dump(),
        "batch": batch.model_dump(mode="json"),
        "self_prompts": self_prompts,
        "review_changes": changes,
        "recovery": str(recovery) if recovery is not None else None,
        "reemission": None,
        "review_identity": identity_errors,
        "self_review": self_review,
        "runner_attachment": attachment,
        "saved_fix_check": saved_fix_check,
        "rejection": rejection,
    }
    roles_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if context is not None:
        assert fixed_batch is not None
        receipt_dir = batch.artifact_dir / "fix-check-receipt"
        receipt_dir.mkdir()
        receipt = {
            key: value
            for key, value in context.items()
            if key in {"request", "verified", "skill", "time_limits", "review_snapshot"}
        }
        receipt.update(
            batch=fixed_batch.model_dump(mode="json"),
            verifier=verifier.observed_verifier(fixed_batch, selected, context["skill"]),
            review_changes=changes,
        )
        if fixed_batch.state == "self":
            receipt["prompt"] = role_prompts["fix-check"]
        if saved_result is not None:
            receipt["saved_result"] = saved_result
        (receipt_dir / "dispatch.json").write_text(
            json.dumps(receipt, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    return batch


def _reemission_error(check: str, path: Path, message: str, *, cause: Cause = "reemission") -> RefusalError:
    return {"check": f"reemission.{check}", "location": str(path), "message": message, "cause": cause}


def reemit_report(
    config: Config,
    request: Mapping[str, Any] | Path,
    output_dir: Path,
    *,
    planning_file: Path,
    previous: Path,
    owner: str | None,
    adapter_loader: Callable[[str], Adapter] = load_adapter,
    progress: Progress | None = None,
) -> BatchResult:
    """保存の後に最終応答だけを失った自己レビューの報告を、同じ担当に 1 回だけ出し直させて受け取る。

    元の試行の payload が `status: failed` を明示しているときは、担当が失敗を報告しているので出し直さない。
    run() の予約・復旧は使わず、予約を足さずに `<planning>.reemission` を 1 件だけ作って self-review だけを起動する。
    """
    if progress is None:
        progress = Progress()
    progress.stage = "config"
    selected = _select_config(config, "self-review")
    progress.stage = "request"
    try:
        data = RoleInput.model_validate(_read_input_json(request, "request") if isinstance(request, Path) else request)
    except ValidationError as error:
        raise _schema_refusal(error, "request") from None
    repository = Path(data.repository)
    _validate_run_inputs(data, ("self-review",), output_dir, progress)
    progress.stage = "checkout_audit"
    require_auditable_checkouts(repository)

    roles_path = previous / "roles.json"
    try:
        roles = _json_object(read_json(roles_path))
    except OSError, ValueError:
        roles = None
    if roles is None:
        raise RoleRefusal(
            "reemission", [_reemission_error("roles", roles_path, "The previous roles.json cannot be read")]
        )
    errors: list[RefusalError] = []
    if roles.get("request") != data.model_dump():
        errors.append(_reemission_error("request", roles_path, "The previous request differs from ROLE_INPUT"))
    try:
        previous_batch = BatchResult.model_validate_json(json.dumps(roles.get("batch")))
    except ValidationError:
        previous_batch = None
    if previous_batch is None:
        errors.append(_reemission_error("batch", roles_path, "The previous batch cannot be read"))
        raise RoleRefusal("reemission", errors)
    external = [item for item in previous_batch.results if item.role == "self-review" and item.state != "self"]
    if len(external) != 1:
        errors.append(_reemission_error("results", roles_path, "Expected exactly one external self-review result"))
        raise RoleRefusal("reemission", errors)
    result = external[0]
    agent = selected.agents.get(result.actual_agent)
    if agent is None:
        errors.append(
            _reemission_error("agent", roles_path, "The original self-review agent is not in the current config")
        )
    entries = roles.get("self_review")
    entry: dict[str, Any] | None = None
    if isinstance(entries, list):
        for item in cast(list[Any], entries):
            member = _json_object(item)
            if member is not None and member.get("request_id") == result.request_id:
                entry = member
                break
    if entry is None or entry.get("verdict") != "rejected":
        errors.append(_reemission_error("self_review", roles_path, "The previous self-review verdict is not rejected"))
    original = result.attempts[-1] if result.attempts else None
    if original is None or not original.stop_confirmed or original.exit_code != 0 or original.request_path is None:
        errors.append(
            _reemission_error(
                "attempt", roles_path, "The original attempt is not a stopped exit-0 attempt with a request"
            )
        )
    if original is not None and isinstance(original.payload, dict) and original.payload.get("status") == "failed":
        errors.append(
            _reemission_error(
                "attempt", roles_path, "The original attempt explicitly reported status failed; not re-emitting"
            )
        )
    runtime = agent.runtime if agent is not None else None
    if original is not None and not _allows_reemission_state(original, runtime):
        message = (
            "Re-emission requires a successful original Muse attempt"
            if runtime == "muse"
            else "The original attempt is not a stopped exit-0 attempt with a request"
        )
        errors.append(_reemission_error("attempt", roles_path, message))
    if not all(attempt.stop_confirmed for item in previous_batch.results for attempt in item.attempts):
        errors.append(
            _reemission_error("stopped", roles_path, "The previous run has an attempt whose stop is unconfirmed")
        )
    if previous_batch.outside_changes:
        errors.append(
            _reemission_error("outside_changes", roles_path, "The previous run changed checkouts outside the target")
        )
    if any(attempt.sensitive_paths for item in previous_batch.results for attempt in item.attempts):
        errors.append(_reemission_error("sensitive_paths", roles_path, "The previous run has sensitive paths"))
    if errors:
        raise RoleRefusal("reemission", errors)
    assert original is not None and original.request_path is not None
    assert agent is not None

    original_binding = {
        "run_id": previous_batch.run_id,
        "request_id": result.request_id,
        "agent_id": original.agent_id,
        "role": "self-review",
    }
    try:
        request_bytes = original.request_path.read_bytes()
        original_request = Request.model_validate_json(request_bytes)
    except OSError, ValueError:
        raise RoleRefusal(
            "reemission",
            [_reemission_error("request", original.request_path, "The original request.json cannot be read")],
        ) from None
    original_sha256 = hashlib.sha256(request_bytes).hexdigest()
    if any(getattr(original_request, key) != value for key, value in original_binding.items()):
        raise RoleRefusal(
            "reemission",
            [
                _reemission_error(
                    "binding", original.request_path, "The original request binding differs from the batch"
                )
            ],
        )
    try:
        review_dir, directories = _self_review_directory(original.payload, data, planning_file)
    except review_target.TargetError, WorkspaceError, OSError, ValueError, RuntimeError:
        raise RoleRefusal(
            "reemission",
            [_reemission_error("review_dir", planning_file, "Cannot determine the self-review save directory")],
        ) from None
    if review_dir is None:
        raise RoleRefusal(
            "reemission",
            [_reemission_error("review_dir", planning_file, "Cannot determine the self-review save directory")],
        )
    evidence = review_identity.attempt_run_evidence(
        original.request_path,
        request_sha256=original_sha256,
        binding=original_binding,
        review_dir=review_dir,
        repository=data.pr.repository,
        pr_number=data.pr.number,
        pr_head=data.source_head,
        reviewed_head=data.revision,
    )
    if len(evidence) != 2:
        raise RoleRefusal(
            "reemission",
            [
                _reemission_error(
                    "artifacts", original.request_path, "The original attempt has not finished saving both artifacts"
                )
            ],
        )
    leftover = _unvalidated_artifacts(result, directories, (original, frozenset(evidence)))
    if leftover:
        raise RoleRefusal(
            "reemission",
            [
                _reemission_error(
                    "preserved",
                    planning_file,
                    "Unvalidated artifacts remain: " + ", ".join(p.name for p in sorted(leftover)),
                )
            ],
            preserved=[{"kind": "artifact", "path": str(path)} for path in sorted(leftover)],
        )

    reemission = _sidecar(planning_file, "reemission")
    with _guard(planning_file):
        _require_planning_path(planning_file)
        planning = _planning_document(planning_file, planning_file.read_bytes(), data)
        errors = []
        reservation_path = _sidecar(planning_file, "reservation")
        reservation = _read_evidence(reservation_path)
        if reservation is None:
            errors.append(
                _reemission_error("reservation", reservation_path, "Reservation evidence is absent or unreadable")
            )
        else:
            recorded_owner = _record_owner(reservation)
            if recorded_owner is None or owner is None or recorded_owner != owner:
                errors.append(
                    _reemission_error("owner", reservation_path, "Reservation ownership does not match --owner")
                )
            if not _matches_request(reservation, data):
                errors.append(_reemission_error("request", reservation_path, "The reservation request differs"))
            recovery_path = _sidecar(planning_file, "recovery")
            if os.path.lexists(recovery_path):
                recovery_record = None
                try:
                    with _open_record(recovery_path) as (stream, _):
                        candidate = _json_object(json.load(stream))
                    if candidate is not None and candidate.get("schema") == RECOVERY_SCHEMA:
                        recovery_record = candidate
                except OSError, ValueError:
                    recovery_record = None
                if recovery_record is None:
                    errors.append(_reemission_error("recovery", recovery_path, "The recovery record cannot be read"))
                recorded_output = _evidence_output(recovery_record) if recovery_record is not None else None
            else:
                recorded_output = _evidence_output(reservation)
            if recorded_output != str(previous.absolute()):
                errors.append(
                    _reemission_error(
                        "output_dir", reservation_path, "The recorded output directory differs from the previous run"
                    )
                )
            assignments = reservation.get("assignments")
            recorded_agents: dict[str, Any] | None = None
            if isinstance(assignments, dict):
                recorded_agents = {}
                for role, item in cast(dict[str, Any], assignments).items():
                    member = _json_object(item)
                    recorded_agents[role] = member.get("agents") if member is not None else None
            if recorded_agents != previous_batch.assignments:
                errors.append(
                    _reemission_error(
                        "assignments", reservation_path, "The reservation assignments differ from the previous run"
                    )
                )
        if sum(activity["stage"] == "pre_push_review" for activity in planning["activities"]) != 1:
            errors.append(
                _reemission_error("planning", planning_file, "Planning must have exactly one pre_push_review")
            )
        lock = _sidecar(planning_file, "review-lock")
        if os.path.lexists(lock):
            lock_record = None
            try:
                with _open_record(lock) as (stream, _):
                    lock_record = _json_object(json.load(stream))
            except OSError, ValueError:
                lock_record = None
            if lock_record is None or _helper_stopped(lock_record.get("process")) != "stopped":
                errors.append(_reemission_error("lock", lock, "The review lock's helper is not confirmed stopped"))
        if os.path.lexists(reemission):
            errors.append(
                _reemission_error("limit", reemission, "A reemission record already exists", cause="reemission_limit")
            )
        if errors:
            raise RoleRefusal("reemission", errors)
        reemission_record = {
            "schema": REEMISSION_SCHEMA,
            **_owner_record(owner),
            "created_at": datetime.now(UTC).isoformat(),
            "previous_run": str(previous.absolute()),
            "output_dir": str(output_dir.absolute()),
            "original_binding": original_binding,
            "original_request": str(original.request_path),
            "original_request_sha256": original_sha256,
            "actual_agent": result.actual_agent,
            "artifacts": [{"path": str(path), "sha256": digest} for path, digest in evidence.items()],
            **_request_identity(data),
        }
        fd = os.open(reemission, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(reemission_record, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())

    runtime = agent.runtime
    narrowed = Config(
        agents=selected.agents,
        roles=selected.roles,
        workflows={
            "fix": Workflow(assignments={"self-review": Assignment(agents=[result.actual_agent], fallback=[])})
        },
    )
    command = (
        f"uv run --project {shlex.quote(str(ROOT / 'tools/devenv'))} --locked python "
        f"{shlex.quote(str(ROOT / '.agents/skills/review-fix-planning/scripts/run_roles.py'))} reemit-report "
        f"--record {shlex.quote(str(reemission))} --work-dir <your work worktree>"
    )
    prompt = (
        "Perform ONLY the self-review report re-emission for your actual Request.role. "
        "Do not redo the review and do not change the saved artifacts. Run the following command exactly once "
        "and return its standard output JSON object, with keys and values unchanged, as your final response "
        "exactly once.\n"
        f"{command}\n" + implement_task.shell_command_rules("exceptions")
    )
    write_exception = (
        f"{ROOT / 'tools/devenv/.venv'} and uv's cache: the environment uv run maintains for the helper "
        "(self-review role only)"
    )
    progress.stage = "launch"
    progress.launched = True
    batch = run_workflow(
        narrowed,
        "fix",
        prompt,
        repository,
        revision=data.revision,
        concurrency=1,
        output_dir=output_dir,
        adapter_loader=lambda runtime: _RoleAwareAdapter(adapter_loader(runtime)),
        write_exceptions=[write_exception],
        payload_check=_role_payload_check,
        references=[f"https://github.com/{data.pr.repository}/pull/{data.pr.number}"],
    )

    new_result = next(item for item in batch.results if item.role == "self-review" and item.state != "self")
    attempt = new_result.attempts[-1] if new_result.attempts else None
    received: dict[str, Any] = {
        "request_id": new_result.request_id,
        "actual_agent": new_result.actual_agent,
        "verdict": "rejected",
        "payload": None,
        "supplemented": None,
        "recovered": None,
        "reemitted": None,
        "review_file": None,
        "review_sha256": None,
        "findings_file": None,
        "findings_sha256": None,
        "problems": [],
        "preserved": [],
        "supplementable": [],
        "warnings": [],
    }
    problems: list[dict[str, Any]] = []
    preserved: set[Path] = set()
    report = None
    if attempt is None:
        problems.append({"stage": "runner", "field": "state", "message": "出し直しの試行が無い", "pinned": False})
    else:
        try:
            report = review_identity.match_reemitted_report(
                attempt,
                original_attempt=original,
                original_request_sha256=original_sha256,
                original_binding=original_binding,
                actual_agent=result.actual_agent,
                review_dir=review_dir,
                repository=data.pr.repository,
                pr_number=data.pr.number,
                pr_head=data.source_head,
                reviewed_head=data.revision,
            )
            review_identity.validate_accepted(
                new_result,
                report,
                runtime=runtime,
                repository=data.pr.repository,
                pr_number=data.pr.number,
                pr_head=data.source_head,
                reviewed_head=data.revision,
                review_dir=review_dir,
            )
        except review_identity.PayloadRejected as error:
            problems.extend(item.as_dict() for item in error.problems)
            preserved.update(error.preserved)
        except (OSError, ValueError, RuntimeError) as error:
            problems.append({"stage": "artifacts", "field": "reemission", "message": str(error), "pinned": False})
    if report is not None:
        sensitive = {path for item in batch.results for attempt in item.attempts for path in attempt.sensitive_paths}
        if sensitive:
            problems.append(
                {
                    "stage": "runner",
                    "field": "sensitive_paths",
                    "message": "機密情報が残っている可能性のある試行がある",
                    "pinned": False,
                }
            )
            preserved.update(sensitive)
        verified = (original, frozenset({report.review.resolve(), report.candidates.resolve()}))
        leftover = _unvalidated_artifacts(result, directories, verified)
        if leftover:
            problems.append(
                {
                    "stage": "artifacts",
                    "field": "preserved",
                    "message": "停止確認済みの試行が未照合の成果を残している: "
                    + ", ".join(p.name for p in sorted(leftover)),
                    "pinned": False,
                }
            )
            preserved.update(leftover)
        reemitted = report.record()
        recorded = {
            item["path"]: item["sha256"] for item in cast(list[dict[str, str]], reemission_record["artifacts"])
        }
        if reemitted["review_sha256"] != recorded.get(str(report.review)) or reemitted[
            "findings_sha256"
        ] != recorded.get(str(report.candidates)):
            problems.append(
                {
                    "stage": "artifacts",
                    "field": "reemission",
                    "message": "出し直しの成果の SHA-256 が記録と一致しない",
                    "pinned": False,
                }
            )
        preserved.update((report.review, report.candidates))
        if not problems:
            received.update(
                verdict="accepted",
                payload=report.payload,
                reemitted=reemitted,
                review_file=str(report.review),
                review_sha256=reemitted["review_sha256"],
                findings_file=str(report.candidates),
                findings_sha256=reemitted["findings_sha256"],
            )
    if received["verdict"] == "rejected":
        # 拒否のときは、記録した元の成果 2 件を必ず preserved に載せる。
        preserved.update(Path(item["path"]) for item in cast(list[dict[str, str]], reemission_record["artifacts"]))
    received.update(problems=problems, preserved=[str(path) for path in sorted(preserved)])
    self_review = [received]
    identity_errors: list[dict[str, Any]] = []
    if received["verdict"] == "rejected":
        identity_errors.append(
            {
                "request_id": new_result.request_id,
                "actual_agent": new_result.actual_agent,
                "reason": problems[0]["message"] if problems else "reemission rejected",
            }
        )
        if new_result.state == "success":
            new_result = new_result.model_copy(update={"state": "invalid_result"})
        results = [
            new_result if item.role == "self-review" and item.request_id == new_result.request_id else item
            for item in batch.results
        ]
        successful = sum(item.state in {"success", "self"} for item in results)
        state = "success" if successful == len(results) else "partial_success" if successful else "failed"
        batch = batch.model_copy(update={"results": results, "state": state})
    if runtime == "muse" and received["verdict"] == "accepted":
        # 保存成果は元の試行に属する。照合を通った元の試行だけを追記の対象にする。
        original_batch = previous_batch.model_copy(
            update={
                "artifact_dir": batch.artifact_dir,
                "results": [result.model_copy(update={"attempts": [original]})],
            }
        )
        attachment = _attach_self_review_runner(
            original_batch, [{"request_id": result.request_id, "verdict": "accepted"}]
        )
    else:
        attachment = _attach_self_review_runner(batch, self_review)
    roles_path = batch.artifact_dir / "roles.json"
    # 出し直しは fix-check を起動しないので、回収済みの fix-check は無い（saved_fix_check は既定の null）。
    rejection = _rejection(
        "self-review", batch, data, self_review, None, roles_path, planning_file, config=selected, reemission=True
    )
    summary = {
        "request": data.model_dump(),
        "batch": batch.model_dump(mode="json"),
        "self_prompts": {},
        "review_changes": None,
        "recovery": None,
        "reemission": str(reemission),
        "review_identity": identity_errors,
        "self_review": self_review,
        "runner_attachment": attachment,
        "saved_fix_check": None,
        "rejection": rejection,
    }
    roles_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return batch


def reemit_report_payload(record: Path, work_dir: Path) -> dict[str, Any]:
    """出し直しの担当が実行する読み取りだけの helper。保存済み成果を照合して pr-review の最終応答の形を返す。"""

    def failed(reason: str) -> dict[str, Any]:
        return {"schema_version": 1, "status": "failed", "reason": reason}

    try:
        evidence = _json_object(read_json(record))
        if evidence is None or evidence.get("schema") != REEMISSION_SCHEMA:
            return failed("the reemission record is unreadable")
        request_path = work_dir.parent / "request.json"
        request = Request.model_validate_json(request_path.read_bytes())
        output_dir = evidence.get("output_dir")
        if not isinstance(output_dir, str) or not request_path.resolve().is_relative_to(Path(output_dir).resolve()):
            return failed("request.json is not under the recorded output_dir")
        if request.role != "self-review" or request.agent_id != evidence.get("actual_agent"):
            return failed("the request binding does not match the reemission record")
        artifacts = evidence.get("artifacts")
        if not isinstance(artifacts, list):
            return failed("the reemission record has no artifacts")
        review_file: Path | None = None
        findings_file: Path | None = None
        for item in cast(list[Any], artifacts):
            member = _json_object(item)
            if member is None:
                return failed("invalid artifact entry")
            path = Path(member["path"])
            if hashlib.sha256(path.read_bytes()).hexdigest() != member.get("sha256"):
                return failed("a saved artifact no longer matches the recorded SHA-256")
            if path.parent.name == "findings":
                findings_file = path
            else:
                review_file = path
        if (
            review_file is None
            or findings_file is None
            or review_file.suffix != ".md"
            or findings_file.suffix != ".json"
        ):
            return failed("the artifacts are not a review markdown and a findings json")
        candidates = _json_object(json.loads(findings_file.read_text(encoding="utf-8")))
        if candidates is None or not isinstance(candidates.get("findings"), list):
            return failed("the findings document is unreadable")
        pr = evidence.get("pr")
        if not isinstance(pr, dict):
            return failed("the reemission record has no PR")
        return {
            "schema_version": 1,
            "status": "success",
            "run_id": request.run_id,
            "request_id": request.request_id,
            "agent_id": request.agent_id,
            "role": "self-review",
            "repository": pr["repository"],
            "pr_number": pr["number"],
            "pr_head": evidence["source_head"],
            "reviewed_head": evidence["revision"],
            "review_file": str(review_file),
            "findings_file": str(findings_file),
            "active_findings": len(candidates["findings"]),
            "cleanup": "not_attempted",
            "reason": None,
        }
    except OSError, ValueError, KeyError, TypeError:
        return failed("the reemission inputs cannot be read")


def failure_reason(error: Exception) -> str:
    """stderrに出す失敗の理由。RoleInputErrorは固定の文、それ以外は分類だけ。

    loopのstartも、ここで拒否する設定を同じ理由で止める（#675）。
    """
    if isinstance(error, RoleRefusal) and error.errors[0]["check"] in {"request.schema", "fix_input.schema"}:
        fields = sorted({item["location"] for item in error.errors})
        return "invalid request fields: " + ", ".join("\\n".join(field.splitlines()) for field in fields)
    return str(error) if isinstance(error, RoleInputError) else verifier.failure_category(error)


# Only explicit input errors can use the stage to select an input diagnosis.
_INPUT_ERROR_CAUSES: dict[Stage, Cause] = {"fix_context": "fix_input", "planning": "planning"}

_PRELAUNCH_OPERATIONS: dict[Cause | Literal["revision", "prompt"], dict[str, str]] = {
    "assign": {
        "operation": "--assign を planning.run_roles_options（単独起動では利用者の引数）と照合する",
        "when": "司令塔が --assign を渡したとき",
        "effect": "写し違いなら直して再実行する。一致するなら読み替えず、既定の担当にも差し替えない。",
    },
    "config": {
        "operation": "--template・--assign を保存済みの引数と照合する",
        "when": "planning.run_roles_options（単独起動では利用者の引数）を確認できるとき",
        "effect": "違えば保存済みの引数で再実行する。一致するなら設定や指定を書き換えずに止まる。",
    },
    "request": {
        "operation": "依頼 JSON を execution.md 1 節の 5 項目だけで作り直す",
        "when": "依頼 JSON を読み込めないか、項目の形が合わないとき",
        "effect": "作り直した JSON で同じコマンドを再実行する。",
    },
    "revision": {
        "operation": "採用した commit と修正を保持する worktree を照合し、依頼を作り直す",
        "when": "issue-to-pr では implement_task.py isolate の worktree と採用 SHA、"
        "単独起動では修正を commit した worktree とその HEAD を確認できるとき",
        "effect": "照合した値で依頼を作り直し、同じコマンドを再実行する。",
    },
    "output_dir": {
        "operation": "作成できる場所に未使用の <role>-<n+1> を指定する",
        "when": "出力先が既にあるか、親が既存のディレクトリでないとき。"
        "roles.json があれば先にその run の結果を扱う（cleanup_roles.py を含む）。",
        "effect": "既存の出力を上書きせず、新しい出力先で再実行する。",
    },
    "prompt": {
        "operation": "選んだ役割の完全な prompt を入れて依頼を作り直す",
        "when": "選んだ役割の prompt が無いか空のとき",
        "effect": "不足を補った依頼で同じコマンドを再実行する。",
    },
    "fix_input": {
        "operation": "FIX_INPUT を execution.md に従い 7 項目で作り直す",
        "when": "依頼と同じ repository/from/to と確認済み一覧の verified_file を確認できるとき",
        "effect": "作り直した FIX_INPUT で同じコマンドを再実行する。",
    },
    "staging": {
        "operation": "独立した fix-check staging を作り直し、planning・出力先をその外に置く",
        "when": "planning または出力先が fix-check の review_dir の中にあるとき",
        "effect": "既存の記録を保全し、独立した staging で再実行する。",
    },
    "planning": {
        "operation": "SKILL.md 5 節の手順 5 の所定の planning を特定し、planning・.reservation・.recovery を照合する",
        "when": "写し違いなら参照先だけを直す。訂正できるのは自分の仮の planning（outcome: stopped、"
        "comment_id: null、pre_push_review なし）で、ガードを取り .reservation・.recovery・lock が無いことを"
        "ガード内で確認できたときだけ。新規作成は所定のパスに何も無いときだけ。",
        "effect": '訂正する場合は flock -n "$PLANNING_JSON.review-guard" <照合と訂正のコマンド> で、'
        "照合し直し、元の内容を <planning>.bak-<unix 秒> に保存し、同じパスで pr・reviewed_head を訂正する。"
        "ガードを外してから再実行する。別のファイルに枠を作らず、所有や未予約が不明なら変更しない。",
    },
    "checkout": {
        "operation": "監査できなかった各パスの所有を確かめる",
        "when": "この ROUND_DIR の先行の run の試行か、ほかのセッションの登録が動いている途中と確認できるとき",
        "effect": "自分の先行の run は cleanup_roles.py で片付けてから再実行する。"
        "ほかのセッションの登録が動いている途中なら、間をおいて 1 回だけ再実行する。所有が不明なら止まる。",
    },
    "environment": {
        "operation": "親の main worktree を確かめる",
        "when": "ワークスペースの親の main worktree とその Git データを確認できるとき",
        "effect": "ワークスペースの checkout から同じコマンドを再実行する。",
    },
}


def _prelaunch_operation(error: RefusalError, stage: Stage) -> dict[str, str] | None:
    cause = error["cause"]
    if cause == "request":
        check, _, _ = error["check"].partition(".")
        if check in {"owner", "release_stale_lock", "controller"}:
            return None  # An explicit operation accompanies each invalid CLI option.
        if check == "prompt" or stage == "prompt":
            return _PRELAUNCH_OPERATIONS["prompt"]
        if check == "revision" or stage == "revision":
            return _PRELAUNCH_OPERATIONS["revision"]
    return _PRELAUNCH_OPERATIONS.get(cause)


def refusal_output(
    error: Exception,
    progress: Progress,
    *,
    phase: str,
    output_dir: Path,
    planning_file: Path | None,
    recover_from: Path | None = None,
) -> dict[str, Any]:
    stage: Stage = progress.stage
    preserved: list[dict[str, str]] = []
    operations: list[dict[str, str]] = []
    errors: list[RefusalError]
    if isinstance(error, RoleRefusal):
        stage = error.stage
        errors = error.errors
        preserved.extend(error.preserved)
        for operation in error.operations:
            if operation not in operations:
                operations.append(operation)
    elif isinstance(error, CheckoutAuditError):
        stage = "checkout_audit"
        errors = [
            {"check": "checkout_audit", "location": finding.path, "message": finding.reason, "cause": "checkout"}
            for finding in error.findings
        ]
    else:
        review_setup = stage in {"planning", "reservation", "recovery", "reemission"}
        errors = [
            {
                "check": type(error).__name__,
                "location": str(planning_file) if review_setup and planning_file is not None else stage,
                "message": failure_reason(error),
                "cause": _INPUT_ERROR_CAUSES.get(stage, "environment")
                if isinstance(error, RoleInputError)
                else "environment",
            }
        ]
    untouched = progress.reservation == "untouched" and not progress.launched and progress.stale_lock is None

    def preserve(kind: str, path: Path) -> None:
        item = {"kind": kind, "path": str(path)}
        if item not in preserved and os.path.lexists(path):
            preserved.append(item)

    if planning_file is not None and (stage in {"planning", "reservation", "recovery", "reemission"} or not untouched):
        preserve("planning", planning_file)
        for suffix in ("reservation", "recovery", "review-lock", "reemission"):
            preserve(suffix, _sidecar(planning_file, suffix))
    if progress.stale_lock is not None:
        preserve("stale_lock", progress.stale_lock)
    if recover_from is not None and stage in {"planning", "reservation", "recovery"}:
        preserve("previous_output", recover_from)
    if progress.launched:
        preserve("output_dir", output_dir)
    elif (output_dir / "roles.json").is_file():
        preserve("previous_output", output_dir)
    if untouched:
        for item in errors:
            next_operation = _prelaunch_operation(item, stage)
            if next_operation is not None and next_operation not in operations:
                operations.append(dict(next_operation))
    return {
        "state": "refused",
        "stage": stage,
        "launched": progress.launched,
        "reservation": progress.reservation,
        "rejection": {
            "scope": "operation" if untouched else "recovery_required",
            "target": {
                "kind": "run_roles",
                "phase": phase,
                "output_dir": str(output_dir),
                "planning_file": str(planning_file) if planning_file is not None else None,
            },
            "errors": errors,
            "preserved": preserved,
            "next_operations": operations,
        },
    }


def main(argv: list[str] | None = None) -> int:
    effective = list(sys.argv[1:] if argv is None else argv)
    if effective[:1] == ["reemit-report"]:
        parser = argparse.ArgumentParser(description="Re-emit a saved self-review report (read-only).")
        parser.add_argument("--record", type=Path, required=True)
        parser.add_argument("--work-dir", type=Path, required=True)
        args = parser.parse_args(effective[1:])
        payload = reemit_report_payload(args.record, args.work_dir)
        print(json.dumps(payload, ensure_ascii=False))
        return 0 if payload.get("status") == "success" else 1
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--phase", choices=("implement", "self-review"), required=True)
    parser.add_argument("--request", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--planning-file", type=Path)
    parser.add_argument("--fix-input", type=Path)
    parser.add_argument("--recover-from", type=Path)
    parser.add_argument("--reemit-report-from", type=Path)
    parser.add_argument("--owner")
    parser.add_argument("--controller-runtime", help="司令塔のランタイム名。self の自己レビューでは必須")
    parser.add_argument("--release-stale-lock", action="store_true")
    parser.add_argument("--template", type=Path, default=ROOT / ".devcontainer/agent-runner.toml")
    parser.add_argument("--assign", action="append", default=[], metavar="ROLE=AGENT")
    args = parser.parse_args(effective)
    try:
        return _execute(args)
    finally:
        collect_review_dir(args.planning_file, args.phase)


def collect_review_dir(planning_file: Path | None, phase: str) -> None:
    """自己レビューの後にレビューディレクトリ（planning ファイルの親の親）を sweep する（Issue #835）。

    runner の子（レビュアー・修正確認）は収集しないので、その成果をここで取る。結果・終了コード・出力を変えず、
    例外を出さない。
    """
    if planning_file is None:
        return
    try:
        from tools.review_eval.capture import collect

        review_dir = planning_file.absolute().parent.parent
        collect(route="review-fix-planning", event="run_roles", review_dir=review_dir, context={"phase": phase})
    except Exception:  # noqa: BLE001 - 収集の失敗で役割の実行の結果を変えない
        return


def _assignments(entries: Sequence[str]) -> dict[str, list[str]]:
    assignments: dict[str, list[str]] = {}
    seen: set[str] = set()
    errors: list[RefusalError] = []
    for index, entry in enumerate(entries, start=1):
        role, separator, agent = entry.partition("=")
        location = f"--assign[{index}]"
        if not separator or not role or not agent or "=" in agent:
            errors.append(
                {"check": "assign.syntax", "location": location, "message": "expected ROLE=AGENT", "cause": "assign"}
            )
        if not separator or not role:
            continue
        if role not in {"implement", "self-review", "fix-check"}:
            errors.append(
                {"check": "assign.role", "location": location, "message": "unknown assignment role", "cause": "assign"}
            )
        elif role in seen:
            errors.append(
                {
                    "check": "assign.duplicate",
                    "location": f"{location}.{role}",
                    "message": "role is assigned more than once",
                    "cause": "assign",
                }
            )
        else:
            seen.add(role)
            assignments[role] = [agent]
    if errors:
        raise RoleRefusal("config", errors)
    return assignments


def _config_refusal(
    error: ConfigError | RoleInputError, template: Path, phase: str, assignments: Mapping[str, Sequence[str]]
) -> RoleRefusal:
    cause = _config_cause(template, phase) if assignments else "config"
    if isinstance(error, _ReviewAgentError):
        check, location, message = "config.review_agents", error.location, error.message
    else:
        check, message = type(error).__name__, failure_reason(error)
        location = "--assign " + "/".join(assignments) if cause == "assign" else str(template)
    errors: list[RefusalError] = [{"check": check, "location": location, "message": message, "cause": cause}]
    if assignments:
        errors.append(
            {
                "check": "config.without_assign",
                "location": str(template),
                "message": "--assign なしでは設定が通る" if cause == "assign" else "--assign なしでも設定が拒否される",
                "cause": cause,
            }
        )
    return RoleRefusal("config", errors)


def _validate_controller_options(
    config: Config, phase: str, controller_runtime: str | None, owner: str | None
) -> None:
    """self が自己レビューを実行するときだけ、司令塔が予約後の prepare まで進めることを確かめる。"""
    if phase != "self-review":
        return
    assignment = config.workflows["fix"].assignments.get("self-review")
    if assignment is None or "self" not in [*assignment.agents, *assignment.fallback]:
        return
    errors: list[RefusalError] = []
    operations: list[dict[str, str]] = []
    runtime_operation = {
        "operation": "self-review を外部の担当に割り当てるか、登録・対応を済ませる",
        "when": "workflows.fix の self-review に self を割り当てたままにできないとき",
        "effect": "self を残すなら、登録済みで自己レビューに対応する runtime を "
        "--controller-runtime に渡して再実行する。",
    }
    if controller_runtime is None:
        errors.append(
            {
                "check": "controller.runtime.required",
                "location": "--controller-runtime",
                "message": "--controller-runtime is required when self is assigned to self-review",
                "cause": "request",
            }
        )
        operations.append(runtime_operation)
    else:
        try:
            resolved = controllers.resolve(controller_runtime, None)
        except controllers.ControllerError as error:
            errors.append(
                {
                    "check": "controller.runtime.registered",
                    "location": "--controller-runtime",
                    "message": str(error),
                    "cause": "request",
                }
            )
            operations.append(runtime_operation)
        else:
            if not resolved["self_review"]:
                errors.append(
                    {
                        "check": "controller.runtime.self_review",
                        "location": "--controller-runtime",
                        "message": f"{controller_runtime} does not support controller self-review "
                        f"({controllers.REGISTRY})",
                        "cause": "request",
                    }
                )
                operations.append(runtime_operation)
    if owner is None:
        errors.append(
            {
                "check": "controller.owner",
                "location": "--owner",
                "message": "--owner is required when self is assigned to self-review",
                "cause": "request",
            }
        )
        operations.append(
            {
                "operation": "--owner に自分の ROUND_DIR を渡す",
                "when": "self が自己レビューを実行するとき",
                "effect": "予約の owner_id を記録し、prepare --self-review-planning の照合に進む。",
            }
        )
    if errors:
        raise RoleRefusal("controller", errors, operations=operations)


def _validate_reemit_options(args: argparse.Namespace) -> None:
    """--reemit-report-from と併用できない引数を、起動の前に拒否する。"""
    errors: list[RefusalError] = []
    if args.phase != "self-review":
        errors.append(
            _reemission_error("phase", Path("--phase"), "--reemit-report-from is only valid with --phase self-review")
        )
    if args.fix_input is not None:
        errors.append(
            _reemission_error("fix_input", Path("--fix-input"), "--reemit-report-from does not accept --fix-input")
        )
    if args.recover_from is not None:
        errors.append(
            _reemission_error(
                "recover_from", Path("--recover-from"), "--reemit-report-from does not accept --recover-from"
            )
        )
    if args.release_stale_lock:
        errors.append(
            _reemission_error(
                "release_stale_lock",
                Path("--release-stale-lock"),
                "--reemit-report-from does not accept --release-stale-lock",
            )
        )
    if args.planning_file is None:
        errors.append(
            _reemission_error("planning", Path("--planning-file"), "--reemit-report-from requires --planning-file")
        )
    if errors:
        raise RoleRefusal("reemission", errors)


def _execute(args: argparse.Namespace) -> int:
    progress = Progress()
    assignments: dict[str, list[str]] = {}

    def refusal(error: Exception) -> dict[str, Any]:
        return refusal_output(
            error,
            progress,
            phase=args.phase,
            output_dir=args.output_dir,
            planning_file=args.planning_file,
            recover_from=args.recover_from,
        )

    try:
        if args.reemit_report_from is not None:
            _validate_reemit_options(args)
        assignments = _assignments(args.assign)
        config = load_config(args.template, assignments=assignments or None, workflow="fix")
        _validate_controller_options(config, args.phase, args.controller_runtime, args.owner)
        if args.reemit_report_from is not None:
            assert args.planning_file is not None
            batch = reemit_report(
                config,
                args.request,
                args.output_dir,
                planning_file=args.planning_file,
                previous=args.reemit_report_from,
                owner=args.owner,
                progress=progress,
            )
        else:
            batch = run(
                config,
                args.phase,
                args.request,
                args.output_dir,
                planning_file=args.planning_file,
                fix_input=args.fix_input,
                recover_from=args.recover_from,
                owner=args.owner,
                release_stale_lock=args.release_stale_lock,
                progress=progress,
            )
        saved = read_json(batch.artifact_dir / "roles.json")
    except CheckoutAuditError as error:
        print(
            json.dumps(
                {
                    "state": "failed",
                    "category": "environment",
                    "checkout_audit": [finding.model_dump() for finding in error.findings],
                    "rejection": refusal(error)["rejection"],
                },
                ensure_ascii=False,
            )
        )
        return 1
    except (ConfigError, RunnerError, OSError, ValueError, findings.FindingsError) as error:
        reason = failure_reason(error)
        print(
            f"planning roles: input/config/run failed ({reason}); no verification success implied",
            file=sys.stderr,
        )
        if (
            progress.stage == "config"
            and isinstance(error, (ConfigError, RoleInputError))
            and not isinstance(error, RoleRefusal)
        ):
            error = _config_refusal(error, args.template, args.phase, assignments)
        print(json.dumps(refusal(error), ensure_ascii=False))
        return 2
    attachment = _json_object(saved["runner_attachment"])
    print(
        json.dumps(
            {
                "state": batch.state,
                "artifact_dir": str(batch.artifact_dir),
                "pending_self": list(saved["self_prompts"]),
                "outside_changes": batch.outside_changes,
                "unprotected_changes": batch.unprotected_changes,
                "checkout_audit": [finding.model_dump() for finding in batch.checkout_audit],
                "review_changes": saved["review_changes"],
                "rejection": saved["rejection"],
                "supplemented": _supplemented_output(saved["self_review"]),
                "runner_attachment": attachment.get("status") if attachment is not None else None,
            },
            ensure_ascii=False,
        )
    )
    return _run_exit_code(
        args.phase,
        batch,
        saved["self_review"],
        saved["review_changes"],
        reemission=args.reemit_report_from is not None,
        saved_fix_check=saved.get("saved_fix_check"),
    )


if __name__ == "__main__":
    raise SystemExit(main())
