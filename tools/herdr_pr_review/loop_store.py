"""Durable per-run ledger and PR-wide process locks."""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import BinaryIO, Callable, Literal, Self, cast

from pydantic import ValidationError, model_validator

from tools.herdr_pr_review.loop_artifacts import validate_manifest_inputs, validate_plan_artifacts
from tools.herdr_pr_review.loop_finalize_models import FinalizationFixRecord, FinalizationRequest, FinalizationResult
from tools.herdr_pr_review.loop_models import (
    Disposition,
    DispositionCount,
    EffectiveLoopSettings,
    FindingClassification,
    LoopContext,
    LoopError,
    LoopEvent,
    LoopEventKind,
    LoopPhase,
    LoopPlan,
    LoopRoundSummary,
    LoopStatus,
    LoopSummary,
    ReviewManifest,
    StrictModel,
)
from tools.herdr_pr_review.models import PullRequestTarget

_RUN_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
_SESSION_DIR_FACTORY = Callable[[Path, str], Path]


class CurrentWorkerRequest(StrictModel):
    """One hash-bound worker request authorized by the active PR owner record."""

    schema_version: Literal[1] = 1
    request_id: str
    slot_id: str
    phase: LoopPhase
    context: LoopContext
    path: Path
    sha256: str
    owner_token: str

    @model_validator(mode="after")
    def _check_request(self) -> Self:
        if self.context.phase is not self.phase or not self.request_id or not self.slot_id or not self.owner_token:
            raise ValueError("current worker request identity is invalid")
        if self.path.is_absolute() or not self.path.parts or any(part in {".", ".."} for part in self.path.parts):
            raise ValueError("current worker request path must be normalized and relative")
        if not re.fullmatch(r"[0-9a-f]{64}", self.sha256):
            raise ValueError("current worker request hash is invalid")
        return self


class LoopStoreError(LoopError):
    """Durable loop state could not be created, read, or updated safely."""


class LoopLockError(LoopStoreError):
    """Another live owner already holds the repository/PR loop lock."""


class LoopRunRecord(StrictModel):
    """Append-only event history and terminal summary for one durable run."""

    schema_version: Literal[1] = 1
    run_id: str
    target: PullRequestTarget
    created_at: str
    state: Literal["running", "completed", "failed", "stopped"]
    events: tuple[LoopEvent, ...] = ()
    summary: LoopSummary | None = None
    current_worker_requests: tuple[CurrentWorkerRequest, ...] = ()
    path: Path

    @model_validator(mode="after")
    def _check_record(self) -> Self:
        if not _RUN_ID_PATTERN.fullmatch(self.run_id):
            raise ValueError("unsafe run ID")
        for sequence, event in enumerate(self.events, start=1):
            if (
                event.sequence != sequence
                or event.context.run_id != self.run_id
                or event.context.target != self.target
            ):
                raise ValueError("event sequence or identity does not match the ledger")
        if self.state == "running":
            if self.summary is not None:
                raise ValueError("running ledger must not have a terminal summary")
            if any(
                request.context.run_id != self.run_id or request.context.target != self.target
                for request in self.current_worker_requests
            ):
                raise ValueError("current worker request does not match the active run")
            if len({request.request_id for request in self.current_worker_requests}) != len(
                self.current_worker_requests
            ):
                raise ValueError("duplicate current worker request IDs")
            if len({request.slot_id for request in self.current_worker_requests}) != len(self.current_worker_requests):
                raise ValueError("duplicate current worker request slots")
        elif (
            self.summary is None
            or self.summary.status.value != self.state
            or self.summary.context.run_id != self.run_id
            or self.summary.context.target != self.target
        ):
            raise ValueError("terminal ledger summary does not match its state")
        return self


class FinalizationRecoveryEvidence(StrictModel):
    record: LoopRunRecord
    workflow_record: LoopRunRecord
    request: FinalizationRequest
    previous: FinalizationResult
    settings: EffectiveLoopSettings


def _write_owner(owner_path: Path, payload: bytes, *, sync_directory: bool = False) -> None:
    """Replace ownership only after its complete contents have been persisted."""
    temporary: Path | None = None
    try:
        descriptor, name = tempfile.mkstemp(prefix=".owner.", suffix=".tmp", dir=owner_path.parent)
        temporary = Path(name)
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, owner_path)
        temporary = None
        if sync_directory:
            directory_fd = os.open(owner_path.parent, os.O_RDONLY)
            try:
                os.fsync(directory_fd)
            finally:
                os.close(directory_fd)
    except OSError as error:
        raise LoopStoreError("PR lock owner could not be recorded") from error
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


class LoopLease:
    """An advisory lock lease whose owner record is released only by matching token."""

    def __init__(self, lock_file: BinaryIO, owner_path: Path, token: str) -> None:
        self._lock_file = lock_file
        self.owner_path = owner_path
        self.owner_token = token
        self._released = False
        self._preserve_owner = False

    def __enter__(self) -> LoopLease:
        return self

    def __exit__(self, exc_type: object, *_args: object) -> None:
        if exc_type is not None:
            self.preserve_owner()
        self.release()

    def preserve_owner(self) -> None:
        """Leave durable ownership behind when worker/process completion is uncertain."""
        self._preserve_owner = True

    def release(self) -> None:
        if self._released:
            return
        try:
            try:
                raw_owner: object = json.loads(self.owner_path.read_text(encoding="utf-8"))
            except OSError, ValueError:
                raw_owner = None
            owner = cast(dict[str, object], raw_owner) if isinstance(raw_owner, dict) else None
            if not self._preserve_owner and owner is not None and owner.get("token") == self.owner_token:
                self.owner_path.unlink(missing_ok=True)
        finally:
            fcntl.flock(self._lock_file.fileno(), fcntl.LOCK_UN)
            self._lock_file.close()
            self._released = True


class RecoveryLoopLease(LoopLease):
    """Hold the PR lock without replacing prior ownership during recovery bootstrap."""

    def __init__(
        self,
        lock_file: BinaryIO,
        owner_path: Path,
        token: str,
        *,
        payload: bytes,
        previous_owner: bytes | None,
        store: LoopStore,
        prior: LoopRunRecord,
    ) -> None:
        super().__init__(lock_file, owner_path, token)
        self._payload = payload
        self._previous_owner = previous_owner
        self._store = store
        self._prior = prior
        self._activated = False

    def __enter__(self) -> RecoveryLoopLease:
        return self

    def activate(self, run_id: str) -> None:
        """Bind new ownership only to a validated, durable recovery checkpoint."""
        if self._released or self._activated:
            raise LoopLockError("recovery lease is released or already activated")
        try:
            current = self.owner_path.read_bytes() if self.owner_path.exists() else None
        except OSError as error:
            raise LoopLockError("prior recovery owner could not be rechecked") from error
        if current != self._previous_owner:
            raise LoopLockError("prior recovery owner changed before activation")
        evidence = self._store.load_finalization(run_id, self._prior.target)
        start = next(event for event in evidence.record.events if event.kind is LoopEventKind.FINALIZATION_STARTED)
        if evidence.record.path.parent != self._store.session_dir or start.previous_run_id != self._prior.run_id:
            raise LoopStoreError("recovery checkpoint does not match this lease/session")
        _write_owner(self.owner_path, self._payload, sync_directory=True)
        self._activated = True


class LoopStore:
    """Store run artifacts under an agent_tmp directory and coordinate per-PR ownership."""

    def __init__(
        self,
        main_root: Path,
        *,
        session_dir_factory: _SESSION_DIR_FACTORY | None = None,
    ) -> None:
        self.main_root = self._validate_main_root(main_root)
        self.common_dir = (self.main_root / ".git").resolve(strict=True)
        factory = session_dir_factory or self._create_agent_tmp_session
        try:
            session_dir = factory(self.main_root, "pr-review-loop")
            resolved_session = session_dir.resolve(strict=True)
        except (OSError, subprocess.SubprocessError) as error:
            raise LoopStoreError("agent_tmp session directory could not be created") from error
        allowed = self.main_root / "tmp" / "agents"
        try:
            resolved_session.relative_to(allowed.resolve(strict=False))
        except ValueError as error:
            raise LoopStoreError("session directory is outside main-root tmp/agents") from error
        if not resolved_session.is_dir() or resolved_session.is_symlink():
            raise LoopStoreError("agent_tmp session directory is invalid")
        self.session_dir = resolved_session
        self._records: dict[str, LoopRunRecord] = {}

    @staticmethod
    def _git(root: Path, *args: str) -> str:
        environment = os.environ.copy()
        for name in ("GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_INDEX_FILE"):
            environment.pop(name, None)
        try:
            result = subprocess.run(
                ["git", "-C", str(root), *args],
                check=True,
                capture_output=True,
                text=True,
                shell=False,
                env=environment,
                stdin=subprocess.DEVNULL,
            )
        except (OSError, subprocess.CalledProcessError) as error:
            raise LoopStoreError("main root is not a usable Git checkout") from error
        return result.stdout.strip()

    @classmethod
    def _validate_main_root(cls, root: Path) -> Path:
        try:
            resolved = root.resolve(strict=True)
        except OSError as error:
            raise LoopStoreError("main root does not exist") from error
        if not resolved.is_dir() or (resolved / ".git").is_symlink() or not (resolved / ".git").is_dir():
            raise LoopStoreError("LoopStore requires a primary Git worktree")
        if Path(cls._git(resolved, "rev-parse", "--show-toplevel")).resolve() != resolved:
            raise LoopStoreError("main root must be the Git repository root")
        common_dir = Path(cls._git(resolved, "rev-parse", "--path-format=absolute", "--git-common-dir")).resolve()
        if common_dir != (resolved / ".git").resolve():
            raise LoopStoreError("LoopStore root must be the primary checkout, not a linked worktree")
        return resolved

    @staticmethod
    def _create_agent_tmp_session(main_root: Path, topic: str) -> Path:
        helper = Path(__file__).resolve().parents[2] / ".agents" / "scripts" / "agent_tmp.py"
        try:
            canonical_result = subprocess.run(
                [sys.executable, str(helper), "root"],
                check=True,
                capture_output=True,
                text=True,
                shell=False,
                stdin=subprocess.DEVNULL,
            )
        except (OSError, subprocess.CalledProcessError) as error:
            raise LoopStoreError("agent_tmp could not resolve the parent main root") from error
        try:
            canonical_root = Path(canonical_result.stdout.strip()).resolve(strict=True)
            requested_root = main_root.resolve(strict=True)
        except OSError as error:
            raise LoopStoreError("agent_tmp main root could not be verified") from error
        if canonical_root != requested_root:
            raise LoopStoreError("agent_tmp main root does not match the requested main root")
        try:
            result = subprocess.run(
                [sys.executable, str(helper), "mkdir", topic],
                check=True,
                capture_output=True,
                text=True,
                shell=False,
                stdin=subprocess.DEVNULL,
            )
        except (OSError, subprocess.CalledProcessError) as error:
            raise LoopStoreError("agent_tmp refused to create the durable session directory") from error
        created = Path(result.stdout.strip()).resolve(strict=True)
        if created.parent != (main_root / "tmp" / "agents").resolve(strict=True):
            raise LoopStoreError("agent_tmp returned a directory outside the requested main root")
        return created

    def _lock_paths(self, target: PullRequestTarget) -> tuple[Path, Path]:
        key = hashlib.sha256(f"{target.repository.value}#{target.number}".encode()).hexdigest()
        directory = self.common_dir / "herdr-pr-review" / "locks"
        directory.mkdir(parents=True, exist_ok=True)
        return directory / f"{key}.lock", directory / f"{key}.owner.json"

    def acquire(self, target: PullRequestTarget) -> LoopLease:
        """Acquire one non-blocking lock per common Git directory/repository/PR."""
        return self._acquire(target)

    def acquire_recovery(self, target: PullRequestTarget, run_id: str) -> RecoveryLoopLease:
        """Keep prior ownership until an explicitly activated recovery checkpoint exists."""
        evidence = self.load_finalization(run_id, target)
        return cast(RecoveryLoopLease, self._acquire(target, prior=evidence.record))

    def _acquire(self, target: PullRequestTarget, *, prior: LoopRunRecord | None = None) -> LoopLease:
        lock_path, owner_path = self._lock_paths(target)
        lock_file: BinaryIO | None = None
        try:
            lock_file = lock_path.open("a+b")
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            if lock_file is not None:
                lock_file.close()
            raise LoopLockError(f"loop for {target.repository.value}#{target.number} is already active") from error
        except OSError as error:
            if lock_file is not None:
                lock_file.close()
            raise LoopStoreError("PR lock could not be acquired") from error
        assert lock_file is not None
        try:
            previous_owner = owner_path.read_bytes() if owner_path.exists() else None
        except OSError as error:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)
            lock_file.close()
            raise LoopStoreError("PR lock owner could not be read") from error
        if previous_owner is not None and not self._recoverable_owner(owner_path, prior):
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)
            lock_file.close()
            raise LoopLockError(
                f"an owner record already exists for {target.repository.value}#{target.number} "
                f"({owner_path}); confirm the previous controller and workers are stopped before recovery"
            )
        token = uuid.uuid4().hex
        payload = json.dumps(
            {
                "token": token,
                "pid": os.getpid(),
                "repository": target.repository.value,
                "pr_number": target.number,
                "session_dir": str(self.session_dir),
                "created_at": datetime.now(UTC).isoformat(),
            },
            sort_keys=True,
        ).encode("utf-8")
        if prior is not None:
            return RecoveryLoopLease(
                lock_file,
                owner_path,
                token,
                payload=payload,
                previous_owner=previous_owner,
                store=self,
                prior=prior,
            )
        try:
            _write_owner(owner_path, payload)
        except BaseException:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)
            lock_file.close()
            raise
        return LoopLease(lock_file, owner_path, token)

    @staticmethod
    def _recoverable_owner(owner_path: Path, prior: LoopRunRecord | None) -> bool:
        if prior is None:
            return False
        try:
            raw: object = json.loads(owner_path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                return False
            owner = cast(dict[str, object], raw)
            pid = owner.get("pid")
            if (
                type(pid) is not int
                or pid <= 0
                or owner.get("repository") != prior.target.repository.value
                or owner.get("pr_number") != prior.target.number
                or owner.get("session_dir") != str(prior.path.parent)
                or not owner.get("token")
            ):
                return False
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        except OSError, ValueError:
            return False
        return False

    def load_saved_run(self, run_id: str) -> LoopRunRecord:
        """Find a unique immutable prior ledger across canonical agent sessions."""
        self._validate_run_id(run_id)
        candidates: list[Path] = []
        base = self.main_root / "tmp" / "agents"
        if base.is_symlink():
            raise LoopStoreError("saved ledger root is unsafe")
        for directory in base.iterdir():
            if directory.is_symlink() or not directory.is_dir():
                continue
            path = directory / f"{run_id}.json"
            if path.is_symlink():
                raise LoopStoreError("saved ledger path is unsafe")
            if path.is_file():
                candidates.append(path)
        if len(candidates) != 1:
            raise LoopStoreError("saved run is missing or ambiguous")
        path = candidates[0]
        reader = LoopStore(self.main_root, session_dir_factory=lambda _root, _topic: path.parent)
        return reader.load_run(run_id)

    def load_finalization(
        self, run_id: str, target: PullRequestTarget, *, _seen: frozenset[str] = frozenset()
    ) -> FinalizationRecoveryEvidence:
        """Bind recovery to actual validated review/plan artifacts and durable checkpoints.

        Schema-v1 summaries without this evidence remain readable but cannot grant
        recovery authority. Neither a Boolean nor an arbitrary saved result suffices.
        """
        if run_id in _seen:
            raise LoopStoreError("saved finalization lineage contains a cycle")
        record = self.load_saved_run(run_id)
        if record.target != target:
            raise LoopStoreError("saved finalization target differs from requested target")
        checkpoints = [
            event
            for event in record.events
            if event.finalization_request is not None and event.finalization is not None
        ]
        if not checkpoints or checkpoints[0].kind is not LoopEventKind.FINALIZATION_STARTED:
            raise LoopStoreError("saved run has no supported finalization checkpoint")
        start, latest = checkpoints[0], checkpoints[-1]
        request, previous = latest.finalization_request, latest.finalization
        assert request is not None and previous is not None
        if request.reviewed_snapshot.base_branch is None:
            raise LoopStoreError("saved reviewed base branch identity is missing")
        if any(event.finalization_request != request for event in checkpoints):
            raise LoopStoreError("saved finalization evidence changed")
        if (
            request.target != target
            or not request.review_completed
            or previous.target != target
            or previous.reviewed_head_sha != request.reviewed_snapshot.head_sha
            or not start.context.same_iteration(latest.context)
        ):
            raise LoopStoreError("saved finalization identity/evidence is invalid")
        linked_references = None
        for checkpoint in checkpoints:
            result = checkpoint.finalization
            assert result is not None
            if (
                result.target != target
                or result.reviewed_head_sha != request.reviewed_snapshot.head_sha
                or not checkpoint.context.same_iteration(start.context)
            ):
                raise LoopStoreError("saved finalization checkpoint identity changed")
            if result.links_status.value == "succeeded":
                references = tuple(issue.reference for issue in result.issues)
                if linked_references is not None and linked_references != references:
                    raise LoopStoreError("saved Issue results differ from the premerge explicit link snapshot")
                linked_references = references
                if any(
                    issue.snapshot is None
                    or issue.snapshot.reference != issue.reference
                    or issue.previous_state != issue.snapshot.state
                    for issue in result.issues
                ):
                    raise LoopStoreError("saved premerge Issue snapshots are missing or inconsistent")
        if previous.merge_status.value == "succeeded" and (
            previous.links_status.value != "succeeded"
            or previous.verification_status.value != "succeeded"
            or previous.comment_status.value != "succeeded"
        ):
            raise LoopStoreError("confirmed merge lacks durable comment/link/verification gates")
        # Recovery runs link to the original evidence instead of fabricating another review.
        if start.previous_run_id is not None:
            original = self.load_finalization(start.previous_run_id, target, _seen=_seen | {run_id})
            if original.request != request:
                raise LoopStoreError("recovery evidence differs from prior reviewed request")
            if original.previous.links_status.value == "succeeded":
                linked_issues = tuple((issue.reference, issue.snapshot) for issue in original.previous.issues)
                for checkpoint in checkpoints:
                    result = checkpoint.finalization
                    assert result is not None
                    if (
                        result.links_status.value != "succeeded"
                        or tuple((issue.reference, issue.snapshot) for issue in result.issues) != linked_issues
                    ):
                        raise LoopStoreError("recovery Issue snapshots differ from prior explicit link evidence")
            return FinalizationRecoveryEvidence(
                record=record,
                workflow_record=original.workflow_record,
                request=request,
                previous=previous,
                settings=original.settings,
            )
        reviews = [
            event
            for event in record.events[: start.sequence - 1]
            if event.kind is LoopEventKind.REVIEW_COMPLETED and event.context.same_iteration(start.context)
        ]
        plans = [
            event
            for event in record.events[: start.sequence - 1]
            if event.kind is LoopEventKind.PLAN_COMPLETED and event.context.same_iteration(start.context)
        ]
        settings = next(
            (event.effective_settings for event in record.events if event.kind is LoopEventKind.RUN_STARTED), None
        )
        if (
            len(reviews) != 1
            or len(plans) != 1
            or reviews[0].review_manifest is None
            or plans[0].validated_plan is None
            or settings is None
        ):
            raise LoopStoreError("completed durable review/validated plan evidence is missing")
        manifest, plan = reviews[0].review_manifest, plans[0].validated_plan
        self.validate_manifest(manifest)
        plan = self.validate_plan(plan, context=plans[0].context, settings=settings, manifest=manifest)
        classifications = tuple(
            FindingClassification(
                finding_id=f.id,
                original_disposition=f.original_disposition,
                original_reason=f.reason,
                final_disposition=f.final_disposition,
                decision_reason=f.decision_reason,
            )
            for f in plan.findings
        )
        if (
            classifications != request.final_classifications
            or any(f.final_disposition in {Disposition.FIX, Disposition.HOLD} for f in classifications)
            or manifest.context.head_sha != request.reviewed_snapshot.head_sha
            or request.fixes_made
            != any(event.kind is LoopEventKind.PUSH_COMPLETED for event in record.events[: start.sequence - 1])
        ):
            raise LoopStoreError("saved review/plan does not prove zero effective Fix at this HEAD")
        pushes = tuple(
            event for event in record.events[: start.sequence - 1] if event.kind is LoopEventKind.PUSH_COMPLETED
        )
        history: list[FinalizationFixRecord] = []
        for push in pushes:
            implementation = next(
                (
                    event
                    for event in record.events
                    if event.kind is LoopEventKind.IMPLEMENTATION_STARTED
                    and event.context.same_iteration(push.context)
                ),
                None,
            )
            if push.commit_sha is None or implementation is None:
                raise LoopStoreError("successful push history is missing")
            ids = tuple(f for f in implementation.classifications if f.final_disposition is Disposition.FIX)
            history.append(
                FinalizationFixRecord(
                    round_number=push.context.round_number,
                    commit_sha=push.commit_sha,
                    native_fix_ids=tuple(f.finding_id for f in ids if f.original_disposition is Disposition.FIX),
                    hold_fix_ids=tuple(f.finding_id for f in ids if f.original_disposition is Disposition.HOLD),
                )
            )
        if request.fix_history != tuple(history):
            raise LoopStoreError("saved finalization fix/push history differs from the durable ledger")
        return FinalizationRecoveryEvidence(
            record=record, workflow_record=record, request=request, previous=previous, settings=settings
        )

    @staticmethod
    def _validate_run_id(run_id: str) -> str:
        if not _RUN_ID_PATTERN.fullmatch(run_id):
            raise LoopStoreError("run ID is not a safe ledger filename")
        return run_id

    def ledger_path(self, run_id: str) -> Path:
        return self.session_dir / f"{self._validate_run_id(run_id)}.json"

    def _persist(self, record: LoopRunRecord) -> None:
        path = self.ledger_path(record.run_id)
        payload = record.model_dump_json(indent=2).encode("utf-8")
        temporary: Path | None = None
        try:
            descriptor, name = tempfile.mkstemp(prefix=f".{record.run_id}.", suffix=".tmp", dir=self.session_dir)
            temporary = Path(name)
            with os.fdopen(descriptor, "wb") as stream:
                stream.write(payload)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, path)
            temporary = None
            directory_fd = os.open(self.session_dir, os.O_RDONLY)
            try:
                os.fsync(directory_fd)
            finally:
                os.close(directory_fd)
        except OSError as error:
            raise LoopStoreError("durable loop ledger could not be saved") from error
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
        self._records[record.run_id] = record.model_copy(update={"path": path})

    def begin_run(self, run_id: str, target: PullRequestTarget) -> None:
        """Create a new durable run ledger without overwriting previous run state."""
        self._validate_run_id(run_id)
        path = self.ledger_path(run_id)
        if path.exists():
            raise LoopStoreError("run ledger already exists")
        record = LoopRunRecord(
            run_id=run_id,
            target=target,
            created_at=datetime.now(UTC).isoformat(),
            state="running",
            path=path,
        )
        self._persist(record)

    def _current_record(self, run_id: str) -> LoopRunRecord:
        # Re-read on every update so external truncation or corruption is never overwritten.
        return self.load_run(run_id)

    def record_worker_requests(
        self,
        run_id: str,
        requests: tuple[tuple[str, str, LoopPhase, LoopContext, Path, str], ...],
    ) -> None:
        """Replace CURRENT requests, invalidating every request from the previous phase or round.

        Each entry is (request_id, slot_id, phase, context, session-relative path, sha256).
        """
        record = self._current_record(run_id)
        if record.state != "running":
            raise LoopStoreError("cannot register worker requests for a terminal run")
        _lock_path, owner_path = self._lock_paths(record.target)
        try:
            owner_value: object = json.loads(owner_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            raise LoopStoreError("active PR owner record is missing or invalid") from error
        if not isinstance(owner_value, dict):
            raise LoopStoreError("active PR owner record is invalid")
        owner = cast(dict[str, object], owner_value)
        token = owner.get("token")
        if (
            not isinstance(token, str)
            or owner.get("repository") != record.target.repository.value
            or owner.get("pr_number") != record.target.number
        ):
            raise LoopStoreError("active PR owner does not match the worker request target")

        pointers: list[CurrentWorkerRequest] = []
        for request_id, slot_id, phase, context, relative, expected_sha256 in requests:
            if context.run_id != run_id or context.target != record.target or context.phase is not phase:
                raise LoopStoreError("worker request context does not match the active run")
            if relative.is_absolute() or not relative.parts or any(part in {".", ".."} for part in relative.parts):
                raise LoopStoreError("worker request path is not a normalized session-relative path")
            lexical_path = self.session_dir
            try:
                for part in relative.parts:
                    lexical_path = lexical_path / part
                    if lexical_path.is_symlink():
                        raise ValueError("symlink in worker request path")
                resolved_path = lexical_path.resolve(strict=True)
                resolved_path.relative_to(self.session_dir)
                if not resolved_path.is_file():
                    raise ValueError("request is not a regular file")
                actual_sha256 = hashlib.sha256(resolved_path.read_bytes()).hexdigest()
            except (OSError, ValueError) as error:
                raise LoopStoreError("worker request file is missing or unsafe") from error
            if actual_sha256 != expected_sha256:
                raise LoopStoreError("worker request file hash does not match")
            pointers.append(
                CurrentWorkerRequest(
                    request_id=request_id,
                    slot_id=slot_id,
                    phase=phase,
                    context=context,
                    path=relative,
                    sha256=expected_sha256,
                    owner_token=token,
                )
            )
        self._persist(record.model_copy(update={"current_worker_requests": tuple(pointers)}))

    def append_event(self, run_id: str, event: LoopEvent) -> None:
        """Persist each typed state transition before its caller advances phases."""
        record = self._current_record(run_id)
        if record.state != "running" or record.summary is not None:
            raise LoopStoreError("cannot append to a terminal run ledger")
        if event.context.run_id != run_id or event.sequence != len(record.events) + 1:
            raise LoopStoreError("event run ID or sequence does not match the ledger")
        if event.context.target != record.target:
            raise LoopStoreError("event PR target does not match the ledger")
        self._persist(record.model_copy(update={"events": (*record.events, event)}))

    def make_summary(
        self,
        *,
        run_id: str,
        context: LoopContext,
        status: LoopStatus,
        rounds_completed: int,
        final_head_sha: str | None,
        last_reviewed_head_sha: str | None = None,
        settings: EffectiveLoopSettings | None = None,
        spec_paths: tuple[Path, ...] = (),
        log_paths: tuple[Path, ...] = (),
        detail: str = "",
        implementation_starts: int = 0,
        final_review_completed: bool = False,
        stop_reason: str | None = None,
        retained_worktrees: tuple[Path, ...] = (),
        rounds: tuple[LoopRoundSummary, ...] = (),
        disposition_counts: tuple[DispositionCount, ...] = (),
    ) -> LoopSummary:
        """Build a typed summary with the run identity bound to its context."""
        if context.run_id != run_id:
            raise LoopStoreError("summary context run ID does not match")
        return LoopSummary(
            context=context,
            status=status,
            rounds_completed=rounds_completed,
            final_head_sha=final_head_sha,
            last_reviewed_head_sha=last_reviewed_head_sha,
            settings=settings,
            spec_paths=spec_paths,
            log_paths=log_paths,
            detail=detail,
            implementation_starts=implementation_starts,
            final_review_completed=final_review_completed,
            stop_reason=stop_reason,
            retained_worktrees=retained_worktrees,
            rounds=rounds,
            disposition_counts=disposition_counts,
        )

    def finish(self, summary: LoopSummary) -> None:
        """Durably mark a run terminal while retaining the full event history."""
        record = self._current_record(summary.context.run_id)
        if record.state != "running" or summary.context.target != record.target:
            raise LoopStoreError("terminal summary does not match an active run")
        state = summary.status.value
        log_paths = list(summary.log_paths)
        known_logs = set(log_paths)
        for path in self._run_log_paths(record.run_id):
            if path not in known_logs:
                known_logs.add(path)
                log_paths.append(path)
        if tuple(log_paths) != summary.log_paths:
            summary = summary.model_copy(update={"log_paths": tuple(log_paths)})
        self._persist(record.model_copy(update={"state": state, "summary": summary, "current_worker_requests": ()}))

    def _run_log_paths(self, run_id: str) -> tuple[Path, ...]:
        logs_root = self.session_dir / "logs"
        if logs_root.is_symlink() or not logs_root.is_dir():
            return ()
        candidates = list(logs_root.glob(f"{run_id}-*.log"))
        phase_log_root = logs_root / run_id
        if not phase_log_root.is_symlink() and phase_log_root.is_dir():
            candidates.extend(phase_log_root.rglob("*.log"))
        safe_paths: list[Path] = []
        for path in sorted(set(candidates)):
            try:
                unsafe_parent = False
                for parent in path.parents:
                    if parent == logs_root.parent:
                        break
                    if parent.is_symlink():
                        unsafe_parent = True
                        break
                if path.is_symlink() or unsafe_parent:
                    continue
                resolved = path.resolve(strict=True)
                resolved.relative_to(self.session_dir)
                if resolved.is_file():
                    safe_paths.append(path)
            except OSError, ValueError:
                continue
        return tuple(safe_paths)

    def load_run(self, run_id: str) -> LoopRunRecord:
        """Read and validate the on-disk ledger; malformed state is never ignored."""
        path = self.ledger_path(run_id)
        try:
            raw_payload: object = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(raw_payload, dict):
                raise ValueError("ledger root is not an object")
            payload = cast(dict[str, object], raw_payload)
            if payload.get("schema_version") != 1:
                raise ValueError("ledger schema version is missing or unsupported")
            raw_events = payload.get("events", [])
            if not isinstance(raw_events, list):
                raise ValueError("ledger events are not a list")
            for raw_event in cast(list[object], raw_events):
                if not isinstance(raw_event, dict):
                    raise ValueError("ledger event is not an object")
                event = cast(dict[str, object], raw_event)
                raw_context = event.get("context")
                if "schema_version" not in event or not isinstance(raw_context, dict):
                    raise ValueError("event schema version is missing")
                if "schema_version" not in cast(dict[str, object], raw_context):
                    raise ValueError("event context schema version is missing")
            raw_requests = payload.get("current_worker_requests", [])
            if not isinstance(raw_requests, list):
                raise ValueError("current worker requests are not a list")
            for raw_request in cast(list[object], raw_requests):
                if not isinstance(raw_request, dict):
                    raise ValueError("current worker request is not an object")
                request = cast(dict[str, object], raw_request)
                raw_context = request.get("context")
                if "schema_version" not in request or not isinstance(raw_context, dict):
                    raise ValueError("current worker request schema version is missing")
                if "schema_version" not in cast(dict[str, object], raw_context):
                    raise ValueError("current worker request context schema version is missing")
            raw_summary = payload.get("summary")
            if raw_summary is not None:
                if not isinstance(raw_summary, dict):
                    raise ValueError("ledger summary is not an object")
                summary = cast(dict[str, object], raw_summary)
                raw_context = summary.get("context")
                if "schema_version" not in summary or not isinstance(raw_context, dict):
                    raise ValueError("summary schema version is missing")
                if "schema_version" not in cast(dict[str, object], raw_context):
                    raise ValueError("summary context schema version is missing")
            record = LoopRunRecord.model_validate(payload)
        except (OSError, ValueError, ValidationError, TypeError) as error:
            raise LoopStoreError("durable loop ledger is missing or invalid") from error
        if record.run_id != run_id or record.path != path:
            raise LoopStoreError("durable loop ledger identity does not match its path")
        self._records[run_id] = record
        return record

    def validate_manifest(self, manifest: ReviewManifest) -> None:
        """Recheck all review input paths and hashes against the canonical main root."""
        try:
            validate_manifest_inputs(manifest, root=self.main_root)
        except Exception as error:
            raise LoopStoreError("review manifest inputs are missing or invalid") from error

    def validate_plan(
        self,
        plan: LoopPlan,
        *,
        context: LoopContext,
        settings: EffectiveLoopSettings,
        manifest: ReviewManifest,
    ) -> LoopPlan:
        """Validate plan semantics, reviewed inputs, and canonical parent Spec bytes."""
        try:
            return validate_plan_artifacts(
                plan,
                context=context,
                settings=settings,
                manifest=manifest,
                root=self.main_root,
            )
        except Exception as error:
            raise LoopStoreError("plan or its durable artifacts are missing or invalid") from error
