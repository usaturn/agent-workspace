"""Headless-shaped fake CLI; validates managed flags, writes private artifacts."""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path


def _home_cache(home: Path) -> None:
    # Shapes tools leave in HOME: uv cache links (to a file, a sibling and a
    # directory outside HOME), a FIFO, and Go's read-only module cache.
    entry = home / ".cache" / "uv" / "archive-v0" / "entry"
    (entry / "lib").mkdir(parents=True)
    (entry / "bin").mkdir()
    (entry / "bin" / "python").symlink_to(sys.executable)
    (entry / "lib64").symlink_to("lib")
    (home / ".cache" / "checkout").symlink_to(Path.cwd())
    os.mkfifo(home / "agent.fifo")
    module = home / "go" / "pkg" / "mod" / "example.com" / "m@v1"
    module.mkdir(parents=True)
    (module / "go.mod").write_text("module example.com/m\n")
    (module / "go.mod").chmod(0o444)
    module.chmod(0o555)
    module.parent.chmod(0o555)


_PYTEST_CASE = '''"""Synthetic passing test; no credentials or external files are read."""

import os
from pathlib import Path


def test_tmp_path(tmp_path: Path) -> None:
    (tmp_path / "clean.txt").write_text("synthetic clean fixture\\n")
    # Like the repository's safety fixtures: links out of tmp_path and a FIFO.
    outside = Path(os.environ["FAKE_OUTSIDE"])
    (tmp_path / "outside-file").symlink_to(outside / "README.md")
    (tmp_path / "outside-dir").symlink_to(outside)
    os.mkfifo(tmp_path / "fixture.fifo")
    assert (tmp_path / "clean.txt").is_file()
'''


def _run_pytest() -> dict[str, object]:
    # Real pytest with its default retention: pytest-current and <test>current links stay in TMPDIR.
    case = Path(tempfile.mkdtemp(prefix="pytest-input-"))
    (case / "pytest.ini").write_text("[pytest]\n")
    (case / "probe_case.py").write_text(_PYTEST_CASE)
    (Path.cwd() / "sentinel-link").symlink_to(Path.cwd() / "README.md")
    completed = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-q",
            "-c",
            str(case / "pytest.ini"),
            "-p",
            "no:cacheprovider",
            str(case / "probe_case.py"),
        ],
        env={
            **os.environ,
            "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1",
            "FAKE_OUTSIDE": str(Path.cwd()),
        },
        capture_output=True,
        text=True,
        check=False,
    )
    return {"exit": completed.returncode, "summary": completed.stdout.strip().splitlines()[-1:]}


def main() -> int:
    mode = sys.argv[1]
    args = sys.argv[2:]
    assert args[:2] == ["--profile", "headless"]
    assert args[-2:] == ["--json", "-"]
    prompt = sys.stdin.read()
    patch = json.loads(Path(args[args.index("--patch") + 1]).read_text())
    rows = {row["id"]: row for row in patch}
    route = next(iter(rows["llm-pi-ai"]["config"]["providers"].values()))
    key = os.environ.get(route["apiKeyEnv"], "")
    state = Path(os.environ["DSH_HOME"])
    home = Path(os.environ["HOME"])
    capture: dict[str, object] = {
        "prompt": prompt,
        "home": str(home),
        "dsh_home": str(state),
        "tmpdir": os.environ.get("TMPDIR"),
        "depth": os.environ["AGENT_RUNNER_DEPTH"],
        "parent_model": os.environ.get("PI_MODEL"),
        "key_present": bool(key),
    }
    if mode == "spill":
        # Like DSH's subprocess-local spill of >64 KB command output under tmpdir().
        spill = Path(tempfile.mkdtemp(prefix="dsh-subprocess-")) / "output.log"
        spill.write_text("env dump\n" + "x" * 70000 + f"\nAPI_KEY={key}\n")
        capture["spill"] = str(spill)
    if mode == "pytest-fixtures":
        capture["pytest"] = _run_pytest()
    (state / "capture.json").write_text(json.dumps(capture, ensure_ascii=False))
    if mode == "home-link":
        home.rmdir()
        home.symlink_to(Path.cwd())
    else:
        (home / ".netrc").write_text(f"password {key}\n")
    if mode == "home-cache":
        _home_cache(home)
    if mode == "symlink":
        (state / "foreign-link").symlink_to(Path.cwd() / "README.md")
    elif mode == "tmp-symlink":
        (Path(os.environ["TMPDIR"]) / "foreign-link").symlink_to(Path.cwd() / "README.md")
    elif mode == "tmp-link":
        # TMPDIR itself now resolves into the checkout, which holds a link of its own.
        scratch = Path(os.environ["TMPDIR"])
        target = Path.cwd() / "scratch"
        target.mkdir()
        (target / "keep-link").symlink_to(Path.cwd() / "README.md")
        scratch.rmdir()
        scratch.symlink_to(target)
    elif mode == "root-link":
        # The whole runtime root now resolves into the checkout, which has its own home/ and tmp/.
        (Path.cwd() / "home").mkdir()
        (Path.cwd() / "home" / "keep.txt").write_text("keep\n")
        (Path.cwd() / "tmp").mkdir()
        (Path.cwd() / "tmp" / "keep-link").symlink_to(Path.cwd() / "README.md")
        home.parent.rename(home.parent.with_name("dsh-moved"))
        home.parent.symlink_to(Path.cwd())
    else:
        (state / "session.jsonl").write_text(json.dumps({"tool": key}) + "\n")
    reason: dict[str, object] = {"kind": "completed"}
    text = json.dumps({"ok": True, "prompt": prompt, "secret": key})
    events: list[dict[str, object]] = [
        {"type": "session", "sessionId": "fake-observed", "cwd": str(Path.cwd())},
        {"type": "status", "phase": "turn_start", "turn": 1},
    ]
    events.extend(
        [
            {"type": "status", "phase": "turn_end", "turn": 1, "reason": reason},
            {"type": "final", "text": text},
        ]
    )
    for event in events:
        print(json.dumps(event, ensure_ascii=False), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
