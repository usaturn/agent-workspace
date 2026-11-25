"""隔離した対話起動の sandbox が外れないことを claude の代わりの探針の実行で、条件 fingerprint が
端末の条件を区別することを偽 harness での起動で確かめる。

実 Claude・proxy の接続先・TUI は使わない。bwrap が使えない環境では失敗する（skip にしない）。
"""

from __future__ import annotations

import errno
import fcntl
import importlib.util
import json
import os
import pty
import select
import struct
import subprocess
import sys
import termios
from pathlib import Path

import pytest

# 探針が work に書く 5 項目。__HOST_ONLY__ と __REPORT__ は実行時に絶対パスへ置き換える。
_PROBE = r"""#!/bin/sh
if [ "${GH_TOKEN+set}" = "set" ]; then gh=present; else gh=absent; fi
if touch /fixture/.probe-write 2>/dev/null; then fx=writable; else fx=readonly; fi
if [ -e "__HOST_ONLY__" ]; then host=visible; else host=hidden; fi
ifaces=$(sed -n '3,$p' /proc/net/dev | cut -d: -f1 | tr -d ' ' | sort -u | tr '\n' ',')
if [ "$ifaces" = "lo," ]; then net=lo; else net=other; fi
sess_id=$(awk '{print $6}' /proc/self/stat)
if [ "$sess_id" = "0" ]; then sess=parent; else sess=new; fi
{
printf 'gh_token=%s\n' "$gh"
printf 'fixture=%s\n' "$fx"
printf 'host=%s\n' "$host"
printf 'interfaces=%s\n' "$net"
printf 'session=%s\n' "$sess"
} > "__REPORT__"
"""


def test_sandbox_keeps_isolation(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # launch.py は収集時に import せず、本体の中で読み込む（harness の無い checkout でも収集できるように）。
    spec = importlib.util.spec_from_file_location("cc_interactive_launch", Path(__file__).with_name("launch.py"))
    assert spec is not None and spec.loader is not None
    launch = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = launch
    spec.loader.exec_module(launch)

    monkeypatch.setenv("GH_TOKEN", "leak-check")
    fixture = tmp_path / "fixture"
    work = tmp_path / "work"
    home = tmp_path / "home"
    host_only = tmp_path / "host-only"
    for directory in (fixture, work, home, host_only):
        directory.mkdir()
    (host_only / "secret.txt").write_text("host secret\n", encoding="utf-8")
    sock = tmp_path / "proxy.sock"
    sock.touch()
    report_path = work / "report.txt"
    probe = work / "probe.sh"
    probe.write_text(
        _PROBE.replace("__HOST_ONLY__", str(host_only)).replace("__REPORT__", str(report_path)),
        encoding="utf-8",
    )
    probe.chmod(0o755)

    subprocess.run(
        launch.sandbox_argv(
            claude=probe,
            home=home,
            fixture=fixture,
            work=work,
            sock=sock,
            env={},
            term="dumb",
            prompt="probe",
        ),
        stdin=subprocess.DEVNULL,
        timeout=60,
        check=True,
    )

    report = dict(line.split("=", 1) for line in report_path.read_text(encoding="utf-8").splitlines())
    assert report == {
        "gh_token": "absent",
        "fixture": "readonly",
        "host": "hidden",
        "interfaces": "lo",
        "session": "new",
    }


# fingerprint の確認用の最小の偽 harness。実 harness（#1327）の代わりで、fixture の SHA-256 は
# 内容だけから決める（実行ごとの一時パスや時刻を含めない）。
_FAKE_RUN_TRIAL = '''\
"""launch.py が名前で取り出す関数・定数だけを持つ偽 harness。"""

import hashlib
import shutil
from pathlib import Path
from types import SimpleNamespace

CONTROL_COMMAND = "echo CONTROL_1327"
REFERENCES = ()


def _write_fixture(fixture: Path, source: Path, task: str) -> None:
    shutil.copytree(source, fixture)


def _setup(arm: str, task: str, fixture: Path, work: Path) -> SimpleNamespace:
    return SimpleNamespace(env={}, child="child", agent_type="general-purpose", paths={})


def _home(base: Path, credentials: Path, claude_json: Path, task: str) -> Path:
    home = base / "home"
    (home / ".claude").mkdir(parents=True)
    return home


def _prompt(setup: object) -> str:
    return "probe"


def _tree_sha256(tree: Path) -> str:
    digest = hashlib.sha256()
    for path in sorted(tree.rglob("*")):
        if path.is_file():
            digest.update(str(path.relative_to(tree)).encode())
            digest.update(path.read_bytes())
    return digest.hexdigest()


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _proxy_summary(log: Path) -> dict[str, object]:
    return {"allowed_connections": [], "denied_hosts": []}
'''

_FAKE_ALLOW_PROXY = """\
import sys
import time
from pathlib import Path

Path(sys.argv[1]).touch()
while True:
    time.sleep(1)
"""


def test_fingerprint_separates_terminal_conditions(tmp_path: Path) -> None:
    harness = tmp_path / "harness"
    harness.mkdir()
    (harness / "run_trial.py").write_text(_FAKE_RUN_TRIAL, encoding="utf-8")
    (harness / "allow_proxy.py").write_text(_FAKE_ALLOW_PROXY, encoding="utf-8")
    source = tmp_path / "source"
    source.mkdir()
    (source / "task.md").write_text("fixture\n", encoding="utf-8")
    credentials = tmp_path / "credentials.json"
    credentials.write_text("{}\n", encoding="utf-8")
    claude_json = tmp_path / "claude.json"
    claude_json.write_text("{}\n", encoding="utf-8")
    launch_py = Path(__file__).with_name("launch.py")

    def fingerprint(term: str | None, rows: int, cols: int) -> str:
        env = {key: value for key, value in os.environ.items() if key != "TERM"}
        if term is not None:
            env["TERM"] = term
        out = tmp_path / f"out-{term if term is not None else 'unset'}-{rows}x{cols}"
        argv = [
            sys.executable,
            str(launch_py),
            "--task",
            "checkout",
            "--arm",
            "old",
            "--source-root",
            str(source),
            "--source-sha",
            "0" * 40,
            "--harness-dir",
            str(harness),
            "--claude",
            "/usr/bin/true",
            "--credentials",
            str(credentials),
            "--claude-json",
            str(claude_json),
            "--out",
            str(out),
        ]
        master, slave = pty.openpty()
        try:
            try:
                fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))
                # 終了後に launcher が待つ Enter を先に送る。
                os.write(master, b"\n")
                proc = subprocess.Popen(argv, env=env, stdin=slave, stdout=slave, stderr=slave)
            finally:
                os.close(slave)
            with proc:
                try:
                    while True:
                        assert select.select([master], [], [], 60)[0], "PTY の読み取りがタイムアウトした"
                        try:
                            if not os.read(master, 4096):
                                break
                        except OSError as exc:
                            if exc.errno != errno.EIO:
                                raise
                            # Linux の PTY は slave がすべて閉じられると EIO を返す。
                            break
                    assert proc.wait(timeout=60) == 0
                finally:
                    if proc.returncode is None:
                        proc.kill()
        finally:
            os.close(master)
        launch = json.loads((out / "launch.json").read_text(encoding="utf-8"))
        value = launch["condition_sha256"]
        assert isinstance(value, str)
        return value

    xterm = fingerprint("xterm-256color", 24, 80)
    assert fingerprint("dumb", 24, 80) != xterm
    assert fingerprint("xterm-256color", 24, 132) != xterm
    assert fingerprint("xterm-256color", 10, 80) != xterm
    assert fingerprint(None, 24, 80) == xterm
