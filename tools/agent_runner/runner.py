"""Synchronous workflows with isolated retained attempts and role-scoped deadlines.

The role deadline starts after acquiring the concurrency slot and covers worktree
creation, preparation, and every explicit fallback. Process teardown may exceed
it. Adapters are trusted integrations, not a security sandbox.
"""

import asyncio
import json
import os
import re
import tempfile
import threading
import time
import unicodedata
import uuid
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from itertools import combinations_with_replacement
from pathlib import Path
from typing import TypedDict, cast, get_args

from pydantic import ValidationError

from tools.agent_runner import responses
from tools.agent_runner.adapters import (
    Adapter,
    AdapterContext,
    AdapterOutcome,
    JsonReason,
    LaunchSpec,
    ResponseError,
    load_adapter,
)
from tools.agent_runner.config import check_depth, validate_config
from tools.agent_runner.diagnostics import (
    classify_directory_error,
    classify_worktree_exception,
    diagnose_preparation_worktree,
    valid_preparation_diagnostic,
)
from tools.agent_runner.environ import literal_environ, secret_values
from tools.agent_runner.liveness import RUNS_ENV, chain_runs, write_run_stamp
from tools.agent_runner.models import (
    Agent,
    Attempt,
    BatchResult,
    CollectionDiagnostic,
    Config,
    Identity,
    Payload,
    PayloadCheckDiagnostic,
    PreparationDiagnostic,
    Receipt,
    Request,
    ResponseRecord,
    Result,
    ResultDiagnostic,
    ResultError,
    ResultShape,
    Runtime,
    State,
    TokenUsage,
)
from tools.agent_runner.process import execute, redact_file
from tools.agent_runner.receipts import read_receipt
from tools.agent_runner.workspace import (
    WorkspaceError,
    audit_checkouts,
    blocks_acceptance,
    prepare_worktree,
    resolve_revision,
    snapshot_checkouts,
)


class _Paths(TypedDict, total=False):
    work_dir: Path
    stdout_path: Path
    stderr_path: Path
    request_path: Path


class RunnerError(Exception):
    """An operation category with no input values or underlying diagnostics."""

    def __init__(self, category: str = "invalid_input") -> None:
        self.category = (
            category if category in {"invalid_input", "output_io", "workspace", "runner_failed"} else "runner_failed"
        )
        super().__init__(f"agent-runner error: {self.category}")


_REDACTED = "[REDACTED]"
_ESCAPES = {'"': '"', "\\": "\\", "/": "/", "b": "\b", "f": "\f", "n": "\n", "r": "\r", "t": "\t"}
_HEX4 = re.compile(r"[0-9a-fA-F]{4}")


def _replace_literals(value: str, secrets: Sequence[str]) -> str:
    if not secrets:
        return value
    return re.sub("|".join(re.escape(secret) for secret in secrets), _REDACTED, value)


def _scrub(value: object, secrets: set[str]) -> object:
    if isinstance(value, str):
        return _replace_literals(value, sorted(secrets, key=len, reverse=True))
    if isinstance(value, dict):
        return {
            cast(str, _scrub(key, secrets)): _scrub(child, secrets)
            for key, child in cast(dict[str, object], value).items()
        }
    if isinstance(value, list):
        return [_scrub(child, secrets) for child in cast(list[object], value)]
    return value


def _decoded(text: str) -> tuple[str, list[int], list[int]]:
    """Interpret JSON escapes and map each decoded character to its original span."""
    chars: list[str] = []
    starts: list[int] = []
    ends: list[int] = []
    index = 0
    while index < len(text):
        char, end = text[index], index + 1
        if char == "\\" and end < len(text):
            marker = text[end]
            if marker in _ESCAPES:
                char, end = _ESCAPES[marker], index + 2
            elif marker == "u" and _HEX4.fullmatch(text, index + 2, index + 6):
                code, end = int(text[index + 2 : index + 6], 16), index + 6
                if 0xD800 <= code < 0xDC00 and text.startswith("\\u", end) and _HEX4.fullmatch(text, end + 2, end + 6):
                    low = int(text[end + 2 : end + 6], 16)
                    if 0xDC00 <= low < 0xE000:
                        code, end = 0x10000 + ((code - 0xD800) << 10) + (low - 0xDC00), end + 6
                char = chr(code)
        chars.append(char)
        starts.append(index)
        ends.append(end)
        index = end
    return "".join(chars), starts, ends


def _literal_spans(text: str, literal: str) -> Iterator[tuple[int, int]]:
    index = text.find(literal)
    while index != -1:
        yield index, index + len(literal)
        # Include overlaps so redacting one occurrence cannot leave part of another.
        index = text.find(literal, index + 1)


def _has_overlapping_secrets(secrets: set[str]) -> bool:
    forms = secrets | {
        json.dumps(secret, ensure_ascii=ascii_only)[1:-1] for secret in secrets for ascii_only in (True, False)
    }
    for left, right in combinations_with_replacement(forms, 2):
        if left != right and (left in right or right in left):
            return True
        # Proper prefixes and suffixes can overlap even for two occurrences of the same form.
        for length in range(1, min(len(left), len(right))):
            if left.endswith(right[:length]) or right.endswith(left[:length]):
                return True
    return False


def _redact_text(value: str, secrets: set[str]) -> str:
    literals = secrets - {""}
    if not literals:
        return value
    # A stream replacement may hide only part of an overlapping secret.
    # The original span cannot be recovered reliably from the marker.
    if _REDACTED in value and _has_overlapping_secrets(literals):
        raise ValueError("cannot verify pre-redacted diagnostic text")
    spans = [span for literal in literals for span in _literal_spans(value, literal)]
    if "\\" in value:
        decoded, starts, ends = _decoded(value)
        spans.extend(
            (starts[start], ends[end - 1]) for literal in literals for start, end in _literal_spans(decoded, literal)
        )
    if not spans:
        return value
    spans.sort()
    ordered_spans = iter(spans)
    chunks: list[str] = []
    start, end = next(ordered_spans)
    cursor = 0
    for next_start, next_end in ordered_spans:
        if next_start < end:
            end = max(end, next_end)
        else:
            chunks.extend((value[cursor:start], _REDACTED))
            cursor, start, end = end, next_start, next_end
    chunks.extend((value[cursor:start], _REDACTED, value[end:]))
    return "".join(chunks)


def _truncate_utf8(text: str, limit: int = 128 * 1024) -> tuple[str, int, bool]:
    encoded = text.encode("utf-8")
    if len(encoded) <= limit:
        return text, len(encoded), False
    return encoded[:limit].decode("utf-8", errors="ignore"), len(encoded), True


def _scrub_result_diagnostic(diagnostic: ResultDiagnostic, secrets: set[str]) -> ResultDiagnostic:
    def short(text: str | None) -> str | None:
        if text is None:
            return None
        redacted = _redact_text(text, secrets)[:1000]
        redacted.encode("utf-8")  # Reject unpaired surrogates before batch serialization.
        return redacted

    check = diagnostic.payload_check
    try:
        response, length, truncated = (
            _truncate_utf8(_redact_text(diagnostic.response, secrets))
            if diagnostic.response is not None
            else (None, None, False)
        )
        return ResultDiagnostic(
            response=response,
            response_length=length,
            response_truncated=truncated,
            errors=[
                ResultError(check=error.check, field=short(error.field), detail=short(error.detail))
                for error in diagnostic.errors
            ],
            payload_check=(
                PayloadCheckDiagnostic(
                    outcome=check.outcome,
                    exception_type=short(check.exception_type),
                    problems=[cast(str, short(problem)) for problem in check.problems],
                )
                if check is not None
                else None
            ),
        )
    except Exception:
        return ResultDiagnostic(
            errors=[ResultError(check=error.check) for error in diagnostic.errors]
            + [ResultError(check="redaction_failed")],
            payload_check=PayloadCheckDiagnostic(outcome=check.outcome) if check is not None else None,
        )


EXCEPTIONS_HEADING = "Caller-authorized exceptions to the rules above (only these; everything else stays forbidden):"


def _single_line(value: object) -> bool:
    """One trimmed line without control characters, so a value cannot add or reshape work-scope lines.

    Non-ASCII spaces (U+3000, NBSP) stay valid: review directories take them from branch names.
    """
    return (
        type(value) is str
        and value != ""
        and value == value.strip()
        and value.splitlines() == [value]
        and not any(unicodedata.category(character) == "Cc" for character in value)
    )


_STATES = frozenset(get_args(State))
_RESULT_FAILURES = frozenset({"response_failed", "invalid_result", "missing_result"})
# Collector refusals raised after the final response itself was confirmed. Any other
# reason (agy's incomplete or unsuccessful stream, for example) leaves it unconfirmed.
_CONFIRMED_RESPONSE_REASONS = frozenset({"invalid_response", "receipt_present", "receipt_unavailable"})


def _reported(outcome: AdapterOutcome, receipt: Receipt | None) -> State | None:
    """Keep the adapter's earlier classification for diagnostics, ignoring non-State values."""
    if isinstance(outcome.reported_state, str) and outcome.reported_state in _STATES:
        return outcome.reported_state
    if outcome.state is not None and outcome.state != "success":
        return outcome.state
    return receipt.status if receipt is not None else outcome.state


def _collection_diagnostic(outcome: AdapterOutcome) -> CollectionDiagnostic | None:
    """Keep only a well-formed finite diagnostic; an invalid one never changes acceptance.

    CollectionDiagnostic revalidates existing instances, so values set after
    construction (model_copy, model_construct) are checked here too.
    """
    if outcome.collection_diagnostic is None:
        return None
    try:
        return CollectionDiagnostic.model_validate(outcome.collection_diagnostic)
    except Exception:
        return None


@dataclass(slots=True)
class _Collected:
    state: State = "invalid_result"
    identity: Identity = field(default_factory=Identity)
    payload: Payload = None
    reported: State | None = None
    denied_tools: list[str] = field(default_factory=list[str])
    collection_diagnostic: CollectionDiagnostic | None = None
    token_usage: TokenUsage = field(default_factory=lambda: TokenUsage(unmeasured_reason="not_collected"))
    response: str | None = None
    findings: list[ResultError] = field(default_factory=list[ResultError])
    check: PayloadCheckDiagnostic | None = None


def _receipt_errors(exc: ValidationError) -> list[ResultError]:
    return [
        ResultError(check="receipt_invalid", field=".".join(map(str, error["loc"])), detail=error["type"])
        for error in exc.errors(include_input=False, include_url=False, include_context=False)
    ]


def _check_payload(payload_check: Callable[[Payload], object], payload: Payload) -> PayloadCheckDiagnostic | None:
    """Return no refusal when the caller explicitly accepts the payload."""
    try:
        verdict = payload_check(payload)
        if verdict is True:
            return None
        if verdict is False:
            return PayloadCheckDiagnostic(outcome="false")
        if isinstance(verdict, (list, tuple)):
            problems = list(cast(Sequence[object], verdict))
            if problems and all(isinstance(problem, str) for problem in problems):
                return PayloadCheckDiagnostic(outcome="problems", problems=cast(list[str], problems))
        return PayloadCheckDiagnostic(outcome="other")
    except Exception as error:
        # A caller refusal is not an adapter failure; keep identity but no exception text.
        return PayloadCheckDiagnostic(outcome="exception", exception_type=type(error).__name__)


def _collect(
    adapter: Adapter,
    context: AdapterContext,
    stdout: Path,
    stderr: Path,
    payload_check: Callable[[Payload], object] | None,
) -> _Collected:
    collected = _Collected(check=PayloadCheckDiagnostic(outcome="skipped") if payload_check is not None else None)
    findings = collected.findings
    try:
        # Validate regular, bounded file content before a collector can open it.
        try:
            receipt = read_receipt(context.receipt_path)
        except ValidationError as error:
            findings.extend(_receipt_errors(error))
            return collected
        try:
            outcome = adapter.collect(context, stdout, stderr)
            try:
                # Reference only: a malformed measurement must not reject the outcome.
                usage = cast(object, outcome.token_usage)
                if isinstance(usage, TokenUsage):
                    collected.token_usage = TokenUsage.model_validate(usage.model_dump(warnings=False))
            except Exception:
                pass
        finally:
            # The adapter can select the response and then raise while building a receipt.
            sink = context.response_sink
            collected.response = sink.text if isinstance(sink.text, str) else None
            if sink.error is not None and sink.error in get_args(ResponseError):
                reason = (
                    sink.json_reason
                    if sink.error == "json_object" and sink.json_reason in get_args(JsonReason)
                    else None
                )
                findings.append(ResultError(check=sink.error, detail=reason))
        identity = Identity.model_validate(outcome.identity.model_dump(warnings=False))
        # Reference record only; ignore non-str entries like non-State reported_state.
        denied = [name for name in cast(list[object], outcome.denied_tools) if isinstance(name, str)]
        diagnostic = _collection_diagnostic(outcome)
        if diagnostic is not None and diagnostic.reason is not None:
            findings.append(ResultError(check="collection", detail=diagnostic.reason))
        failure = outcome.state
        try:
            allowed_state = failure in {
                None,
                "success",
                "awaiting_authentication",
                "awaiting_approval",
                "response_failed",
                "interrupted",
            }
        except TypeError:
            # An unhashable state previously failed before preserving outcome metadata.
            findings.append(ResultError(check="adapter_state"))
            return collected
        if allowed_state and receipt is None and outcome.receipt is not None:
            try:
                receipt = Receipt.model_validate(outcome.receipt.model_dump(warnings=False))
            except ValidationError as error:
                findings.extend(_receipt_errors(error))
                return collected
        collected.identity, collected.denied_tools, collected.collection_diagnostic = identity, denied, diagnostic
        if not allowed_state:
            findings.append(ResultError(check="adapter_state", detail=failure if isinstance(failure, str) else None))
            return collected
        collected.reported = _reported(outcome, receipt)
        if receipt is None:
            findings.append(ResultError(check="receipt_missing"))
            collected.state = "missing_result" if failure is None or failure == "success" else failure
            return collected
        request = context.request
        mismatches = [
            name
            for name in ("run_id", "request_id", "agent_id", "role")
            if getattr(receipt, name) != getattr(request, name)
        ]
        findings.extend(ResultError(check="receipt_mismatch", field=name) for name in mismatches)
        if receipt.status == "success":
            payload = receipt.payload
            if payload is None:
                findings.append(ResultError(check="payload_empty"))
                return collected
            if context.role.result_shape == "json":
                valid_shape = isinstance(payload, dict)
                nonempty = bool(payload)
            else:
                valid_shape = isinstance(payload, str)
                nonempty = isinstance(payload, str) and bool(payload.strip())
            if not valid_shape:
                findings.append(ResultError(check="payload_shape"))
                return collected
            if not nonempty:
                findings.append(ResultError(check="payload_empty"))
                return collected
            if not mismatches and payload_check is not None:
                collected.check = _check_payload(payload_check, payload)
                if collected.check is not None:
                    findings.append(ResultError(check="payload_check"))
                    return collected
        if not mismatches:
            collected.state = receipt.status if failure is None or failure == "success" else failure
            collected.payload = receipt.payload
        return collected
    except Exception as error:
        # Preserve the existing state/metadata defaults on exceptions without exposing exception text.
        findings.append(ResultError(check="collect_exception", detail=type(error).__name__))
        missing = isinstance(error, FileNotFoundError)
        if missing:
            findings.append(ResultError(check="receipt_missing"))
        return _Collected(
            state="missing_result" if missing else "invalid_result",
            response=collected.response,
            findings=findings,
            check=collected.check,
            token_usage=collected.token_usage,
        )


def _without_venv_bin(path: str, virtual_env: str) -> str:
    """Drop every PATH entry naming the venv's bin, keeping the other entries and their order."""
    venv_bin = os.path.normpath(os.path.join(virtual_env, "bin"))
    return os.pathsep.join(part for part in path.split(os.pathsep) if os.path.normpath(part) != venv_bin)


def agent_environment(ambient: Mapping[str, str], agent: Agent) -> dict[str, str]:
    """The agent's child environment: PATH and the allowlisted names that are set.

    An inherited PATH loses the bin of the venv that runs the runner (VIRTUAL_ENV),
    so an agent in a worktree without a .venv does not silently use its tools.
    """
    environment = {"PATH": os.defpath}
    environment.update({name: ambient[name] for name in agent.env if name in ambient and not name.startswith("GIT_")})
    venv = ambient.get("VIRTUAL_ENV")
    if venv and "PATH" in agent.env and "PATH" in ambient:
        environment["PATH"] = _without_venv_bin(environment["PATH"], venv)
    return environment


def _subject_references(value: object) -> tuple[str, ...]:
    if isinstance(value, str) or not isinstance(value, Sequence):
        raise RunnerError()
    checked: list[str] = []
    for ref in cast(Sequence[object], value):
        if not isinstance(ref, str) or responses.SUBJECT_REFERENCE.fullmatch(ref) is None:
            raise RunnerError()
        checked.append(ref)
    return tuple(checked)


@dataclass(frozen=True, slots=True)
class _PendingResponse:
    text: str | None
    final_unconfirmed: bool
    number: int
    runtime: Runtime
    result_shape: ResultShape


def _retain_responses(
    results: list[Result],
    pending: dict[Path, _PendingResponse],
    *,
    run_id: str,
    workflow: str,
    prompt: str,
    references: tuple[str, ...],
    secrets: set[str],
    response_store: Path | None,
) -> None:
    store: Path | None = None
    store_resolved = False
    try:
        template = responses.template_agents() if pending else {}
    except Exception:
        template = None
    try:
        prompt_refs = responses.prompt_references(prompt) if pending else []
    except Exception:
        prompt_refs = None

    def redact(value: str) -> str:
        redacted = _redact_text(value, secrets)
        # A credential can itself be part of the replacement marker.
        if any(secret in redacted for secret in secrets):
            raise ValueError("cannot retain redacted text")
        return redacted

    def retain(result: Result, item: Attempt, collected: _PendingResponse) -> ResponseRecord:
        nonlocal store, store_resolved
        if not item.stop_confirmed:
            return ResponseRecord(state="skipped", reason="stop_unconfirmed")
        if item.sensitive_paths:
            return ResponseRecord(state="skipped", reason="sensitive")
        if collected.text is None or collected.final_unconfirmed:
            return ResponseRecord(state="skipped", reason="no_response")
        if template is None:
            return ResponseRecord(state="failed", reason="template_unreadable")
        if template.get(item.agent_id) != collected.runtime:
            return ResponseRecord(state="skipped", reason="not_in_template")
        if not store_resolved:
            # Only an eligible attempt triggers store lookup and end-of-batch pruning.
            store_resolved = True
            try:
                store = responses.default_store() if response_store is None else response_store.absolute()
            except Exception:
                store = None
        if prompt_refs is None:
            return ResponseRecord(state="failed", reason="redaction_failed")
        try:
            text = redact(collected.text)
            subjects = [redact(ref) for ref in references]
            prompt_references = [redact(ref) for ref in prompt_refs]
        except Exception:
            return ResponseRecord(state="failed", reason="redaction_failed")
        if store is None:
            return ResponseRecord(state="failed", reason="store_unavailable")
        path = responses.write_entry(
            store,
            responses.ResponseEntry(
                schema_version=1,
                saved_at=datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z"),
                run_id=run_id,
                request_id=result.request_id,
                attempt=collected.number,
                workflow=workflow,
                role=result.role,
                agent_id=item.agent_id,
                runtime=collected.runtime,
                result_shape=collected.result_shape,
                state=item.state,
                subject_references=subjects,
                prompt_references=prompt_references,
                response=text,
                response_length=len(text.encode("utf-8")),
            ),
        )
        return ResponseRecord(state="saved", path=path)

    for result in results:
        for item in result.attempts:
            if item.request_path is None or (collected := pending.pop(item.request_path, None)) is None:
                continue
            try:
                item.response_record = retain(result, item, collected)
            except responses.StoreUnavailable:
                item.response_record = ResponseRecord(state="failed", reason="store_unavailable")
            except Exception:
                item.response_record = ResponseRecord(state="failed", reason="write_failed")
    if store is not None:
        try:
            responses.prune(store, today=datetime.now(UTC).date())
        except Exception:
            pass


def run_workflow(
    config: Config,
    workflow: str,
    prompt: str,
    repository: Path,
    *,
    revision: str = "HEAD",
    concurrency: int = 2,
    output_dir: Path | None = None,
    cancel: threading.Event | None = None,
    adapter_loader: Callable[[str], Adapter] = load_adapter,
    environment: Mapping[str, str] | None = None,
    write_exceptions: Sequence[str] = (),
    payload_check: Callable[[Payload], object] | None = None,
    references: Sequence[str] = (),
    response_store: Path | None = None,
) -> BatchResult:
    """Execute a batch synchronously; keep every artifact/worktree, even on failure.

    Only named environment variables are inherited (excluding Git routing), with
    os.defpath as the PATH default; an inherited PATH loses the bin of the venv that
    runs the runner (VIRTUAL_ENV). Adapter additions are explicit; child depth
    is always forced to the caller's depth + 1. Children inherit a run marker for
    later stop checks. Caller-chosen paths and request prompts are intentional
    artifacts; environment values never enter request.json or error diagnostics.
    write_exceptions are caller-authorized exceptions listed verbatim under the
    work-scope lines, one per line; the runner neither interprets nor enforces them.
    payload_check, when given, checks each well-shaped success payload from a
    matching receipt before redaction. Only True accepts it; any other return or an
    exception is invalid_result and allows the next explicit fallback. A nonempty
    list or tuple of strings supplies problems for the redacted result diagnostic.
    references are canonical GitHub PR or issue URLs attached only to retained responses.
    response_store overrides the default private response directory in the main worktree.
    """
    started = time.monotonic()
    depth = check_depth()
    config = validate_config(config, workflow)
    # A bare string is also a Sequence[str]; never list it one character per line.
    exceptions = () if isinstance(write_exceptions, str) else tuple(write_exceptions)
    subject_references = _subject_references(references)
    if (
        type(concurrency) is not int
        or concurrency < 1
        or type(prompt) is not str
        or isinstance(write_exceptions, str)
        or not all(_single_line(item) for item in exceptions)
    ):
        raise RunnerError()
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        pass
    else:
        raise RunnerError()
    try:
        repository = repository.absolute()
        commit = resolve_revision(repository, revision)
        before = snapshot_checkouts(repository)
    except WorkspaceError:
        raise RunnerError("workspace") from None
    try:
        if output_dir is None:
            artifact_dir = Path(tempfile.mkdtemp(prefix="agent-workspace-agent-runner-", dir="/tmp"))
        else:
            artifact_dir = output_dir.absolute()
            # mkdir without exist_ok rejects existing directories AND dangling links.
            artifact_dir.mkdir(mode=0o700)
        run_id = uuid.uuid4().hex
        write_run_stamp(artifact_dir, run_id)
    except OSError:
        raise RunnerError("output_io") from None
    event = cancel if cancel is not None else threading.Event()
    selected = config.workflows[workflow]
    # Checkout helpers inherit the safe Git environment, not the agent's
    # allowlist. Children inherit the literal exec environment; ambient
    # credentials from either source are scrubbed from retained artifacts.
    ambient = {**literal_environ(), **(environment or {})}
    runs = chain_runs(run_id, ambient.get(RUNS_ENV))
    secrets = secret_values(dict(os.environ)) | secret_values(ambient)
    # Keep raw diagnostics and responses internal until every attempt has contributed its secrets.
    pending_diagnostics: dict[Path, ResultDiagnostic] = {}
    pending_responses: dict[Path, _PendingResponse] = {}

    async def attempt(role_name: str, agent_id: str, request_id: str, number: int, until: float) -> Attempt:
        attempt_started = time.monotonic()
        paths: _Paths = {}

        def finished(
            state: State,
            *,
            stop: bool = True,
            exit_code: int | None = None,
            preparation_diagnostic: PreparationDiagnostic | None = None,
        ) -> Attempt:
            return Attempt(
                agent_id=agent_id,
                state=state,
                elapsed_seconds=time.monotonic() - attempt_started,
                stop_confirmed=stop,
                exit_code=exit_code,
                preparation_diagnostic=preparation_diagnostic,
                token_usage=TokenUsage(unmeasured_reason="not_collected"),
                **paths,
            )

        if event.is_set():
            return finished("interrupted")
        if time.monotonic() >= until:
            return finished("timed_out")
        agent = config.agents[agent_id]
        role = config.roles[role_name]
        try:
            adapter = adapter_loader(agent.runtime)
            if adapter.capabilities.noninteractive is not True or adapter.capabilities.stdin is not True:
                return finished("unsupported")
        except Exception:
            return finished("unsupported")
        directory = artifact_dir / request_id / f"attempt-{number}"
        work_dir = directory / "worktree"
        stdout_path, stderr_path = directory / "stdout.log", directory / "stderr.log"
        request_path = directory / "request.json"
        prep_stdout, prep_stderr = directory / "worktree.stdout.log", directory / "worktree.stderr.log"
        paths.update(
            work_dir=work_dir,
            stdout_path=prep_stdout,
            stderr_path=prep_stderr,
            request_path=request_path,
        )
        try:
            directory.mkdir(parents=True, mode=0o700)
        except Exception as error:
            return finished("launch_failed", preparation_diagnostic=classify_directory_error(error))
        try:
            preparation = await prepare_worktree(
                repository,
                commit,
                work_dir,
                deadline_seconds=until - time.monotonic(),
                cancel=event,
                stdout_path=prep_stdout,
                stderr_path=prep_stderr,
                secrets=tuple(secrets),
                common_dir=before.common_dir,
                extra_env={RUNS_ENV: runs},
            )
        except Exception as error:
            return finished("launch_failed", preparation_diagnostic=classify_worktree_exception(error))
        if preparation.state is not None or not preparation.stop_confirmed or preparation.exit_code != 0:
            state = preparation.state or "response_failed"
            candidate = finished(state, stop=preparation.stop_confirmed, exit_code=preparation.exit_code)
            diagnostic = valid_preparation_diagnostic(
                diagnose_preparation_worktree(candidate, artifact_dir, process_state=preparation.state)
            )
            return candidate.model_copy(update={"preparation_diagnostic": diagnostic})
        try:
            remaining = until - time.monotonic()
            if event.is_set():
                return finished("interrupted")
            if remaining <= 0:
                return finished("timed_out")
            paths.update(stdout_path=stdout_path, stderr_path=stderr_path)
            instructions = (
                f"Work in this worktree only: {work_dir}. Do not modify other checkouts.\n"
                f"writes={role.writes}: {'changes are permitted here' if role.writes else 'do not modify files'}. "
                "This is an instruction, not a sandbox.\n"
            )
            if exceptions:
                instructions += EXCEPTIONS_HEADING + "\n" + "".join(f"- {item}\n" for item in exceptions)
            instructions += "\n"
            request = Request(
                run_id=run_id,
                request_id=request_id,
                agent_id=agent_id,
                role=role_name,
                work_dir=work_dir,
                prompt=instructions + prompt,
                deadline_seconds=remaining,
                result_shape=role.result_shape,
            )
            request_path.write_text(request.model_dump_json(), encoding="utf-8")
            env = agent_environment(ambient, agent)
            context = AdapterContext(
                request,
                agent,
                role,
                work_dir,
                directory / "receipt.json",
                environment=env,
            )
            spec = adapter.prepare(context)
            if context.receipt_path.exists() or context.receipt_path.is_symlink():
                pending_diagnostics[request_path] = ResultDiagnostic(errors=[ResultError(check="receipt_preexisting")])
                return finished("invalid_result")
            if not spec.argv or any(argument == prompt or request.prompt in argument for argument in spec.argv):
                return finished("launch_failed")
            env.update({name: value for name, value in spec.env.items() if not name.startswith("GIT_")})
            secrets.update(secret_values(spec.env))
            env["AGENT_RUNNER_DEPTH"] = str(depth + 1)
            env[RUNS_ENV] = runs
            # execute merges spec.env last; consume additions here to protect both runner markers.
            safe_spec = LaunchSpec(spec.argv, spec.stdin)
        except Exception:
            return finished("launch_failed")
        if event.is_set():
            return finished("interrupted")
        remaining = until - time.monotonic()
        if remaining <= 0:
            return finished("timed_out")
        process = await execute(
            safe_spec,
            cwd=work_dir,
            env=env,
            deadline_seconds=remaining,
            stdout_path=stdout_path,
            stderr_path=stderr_path,
            cancel=event,
            secrets=tuple(secrets),
        )
        sensitive_paths: list[Path] = []
        collected = _Collected(state="response_failed")
        export_path = context.receipt_path.parent / "export.json" if agent.runtime == "devin" else None
        if process.stop_confirmed:
            # Devin leaves an ATIF export next to the receipt; inherited values can
            # be repeated in the final answer, history, and tool arguments. Redact
            # it like the receipt, before any collection reads it.
            if export_path is not None and not redact_file(export_path, tuple(secrets)):
                # Only a provably redacted managed file may reach a collector.
                sensitive_paths.append(export_path)
            else:
                collected = _collect(adapter, context, stdout_path, stderr_path, payload_check)
                if process.state == "launch_failed":
                    # Keep the other diagnostics, but no runtime output was produced.
                    collected.token_usage = TokenUsage(unmeasured_reason="not_collected")
            if not redact_file(context.receipt_path, tuple(secrets)):
                sensitive_paths.append(context.receipt_path)
            if sensitive_paths:
                collected.response = None
                collected.findings.append(ResultError(check="redaction_failed"))
        else:
            # A live writer may hold a FIFO or replace the receipt. Never read or
            # rewrite its files before independent stop evidence is available.
            collected.findings.append(ResultError(check="stop_unconfirmed"))
            sensitive_paths.append(context.receipt_path)
            if export_path is not None:
                sensitive_paths.append(export_path)
        state = collected.state
        if process.state in {"timed_out", "launch_failed"}:
            state = process.state
        elif event.is_set() or process.state == "interrupted":
            state = "interrupted"
        elif not process.stop_confirmed or (sensitive_paths and state == "success"):
            state = "response_failed"
        elif process.state is not None or process.exit_code != 0:
            if state not in {"awaiting_authentication", "awaiting_approval", "interrupted"}:
                state = "response_failed"
        if state in _RESULT_FAILURES:
            if state == "response_failed" and process.stop_confirmed:
                if process.state == "response_failed":
                    collected.findings.append(ResultError(check="process_state"))
                if process.exit_code != 0:
                    collected.findings.append(ResultError(check="exit_code", detail=str(process.exit_code)))
            pending_diagnostics[request_path] = ResultDiagnostic(
                response=collected.response, errors=collected.findings, payload_check=collected.check
            )
        if process.state != "launch_failed":
            response = collected.response
            pending_responses[request_path] = _PendingResponse(
                text=response,
                final_unconfirmed=process.state is not None
                or process.exit_code != 0
                or context.response_sink.error not in (None, "json_object")
                or (
                    collected.collection_diagnostic is not None
                    and collected.collection_diagnostic.reason is not None
                    and collected.collection_diagnostic.reason not in _CONFIRMED_RESPONSE_REASONS
                )
                or response is None
                or not response.strip(),
                number=number,
                runtime=agent.runtime,
                result_shape=role.result_shape,
            )
        return Attempt(
            agent_id=agent_id,
            state=state,
            reported_state=collected.reported,
            identity=collected.identity,
            payload=collected.payload,
            denied_tools=collected.denied_tools,
            collection_diagnostic=collected.collection_diagnostic,
            token_usage=collected.token_usage,
            elapsed_seconds=time.monotonic() - attempt_started,
            exit_code=process.exit_code,
            stop_confirmed=process.stop_confirmed,
            sensitive_paths=sensitive_paths,
            **paths,
        )

    async def batch() -> list[Result]:
        semaphore = asyncio.Semaphore(concurrency)
        claimed_fallbacks: dict[str, set[str]] = {role: set() for role in selected.assignments}

        async def assignment(role_name: str, primary: str, fallback: list[str]) -> Result:
            request_id = uuid.uuid4().hex
            async with semaphore:
                attempts: list[Attempt] = []
                if primary == "self":
                    return Result(
                        request_id=request_id,
                        role=role_name,
                        requested_agent=primary,
                        actual_agent=primary,
                        state="self",
                        attempts=[],
                    )
                until = time.monotonic() + config.roles[role_name].deadline_seconds
                exhausted = False
                for number, agent_id in enumerate([primary, *fallback], 1):
                    if number > 1:
                        if agent_id in claimed_fallbacks[role_name]:
                            exhausted = True
                            continue
                        # No await between membership and claim: each fallback
                        # can fill at most one role slot, even across failures.
                        claimed_fallbacks[role_name].add(agent_id)
                    current = await attempt(role_name, agent_id, request_id, number, until)
                    attempts.append(current)
                    if current.state in {"success", "interrupted", "timed_out"} or not current.stop_confirmed:
                        break
                    if event.is_set():
                        current.state = "interrupted"
                        break
                last = attempts[-1]
                return Result(
                    request_id=request_id,
                    role=role_name,
                    requested_agent=primary,
                    actual_agent=last.agent_id,
                    state=last.state,
                    attempts=attempts,
                    fallback_exhausted=exhausted and last.state != "success",
                )

        return list(
            await asyncio.gather(
                *(
                    assignment(role, primary, assigned.fallback)
                    for role, assigned in selected.assignments.items()
                    for primary in assigned.agents
                )
            )
        )

    results = asyncio.run(batch())
    # Adapter-added secrets from any attempt are scrubbed across the entire batch.
    for result in results:
        for item in result.attempts:
            item.identity = Identity.model_validate(_scrub(item.identity.model_dump(), secrets))
            item.payload = cast(Payload, _scrub(item.payload, secrets))
            item.denied_tools = cast(list[str], _scrub(item.denied_tools, secrets))
            if item.request_path is not None:
                diagnostic = pending_diagnostics.pop(item.request_path, None)
                # Cancellation between collection and fallback can replace the state.
                if diagnostic is not None and item.state in _RESULT_FAILURES:
                    item.result_diagnostic = _scrub_result_diagnostic(diagnostic, secrets)
    _retain_responses(
        results,
        pending_responses,
        run_id=run_id,
        workflow=workflow,
        prompt=prompt,
        references=subject_references,
        secrets=secrets,
        response_store=response_store,
    )
    successful = sum(result.state in {"success", "self"} for result in results)
    state = (
        "self"
        if all(result.state == "self" for result in results)
        else ("success" if successful == len(results) else "partial_success" if successful else "failed")
    )
    # outside_changes: acceptance-blocking findings (unauditable registrations other
    # than the identified target). unprotected_changes: non-blocking observations
    # (content changes, removals, and the target's own audit failures).
    checkout_audit = audit_checkouts(before)
    return BatchResult(
        run_id=run_id,
        state=state,
        assignments={role: list(assigned.agents) for role, assigned in selected.assignments.items()},
        results=results,
        outside_changes=[finding.path for finding in checkout_audit if blocks_acceptance(finding)],
        unprotected_changes=[finding.path for finding in checkout_audit if not blocks_acceptance(finding)],
        checkout_audit=checkout_audit,
        elapsed_seconds=time.monotonic() - started,
        artifact_dir=artifact_dir,
    )
