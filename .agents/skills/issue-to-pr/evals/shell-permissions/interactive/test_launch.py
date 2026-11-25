"""隔離した対話起動の sandbox が外れないことを、claude の代わりの探針の実行で確かめる。

実 Claude・proxy の接続先・TUI は使わない。bwrap が使えない環境では失敗する（skip にしない）。
"""

from __future__ import annotations

import importlib.util
import subprocess
import sys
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
