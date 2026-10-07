#!/usr/bin/env python3
"""Prepare and complete one noninteractive PR review using the existing workspace helper."""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from types import ModuleType
from typing import Any, cast

# This CLI can be invoked from a different repository's review worktree.
ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT))
from tools.agent_runner.models import Request, Runtime  # noqa: E402

BINDING_KEYS = ("run_id", "request_id", "agent_id", "role")
SKILL_PATH = ".agents/skills/pr-review/SKILL.md"
EXECUTION_SECTION = "\n## Review timing\n\n<!-- pr-review:execution -->\n"


def _workspace() -> ModuleType:
    path = Path(__file__).with_name("pr_review_workspace.py")
    spec = importlib.util.spec_from_file_location("review_workspace", path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


workspace = _workspace()
records = workspace._load_script("review_records", ROOT / ".agents/scripts/review_records.py")


def read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise workspace.WorkspaceError(f"cannot read JSON {path}: {error}") from error


def command(argv: list[str]) -> str:
    result = subprocess.run(argv, check=False, text=True, capture_output=True)
    if result.returncode:
        raise workspace.WorkspaceError(f"{argv[0]} failed: {result.stderr.strip()}")
    return result.stdout


def request_binding(path: str | None) -> dict[str, str]:
    if path is None:
        return dict.fromkeys(BINDING_KEYS, "unknown")
    request = Request.model_validate_json(Path(path).read_text(encoding="utf-8"))
    if request.work_dir.resolve(strict=True) != Path.cwd().resolve(strict=True):
        raise workspace.WorkspaceError("request work_dir must match the invocation cwd, not the review worktree")
    if request.result_shape != "json":
        raise workspace.WorkspaceError("noninteractive review requires request result_shape=json")
    return {key: str(getattr(request, key)) for key in BINDING_KEYS}


def observed_model(runtime: Runtime, supplied: str | None) -> tuple[str | None, str]:
    if runtime == "codex":
        if supplied is not None:
            raise workspace.WorkspaceError("Codex model must come from the current rollout, not --model-name")
        return None, "unknown"
    if runtime == "pi":
        provider, model = os.environ.get("PI_PROVIDER"), os.environ.get("PI_MODEL")
        if not provider or not model:
            raise workspace.WorkspaceError("PI_PROVIDER and PI_MODEL must both be observed in this runtime")
        if supplied is not None and supplied != model:
            raise workspace.WorkspaceError("--model-name does not match this runtime's PI_MODEL")
        return model, provider
    if not supplied:
        raise workspace.WorkspaceError("exact runtime model is unavailable; fail without asking a question")
    return supplied, "unknown"


def read_records(target: dict[str, Any], comments_path: str | None) -> dict[str, Any]:
    if comments_path is not None:
        payload = read_json(Path(comments_path))
    else:
        endpoint = f"repos/{target['repository']}/issues/{target['number']}/comments"
        text = command(["gh", "api", "--paginate", "--slurp", endpoint])
        try:
            payload = json.loads(text)
        except ValueError as error:
            raise workspace.WorkspaceError("PR comments API did not return JSON") from error
    comments = records.comments_from_api(payload)
    return dict(
        records.read_state(comments, expected_pr={"repository": target["repository"], "number": target["number"]})
    )


def utc_now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def prepare(args: argparse.Namespace) -> dict[str, Any]:
    started_at, started_monotonic = utc_now(), time.monotonic()
    binding = request_binding(args.request)
    model, provider = observed_model(args.runtime, args.model_name)
    parent = workspace._target_call("default_parent_root")
    target = workspace._target_call("resolve", args.pr, parent_root=parent)
    decision_state = read_records(target, args.records_comments)
    session = workspace.create(
        argparse.Namespace(
            target=json.dumps(target),
            model_name=model,
            review_commit=args.review_commit,
            source_root=args.source_root,
            temp_root=args.temp_root,
        )
    )
    state_file = Path(session["state_file"])
    state: dict[str, Any] = {}
    try:
        _parent, state = workspace.load_state(str(state_file))
        skill = {"path": SKILL_PATH, "sha256": hashlib.sha256((ROOT / SKILL_PATH).read_bytes()).hexdigest()}
        provenance = {
            **binding,
            "provider": provider,
            "effort": "unknown",
            "session_id": "unknown",
            "cli_version": "unknown",
            "skills": [skill],
        }
        reviewer = {
            "model": model or session["model_name"],
            "runtime": args.runtime,
            "review_file": session["review_file"],
            "provenance": provenance,
        }
        context = {
            "binding": binding,
            "request_path": str(Path(args.request).resolve(strict=True)) if args.request else None,
            "request_sha256": workspace.file_digest(Path(args.request)) if args.request else None,
            "started_at": started_at,
            "started_monotonic": started_monotonic,
            "reviewer": reviewer,
            "skill": skill,
        }
        state["run_context"] = context
        workspace.write_json(state_file, state)
        base_ref = target["base_ref"]
        # Keep the base private to this owned worktree, including during concurrent reviews.
        worktree = Path(session["worktree"])
        ref = "refs/worktree/pr-review-base"
        workspace.git(
            worktree,
            "fetch",
            "--quiet",
            "--no-write-fetch-head",
            "--no-tags",
            "--refmap=",
            "origin",
            f"+refs/heads/{base_ref}:{ref}",
        )
        base = workspace.git(worktree, "merge-base", ref, state["commit"])
        document: dict[str, Any] = {
            "schema": "review-findings/v2",
            "kind": "candidates",
            "source": "reviewer",
            "pr": {"repository": target["repository"], "number": target["number"]},
            "reviewed_head": state["commit"],
            "base": base,
            "reviewer": reviewer,
            "skill": skill,
            "timing": {"started_at": started_at, "finished_at": started_at, "seconds": None, "waiting_seconds": None},
            "coverage": {"read": [], "checks": [], "declined": []},
            "findings": [],
            "unverified_candidates": [],
        }
        context["immutable"] = {
            key: document[key]
            for key in (
                "schema",
                "kind",
                "source",
                "pr",
                "reviewed_head",
                "base",
                "reviewer",
                "skill",
            )
        }
        workspace.write_json(state_file, state)
        workspace.write_json(Path(session["findings_draft"]), document)
    except (OSError, ValueError, RuntimeError) as error:
        return {
            **result_fields(state),
            **binding,
            "status": "failed",
            "reason": str(error),
            "repository": target["repository"],
            "pr_number": target["number"],
            "pr_head": session["pr_head"],
            "reviewed_head": session["reviewed_head"],
            "state_file": str(state_file),
            "retained_paths": retained_paths({**session, "pr_number": target["number"]}),
        }
    return {
        **session,
        **binding,
        "status": "prepared",
        "repository": target["repository"],
        "pr_number": target["number"],
        "pr_url": target["url"],
        "base": base,
        "started_at": started_at,
        "reviewer": reviewer,
        "records": decision_state,
        "diff_command": ["git", "-C", session["worktree"], "diff", "--find-renames", f"{base}..{state['commit']}"],
    }


def retained_paths(state: dict[str, Any]) -> dict[str, str]:
    return {
        "worktree": state["worktree"],
        "draft": state["draft"],
        "session_dir": str(Path(state["worktree"]).parent),
        "pr_ref": workspace.pinned_review_ref(state["pr_number"]),
    }


def result_fields(state: dict[str, Any] | None = None) -> dict[str, Any]:
    context = (state or {}).get("run_context", {})
    return {
        "schema_version": 1,
        **context.get("binding", dict.fromkeys(BINDING_KEYS, "unknown")),
        "repository": (state or {}).get("pr_repo"),
        "pr_number": (state or {}).get("pr_number"),
        "pr_head": (state or {}).get("pr_head"),
        "reviewed_head": (state or {}).get("commit"),
        "review_file": None,
        "findings_file": None,
        "active_findings": None,
        "cleanup": "not_attempted",
        "cleanup_details": None,
        "retained_paths": None,
        "reason": None,
    }


def complete(args: argparse.Namespace) -> dict[str, Any]:
    _parent, state = workspace.load_state(args.state)
    context_value = state.get("run_context")
    if not isinstance(context_value, dict) or "immutable" not in context_value:
        raise workspace.WorkspaceError("state is missing the prepared request context")
    context = cast(dict[str, Any], context_value)
    request_path = context["request_path"]
    if request_path is not None and (
        workspace.file_digest(Path(request_path)) != context["request_sha256"]
        or request_binding(request_path) != context["binding"]
    ):
        raise workspace.WorkspaceError("request binding changed during review")
    if hashlib.sha256((ROOT / SKILL_PATH).read_bytes()).hexdigest() != context["skill"]["sha256"]:
        raise workspace.WorkspaceError("loaded review skill changed during review")
    draft = Path(state["draft"])
    markdown = draft.read_text(encoding="utf-8")
    findings, _destination = workspace.findings_artifact_paths(
        Path(state["backup_dir"]),
        state["head_branch"],
        state["model_name"],
        pr_number=state["pr_number"],
        commit=state["commit"],
        repository=state["pr_repo"],
        review_commit=state.get("review_commit"),
    )
    document_value = read_json(findings)
    if not isinstance(document_value, dict):
        raise workspace.WorkspaceError("candidates must be a JSON object")
    document = cast(dict[str, Any], document_value)
    if any(document.get(key) != value for key, value in context["immutable"].items()):
        raise workspace.WorkspaceError("candidates do not match the prepared target or reviewer")
    coverage = document.get("coverage")
    if not isinstance(coverage, dict) or not cast(dict[str, Any], coverage).get("read"):
        raise workspace.WorkspaceError("review coverage is missing; an unreviewed scaffold is not zero findings")
    timing = {
        "started_at": context["started_at"],
        "finished_at": utc_now(),
        "seconds": round(time.monotonic() - context["started_monotonic"], 6),
        "waiting_seconds": None,
    }
    document["timing"] = timing
    execution = {
        "reviewer": context["reviewer"],
        "timing": timing,
        "pr_head": state["pr_head"],
        "reviewed_head": state["commit"],
        "review_kind": "commit" if state.get("review_commit") else "pr_head",
    }
    # Repeating a refused completion must not accumulate misleading timing blocks.
    markdown = markdown.split(EXECUTION_SECTION, 1)[0].rstrip() + EXECUTION_SECTION
    markdown += "```json\n" + json.dumps(execution, ensure_ascii=False, indent=2) + "\n```\n"
    workspace.write_json(findings, document)
    draft.write_text(markdown, encoding="utf-8")
    save_started = time.monotonic()
    saved = workspace.save(argparse.Namespace(state=args.state, findings=True))
    save_seconds = time.monotonic() - save_started
    cleanup_started = time.monotonic()
    result = {
        **result_fields(state),
        "status": "success",
        "review_file": saved["destination"],
        "findings_file": saved["findings_destination"],
        "active_findings": len(document["findings"]),
        "cleanup": "success",
        "reviewer": context["reviewer"],
        "timing": timing,
        "save_seconds": save_seconds,
    }
    try:
        result["cleanup_details"] = workspace.cleanup(argparse.Namespace(state=args.state))
    except (OSError, ValueError, RuntimeError) as error:
        result.update(
            status="failed",
            cleanup="failed",
            reason=str(error),
            state_file=args.state,
            retained_paths=retained_paths(state),
        )
    result["cleanup_seconds"] = time.monotonic() - cleanup_started
    result["total_seconds"] = time.monotonic() - context["started_monotonic"]
    return result


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(description=__doc__)
    commands = root.add_subparsers(dest="command", required=True)
    start = commands.add_parser("prepare")
    start.add_argument("--pr", required=True)
    start.add_argument(
        "--runtime", required=True, choices=("claude-code", "devin", "pi", "codex", "cursor", "grok-build")
    )
    start.add_argument("--model-name")
    start.add_argument("--request")
    start.add_argument("--review-commit")
    start.add_argument("--source-root")
    start.add_argument("--records-comments")
    start.add_argument("--temp-root")
    start.set_defaults(handler=prepare)
    finish = commands.add_parser("complete")
    finish.add_argument("--state", required=True)
    finish.set_defaults(handler=complete)
    failure = commands.add_parser("fail")
    failure.add_argument("--state")
    failure.add_argument("--request")
    failure.add_argument("--reason", required=True)
    return root


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    state: dict[str, Any] | None = None
    try:
        if getattr(args, "state", None):
            _parent, state = workspace.load_state(args.state)
        if args.command == "fail":
            result = {**result_fields(state), "status": "failed", "reason": args.reason}
            if args.request:
                result.update(request_binding(args.request))
        else:
            result = args.handler(args)
    except (OSError, ValueError, RuntimeError, TypeError, KeyError, subprocess.SubprocessError) as error:
        result = {**result_fields(state), "status": "failed", "reason": str(error)}
        if getattr(args, "request", None):
            try:
                result.update(request_binding(args.request))
            except OSError, ValueError, RuntimeError:
                pass
        if getattr(args, "state", None):
            result["state_file"] = args.state
    if result["status"] == "failed" and state is not None:
        result["retained_paths"] = retained_paths(state)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 1 if result["status"] == "failed" else 0


if __name__ == "__main__":
    raise SystemExit(main())
