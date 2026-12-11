"""取り込み候補のテストを、実装の前と後で実行して確かめる。"""

from __future__ import annotations

import json
import os
import re
import shutil
import signal
import subprocess
import tempfile
import unicodedata
from contextlib import suppress
from dataclasses import dataclass, field
from fnmatch import fnmatchcase
from pathlib import Path
from typing import Annotated, Literal, cast

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator

_PYTEST_ENV_NAMES = frozenset(
    {
        "PATH",
        "HOME",
        "USER",
        "LOGNAME",
        "SHELL",
        "LANG",
        "LANGUAGE",
        "TERM",
        "TMPDIR",
        "TZ",
        "PYTHONPATH",
        "UV_CACHE_DIR",
        "UV_PYTHON",
        "UV_PYTHON_DOWNLOADS",
        "UV_PYTHON_INSTALL_DIR",
        "UV_PYTHON_PREFERENCE",
        "UV_PYTHON_BIN_DIR",
        "UV_TOOL_DIR",
        "UV_LINK_MODE",
        "UV_OFFLINE",
        "UV_NO_CACHE",
        "XDG_CACHE_HOME",
        "XDG_CONFIG_HOME",
        "XDG_DATA_HOME",
        "XDG_STATE_HOME",
        "XDG_RUNTIME_DIR",
        "PLAYWRIGHT_BROWSERS_PATH",
    }
)
_PYTEST_ENV_PREFIXES = ("LC_",)
_SECRET_NAME = re.compile(r"SECRET|TOKEN|CREDENTIAL|PASSWORD|API_KEY", re.IGNORECASE)
_URL_USERINFO = re.compile(r"://[^/\s]*@")


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


def _single_line(value: str) -> str:
    if (
        not value
        or value != value.strip()
        or value.splitlines() != [value]
        or any(unicodedata.category(char) == "Cc" for char in value)
    ):
        raise ValueError("must be one trimmed line without control characters")
    return value


def _relative_path(value: str) -> str:
    if any(part in {"", ".", ".."} for part in value.split("/")):
        raise ValueError("must be a normalized relative file path")
    return value


def _absolute_path(value: str) -> str:
    if not Path(value).is_absolute():
        raise ValueError("must be an absolute path")
    return value


def _argument(value: str) -> str:
    if not value or "\x00" in value:
        raise ValueError("must be a nonempty argument without NUL")
    return value


_Line = Annotated[str, AfterValidator(_single_line)]
_RelativePath = Annotated[_Line, AfterValidator(_relative_path)]
_AbsolutePath = Annotated[_Line, AfterValidator(_absolute_path)]
_Argument = Annotated[str, AfterValidator(_argument)]


class PytestCheck(_Strict):
    argv: list[_Argument] = Field(min_length=1)
    tests: list[_RelativePath] = Field(min_length=1)
    support: list[_RelativePath] = Field(default_factory=list)
    cases: list[_Line] = Field(default_factory=list)


class ManualCheck(_Strict):
    paths: list[_RelativePath] = Field(min_length=1)
    evidence: _AbsolutePath
    reason: _Line


class ExemptEntry(_Strict):
    paths: list[_RelativePath] = Field(min_length=1)
    reason: _Line


class RedSpec(_Strict):
    pytest: PytestCheck | None = None
    manual: list[ManualCheck] = Field(default_factory=list[ManualCheck])
    exempt: list[ExemptEntry] = Field(default_factory=list[ExemptEntry])

    @model_validator(mode="after")
    def _has_checks(self) -> RedSpec:
        if self.pytest is None and not self.manual and not self.exempt:
            raise ValueError("at least one of pytest, manual or exempt is required")
        return self


_Outcome = Literal["passed", "failed", "skipped"]
_CaseOutcome = Literal["passed", "failed", "skipped", "setup_error", "teardown_error", "collect_error", "missing"]
_Phase = Literal["before", "red", "green"]
_Source = Literal["request", "accept", "withdrawn", "none"]


class RedCase(_Strict):
    nodeid: str
    red: _CaseOutcome | None
    green: _CaseOutcome | None
    confirmed: bool


class RedPhase(_Strict):
    phase: _Phase
    argv: list[str]
    exit_code: int | None
    error: str | None
    log: str
    report: str
    session_started: bool


class RedResult(_Strict):
    state: Literal["confirmed", "refused", "not_required"]
    source: _Source
    tree: str
    test_like: list[str]
    coverage: dict[str, str]
    phases: list[RedPhase] = Field(default_factory=list[RedPhase])
    cases: list[RedCase] = Field(default_factory=list[RedCase])
    undeclared: list[str] = Field(default_factory=list)
    manual: list[ManualCheck] = Field(default_factory=list[ManualCheck])
    exempt: list[ExemptEntry] = Field(default_factory=list[ExemptEntry])
    reasons: list[str] = Field(default_factory=list)
    cleanup_error: str | None = None


def _environment() -> dict[str, str]:
    return {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}


def _pytest_environment() -> dict[str, str]:
    """担当のテストを実行する pytest に渡す環境変数を許可リストで絞る。"""
    return {
        key: value
        for key, value in os.environ.items()
        if (key in _PYTEST_ENV_NAMES or key.startswith(_PYTEST_ENV_PREFIXES))
        and not _SECRET_NAME.search(key)
        and not _URL_USERINFO.search(value)
    }


def _git(work: Path, *args: str, index: Path | None = None, check: bool = True) -> subprocess.CompletedProcess[bytes]:
    env = _environment()
    if index is not None:
        env["GIT_INDEX_FILE"] = str(index)
    return subprocess.run(["git", "-C", str(work), *args], env=env, capture_output=True, check=check, timeout=60)


def candidate_tree(work: Path, revision: str, commit: str | None) -> str:
    """helper の commit 予定の内容も、試行の index に書き込まずツリーにする。"""
    if commit is not None:
        return _git(work, "rev-parse", f"{commit}^{{tree}}").stdout.decode("ascii").strip()
    # read-tree に空のファイルではなく、存在しない index を渡す。
    with tempfile.TemporaryDirectory(prefix="issue-to-pr-red-index-") as directory:
        fd, name = tempfile.mkstemp(dir=directory)
        os.close(fd)
        index = Path(name)
        index.unlink()
        _git(work, "read-tree", "HEAD", index=index)
        _git(work, "add", "-A", index=index)
        return _git(work, "write-tree", index=index).stdout.decode("ascii").strip()


def _test_like(path: str) -> bool:
    *directories, name = path.split("/")
    return any(part in {"test", "tests", "__tests__", "spec"} for part in directories) or any(
        fnmatchcase(name, pattern)
        for pattern in ("test_*", "test-*", "*_test.*", "*.test.*", "*.spec.*", "conftest.py")
    )


def _classify(work: Path, revision: str, result: RedResult, spec: RedSpec | None) -> None:
    output = _git(work, "diff-tree", "-r", "--name-status", "--no-renames", "-z", revision, result.tree).stdout
    changes = output.split(b"\0")[:-1]
    changed = {
        os.fsdecode(path) for status, path in zip(changes[::2], changes[1::2], strict=True) if status in {b"A", b"M"}
    }
    result.test_like = sorted(path for path in changed if _test_like(path))
    if spec is None:
        if result.test_like:
            result.reasons.append("test files changed without a red check: " + ", ".join(result.test_like))
        return

    if spec.pytest is not None:
        result.coverage.update(dict.fromkeys(spec.pytest.tests, "pytest"))
        for path in spec.pytest.support:
            result.coverage.setdefault(path, "support")
        if not spec.pytest.cases:
            result.reasons.append("red check: cases are not specified")
    for entry in spec.manual:
        for path in entry.paths:
            result.coverage.setdefault(path, "manual")
        if not Path(entry.evidence).is_file():
            result.reasons.append(f"red check: manual evidence does not exist: {entry.evidence}")
    for entry in spec.exempt:
        for path in entry.paths:
            result.coverage.setdefault(path, "exempt")
    if uncovered := sorted(set(result.test_like) - result.coverage.keys()):
        result.reasons.append("red check: test files not covered: " + ", ".join(uncovered))
    for path in sorted(result.coverage.keys() - changed):
        result.reasons.append(f"red check: {path} is not added or modified by the task")


_PLUGIN_NAME = "issue_to_pr_red_report"
_PLUGIN = """\
import json
import os

_PATH = os.environ["ISSUE_TO_PR_RED_REPORT"]


def _write(entry: dict[str, object]) -> None:
    with open(_PATH, "a", encoding="utf-8") as stream:
        stream.write(json.dumps(entry, ensure_ascii=False) + "\\n")


def pytest_sessionstart(session) -> None:
    _write({"event": "session"})


def pytest_collectreport(report) -> None:
    if report.failed:
        _write({"event": "collect", "nodeid": report.nodeid, "outcome": "failed"})


def pytest_collection_finish(session) -> None:
    for item in session.items:
        _write({"event": "item", "nodeid": item.nodeid})


def pytest_runtest_logreport(report) -> None:
    _write({"event": "test", "nodeid": report.nodeid, "when": report.when, "outcome": report.outcome})
"""


def _test_file(nodeid: str) -> str:
    return nodeid.partition("::")[0]


@dataclass
class _Report:
    started: bool = False
    items: set[str] = field(default_factory=set[str])
    collect_errors: set[str] = field(default_factory=set[str])
    outcomes: dict[str, dict[str, _Outcome]] = field(default_factory=dict[str, dict[str, _Outcome]])

    def read(self, path: Path) -> None:
        with path.open(encoding="utf-8") as stream:
            for line in stream:
                raw: object = json.loads(line)
                if not isinstance(raw, dict):
                    raise ValueError("invalid pytest report event")
                event = cast(dict[str, object], raw)
                if event.get("event") == "session":
                    self.started = True
                    continue
                nodeid = event.get("nodeid")
                if not isinstance(nodeid, str):
                    raise ValueError("invalid pytest report node id")
                match event.get("event"):
                    case "collect":
                        self.collect_errors.add(_test_file(nodeid))
                    case "item":
                        self.items.add(nodeid)
                    case "test":
                        when, outcome = event.get("when"), event.get("outcome")
                        if not isinstance(when, str) or outcome not in ("passed", "failed", "skipped"):
                            raise ValueError("invalid pytest test outcome")
                        self.outcomes.setdefault(nodeid, {})[when] = cast(_Outcome, outcome)
                    case _:
                        raise ValueError("unknown pytest report event")

    def case_outcome(self, nodeid: str) -> _CaseOutcome:
        if _test_file(nodeid) in self.collect_errors:
            return "collect_error"
        if nodeid not in self.items or nodeid not in self.outcomes:
            return "missing"
        outcomes = self.outcomes[nodeid]
        if outcomes.get("setup") == "failed":
            return "setup_error"
        if outcomes.get("setup") == "skipped":
            return "skipped"
        if outcomes.get("teardown") == "failed":
            return "teardown_error"
        if outcomes.get("setup") == "passed" and outcomes.get("teardown") == "passed":
            return outcomes.get("call", "missing")
        return "missing"


def _run_phase(
    worktree: Path,
    run_dir: Path,
    result: RedResult,
    phase: _Phase,
    argv: list[str],
    tests: list[str],
    timeout_seconds: float,
) -> _Report:
    log = run_dir / f"red-{phase}.log"
    report = run_dir / f"red-{phase}.jsonl"
    command = [*argv, "-p", _PLUGIN_NAME]
    if phase == "before":
        command.append("--collect-only")
    if any(path.startswith("-") for path in tests):
        command.append("--")
    command.extend(tests)
    env = _pytest_environment()
    pythonpath = str(worktree.parent)
    if previous := env.get("PYTHONPATH"):
        pythonpath += os.pathsep + previous
    env.update(ISSUE_TO_PR_RED_REPORT=str(report), PYTHONPATH=pythonpath)

    code: int | None = None
    error: str | None = None
    parsed = _Report()
    try:
        # やり直しで以前の報告を読まず、既存の symlink にも書き込まない。
        log.unlink(missing_ok=True)
        report.unlink(missing_ok=True)
        with (
            log.open("xb") as output,
            subprocess.Popen(
                command,
                cwd=worktree,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=output,
                stderr=subprocess.STDOUT,
                start_new_session=True,
            ) as process,
        ):
            try:
                code = process.wait(timeout=timeout_seconds)
            except BaseException:
                with suppress(ProcessLookupError):
                    os.killpg(process.pid, signal.SIGKILL)
                raise
    except subprocess.TimeoutExpired:
        error = "timed out"
    except (OSError, ValueError) as exc:
        error = f"could not run or log pytest: {type(exc).__name__}"
    try:
        parsed.read(report)
    except FileNotFoundError:
        pass
    except (OSError, ValueError) as exc:
        error = error or f"could not read the pytest report: {type(exc).__name__}"
    if error is None:
        if not parsed.started:
            error = "session not started"
        elif code not in ({0, 5} if phase == "before" else {0, 1}):
            error = f"unexpected pytest exit code {code}"
    if error is not None:
        result.reasons.append(f"red check could not run: {phase}: {error}")
    result.phases.append(
        RedPhase(
            phase=phase,
            argv=command,
            exit_code=code,
            error=error,
            log=str(log),
            report=str(report),
            session_started=parsed.started,
        )
    )
    return parsed


def _exists_at(work: Path, tree: str, path: str) -> bool:
    return _git(work, "cat-file", "-e", f"{tree}:{path}", check=False).returncode == 0


def _evaluate(result: RedResult, spec: PytestCheck, before: _Report, red: _Report, green: _Report) -> None:
    tests = set(spec.tests)
    for nodeid in spec.cases:
        red_outcome = red.case_outcome(nodeid) if _test_file(nodeid) in tests else "missing"
        green_outcome = green.case_outcome(nodeid) if _test_file(nodeid) in tests else "missing"
        result.cases.append(
            RedCase(
                nodeid=nodeid,
                red=red_outcome,
                green=green_outcome,
                confirmed=red_outcome == "failed" and green_outcome == "passed",
            )
        )
        if red_outcome != "failed":
            result.reasons.append(f"red not confirmed: {nodeid}: {red_outcome}")
        if green_outcome != "passed":
            result.reasons.append(f"green not confirmed: {nodeid}: {green_outcome}")
    for path in sorted(green.collect_errors & tests):
        result.reasons.append(f"green not confirmed: {path}: collect_error")
    result.undeclared = sorted(
        nodeid for nodeid in green.items - before.items - set(spec.cases) if _test_file(nodeid) in tests
    )
    if result.undeclared:
        result.reasons.append("undeclared new test cases: " + ", ".join(result.undeclared))


def _pytest(
    work: Path, revision: str, run_dir: Path, result: RedResult, spec: PytestCheck, timeout_seconds: float
) -> None:
    directory = Path(tempfile.mkdtemp(prefix="issue-to-pr-red-")).resolve()
    checkout = directory / "worktree"
    phase: _Phase = "before"
    add_attempted = False
    try:
        (directory / f"{_PLUGIN_NAME}.py").write_text(_PLUGIN, encoding="utf-8")
        add_attempted = True
        _git(work, "worktree", "add", "--detach", str(checkout), revision)
        existing = [path for path in spec.tests if _exists_at(checkout, revision, path)]
        before = _Report()
        if existing:
            before = _run_phase(checkout, run_dir, result, phase, spec.argv, existing, timeout_seconds)
            _git(checkout, "read-tree", "--reset", "-u", revision)
            _git(checkout, "clean", "-ffdx")
        phase = "red"
        # _classify は削除を指定した場合に拒否するため、ここに来るのは候補にあるパスだけ。
        overlay = dict.fromkeys([*spec.tests, *spec.support])
        _git(checkout, "--literal-pathspecs", "checkout", result.tree, "--", *overlay)
        red = _run_phase(checkout, run_dir, result, phase, spec.argv, spec.tests, timeout_seconds)
        phase = "green"
        # red で生成した未追跡ファイルが green の結果に影響しないよう、一時 worktree だけを掃除する。
        _git(checkout, "clean", "-ffdx")
        _git(checkout, "read-tree", "--reset", "-u", result.tree)
        green = _run_phase(checkout, run_dir, result, phase, spec.argv, spec.tests, timeout_seconds)
        _evaluate(result, spec, before, red, green)
    except (OSError, subprocess.SubprocessError) as exc:
        result.reasons.append(f"red check could not run: {phase}: {exc}")
    finally:
        try:
            if add_attempted:
                # add が途中で失敗した場合も、登録が残っていないかを確かめる。
                registrations = _git(work, "worktree", "list", "--porcelain", "-z").stdout.split(b"\0")
                if b"worktree " + os.fsencode(checkout) in registrations:
                    _git(work, "worktree", "remove", "--force", str(checkout))
            shutil.rmtree(directory)
        except (OSError, subprocess.SubprocessError) as exc:
            result.cleanup_error = f"{directory}: {exc}"
            result.reasons.append(f"red check could not clean up: {result.cleanup_error}")


def _write_result(path: Path, result: RedResult) -> None:
    fd, name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    temporary = Path(name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(json.dumps(result.model_dump(mode="json"), indent=2) + "\n")
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def verify(
    work: Path, revision: str, tree: str, spec: RedSpec | None, source: str, run_dir: Path, *, timeout_seconds: float
) -> RedResult:
    """候補のツリーに対する判定と、その根拠を run_dir に残す。"""
    result = RedResult(
        state="confirmed" if spec is not None else "not_required",
        source=cast(_Source, source),
        tree=tree,
        test_like=[],
        coverage={},
        manual=spec.manual if spec is not None else [],
        exempt=spec.exempt if spec is not None else [],
    )
    try:
        _classify(work, revision, result, spec)
        if not result.reasons and spec is not None and spec.pytest is not None:
            _pytest(work, revision, run_dir.resolve(), result, spec.pytest, timeout_seconds)
    except (OSError, subprocess.SubprocessError) as exc:
        result.reasons.append(f"red check could not run: {exc}")
    if result.reasons:
        result.state = "refused"
    _write_result(run_dir / "red.json", result)
    return result
