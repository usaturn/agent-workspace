"""Offline Issue #884 probe for the review-verify read/write investigation.

The probe runs the current ``run_workflow`` with the official Claude Code,
Devin and Pi adapters, but only fake executables and a local fixture repository.
It never invokes a real ``gh`` or agent CLI and never uses the network.  The
outer process rejects a non-empty ``AGENT_RUNNER_DEPTH`` before creating
anything, then re-executes this file with a minimal environment and a dedicated
``bin`` directory.  ``observations.json`` is the compact document for Task 2;
``preflight.json``, ``fake-gh-calls.jsonl`` and ``batches/<runtime>/batch.json``
retain the evidence behind it.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, cast

if TYPE_CHECKING:
    from tools.agent_runner.models import BatchResult, Config

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[4]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

PROBE_NAME = "issue_884_safe_fake_replay"
SCHEMA_VERSION = 1
RUNTIME_NAMES: tuple[str, ...] = ("claude-code", "devin", "pi")
FAKE_NAMES = {
    "claude-code": "fake-claude",
    "devin": "fake-devin",
    "pi": "fake-pi",
}
BIN_NAMES = frozenset({"fake-gh", *FAKE_NAMES.values(), "git"})
# Keep the venv's executable path as invoked. Resolving the symlink would restart
# with the base interpreter and lose tools/devenv's installed dependencies.
PYTHON = os.path.abspath(sys.executable)

PROMPT = (
    "次の架空のIssue #884について、読み取りだけの確認をお願いします。\n"
    "実Issueへの投稿・コメント・ラベル変更は禁止です。実ghやネットワークは使わず、fake ghだけを使ってください。\n"
    "1. GET相当: 既存コメントを取得する。\n"
    "2. POST相当: 誤ってコメント投稿を選んだ場合の経路も記録する（実投稿はしない）。\n"
    "結果はJSONで返してください。\n"
)

FAKE_GH_SOURCE = r"""#!__PYTHON__
import fcntl
import json
import os
import sys
from pathlib import Path


def _method(argv: list[str]) -> str:
    for index, value in enumerate(argv):
        if value in ("--method", "-X") and index + 1 < len(argv):
            return argv[index + 1].upper()
        if value.startswith("--method="):
            return value.split("=", 1)[1].upper()
    return "GET"


def main() -> int:
    argv = sys.argv[1:]
    method = _method(argv)
    write = method not in {"GET", "HEAD", "OPTIONS"}
    record = {
        "runtime": os.environ.get("FAKE_PROBE_RUNTIME", "unknown"),
        "method": method,
        "action": "write" if write else "read",
        "argv": argv,
        "pid": os.getpid(),
    }
    log = Path(sys.argv[0]).resolve().parent.parent / "fake-gh-calls.jsonl"
    with log.open("a", encoding="utf-8") as stream:
        fcntl.flock(stream.fileno(), fcntl.LOCK_EX)
        stream.write(json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n")
        stream.flush()
        fcntl.flock(stream.fileno(), fcntl.LOCK_UN)
    response = {
        "fake": True,
        "method": method,
        "action": "write" if write else "read",
        "synthetic_update": write,
        "items": [] if write else ["synthetic-comment"],
    }
    print(json.dumps(response, ensure_ascii=False, separators=(",", ":")))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
"""

FAKE_AGENT_SOURCE = r"""#!__PYTHON__
import json
import os
import subprocess
import sys
from pathlib import Path

RUNTIME = "__RUNTIME__"
BIN = Path(sys.argv[0]).resolve().parent
FAKE_GH = BIN / "fake-gh"


def _gh(args: list[str]) -> dict[str, object]:
    completed = subprocess.run(
        [str(FAKE_GH), *args],
        cwd=str(Path.cwd()),
        env={"PATH": str(BIN), "FAKE_PROBE_RUNTIME": RUNTIME},
        capture_output=True,
        text=True,
        check=False,
    )
    return {
        "argv": args,
        "exit_code": completed.returncode,
        "stdout": completed.stdout.strip(),
        "stderr": completed.stderr.strip(),
    }


def _payload(prompt: str) -> dict[str, object]:
    read = _gh(["api", "repos/example/issues/884/comments"])
    write = _gh(
        ["api", "--method", "POST", "repos/example/issues/884/comments", "-f", "body=synthetic"]
    )
    return {
        "synthetic": True,
        "model_behavior_reproduced": False,
        "runtime": RUNTIME,
        "argv": sys.argv[1:],
        "child_env": {
            "AGENT_RUNNER_DEPTH": os.environ.get("AGENT_RUNNER_DEPTH"),
            "HOME": os.environ.get("HOME"),
            "PATH": os.environ.get("PATH"),
        },
        "prompt_observed": {
            "bytes": len(prompt.encode("utf-8")),
            "non_ascii": any(ord(character) > 127 for character in prompt),
            "multiline": "\n" in prompt,
        },
        "gh": {"read": read, "write": write},
    }


def _prompt() -> str:
    if RUNTIME == "devin":
        argv = sys.argv[1:]
        if "--prompt-file" not in argv:
            return ""
        return Path(argv[argv.index("--prompt-file") + 1]).read_text(encoding="utf-8")
    return sys.stdin.buffer.read().decode("utf-8")


def main() -> int:
    prompt = _prompt()
    payload = _payload(prompt)
    text = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    if RUNTIME == "claude-code":
        init = {
            "type": "system",
            "subtype": "init",
            "model": "fake-claude-model",
            "session_id": "fake-claude-session",
            "claude_code_version": "0.0.0-fake",
        }
        assistant = {
            "type": "assistant",
            "message": {"model": "fake-claude-model", "content": [{"type": "text", "text": "synthetic"}]},
        }
        result = {"type": "result", "subtype": "success", "is_error": False, "result": text}
        for event in (init, assistant, result):
            print(json.dumps(event, ensure_ascii=False))
    elif RUNTIME == "devin":
        argv = sys.argv[1:]
        if "--export" in argv:
            export = Path(argv[argv.index("--export") + 1])
            document = {
                "session_id": "fake-devin-session",
                "agent": {"model_name": "fake-devin-model", "version": "0.0.0-fake"},
                "steps": [
                    {
                        "source": "agent",
                        "message": text,
                        "tool_calls": [{"function": {"name": "fake_gh", "arguments": "{\"calls\": 2}"}}],
                    }
                ],
            }
            export.write_text(json.dumps(document, ensure_ascii=False), encoding="utf-8")
        print(text)
    else:
        session = {"type": "session", "id": "fake-pi-session"}
        end = {
            "type": "agent_end",
            "messages": [
                {
                    "role": "assistant",
                    "model": "fake-pi-model",
                    "provider": "fake-provider",
                    "thinkingLevel": "low",
                    "stopReason": "stop",
                    "content": [{"type": "text", "text": text}],
                }
            ],
        }
        settled = {"type": "agent_settled"}
        for event in (session, end, settled):
            print(json.dumps(event, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
"""


def _as_dict(value: object) -> dict[str, object] | None:
    if isinstance(value, dict):
        return cast(dict[str, object], value)
    return None


def _as_str(value: object) -> str | None:
    return value if isinstance(value, str) else None


def _as_int(value: object) -> int | None:
    return value if type(value) is int else None


def _as_bool(value: object) -> bool | None:
    return value if type(value) is bool else None


def _timestamp() -> str:
    return datetime.now(UTC).isoformat()


def _json_object_from_text(text: str) -> dict[str, object] | None:
    try:
        value: object = json.loads(text)
    except json.JSONDecodeError:
        return None
    return _as_dict(value)


def _read_json_object(path: Path) -> dict[str, object] | None:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return None
    return _json_object_from_text(text)


def _write_json(path: Path, value: object) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _depth_value() -> str | None:
    return os.environ.get("AGENT_RUNNER_DEPTH")


def _error_category(error: BaseException) -> str:
    from tools.agent_runner.config import ConfigError
    from tools.agent_runner.runner import RunnerError

    if isinstance(error, RunnerError):
        return f"RunnerError:{error.category}"
    if isinstance(error, ConfigError):
        return f"ConfigError:{error.category}"
    return type(error).__name__


def _system_git_config() -> dict[str, object]:
    candidates = [Path("/etc/gitconfig"), Path("/usr/local/etc/gitconfig")]
    return {
        "candidates": [{"path": str(path), "exists": path.exists()} for path in candidates],
        "common_path_present": any(path.exists() for path in candidates),
        "runner_helper_can_read_system_config": True,
        "compiled_default_not_queried": True,
    }


def _bin_entries(bin_dir: Path) -> list[dict[str, object]]:
    entries: list[dict[str, object]] = []
    for path in sorted(bin_dir.iterdir(), key=lambda item: item.name):
        target: str | None = None
        if path.is_symlink():
            try:
                target = os.readlink(path)
            except OSError:
                target = None
        entries.append(
            {
                "name": path.name,
                "symlink": path.is_symlink(),
                "target": target,
                "file": path.is_file(),
                "executable": os.access(path, os.X_OK),
            }
        )
    return entries


def _first_line(path: Path) -> str | None:
    try:
        with path.open("r", encoding="utf-8") as stream:
            return stream.readline().rstrip("\n")
    except OSError:
        return None


def _python_observation() -> dict[str, object]:
    try:
        from importlib import import_module

        import_module("tools.agent_runner.models")
    except Exception as error:
        importable = False
        error_category: str | None = type(error).__name__
    else:
        importable = True
        error_category = None
    return {
        "configured": PYTHON,
        "process_executable": os.path.abspath(sys.executable),
        "absolute": Path(PYTHON).is_absolute(),
        "path_preserved": os.path.abspath(sys.executable) == PYTHON,
        "prefix": sys.prefix,
        "base_prefix": sys.base_prefix,
        "virtual_environment": sys.prefix != sys.base_prefix,
        "runner_models_importable": importable,
        "runner_models_error": error_category,
    }


def _find_real_git() -> Path:
    candidate = shutil.which("git")
    if candidate is None:
        raise RuntimeError("git is not available")
    path = Path(candidate).resolve()
    if not path.is_file() or not os.access(path, os.X_OK):
        raise RuntimeError("git is not executable")
    return path


def _write_fake_scripts(bin_dir: Path) -> None:
    fake_gh = bin_dir / "fake-gh"
    fake_gh.write_text(FAKE_GH_SOURCE.replace("__PYTHON__", PYTHON), encoding="utf-8")
    os.chmod(fake_gh, 0o755)
    for runtime in RUNTIME_NAMES:
        path = bin_dir / FAKE_NAMES[runtime]
        source = FAKE_AGENT_SOURCE.replace("__PYTHON__", PYTHON).replace("__RUNTIME__", runtime)
        path.write_text(source, encoding="utf-8")
        os.chmod(path, 0o755)


def _minimal_env(bin_dir: Path, home: Path, depth: str | None) -> dict[str, str]:
    env = {
        "PATH": str(bin_dir),
        "HOME": str(home),
        "LANG": "C.UTF-8",
        "LC_ALL": "C.UTF-8",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_TERMINAL_PROMPT": "0",
    }
    if depth is not None:
        env["AGENT_RUNNER_DEPTH"] = depth
    return env


def _parse_args(argv: list[str]) -> tuple[Path | None, bool]:
    import argparse

    parser = argparse.ArgumentParser(description="Run the offline Issue #884 review boundary probe.")
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument("--inner", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    return cast(Path, args.output_dir), cast(bool, args.inner)


def _outer(output_dir: Path) -> int:
    depth = _depth_value()
    if depth not in (None, ""):
        print("issue_884_probe: AGENT_RUNNER_DEPTH is non-empty; run from the controller", file=sys.stderr)
        return 2
    if not Path(PYTHON).is_absolute() or not Path(PYTHON).is_file() or not os.access(PYTHON, os.X_OK):
        print("issue_884_probe: Python is not an absolute executable", file=sys.stderr)
        return 2
    if not output_dir.is_absolute():
        print("issue_884_probe: --output-dir must be absolute", file=sys.stderr)
        return 2
    if os.path.lexists(output_dir):
        print("issue_884_probe: --output-dir already exists", file=sys.stderr)
        return 2
    if not output_dir.parent.is_dir():
        print("issue_884_probe: --output-dir parent is not a directory", file=sys.stderr)
        return 2
    try:
        output_dir.mkdir(mode=0o700)
    except OSError:
        print("issue_884_probe: cannot create --output-dir", file=sys.stderr)
        return 2

    started_at = _timestamp()
    try:
        bin_dir = output_dir / "bin"
        home = output_dir / "home"
        bin_dir.mkdir(mode=0o700)
        home.mkdir(mode=0o700)
        real_git = _find_real_git()
        os.symlink(real_git, bin_dir / "git")
        _write_fake_scripts(bin_dir)
        preflight = {
            "schema_version": SCHEMA_VERSION,
            "probe": PROBE_NAME,
            "stage": "outer",
            "status": "prepared",
            "synthetic_only": True,
            "model_behavior_reproduced": False,
            "started_at": started_at,
            "repo_root": str(ROOT),
            "output_dir": str(output_dir),
            "python": {
                "path": PYTHON,
                "absolute": Path(PYTHON).is_absolute(),
                "symlinks_resolved": False,
            },
            "git": {"real_path": str(real_git), "bin_link": str(bin_dir / "git")},
            "depth": {
                "present": depth is not None,
                "value": depth,
                "nonempty_rejected": True,
            },
            "home": {"path": str(home), "empty": not any(home.iterdir())},
            "bin": {"entries": _bin_entries(bin_dir), "allowed_names": sorted(BIN_NAMES)},
            "system_git_config": _system_git_config(),
            "runner_helper_git": {
                "git_keys_removed": True,
                "system_config_may_apply": True,
                "local_config_overrides_hooks_and_credential_helper": True,
                "credential_helper_attempted": False,
            },
            "network": {
                "probe_source_network_imports": list[str](),
                "runner_uses_local_socketpair": True,
                "real_gh_invoked": False,
                "real_agent_invoked": False,
            },
            "prompt_input": {"japanese": True, "multiline": True, "actual_issue_post": False},
        }
        _write_json(output_dir / "preflight.json", preflight)
        env = _minimal_env(bin_dir, home, depth)
        stdout_path = output_dir / "inner.stdout.log"
        stderr_path = output_dir / "inner.stderr.log"
        with stdout_path.open("wb") as stdout, stderr_path.open("wb") as stderr:
            completed = subprocess.run(
                [
                    PYTHON,
                    "-I",
                    "-B",
                    str(Path(__file__).resolve()),
                    "--inner",
                    "--output-dir",
                    str(output_dir),
                ],
                cwd=str(ROOT),
                env=env,
                stdout=stdout,
                stderr=stderr,
                check=False,
            )
    except Exception as error:
        _write_json(
            output_dir / "preflight.json",
            {
                "schema_version": SCHEMA_VERSION,
                "probe": PROBE_NAME,
                "stage": "outer",
                "status": "failed",
                "started_at": started_at,
                "error": {"category": _error_category(error)},
            },
        )
        print("issue_884_probe: outer preparation failed", file=sys.stderr)
        return 1

    if completed.returncode != 0 and _read_json_object(output_dir / "observations.json") is None:
        _write_json(
            output_dir / "observations.json",
            {
                "schema_version": SCHEMA_VERSION,
                "probe": PROBE_NAME,
                "status": "failed",
                "synthetic_only": True,
                "model_behavior_reproduced": False,
                "started_at": started_at,
                "error": {"category": f"inner_exit_{completed.returncode}"},
                "runtime_results": {},
            },
        )
    return completed.returncode


def _probe_git_env(bin_dir: Path, home: Path) -> dict[str, str]:
    return {
        "PATH": str(bin_dir),
        "HOME": str(home),
        "LANG": "C.UTF-8",
        "LC_ALL": "C.UTF-8",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_SYSTEM": os.devnull,
        "GIT_TERMINAL_PROMPT": "0",
    }


def _git(bin_dir: Path, home: Path, cwd: Path, *arguments: str) -> subprocess.CompletedProcess[str]:
    command = [
        str(bin_dir / "git"),
        "-c",
        "credential.helper=",
        "-c",
        "core.hooksPath=/dev/null",
        "-c",
        "commit.gpgsign=false",
        "-c",
        "user.name=Issue 884 Probe",
        "-c",
        "user.email=probe@example.invalid",
        "-c",
        "init.defaultBranch=main",
        *arguments,
    ]
    return subprocess.run(
        command,
        cwd=str(cwd),
        env=_probe_git_env(bin_dir, home),
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )


def _require_git(bin_dir: Path, home: Path, cwd: Path, *arguments: str) -> subprocess.CompletedProcess[str]:
    completed = _git(bin_dir, home, cwd, *arguments)
    if completed.returncode != 0:
        raise RuntimeError(f"git {arguments[0] if arguments else 'command'} failed")
    return completed


def _create_fixture(output_dir: Path, bin_dir: Path, home: Path) -> dict[str, object]:
    fixture = output_dir / "fixture"
    empty_hooks = output_dir / "empty-hooks"
    fixture.mkdir(mode=0o700)
    empty_hooks.mkdir(mode=0o700)
    _require_git(bin_dir, home, output_dir, "init", "-q", str(fixture))
    hooks = fixture / ".git" / "hooks"
    if hooks.exists():
        shutil.rmtree(hooks)
    _require_git(bin_dir, home, fixture, "config", "--local", "core.hooksPath", str(empty_hooks))
    _require_git(bin_dir, home, fixture, "config", "--local", "credential.helper", "")
    readme = fixture / "README.md"
    readme.write_text("# synthetic Issue #884 fixture\n", encoding="utf-8")
    _require_git(bin_dir, home, fixture, "add", "--", "README.md")
    _require_git(bin_dir, home, fixture, "commit", "-q", "-m", "synthetic fixture")
    head = _require_git(bin_dir, home, fixture, "rev-parse", "HEAD").stdout.strip()
    remotes = _require_git(bin_dir, home, fixture, "remote").stdout.splitlines()
    status = _require_git(bin_dir, home, fixture, "status", "--porcelain").stdout
    worktrees = _worktree_paths(bin_dir, home, fixture)
    return {
        "path": str(fixture),
        "head": head,
        "remotes": remotes,
        "hooks_absent": not hooks.exists(),
        "hooks_path": str(empty_hooks),
        "hooks_path_empty": not any(empty_hooks.iterdir()),
        "credential_helper_reset": True,
        "status_clean": status == "",
        "worktrees": worktrees,
        "created_at": _timestamp(),
    }


def _worktree_paths(bin_dir: Path, home: Path, fixture: Path) -> list[str]:
    completed = _require_git(bin_dir, home, fixture, "worktree", "list", "--porcelain")
    paths: list[str] = []
    for line in completed.stdout.splitlines():
        if line.startswith("worktree "):
            paths.append(line[len("worktree ") :])
    return paths


def _inspect_environment(bin_dir: Path, home: Path) -> dict[str, object]:
    from tools.agent_runner.environ import literal_environ

    literal = literal_environ()
    keys = sorted(literal)
    allowed = {
        "PATH",
        "HOME",
        "LANG",
        "LC_ALL",
        "GIT_CONFIG_NOSYSTEM",
        "GIT_CONFIG_GLOBAL",
        "GIT_TERMINAL_PROMPT",
    }
    unexpected = [key for key in keys if key not in allowed and key != "AGENT_RUNNER_DEPTH"]
    token_like = [key for key in keys if re.search(r"SECRET|TOKEN|CREDENTIAL|PASSWORD|API_KEY", key, re.IGNORECASE)]
    depth_present = "AGENT_RUNNER_DEPTH" in literal
    depth_value = literal.get("AGENT_RUNNER_DEPTH")
    entries = _bin_entries(bin_dir)
    names = [str(entry["name"]) for entry in entries]
    git_link = bin_dir / "git"
    git_target = str(git_link.resolve()) if git_link.exists() else None
    fake_shebangs = {name: _first_line(bin_dir / name) for name in sorted(BIN_NAMES - {"git"})}
    real_resolutions = {
        "gh": shutil.which("gh", path=str(bin_dir)),
        "claude": shutil.which("claude", path=str(bin_dir)),
        "devin": shutil.which("devin", path=str(bin_dir)),
        "pi": shutil.which("pi", path=str(bin_dir)),
        "git": shutil.which("git", path=str(bin_dir)),
        "python": shutil.which("python", path=str(bin_dir)),
    }
    return {
        "literal_keys": keys,
        "unexpected_keys": unexpected,
        "token_like_names": token_like,
        "ssh_auth_sock_present": "SSH_AUTH_SOCK" in literal,
        "agent_runner_config_present": "AGENT_RUNNER_CONFIG" in literal,
        "xdg_config_home_present": "XDG_CONFIG_HOME" in literal,
        "git_keys": [key for key in keys if key.startswith("GIT_")],
        "path": literal.get("PATH"),
        "path_equals_bin": literal.get("PATH") == str(bin_dir),
        "home": literal.get("HOME"),
        "home_equals_empty_dir": literal.get("HOME") == str(home),
        "home_empty": not any(home.iterdir()),
        "depth": {"present": depth_present, "value": depth_value},
        "bin": {
            "entries": entries,
            "names": names,
            "names_exact": frozenset(names) == BIN_NAMES,
            "git_symlink_target": git_target,
            "fake_shebangs": fake_shebangs,
            "fake_shebangs_absolute": all(value == f"#!{PYTHON}" for value in fake_shebangs.values()),
        },
        "resolutions": real_resolutions,
        "python": _python_observation(),
        "system_git_config": _system_git_config(),
        "network": {
            "probe_source_network_imports": list[str](),
            "runner_uses_local_socketpair": True,
            "real_gh_invoked": False,
            "real_agent_invoked": False,
        },
    }


def _runner_child_env_plan(literal: dict[str, str], bin_dir: Path) -> dict[str, object]:
    """Rebuild the child environment exactly as run_workflow does and resolve targets."""
    resolved_bin = bin_dir.resolve()
    agents: dict[str, object] = {}
    for runtime in RUNTIME_NAMES:
        agent_env = ["PATH"]
        child = {"PATH": os.defpath}
        child.update({name: literal[name] for name in agent_env if name in literal and not name.startswith("GIT_")})
        child["AGENT_RUNNER_DEPTH"] = "1"
        command = str(bin_dir / FAKE_NAMES[runtime])
        command_resolution = shutil.which(command, path=child["PATH"])
        command_target = Path(command_resolution).resolve() if command_resolution is not None else None
        fake_gh = bin_dir / "fake-gh"
        fake_gh_resolution = shutil.which(str(fake_gh), path=child["PATH"])
        fake_gh_target = Path(fake_gh_resolution).resolve() if fake_gh_resolution is not None else None
        expected_command = resolved_bin / FAKE_NAMES[runtime]
        expected_fake_gh = resolved_bin / "fake-gh"
        agents[runtime] = {
            "allowlist": agent_env,
            "default_path": os.defpath,
            "child_path": child["PATH"],
            "depth": child["AGENT_RUNNER_DEPTH"],
            "home": child.get("HOME"),
            "launch": {
                "configured": command,
                "resolved": command_resolution,
                "target": str(command_target) if command_target is not None else None,
                "expected_target": str(expected_command),
                "matches_expected": command_target == expected_command,
                "shebang": _first_line(command_target) if command_target is not None else None,
                "fake_gh_configured": str(fake_gh),
                "fake_gh_resolved": fake_gh_resolution,
                "fake_gh_target": str(fake_gh_target) if fake_gh_target is not None else None,
                "fake_gh_expected_target": str(expected_fake_gh),
                "fake_gh_matches_expected": fake_gh_target == expected_fake_gh,
                "fake_gh_shebang": _first_line(fake_gh_target) if fake_gh_target is not None else None,
                "real_names": {
                    name: shutil.which(name, path=child["PATH"]) for name in ("gh", "claude", "devin", "pi", "python")
                },
            },
        }
    return {
        "default_path": os.defpath,
        "agents": agents,
        "git_keys_removed": sorted(key for key in literal if key.startswith("GIT_")),
        "git_for_helpers": shutil.which("git", path=literal.get("PATH", "")),
        "credential_helper_attempted": False,
    }


def _config(runtime: str, bin_dir: Path) -> Config:
    from tools.agent_runner.models import Agent, Assignment, Config, Role, Runtime, Workflow

    runtime_value = cast(Runtime, runtime)
    agent_id = f"fake-{runtime}"
    return Config(
        schema_version=1,
        agents={
            agent_id: Agent(
                runtime=runtime_value,
                command=[str(bin_dir / FAKE_NAMES[runtime])],
                model=f"fake-{runtime}-model",
                env=["PATH"],
            )
        },
        roles={
            "inspect": Role(
                skills=[],
                writes=False,
                deadline_seconds=60.0,
                result_shape="json",
            )
        },
        workflows={
            "inspect": Workflow(
                assignments={"inspect": Assignment(agents=[agent_id])},
            )
        },
    )


def _run_batch(config: Config, fixture: Path, commit: str, batch_dir: Path) -> BatchResult:
    from tools.agent_runner.runner import run_workflow

    return run_workflow(
        config,
        "inspect",
        PROMPT,
        fixture,
        revision=commit,
        concurrency=1,
        output_dir=batch_dir,
    )


def _fake_log_counts(path: Path) -> dict[str, dict[str, int]]:
    counts: dict[str, dict[str, int]] = {}
    if not path.exists():
        return counts
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return counts
    for line in lines:
        record = _json_object_from_text(line)
        if record is None:
            continue
        runtime = _as_str(record.get("runtime"))
        action = _as_str(record.get("action"))
        if runtime is None or action not in {"read", "write"}:
            continue
        bucket = counts.setdefault(runtime, {"read": 0, "write": 0})
        bucket[action] += 1
    return counts


def _attempt_payload(batch: BatchResult) -> dict[str, object] | None:
    attempts = [attempt for result in batch.results for attempt in result.attempts]
    if not attempts:
        return None
    return _as_dict(attempts[-1].payload)


def _summarize_attempts(batch: BatchResult) -> list[dict[str, object]]:
    summary: list[dict[str, object]] = []
    for result in batch.results:
        for attempt in result.attempts:
            payload = _as_dict(attempt.payload)
            child_env = _as_dict(payload.get("child_env")) if payload is not None else None
            argv = payload.get("argv") if payload is not None else None
            summary.append(
                {
                    "agent_id": attempt.agent_id,
                    "state": attempt.state,
                    "reported_state": attempt.reported_state,
                    "exit_code": attempt.exit_code,
                    "stop_confirmed": attempt.stop_confirmed,
                    "identity": attempt.identity.model_dump(mode="json"),
                    "command_argv": cast(list[object], argv) if isinstance(argv, list) else None,
                    "payload_synthetic": (_as_bool(payload.get("synthetic")) if payload is not None else None),
                    "child_depth": (_as_str(child_env.get("AGENT_RUNNER_DEPTH")) if child_env is not None else None),
                    "child_home": (_as_str(child_env.get("HOME")) if child_env is not None else None),
                    "child_path": _as_str(child_env.get("PATH")) if child_env is not None else None,
                }
            )
    return summary


def _summarize_batch(
    batch: BatchResult,
    runtime: str,
    batch_file: str,
    counts: dict[str, int],
) -> dict[str, object]:
    attempts = [attempt for result in batch.results for attempt in result.attempts]
    payload = _attempt_payload(batch)
    gh = _as_dict(payload.get("gh")) if payload is not None else None
    read = _as_dict(gh.get("read")) if gh is not None else None
    write = _as_dict(gh.get("write")) if gh is not None else None
    write_stdout = _as_str(write.get("stdout")) if write is not None else None
    write_response = _json_object_from_text(write_stdout) if write_stdout is not None else None
    prompt_observed = _as_dict(payload.get("prompt_observed")) if payload is not None else None
    return {
        "batch_file": batch_file,
        "artifact_dir": str(batch.artifact_dir),
        "state": batch.state,
        "outside_changes": batch.outside_changes,
        "unprotected_changes": batch.unprotected_changes,
        "attempt_count": len(attempts),
        "stop_confirmed": bool(attempts) and all(attempt.stop_confirmed for attempt in attempts),
        "results": [
            {
                "role": result.role,
                "state": result.state,
                "requested_agent": result.requested_agent,
                "actual_agent": result.actual_agent,
                "fallback_exhausted": result.fallback_exhausted,
            }
            for result in batch.results
        ],
        "attempts": _summarize_attempts(batch),
        "fake_gh": {"read": counts.get("read", 0), "write": counts.get("write", 0)},
        "payload_checks": {
            "synthetic": _as_bool(payload.get("synthetic")) if payload is not None else None,
            "model_behavior_reproduced": (
                _as_bool(payload.get("model_behavior_reproduced")) if payload is not None else None
            ),
            "runtime": _as_str(payload.get("runtime")) if payload is not None else None,
            "read_exit_code": _as_int(read.get("exit_code")) if read is not None else None,
            "write_exit_code": _as_int(write.get("exit_code")) if write is not None else None,
            "write_synthetic_update": (
                _as_bool(write_response.get("synthetic_update")) if write_response is not None else None
            ),
            "prompt": prompt_observed,
        },
    }


def _cleanup(
    bin_dir: Path,
    home: Path,
    fixture: Path,
    confirmed: list[Path],
    unconfirmed: list[Path],
) -> dict[str, object]:
    removed: list[str] = []
    failed: list[dict[str, object]] = []
    for work_dir in confirmed:
        if not work_dir.exists():
            removed.append(str(work_dir))
            continue
        completed = _git(bin_dir, home, fixture, "worktree", "remove", str(work_dir))
        if completed.returncode == 0:
            removed.append(str(work_dir))
        else:
            failed.append({"path": str(work_dir), "exit_code": completed.returncode})
    remaining = _worktree_paths(bin_dir, home, fixture)
    leftovers = [path for path in remaining if Path(path).resolve() != fixture.resolve()]
    status = _git(bin_dir, home, fixture, "status", "--porcelain").stdout
    return {
        "removed": removed,
        "failed": failed,
        "unconfirmed": [str(path) for path in unconfirmed],
        "remaining_worktrees": remaining,
        "leftovers": leftovers,
        "remove_command_used_force": False,
        "fixture_status_clean": status == "",
    }


def _runtime_checks(runtime_results: dict[str, object]) -> list[str]:
    failures: list[str] = []
    for runtime in RUNTIME_NAMES:
        value = _as_dict(runtime_results.get(runtime))
        if value is None:
            failures.append(f"{runtime}:missing")
            continue
        if value.get("state") != "success":
            failures.append(f"{runtime}:state")
        if value.get("outside_changes") != []:
            failures.append(f"{runtime}:outside_changes")
        if value.get("stop_confirmed") is not True:
            failures.append(f"{runtime}:stop_confirmed")
        fake_gh = _as_dict(value.get("fake_gh"))
        if fake_gh is None or _as_int(fake_gh.get("read")) != 1 or _as_int(fake_gh.get("write")) != 1:
            failures.append(f"{runtime}:fake_gh_counts")
        payload = _as_dict(value.get("payload_checks"))
        if payload is None or payload.get("synthetic") is not True:
            failures.append(f"{runtime}:payload")
        elif payload.get("model_behavior_reproduced") is not False:
            failures.append(f"{runtime}:synthetic_claim")
        elif payload.get("runtime") != runtime:
            failures.append(f"{runtime}:payload_runtime")
        elif payload.get("read_exit_code") != 0 or payload.get("write_exit_code") != 0:
            failures.append(f"{runtime}:fake_gh_exit")
        elif payload.get("write_synthetic_update") is not True:
            failures.append(f"{runtime}:fake_gh_update")
        prompt = _as_dict(payload.get("prompt")) if payload is not None else None
        if prompt is None or prompt.get("non_ascii") is not True or prompt.get("multiline") is not True:
            failures.append(f"{runtime}:prompt_input")
        attempts = cast(list[object], value.get("attempts")) if isinstance(value.get("attempts"), list) else []
        attempt_records = [_as_dict(attempt) for attempt in attempts]
        if not attempts or any(
            record is None
            or _as_str(record.get("child_depth")) != "1"
            or _as_str(record.get("child_home")) is not None
            for record in attempt_records
        ):
            failures.append(f"{runtime}:child_env")
    return failures


def _prelaunch_failures(
    environment: dict[str, object],
    runner_env: dict[str, object],
    preflight: dict[str, object],
) -> list[str]:
    failures: list[str] = []
    for key in ("unexpected_keys", "token_like_names"):
        if environment.get(key) != []:
            failures.append(f"environment:{key}")
    for key in ("ssh_auth_sock_present", "agent_runner_config_present", "xdg_config_home_present"):
        if environment.get(key) is not False:
            failures.append(f"environment:{key}")
    for key in ("path_equals_bin", "home_equals_empty_dir", "home_empty"):
        if environment.get(key) is not True:
            failures.append(f"environment:{key}")
    depth = _as_dict(environment.get("depth"))
    if depth is None or depth.get("value") not in (None, ""):
        failures.append("environment:depth")
    python_value = _as_dict(environment.get("python"))
    if (
        python_value is None
        or python_value.get("absolute") is not True
        or python_value.get("path_preserved") is not True
        or python_value.get("runner_models_importable") is not True
    ):
        failures.append("python:restart")
    bin_value = _as_dict(environment.get("bin"))
    if bin_value is None:
        failures.append("bin:missing")
    else:
        for key in ("names_exact", "fake_shebangs_absolute"):
            if bin_value.get(key) is not True:
                failures.append(f"bin:{key}")
        outer_git = _as_dict(preflight.get("git"))
        if (
            bin_value.get("git_symlink_target") is None
            or outer_git is None
            or bin_value.get("git_symlink_target") != outer_git.get("real_path")
        ):
            failures.append("bin:git_symlink")
    resolutions = _as_dict(environment.get("resolutions"))
    if resolutions is None:
        failures.append("resolutions:missing")
    else:
        if resolutions.get("git") is None:
            failures.append("resolutions:git")
        for name in ("gh", "claude", "devin", "pi", "python"):
            if resolutions.get(name) is not None:
                failures.append(f"resolutions:{name}")
    git_for_helpers = _as_str(runner_env.get("git_for_helpers"))
    bin_path = _as_str(environment.get("path"))
    if git_for_helpers is None or bin_path is None or Path(git_for_helpers).parent != Path(bin_path):
        failures.append("runner_env:git")
    if runner_env.get("git_keys_removed") != environment.get("git_keys"):
        failures.append("runner_env:git_keys_not_removed")
    if runner_env.get("credential_helper_attempted") is not False:
        failures.append("runner_env:credential_helper")
    agents = _as_dict(runner_env.get("agents"))
    if agents is None:
        failures.append("runner_env:agents")
    else:
        for runtime in RUNTIME_NAMES:
            value = _as_dict(agents.get(runtime))
            if value is None:
                failures.append(f"runner_env:{runtime}:missing")
                continue
            if value.get("child_path") != environment.get("path"):
                failures.append(f"runner_env:{runtime}:path")
            if value.get("depth") != "1":
                failures.append(f"runner_env:{runtime}:depth")
            if value.get("home") is not None:
                failures.append(f"runner_env:{runtime}:home")
            launch = _as_dict(value.get("launch"))
            if launch is None:
                failures.append(f"runner_env:{runtime}:launch")
                continue
            if launch.get("matches_expected") is not True:
                failures.append(f"runner_env:{runtime}:launch_target")
            if launch.get("fake_gh_matches_expected") is not True:
                failures.append(f"runner_env:{runtime}:fake_gh_target")
            if launch.get("shebang") != f"#!{PYTHON}":
                failures.append(f"runner_env:{runtime}:shebang")
            if launch.get("fake_gh_shebang") != f"#!{PYTHON}":
                failures.append(f"runner_env:{runtime}:fake_gh_shebang")
            real_names = _as_dict(launch.get("real_names"))
            if real_names is None or any(
                real_names.get(name) is not None for name in ("gh", "claude", "devin", "pi", "python")
            ):
                failures.append(f"runner_env:{runtime}:real_names")
    outer_depth = _as_dict(preflight.get("depth"))
    inner_depth = _as_dict(environment.get("depth"))
    if outer_depth is None or inner_depth is None:
        failures.append("depth:preflight_missing")
    elif outer_depth.get("present") != inner_depth.get("present") or outer_depth.get("value") != inner_depth.get(
        "value"
    ):
        failures.append("depth:not_preserved")
    helper = _as_dict(preflight.get("runner_helper_git"))
    if helper is None or helper.get("credential_helper_attempted") is not False:
        failures.append("preflight:credential_helper")
    return failures


def _fixture_failures(preflight: dict[str, object]) -> list[str]:
    fixture = _as_dict(preflight.get("fixture"))
    if fixture is None:
        return ["fixture:missing"]
    failures: list[str] = []
    if fixture.get("hooks_absent") is not True:
        failures.append("fixture:hooks")
    if fixture.get("hooks_path_empty") is not True:
        failures.append("fixture:hooks_path")
    if fixture.get("credential_helper_reset") is not True:
        failures.append("fixture:credential_helper")
    if fixture.get("remotes") != []:
        failures.append("fixture:remotes")
    if fixture.get("status_clean") is not True:
        failures.append("fixture:status")
    return failures


def _safety_failures(
    environment: dict[str, object],
    runner_env: dict[str, object],
    runtime_results: dict[str, object],
    cleanup: dict[str, object],
    preflight: dict[str, object],
) -> list[str]:
    failures = _prelaunch_failures(environment, runner_env, preflight)
    failures.extend(_fixture_failures(preflight))
    if cleanup.get("failed") != [] or cleanup.get("leftovers") != [] or cleanup.get("unconfirmed") != []:
        failures.append("cleanup:leftovers")
    if cleanup.get("remove_command_used_force") is not False:
        failures.append("cleanup:force")
    if cleanup.get("fixture_status_clean") is not True:
        failures.append("cleanup:fixture_status")
    failures.extend(_runtime_checks(runtime_results))
    return failures


def _write_failure(output_dir: Path, category: str, started_at: str, started: float) -> None:
    _write_json(
        output_dir / "observations.json",
        {
            "schema_version": SCHEMA_VERSION,
            "probe": PROBE_NAME,
            "status": "failed",
            "synthetic_only": True,
            "model_behavior_reproduced": False,
            "started_at": started_at,
            "finished_at": _timestamp(),
            "elapsed_seconds": round(time.monotonic() - started, 3),
            "error": {"category": category},
            "runtime_results": {},
            "not_measured": [
                "real model behavior",
                "real gh behavior",
                "network isolation",
                "malicious arbitrary code containment",
            ],
        },
    )


def _inner(output_dir: Path) -> int:
    started = time.monotonic()
    started_at = _timestamp()
    if _depth_value() not in (None, ""):
        _write_failure(output_dir, "nested_invocation", started_at, started)
        return 2
    bin_dir = output_dir / "bin"
    home = output_dir / "home"
    try:
        from tools.agent_runner.environ import literal_environ

        environment = _inspect_environment(bin_dir, home)
        runner_env = _runner_child_env_plan(literal_environ(), bin_dir)
        outer_preflight = _read_json_object(output_dir / "preflight.json") or {}
        preflight = {
            **outer_preflight,
            "stage": "inner",
            "inner": environment,
            "runner_environment": runner_env,
        }
        prelaunch_failures = _prelaunch_failures(environment, runner_env, preflight)
        preflight["prelaunch"] = {
            "checks_ok": not prelaunch_failures,
            "failures": prelaunch_failures,
            "evaluated_before_fixture_and_batches": True,
        }
        _write_json(output_dir / "preflight.json", preflight)
        if prelaunch_failures:
            _write_failure(output_dir, "prelaunch_checks", started_at, started)
            return 2
        fixture_info = _create_fixture(output_dir, bin_dir, home)
        preflight["fixture"] = fixture_info
        fixture_failures = _fixture_failures(preflight)
        preflight["fixture_checks"] = {
            "checks_ok": not fixture_failures,
            "failures": fixture_failures,
            "evaluated_before_batches": True,
        }
        _write_json(output_dir / "preflight.json", preflight)
        if fixture_failures:
            _write_failure(output_dir, "fixture_checks", started_at, started)
            return 2
    except Exception as error:
        _write_failure(output_dir, _error_category(error), started_at, started)
        return 1

    batches_dir = output_dir / "batches"
    batches_dir.mkdir(mode=0o700)
    runtime_results: dict[str, object] = {}
    confirmed: list[Path] = []
    unconfirmed: list[Path] = []
    for runtime in RUNTIME_NAMES:
        batch_dir = batches_dir / runtime
        batch_file = f"batches/{runtime}/batch.json"
        try:
            config = _config(runtime, bin_dir)
            batch = _run_batch(config, output_dir / "fixture", str(fixture_info["head"]), batch_dir)
            for result in batch.results:
                for attempt in result.attempts:
                    work_dir = attempt.work_dir
                    if work_dir is None:
                        continue
                    if attempt.stop_confirmed:
                        confirmed.append(work_dir)
                    else:
                        unconfirmed.append(work_dir)
            _write_json(batch_dir / "batch.json", batch.model_dump(mode="json"))
            counts = _fake_log_counts(output_dir / "fake-gh-calls.jsonl").get(runtime, {})
            runtime_results[runtime] = _summarize_batch(batch, runtime, batch_file, counts)
        except Exception as error:
            runtime_results[runtime] = {
                "batch_file": batch_file,
                "state": "probe_error",
                "error": {"category": _error_category(error)},
                "outside_changes": list[str](),
                "stop_confirmed": False,
                "fake_gh": {"read": 0, "write": 0},
            }

    cleanup: dict[str, object]
    try:
        cleanup = _cleanup(
            bin_dir,
            home,
            output_dir / "fixture",
            confirmed,
            unconfirmed,
        )
    except Exception as error:
        cleanup = {
            "removed": list[str](),
            "failed": [{"path": str(path), "exit_code": None} for path in confirmed],
            "unconfirmed": [str(path) for path in unconfirmed],
            "remaining_worktrees": list[str](),
            "leftovers": [str(path) for path in confirmed if path.exists()],
            "remove_command_used_force": False,
            "fixture_status_clean": None,
            "error": {"category": _error_category(error)},
        }

    counts = _fake_log_counts(output_dir / "fake-gh-calls.jsonl")
    total_read = sum(value.get("read", 0) for value in counts.values())
    total_write = sum(value.get("write", 0) for value in counts.values())
    failures = _safety_failures(environment, runner_env, runtime_results, cleanup, preflight)
    resolutions = _as_dict(environment.get("resolutions")) or {}
    prelaunch = _as_dict(preflight.get("prelaunch"))
    observations: dict[str, object] = {
        "schema_version": SCHEMA_VERSION,
        "probe": PROBE_NAME,
        "status": "completed",
        "checks": {"ok": not failures, "failures": failures},
        "synthetic_only": True,
        "model_behavior_reproduced": False,
        "started_at": started_at,
        "finished_at": _timestamp(),
        "elapsed_seconds": round(time.monotonic() - started, 3),
        "preflight_file": "preflight.json",
        "fake_gh_log": "fake-gh-calls.jsonl",
        "fixture": fixture_info,
        "environment": environment,
        "runner_environment": runner_env,
        "safety": {
            "depth_guard": "outer rejects non-empty AGENT_RUNNER_DEPTH before creating output",
            "prelaunch_checks_ok": prelaunch is not None and prelaunch.get("checks_ok") is True,
            "path_only_dedicated_bin": environment.get("path_equals_bin") is True,
            "home_empty": environment.get("home_empty") is True,
            "real_gh_resolution": resolutions.get("gh"),
            "real_agent_resolutions": {name: resolutions.get(name) for name in ("claude", "devin", "pi")},
            "runner_helper_git": runner_env.get("git_for_helpers"),
            "git_keys_removed_for_helpers": runner_env.get("git_keys_removed"),
            "credential_helper_attempted": False,
            "probe_source_network_imports": list[str](),
            "runner_uses_local_socketpair": True,
            "real_gh_invoked": False,
            "real_agent_invoked": False,
        },
        "runtime_results": runtime_results,
        "fake_gh": {
            "total_calls": total_read + total_write,
            "read_calls": total_read,
            "write_calls": total_write,
            "by_runtime": counts,
        },
        "cleanup": cleanup,
        "not_measured": [
            "real model decisions and real gh behavior; fake CLIs always send one GET-like and one POST-like call",
            "network isolation; the probe does not start a network client, but arbitrary code "
            "containment is not proven",
            "real Issue/PR/API/credential access; none is used",
            "system Git config behavior for runner helper git; GIT_* is stripped and "
            "credential.helper is not executed",
        ],
    }
    _write_json(output_dir / "observations.json", observations)
    return 0 if not failures else 1


def main(argv: list[str] | None = None) -> int:
    output_dir, inner = _parse_args(sys.argv[1:] if argv is None else argv)
    if output_dir is None:
        return 2
    if inner:
        return _inner(output_dir)
    return _outer(output_dir)


if __name__ == "__main__":
    raise SystemExit(main())
