"""役割の出力を削除した後もサイクルの記録から観測を読めることを確かめる。"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

from tools.agent_runner.models import (
    Attempt,
    BatchResult,
    BatchState,
    CheckoutAudit,
    CollectionDiagnostic,
    Identity,
    PreparationDiagnostic,
    Result,
)


def _write_roles(
    output: Path,
    state: BatchState,
    results: list[Result],
    *,
    outside_changes: list[str] | None = None,
    unprotected_changes: list[str] | None = None,
    checkout_audit: list[CheckoutAudit] | None = None,
    legacy: bool = False,
) -> Path:
    batch = BatchResult(
        run_id=output.name,
        state=state,
        assignments={result.role: [result.requested_agent] for result in results},
        results=results,
        outside_changes=outside_changes or [],
        unprotected_changes=unprotected_changes or [],
        checkout_audit=checkout_audit or [],
        elapsed_seconds=sum(attempt.elapsed_seconds for result in results for attempt in result.attempts),
        artifact_dir=output,
    ).model_dump(mode="json")
    if legacy:
        del batch["unprotected_changes"], batch["checkout_audit"]
        del batch["results"][0]["attempts"][0]["collection_diagnostic"]
    output.mkdir()
    (output / "roles.json").write_text(json.dumps({"batch": batch}), encoding="utf-8")
    return output


def test_cycle_end_keeps_role_run_diagnostics_after_the_outputs_are_removed(
    loop: Any, env: Any, kit: Any, tmp_path: Path
) -> None:
    run_dir = Path(env.start()["run_dir"])
    head = env.gh.head()
    env.place_review(head)
    assert loop.cycle_begin(run_dir, github=env.github)["review"]["mode"] == "reuse"
    env.gh.post_record(kit.round_record(1, head, "stopped", [], stop_reason="external: 実装担当が失敗", seats=[]))

    payload_marker = "model-output-marker"
    collection = CollectionDiagnostic(reason="unsuccessful_result", terminal="error")
    first = Attempt(
        agent_id="alpha",
        state="response_failed",
        reported_state="response_failed",
        identity=Identity(model="alpha-model"),
        exit_code=0,
        stop_confirmed=True,
        elapsed_seconds=1.25,
        collection_diagnostic=collection,
        payload=payload_marker,
    )
    fallback = Attempt(
        agent_id="beta",
        state="response_failed",
        identity=Identity(model="beta-model"),
        exit_code=1,
        stop_confirmed=True,
        elapsed_seconds=0.5,
        collection_diagnostic=None,
    )
    failed = _write_roles(
        tmp_path / "failed",
        "failed",
        [
            Result(
                request_id="failed-implement",
                role="implement",
                requested_agent="alpha",
                actual_agent="beta",
                state="response_failed",
                attempts=[first, fallback],
            )
        ],
    )
    outside = [str(env.parent)]
    unprotected = [str(env.work)]
    audit = CheckoutAudit(path=outside[0], kind="content_changed", reason="content_changed")
    successful_result = Result(
        request_id="successful-implement",
        role="implement",
        requested_agent="alpha",
        actual_agent="alpha",
        state="success",
        attempts=[Attempt(agent_id="alpha", state="success", exit_code=0, stop_confirmed=True, elapsed_seconds=1.5)],
    )
    success = _write_roles(
        tmp_path / "success",
        "success",
        [successful_result],
        outside_changes=outside,
        unprotected_changes=unprotected,
        checkout_audit=[audit],
    )
    preparation = PreparationDiagnostic(stage="attempt_directory", reason="permission_denied")
    recovered = _write_roles(
        tmp_path / "recovered",
        "failed",
        [
            Result(
                request_id="failed-self-review",
                role="self-review",
                requested_agent="beta",
                actual_agent="beta",
                state="launch_failed",
                attempts=[
                    Attempt(
                        agent_id="beta",
                        state="launch_failed",
                        exit_code=None,
                        stop_confirmed=True,
                        elapsed_seconds=0.0,
                        preparation_diagnostic=preparation,
                    )
                ],
            ),
            Result(
                request_id="self-fix-check",
                role="fix-check",
                requested_agent="self",
                actual_agent="self",
                state="self",
                attempts=[],
            ),
        ],
    )
    legacy = _write_roles(tmp_path / "legacy", "success", [successful_result], legacy=True)

    role_runs = [failed, success, recovered, legacy]
    loop.cycle_end(run_dir, github=env.github, role_runs=role_runs)
    for output in role_runs:
        shutil.rmtree(output)
    (cycle,) = loop.load_cycles(run_dir)
    failed_run, success_run, recovered_run, legacy_run = cycle.planning.role_runs

    failed_result = failed_run.results[0]
    observed_first, observed_fallback = failed_result.attempts
    for observed, source in [(observed_first, first), (observed_fallback, fallback)]:
        assert observed.agent_id == source.agent_id
        assert observed.state == source.state
        assert observed.reported_state == source.reported_state
        assert observed.exit_code == source.exit_code
        assert observed.stop_confirmed == source.stop_confirmed
        assert observed.elapsed_seconds == source.elapsed_seconds
    assert observed_first.collection_diagnostic == collection
    assert observed_fallback.collection_diagnostic is None
    assert failed_result.identity == fallback.identity.model_dump(mode="json")

    assert success_run.outside_changes == outside
    assert success_run.unprotected_changes == unprotected
    assert success_run.checkout_audit == [audit]

    self_review, fix_check = recovered_run.results
    (prelaunch_attempt,) = self_review.attempts
    assert prelaunch_attempt.preparation_diagnostic == preparation
    assert prelaunch_attempt.exit_code is None
    assert fix_check.state == "self"
    assert fix_check.attempts == []
    assert recovered_run.outside_changes == recovered_run.unprotected_changes == recovered_run.checkout_audit == []

    assert legacy_run.unprotected_changes is None
    assert legacy_run.checkout_audit is None
    assert legacy_run.outside_changes == []
    assert legacy_run.results[0].attempts[0].collection_diagnostic is None
    assert payload_marker not in (run_dir / "cycle-1.json").read_text(encoding="utf-8")
