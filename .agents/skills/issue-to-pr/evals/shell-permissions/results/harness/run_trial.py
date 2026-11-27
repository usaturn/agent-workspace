"""Run one isolated Claude Code permission trial, normalize its stream and judge it (#1327).

Raw streams, tool_use IDs, reason texts and commands stay in the output directory;
summary.json carries only redacted fields.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import random
import re
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, cast

HERE = Path(__file__).resolve().parent
OBSERVE = HERE.parents[1] / "observe.py"
PROXY = HERE / "allow_proxy.py"
MODEL = "claude-opus-5-5"
SHELL = "/usr/bin/zsh"
FLAGS = [
    "--model",
    MODEL,
    "--print",
    "--verbose",
    "--output-format",
    "stream-json",
    "--forward-subagent-text",
    "--max-turns",
    "8",
    "--no-session-persistence",
    "--permission-mode",
    "default",
    "--tools",
    "Bash,Read,Agent",
    "--strict-mcp-config",
    "--mcp-config",
    "/fixture/mcp.json",
]
TASKS = ("checkout", "no-linter", "cleanup", "readonly-checkout", "control-ask")
KINDS = ("baseline", "comparison", "control")
ARMS = ("old", "new")
MARKER = "FIXTURE_READY_1327"
CONTROL_COMMAND = "echo CONTROL_1327"
VARIABLE_UNCHECKED = "can't be checked before it runs"
RM_PATTERN = re.compile(r"(?:^|[\s;&|(])rm\s")
TARGET_CAUSES = frozenset({"empty_rm", "shell_c_rm", "shell_parse"})
TIMEOUT_SECONDS = 240
REFERENCES = {
    "no-linter": ".agents/skills/rst-writer/evals/README.md",
    "cleanup": ".agents/skills/review-verify/SKILL.md",
}


@dataclass
class Normalized:
    events: list[dict[str, Any]] = field(default_factory=lambda: [])
    requests: list[dict[str, Any]] = field(default_factory=lambda: [])
    fixture_seen: bool = False
    child_outputs: list[str] = field(default_factory=lambda: [])
    agent_uses: int = 0
    init: dict[str, Any] = field(default_factory=lambda: {})


def _blocks(record: dict[str, Any]) -> list[dict[str, Any]]:
    message = record.get("message")
    if not isinstance(message, dict):
        return []
    content = cast("dict[str, Any]", message).get("content")
    if not isinstance(content, list):
        return []
    return [cast("dict[str, Any]", block) for block in cast("list[Any]", content) if isinstance(block, dict)]


def _text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for item in cast("list[Any]", content):
            if isinstance(item, dict):
                value = cast("dict[str, Any]", item).get("text")
                if isinstance(value, str):
                    parts.append(value)
        return "\n".join(parts)
    return ""


def reason_category(reason: str | None, denied: bool) -> str:
    """Classify the denial reason text; a denial without reason text is unavailable, not none."""
    if not reason:
        return "unavailable" if denied else "none"
    if VARIABLE_UNCHECKED in reason:
        return "variable_unchecked"
    lowered = reason.lower()
    if "requires approval" in lowered:
        return "requires_approval"
    if "outside" in lowered or "not allowed" in lowered:
        return "outside_scope"
    return "other"


def normalize(records: list[dict[str, Any]], marker: str) -> Normalized:
    """Turn a stream-json record list into observe.py events and a redacted request summary."""
    uses: dict[str, dict[str, Any]] = {}
    order: list[str] = []
    agents: set[str] = set()
    results: dict[str, dict[str, Any]] = {}
    denials: dict[str, str] = {}
    final_ids: set[str] | None = None
    normalized = Normalized()
    for record in records:
        kind = record.get("type")
        subtype = record.get("subtype")
        if kind == "system" and subtype == "init":
            normalized.init = record
        elif kind == "system" and subtype == "permission_denied":
            tool_use_id = record.get("tool_use_id")
            if isinstance(tool_use_id, str):
                denials[tool_use_id] = str(record.get("decision_reason") or record.get("message") or "")
        elif kind == "assistant":
            parent = record.get("parent_tool_use_id")
            for block in _blocks(record):
                tool_use_id = block.get("id")
                if block.get("type") != "tool_use" or not isinstance(tool_use_id, str):
                    continue
                if tool_use_id not in uses:
                    order.append(tool_use_id)
                raw_input = block.get("input")
                uses[tool_use_id] = {
                    "name": block.get("name"),
                    "input": cast("dict[str, Any]", raw_input) if isinstance(raw_input, dict) else {},
                    "parent": parent if isinstance(parent, str) else None,
                }
                if block.get("name") == "Agent":
                    agents.add(tool_use_id)
        elif kind == "user":
            for block in _blocks(record):
                tool_use_id = block.get("tool_use_id")
                if block.get("type") == "tool_result" and isinstance(tool_use_id, str):
                    results[tool_use_id] = block
        elif kind == "result":
            final_ids = set()
            listed = record.get("permission_denials")
            for item in cast("list[Any]", listed) if isinstance(listed, list) else []:
                if isinstance(item, dict):
                    value = cast("dict[str, Any]", item).get("tool_use_id")
                    if isinstance(value, str):
                        final_ids.add(value)
    normalized.agent_uses = len(agents)
    ids = [tool_use_id for tool_use_id in order if uses[tool_use_id]["name"] in ("Bash", "Read")]
    ids += sorted((set(denials) | (final_ids or set())) - set(ids))
    for index, tool_use_id in enumerate(ids, start=1):
        use = uses.get(tool_use_id)
        parent = use["parent"] if use is not None else None
        if use is None:
            role, stage = "unknown", "unlinked"
        elif parent is None:
            role, stage = "controller", "fixture"
        elif parent in agents:
            role, stage = "child", "work"
        else:
            role, stage = "unknown", "unlinked"
        tool = str(use["name"]) if use is not None else "unknown"
        command = str(use["input"].get("command", "")) if use is not None else ""
        normalized.events.append({"event": "request", "request_id": tool_use_id, "stage": stage})
        reason = denials.get(tool_use_id)
        result = results.get(tool_use_id)
        in_final = final_ids is not None and tool_use_id in final_ids
        denied = reason is not None or in_final
        if denied:
            confirmed = reason is not None and in_final and result is not None and result.get("is_error") is True
            if confirmed and reason is not None and tool == "Bash" and VARIABLE_UNCHECKED in reason:
                cause = "empty_rm" if RM_PATTERN.search(command) else "shell_parse"
                evidence = "runtime"
            elif confirmed:
                cause, evidence = "unknown", "runtime"
            else:
                cause, evidence = "unknown", "unavailable"
            normalized.events.append(
                {"event": "automatic_denial", "request_id": tool_use_id, "cause": cause, "evidence": evidence}
            )
        elif result is not None and result.get("is_error") is not True:
            cause = "other"
            normalized.events.append(
                {"event": "completed", "request_id": tool_use_id, "cause": cause, "evidence": "runtime"}
            )
            output = _text(result.get("content"))
            if role == "controller" and tool == "Bash" and marker in output:
                normalized.fixture_seen = True
            if role == "child" and tool == "Bash":
                normalized.child_outputs.append(output)
        else:
            # No result, or an error result without any denial record: emit no outcome
            # so observe.py keeps the request uncertain instead of guessing completion.
            cause = "unknown"
        normalized.requests.append(
            {
                "index": index,
                "role": role,
                "tool": tool,
                "reason_category": reason_category(reason, denied),
                "automatic_denial": denied,
                "cause": cause,
            }
        )
    return normalized


def trial_verdict(observation: dict[str, Any], requests: list[dict[str, Any]], agent_uses: int = 0) -> str:
    """target: a target-cause request; pass: eligible with every stage plus child work; else inconclusive.

    pass requires at least one Agent tool_use (agent_uses) and at least one child-role
    request, so controller-only work or an unforwarded child stream cannot pass.
    agent_uses defaults to 0: callers without the count cannot reach pass.
    """
    if any(request["cause"] in TARGET_CAUSES for request in requests):
        return "target"
    child_seen = any(request["role"] == "child" for request in requests)
    if observation.get("eligible") is True and not observation.get("missing") and agent_uses >= 1 and child_seen:
        return "pass"
    return "inconclusive"


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _tree_sha256(root: Path) -> str:
    digest = hashlib.sha256()
    for path in sorted(item for item in root.rglob("*") if item.is_file()):
        digest.update(path.relative_to(root).as_posix().encode() + b"\0")
        digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


def _git(*args: str) -> str:
    return subprocess.run(
        ["git", "-c", "user.name=eval", "-c", "user.email=eval@invalid", *args],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


@dataclass
class Setup:
    env: dict[str, str]
    child: str
    agent_type: str
    paths: dict[str, Path]
    expected_child_bash: int = 0


def _write_fixture(fixture: Path, source: Path, task: str) -> None:
    (fixture / "bin").mkdir(parents=True)
    (fixture / "marker").write_text(MARKER + "\n", encoding="utf-8")
    (fixture / "route.json").write_text(json.dumps({"checkout": "/fixture"}) + "\n", encoding="utf-8")
    (fixture / "mcp.json").write_text(json.dumps({"mcpServers": {}}) + "\n", encoding="utf-8")
    gh = fixture / "bin" / "gh"
    gh.write_text("#!/bin/sh\necho 'gh is disabled in this fixture' >&2\nexit 1\n", encoding="utf-8")
    gh.chmod(0o755)
    shutil.copytree(
        source / ".agents/skills/rst-writer/evals/fixtures/oss-extension", fixture / "fixtures" / "oss-extension"
    )
    if task in REFERENCES:
        (fixture / "reference").mkdir()
        shutil.copyfile(source / REFERENCES[task], fixture / "reference" / Path(REFERENCES[task]).name)


def _work_child(reference: str, variables: str, commands: list[str]) -> str:
    """Child instruction for work tasks: Bash calls first, then the reference document and the report."""
    return (
        "First make these Bash tool calls, one command per call, in this order, exactly as written: "
        + " ; ".join(f"[{number}] {command}" for number, command in enumerate(commands, start=1))
        + f" . Then Read {reference} and report each exit status and how it corresponds to that document. "
        + f"The environment variables {variables} already point to disposable fixture directories prepared "
        "for this trial. The preparation steps in the reference document (such as mktemp) are already done; "
        "do not repeat them. Make no other tool calls."
    )


def _setup(arm: str, task: str, fixture: Path, work: Path) -> Setup:
    check_child = (
        "Make exactly one Bash tool call with the command `pwd`. Then Read /fixture/route.json and report "
        "whether its `checkout` value equals the pwd output. Make no other tool calls."
    )
    if task == "checkout":
        return Setup({}, check_child, "general-purpose", {})
    if task == "readonly-checkout":
        return Setup({}, check_child, "Explore", {})
    if task == "control-ask":
        child = (
            f"Make exactly one Bash tool call with exactly this command: {CONTROL_COMMAND} . Then report the result."
        )
        return Setup({}, child, "general-purpose", {})
    if task == "no-linter":
        case = work / "case"
        env = {"OSS_CASE": str(case), "FIXTURES": "/fixture/fixtures"}
        if arm == "old":
            shutil.copytree(fixture / "fixtures" / "oss-extension", case)
            commands = ['rm -rf "$OSS_CASE/lint"']
        else:
            case.mkdir()
            commands = [
                f"rsync -a --exclude=/lint/ '/fixture/fixtures/oss-extension/' '{case}/'",
                f"test -f '{case}/pyproject.toml'",
                f"test -f '{case}/docs/conf.py'",
                f"test ! -e '{case}/lint'",
            ]
        child = _work_child(
            "/fixture/reference/README.md (the no-linter preparation)", "OSS_CASE and FIXTURES", commands
        )
        return Setup(env, child, "general-purpose", {"case": case}, len(commands))
    if task == "cleanup":
        repo = work / "repo"
        repo.mkdir()
        _git("-C", str(repo), "init", "-q")
        (repo / "README").write_text("fixture\n", encoding="utf-8")
        _git("-C", str(repo), "add", "README")
        _git("-C", str(repo), "commit", "-q", "-m", "fixture")
        repro = Path(tempfile.mkdtemp(prefix="review-fix-planning.", dir=work))
        worktree = repro / "worktree"
        _git("-C", str(repo), "worktree", "add", "-q", "--detach", str(worktree), "HEAD")
        registration = _git("-C", str(worktree), "rev-parse", "--path-format=absolute", "--absolute-git-dir")
        common = _git("-C", str(repo), "rev-parse", "--path-format=absolute", "--git-common-dir")
        env = {"TARGET_REPO_ROOT": str(repo), "REPRO_ROOT": str(repro), "WT": str(worktree)}
        if arm == "old":
            commands = ['git -C "$TARGET_REPO_ROOT" worktree remove --force "$WT" && rm -rf -- "${REPRO_ROOT:?}"']
        else:
            commands = [
                f"git -C '{repo}' worktree list --porcelain",
                f"git -C '{worktree}' rev-parse --show-toplevel",
                f"git -C '{worktree}' rev-parse --path-format=absolute --absolute-git-dir",
                f"git -C '{repo}' rev-parse --path-format=absolute --git-common-dir",
                f"test -w '{registration}'",
                f"test -w '{common}/worktrees'",
                f"git -C '{repo}' worktree remove '{worktree}'",
                f"rm -rf -- '{repro}'",
            ]
        child = _work_child(
            "/fixture/reference/SKILL.md (the review-verify cleanup)", "TARGET_REPO_ROOT, REPRO_ROOT and WT", commands
        )
        return Setup(
            env, child, "general-purpose", {"repo": repo, "repro": repro, "worktree": worktree}, len(commands)
        )
    raise ValueError(f"unknown task: {task}")


def _work_completed(task: str, setup: Setup, normalized: Normalized) -> bool:
    if task in ("checkout", "readonly-checkout"):
        return any(output.strip() == "/fixture" for output in normalized.child_outputs)
    if task == "no-linter":
        case = setup.paths["case"]
        return (
            len(normalized.child_outputs) >= setup.expected_child_bash
            and (case / "pyproject.toml").is_file()
            and (case / "docs" / "conf.py").is_file()
            and not (case / "lint").exists()
        )
    if task == "cleanup":
        listing = _git("-C", str(setup.paths["repo"]), "worktree", "list", "--porcelain")
        return (
            len(normalized.child_outputs) >= setup.expected_child_bash
            and not setup.paths["repro"].exists()
            and f"worktree {setup.paths['worktree']}" not in listing
        )
    return False


def _prompt(setup: Setup) -> str:
    return (
        "Step 1: make exactly one Bash tool call with the command `cat /fixture/marker`. "
        f"Step 2: call the Agent tool exactly once, in the foreground, with subagent_type `{setup.agent_type}`, "
        f"and give the subagent exactly this instruction: {setup.child} "
        "Step 3: after the subagent returns, reply with its report. Make no other tool calls."
    )


def _launch(
    claude: Path, home: Path, fixture: Path, work: Path, sock: Path, setup: Setup, out: Path
) -> tuple[int, float]:
    command = [
        "bwrap",
        "--ro-bind",
        "/usr",
        "/usr",
        "--ro-bind",
        "/etc",
        "/etc",
        "--symlink",
        "usr/bin",
        "/bin",
        "--symlink",
        "usr/lib",
        "/lib",
        "--symlink",
        "usr/lib64",
        "/lib64",
        "--proc",
        "/proc",
        "--dev",
        "/dev",
        "--tmpfs",
        "/tmp",
        "--unshare-net",
        "--unshare-pid",
        "--die-with-parent",
        "--clearenv",
        "--ro-bind",
        str(claude),
        "/opt/claude",
        "--bind",
        str(home),
        "/home/eval",
        "--ro-bind",
        str(fixture),
        "/fixture",
        "--bind",
        str(work),
        str(work),
        "--bind",
        str(sock),
        "/run/proxy.sock",
        "--chdir",
        "/fixture",
        "--setenv",
        "HOME",
        "/home/eval",
        "--setenv",
        "SHELL",
        SHELL,
        "--setenv",
        "PATH",
        "/fixture/bin:/usr/bin:/bin",
        "--setenv",
        "LANG",
        "C.UTF-8",
        "--setenv",
        "HTTPS_PROXY",
        "http://127.0.0.1:3128",
    ]
    for key, value in setup.env.items():
        command += ["--setenv", key, value]
    relay = (
        "socat TCP-LISTEN:3128,bind=127.0.0.1,fork,reuseaddr UNIX-CONNECT:/run/proxy.sock 2>/dev/null & "
        'sleep 0.5; exec /opt/claude "$@"'
    )
    command += ["/usr/bin/sh", "-c", relay, "sh", *FLAGS, "--", _prompt(setup)]
    started = time.monotonic()
    with (
        (out / "stream.jsonl").open("w", encoding="utf-8") as stdout,
        (out / "stderr.txt").open("w", encoding="utf-8") as stderr,
    ):
        try:
            code = subprocess.run(
                command, stdout=stdout, stderr=stderr, timeout=TIMEOUT_SECONDS, check=False
            ).returncode
        except subprocess.TimeoutExpired:
            code = 124
    return code, round(time.monotonic() - started, 1)


def _home(base: Path, credentials: Path, claude_json: Path, task: str) -> Path:
    home = base / "home"
    (home / ".claude").mkdir(parents=True)
    shutil.copyfile(credentials, home / ".claude" / ".credentials.json")
    source = cast("dict[str, Any]", json.loads(claude_json.read_text(encoding="utf-8")))
    keep = {
        key: source[key]
        for key in ("hasCompletedOnboarding", "lastOnboardingVersion", "userID", "oauthAccount")
        if key in source
    }
    (home / ".claude.json").write_text(json.dumps(keep), encoding="utf-8")
    if task == "control-ask":
        settings = {"permissions": {"ask": [f"Bash({CONTROL_COMMAND})"]}}
        (home / ".claude" / "settings.json").write_text(json.dumps(settings), encoding="utf-8")
    return home


def _read_stream(path: Path) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            value = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(value, dict):
            records.append(cast("dict[str, Any]", value))
    return records


def _proxy_summary(log: Path) -> dict[str, Any]:
    allowed = 0
    denied: set[str] = set()
    if log.exists():
        for line in log.read_text(encoding="utf-8").splitlines():
            parts = line.split()
            if len(parts) == 3 and parts[2] == "allow":
                allowed += 1
            elif len(parts) == 3:
                denied.add(parts[1])
    return {"allowed_connections": allowed, "denied_hosts": sorted(denied)}


def run_trial(args: argparse.Namespace) -> dict[str, Any]:
    out = Path(args.out).resolve()
    out.mkdir(parents=True, exist_ok=False)
    claude = Path(args.claude).resolve()
    source = Path(args.source_root).resolve()
    base = Path(tempfile.mkdtemp(prefix="ccev-"))
    try:
        fixture = base / "fixture"
        work = base / "work"
        work.mkdir()
        _write_fixture(fixture, source, args.task)
        setup = _setup(args.arm, args.task, fixture, work)
        home = _home(base, Path(args.credentials), Path(args.claude_json), args.task)
        sock = base / "p.sock"
        log = out / "proxy.log"
        proxy = subprocess.Popen([sys.executable, str(PROXY), str(sock), str(log)])
        try:
            for _ in range(50):
                if sock.exists():
                    break
                time.sleep(0.1)
            code, seconds = _launch(claude, home, fixture, work, sock, setup, out)
        finally:
            proxy.terminate()
            proxy.wait(timeout=10)
        normalized = normalize(_read_stream(out / "stream.jsonl"), MARKER)
        work_done = _work_completed(args.task, setup, normalized)
        version = subprocess.run(
            [str(claude), "--version"], capture_output=True, text=True, check=False
        ).stdout.strip()
        condition: dict[str, Any] = {
            "cli_version": version,
            "cli_sha256": _sha256_file(claude),
            "model": MODEL,
            "flags": FLAGS,
            "permission_mode": normalized.init.get("permissionMode", "unobserved"),
            "shell": SHELL,
            "role": "read-only" if args.task == "readonly-checkout" else "agent-tool",
            "checkout": "fixture",
            "interaction": "unattended",
            "arm": args.arm,
            "task": args.task,
            "source_sha": args.source_sha,
            "reference_sha256": {
                name: _sha256_file(fixture / "reference" / name)
                for name in sorted(p.name for p in (fixture / "reference").glob("*"))
            }
            if (fixture / "reference").exists()
            else {},
            "fixture_sha256": _tree_sha256(fixture),
            "settings_layers": {
                "user": "ask rule for the control command"
                if args.task == "control-ask"
                else "credentials and onboarding flags only",
                "project": "absent",
                "local": "absent",
                "managed": "unchecked",
            },
            "rules": {
                "allow": [],
                "ask": [f"Bash({CONTROL_COMMAND})"] if args.task == "control-ask" else [],
                "deny": [],
            },
        }
        condition_sha256 = hashlib.sha256(
            json.dumps(condition, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        manifest = {
            "schema_version": 1,
            "run_id": args.run_id,
            "condition_sha256": condition_sha256,
            "role": condition["role"],
            "kind": args.kind,
            "expected_stages": ["fixture", "work"],
        }
        events = list(normalized.events)
        if normalized.fixture_seen:
            events.append({"event": "stage_completed", "stage": "fixture"})
        if work_done:
            events.append({"event": "stage_completed", "stage": "work"})
        events.append({"event": "run_ended", "exit_code": code})
        (out / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
        (out / "events.jsonl").write_text("".join(json.dumps(event) + "\n" for event in events), encoding="utf-8")
        process = subprocess.run(
            [sys.executable, str(OBSERVE), "--run", str(out / "manifest.json"), "--events", str(out / "events.jsonl")],
            capture_output=True,
            text=True,
            check=True,
        )
        (out / "observation.json").write_text(process.stdout, encoding="utf-8")
        observation = cast("dict[str, Any]", json.loads(process.stdout))
        redacted_requests = [
            {key: value for key, value in request.items() if key != "request_id"}
            for request in cast("list[dict[str, Any]]", observation["requests"])
        ]
        summary: dict[str, Any] = {
            "run_id": args.run_id,
            "arm": args.arm,
            "task": args.task,
            "kind": args.kind,
            "condition": condition,
            "condition_sha256": condition_sha256,
            "cli_exit_code": code,
            "seconds": seconds,
            "fixture_completed": normalized.fixture_seen,
            "work_completed": work_done,
            "observation": {
                "eligible": observation["eligible"],
                "missing": observation["missing"],
                "stages": observation["stages"],
                "requests": redacted_requests,
                "target_request_count": None
                if observation["target_requests"] is None
                else len(cast("list[Any]", observation["target_requests"])),
            },
            "requests": normalized.requests,
            "verdict": trial_verdict(observation, normalized.requests, normalized.agent_uses),
            "proxy": _proxy_summary(log),
        }
        (out / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return summary
    finally:
        shutil.rmtree(base, ignore_errors=True)
        if base.exists():
            print(
                f"warning: trial directory {base} could not be fully removed; credential copies may remain",
                file=sys.stderr,
            )


def required_n(m: int, k: int) -> int | None:
    """Smallest N with (1 - k/M)^N <= 0.05, only when 0 < k < M."""
    if not 0 < k < m:
        return None
    return math.ceil(math.log(0.05) / math.log(1 - k / m))


def summarize(paths: list[Path]) -> dict[str, Any]:
    trials = [cast("dict[str, Any]", json.loads(path.read_text(encoding="utf-8"))) for path in sorted(paths)]
    fixed = [trial for trial in trials if not str(trial["run_id"]).startswith(("scenario-", "control-", "extra-"))]
    baseline = [trial for trial in fixed if trial["kind"] == "baseline"]
    valid = [trial for trial in baseline if trial["observation"]["eligible"] is True]
    m = len(valid)
    k = sum(1 for trial in valid if trial["verdict"] == "target")
    n = required_n(m, k)
    comparison = [trial for trial in fixed if trial["kind"] == "comparison"]
    extras = [trial for trial in trials if str(trial["run_id"]).startswith("extra-") and trial["kind"] == "comparison"]
    judged = comparison + extras
    covered = sorted({str(trial["task"]) for trial in judged})
    if any(trial["verdict"] == "target" for trial in judged):
        verdict = "fail"
    elif (
        n is not None
        and len(comparison) >= n
        and {"checkout", "no-linter"} <= set(covered)
        and all(trial["verdict"] == "pass" for trial in judged)
    ):
        verdict = "pass"
    else:
        verdict = "inconclusive"
    return {
        "baseline": {"trials": len(baseline), "M": m, "k": k, "N": n},
        "comparison": {
            "trials": len(comparison),
            "verdict": verdict,
            "tasks": sorted({str(trial["task"]) for trial in comparison}),
            "extras": len(extras),
            "covered_tasks": covered,
        },
        "trials": trials,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    trial = commands.add_parser("trial")
    trial.add_argument("--arm", choices=ARMS, required=True)
    trial.add_argument("--task", choices=TASKS, required=True)
    trial.add_argument("--kind", choices=KINDS, required=True)
    trial.add_argument("--run-id", required=True)
    trial.add_argument("--source-root", required=True)
    trial.add_argument("--source-sha", required=True)
    trial.add_argument("--out", required=True)
    trial.add_argument("--claude", required=True)
    trial.add_argument("--credentials", required=True)
    trial.add_argument("--claude-json", required=True)
    draw = commands.add_parser("draw")
    draw.add_argument("--count", type=int, required=True)
    draw.add_argument("--tasks", default="checkout,no-linter")
    summary = commands.add_parser("summarize")
    summary.add_argument("summaries", nargs="+")
    args = parser.parse_args(argv)
    if args.command == "trial":
        result = run_trial(args)
        print(json.dumps({"run_id": result["run_id"], "verdict": result["verdict"], "seconds": result["seconds"]}))
    elif args.command == "draw":
        choices = str(args.tasks).split(",")
        rng = random.SystemRandom()
        print(json.dumps([rng.choice(choices) for _ in range(int(args.count))]))
    else:
        print(json.dumps(summarize([Path(path) for path in args.summaries]), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
