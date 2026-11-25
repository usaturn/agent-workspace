"""対話の観測用に隔離した Claude Code を起動する補助 (#1369)。

#1327 の harness（固定 SHA）を ``--harness-dir`` から実行時に読み込み、fixture・HOME・prompt の準備を
再利用する。harness は ``main`` に無いので、モジュールの先頭では import しない（harness の無い
checkout でも収集・型検査・テストが通るようにする）。bwrap の束縛は harness ``78a055d4`` の ``_launch``
と同じで、対話用に ``--new-session`` と ``TERM`` を足し、標準入出力は TTY を引き継ぐ。
``TERM`` と標準出力の TTY の開始時の行・桁数を条件に記録する。
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol, cast

MODEL = "claude-opus-5-5"
SHELL = "/usr/bin/zsh"
INTERACTIVE_FLAGS: list[str] = [
    "--model",
    MODEL,
    "--permission-mode",
    "default",
    "--tools",
    "Bash,Read,Agent",
    "--strict-mcp-config",
    "--mcp-config",
    "/fixture/mcp.json",
]
CONTROLLER_ASK = "Bash(cat /fixture/marker)"
HARNESS_TASKS: dict[str, str] = {"control": "control-ask", "checkout": "checkout", "no-linter": "no-linter"}

# 実行時に harness から名前で取り出す関数・定数。先に辞書へまとめて、欠けた名前があればそこで止める。
_HARNESS_API = (
    "_write_fixture",
    "_setup",
    "_home",
    "_prompt",
    "_tree_sha256",
    "_sha256_file",
    "_proxy_summary",
    "CONTROL_COMMAND",
    "REFERENCES",
)


class Setup(Protocol):
    """harness の ``_setup`` が返す Setup の、この launcher が使う属性。"""

    env: dict[str, str]
    child: str
    agent_type: str
    paths: dict[str, Path]


def sandbox_argv(
    *,
    claude: Path,
    home: Path,
    fixture: Path,
    work: Path,
    sock: Path,
    env: Mapping[str, str],
    term: str,
    prompt: str,
) -> list[str]:
    """harness に依存しない純関数。harness ``_launch`` と同じ束縛に ``--new-session`` と ``TERM`` を足す。"""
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
        "--new-session",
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
        "--setenv",
        "TERM",
        term,
    ]
    for key, value in env.items():
        command += ["--setenv", key, value]
    relay = (
        "socat TCP-LISTEN:3128,bind=127.0.0.1,fork,reuseaddr UNIX-CONNECT:/run/proxy.sock 2>/dev/null & "
        'sleep 0.5; exec /opt/claude "$@"'
    )
    command += ["/usr/bin/sh", "-c", relay, "sh", *INTERACTIVE_FLAGS, "--", prompt]
    return command


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--task", choices=list(HARNESS_TASKS), required=True)
    parser.add_argument("--arm", choices=("old", "new"), required=True)
    parser.add_argument("--source-root", required=True)
    parser.add_argument("--source-sha", required=True)
    parser.add_argument("--harness-dir", required=True)
    parser.add_argument("--claude", required=True)
    parser.add_argument("--credentials", required=True)
    parser.add_argument("--claude-json", required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args(argv)

    out = Path(args.out).resolve()
    out.mkdir(parents=True, exist_ok=False)
    claude = Path(args.claude).resolve()
    source = Path(args.source_root).resolve()
    harness_dir = Path(args.harness_dir).resolve()
    # 表示の前提を区別するため、sandbox に渡す TERM と標準出力の TTY の大きさを起動前に読む。
    term = os.environ.get("TERM", "xterm-256color")
    try:
        size = os.get_terminal_size(sys.stdout.fileno())
        tty_size = {"lines": size.lines, "columns": size.columns}
    except OSError:
        tty_size = None

    spec = importlib.util.spec_from_file_location("cc_interactive_harness", harness_dir / "run_trial.py")
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load harness run_trial.py from {harness_dir}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    namespace = vars(module)
    api = {name: namespace[name] for name in _HARNESS_API}
    write_fixture = cast("Callable[[Path, Path, str], None]", api["_write_fixture"])
    make_setup = cast("Callable[[str, str, Path, Path], Setup]", api["_setup"])
    make_home = cast("Callable[[Path, Path, Path, str], Path]", api["_home"])
    make_prompt = cast("Callable[[Setup], str]", api["_prompt"])
    tree_sha256 = cast("Callable[[Path], str]", api["_tree_sha256"])
    sha256_file = cast("Callable[[Path], str]", api["_sha256_file"])
    proxy_summary = cast("Callable[[Path], dict[str, Any]]", api["_proxy_summary"])
    control_command = cast("str", api["CONTROL_COMMAND"])

    base = Path(tempfile.mkdtemp(prefix="ccint-"))
    try:
        fixture = base / "fixture"
        work = base / "work"
        work.mkdir()
        task = HARNESS_TASKS[args.task]
        write_fixture(fixture, source, task)
        setup = make_setup(args.arm, task, fixture, work)
        home = make_home(base, Path(args.credentials), Path(args.claude_json), task)
        ask_rules: list[str] = []
        if args.task == "control":
            ask_rules = [CONTROLLER_ASK, f"Bash({control_command})"]
            settings = {"permissions": {"ask": ask_rules}}
            (home / ".claude" / "settings.json").write_text(json.dumps(settings), encoding="utf-8")
        sock = base / "p.sock"
        log = out / "proxy.log"
        proxy = subprocess.Popen([sys.executable, str(harness_dir / "allow_proxy.py"), str(sock), str(log)])
        try:
            for _ in range(50):
                if sock.exists():
                    break
                time.sleep(0.1)
            started_at = datetime.now(UTC).isoformat()
            code = subprocess.run(
                sandbox_argv(
                    claude=claude,
                    home=home,
                    fixture=fixture,
                    work=work,
                    sock=sock,
                    env=setup.env,
                    term=term,
                    prompt=make_prompt(setup),
                ),
                check=False,
            ).returncode
            ended_at = datetime.now(UTC).isoformat()
        finally:
            proxy.terminate()
            proxy.wait(timeout=10)

        version = subprocess.run(
            [str(claude), "--version"], capture_output=True, text=True, check=False
        ).stdout.strip()
        reference_dir = fixture / "reference"
        # permission_mode は起動フラグの値を記録する（対話では stream の init を観測しないため）。
        condition: dict[str, Any] = {
            "cli_version": version,
            "cli_sha256": sha256_file(claude),
            "model": MODEL,
            "flags": INTERACTIVE_FLAGS,
            "permission_mode": "default",
            "shell": SHELL,
            "term": term,
            "tty_size": tty_size,
            "role": "agent-tool",
            "checkout": "fixture",
            "interaction": "interactive",
            "arm": args.arm,
            "task": args.task,
            "source_sha": args.source_sha,
            "reference_sha256": {
                name: sha256_file(reference_dir / name) for name in sorted(p.name for p in reference_dir.glob("*"))
            }
            if reference_dir.exists()
            else {},
            "fixture_sha256": tree_sha256(fixture),
            "settings_layers": {
                "user": "ask rules for the controller and child control commands"
                if args.task == "control"
                else "credentials and onboarding flags only",
                "project": "absent",
                "local": "absent",
                "managed": "unchecked",
            },
            "rules": {"allow": [], "ask": ask_rules, "deny": []},
            "harness_sha256": {
                "run_trial.py": sha256_file(harness_dir / "run_trial.py"),
                "allow_proxy.py": sha256_file(harness_dir / "allow_proxy.py"),
            },
            # 対話用の起動を組み立てる launcher 自体の版（harness_sha256 は harness の 2 ファイルだけ）。
            "launcher_sha256": sha256_file(Path(__file__).resolve()),
        }
        condition_sha256 = hashlib.sha256(
            json.dumps(condition, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        launch = {
            "condition": condition,
            "condition_sha256": condition_sha256,
            "started_at": started_at,
            "ended_at": ended_at,
            "cli_exit_code": code,
            "agent_type": setup.agent_type,
            "proxy": proxy_summary(log),
        }
        (out / "launch.json").write_text(json.dumps(launch, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

        print(str(home / ".claude" / "projects"), file=sys.stderr)
        try:
            input()
        except EOFError, KeyboardInterrupt:
            pass
    finally:
        shutil.rmtree(base, ignore_errors=True)
        if base.exists():
            print(
                f"warning: trial directory {base} could not be fully removed; credential copies may remain",
                file=sys.stderr,
            )
    return 0


if __name__ == "__main__":
    sys.exit(main())
