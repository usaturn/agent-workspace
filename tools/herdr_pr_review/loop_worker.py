"""Private, request-bound completion helpers used by PR-loop agents.

Run with ``python -m tools.herdr_pr_review.loop_worker --help``. Requests are
accepted only while their exact hash is listed in the active run ledger and the
matching PR-owner token is still present.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import uuid
from collections.abc import Sequence
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal, cast

from pydantic import Field, ValidationError, field_validator, model_validator

from tools.herdr_pr_review import loop_artifacts
from tools.herdr_pr_review.loop_artifacts import (
    ArtifactError,
    ArtifactReference,
    load_result,
    save_plan_spec,
    save_result,
    sha256_file,
    validate_plan_artifacts,
)
from tools.herdr_pr_review.loop_git import GitAdapterError, GitPrAdapter
from tools.herdr_pr_review.loop_models import (
    CleanupStatus,
    Disposition,
    EffectiveLoopSettings,
    ExecutionStatus,
    ImplementationResult,
    LoopContext,
    LoopPhase,
    LoopPlan,
    PlanFinding,
    PlanStatus,
    ReviewFinding,
    ReviewManifest,
    ReviewReceipt,
    ReviewStatus,
    apply_hold_action,
    one_line_detail,
)
from tools.herdr_pr_review.loop_store import LoopRunRecord
from tools.herdr_pr_review.models import Repository, StrictModel


class WorkerRequestError(RuntimeError):
    """A worker request is stale, malformed, or not authorized by the active ledger."""


class WorkerOperationError(RuntimeError):
    """A valid current worker request could not be completed safely."""


class WorkerRequest(StrictModel):
    """Versioned controller instruction bound to one run, phase, head, and agent slot."""

    schema_version: Literal[1] = 1
    request_id: str = Field(min_length=1)
    slot_id: str = Field(min_length=1)
    role: Literal["reviewer", "planner", "executor"]
    context: LoopContext
    source_root: Path
    main_root: Path
    repository_root: Path
    result_path: Path
    input_path: Path
    manifest_reference: ArtifactReference | None = None
    plan_reference: ArtifactReference | None = None
    settings: EffectiveLoopSettings | None = None
    adopted_finding_ids: tuple[str, ...] = ()
    worktree: Path | None = None

    @field_validator("request_id", "slot_id")
    @classmethod
    def _check_safe_identifier(cls, value: str) -> str:
        if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}", value) is None:
            raise ValueError("worker request and slot IDs must be safe path-free identifiers")
        return value

    @model_validator(mode="after")
    def _check_request(self) -> WorkerRequest:
        expected = {"reviewer": LoopPhase.REVIEW, "planner": LoopPhase.PLAN, "executor": LoopPhase.IMPLEMENT}
        if self.context.phase is not expected[self.role]:
            raise ValueError("worker role does not match requested phase")
        if (
            not self.source_root.is_absolute()
            or not self.main_root.is_absolute()
            or not self.repository_root.is_absolute()
        ):
            raise ValueError("worker roots must be absolute")
        for path in (self.result_path, self.input_path):
            if path.is_absolute() or not path.parts or any(part in {".", ".."} for part in path.parts):
                raise ValueError("worker artifact paths must be normalized and session-relative")
        if self.role == "planner" and (self.manifest_reference is None or self.settings is None):
            raise ValueError("planning request requires its review manifest and effective settings")
        if self.role == "executor":
            if (
                self.worktree is None
                or not self.worktree.is_absolute()
                or self.plan_reference is None
                or self.manifest_reference is None
                or self.settings is None
                or not self.adopted_finding_ids
            ):
                raise ValueError(
                    "implementation request requires a plan reference, manifest and effective settings, "
                    "worktree, and adopted finding IDs"
                )
            if len(self.adopted_finding_ids) != len(set(self.adopted_finding_ids)):
                raise ValueError("implementation request has duplicate adopted finding IDs")
        return self


class ReviewWorkerResult(StrictModel):
    """Typed result from one fresh review slot, including save and cleanup evidence."""

    schema_version: Literal[1] = 1
    request_id: str
    context: LoopContext
    slot_id: str
    status: ReviewStatus
    receipt: ReviewReceipt | None = None
    findings: tuple[ReviewFinding, ...] = ()
    raw_findings_path: Path | None = None
    raw_findings_sha256: str | None = None
    detail: str = ""

    @field_validator("raw_findings_path")
    @classmethod
    def _check_raw_findings_path(cls, value: Path | None) -> Path | None:
        if value is None:
            return None
        if (
            value.is_absolute()
            or not value.parts
            or any(part in {"", ".", ".."} for part in value.parts)
            or value.parts[:2] != ("tmp", "agents")
        ):
            raise ValueError("raw findings path must be under the canonical tmp/agents area")
        return value

    @field_validator("raw_findings_sha256")
    @classmethod
    def _check_raw_findings_digest(cls, value: str | None) -> str | None:
        if value is not None and re.fullmatch(r"[0-9a-f]{64}", value) is None:
            raise ValueError("raw findings hash must be a lowercase SHA-256 digest")
        return value

    @model_validator(mode="after")
    def _check_result(self) -> ReviewWorkerResult:
        if self.context.phase is not LoopPhase.REVIEW:
            raise ValueError("review worker result context must be review")
        if self.status is ReviewStatus.COMPLETED:
            if self.receipt is None or self.receipt.status is not ReviewStatus.COMPLETED:
                raise ValueError("completed review result requires a completed receipt")
            if self.receipt.context != self.context or self.receipt.slot_id != self.slot_id:
                raise ValueError("review receipt does not match the current request")
            if self.raw_findings_path is None or self.raw_findings_path.is_absolute():
                raise ValueError("completed review result requires a main-root-relative findings sidecar")
            if self.raw_findings_sha256 is None:
                raise ValueError("completed review result requires the raw findings content hash")
            if any(finding.source != self.receipt.review_id for finding in self.findings):
                raise ValueError("review findings do not identify their current receipt")
        return self


class WorkerFailure(StrictModel):
    """Persisted failure result for a valid current request; it is never completion evidence."""

    schema_version: Literal[1] = 1
    request_id: str
    slot_id: str
    context: LoopContext
    detail: str = Field(min_length=1)


def _run(argv: Sequence[str], *, cwd: Path) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(
            list(argv),
            cwd=cwd,
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            shell=False,
            stdin=subprocess.DEVNULL,
        )
    except OSError as error:
        raise WorkerOperationError(f"could not execute {Path(argv[0]).name}") from error


def _git(root: Path, *args: str) -> str:
    result = _run(["git", "-C", str(root), *args], cwd=root)
    if result.returncode:
        raise WorkerRequestError("repository metadata could not be verified")
    return result.stdout.strip()


def _module_source_root() -> Path:
    module_dir = Path(__file__).resolve().parent
    return Path(_git(module_dir, "rev-parse", "--show-toplevel")).resolve(strict=True)


def _canonical_main_root() -> Path:
    return loop_artifacts._source_primary_worktree()  # pyright: ignore[reportPrivateUsage]


def _is_target_origin(origin: str, repository: Repository) -> bool:
    value = origin.strip().lower().removesuffix(".git").rstrip("/")
    accepted = {
        f"https://github.com/{repository.value}",
        f"http://github.com/{repository.value}",
        f"ssh://git@github.com/{repository.value}",
        f"git@github.com:{repository.value}",
    }
    return value in accepted


def _request_session(request_path: Path, main_root: Path) -> tuple[Path, Path]:
    if not request_path.is_absolute() or request_path.is_symlink():
        raise WorkerRequestError("worker request path must be an absolute regular file")
    try:
        resolved_root = main_root.resolve(strict=True)
        resolved_path = request_path.resolve(strict=True)
        session_dir = resolved_path.parent.parent
        session_dir.relative_to((resolved_root / "tmp" / "agents").resolve(strict=True))
    except (OSError, ValueError) as error:
        raise WorkerRequestError("worker request is outside the canonical main-root session directory") from error
    if resolved_path.parent.name != "requests" or not resolved_path.is_file():
        raise WorkerRequestError("worker request is not a regular request file")
    return session_dir, resolved_path


def _read_json(path: Path, *, require_version: bool = True) -> object:
    try:
        payload: object = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise WorkerRequestError("worker JSON is missing or invalid") from error
    if not isinstance(payload, dict):
        raise WorkerRequestError("worker JSON root must be an object")
    mapping = cast(dict[str, object], payload)
    if require_version and mapping.get("schema_version") != 1:
        raise WorkerRequestError("worker JSON schema_version is missing or unsupported")
    return mapping


def _owner_path(main_root: Path, target_repository: Repository, pr_number: int) -> Path:
    key = hashlib.sha256(f"{target_repository.value}#{pr_number}".encode()).hexdigest()
    return main_root / ".git" / "herdr-pr-review" / "locks" / f"{key}.owner.json"


def load_current_request(request_path: Path, *, main_root: Path) -> WorkerRequest:
    """Load only the exact, current request whose run and owner token remain active."""
    try:
        canonical_root = _canonical_main_root().resolve(strict=True)
        requested_root = main_root.resolve(strict=True)
    except (OSError, WorkerRequestError) as error:
        raise WorkerRequestError("canonical parent main root could not be verified") from error
    if canonical_root != requested_root:
        raise WorkerRequestError("main root does not match the module source's canonical parent checkout")
    session_dir, resolved_request = _request_session(request_path, requested_root)
    payload = _read_json(resolved_request)
    mapping = cast(dict[str, object], payload)
    raw_context = mapping.get("context")
    if not isinstance(raw_context, dict) or cast(dict[str, object], raw_context).get("schema_version") != 1:
        raise WorkerRequestError("worker request context schema_version is missing or unsupported")
    try:
        request = WorkerRequest.model_validate(mapping)
    except (ValidationError, ValueError, TypeError) as error:
        raise WorkerRequestError("worker request does not match the supported schema") from error
    if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}", request.context.run_id) is None:
        raise WorkerRequestError("worker request run ID is not safe")
    if request.main_root.resolve(strict=True) != requested_root:
        raise WorkerRequestError("worker request main root does not match the canonical checkout")
    if request.source_root.resolve(strict=True) != _module_source_root():
        raise WorkerRequestError("worker request source root does not match the executing module checkout")
    expected_repository_root = (
        requested_root if request.context.repository is Repository.PARENT else requested_root / "public"
    )
    try:
        if request.repository_root.resolve(strict=True) != expected_repository_root.resolve(strict=True):
            raise WorkerRequestError("worker request repository root does not match its PR target")
        if Path(_git(request.repository_root, "rev-parse", "--show-toplevel")).resolve() != expected_repository_root:
            raise WorkerRequestError("worker PR repository root is invalid")
        origin = _git(request.repository_root, "remote", "get-url", "origin")
    except (OSError, WorkerRequestError) as error:
        raise WorkerRequestError("worker PR repository could not be verified") from error
    if not _is_target_origin(origin, request.context.repository):
        raise WorkerRequestError("worker PR repository origin does not match its target")

    ledger_path = session_dir / f"{request.context.run_id}.json"
    ledger_payload = _read_json(ledger_path)
    ledger_mapping = cast(dict[str, object], ledger_payload)
    raw_requests = ledger_mapping.get("current_worker_requests")
    if not isinstance(raw_requests, list):
        raise WorkerRequestError("CURRENT worker request set is missing")
    for raw_pointer in cast(list[object], raw_requests):
        if not isinstance(raw_pointer, dict):
            raise WorkerRequestError("CURRENT worker request record is invalid")
        pointer_data = cast(dict[str, object], raw_pointer)
        raw_pointer_context = pointer_data.get("context")
        if (
            not isinstance(raw_pointer_context, dict)
            or cast(dict[str, object], raw_pointer_context).get("schema_version") != 1
        ):
            raise WorkerRequestError("CURRENT worker request context schema_version is missing")
    try:
        ledger = LoopRunRecord.model_validate(ledger_mapping)
    except (ValidationError, ValueError, TypeError) as error:
        raise WorkerRequestError("run ledger is malformed") from error
    if ledger.path.resolve(strict=False) != ledger_path.resolve(strict=False) or ledger.state != "running":
        raise WorkerRequestError("worker request run is not current and running")
    pointer = next(
        (
            item
            for item in ledger.current_worker_requests
            if item.request_id == request.request_id and item.slot_id == request.slot_id
        ),
        None,
    )
    relative_path = resolved_request.relative_to(session_dir)
    if (
        pointer is None
        or pointer.path != relative_path
        or pointer.sha256 != sha256_file(resolved_request)
        or pointer.phase is not request.context.phase
        or pointer.context != request.context
    ):
        raise WorkerRequestError("request is not the exact CURRENT request for this run, slot, round, and head")
    owner_path = _owner_path(requested_root, request.context.repository, request.context.pr_number)
    owner_payload = _read_json(owner_path, require_version=False)
    owner = cast(dict[str, object], owner_payload)
    if (
        owner.get("token") != pointer.owner_token
        or owner.get("repository") != request.context.repository.value
        or owner.get("pr_number") != request.context.pr_number
    ):
        raise WorkerRequestError("worker request is not bound to the active PR owner")
    return request


def _session_dir(request_path: Path) -> Path:
    return request_path.resolve(strict=True).parent.parent


def _safe_write(path: Path, content: bytes, *, root: Path) -> None:
    if path.exists() or path.is_symlink():
        raise WorkerOperationError("worker output already exists; refusing to overwrite a previous result")
    temporary: Path | None = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.parent.resolve(strict=True).relative_to(root.resolve(strict=True))
        temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
        with temporary.open("xb") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.link(temporary, path)
    except FileExistsError as error:
        raise WorkerOperationError("worker output already exists; refusing to overwrite a previous result") from error
    except (OSError, ValueError) as error:
        raise WorkerOperationError("worker output could not be saved safely") from error
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def _replace_prepared_marker(path: Path, value: dict[str, object], *, root: Path) -> None:
    """Atomically update the marker already preclaimed by this exact worker request."""
    current = _read_json(path)
    mapping = cast(dict[str, object], current)
    if (
        mapping.get("request_id") != value.get("request_id")
        or mapping.get("request_sha256") != value.get("request_sha256")
        or mapping.get("preparation_owner") != value.get("preparation_owner")
    ):
        raise WorkerOperationError("review preparation marker no longer belongs to this preparation owner")
    temporary: Path | None = None
    try:
        resolved_root = root.resolve(strict=True)
        path.resolve(strict=True).relative_to(resolved_root)
        temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
        with temporary.open("xb") as stream:
            stream.write(json.dumps(value, ensure_ascii=False, sort_keys=True).encode("utf-8"))
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        temporary = None
    except (OSError, ValueError) as error:
        raise WorkerOperationError("review preparation state could not be updated safely") from error
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def _save_worker_result(request: WorkerRequest, request_path: Path, result: StrictModel) -> None:
    session_dir = _session_dir(request_path)
    path = session_dir / request.result_path
    if path.exists() or path.is_symlink():
        raise WorkerOperationError("worker result already exists; refusing duplicate completion")
    try:
        save_result(result, request.result_path, root=session_dir)
    except Exception as error:
        raise WorkerOperationError("typed worker result could not be saved") from error


def _record_failure(request: WorkerRequest, request_path: Path, error: Exception) -> None:
    failure = WorkerFailure(
        request_id=request.request_id,
        slot_id=request.slot_id,
        context=request.context,
        detail=str(error) or type(error).__name__,
    )
    _save_worker_result(request, request_path, failure)


def _workspace_helper(request: WorkerRequest) -> Path:
    helper = request.source_root / ".agents" / "skills" / "pr-review" / "scripts" / "pr_review_workspace.py"
    if helper.is_symlink() or not helper.is_file():
        raise WorkerOperationError("source checkout does not contain the PR-review workspace helper")
    return helper


def _helper_call(helper: Path, args: Sequence[str], *, cwd: Path) -> dict[str, object]:
    result = _run([sys.executable, str(helper), *args], cwd=cwd)
    if result.returncode:
        detail = result.stderr.strip() or "PR-review workspace helper failed"
        raise WorkerOperationError(detail)
    try:
        payload: object = json.loads(result.stdout)
    except ValueError as error:
        raise WorkerOperationError("PR-review workspace helper returned invalid JSON") from error
    if not isinstance(payload, dict):
        raise WorkerOperationError("PR-review workspace helper returned a non-object result")
    return cast(dict[str, object], payload)


def _prepared_path(request_path: Path, request: WorkerRequest) -> Path:
    return _session_dir(request_path) / "prepared" / f"{request.request_id}.json"


def prepare_review(request_path: Path, *, main_root: Path, model_name: str | None = None) -> dict[str, object]:
    """Fetch the exact validated PR head, then create a fresh workspace for one current review request."""
    request = load_current_request(request_path, main_root=main_root)
    if request.role != "reviewer" or request.context.phase is not LoopPhase.REVIEW:
        raise WorkerRequestError("review-prepare requires a current review slot request")
    if model_name is not None and (not model_name.strip() or model_name != model_name.strip()):
        raise WorkerRequestError("model name must be non-empty and have no edge whitespace")

    session_dir = _session_dir(request_path)
    marker_path = _prepared_path(request_path, request)
    request_sha256 = sha256_file(request_path)
    temp_root = Path(tempfile.gettempdir()).resolve(strict=True)
    planned_session = temp_root / f"pr-review-{request.context.pr_number}-{uuid.uuid4().hex[:8]}"
    planned_worktree = planned_session / "worktree"
    planned_state_file = planned_session / "session.json"
    marker: dict[str, object] = {
        "schema_version": 1,
        "status": "preparing",
        "request_id": request.request_id,
        "request_sha256": request_sha256,
        "preparation_owner": uuid.uuid4().hex,
        "slot_id": request.slot_id,
        "context": request.context.model_dump(mode="json"),
        "session_dir": str(planned_session),
        "worktree": str(planned_worktree),
        "state_file": str(planned_state_file),
        "operation": "validate-fetch-create-review-workspace",
    }
    # The exclusive marker claim precedes GitHub reads/fetches and every workspace side effect.
    _safe_write(marker_path, json.dumps(marker, ensure_ascii=False, sort_keys=True).encode("utf-8"), root=session_dir)
    try:
        adapter = GitPrAdapter(request.repository_root)
        snapshot = adapter.snapshot(request.context.target)
        if snapshot.target != request.context.target or snapshot.head_sha != request.context.head_sha:
            raise WorkerOperationError("live PR snapshot does not match the pinned request target and head SHA")
        adapter.prepare_snapshot_head(snapshot, expected_sha=request.context.head_sha)

        helper = _workspace_helper(request)
        command = [
            "create",
            "--repo",
            str(request.repository_root),
            "--pr-number",
            str(request.context.pr_number),
            "--commit",
            request.context.head_sha,
            "--head-branch",
            snapshot.head_branch,
            "--temp-root",
            str(temp_root),
            "--session-dir",
            str(planned_session),
            "--preserve-unowned-ref",
        ]
        if model_name is not None:
            command.extend(("--model-name", model_name))
        created = _helper_call(helper, command, cwd=request.source_root)
        state_file = Path(str(created.get("state_file", "")))
        worktree = Path(str(created.get("worktree", "")))
        draft = Path(str(created.get("draft", "")))
        destination = created.get("destination")
        previous_review_value = created.get("previous_review")
        helper_model_name = created.get("model_name")
        if (
            not state_file.is_absolute()
            or state_file.is_symlink()
            or not state_file.is_file()
            or state_file.resolve(strict=True) != planned_state_file.resolve(strict=True)
        ):
            raise WorkerOperationError("workspace helper did not return the preclaimed PR-review session state")
        if (
            not worktree.is_absolute()
            or worktree.resolve(strict=False) != planned_worktree
            or not draft.is_absolute()
            or not isinstance(destination, str)
        ):
            raise WorkerOperationError("workspace helper returned paths outside the preclaimed fresh workspace")
        try:
            draft.resolve(strict=False).relative_to(planned_session.resolve(strict=True))
        except (OSError, ValueError) as error:
            raise WorkerOperationError("workspace helper draft path is outside the preclaimed session") from error
        previous_review: Path | None = None
        if previous_review_value is not None:
            if not isinstance(previous_review_value, str):
                raise WorkerOperationError("workspace helper returned an invalid previous review snapshot")
            previous_review = Path(previous_review_value)
            expected_previous = planned_session / "review-backup" / "previous-review.md"
            if (
                previous_review.is_symlink()
                or not previous_review.is_file()
                or previous_review.resolve(strict=True) != expected_previous.resolve(strict=True)
            ):
                raise WorkerOperationError("workspace helper returned an unsafe previous review snapshot")
        safe_model = helper_model_name if isinstance(helper_model_name, str) else ""
        actual_model = model_name if model_name is not None else safe_model
        if not actual_model or not actual_model.strip():
            raise WorkerOperationError("workspace helper did not identify the actual reviewer model")
        marker.update(
            {
                "status": "prepared",
                "draft": str(draft),
                "destination": destination,
                "previous_review": None if previous_review is None else str(previous_review),
                "model_id": actual_model,
                "helper_model_name": safe_model,
                "head_sha": snapshot.head_sha,
                "head_repository": snapshot.head_repository,
                "head_branch": snapshot.head_branch,
            }
        )
        _replace_prepared_marker(marker_path, marker, root=session_dir)
        return {
            key: value
            for key, value in marker.items()
            if key not in {"request_sha256", "preparation_owner", "context"}
        }
    except Exception as error:
        marker.update({"status": "failed", "failure": str(error) or type(error).__name__})
        try:
            _replace_prepared_marker(marker_path, marker, root=session_dir)
        except WorkerOperationError as record_error:
            error.add_note(f"review preparation failure could not be persisted: {record_error}")
        if isinstance(error, WorkerOperationError):
            raise
        if isinstance(error, GitAdapterError):
            raise WorkerOperationError(str(error)) from error
        raise WorkerOperationError(str(error) or type(error).__name__) from error


def complete_review(
    request_path: Path,
    *,
    main_root: Path,
    state_file: Path,
    findings_path: Path,
) -> ReviewWorkerResult:
    """Save review evidence, copy it before workspace cleanup, then finalize the receipt."""
    request = load_current_request(request_path, main_root=main_root)
    if request.role != "reviewer" or request.context.phase is not LoopPhase.REVIEW:
        raise WorkerRequestError("review-complete requires a current review slot request")
    session_dir = _session_dir(request_path)
    prepared_file = _prepared_path(request_path, request)
    prepared_value = _read_json(prepared_file)
    prepared = cast(dict[str, object], prepared_value)
    if (
        prepared.get("status") != "prepared"
        or prepared.get("request_id") != request.request_id
        or prepared.get("slot_id") != request.slot_id
        or prepared.get("request_sha256") != sha256_file(request_path)
        or prepared.get("context") != request.context.model_dump(mode="json")
        or Path(str(prepared.get("state_file", ""))).resolve(strict=False) != state_file.resolve(strict=False)
    ):
        raise WorkerRequestError("review state was not freshly prepared for this exact current request")

    try:
        raw_findings = _read_findings_for_session(findings_path, request.input_path, session_dir)
        # Type the findings before saving or cleanup so a rejected body leaves a typed failure, not an orphan save.
        findings = tuple(
            ReviewFinding(
                id=f"{request.slot_id}:{item['id']}", content=str(item["content"]), source=request.request_id
            )
            for item in raw_findings
        )
        draft_path = Path(str(prepared.get("draft", "")))
        previous_review_value = prepared.get("previous_review")
        previous_review_path = None if previous_review_value is None else Path(str(previous_review_value))
        if (
            not draft_path.is_absolute()
            or draft_path.is_symlink()
            or not draft_path.is_file()
            or not draft_path.resolve(strict=True).is_relative_to(
                Path(str(prepared["session_dir"])).resolve(strict=True)
            )
        ):
            raise WorkerOperationError("prepared review draft is missing or outside its fresh session")
        if previous_review_path is not None and (
            previous_review_path.is_symlink()
            or not previous_review_path.is_file()
            or not previous_review_path.resolve(strict=True).is_relative_to(
                Path(str(prepared["session_dir"])).resolve(strict=True)
            )
        ):
            raise WorkerOperationError("prepared previous review snapshot is missing or outside its fresh session")
        _preserve_review_history(draft_path, previous_review_path, request.context.head_sha)
        helper = _workspace_helper(request)
        _helper_call(helper, ("verify", "--state", str(state_file)), cwd=request.source_root)
        saved = _helper_call(helper, ("save", "--state", str(state_file)), cwd=request.source_root)
        destination_relative = Path(str(prepared["destination"]))
        if (
            destination_relative.is_absolute()
            or len(destination_relative.parts) < 3
            or destination_relative.parts[0] != "reviews"
            or any(part in {"", ".", ".."} for part in destination_relative.parts)
        ):
            raise WorkerOperationError("saved review destination is not a normalized reviews/ path")
        destination = request.repository_root / destination_relative
        reported_destination = saved.get("destination")
        if not isinstance(reported_destination, str) or Path(reported_destination).resolve(
            strict=False
        ) != destination.resolve(strict=False):
            raise WorkerOperationError("workspace helper save result does not match its prepared destination")
        if destination.is_symlink() or not destination.is_file():
            raise WorkerOperationError("saved review destination is missing or unsafe")
        body = destination.read_bytes()
        if not body:
            raise WorkerOperationError("saved review body is empty")

        review_relative = (
            Path("reviews")
            / request.context.run_id
            / f"round-{request.context.round_number}"
            / f"{request.slot_id}.md"
        )
        review_copy = session_dir / review_relative
        _atomic_new_file(review_copy, body, session_dir)
        raw_relative = Path("raw-findings") / f"{request.request_id}.json"
        raw_copy = session_dir / raw_relative
        raw_body = json.dumps(
            {"schema_version": 1, "findings": raw_findings}, ensure_ascii=False, sort_keys=True
        ).encode("utf-8")
        _atomic_new_file(raw_copy, raw_body, session_dir)
        # Cleanup is deliberately last: on failure, retain the fresh workspace for diagnosis.
        cleanup_result = _helper_call(
            helper,
            ("cleanup", "--state", str(state_file), "--preserve-unowned-ref"),
            cwd=request.source_root,
        )
        if (
            cleanup_result.get("worktree") != prepared.get("worktree")
            or cleanup_result.get("session_dir") != prepared.get("session_dir")
            or cleanup_result.get("destination") != str(destination)
            or cleanup_result.get("pr_ref_status") != "preserved-unowned"
            or Path(str(prepared.get("worktree", ""))).exists()
            or Path(str(prepared.get("session_dir", ""))).exists()
            or state_file.exists()
        ):
            raise WorkerOperationError("workspace cleanup did not confirm removal of its fresh worktree/session")
    except Exception as error:
        try:
            _record_failure(request, request_path, error)
        except (ArtifactError, OSError, ValueError, WorkerOperationError) as record_error:
            error.add_note(f"failure result could not be persisted: {record_error}")
        raise WorkerOperationError(str(error) or type(error).__name__) from error

    receipt = ReviewReceipt(
        review_id=request.request_id,
        slot_id=request.slot_id,
        model_id=str(prepared["model_id"]),
        status=ReviewStatus.COMPLETED,
        saved=True,
        cleanup_status=CleanupStatus.SUCCEEDED,
        context=request.context,
        path=review_copy.relative_to(request.main_root),
        sha256=sha256_file(review_copy),
    )
    result = ReviewWorkerResult(
        request_id=request.request_id,
        context=request.context,
        slot_id=request.slot_id,
        status=ReviewStatus.COMPLETED,
        receipt=receipt,
        findings=findings,
        raw_findings_path=raw_copy.relative_to(request.main_root),
        raw_findings_sha256=sha256_file(raw_copy),
    )
    _save_worker_result(request, request_path, result)
    return result


def _validated_session_input(path: Path, relative: Path, session_dir: Path, *, label: str) -> Path:
    if relative.is_absolute() or not relative.parts or any(part in {"", ".", ".."} for part in relative.parts):
        raise WorkerOperationError(f"{label} request path is not normalized")
    try:
        root = session_dir.resolve(strict=True)
        expected = session_dir
        for part in relative.parts:
            expected = expected / part
            if expected.is_symlink():
                raise WorkerOperationError(f"{label} session path contains a symlink")
        resolved = path.resolve(strict=True)
        resolved.relative_to(root)
        if resolved != expected.resolve(strict=True) or not resolved.is_file():
            raise WorkerOperationError(f"{label} input does not match the current session request")
        return resolved
    except (OSError, ValueError) as error:
        raise WorkerOperationError(f"{label} input is missing or outside its session") from error


def _read_findings_for_session(path: Path, relative: Path, session_dir: Path) -> tuple[dict[str, object], ...]:
    checked_path = _validated_session_input(path, relative, session_dir, label="worker findings")
    payload = _read_json(checked_path)
    mapping = cast(dict[str, object], payload)
    raw_findings = mapping.get("findings")
    if not isinstance(raw_findings, list):
        raise WorkerOperationError("findings JSON must contain a findings array")
    result: list[dict[str, object]] = []
    ids: list[str] = []
    for item in cast(list[object], raw_findings):
        if not isinstance(item, dict):
            raise WorkerOperationError("raw findings must contain only id and content")
        mapping = cast(dict[str, object], item)
        if set(mapping) != {"id", "content"}:
            raise WorkerOperationError("raw findings must contain only id and content")
        if not isinstance(mapping.get("id"), str) or not isinstance(mapping.get("content"), str):
            raise WorkerOperationError("raw finding id and content must be strings")
        ids.append(cast(str, mapping["id"]))
        result.append(mapping)
    if len(set(ids)) != len(result):
        raise WorkerOperationError("raw finding IDs must be unique")
    return tuple(result)


_PLANNER_FINDING_KEYS = frozenset(
    {
        "id",
        "original_disposition",
        "reason",
        "decision_reason",
        "fix_approach",
        "change_targets",
        "verification",
        "verification_argv",
    }
)


def write_current_input(request_path: Path, *, main_root: Path, payload: bytes) -> dict[str, str]:
    """Write versioned worker JSON only to the exact incoming path in the current request."""
    request = load_current_request(request_path, main_root=main_root)
    try:
        decoded_value: object = json.loads(payload.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as error:
        raise WorkerOperationError("worker input must be valid UTF-8 JSON") from error
    if not isinstance(decoded_value, dict):
        raise WorkerOperationError("worker input must be a JSON object")
    decoded = cast(dict[str, object], decoded_value)
    if type(decoded.get("schema_version")) is not int or decoded["schema_version"] != 1:
        raise WorkerOperationError("worker input schema_version must be 1")
    findings: list[object] = []
    if request.role in {"reviewer", "planner"}:
        if set(decoded) != {"schema_version", "findings"}:
            raise WorkerOperationError("review and planning input must contain only schema_version and findings")
        findings_value = decoded.get("findings")
        if not isinstance(findings_value, list):
            raise WorkerOperationError("worker input findings must be an array")
        findings = cast(list[object], findings_value)
    elif request.role == "executor":
        result_value = decoded.get("result")
        if set(decoded) != {"schema_version", "result"} or not isinstance(result_value, dict):
            raise WorkerOperationError("implementation input must contain schema_version and a result object")
    else:
        raise WorkerOperationError("input-write is unavailable for this worker role")
    if request.role == "reviewer":
        ids: list[str] = []
        for finding_value in findings:
            if not isinstance(finding_value, dict):
                raise WorkerOperationError("review input findings must contain only string id and content")
            finding = cast(dict[str, object], finding_value)
            if (
                set(finding) != {"id", "content"}
                or not isinstance(finding.get("id"), str)
                or not isinstance(finding.get("content"), str)
            ):
                raise WorkerOperationError("review input findings must contain only string id and content")
            ids.append(str(finding["id"]))
        if len(ids) != len(set(ids)):
            raise WorkerOperationError("review input finding IDs must be unique")
    if request.role == "planner":
        # Reject what plan-complete would reject before the single write; the input can never be rewritten.
        for finding_value in findings:
            if not isinstance(finding_value, dict):
                raise WorkerOperationError("each planner finding must be an object")
            if set(cast(dict[str, object], finding_value)) - _PLANNER_FINDING_KEYS:
                raise WorkerOperationError("planner finding contains unsupported fields")

    session_dir = _session_dir(request_path)
    target = session_dir / request.input_path
    current = session_dir
    for part in request.input_path.parts[:-1]:
        current = current / part
        if current.is_symlink():
            raise WorkerOperationError("worker input path contains a symlink")
    if target.is_symlink():
        raise WorkerOperationError("worker input path contains a symlink")
    _safe_write(target, payload, root=session_dir)
    return {"request_id": request.request_id, "input_path": request.input_path.as_posix()}


def record_worker_stop(request_path: Path, *, main_root: Path, reason: str) -> dict[str, str]:
    """Persist a typed failure for the current request so the controller stops without waiting for its timeout."""
    request = load_current_request(request_path, main_root=main_root)
    detail = one_line_detail(reason)
    if not detail:
        raise WorkerOperationError("a stop reason is required")
    _record_failure(request, request_path, WorkerOperationError(f"worker stopped: {detail}"))
    return {"request_id": request.request_id, "status": "failed"}


def _review_history_section(lines: list[str]) -> tuple[int, int] | None:
    for start, line in enumerate(lines):
        if line.strip() == "## Review history":
            end = next((index for index in range(start + 1, len(lines)) if lines[index].startswith("## ")), len(lines))
            return start, end
    return None


def _history_table(lines: list[str]) -> tuple[str | None, str | None, list[str], list[str]]:
    header = next((line for line in lines if line.lstrip().startswith("|") and "Reviewed at (UTC)" in line), None)
    separator = next(
        (
            line
            for line in lines
            if line.lstrip().startswith("|") and re.fullmatch(r"\|\s*:?-+:?\s*(?:\|\s*:?-+:?\s*)+\|?", line.strip())
        ),
        None,
    )
    rows = [line for line in lines if line.lstrip().startswith("|") and line != header and line != separator]
    extra = [line for line in lines if line != header and line != separator and line not in rows]
    return header, separator, rows, extra


def _preserve_review_history(draft: Path, previous_review: Path | None, head_sha: str) -> None:
    """Retain prior history rows and guarantee one new entry without importing old findings."""
    current_text = draft.read_text(encoding="utf-8")
    current_lines = current_text.splitlines()
    previous_lines = [] if previous_review is None else previous_review.read_text(encoding="utf-8").splitlines()
    current_section = _review_history_section(current_lines)
    previous_section = _review_history_section(previous_lines) if previous_review is not None else None
    current_body = [] if current_section is None else current_lines[current_section[0] + 1 : current_section[1]]
    previous_body = [] if previous_section is None else previous_lines[previous_section[0] + 1 : previous_section[1]]
    current_header, current_separator, current_rows, current_extra = _history_table(current_body)
    previous_header, previous_separator, previous_rows, _previous_extra = _history_table(previous_body)

    retained_old: list[str] = []
    old_counts: dict[str, int] = {}
    for row in previous_rows:
        retained_old.append(row)
        old_counts[row] = old_counts.get(row, 0) + 1
    new_rows: list[str] = []
    for row in current_rows:
        if old_counts.get(row, 0):
            old_counts[row] -= 1
        else:
            new_rows.append(row)
    short_head = head_sha[:12]
    if not any(short_head in row and row not in previous_rows for row in new_rows):
        reviewed_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        mode = "Update" if previous_review is not None else "Initial"
        new_rows.append(f"| {reviewed_at} | `{short_head}` | {mode} |")
    header = previous_header or current_header or "| Reviewed at (UTC) | HEAD | Mode |"
    separator = (
        previous_separator or current_separator or "| ----------------- | ------------------ | ------------------- |"
    )
    section_lines = ["## Review history", *current_extra, header, separator, *retained_old, *new_rows]
    if current_section is None:
        current_lines.extend(["", *section_lines])
    else:
        start, end = current_section
        current_lines[start:end] = section_lines
    draft.write_text("\n".join(current_lines).rstrip() + "\n", encoding="utf-8")


def _read_input_object(path: Path, relative: Path, session_dir: Path) -> dict[str, object]:
    checked_path = _validated_session_input(path, relative, session_dir, label="worker")
    payload = _read_json(checked_path)
    return cast(dict[str, object], payload)


def _atomic_new_file(path: Path, contents: bytes, root: Path) -> None:
    if path.exists() or path.is_symlink():
        raise WorkerOperationError("worker artifact already exists")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        resolved_parent = path.parent.resolve(strict=True)
        resolved_parent.relative_to(root.resolve(strict=True))
        temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
        with temporary.open("xb") as stream:
            stream.write(contents)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    except (OSError, ValueError) as error:
        raise WorkerOperationError("worker artifact could not be written safely") from error


def complete_plan(request_path: Path, *, main_root: Path, findings_path: Path) -> LoopPlan:
    """Convert planner triage into the canonical plan, applying Hold policy centrally."""
    request = load_current_request(request_path, main_root=main_root)
    if request.role != "planner" or request.context.phase is not LoopPhase.PLAN:
        raise WorkerRequestError("plan-complete requires a current planning request")
    session_dir = _session_dir(request_path)
    if request.manifest_reference is None or request.settings is None:
        raise WorkerRequestError("planning request lacks its manifest or settings")
    try:
        manifest = load_result(request.manifest_reference, root=session_dir, model_type=ReviewManifest)
        planner_payload = _read_input_object(findings_path, request.input_path, session_dir)
        proposed_value = planner_payload.get("findings")
        if not isinstance(proposed_value, list):
            raise WorkerOperationError("planner JSON must contain a findings array")
        proposed_list = cast(list[object], proposed_value)
        proposed: list[dict[str, object]] = []
        for item in proposed_list:
            if not isinstance(item, dict):
                raise WorkerOperationError("each planner finding must be an object")
            mapping = cast(dict[str, object], item)
            if set(mapping) - _PLANNER_FINDING_KEYS:
                raise WorkerOperationError("planner finding contains unsupported fields")
            proposed.append(mapping)
        if len(proposed) != len(manifest.findings):
            raise WorkerOperationError("planner findings do not cover the exact current review input set")

        findings: list[PlanFinding] = []
        for incoming, raw in zip(proposed, manifest.findings, strict=True):
            if incoming.get("id") != raw.id:
                raise WorkerOperationError("planner finding IDs or ordering differ from the current manifest")
            raw_disposition = incoming.get("original_disposition")
            reason = incoming.get("reason")
            decision_reason = incoming.get("decision_reason")
            if (
                not isinstance(raw_disposition, str)
                or not isinstance(reason, str)
                or not isinstance(decision_reason, str)
            ):
                raise WorkerOperationError("planner must provide original disposition and both reasons")
            original = Disposition(raw_disposition)
            final = Disposition(apply_hold_action(original.value, request.settings.hold_action))
            findings.append(
                PlanFinding(
                    id=raw.id,
                    content=raw.content,
                    source=raw.source,
                    original_disposition=original,
                    reason=reason,
                    final_disposition=final,
                    decision_reason=decision_reason,
                    fix_approach=_str_or_none(incoming.get("fix_approach")),
                    change_targets=_string_tuple(incoming.get("change_targets", [])),
                    verification=_str_or_none(incoming.get("verification")),
                    verification_argv=_argv_tuple(incoming.get("verification_argv", [])),
                )
            )

        spec_name = (
            f"pr-{request.context.pr_number}-{request.context.run_id}-r{request.context.round_number}-"
            f"{request.context.head_sha[:12]}-{request.request_id}.md"
        )
        spec_path = Path("docs_draft/superpowers") / spec_name
        plan = LoopPlan(
            context=request.context,
            status=PlanStatus.COMPLETED,
            manifest_sha256=manifest.manifest_sha256,
            reviewed_review_ids=tuple(review.review_id for review in manifest.reviews),
            fixed_policy=cast(Literal["skip", "fix"], request.settings.hold_action),
            policy_source=request.settings.hold_action_provenance,
            spec_path=spec_path,
            spec_sha256="0" * 64,
            findings=tuple(findings),
            cleanup_status=CleanupStatus.NOT_REQUIRED,
        )
        spec_reference = save_plan_spec(plan, spec_path, root=request.main_root)
        plan = plan.model_copy(update={"spec_sha256": spec_reference.sha256})
        plan = validate_plan_artifacts(
            plan,
            context=request.context,
            settings=request.settings,
            manifest=manifest,
            root=request.main_root,
        )
        _save_worker_result(request, request_path, plan)
    except Exception as error:
        try:
            _record_failure(request, request_path, error)
        except (ArtifactError, OSError, ValueError, WorkerOperationError) as record_error:
            error.add_note(f"failure result could not be persisted: {record_error}")
        raise WorkerOperationError(str(error) or type(error).__name__) from error
    return plan


def _str_or_none(value: object) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise WorkerOperationError("planner text fields must be strings")
    return value


def _string_tuple(value: object) -> tuple[str, ...]:
    if not isinstance(value, list):
        raise WorkerOperationError("expected an array of strings")
    result: list[str] = []
    for item in cast(list[object], value):
        if not isinstance(item, str):
            raise WorkerOperationError("expected an array of strings")
        result.append(item)
    return tuple(result)


def _argv_tuple(value: object) -> tuple[tuple[str, ...], ...]:
    if not isinstance(value, list):
        raise WorkerOperationError("verification_argv must be an array of argv arrays")
    commands: list[tuple[str, ...]] = []
    for raw_command in cast(list[object], value):
        if not isinstance(raw_command, list):
            raise WorkerOperationError("verification_argv must be an array of argv arrays")
        arguments: list[str] = []
        for argument in cast(list[object], raw_command):
            if not isinstance(argument, str):
                raise WorkerOperationError("verification argv entries must be strings")
            arguments.append(argument)
        commands.append(tuple(arguments))
    return tuple(commands)


def _validate_executor_evidence(request: WorkerRequest, session_dir: Path) -> tuple[LoopPlan, ReviewManifest]:
    if request.plan_reference is None or request.manifest_reference is None or request.settings is None:
        raise WorkerRequestError("implementation request is missing its plan validation inputs")
    try:
        plan_context = request.context.model_copy(update={"phase": LoopPhase.PLAN})
        plan = load_result(
            request.plan_reference,
            root=session_dir,
            model_type=LoopPlan,
            expected_context=plan_context,
        )
        manifest = load_result(
            request.manifest_reference,
            root=session_dir,
            model_type=ReviewManifest,
        )
        plan = validate_plan_artifacts(
            plan,
            context=plan_context,
            settings=request.settings,
            manifest=manifest,
            root=request.main_root,
        )
        planned_ids = tuple(finding.id for finding in plan.findings if finding.final_disposition.value == "fix")
        if plan.status is not PlanStatus.COMPLETED or planned_ids != request.adopted_finding_ids:
            raise WorkerOperationError("implementation request adopted IDs do not match its current plan")
        if request.worktree is None or request.worktree.is_symlink():
            raise WorkerOperationError("implementation request worktree is missing or unsafe")
        resolved_worktree = request.worktree.resolve(strict=True)
        if resolved_worktree != request.worktree or not resolved_worktree.is_dir():
            raise WorkerOperationError("implementation request worktree is not a canonical real directory")
        return plan, manifest
    except WorkerRequestError:
        raise
    except Exception as error:
        raise WorkerRequestError("executor request plan, manifest, Spec, or worktree failed validation") from error


def complete_implementation(request_path: Path, *, main_root: Path, result_json: Path) -> ImplementationResult:
    """Save only a pre-commit result for the fixed adopted IDs; never commit or push."""
    request = load_current_request(request_path, main_root=main_root)
    if request.role != "executor" or request.context.phase is not LoopPhase.IMPLEMENT:
        raise WorkerRequestError("implementation-complete requires a current executor request")
    if request.worktree is None:
        raise WorkerRequestError("implementation request is missing its owned worktree")
    session_dir = _session_dir(request_path)
    try:
        _validate_executor_evidence(request, session_dir)
        envelope = _read_input_object(result_json, request.input_path, session_dir)
        raw_data = envelope.get("result")
        if not isinstance(raw_data, dict):
            raise WorkerOperationError("implementation JSON must contain one result object")
        data = cast(dict[str, object], raw_data)
        expected_fields = {"adopted_finding_ids", "changed_files", "detail", "status"}
        if set(data) != expected_fields:
            raise WorkerOperationError("implementation result fields are incomplete or unsupported")
        adopted = _string_tuple(data["adopted_finding_ids"])
        changed_files = _string_tuple(data["changed_files"])
        if adopted != request.adopted_finding_ids:
            raise WorkerOperationError("implementation adopted IDs do not match the fixed controller request")
        if not isinstance(data["detail"], str) or not isinstance(data["status"], str):
            raise WorkerOperationError("implementation status and detail must be strings")
        for changed_path in changed_files:
            if (
                not changed_path
                or changed_path.startswith("-")
                or "\\" in changed_path
                or Path(changed_path).is_absolute()
                or ".." in Path(changed_path).parts
            ):
                raise WorkerOperationError("implementation changed file path is unsafe")
        if len(changed_files) != len(set(changed_files)):
            raise WorkerOperationError("implementation changed files must be unique")
        result = ImplementationResult(
            context=request.context,
            start_context=request.context,
            status=ExecutionStatus(data["status"]),
            worktree=request.worktree,
            adopted_finding_ids=adopted,
            changed_files=changed_files,
            detail=data["detail"],
        )
        _save_worker_result(request, request_path, result)
    except Exception as error:
        try:
            _record_failure(request, request_path, error)
        except (ArtifactError, OSError, ValueError, WorkerOperationError) as record_error:
            error.add_note(f"failure result could not be persisted: {record_error}")
        raise WorkerOperationError(str(error) or type(error).__name__) from error
    return result


def inspect_request(request_path: Path, *, main_root: Path) -> dict[str, object]:
    """Return safe, read-only worker scope only after full current-request authorization."""
    request = load_current_request(request_path, main_root=main_root)
    plan: LoopPlan | None = None
    if request.role == "executor":
        plan, _manifest = _validate_executor_evidence(request, _session_dir(request_path))
    return {
        "schema_version": 1,
        "request_id": request.request_id,
        "slot_id": request.slot_id,
        "role": request.role,
        "context": request.context.model_dump(mode="json"),
        "repository_root": str(request.repository_root),
        "worktree": None if request.worktree is None else str(request.worktree),
        "adopted_finding_ids": request.adopted_finding_ids,
        "manifest_sha256": None if request.manifest_reference is None else request.manifest_reference.sha256,
        "manifest_path": (
            None
            if request.manifest_reference is None
            else str(_session_dir(request_path) / request.manifest_reference.path)
        ),
        "plan_sha256": None if request.plan_reference is None else request.plan_reference.sha256,
        "spec_path": None if plan is None else str(plan.spec_path),
        "spec_sha256": None if plan is None else plan.spec_sha256,
    }


def _add_common_arguments(command: argparse.ArgumentParser) -> None:
    command.add_argument("--request", required=True, type=Path, help="absolute controller request JSON")
    command.add_argument("--main-root", required=True, type=Path, help="canonical parent main checkout")


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(
        prog="python -m tools.herdr_pr_review.loop_worker",
        description="Private PR-loop worker completion helpers; requests must be current and owner-bound.",
    )
    commands = root.add_subparsers(dest="command", required=True)

    inspect = commands.add_parser("request-inspect", help="validate and display the current request's safe scope")
    _add_common_arguments(inspect)

    prepare = commands.add_parser("review-prepare", help="create a fresh review workspace for this request")
    _add_common_arguments(prepare)
    prepare.add_argument("--model-name", help="exact runtime model ID when the runtime is not auto-detected")

    review = commands.add_parser("review-complete", help="save review evidence and clean its fresh workspace")
    _add_common_arguments(review)
    review.add_argument("--state", required=True, type=Path, help="state_file returned by review-prepare")
    review.add_argument("--findings", required=True, type=Path, help="request-bound raw findings JSON sidecar")

    plan = commands.add_parser("plan-complete", help="apply Hold policy and save the canonical Spec and plan")
    _add_common_arguments(plan)
    plan.add_argument("--findings", required=True, type=Path, help="request-bound planner triage JSON")

    implementation = commands.add_parser(
        "implementation-complete", help="save a pre-commit result without committing or pushing"
    )
    _add_common_arguments(implementation)
    implementation.add_argument(
        "--result-json", required=True, type=Path, help="request-bound implementation result JSON"
    )

    input_write = commands.add_parser(
        "input-write", help="write versioned JSON to the current request's incoming path"
    )
    _add_common_arguments(input_write)

    stop = commands.add_parser("fail", help="record why this worker stopped without a completed result")
    _add_common_arguments(stop)
    stop.add_argument("--reason", required=True, help="one-line reason shown in the controller summary")
    return root


def _dispatch(args: argparse.Namespace) -> object:
    if args.command == "request-inspect":
        return inspect_request(args.request, main_root=args.main_root)
    if args.command == "fail":
        return record_worker_stop(args.request, main_root=args.main_root, reason=args.reason)
    if args.command == "input-write":
        return write_current_input(args.request, main_root=args.main_root, payload=sys.stdin.read().encode("utf-8"))
    if args.command == "review-prepare":
        return prepare_review(args.request, main_root=args.main_root, model_name=args.model_name)
    if args.command == "review-complete":
        return complete_review(
            args.request,
            main_root=args.main_root,
            state_file=args.state,
            findings_path=args.findings,
        ).model_dump(mode="json")
    if args.command == "plan-complete":
        return complete_plan(args.request, main_root=args.main_root, findings_path=args.findings).model_dump(
            mode="json"
        )
    if args.command == "implementation-complete":
        return complete_implementation(
            args.request,
            main_root=args.main_root,
            result_json=args.result_json,
        ).model_dump(mode="json")
    raise WorkerOperationError("unsupported worker command")


def main(argv: Sequence[str] | None = None) -> int:
    try:
        args = parser().parse_args(None if argv is None else list(argv))
    except SystemExit as error:
        return error.code if isinstance(error.code, int) else 2
    try:
        result = _dispatch(args)
    except (WorkerRequestError, WorkerOperationError, OSError, ValueError, ValidationError) as error:
        print(f"loop-worker: {error}", file=sys.stderr, flush=True)
        return 2
    print(json.dumps(result, ensure_ascii=False, sort_keys=True, default=str), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
