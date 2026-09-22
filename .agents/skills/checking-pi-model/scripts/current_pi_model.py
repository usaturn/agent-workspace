#!/usr/bin/env python3
"""Report which pi model this session is running.

Evidence order:

1. ``--session-file``, then ``PI_SESSION_FILE``, then ``PI_SUBAGENT_SESSION``:
   the session JSONL that pi itself is writing for this session.
2. Self-identification: the session JSONL that already contains this command
   line, read from the ancestor shell process command line.
3. The newest session whose header ``cwd`` matches: reported as inferred, never
   as a confirmed answer.

``PI_PROVIDER`` / ``PI_MODEL`` / ``PI_REASONING_LEVEL`` are the runtime's own
statement when the shell tool injects the session environment. The session file
is still read to cross-check them and to report the session id.

Exit codes: 0 confirmed, 2 unresolved (ambiguous or conflicting), 1 usage error.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, cast

EXIT_OK = 0
EXIT_USAGE = 1
EXIT_UNRESOLVED = 2

SESSION_FILE_ENV = "PI_SESSION_FILE"
SUBAGENT_SESSION_ENV = "PI_SUBAGENT_SESSION"
SESSION_DIR_ENV = "PI_CODING_AGENT_SESSION_DIR"
CONFIG_DIR_ENV = "PI_CODING_AGENT_DIR"
PROVIDER_ENV = "PI_PROVIDER"
MODEL_ENV = "PI_MODEL"
REASONING_ENV = "PI_REASONING_LEVEL"

TAIL_BYTES = 65536
MAX_ANCESTOR_HOPS = 8
CANDIDATE_WINDOW_SECONDS = 900.0
MIN_TOKEN_LENGTH = 6
IDENTIFY_SCORE_THRESHOLD = 3
HOP_WEIGHT = {0: 3, 1: 2}

SOURCE_SHELL_ENV = "shell-env"
SOURCE_EXPLICIT = "session-file-explicit"
SOURCE_SESSION_FILE = "session-file"
SOURCE_SUBAGENT_SESSION = "subagent-session"
SOURCE_SELF_IDENTIFIED = "session-file-self-identified"
SOURCE_INFERRED = "session-file-inferred"


@dataclass(frozen=True)
class Evidence:
    """What a session JSONL says about its own model."""

    session_file: Path
    session_id: str | None
    session_cwd: str | None
    selected_provider: str | None
    selected_model: str | None
    selected_at: str | None
    reasoning_level: str | None
    observed_provider: str | None
    observed_model: str | None
    observed_api: str | None
    observed_response_model: str | None
    observed_at: str | None


@dataclass
class Report:
    """Resolution result rendered as text or JSON."""

    ok: bool = False
    provider: str | None = None
    model: str | None = None
    source: str = ""
    session_file: str | None = None
    session_id: str | None = None
    session_cwd: str | None = None
    reasoning_level: str | None = None
    selected: dict[str, str | None] | None = None
    observed: dict[str, str | None] | None = None
    conflicts: list[str] = field(default_factory=list[str])
    warnings: list[str] = field(default_factory=list[str])
    candidates: list[dict[str, str]] = field(default_factory=list[dict[str, str]])

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "provider": self.provider,
            "model": self.model,
            "source": self.source,
            "session_file": self.session_file,
            "session_id": self.session_id,
            "session_cwd": self.session_cwd,
            "reasoning_level": self.reasoning_level,
            "selected": self.selected,
            "observed": self.observed,
            "conflicts": self.conflicts,
            "warnings": self.warnings,
            "candidates": self.candidates,
        }


def parse_args(argv: Sequence[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Report the pi model for the current session.")
    parser.add_argument("--json", action="store_true", help="emit a JSON object instead of text lines")
    parser.add_argument("--session-file", help="read this session JSONL instead of resolving the current one")
    parser.add_argument(
        "--session-dir", help="session storage root (default: PI_CODING_AGENT_SESSION_DIR or ~/.pi/agent/sessions)"
    )
    parser.add_argument("--cwd", help="working directory whose sessions are candidates (default: current directory)")
    parser.add_argument(
        "--recent-window",
        type=float,
        default=CANDIDATE_WINDOW_SECONDS,
        help="only consider sessions modified within this many seconds when resolving the current one",
    )
    return parser.parse_args(argv)


def clean(value: str | None) -> str | None:
    if value is None:
        return None
    stripped = value.strip()
    return stripped or None


def session_root(override: str | None, environ: Mapping[str, str]) -> Path:
    explicit = clean(override)
    if explicit is not None:
        return Path(explicit)
    from_env = clean(environ.get(SESSION_DIR_ENV))
    if from_env is not None:
        return Path(from_env)
    config_dir = clean(environ.get(CONFIG_DIR_ENV))
    base = Path(config_dir) if config_dir is not None else Path.home() / ".pi" / "agent"
    return base / "sessions"


def load_record(text: str) -> dict[str, Any] | None:
    try:
        payload: Any = json.loads(text)
    except json.JSONDecodeError:
        return None
    if isinstance(payload, dict):
        return cast("dict[str, Any]", payload)
    return None


def as_record(value: Any) -> dict[str, Any] | None:
    """Return value as a JSON object, or None when it is not one."""
    if isinstance(value, dict):
        return cast("dict[str, Any]", value)
    return None


def read_header(path: Path) -> dict[str, Any] | None:
    try:
        with path.open(encoding="utf-8") as handle:
            for line in handle:
                if not line.strip():
                    continue
                record = load_record(line)
                return record if record is not None and record.get("type") == "session" else None
    except OSError:
        return None
    return None


def read_tail(path: Path, limit: int = TAIL_BYTES) -> str:
    try:
        size = path.stat().st_size
        with path.open("rb") as handle:
            if size > limit:
                handle.seek(size - limit)
            raw = handle.read()
    except OSError:
        return ""
    return raw.decode("utf-8", errors="replace")


def read_evidence(path: Path) -> Evidence | None:
    header = read_header(path)
    if header is None:
        return None
    session_id = header.get("id") if isinstance(header.get("id"), str) else None
    session_cwd = header.get("cwd") if isinstance(header.get("cwd"), str) else None
    selected_provider = selected_model = selected_at = None
    reasoning_level = None
    observed: dict[str, str | None] = {}
    observed_at = None
    try:
        handle = path.open(encoding="utf-8")
    except OSError:
        return None
    with handle:
        for line in handle:
            if not line.strip():
                continue
            record = load_record(line)
            if record is None:
                continue
            record_type = record.get("type")
            timestamp = record.get("timestamp") if isinstance(record.get("timestamp"), str) else None
            if record_type == "model_change":
                provider = record.get("provider")
                model_id = record.get("modelId")
                selected_provider = provider if isinstance(provider, str) else None
                selected_model = model_id if isinstance(model_id, str) else None
                selected_at = timestamp
            elif record_type == "thinking_level_change":
                level = record.get("level")
                reasoning_level = level if isinstance(level, str) else None
            elif record_type == "message":
                message = as_record(record.get("message"))
                if message is None or message.get("role") != "assistant":
                    continue
                provider = message.get("provider") if isinstance(message.get("provider"), str) else None
                model = message.get("model") if isinstance(message.get("model"), str) else None
                if provider is None and model is None:
                    continue
                observed = {
                    "provider": provider,
                    "model": model,
                    "api": message.get("api") if isinstance(message.get("api"), str) else None,
                    "response_model": message.get("responseModel")
                    if isinstance(message.get("responseModel"), str)
                    else None,
                }
                observed_at = timestamp
    return Evidence(
        session_file=path,
        session_id=session_id,
        session_cwd=session_cwd,
        selected_provider=selected_provider,
        selected_model=selected_model,
        selected_at=selected_at,
        reasoning_level=reasoning_level,
        observed_provider=observed.get("provider"),
        observed_model=observed.get("model"),
        observed_api=observed.get("api"),
        observed_response_model=observed.get("response_model"),
        observed_at=observed_at,
    )


def git_roots(cwd: str) -> list[str]:
    """Repository roots for cwd: the work tree root and the main checkout behind a linked worktree."""
    command = ["git", "-C", cwd, "rev-parse", "--show-toplevel", "--path-format=absolute", "--git-common-dir"]
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=5, check=False)
    except OSError, subprocess.SubprocessError:
        return []
    if result.returncode != 0:
        return []
    roots: list[str] = []
    for line in result.stdout.splitlines():
        entry = line.strip()
        if not entry:
            continue
        roots.append(str(Path(entry).parent) if entry.endswith("/.git") else entry)
    return roots


def search_roots(cwd: str) -> list[str]:
    """Directories whose sessions may belong to the caller, nearest first."""
    resolved = Path(cwd).resolve()
    roots = [str(resolved), *[str(parent) for parent in resolved.parents]]
    for root in git_roots(str(resolved)):
        if root not in roots:
            roots.append(root)
    return roots


def candidate_sessions(root: Path, cwd: str) -> list[Path]:
    """Sessions for cwd, an ancestor of it, or a repository root of it; nearest cwd first."""
    roots = search_roots(cwd)
    try:
        files = list(root.glob("**/*.jsonl"))
    except OSError:
        return []
    matched: list[tuple[int, float, Path]] = []
    for path in files:
        header = read_header(path)
        if header is None:
            continue
        session_cwd = header.get("cwd")
        if not isinstance(session_cwd, str) or session_cwd not in roots:
            continue
        try:
            matched.append((roots.index(session_cwd), path.stat().st_mtime, path))
        except OSError:
            continue
    matched.sort(key=lambda item: (item[0], -item[1]))
    return [path for _, _, path in matched]


def ancestor_command_lines() -> list[str]:
    lines: list[str] = []
    pid = os.getpid()
    for _ in range(MAX_ANCESTOR_HOPS):
        try:
            stat = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8")
            parent = int(stat.rsplit(")", 1)[1].split()[1])
        except OSError, ValueError, IndexError:
            break
        if parent <= 1:
            break
        try:
            raw = Path(f"/proc/{parent}/cmdline").read_bytes()
        except OSError:
            break
        line = raw.replace(b"\0", b" ").decode("utf-8", errors="replace").strip()
        if line:
            lines.append(line)
        pid = parent
    return lines


def distinctive_tokens(command_lines: Sequence[str]) -> dict[str, int]:
    """Tokens that identify this command line, weighted by how close the ancestor is."""
    tokens: dict[str, int] = {}
    for hop, line in enumerate(command_lines):
        weight = HOP_WEIGHT.get(hop, 1)
        for token in line.split():
            if len(token) < MIN_TOKEN_LENGTH:
                continue
            if not any(marker in token for marker in ("/", ".", "-", "_")):
                continue
            tokens[token] = max(tokens.get(token, 0), weight)
    return tokens


def self_identify(candidates: Sequence[Path], command_lines: Sequence[str]) -> Path | None:
    """Return the candidate session that already contains this command line."""
    tokens = distinctive_tokens(command_lines)
    if not tokens:
        return None
    best: tuple[int, float] | None = None
    best_path: Path | None = None
    for path in candidates:
        text = read_tail(path)
        if not text:
            continue
        score = sum(weight for token, weight in tokens.items() if token in text)
        if score < IDENTIFY_SCORE_THRESHOLD:
            continue
        try:
            mtime = path.stat().st_mtime
        except OSError:
            continue
        if best is None or (score, mtime) > best:
            best = (score, mtime)
            best_path = path
    return best_path


def recent_sessions(root: Path, cwd: str, window: float) -> list[Path]:
    """Candidate sessions modified within the window, nearest cwd first.

    The window is measured from now, not from the newest candidate: a session
    that stopped being written hours ago must not be offered as the session
    that is running this command.
    """
    paths = candidate_sessions(root, cwd)
    if window <= 0:
        return paths
    now = time.time()
    recent: list[Path] = []
    for path in paths:
        try:
            if now - path.stat().st_mtime <= window:
                recent.append(path)
        except OSError:
            continue
    return recent


def resolve(environ: Mapping[str, str], args: argparse.Namespace) -> Report:
    root = session_root(args.session_dir, environ)
    cwd = clean(args.cwd) or os.getcwd()
    report = Report()
    path: Path | None = None
    explicit = clean(args.session_file)
    session_file_env = clean(environ.get(SESSION_FILE_ENV))
    subagent_session_env = clean(environ.get(SUBAGENT_SESSION_ENV))
    if explicit is not None:
        path, report.source = Path(explicit), SOURCE_EXPLICIT
    elif session_file_env is not None:
        path, report.source = Path(session_file_env), SOURCE_SESSION_FILE
    elif subagent_session_env is not None:
        path, report.source = Path(subagent_session_env), SOURCE_SUBAGENT_SESSION
    else:
        candidates = recent_sessions(root, cwd, args.recent_window)
        identified = self_identify(candidates, ancestor_command_lines())
        if identified is not None:
            path, report.source = identified, SOURCE_SELF_IDENTIFIED
        elif candidates:
            path, report.source = candidates[0], SOURCE_INFERRED
            report.warnings.append(
                "no session file contains this command line; fell back to the newest session for this cwd"
            )
            report.candidates = [
                {"file": str(candidate), "mtime": str(candidate.stat().st_mtime)} for candidate in candidates[1:5]
            ]
        else:
            report.warnings.append(
                f"no session file for this cwd or its repository roots was modified in the last "
                f"{args.recent_window:.0f}s; re-run after a tool call, or pass --session-file"
            )

    evidence = read_evidence(path) if path is not None else None
    if evidence is not None:
        report.session_file = str(evidence.session_file)
        report.session_id = evidence.session_id
        report.session_cwd = evidence.session_cwd
        report.selected = {
            "provider": evidence.selected_provider,
            "model": evidence.selected_model,
            "timestamp": evidence.selected_at,
        }
        if evidence.observed_model is not None or evidence.observed_provider is not None:
            report.observed = {
                "provider": evidence.observed_provider,
                "model": evidence.observed_model,
                "api": evidence.observed_api,
                "response_model": evidence.observed_response_model,
                "timestamp": evidence.observed_at,
            }

    env_provider = clean(environ.get(PROVIDER_ENV))
    env_model = clean(environ.get(MODEL_ENV))
    if (env_provider is None) != (env_model is None):
        report.warnings.append(f"only one of {PROVIDER_ENV}/{MODEL_ENV} is set; treating the pair as incomplete")

    selected_model = evidence.selected_model if evidence is not None else None
    selected_provider = evidence.selected_provider if evidence is not None else None
    if env_provider is not None and env_model is not None:
        report.provider, report.model, report.source = env_provider, env_model, SOURCE_SHELL_ENV
        if selected_model is not None and (selected_model != env_model or selected_provider != env_provider):
            report.conflicts.append(
                f"{PROVIDER_ENV}/{MODEL_ENV} is {env_provider}/{env_model} but the session file selected "
                f"{selected_provider}/{selected_model}"
            )
    elif selected_model is not None:
        report.provider, report.model = selected_provider, selected_model
    else:
        report.warnings.append("no runtime variable and no session model_change were available")

    if evidence is not None and evidence.observed_model is not None and selected_model is not None:
        stale = (
            evidence.selected_at is not None
            and evidence.observed_at is not None
            and evidence.observed_at < evidence.selected_at
        )
        if stale:
            report.warnings.append("the last assistant reply predates the current model selection; ignoring it")
        elif evidence.observed_model != selected_model:
            report.conflicts.append(
                f"the session selected {selected_provider}/{selected_model} but the last assistant reply "
                f"came from {evidence.observed_provider}/{evidence.observed_model}"
            )

    report.reasoning_level = clean(environ.get(REASONING_ENV)) or (
        evidence.reasoning_level if evidence is not None else None
    )
    report.ok = report.model is not None and not report.conflicts and report.source != SOURCE_INFERRED
    return report


def render_text(report: Report) -> str:
    lines = [f"model: {report.provider}/{report.model}" if report.model is not None else "model: unresolved"]
    lines.append(f"source: {report.source}")
    if report.session_file is not None:
        lines.append(f"session: {report.session_file}")
        detail = f"  id={report.session_id} cwd={report.session_cwd}"
        lines.append(detail)
    if report.selected is not None:
        lines.append(
            f"selected: {report.selected['provider']}/{report.selected['model']} @ {report.selected['timestamp']}"
        )
    if report.observed is not None:
        lines.append(
            f"observed: {report.observed['provider']}/{report.observed['model']} "
            f"(api={report.observed['api']}, response_model={report.observed['response_model']})"
        )
    if report.reasoning_level is not None:
        lines.append(f"reasoning: {report.reasoning_level}")
    lines.extend(f"conflict: {conflict}" for conflict in report.conflicts)
    lines.extend(f"warning: {warning}" for warning in report.warnings)
    lines.extend(f"candidate: {candidate['file']}" for candidate in report.candidates)
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(list(sys.argv[1:] if argv is None else argv))
    report = resolve(os.environ, args)
    if args.json:
        sys.stdout.write(json.dumps(report.to_dict(), ensure_ascii=False, indent=2) + "\n")
    else:
        sys.stdout.write(render_text(report) + "\n")
    if report.ok:
        return EXIT_OK
    return EXIT_UNRESOLVED


if __name__ == "__main__":
    sys.exit(main())
