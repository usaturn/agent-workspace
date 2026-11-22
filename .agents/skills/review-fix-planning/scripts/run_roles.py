"""設定の修正役割、または一度だけのPR全体レビューと修正確認を実行する。

successは応答の回収であり修正の合格ではない。selfは返された依頼を司令塔が実行する。
fix-checkの成果は既存review-verify dispatcherのacceptで別途検査して受け取る。
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
from collections.abc import Callable, Mapping, Sequence
from contextvars import ContextVar
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast

from pydantic import BaseModel, ConfigDict, ValidationError, field_validator

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT))

from tools.agent_runner import (  # noqa: E402
    Assignment,
    Config,
    ConfigError,
    RunnerError,
    Workflow,
    load_config,
    run_workflow,
)
from tools.agent_runner.adapters import Adapter, AdapterContext, AdapterOutcome, LaunchSpec, load_adapter  # noqa: E402
from tools.agent_runner.config import validate_config  # noqa: E402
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
    spec.loader.exec_module(module)
    return module


verifier = load_module("planning_fix_dispatch", ROOT / ".agents/skills/review-verify/scripts/dispatch.py")
findings = verifier.load_review_findings()
review_target = load_module("planning_review_target", ROOT / ".agents/scripts/review_target.py")
review_entry = load_module("planning_review_run", ROOT / ".agents/skills/pr-review/scripts/review_run.py")
review_identity = load_module("planning_review_identity", ROOT / ".agents/skills/pr-review/scripts/review_identity.py")

RESERVATION_SCHEMA = "review-fix-planning/self-review-reservation/v1"
RECOVERY_SCHEMA = "review-fix-planning/self-review-recovery/v1"


class RoleInputError(ValueError):
    """run_roles自身の入力の誤り。文は値・パスを含まない固定の文で、stderrにそのまま出す。"""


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
        raise RoleInputError(
            f"{'/'.join(rejected)} cannot be assigned to a codex runtime agent (primary or fallback): codex runs "
            "writes=false roles in its read-only sandbox, where uv and the pr-review/review-verify helpers cannot "
            "write their cache, temporary or output files"
        )
    unsupported = {
        role: _prepare_unsupported_agents(config, workflow, role) for role in roles if role in PREPARE_REVIEW_ROLES
    }
    rejected = [role for role, agents in unsupported.items() if agents]
    if rejected:
        detail = "; ".join(f"{role}: {', '.join(unsupported[role])}" for role in rejected)
        raise RoleInputError(
            f"{'/'.join(rejected)} cannot be assigned to an agent whose runtime is outside pr-review prepare "
            f"support (primary or fallback): {detail}. The review helper would stop after the run started or the "
            "one-time reservation was consumed"
        )


def read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        raise RoleInputError("invalid JSON input") from None


def _require_planning_path(path: Path) -> None:
    if not path.is_absolute() or path.is_symlink():
        raise RoleInputError("planning_file must be absolute and not a symlink")
    if not path.is_file():
        raise RoleInputError(
            "planning_file must be an existing file; create the provisional v2 planning before launching"
        )


def _planning_document(path: Path) -> dict[str, Any]:
    try:
        planning = findings.validate_document(read_json(path))
    except findings.FindingsError:
        planning = None
    if planning is None or planning.get("schema") != "review-findings/v2" or planning.get("kind") != "planning":
        raise RoleInputError("planning_file must be a complete v2 planning document")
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


def _link_evidence(path: Path, record: Mapping[str, Any], *, prefix: str, exists_reason: str) -> None:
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
        os.link(temporary, path)
    except FileExistsError:
        raise RoleInputError(exists_reason) from None
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def reserve_review(path: Path, data: RoleInput, output_dir: Path, *, assignments: Mapping[str, Assignment]) -> None:
    """失敗も一度として残す。slotを戻す・別HEADで上限をリセットする操作はない。

    同じロックの中で、planning の書き換えが成功した後に予約の証跡を置く。間で落ちたときは
    「予約あり・証跡なし」になり、--recover-from は証跡の検査で止まる（証跡を先に置くと、
    予約が無いのに予約も復旧もできない状態が残る）。
    """
    _require_planning_path(path)
    reservation = path.with_name(path.name + ".reservation")
    lock = path.with_suffix(path.suffix + ".review-lock")
    try:
        fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        raise RoleInputError("planning review is locked") from None
    identity = os.fstat(fd)
    temporary: Path | None = None
    try:
        if os.path.lexists(reservation):
            raise RoleInputError("self-review reservation evidence already exists; a reservation is never released")
        before = path.read_bytes()
        planning = _planning_document(path)
        if planning["pr"] != data.pr.model_dump() or planning["reviewed_head"] != data.source_head:
            raise RoleInputError("planning PR/source_head mismatch")
        if any(activity["stage"] == "pre_push_review" for activity in planning["activities"]):
            raise RoleInputError(
                "self-review already reserved; only run_roles.py reserves it and a reservation is never released"
            )
        planning["activities"].append(
            {"stage": "pre_push_review", "actor": planning["planner"], "seconds": None, "waiting_seconds": None}
        )
        findings.validate_document(planning)
        written = (json.dumps(planning, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
        with tempfile.NamedTemporaryFile(
            mode="wb", dir=path.parent, prefix=".review-reserve-", delete=False
        ) as stream:
            temporary = Path(stream.name)
            stream.write(written)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        temporary = None
        _link_evidence(
            reservation,
            {
                "schema": RESERVATION_SCHEMA,
                "pr": data.pr.model_dump(),
                "source_head": data.source_head,
                "revision": data.revision,
                "output_dir": str(output_dir.absolute()),
                "planning_sha256_before": hashlib.sha256(before).hexdigest(),
                "planning_sha256_after": hashlib.sha256(written).hexdigest(),
                "assignments": _assignment_record(assignments),
                "reserved_at": datetime.now(UTC).isoformat(),
            },
            prefix=".review-reservation-",
            exists_reason="self-review reservation evidence already exists; a reservation is never released",
        )
    finally:
        os.close(fd)
        if temporary is not None:
            temporary.unlink(missing_ok=True)
        try:
            current = lock.lstat()
        except FileNotFoundError:
            current = None
        if current is not None and (current.st_dev, current.st_ino) == (identity.st_dev, identity.st_ino):
            lock.unlink()


def _has_blocking_audit(raw: object) -> bool:
    """前回の batch の checkout_audit に受け取りを止める所見があるか。読めない記録は止める側にする。"""
    if not isinstance(raw, list):
        return True
    try:
        return any(blocks_acceptance(CheckoutAudit.model_validate(item)) for item in cast(list[object], raw))
    except ValidationError:
        return True


def _recover_review(
    planning_file: Path,
    data: RoleInput,
    output_dir: Path,
    recover_from: Path,
    assignments: Mapping[str, Assignment],
) -> Path:
    """予約の証跡と前回の出力先から未実施と判定し、予約の代わりに復旧の記録を 1 回だけ残す。

    判定のどれかに当たれば何も書かずに止まる。記録は os.link で置くので、2 回目の復旧は
    既にある記録で失敗する（上限を守る側に倒れる）。planning は書き換えない。
    """
    _require_planning_path(planning_file)
    if output_dir.absolute() == recover_from.absolute():
        raise RoleInputError("--recover-from must name the failed run's output directory, not the new one")
    planning = _planning_document(planning_file)
    reserved = [activity for activity in planning["activities"] if activity["stage"] == "pre_push_review"]
    if len(reserved) != 1:
        raise RoleInputError("recovery requires exactly one pre_push_review reservation in planning_file")
    reservation_path = planning_file.with_name(planning_file.name + ".reservation")
    if not reservation_path.is_file():
        raise RoleInputError("recovery requires the reservation evidence; records without it are not recovered")
    evidence = _json_object(read_json(reservation_path))
    if (
        evidence is None
        or evidence.get("schema") != RESERVATION_SCHEMA
        or evidence.get("pr") != data.pr.model_dump()
        or evidence.get("source_head") != data.source_head
        or evidence.get("revision") != data.revision
        or evidence.get("output_dir") != str(recover_from.absolute())
        or evidence.get("assignments") != _assignment_record(assignments)
    ):
        raise RoleInputError("reservation evidence does not match this run; recovery is refused")
    if hashlib.sha256(planning_file.read_bytes()).hexdigest() != evidence.get("planning_sha256_after"):
        raise RoleInputError("planning_file changed after the reservation; recovery is refused")
    recovery_path = planning_file.with_name(planning_file.name + ".recovery")
    if os.path.lexists(recovery_path):
        raise RoleInputError("a recovery record already exists; recovery is allowed only once per planning_file")
    if any(recover_from.glob("*/attempt-*")):
        raise RoleInputError("the previous run launched a reviewer; recovery is refused")
    roles_bytes: bytes | None = None
    previous_roles: dict[str, Any] | None = None
    roles_path = recover_from / "roles.json"
    if roles_path.exists():
        try:
            roles_bytes = roles_path.read_bytes()
            document = json.loads(roles_bytes)
        except OSError, ValueError:
            raise RoleInputError("the previous roles.json cannot be read; recovery is refused") from None
        if not isinstance(document, dict):
            raise RoleInputError("the previous roles.json cannot be read; recovery is refused")
        previous_roles = cast(dict[str, Any], document)
        previous_request = _json_object(previous_roles.get("request"))
        previous_batch = _json_object(previous_roles.get("batch"))
        if (
            previous_request is None
            or previous_batch is None
            or previous_request.get("pr") != data.pr.model_dump()
            or previous_request.get("source_head") != data.source_head
            or previous_request.get("revision") != data.revision
            or previous_roles.get("review_changes") != []
            or previous_batch.get("outside_changes") != []
            or _has_blocking_audit(previous_batch.get("checkout_audit"))
        ):
            raise RoleInputError(
                "the previous roles.json does not describe an unperformed review; recovery is refused"
            )
        if not _all_attempts_stopped(previous_batch.get("results")):
            raise RoleInputError("the previous run has an attempt whose stop is not confirmed; recovery is refused")
    pending_self: list[str] | None = None
    if previous_roles is not None:
        self_prompts = _json_object(previous_roles.get("self_prompts"))
        if self_prompts is not None:
            pending_self = list(self_prompts)
    _link_evidence(
        recovery_path,
        {
            "schema": RECOVERY_SCHEMA,
            "pr": data.pr.model_dump(),
            "source_head": data.source_head,
            "revision": data.revision,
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
        exists_reason="a recovery record already exists; recovery is allowed only once per planning_file",
    )
    return recovery_path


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
    return tuple(lines)


def fix_context(request: Mapping[str, Any], data: RoleInput, config: Config) -> dict[str, Any]:
    fixed = verifier.FixInput.model_validate(request)
    if (
        Path(fixed.repository).resolve() != Path(data.repository).resolve()
        or fixed.from_ != data.source_head
        or fixed.to != data.revision
    ):
        raise RoleInputError("fix_input repository/from/to mismatch")
    try:
        verified: dict[str, Any] = findings.validate_document(read_json(Path(fixed.verified_file)))
    except findings.FindingsError:
        raise RoleInputError("verified_file must be a valid review-findings document") from None
    if verified["kind"] != "verified":
        raise RoleInputError("verified_file must contain a verified document")
    if verified["pr"] != data.pr.model_dump() or verified["reviewed_head"] != data.source_head:
        raise RoleInputError("verified_file PR/source_head mismatch")
    review_dir = Path(fixed.review_dir)
    verifier.check_review_directories(review_dir)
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
    def __init__(self, inner: Adapter) -> None:
        self._inner = inner
        self.capabilities = inner.capabilities

    def prepare(self, context: AdapterContext) -> LaunchSpec:
        return self._inner.prepare(context)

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


def _recovery_target(result: Result, runtime: Runtime, outside_changes: Sequence[str]) -> Attempt | None:
    """回収対象は、停止済みで報告だけを失った最後の試行に限る。"""
    attempt = result.attempts[-1] if result.attempts else None
    recoverable = {"response_failed", "invalid_result", "missing_result"}
    if (
        attempt is None
        or runtime == "agy"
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
        Request.model_validate_json(attempt.request_path.read_bytes())
    except OSError, ValueError:
        return None
    return attempt


def _receive_self_review(
    result: Result,
    runtime: Runtime,
    data: RoleInput,
    planning_file: Path,
    outside_changes: Sequence[str],
    sensitive_paths: set[Path],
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
                target = _recovery_target(result, runtime, outside_changes)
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
        leftover: set[Path] = set()
        for directory in directories:
            leftover.update(review_identity.stopped_failed_artifacts(result, review_dir=directory, verified=verified))
        if leftover:
            names = ", ".join(path.name for path in sorted(leftover))
            problem("artifacts", "preserved", f"停止確認済みの試行が未照合の成果を残している: {names}")
            preserved.update(leftover)

        if not problems and target is not None and supplement is not None and review_dir is not None:
            if runtime == "agy":
                checked = result
                if isinstance(last_payload, dict) and any(item.field == "status" for item in supplement.fields):
                    filled = target.model_copy(
                        update={"payload": {**last_payload, "status": supplement.payload["status"]}}
                    )
                    checked = result.model_copy(update={"attempts": [*result.attempts[:-1], filled]})
                review_identity.validate_result(
                    checked,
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


def _run_exit_code(
    phase: str, batch: BatchResult, self_review: Sequence[Mapping[str, Any]], review_changes: list[str] | None
) -> int:
    accepted = _accepted_self_review_ids(self_review)
    collected = all(
        result.state in {"self", "success"} or _is_accepted_self_review(result, accepted) for result in batch.results
    )
    if (
        collected
        and _attempts_stopped(batch)
        and not batch.outside_changes
        and (phase == "implement" or review_changes == [])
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


def _rejection_operations(
    phase: str,
    batch: BatchResult,
    review_changes: list[str] | None,
    *,
    has_attempt_commit: bool,
    has_sensitive_paths: bool,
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
) -> dict[str, Any] | None:
    if _run_exit_code(phase, batch, self_review, review_changes) != 1:
        return None

    errors: list[dict[str, Any]] = []
    preserved: list[dict[str, str]] = []
    sensitive_paths: set[Path] = set()
    accepted = _accepted_self_review_ids(self_review)
    for result in batch.results:
        location = f"{result.role}:{result.request_id}"
        review_accepted = _is_accepted_self_review(result, accepted)
        failed = result.state not in {"self", "success"}
        if failed and not review_accepted:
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
            if attempt_failed and not review_accepted:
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
            has_attempt_commit=any(item["kind"] == "attempt_commit" for item in preserved),
            has_sensitive_paths=bool(sensitive_paths),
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


def run(
    config: Config,
    phase: str,
    request: Mapping[str, Any],
    output_dir: Path,
    *,
    planning_file: Path | None = None,
    fix_input: Mapping[str, Any] | None = None,
    recover_from: Path | None = None,
    adapter_loader: Callable[[str], Adapter] = load_adapter,
) -> BatchResult:
    if recover_from is not None and phase != "self-review":
        raise RoleInputError("--recover-from is only valid with --phase self-review")
    selected = project(config, phase)
    if phase == "self-review":
        reject_review_agents(selected, "fix", ("self-review", "fix-check"))
    data = RoleInput.model_validate(request)
    repository = Path(data.repository)
    try:
        for revision in (data.source_head, data.revision):
            if resolve_revision(repository, revision) != revision:
                raise RoleInputError("revision is not a commit")
        head = resolve_revision(repository)
    except WorkspaceError:
        raise RoleInputError("repository/revisions cannot be resolved") from None
    # runner は渡された checkout と main worktree を保護する。修正を commit する worktree を渡させる（#756）
    if head != data.revision:
        raise RoleInputError(
            "repository must be the checkout whose HEAD is revision: the worktree holding the fixes, "
            "which the runner protects together with the main worktree"
        )
    if output_dir.exists() or output_dir.is_symlink():
        raise RoleInputError("output directory must be new")
    role_prompts: dict[str, str] = {}
    for role in selected.workflows["fix"].assignments:
        if not data.prompt.get(role, "").strip():
            raise RoleInputError("each selected role needs a complete prompt")
        role_prompts[role] = data.prompt[role]
    require_auditable_checkouts(repository)
    # 1 回枠の予約より前に求める。求められなければ枠を消費せずに止まる
    exceptions = write_exceptions(selected, data) if phase == "self-review" else ()
    context = None
    recovery: Path | None = None
    if phase == "self-review":
        if planning_file is None or fix_input is None:
            raise RoleInputError("self-review requires planning_file and fix_input")
        context = fix_context(fix_input, data, selected)
        # 予約・復旧の記録の前に止める（#891）。planning も出力先も fix-check の review_dir の外に置く
        review_root = Path(context["request"]["review_dir"]).resolve()
        if any(
            candidate == review_root or review_root in candidate.parents
            for candidate in (planning_file.resolve(), output_dir.absolute().resolve())
        ):
            raise RoleInputError(
                "planning_file and output_dir must be outside the fix-check review_dir; "
                "create an independent fix-check staging (references/execution.md)"
            )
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
        if recover_from is not None:
            recovery = _recover_review(
                planning_file, data, output_dir, recover_from, selected.workflows["fix"].assignments
            )
        else:
            reserve_review(planning_file, data, output_dir, assignments=selected.workflows["fix"].assignments)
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
    batch = run_workflow(
        selected,
        "fix",
        prompt,
        repository,
        revision=data.revision,
        concurrency=1 if phase == "implement" else 2,
        output_dir=output_dir,
        adapter_loader=(lambda runtime: _RoleAwareAdapter(adapter_loader(runtime)))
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
    roles_path = batch.artifact_dir / "roles.json"
    rejection = _rejection(phase, batch, data, self_review, changes, roles_path)
    if rejection is not None and changes and context is not None:
        rejection["preserved"].append({"kind": "review_staging", "path": context["request"]["review_dir"]})
    summary = {
        "request": data.model_dump(),
        "batch": batch.model_dump(mode="json"),
        "self_prompts": self_prompts,
        "review_changes": changes,
        "recovery": str(recovery) if recovery is not None else None,
        "review_identity": identity_errors,
        "self_review": self_review,
        "runner_attachment": attachment,
        "rejection": rejection,
    }
    roles_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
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
        if state == "self":
            receipt["prompt"] = role_prompts["fix-check"]
        (receipt_dir / "dispatch.json").write_text(
            json.dumps(receipt, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    return batch


def failure_reason(error: Exception) -> str:
    """stderrに出す失敗の理由。RoleInputErrorは固定の文、それ以外は分類だけ。

    loopのstartも、ここで拒否する設定を同じ理由で止める（#675）。
    """
    return str(error) if isinstance(error, RoleInputError) else verifier.failure_category(error)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--phase", choices=("implement", "self-review"), required=True)
    parser.add_argument("--request", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--planning-file", type=Path)
    parser.add_argument("--fix-input", type=Path)
    parser.add_argument("--recover-from", type=Path)
    parser.add_argument("--template", type=Path, default=ROOT / ".devcontainer/agent-runner.toml")
    parser.add_argument("--assign", action="append", default=[], metavar="ROLE=AGENT")
    args = parser.parse_args(argv)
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


def _execute(args: argparse.Namespace) -> int:
    try:
        assignments: dict[str, list[str]] = {}
        for entry in args.assign:
            role, separator, agent = entry.partition("=")
            if (
                not separator
                or role not in {"implement", "self-review", "fix-check"}
                or not agent
                or role in assignments
            ):
                raise RoleInputError("invalid role assignment")
            assignments[role] = [agent]
        config = load_config(args.template, assignments=assignments or None, workflow="fix")
        batch = run(
            config,
            args.phase,
            read_json(args.request),
            args.output_dir,
            planning_file=args.planning_file,
            fix_input=read_json(args.fix_input) if args.fix_input else None,
            recover_from=args.recover_from,
        )
        saved = read_json(batch.artifact_dir / "roles.json")
    except CheckoutAuditError as error:
        print(
            json.dumps(
                {
                    "state": "failed",
                    "category": "environment",
                    "checkout_audit": [finding.model_dump() for finding in error.findings],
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
    return _run_exit_code(args.phase, batch, saved["self_review"], saved["review_changes"])


if __name__ == "__main__":
    raise SystemExit(main())
