"""Read-only planning for path-keyed coding-agent state (Linux, standard layouts)."""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import cast

from pydantic import JsonValue

Snapshot = dict[str, bytes | None]


class MigrationError(ValueError):
    """An input cannot be migrated without guessing or overwriting state."""


def safe_path(path: Path) -> None:
    """Reject symlink ancestors as well as a symlink at the selected path."""
    if not path.is_absolute() or os.path.normpath(str(path)) != str(path) or ".." in path.parts:
        raise MigrationError(f"expected a normalized absolute path: {path}")
    for item in reversed((path, *path.parents)):
        if item.is_symlink():
            raise MigrationError(f"symlink is not supported: {item}")
        if item.exists() and item != path and not item.is_dir():
            raise MigrationError(f"non-directory ancestor: {item}")


def snapshot(path: Path) -> Snapshot | None:
    safe_path(path)
    if not path.exists():
        return None
    mode = path.stat().st_mode
    if stat.S_ISREG(mode):
        return {"": path.read_bytes()}
    if not stat.S_ISDIR(mode):
        raise MigrationError(f"special file is not supported: {path}")
    result: Snapshot = {"": None}
    for item in sorted(path.rglob("*")):
        safe_path(item)
        if item.is_file():
            result[item.relative_to(path).as_posix()] = item.read_bytes()
        elif item.is_dir():
            result[item.relative_to(path).as_posix()] = None
        else:
            raise MigrationError(f"special file is not supported: {item}")
    return result


def digest(data: Snapshot | None) -> str | None:
    if data is None:
        return None
    hashes = [
        (key, hashlib.sha256(value).hexdigest() if value is not None else None) for key, value in sorted(data.items())
    ]
    return hashlib.sha256(json.dumps(hashes, ensure_ascii=False).encode()).hexdigest()


def _object_pairs(pairs: list[tuple[str, JsonValue]]) -> dict[str, JsonValue]:
    data: dict[str, JsonValue] = {}
    for key, value in pairs:
        if key in data:
            raise MigrationError("duplicate JSON key (contents suppressed)")
        data[key] = value
    return data


def object_json(data: bytes, label: str) -> dict[str, JsonValue]:
    try:
        value = cast(JsonValue, json.loads(data, object_pairs_hook=_object_pairs))
    except (ValueError, UnicodeError) as exc:
        raise MigrationError(f"invalid JSON object: {label} (contents suppressed)") from exc
    if not isinstance(value, dict):
        raise MigrationError(f"expected JSON object: {label}")
    return value


def json_bytes(data: dict[str, JsonValue]) -> bytes:
    return (json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode()


def _within(path: str, root: str) -> bool:
    return path == root or path.startswith(root + "/")


def _root(path: str) -> None:
    safe_path(Path(path))
    if path == "/" or os.path.normpath(path) != path or path.endswith("/"):
        raise MigrationError(f"invalid workspace root: {path}")
    if Path(path).exists() and not Path(path).is_dir():
        raise MigrationError(f"workspace root is not a directory: {path}")


def _claude_name(path: str) -> str:
    # JS replaces each non-ASCII-alphanumeric UTF-16 code unit with '-'.
    units = path.encode("utf-16-le")
    return "".join(
        chr(n) if 48 <= n <= 57 or 65 <= n <= 90 or 97 <= n <= 122 else "-"
        for i in range(0, len(units), 2)
        if (n := int.from_bytes(units[i : i + 2], "little")) >= 0
    )


def _pi_name(path: str) -> str:
    return "--" + re.sub(r"[/\\:]", "-", path.removeprefix("/")) + "--"


def _pi_header(content: bytes) -> tuple[dict[str, JsonValue], str, bytes, bytes]:
    header, separator, body = content.partition(b"\n")
    data = object_json(header, "Pi session header")
    cwd = data.get("cwd")
    version = data.get("version", 1)
    if (
        data.get("type") != "session"
        or not isinstance(data.get("id"), str)
        or type(version) is not int
        or version not in (1, 2, 3)
        or not isinstance(cwd, str)
        or not cwd.startswith("/")
        or os.path.normpath(cwd) != cwd
    ):
        raise MigrationError("unsupported Pi session header")
    return data, cwd, separator, body


@dataclass
class Change:
    relative: str
    before: Snapshot | None
    after: Snapshot
    source: Path
    original: Snapshot
    mode: int | None


@dataclass
class MigrationPlan:
    changes: list[Change] = field(default_factory=list[Change])
    notices: list[str] = field(default_factory=list[str])

    def preview(self) -> dict[str, list[str]]:
        return {"changes": [change.relative for change in self.changes], "notices": self.notices}


def build_plan(home: Path, old: str, new: str, project_paths: list[str]) -> MigrationPlan:
    safe_path(home)
    if not home.is_dir():
        raise MigrationError("HOME must be an existing directory")
    _root(old)
    _root(new)
    if _within(old, new) or _within(new, old):
        raise MigrationError("old and new roots must be distinct and non-overlapping")
    for lock in (home / ".agent-workspace-state.lock", home / ".pi/agent/trust.json.lock"):
        safe_path(lock)
        if lock.exists():
            raise MigrationError(f"state is locked: {lock}")
    plan = MigrationPlan()
    known = {old}
    for path in project_paths:
        _root(path)
        if not _within(path, old):
            raise MigrationError("project-path must be inside old-root")
        known.add(path)

    def mapped(path: str) -> str:
        _root(path)
        known.add(path)
        return new + path[len(old) :]

    def add(relative: str, source: Path, after: Snapshot) -> None:
        target = home / relative
        before = snapshot(target)
        original = snapshot(source)
        if original is None:
            raise MigrationError(f"source disappeared: {source}")
        if before == after:
            return
        if source != target and before is not None:
            raise MigrationError(f"destination differs: {target}")
        mode = stat.S_IMODE(target.stat().st_mode) if before is not None and before[""] is not None else None
        plan.changes.append(Change(relative, before, after, source, original, mode))

    def migrate_keys(data: dict[str, JsonValue]) -> bool:
        changed = False
        for path, value in list(data.items()):
            if not _within(path, old):
                continue
            target = mapped(path)
            if target in data:
                if data[target] != value or type(data[target]) is not type(value):
                    raise MigrationError(f"destination key differs: {target}")
            else:
                data[target] = value
                changed = True
        return changed

    claude_path = home / ".claude.json"
    claude = snapshot(claude_path)
    if claude is not None:
        raw = claude[""]
        if raw is None:
            raise MigrationError(".claude.json must be a file")
        data = object_json(raw, ".claude.json")
        projects = data.get("projects", {})
        if not isinstance(projects, dict):
            raise MigrationError(".claude.json projects must be an object")
        if any(not isinstance(value, dict) for value in projects.values()):
            raise MigrationError(".claude.json project entries must be objects")
        if migrate_keys(projects):
            data["projects"] = projects
            add(".claude.json", claude_path, {"": json_bytes(data)})

    trust_path = home / ".pi/agent/trust.json"
    trust = snapshot(trust_path)
    if trust is not None:
        raw = trust[""]
        if raw is None:
            raise MigrationError("trust.json must be a file")
        data = object_json(raw, "Pi trust")
        if any(value is not None and type(value) is not bool for value in data.values()):
            raise MigrationError("Pi trust values must be boolean or null")
        if migrate_keys(data):
            add(".pi/agent/trust.json", trust_path, {"": json_bytes(data)})

    codex_path = home / ".codex/config.toml"
    codex = snapshot(codex_path)
    if codex is not None:
        raw = codex[""]
        if raw is None:
            raise MigrationError("config.toml must be a file")
        try:
            text = raw.decode()
            config = cast(dict[str, JsonValue], tomllib.loads(text))
            expected = cast(dict[str, JsonValue], tomllib.loads(text))
            projects = config.get("projects", {})
            if not isinstance(projects, dict):
                raise MigrationError("Codex projects must be an object")
            additions: dict[str, JsonValue] = {}
            for path, value in projects.items():
                if not _within(path, old):
                    continue
                if (
                    not isinstance(value, dict)
                    or set(value) != {"trust_level"}
                    or value["trust_level"] not in ("trusted", "untrusted")
                ):
                    raise MigrationError("unsupported Codex project trust schema")
                target = mapped(path)
                if target in projects:
                    if projects[target] != value:
                        raise MigrationError(f"destination key differs: {target}")
                else:
                    additions[target] = value
            if additions:
                expected_projects = cast(dict[str, JsonValue], expected.setdefault("projects", {}))
                expected_projects.update(additions)
                output = (
                    text
                    + "\n"
                    + "\n".join(
                        f"[projects.{json.dumps(path, ensure_ascii=False)}]\ntrust_level = "
                        + json.dumps(cast(dict[str, JsonValue], value)["trust_level"])
                        + "\n"
                        for path, value in additions.items()
                    )
                )
                if tomllib.loads(output) != expected:
                    raise MigrationError("TOML append changed unrelated settings")
                add(".codex/config.toml", codex_path, {"": output.encode()})
        except (tomllib.TOMLDecodeError, UnicodeError) as exc:
            raise MigrationError("unsupported TOML (contents suppressed)") from exc

    claude_dir = home / ".claude/projects"
    safe_path(claude_dir)
    encoded: dict[str, str] = {}
    for path in sorted(known):
        name = _claude_name(path)
        if name in encoded and encoded[name] != path:
            raise MigrationError("Claude project path encoding collision")
        encoded[name] = path
    destinations: set[str] = set()
    for path in sorted(known):
        target = _claude_name(new + path[len(old) :])
        if target in encoded or target in destinations:
            raise MigrationError("Claude source / destination path encoding collision")
        destinations.add(target)
    if claude_dir.exists():
        if not claude_dir.is_dir():
            raise MigrationError("Claude projects must be a directory")
        for item in sorted(claude_dir.iterdir()):
            if item.name not in encoded:
                if item.name.startswith(_claude_name(old)):
                    plan.notices.append(f"unmapped Claude directory (use --project-path if applicable): {item.name}")
                continue
            data = snapshot(item)
            if data is None or data[""] is not None:
                raise MigrationError("Claude project records must be directories")
            target = _claude_name(new + encoded[item.name][len(old) :])
            add(f".claude/projects/{target}", item, data)

    sessions_dir = home / ".pi/agent/sessions"
    safe_path(sessions_dir)
    if sessions_dir.exists():
        if not sessions_dir.is_dir():
            raise MigrationError("Pi sessions must be a directory")
        for item in sorted(sessions_dir.iterdir()):
            if not item.name.startswith(_pi_name(old)[:-2]):
                continue
            original = snapshot(item)
            if original is None or original[""] is not None:
                raise MigrationError("Pi session records must be directories")
            headers = {
                name: _pi_header(content)
                for name, content in original.items()
                if content is not None and name.endswith(".jsonl")
            }
            # Only top-level sessions name the directory; nested subagent sessions keep their own cwd.
            paths = {cwd for name, (_, cwd, _, _) in headers.items() if "/" not in name}
            if any(item.name != _pi_name(cwd) for cwd in paths):
                raise MigrationError("unsupported Pi session header / directory")
            if len(paths) > 1:
                raise MigrationError("multiple cwd paths in a Pi session directory")
            cwd = next(iter(paths), old if item.name == _pi_name(old) else "")
            if not cwd:
                plan.notices.append(f"unmapped Pi session directory (no top-level session): {item.name}")
                continue
            if not _within(cwd, old):
                continue
            after = dict(original)
            for name, (data, session_cwd, separator, body) in headers.items():
                if _within(session_cwd, old):
                    data["cwd"] = mapped(session_cwd)
                    after[name] = json_bytes(data).rstrip(b"\n").replace(b"\n", b" ") + separator + body
            add(f".pi/agent/sessions/{_pi_name(new + cwd[len(old) :])}", item, after)
    return plan
