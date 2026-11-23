"""Aggregate normalized permission observations without executing the observed shell."""

from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictStr, TypeAdapter, ValidationError, field_validator


class StrictRecord(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


Identifier = Annotated[StrictStr, Field(min_length=1, pattern=r"\S")]
Cause = Literal["empty_rm", "shell_c_rm", "shell_parse", "required", "other", "unknown"]
Evidence = Literal["runtime", "operator", "unavailable"]


class Manifest(StrictRecord):
    schema_version: Literal[1]
    run_id: Identifier
    condition_sha256: Annotated[StrictStr, Field(pattern=r"^[0-9a-f]{64}$")]
    role: Literal["controller", "agent-tool", "runner", "read-only"]
    kind: Literal["pilot", "baseline", "comparison", "control"]
    expected_stages: list[Identifier] = Field(min_length=1)

    @field_validator("expected_stages")
    @classmethod
    def unique_stages(cls, value: list[str]) -> list[str]:
        if len(value) != len(set(value)):
            raise ValueError("duplicate stages")
        return value


class Request(StrictRecord):
    event: Literal["request"]
    request_id: Identifier
    stage: Identifier


class Outcome(StrictRecord):
    event: Literal["approval", "automatic_denial", "completed"]
    request_id: Identifier
    cause: Cause
    evidence: Evidence


class StageCompleted(StrictRecord):
    event: Literal["stage_completed"]
    stage: Identifier


class RunEnded(StrictRecord):
    event: Literal["run_ended"]
    exit_code: int


Event = Annotated[Request | Outcome | StageCompleted | RunEnded, Field(discriminator="event")]
EVENT_ADAPTER: TypeAdapter[Event] = TypeAdapter(Event)
TARGET_CAUSES = frozenset({"empty_rm", "shell_c_rm", "shell_parse"})


def aggregate_files(manifest_path: Path, events_path: Path) -> dict[str, object]:
    """Parse strict input and return a conservative, JSON-compatible observation."""
    manifest = Manifest.model_validate_json(manifest_path.read_text(encoding="utf-8"))
    lines = events_path.read_text(encoding="utf-8").splitlines()
    events = [EVENT_ADAPTER.validate_json(line) for line in lines]
    return aggregate(manifest, events)


def aggregate(manifest: Manifest, events: list[Event]) -> dict[str, object]:
    stages = dict.fromkeys(manifest.expected_stages, False)
    request_stages: dict[str, set[str]] = defaultdict(set)
    outcomes: dict[str, set[tuple[str, str, str]]] = defaultdict(set)
    seen_ids: set[str] = set()
    ended: list[int] = []
    unlinked_stage = False
    for event in events:
        if isinstance(event, Request):
            seen_ids.add(event.request_id)
            request_stages[event.request_id].add(event.stage)
            if event.stage not in stages:
                unlinked_stage = True
        elif isinstance(event, Outcome):
            seen_ids.add(event.request_id)
            outcomes[event.request_id].add((event.event, event.cause, event.evidence))
        elif isinstance(event, StageCompleted):
            if event.stage in stages:
                stages[event.stage] = True
            else:
                unlinked_stage = True
        else:
            ended.append(event.exit_code)

    requests: list[dict[str, object]] = []
    uncertain = unlinked_stage
    for request_id in sorted(seen_ids):
        locations = request_stages[request_id]
        reports = outcomes[request_id]
        # Repeated identical reports are harmless; conflicting causes or evidence
        # are not reconciled by guessing which reporter was correct.
        causes = {cause for _, cause, _ in reports}
        credible = all(
            evidence != "unavailable" or (event == "completed" and cause == "other" and len(reports) == 1)
            for event, cause, evidence in reports
        )
        cause = next(iter(causes)) if len(causes) == 1 and credible else "unknown"
        if not reports or len(locations) != 1 or cause == "unknown":
            uncertain = True
            cause = "unknown"
        location = next(iter(locations)) if len(locations) == 1 else None
        requests.append(
            {
                "request_id": request_id,
                "stage": location,
                "approval": any(event == "approval" for event, _, _ in reports),
                "automatic_denial": any(event == "automatic_denial" for event, _, _ in reports),
                "completed": any(event == "completed" for event, _, _ in reports),
                "cause": cause,
            }
        )
        if len({event for event, _, _ in reports if event != "completed"}) > 1:
            uncertain = True
            requests[-1]["cause"] = "unknown"

    targets = [request for request in requests if request["cause"] in TARGET_CAUSES]
    fixture_proven = stages.get("fixture", False)
    all_stages = all(stages.values())
    positive_baseline = manifest.kind == "baseline" and any(request["automatic_denial"] for request in targets)
    eligible = bool(
        manifest.kind in ("baseline", "comparison")
        and manifest.role != "read-only"
        and len(ended) == 1
        and ended[0] == 0
        and not uncertain
        and requests
        and fixture_proven
        and (all_stages or positive_baseline)
    )
    missing = [stage for stage, completed in stages.items() if not completed]
    return {
        "schema_version": manifest.schema_version,
        "run_id": manifest.run_id,
        "condition_sha256": manifest.condition_sha256,
        "role": manifest.role,
        "kind": manifest.kind,
        "missing": missing,
        "stages": stages,
        "requests": requests,
        "eligible": eligible,
        "target_requests": targets if eligible else None,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", type=Path, required=True)
    parser.add_argument("--events", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        result = aggregate_files(args.run, args.events)
    except OSError, UnicodeError, ValueError, ValidationError:
        # Do not print file names, validation repr, or input: any can carry secrets.
        print("Invalid observation input", file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
