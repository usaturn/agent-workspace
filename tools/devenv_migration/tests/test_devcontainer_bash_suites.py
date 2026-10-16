"""`.devcontainer/test-*.bash` を verify-devenv.sh の pytest から実行する。

bash のテストは、シェル設定・ランチャー・インストーラの一部を、一時 HOME と fake の
コマンドで実際に動かして確かめる。手動で実行するだけでは回帰に気づけないため、
収集対象に入れる。実環境の Pi に問い合わせる live check はここでは無効にする。

Dev Container にある bwrap・zsh・`script`（util-linux）・rg を前提にする。これらが無い
環境では飛ばさずに失敗する。
"""

from __future__ import annotations

import os
import shlex
import subprocess
from dataclasses import dataclass
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
SUITES = sorted(path.name for path in (REPO_ROOT / ".devcontainer").glob("test-*.bash"))
LIVE_CHECKS = frozenset({"PI_CODEX_LIVE_CHECK", "PI_XAI_LIVE_CHECK"})


def test_bash_suites_are_found() -> None:
    # 0 件だと下の parametrize が skip になり、何も実行せずに通ってしまう。
    assert SUITES, "no .devcontainer/test-*.bash found"


@pytest.mark.parametrize("suite", SUITES)
def test_bash_suite_passes(suite: str, tmp_path: Path) -> None:
    env = {key: value for key, value in os.environ.items() if key not in LIVE_CHECKS}
    # 各スイートが mktemp -d で作る作業領域を、pytest の一時ディレクトリの下に置く。
    env["TMPDIR"] = str(tmp_path)
    result = subprocess.run(
        ["bash", str(REPO_ROOT / ".devcontainer" / suite)],
        cwd=REPO_ROOT,
        env=env,
        # script -qec を使うスイートが、呼び出し元の端末の状態に左右されないようにする。
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    assert result.returncode == 0, (
        f"{suite} exited with {result.returncode}\n"
        f"stdout (tail):\n{result.stdout[-4000:]}\nstderr (tail):\n{result.stderr[-4000:]}"
    )


# スイートは set -euo pipefail の下で出力を検査する。出力を `| rg -q` などの早く終わる読み手へ
# パイプで渡すと、読み手が一致した行で終わった後に書き手が残りを書いて SIGPIPE（141）になり、
# 期待する行があっても検査が失敗する（#689）。スイートは here-string で読み手に渡す。
# 出力をパイプの容量（Linux は 64 KiB）より大きくすると、読み手が終わった時点で書き手に必ず残りが
# あるので、負荷や待ち時間に頼らずこの状態を毎回作れる。here-string は大きい内容を一時ファイルに書く。
EMIT_OUTPUT = r"""#!/bin/bash
printf 'expected line\n'
yes 'filler line' | head -n 200000
"""
CHECK_PRELUDE = r"""set -euo pipefail
fail() { printf 'FAIL: %s\n' "$1" >&2; exit 1; }
out="$(emit-output)"
"""
CHECK_EPILOGUE = r"""
printf 'line=%s\n' "${line-}"
"""


@dataclass(frozen=True)
class CheckForm:
    """スイートの検査の形。{p} にパターンが入る。"""

    piped: str
    here_string: str
    # `|| fail` で失敗を報告する形か（そうでなければ `line="$(...)"` に一致行を取る形）
    reports_with_fail: bool


CHECK_FORMS = {
    "rg -q": CheckForm(
        piped=r"""printf '%s\n' "$out" | rg -q {p} || fail {p}""",
        here_string=r"""rg -q {p} <<<"$out" || fail {p}""",
        reports_with_fail=True,
    ),
    "grep -Fq": CheckForm(
        piped=r"""printf '%s\n' "$out" | grep -Fq {p} || fail {p}""",
        here_string=r"""grep -Fq {p} <<<"$out" || fail {p}""",
        reports_with_fail=True,
    ),
    "rg -m1": CheckForm(
        piped=r'''line="$(printf '%s\n' "$out" | rg -m1 {p})"''',
        here_string=r'''line="$(rg -m1 {p} <<<"$out")"''',
        reports_with_fail=False,
    ),
    "command | rg -m1": CheckForm(
        piped=r'''line="$(emit-output | rg -m1 {p})"''',
        here_string=r'''out="$(emit-output)"; line="$(rg -m1 {p} <<<"$out")"''',
        reports_with_fail=False,
    ),
}


def _run_check(form: str, pattern: str, tmp_path: Path) -> subprocess.CompletedProcess[str]:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    emit = bin_dir / "emit-output"
    emit.write_text(EMIT_OUTPUT)
    emit.chmod(0o755)
    env = dict(os.environ)
    env["PATH"] = f"{bin_dir}{os.pathsep}{env['PATH']}"
    env["TMPDIR"] = str(tmp_path)
    return subprocess.run(
        ["bash", "-c", CHECK_PRELUDE + form.format(p=shlex.quote(pattern)) + CHECK_EPILOGUE],
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


@pytest.mark.parametrize("form_id", CHECK_FORMS)
def test_here_string_check_survives_early_exit_reader(form_id: str, tmp_path: Path) -> None:
    form = CHECK_FORMS[form_id]

    # 修正前の形が失敗しなければ、読み手が先に終わる状態を作れていない
    before = _run_check(form.piped, "expected line", tmp_path)
    assert before.returncode != 0, f"the #689 condition was not reproduced by the piped form:\n{before.stderr}"

    after = _run_check(form.here_string, "expected line", tmp_path)
    assert after.returncode == 0, f"exited with {after.returncode}\nstderr:\n{after.stderr}"
    if not form.reports_with_fail:
        assert "line=expected line\n" in after.stdout


@pytest.mark.parametrize("form_id", CHECK_FORMS)
def test_here_string_check_fails_without_expected_line(form_id: str, tmp_path: Path) -> None:
    form = CHECK_FORMS[form_id]

    result = _run_check(form.here_string, "absent line", tmp_path)

    assert result.returncode != 0
    assert "line=" not in result.stdout
    if form.reports_with_fail:
        assert "FAIL: absent line" in result.stderr
