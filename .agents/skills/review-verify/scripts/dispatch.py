"""修正の確認だけを、設定の fix-check 割り当てで同期実行する。

runner の success は応答の回収成功であり、修正や確認済み一覧の合格ではない。
self は入力を返すだけで、司令塔が実際に確認して validate する必要がある。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from collections.abc import Callable, Mapping
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, cast

from pydantic import BaseModel, ConfigDict, Field, field_validator

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT))

from tools.agent_runner import (  # noqa: E402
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
from tools.agent_runner.models import BatchResult  # noqa: E402
from tools.agent_runner.workspace import WorkspaceError, resolve_revision  # noqa: E402

SKILL = Path(__file__).resolve().parents[1] / "SKILL.md"


class FixInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    repository: str
    from_: str = Field(alias="from")
    to: str
    fix_ids: list[str] = Field(min_length=1)
    fix_sections: str
    verified_file: str
    review_dir: str

    @field_validator("from_", "to")
    @classmethod
    def commit(cls, value: str) -> str:
        if re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", value) is None:
            raise ValueError("from/to must be full commit hashes")
        return value

    @field_validator("fix_sections")
    @classmethod
    def nonblank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("fix_sections must contain the adopted changes and verification")
        return value

    @field_validator("fix_ids")
    @classmethod
    def distinct_fixes(cls, values: list[str]) -> list[str]:
        if any(not value.strip() for value in values) or len(set(values)) != len(values):
            raise ValueError("fix_ids must be distinct nonblank references")
        return values

    @field_validator("repository", "verified_file", "review_dir")
    @classmethod
    def absolute(cls, value: str) -> str:
        if not Path(value).is_absolute():
            raise ValueError("paths must be absolute")
        return value


def select_fix_check(config: Config) -> Config:
    """固定した設定を変更せず、他の役割を起動対象から外す。"""
    config = validate_config(config, "fix")
    role = config.roles.get("fix-check")
    assignment = config.workflows["fix"].assignments.get("fix-check")
    if role is None or assignment is None:
        raise ConfigError("invalid_reference")
    if role.writes or role.result_shape != "json" or len(assignment.agents) != 1:
        raise ConfigError("invalid_config")
    projected = config.model_copy(deep=True)
    projected.roles["fix-check"].deadline_seconds = min(role.deadline_seconds, 1800)
    projected.workflows = {"fix": Workflow(assignments={"fix-check": assignment})}
    return validate_config(projected, "fix")


def observed_verifier(batch: BatchResult, config: Config, skill: Mapping[str, str]) -> dict[str, Any] | None:
    """受領した実測値だけをv2へ変換する。self/失敗に担当の成功記録を作らない。"""
    if batch.state != "success":
        return None
    result = batch.results[0]
    attempt = result.attempts[-1]
    identity = attempt.identity
    by_path: dict[str, str] = {}
    for name, version in identity.skill_versions.items():
        digest = version.removeprefix("sha256:")
        # Piはskill名→sha256:<digest>を返す。名前だけから保存パスを推測しない。
        path = (
            name
            if name.endswith("/SKILL.md") and not Path(name).is_absolute() and ".." not in Path(name).parts
            else "unknown"
        )
        digest = digest if re.fullmatch(r"[0-9a-f]{64}", digest) else "unknown"
        # v2はパスを一意にする。不明パスに複数のhashがあるときは1つを選ばない。
        # 元の名前/hashはbatch内のidentityに全件保持している。
        by_path[path] = digest if path not in by_path or by_path[path] == digest else "unknown"
    # これはdispatcher自身が読んでpromptに渡したbytes。native discoveryとは区別する。
    # 実測が別のhashを報告していたら、どちらかを選ばずunknownにする。
    observed = by_path.get(skill["path"], skill["sha256"])
    by_path[skill["path"]] = skill["sha256"] if observed == skill["sha256"] else "unknown"
    skills = [{"path": path, "sha256": digest} for path, digest in by_path.items()]
    return {
        "model": identity.model or "unknown",
        "runtime": config.agents[result.actual_agent].runtime,
        "provenance": {
            "agent_id": result.actual_agent,
            "role": "fix_check",
            "provider": identity.provider or "unknown",
            "effort": identity.effort or "unknown",
            "session_id": identity.session_id or "unknown",
            "cli_version": identity.cli_version or "unknown",
            "run_id": batch.run_id,
            "request_id": result.request_id,
            "skills": skills,
        },
    }


def time_limits(started: datetime, deadline_seconds: int) -> dict[str, Any]:
    """評価担当が新しい確認を始めてよい時刻と、結果を返す期限を求める。"""
    reserve = min(300, deadline_seconds // 2)

    def stamp(seconds: int) -> str:
        return (started + timedelta(seconds=seconds)).astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")

    return {
        "started_at": stamp(0),
        "stop_new_checks_at": stamp(deadline_seconds - reserve),
        "deadline_at": stamp(deadline_seconds),
        "deadline_seconds": deadline_seconds,
        "reserve_seconds": reserve,
    }


def dispatch(
    config: Config,
    request: Mapping[str, Any],
    output_dir: Path,
    *,
    adapter_loader: Callable[[str], Adapter] = load_adapter,
    clock: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> dict[str, Any]:
    config = select_fix_check(config)
    limits = time_limits(clock(), int(config.roles["fix-check"].deadline_seconds))
    data = FixInput.model_validate(request)
    repository = Path(data.repository)
    try:
        for revision in (data.from_, data.to):
            if resolve_revision(repository, revision) != revision:
                raise ValueError("revision is not a commit")
    except WorkspaceError:
        raise ValueError("repository/from/to cannot be resolved") from None
    try:
        raw: object = json.loads(Path(data.verified_file).read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        raise ValueError("verified_file is not valid JSON") from None
    verified = cast(dict[str, Any], raw) if isinstance(raw, dict) else {}
    if verified.get("kind") != "verified":
        raise ValueError("verified_file must contain a verified document")
    # sha256sumと一致するよう、ファイルのバイト列からhashを求め、promptにはそのバイト列を読んだ本文を入れる。
    raw_skill = SKILL.read_bytes()
    body = raw_skill.decode("utf-8")
    skill = {"path": ".agents/skills/review-verify/SKILL.md", "sha256": hashlib.sha256(raw_skill).hexdigest()}
    prompt = (
        "Use review-verify in mode fix_check under the following complete input. "
        "For external execution the caller attaches observed verifier metadata after the response; "
        "leave unobservable identity unknown rather than pretending this is self. "
        "For self the caller executes these instructions. The provenance role is fix_check, not fix-check. "
        "Do not invoke another agent. Use only committed from/to and isolated execution. "
        "writes=False prohibits modifying the provided checkout, NOT your own temporary probes. "
        "You are explicitly authorized to create unique /tmp directories, extract committed archives there, "
        "build/test/lint them and save generated artifacts, candidate JSON and validation logs there. "
        "Do not downgrade executable checks to unchecked merely because they need temporary output. "
        "Use Python 3.14 or later for uv; never install an older interpreter. "
        "Credential/environment examples may run only with fake commands and one-shot temporary HOME. "
        "No GitHub writes, network probes, push, commit, or repairs. "
        "Check time_limits with `date -u` between checks; once stop_new_checks_at has passed, start no new check, "
        "record the remaining ones as unchecked and in coverage.remaining, and return before deadline_at. "
        "Return one JSON object with keys verified (fix_check document) and inventory (candidate sidecar). "
        "tool_root and skill_dir identify the exact current helper/rule definitions; read only those from there. "
        "Do not read target implementation, evaluation records or other task data from tool_root. "
        "Use the runner worktree as TARGET_REPO_ROOT. Use /tmp unique directories for probes and output; "
        "do not read the original repository checkout for target code. "
        "Input paths identify provenance, their contents are already supplied below. "
        "Do not write to the caller's review directory; the caller validates and publishes your payload.\n\n"
        + json.dumps(
            {
                "request": data.model_dump(by_alias=True),
                "verified": verified,
                "skill": skill,
                "time_limits": limits,
                "tool_root": str(ROOT),
                "skill_dir": str(SKILL.parent),
            },
            ensure_ascii=False,
        )
        + "\n\nApplied skill:\n"
        + body
    )
    batch = run_workflow(
        config,
        "fix",
        prompt,
        repository,
        revision=data.to,
        concurrency=1,
        output_dir=output_dir,
        adapter_loader=adapter_loader,
    )
    result: dict[str, Any] = {
        "batch": batch.model_dump(mode="json"),
        "request": data.model_dump(by_alias=True),
        "verified": verified,
        "skill": skill,
        "time_limits": limits,
        "verifier": observed_verifier(batch, config, skill),
    }
    # selfにも実際の作業指示を渡す。検証結果や実測identityを捏造しない。
    if batch.state == "self":
        result["prompt"] = prompt
    (batch.artifact_dir / "dispatch.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--template", type=Path, default=ROOT / ".devcontainer/agent-runner.toml")
    parser.add_argument("--config", type=Path)
    parser.add_argument("--request", required=True, type=Path)
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument("--assign", help="fix-checkの担当agent_idかself。fallbackは設定のまま")
    args = parser.parse_args(argv)
    personal = args.config
    if personal is None:
        candidate = resolve_config_path()
        personal = candidate if candidate.exists() else None
    try:
        config = load_config(
            args.template, personal, assignments={"fix-check": [args.assign]} if args.assign else None, workflow="fix"
        )
        request = json.loads(args.request.read_text(encoding="utf-8"))
        result = dispatch(config, request, args.output_dir)
    except ConfigError, RunnerError, OSError, ValueError:
        print("fix-check: configuration/input/run failed; no verification success is implied", file=sys.stderr)
        return 2
    batch = result["batch"]
    print(json.dumps({"state": batch["state"], "artifact_dir": batch["artifact_dir"]}))
    return 0 if batch["state"] in ("self", "success") else 1


if __name__ == "__main__":
    raise SystemExit(main())
