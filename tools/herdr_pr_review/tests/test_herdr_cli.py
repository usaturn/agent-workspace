import json
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

import pytest

from tools.herdr_pr_review.herdr import CommandResult
from tools.herdr_pr_review.herdr_cli import SubprocessRunner

HERDR_FIXTURES = Path(__file__).parent / "fixtures" / "herdr"
ECHO_ARGS = "import json, sys; sys.stdout.buffer.write(json.dumps(sys.argv[1:], ensure_ascii=False).encode('utf-8'))"


@pytest.fixture(autouse=True)
def no_herdr_on_path(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """PATH を空のディレクトリにし、テストが実際の herdr を実行できないようにする。"""
    empty = tmp_path / "empty-path"
    empty.mkdir()
    monkeypatch.setenv("PATH", str(empty))


def _fixture(name: str) -> CommandResult:
    """probe の envelope fixture を CommandResult として読む。"""
    data = json.loads((HERDR_FIXTURES / name).read_text(encoding="utf-8"))
    assert data["fixture_version"] == 1
    return CommandResult(
        argv=tuple(data["argv"]), exit_code=data["exit_code"], stdout=data["stdout"], stderr=data["stderr"]
    )


class ReplayRunner:
    """応答を順に返し、受けた argv と timeout_s を記録する。check_argv なら応答の argv との完全一致を確かめる。"""

    def __init__(self, *results: CommandResult, check_argv: bool = True) -> None:
        self._results = list(results)
        self._check_argv = check_argv
        self.calls: list[tuple[tuple[str, ...], float | None]] = []

    def __call__(self, argv: Sequence[str], *, timeout_s: float | None) -> CommandResult:
        self.calls.append((tuple(argv), timeout_s))
        assert self._results, f"unexpected herdr call: {list(argv)}"
        result = self._results.pop(0)
        if self._check_argv:
            assert tuple(argv) == result.argv
        return result

    @property
    def argvs(self) -> list[tuple[str, ...]]:
        return [argv for argv, _ in self.calls]


# --- SubprocessRunner ---------------------------------------------------------


def test_subprocess_runner_passes_each_value_as_one_argument() -> None:
    values = ["pr#445 レビュー", "/pr-review #445", "a  b", "#comment", "日本語", "$HOME", "'quoted' \"double\""]
    argv = [sys.executable, "-c", ECHO_ARGS, *values]
    result = SubprocessRunner()(argv, timeout_s=30.0)
    assert (result.argv, result.exit_code, result.stderr) == (tuple(argv), 0, "")
    assert json.loads(result.stdout) == values


def test_subprocess_runner_captures_exit_code_and_both_streams() -> None:
    code = "import sys; sys.stdout.write('out'); sys.stderr.write('bad\\n'); sys.exit(3)"
    result = SubprocessRunner()([sys.executable, "-c", code], timeout_s=30.0)
    assert (result.exit_code, result.stdout, result.stderr) == (3, "out", "bad\n")


def test_subprocess_runner_replaces_invalid_utf8_and_closes_stdin() -> None:
    code = "import sys; data = sys.stdin.read(); sys.stdout.buffer.write(b'ok\\xff' + repr(data).encode())"
    result = SubprocessRunner()([sys.executable, "-c", code], timeout_s=30.0)
    assert result.stdout == "ok�''"


def test_subprocess_runner_accepts_no_limit() -> None:
    result = SubprocessRunner()([sys.executable, "-c", "pass"], timeout_s=None)
    assert result.exit_code == 0


def test_subprocess_runner_raises_timeout_expired() -> None:
    with pytest.raises(subprocess.TimeoutExpired):
        SubprocessRunner()([sys.executable, "-c", "import time; time.sleep(30)"], timeout_s=0.5)


def test_replay_runner_reads_probe_fixture() -> None:
    runner = ReplayRunner(_fixture("pane_run.json"))
    assert runner(["herdr", "pane", "run", "w1:p1", "ccd"], timeout_s=1.0).exit_code == 0
    assert runner.argvs == [("herdr", "pane", "run", "w1:p1", "ccd")]
