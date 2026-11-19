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
    resolve_config_path,
    run_workflow,
)
from tools.agent_runner.adapters import Adapter, load_adapter  # noqa: E402
from tools.agent_runner.config import validate_config  # noqa: E402
from tools.agent_runner.models import BatchResult, CheckoutAudit, Result, Runtime  # noqa: E402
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


def _self_review_leftover_agy(result: Result, runtimes: Mapping[str, Runtime], data: RoleInput) -> list[Path]:
    """外部 self-review で失敗した agy 試行が残した未照合の成果。PR のレビューディレクトリを走査して見つける。

    fallback の実担当が agy でなくても先行する agy 試行の成果を見落とさない。payload が無い失敗（成果保存後に
    payload を出さず終了）でも取りこぼさないよう、payload のパスではなく PR のレビューディレクトリ候補を対象にする。
    成果を残さない失敗は空リストを返し、正常な fallback を妨げない。保存済み成果は変更・削除しない。
    """
    if not any(
        runtimes.get(attempt.agent_id) == "agy"
        and not (attempt.state == "success" and attempt.exit_code == 0)
        and attempt.stop_confirmed
        for attempt in result.attempts
    ):
        return []
    try:
        reviews_root = review_target.repository_reviews_root(review_target.default_parent_root(), data.pr.repository)
        directories = review_target.numbered_directories(reviews_root, data.pr.number)
    except review_target.TargetError, WorkspaceError:
        return []
    leftover: list[Path] = []
    for directory in directories:
        for path in review_identity.failed_agy_artifacts(result, runtimes=runtimes, review_dir=directory):
            if path not in leftover:
                leftover.append(path)
    return leftover


def _validate_self_review(
    batch: BatchResult, selected: Config, data: RoleInput
) -> tuple[BatchResult, list[dict[str, Any]]]:
    """caller が結果を受け取る前に、外部 self-review の agy 成果を照合する（after_run の attach だけに頼らない）。

    必須照合の失敗は返却 batch の状態に反映し、成功を偽らない。他 runtime と self の既存の扱いは変えない。
    失敗の理由は roles.json に残す。保存済み成果は改変・削除しない。
    """
    errors: list[dict[str, Any]] = []
    results: list[Result] = []
    runtimes: dict[str, Runtime] = {name: agent.runtime for name, agent in selected.agents.items()}
    for result in batch.results:
        if result.role == "self-review" and result.state == "success":
            runtime = runtimes[result.actual_agent]
            try:
                # 実担当が agy でなくても、同じ実行で失敗した agy 試行が残した未照合の成果は受け入れない
                leftover = _self_review_leftover_agy(result, runtimes, data)
                if leftover:
                    names = ", ".join(path.name for path in leftover)
                    raise ValueError(f"failed agy attempt left unvalidated artifacts: {names}")
                if runtime == "agy":
                    payload = result.attempts[-1].payload if result.attempts else None
                    if not isinstance(payload, dict):
                        raise ValueError("self-review payload is not a success object")
                    reviews_root = review_target.repository_reviews_root(
                        review_target.default_parent_root(), data.pr.repository
                    )
                    review_dir = review_identity.self_review_dir(
                        payload, reviews_root=reviews_root, pr_number=data.pr.number
                    )
                    review_identity.validate_result(
                        result,
                        runtime=runtime,
                        repository=data.pr.repository,
                        pr_number=data.pr.number,
                        pr_head=data.source_head,
                        reviewed_head=data.revision,
                        review_dir=review_dir,
                    )
            except (ValueError, review_target.TargetError, WorkspaceError) as error:
                errors.append(
                    {"request_id": result.request_id, "actual_agent": result.actual_agent, "reason": str(error)}
                )
                result = result.model_copy(update={"state": "invalid_result"})
        results.append(result)
    if not errors:
        return batch, errors
    successful = sum(item.state in {"success", "self"} for item in results)
    state = (
        "self"
        if all(item.state == "self" for item in results)
        else ("success" if successful == len(results) else "partial_success" if successful else "failed")
    )
    return batch.model_copy(update={"results": results, "state": state}), errors


def _attach_self_review_runner(batch: BatchResult, errors: Sequence[Mapping[str, Any]]) -> dict[str, Any] | None:
    """受理した外部 self-review の同じ attempt の runner 観測を pr-review の実行記録へ追記する。

    受け入れは返却前の照合で決まっており、attach は受け入れ条件の代用ではない。追記の失敗で受理は覆らない
    （観測の無い記録は再利用の照合で止まる）。却下した成果には追記せず、再利用の根拠を与えない。
    """
    rejected = {error["request_id"] for error in errors}
    results = [
        item
        for item in batch.results
        if item.role == "self-review" and item.state == "success" and item.request_id not in rejected
    ]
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
        adapter_loader=adapter_loader,
        write_exceptions=exceptions,
    )
    identity_errors: list[dict[str, Any]] = []
    attachment: dict[str, Any] | None = None
    if phase == "self-review":
        batch, identity_errors = _validate_self_review(batch, selected, data)
        attachment = _attach_self_review_runner(batch, identity_errors)
    stopped = all(attempt.stop_confirmed for result in batch.results for attempt in result.attempts)
    changes = (
        verifier.review_changes(Path(context["request"]["review_dir"]), context["review_snapshot"])
        if context is not None and stopped
        else None
    )
    self_prompts = {result.role: role_prompts[result.role] for result in batch.results if result.state == "self"}
    summary = {
        "request": data.model_dump(),
        "batch": batch.model_dump(mode="json"),
        "self_prompts": self_prompts,
        "review_changes": changes,
        "recovery": str(recovery) if recovery is not None else None,
        "review_identity": identity_errors,
        "runner_attachment": attachment,
    }
    (batch.artifact_dir / "roles.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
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
    parser.add_argument("--config", type=Path)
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
        personal = args.config
        if personal is None:
            candidate = resolve_config_path()
            personal = candidate if candidate.exists() else None
        config = load_config(args.template, personal, assignments=assignments or None, workflow="fix")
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
            },
            ensure_ascii=False,
        )
    )
    collected = all(
        result.state in {"self", "success"} and all(attempt.stop_confirmed for attempt in result.attempts)
        for result in batch.results
    )
    return (
        0
        if collected and not batch.outside_changes and (args.phase == "implement" or saved["review_changes"] == [])
        else 1
    )


if __name__ == "__main__":
    raise SystemExit(main())
