"""issue-to-pr の Plan の Task を、agent-runner の workflow issue の implement に割り当てた担当に依頼する。

check は設定（雛形（`--template`） < --implement）だけを検査し、worktree・runner・GitHub に触れない。
run は Task 1 つを runner で依頼し、停止の確認の後に取り込めるかを git で確かめて判定する（取り込みはしない）。
resubmit は保全した試行の担当だけに、作業をやり直さず結果を出し直すよう依頼する。
accept は判定を今の状態でやり直してから --ff-only で取り込み、cleanup は runner の worktree と出力先を片付ける。
accept は取り込みの前に、追加・変更したテストの RED と GREEN を確かめる。
preserve は task.json が読めない run の依頼と試行の commit を記録し、worktree や出力先は残す。
cleanup は、どの ref からも辿れない試行の commit を refs/agent-attempts/... に残す。
本体が消えて登録だけ残る場合も登録の HEAD から試行の commit を残し、登録は外さない。
isolate は採用した SHA とのずれを調べ、ずれていれば外部の変更を残して隔離する（runner・GitHub に触れない）。
self-start は引き取った Task の専用 worktree を作り、record-self は検証を実行してから取り込みと記録を行う。
"""

from __future__ import annotations

import argparse
import contextlib
import fcntl
import hashlib
import importlib.util
import json
import math
import os
import re
import shlex
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time
import unicodedata
from collections.abc import Callable, Generator, Iterator, Sequence
from dataclasses import dataclass
from functools import cache
from itertools import chain
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Any, Literal, cast

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError, field_validator

ROOT = Path(__file__).resolve().parents[4]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.agent_runner import (  # noqa: E402
    Config,
    ConfigError,
    RunnerError,
    Workflow,
    liveness,
    load_config,
    run_workflow,
)
from tools.agent_runner.adapters import Adapter, load_adapter  # noqa: E402
from tools.agent_runner.config import validate_config  # noqa: E402
from tools.agent_runner.diagnostics import valid_preparation_diagnostic  # noqa: E402
from tools.agent_runner.environ import literal_environ  # noqa: E402
from tools.agent_runner.models import Assignment, Attempt, BatchResult, Identifier  # noqa: E402
from tools.agent_runner.receipts import read_receipt  # noqa: E402
from tools.agent_runner.workspace import (  # noqa: E402
    CheckoutAuditError,
    WorkspaceError,
    git_common_dir,
    require_auditable_checkouts,
)
from tools.agent_runner.worktree_git import remove_worktree  # noqa: E402


def _load_module(name: str, path: Path) -> Any:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    # pydantic のモデルが自分のモジュールで型を解決できるように、実行の前に登録する
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


worktree_isolation: Any = _load_module(
    "issue_to_pr_worktree_isolation", Path(__file__).with_name("worktree_isolation.py")
)
if TYPE_CHECKING:
    from . import red_check
else:
    red_check = _load_module("issue_to_pr_red_check", Path(__file__).with_name("red_check.py"))
agent_tmp: Any = _load_module("issue_to_pr_agent_tmp", ROOT / ".agents/scripts/agent_tmp.py")

DEFAULT_TEMPLATE = ROOT / ".devcontainer/agent-runner.toml"
WORKFLOW = "issue"
ROLE = "implement"
SHA = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")
_ATTEMPT_NAME = re.compile(r"attempt-([1-9][0-9]*)")
_REQUEST_ID = TypeAdapter[str](Identifier)
RETRY_STATUSES = frozenset({"BLOCKED", "NEEDS_CONTEXT"})
RECOVERABLE_VERDICTS = frozenset({"retry", "rejected", "failed"})
FORMAT_FAILURE_STATES = frozenset({"invalid_result", "missing_result", "response_failed"})
_RESULT_STATE_BLOCKERS = frozenset({"unsupported", "interrupted"})
_ATTEMPT_STATE_BLOCKERS = frozenset({"awaiting_authentication", "awaiting_approval"})
RECOVERY_BLOCKERS = (
    "stop_unconfirmed",
    "sensitive_paths",
    "awaiting_authentication",
    "awaiting_approval",
    "outside_changes",
    "unsupported",
    "interrupted",
    "pinned",
)

Status = Literal["DONE", "DONE_WITH_CONCERNS", "BLOCKED", "NEEDS_CONTEXT"]
Verdict = Literal["importable", "no_changes", "retry", "rejected", "failed"]


class TaskInputError(ValueError):
    """implement_task 自身の入力の誤り。文は値・パスを含まない固定の文で、そのまま出す。"""


class UnfinishedRequests(TaskInputError):
    """実装セッションに停止を確認できない依頼が残っている。"""

    def __init__(self, paths: list[str]) -> None:
        super().__init__("a previous request in the implement session is unfinished or not confirmed stopped")
        self.paths: list[str] = paths


class LaunchFailed(Exception):
    """pending を保存した後の失敗。runner が担当を起動した可能性がある。"""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


# --- 設定 ---------------------------------------------------------------------------------------------------------


def project(config: Config, role_name: str = ROLE, *, writes: bool = True) -> Config:
    """workflow issue の role_name だけを残す。投影の外への依存（同モデルの除外）を黙って捨てない。

    review_spec.py も spec-review（writes=False）の投影に使う。
    """
    config = validate_config(config, WORKFLOW)
    workflow = config.workflows[WORKFLOW]
    role = config.roles.get(role_name)
    assignment = workflow.assignments.get(role_name)
    if role is None or assignment is None:
        raise ConfigError("invalid_reference")
    if role.writes is not writes or role.result_shape != "json" or len(assignment.agents) != 1:
        raise ConfigError("invalid_config")
    constraints = {name: other for name, other in workflow.exclude_same_model_as.items() if name == role_name}
    if any(other != role_name for other in constraints.values()):
        raise ConfigError("invalid_reference")
    selected = config.model_copy(deep=True)
    selected.workflows = {WORKFLOW: Workflow(assignments={role_name: assignment}, exclude_same_model_as=constraints)}
    return validate_config(selected, WORKFLOW)


def load(template: Path, implement: str | None) -> Config:
    """雛形（`--template`） < --implement で読み込み、投影する。--implement は agents を置き換え、fallback を保つ。"""
    assignments = {ROLE: [implement]} if implement is not None else None
    return project(load_config(template, assignments=assignments, workflow=WORKFLOW))


def assignment_of(config: Config) -> Assignment:
    return config.workflows[WORKFLOW].assignments[ROLE]


def check(template: Path, implement: str | None) -> dict[str, Any]:
    assignment = assignment_of(load(template, implement))
    return {
        "status": "ok",
        "assignment": assignment.model_dump(mode="json"),
        "self": assignment.agents == ["self"],
        "template": str(template),
    }


# --- 依頼と結果の形 -----------------------------------------------------------------------------------------------


def _single_line(value: str) -> bool:
    """runner の write_exceptions と同じ条件: 空でない・前後に空白が無い・1 行・制御文字が無い。"""
    return (
        value != ""
        and value == value.strip()
        and value.splitlines() == [value]
        and not any(unicodedata.category(character) == "Cc" for character in value)
    )


def _nonblank(value: str) -> str:
    if not value.strip() or "\x00" in value:
        raise ValueError("must be nonblank text without NUL")
    return value


def _sha(value: str) -> str:
    if SHA.fullmatch(value) is None:
        raise ValueError("must be a full lowercase commit hash")
    return value


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class _ResultStrict(BaseModel):
    """担当が返す結果だけ、未知の補足キーを無視する。"""

    model_config = ConfigDict(extra="ignore", strict=True)


class TaskRequest(_Strict):
    """司令塔が作る依頼の JSON。prompt は Plan のその Task の全文などを入れた、それだけで作業できる依頼。"""

    repository: str
    revision: str
    task: str
    allowed_files: list[str] = Field(min_length=1)
    commit_message: str
    prompt: str
    branch: str | None = None
    red: red_check.RedSpec | None = None

    @field_validator("repository")
    @classmethod
    def _absolute(cls, value: str) -> str:
        if not Path(value).is_absolute():
            raise ValueError("repository must be absolute")
        return value

    @field_validator("revision")
    @classmethod
    def _revision(cls, value: str) -> str:
        return _sha(value)

    @field_validator("task")
    @classmethod
    def _task(cls, value: str) -> str:
        if not _single_line(value):
            raise ValueError("task must be one trimmed line")
        return value

    @field_validator("allowed_files")
    @classmethod
    def _allowed_files(cls, value: list[str]) -> list[str]:
        for entry in value:
            parts = entry.removesuffix("/").split("/")
            if not _single_line(entry) or entry.startswith("/") or any(part in {"", ".", ".."} for part in parts):
                raise ValueError("allowed_files entries must be normalized relative paths")
        return value

    @field_validator("commit_message", "prompt")
    @classmethod
    def _text(cls, value: str) -> str:
        return _nonblank(value)

    @field_validator("branch")
    @classmethod
    def _branch(cls, value: str | None) -> str | None:
        if value is not None:
            worktree_isolation.check_branch(value)
        return value


class SelfCommand(_Strict):
    argv: list[Annotated[str, Field(min_length=1)]] = Field(min_length=1)

    @field_validator("argv")
    @classmethod
    def _argv(cls, value: list[str]) -> list[str]:
        if any("\x00" in argument for argument in value):
            raise ValueError("arguments must not contain NUL")
        return value


class SelfChecks(_Strict):
    commands: list[SelfCommand] = Field(min_length=1)


class PendingRequest(_Strict):
    """task.json が書かれる前に残す依頼の識別情報。"""

    schema_version: Literal[1]
    task: str
    repository: str
    revision: str
    branch: str | None
    owner: liveness.ProcessStamp

    @field_validator("repository")
    @classmethod
    def _absolute(cls, value: str) -> str:
        if not Path(value).is_absolute() or "\x00" in value:
            raise ValueError("repository must be an absolute path without NUL")
        return value

    @field_validator("revision")
    @classmethod
    def _revision(cls, value: str) -> str:
        return _sha(value)


class Command(_ResultStrict):
    argv: list[str] = Field(min_length=1)
    exit_code: int


class TaskResult(_ResultStrict):
    """担当が返す JSON（runner の receipt の payload）。"""

    status: Status
    commit: str | None
    changed_files: list[str]
    commands: list[Command]
    concerns: list[str]
    incomplete: list[str]
    retained_paths: list[str]

    @field_validator("commit")
    @classmethod
    def _commit(cls, value: str | None) -> str | None:
        return value if value is None else _sha(value)


def is_task_result(payload: object) -> bool:
    """runner の payload_check。TaskResult に合わない結果は invalid_result になり、fallback の次の候補を試す。"""
    try:
        TaskResult.model_validate(payload)
    except ValidationError:
        return False
    return True


class Assessment(_Strict):
    verdict: Verdict
    reasons: list[str]
    work_dir: str | None = None
    commit: str | None = None
    helper_commit: bool = False
    changed_files: list[str] = Field(default_factory=list[str])
    result: TaskResult | None = None
    reconstruction: dict[str, Any] | None = None
    rejection: dict[str, Any] | None = None


class RunFile(_Strict):
    """run が書いた task.json の読み取り形。"""

    request: TaskRequest
    assignment: Assignment
    batch: BatchResult
    assessment: Assessment
    retained_outside_agents_tmp: list[str] | None = None
    pinned: bool | None = None
    recovery: dict[str, Any] | None = None
    resubmission_of: dict[str, str] | None = None


def allowed(path: str, entries: Sequence[str]) -> bool:
    """完全一致、または / で終わる要素（ディレクトリ）の下。"""
    return any(path == entry or (entry.endswith("/") and path.startswith(entry)) for entry in entries)


def exit_code_for(verdict: str) -> int:
    return 0 if verdict in {"importable", "no_changes"} else 1


RESULT_SHAPE = json.dumps(
    {
        "status": "DONE | DONE_WITH_CONCERNS | BLOCKED | NEEDS_CONTEXT",
        "commit": "<full SHA of HEAD after your last commit> | null",
        "changed_files": ["<path>"],
        "commands": [{"argv": ["<program>", "<argument>"], "exit_code": 0}],
        "concerns": ["<text>"],
        "incomplete": ["<text>"],
        "retained_paths": ["<absolute path you left behind>"],
    },
    ensure_ascii=False,
)


_SHELL_COMMON = (
    "Shell commands: read and edit files with your file tools when you have them. When you need a shell, run one "
    "command at a time with an explicit target and working directory; do not wrap commands in sh -c or bash -c, "
    "and do not use trap. If a command is denied or waits for approval, do not run it another way; report what you "
    "could not do or check."
)
_SHELL_READ_ONLY = (
    " You are read-only here: do not write scripts, change permissions, prepare fixtures, or delete anything, "
    "and do not write files other than the result this request asks you to return. Report a check that would "
    "need such a step as not checked."
)
_SHELL_EXCEPTIONS = " Write only inside the exceptions listed under the runner's work-scope lines."
_SHELL_CLEANUP = (
    " Clean up only what you created yourself, and leave areas that a helper cleans up to that helper. Before "
    "removing a detached worktree you added, confirm with single read-only commands that git worktree list "
    "--porcelain lists its recorded path without prunable, that git -C <path> rev-parse --show-toplevel returns "
    "that path, and that its registration directory (git -C <path> rev-parse --path-format=absolute "
    "--absolute-git-dir) and the worktrees directory under git rev-parse --path-format=absolute --git-common-dir "
    "are writable (test -w); then run git -C <repository> worktree remove <path> without --force. Only after that "
    "succeeds, remove a temporary directory you created with mktemp -d with one rm -rf -- '<absolute path>' "
    "command that writes the path you recorded at creation literally (no variables, no &&). If a check fails, git "
    "or the command refuses, or approval is required, leave it in place and report its full path and the reason; "
    "never use --force."
)


def shell_command_rules(mode: Literal["read_only", "exceptions", "writer"]) -> str:
    """生成依頼文に足すシェルの規則。.agents/claude-shell-commands.md を担当の権限に合わせて短くしたもの。

    read_only は書き込み例外の無い writes=False の担当、exceptions は書き込み例外のある writes=False の担当、
    writer は writes=True の担当に使う。読み取り専用の担当には準備・削除を求めない。
    """
    if mode == "read_only":
        return _SHELL_COMMON + _SHELL_READ_ONLY
    if mode == "exceptions":
        return _SHELL_COMMON + _SHELL_EXCEPTIONS + _SHELL_CLEANUP
    return _SHELL_COMMON + _SHELL_CLEANUP


def compose_prompt(request: TaskRequest, *, include_red: bool = True) -> str:
    """担当への依頼文。runner はこの前に作業範囲の指示（Work in this worktree only・writes=True）を付ける。"""
    lines = [
        "Implement exactly ONE Task of an implementation plan in this runner worktree. Do not rely on any skill "
        "or memory being available: everything you need is in this request.",
        "",
        "Files you may change inside this worktree (paths relative to its root; an entry ending with '/' is a "
        "directory and everything below it). Do not create, modify, delete or rename anything else inside the "
        "worktree. Outside it, follow the runner's scope instructions and listed exceptions:",
        json.dumps(request.allowed_files, ensure_ascii=False),
        "",
        "Commits: you may commit in this worktree (detached HEAD). If you commit, make only linear commits on top "
        "of the current HEAD and never create a merge commit; every commit is checked against the list above, so "
        "do not touch other files even in a commit you later revert. If git refuses to stage or commit (for "
        'example because a sandbox makes .git read-only), leave your changes uncommitted and return "commit": '
        "null; the caller commits them after checking. If you commit, leave nothing uncommitted.",
        "",
        "Never: push, create or edit pull requests or issues, write to GitHub, start another agent (runner or "
        "subagent), or use any other worktree or checkout.",
        "",
        shell_command_rules("writer"),
        "",
        "Run the related tests and static checks the Task names, and report each command's argv and exit code.",
        "",
        "Your final reply must be the JSON object alone: no prose, heading or code fence before or after it. "
        "Put anything you would write in a work report (what you did, what you checked, your doubts) into "
        "concerns, incomplete and commands instead.",
        "commit must be the full 40-character SHA of HEAD (not an abbreviation); exit_code must be an integer.",
        "Return exactly one JSON object with exactly these keys:",
        RESULT_SHAPE,
        "status: DONE (finished), DONE_WITH_CONCERNS (finished, but list your doubts in concerns), BLOCKED (you "
        "cannot finish; say why in concerns), NEEDS_CONTEXT (information is missing; say what in incomplete). "
        "changed_files: every path you added, changed or deleted, with both names for a rename, relative to the "
        "worktree root.",
        "",
    ]
    if include_red and request.red is not None and request.red.pytest is not None:
        red = request.red.pytest
        lines += [
            "Test first: write the tests before the implementation and confirm that each new test case fails in its "
            "body (the call phase) at the current HEAD. Before importing, the caller copies the test files and test "
            "support files below onto the original revision, runs the new test cases with pytest, and refuses the "
            "task if a case does not fail in its body there, or does not pass with your changes. Reference names "
            "that do not exist yet (including importing a new module) only inside the test bodies, never at "
            "module level or in fixtures. Add only the test cases listed below if a list is given.",
            "Test files: " + json.dumps(red.tests, ensure_ascii=False),
            "Test support files: " + json.dumps(red.support, ensure_ascii=False),
        ]
        if red.cases:
            lines.append("Test cases: " + json.dumps(red.cases, ensure_ascii=False))
        lines.append("")
    return "\n".join([*lines, f"Task: {request.task}", "", request.prompt])


def implement_write_exceptions(repository: Path) -> tuple[str, ...]:
    """runner の作業範囲の指示に、worktree 外への書き込みの例外を並べる。"""
    common = str(git_common_dir(repository))
    if not _single_line(common):
        common = json.dumps(common, ensure_ascii=True)[1:-1]  # パスに改行や制御文字があっても例外は 1 行
    return (
        "You may keep command logs and investigation output inside a new, unique directory you create with "
        "mktemp -d under ${TMPDIR:-/tmp}. Report the directory or files in retained_paths. Do not create "
        "fixed-name files or directories directly under /tmp yourself. If the runtime disallows writes outside "
        "the worktree, do not create these files; report the results in commands and concerns instead.",
        f"{common}: only Git's writes to objects and refs and this worktree's own index and HEAD metadata when "
        "you stage or commit here. Do not push or change other branches or worktrees.",
        "Tests, static checks and uv may create and use their own caches and temporary directories, including "
        "uv caches and environments, pytest's base temporary directory (e.g. /tmp/pytest-of-<user>), and Ruff "
        "and Pyright caches. These tool-managed writes are not subject to the fixed-name restriction above.",
    )


# --- git ----------------------------------------------------------------------------------------------------------


def _git_env() -> dict[str, str]:
    return {key: value for key, value in literal_environ().items() if not key.startswith("GIT_")}


def _git(cwd: Path, *args: str, check: bool = True, timeout: float = 60) -> subprocess.CompletedProcess[bytes]:
    """GIT_* の経路指定を除いた環境で git を呼ぶ（tools.agent_runner.workspace と同じ）。"""
    return subprocess.run(
        ["git", "-C", str(cwd), *args],
        capture_output=True,
        check=check,
        timeout=timeout,
        env=_git_env(),
    )


def _text(output: bytes) -> str:
    return os.fsdecode(output.rstrip(b"\n"))


def head(cwd: Path) -> str:
    return _text(_git(cwd, "rev-parse", "--verify", "HEAD").stdout)


def status_paths(cwd: Path) -> list[str]:
    """未 commit の変更（untracked を含み、ignored を除く）。リネームは元と先の 2 件に分ける。

    index の stat を書き戻さない（--no-optional-locks）。ずれた worktree を調べるときにも状態を変えない。
    """
    output = _git(
        cwd, "--no-optional-locks", "status", "--porcelain=v1", "-z", "--untracked-files=all", "--no-renames"
    ).stdout
    return sorted(os.fsdecode(entry[3:]) for entry in output.split(b"\x00") if entry)


def diff_paths(cwd: Path, base: str, commit: str) -> list[str]:
    output = _git(cwd, "diff", "--name-only", "-z", "--no-renames", base, commit, "--").stdout
    return sorted(os.fsdecode(entry) for entry in output.split(b"\x00") if entry)


def range_paths(cwd: Path, base: str, commit: str) -> list[str]:
    """base..commit の各 commit が追加・変更・削除したパスの和集合。後の commit で戻した変更も残る。"""
    output = _git(
        cwd, "log", "--format=", "--no-show-signature", "--name-only", "--no-renames", "-z", f"{base}..{commit}", "--"
    ).stdout
    return sorted({os.fsdecode(entry) for entry in output.split(b"\x00") if entry})


def added_paths(cwd: Path, revision: str, changed_files: Sequence[str]) -> list[str]:
    """changed_files のうち revision のツリーに非ディレクトリとして無いパス（新しく追跡するパス）を返す。"""
    if not changed_files:
        return []
    output = _git(
        cwd,
        "ls-tree",
        "-r",
        "-z",
        "--name-only",
        revision,
        "--",
        *[f":(literal){path}" for path in changed_files],
    ).stdout
    existing = {os.fsdecode(entry) for entry in output.split(b"\x00") if entry}
    return sorted(set(changed_files) - existing)


def merge_commits(cwd: Path, base: str, commit: str) -> list[str]:
    return _text(_git(cwd, "rev-list", "--merges", f"{base}..{commit}", "--").stdout).split()


def is_ancestor(cwd: Path, ancestor: str, commit: str) -> bool:
    result = _git(cwd, "merge-base", "--is-ancestor", ancestor, commit, check=False)
    if result.returncode not in {0, 1}:
        raise subprocess.CalledProcessError(result.returncode, "git merge-base")
    return result.returncode == 0


def check_feature(repository: Path, revision: str) -> None:
    """取り込み先の feature worktree: linked worktree の root で、HEAD が revision、未 commit の変更が無い。"""
    try:
        top = Path(_text(_git(repository, "rev-parse", "--show-toplevel").stdout)).resolve()
        git_dir = _text(_git(repository, "rev-parse", "--path-format=absolute", "--git-dir").stdout)
        common = _text(_git(repository, "rev-parse", "--path-format=absolute", "--git-common-dir").stdout)
        current = head(repository)
        dirty = status_paths(repository)
    except subprocess.SubprocessError, OSError:
        raise TaskInputError("repository is not a readable git checkout") from None
    if top != repository.resolve() or Path(git_dir).resolve() == Path(common).resolve():
        raise TaskInputError("repository must be the root of a linked feature worktree")
    if current != revision:
        raise TaskInputError("revision must be the current HEAD of the feature worktree")
    if dirty:
        raise TaskInputError("the feature worktree has uncommitted changes")


# --- 判定 ---------------------------------------------------------------------------------------------------------


def _attribution_mismatch(current: str, reported: str | None) -> str:
    if reported is None:
        return f"HEAD moved to {current} but commit is null"
    return f"commit {reported} is not the runner worktree HEAD {current}"


def _inspect_commit_range(request: TaskRequest, repository: Path, commit: str) -> tuple[list[str], list[str]]:
    """取り込む履歴は、最終 tree の差分だけでなく範囲のどの commit も照合する。"""
    revision = request.revision
    if not is_ancestor(repository, revision, commit):
        return [], [f"commit does not descend from revision {revision}"]
    changed = diff_paths(repository, revision, commit)
    # merge commit の差分は、親の選び方で担当の変更と base 側の変更が混ざる。
    merges = merge_commits(repository, revision, commit)
    if merges:
        return changed, [f"merge commits between revision and commit (only linear commits): {', '.join(merges)}"]
    return changed, _outside_allowed(request, range_paths(repository, revision, commit))


def _outside_allowed(request: TaskRequest, paths: Sequence[str]) -> list[str]:
    outside = [path for path in paths if not allowed(path, request.allowed_files)]
    return [f"changes outside allowed_files: {', '.join(outside)}"] if outside else []


def _inspect(request: TaskRequest, result: TaskResult, work: Path) -> Assessment:
    """取り込みの前の確認。runner の worktree を git で読み、報告を信用しない。"""
    reasons: list[str] = []
    current = head(work)
    leftovers = status_paths(work)
    changed: list[str] = []
    if result.commit is not None:
        if current != result.commit:
            reasons.append(_attribution_mismatch(current, result.commit))
        elif result.commit == request.revision:
            reasons.append("commit equals revision: nothing was committed")
        else:
            changed, range_errors = _inspect_commit_range(request, work, result.commit)
            reasons.extend(range_errors)
        if leftovers:
            reasons.append(f"uncommitted changes remain after the commit: {', '.join(leftovers)}")
    elif current != request.revision:
        reasons.append(_attribution_mismatch(current, None))
    elif not leftovers:
        return Assessment(verdict="no_changes", reasons=[], work_dir=str(work), result=result)
    else:
        changed = leftovers
        unreported = sorted(set(changed) - set(result.changed_files))
        missing = sorted(set(result.changed_files) - set(changed))
        if unreported or missing:
            reasons.append(
                f"changed_files does not match the uncommitted changes (unreported: {unreported}, missing: {missing})"
            )
        reasons.extend(_outside_allowed(request, changed))
    return Assessment(
        verdict="rejected" if reasons else "importable",
        reasons=reasons,
        work_dir=str(work),
        commit=result.commit,
        helper_commit=result.commit is None,
        changed_files=changed,
        result=result,
    )


def _is_worktree_root(work: Path) -> bool:
    # 試行の .git が無ければ Git は親を探す。親 checkout の HEAD を試行の成果にしない。
    top = Path(_text(_git(work, "rev-parse", "--show-toplevel").stdout)).resolve()
    return top == work.resolve()


def _candidates(request: TaskRequest, batch: BatchResult, *, attribution: Assessment | None = None) -> list[Attempt]:
    """形式の失敗、または最後の成功した試行の帰属の食い違いから候補を選ぶ。"""
    if len(batch.results) != 1:
        return []
    outcome = batch.results[0]
    if not outcome.attempts:
        return []
    last = outcome.attempts[-1]
    if outcome.state == "success":
        if attribution is None or attribution.result is None or not attribution.reasons:
            return []
        attempts, states = [last], frozenset({"success"})
    elif last.state in FORMAT_FAILURE_STATES:
        attempts, states = outcome.attempts, FORMAT_FAILURE_STATES
    else:
        return []

    candidates: list[Attempt] = []
    for attempt in attempts:
        work = attempt.work_dir
        if (
            attempt.state not in states
            or not attempt.stop_confirmed
            or attempt.sensitive_paths
            or attempt.exit_code != 0
            or work is None
        ):
            continue
        with contextlib.suppress(subprocess.SubprocessError, OSError):
            if not _is_worktree_root(work) or (current := head(work)) == request.revision:
                continue
            if attribution is not None and attribution.result is not None:
                mismatch = _attribution_mismatch(current, attribution.result.commit)
                if any(reason != mismatch for reason in attribution.reasons):
                    continue
            candidates.append(attempt)
    return candidates


def _precheck(request: TaskRequest, work: Path, commit: str) -> list[str]:
    """担当の結果とは独立に、指定した HEAD の変更範囲と worktree の状態を検査する。"""
    try:
        if not _is_worktree_root(work):
            return ["the path is not the runner worktree root"]
        result = TaskResult(
            status="DONE",
            commit=commit,
            changed_files=[],
            commands=[],
            concerns=[],
            incomplete=[],
            retained_paths=[],
        )
        return _inspect(request, result, work).reasons
    except subprocess.SubprocessError, OSError:
        return ["the runner worktree cannot be read with git"]


def _declaration_error(check: str, location: str, message: str) -> dict[str, Any]:
    return {"check": check, "location": location, "message": message}


def _declaration_refused(check: str, location: str, message: str) -> tuple[bool, None, list[dict[str, Any]]]:
    return False, None, [_declaration_error(check, location, message)]


def _declared(
    request: TaskRequest, batch: BatchResult, attempt: Attempt
) -> tuple[bool, str | None, list[dict[str, Any]]]:
    """同じ試行の receipt から、組み立て直しても帰属や完了の申告を変えないことを確かめる。"""
    if attempt.state == "missing_result":
        return True, None, []
    if attempt.state != "invalid_result":
        return _declaration_refused(
            "terminal_text",
            "stdout",
            "the agent ended normally (exit 0) without a JSON result; the runner state is response_failed",
        )

    work = attempt.work_dir
    receipt = None
    if work is not None:
        with contextlib.suppress(OSError, ValueError):
            receipt = read_receipt(work.parent / "receipt.json")
    if receipt is None or work is None:
        return _declaration_refused("receipt_missing", "receipt.json", "the receipt is missing or unreadable")
    outcome = batch.results[0]
    if (receipt.run_id, receipt.request_id, receipt.agent_id, receipt.role) != (
        batch.run_id,
        outcome.request_id,
        attempt.agent_id,
        outcome.role,
    ):
        return _declaration_refused("receipt_mismatch", "receipt.json", "the receipt does not match the attempt")
    payload = receipt.payload
    if receipt.status != "success" or not isinstance(payload, dict):
        return _declaration_refused(
            "receipt_status", "receipt.json", "the receipt must report success with an object payload"
        )

    errors: list[dict[str, Any]] = []
    status = payload.get("status")
    if "status" in payload and status not in ("DONE", "DONE_WITH_CONCERNS"):
        errors.append(
            _declaration_error("payload_status", "payload.status", "the payload status does not report completion")
        )
    if "commit" in payload:
        value = payload["commit"]
        resolved, current = None, None
        if isinstance(value, str) and re.fullmatch(r"[0-9a-f]{4,64}", value):
            with contextlib.suppress(subprocess.SubprocessError, OSError):
                parsed = _git(work, "rev-parse", "--verify", "--quiet", f"{value}^{{commit}}", check=False)
                sha = _text(parsed.stdout)
                # rev-parse は同じ形の ref 名も解決する。短い SHA は object の接頭辞としても一意であることを確かめる。
                if parsed.returncode == 0 and sha.startswith(value):
                    if value == sha or _text(_git(work, "rev-parse", f"--disambiguate={value}").stdout) == sha:
                        resolved, current = sha, head(work)
        if resolved is None or current is None:
            errors.append(
                _declaration_error("commit_unresolved", "payload.commit", "the reported commit cannot be resolved")
            )
        elif resolved != current:
            errors.append(
                _declaration_error("commit_other", "payload.commit", "the reported commit is not the attempt HEAD")
            )
    return (False, None, errors) if errors else (True, cast(str | None, status), [])


def _raw_sha256(path: Path | None) -> str | None:
    if path is not None:
        with contextlib.suppress(OSError):
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            with os.fdopen(fd, "rb") as stream:
                if stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                    return hashlib.file_digest(stream, "sha256").hexdigest()
    return None


def _reconstruct(request: TaskRequest, attempt: Attempt, work: Path, commit: str, status: str | None) -> Assessment:
    raw_output = str(attempt.stdout_path) if attempt.stdout_path is not None else None
    result = TaskResult(
        status=cast(Status, status or "DONE_WITH_CONCERNS"),
        commit=commit,
        changed_files=diff_paths(work, request.revision, commit),
        commands=[],
        concerns=[
            f"reconstructed by implement_task.py from the runner worktree (runner state: {attempt.state}); "
            f"the agent did not return a usable TaskResult. The raw output is at {raw_output}."
        ],
        incomplete=[],
        retained_paths=[],
    )
    assessment = _inspect(request, result, work)
    assessment.reconstruction = {
        "agent_id": attempt.agent_id,
        "work_dir": str(work),
        "commit": commit,
        "source_state": attempt.state,
        "raw_output": raw_output,
        "raw_sha256": _raw_sha256(attempt.stdout_path),
        "fields": [
            {
                "field": "status",
                "value": result.status,
                "basis": "receipt.json の完了の申告" if status is not None else "担当が完了を報告していない",
            },
            {"field": "commit", "value": commit, "basis": "runner worktree HEAD"},
            {"field": "changed_files", "value": result.changed_files, "basis": "git diff --name-only revision HEAD"},
            {"field": "commands", "value": [], "basis": "実行の根拠が無い"},
            {"field": "concerns", "value": result.concerns, "basis": "helper が書いた組み立て直しの事実"},
        ],
        "recheck": {"verdict": assessment.verdict, "reasons": assessment.reasons},
    }
    return assessment


def _checked_candidates(
    request: TaskRequest, batch: BatchResult, assessment: Assessment
) -> list[tuple[Attempt, Path, str]]:
    if _blocked(batch):
        return []
    attribution = assessment if assessment.verdict == "rejected" else None
    checked: list[tuple[Attempt, Path, str]] = []
    for attempt in _candidates(request, batch, attribution=attribution):
        work = attempt.work_dir
        assert work is not None
        try:
            commit = head(work)
        except subprocess.SubprocessError, OSError:
            assessment.reasons.append(f"pre-check of {work}: the runner worktree cannot be read with git")
            continue
        reasons = _precheck(request, work, commit)
        if reasons:
            assessment.reasons.extend(f"pre-check of {work}: {reason}" for reason in reasons)
        else:
            checked.append((attempt, work, commit))
    return checked


def _commit_entry(attempt: Attempt, work: Path, commit: str) -> dict[str, str]:
    return {"kind": "commit", "path": str(work), "agent_id": attempt.agent_id, "commit": commit}


def _rejection(
    request: TaskRequest,
    batch: BatchResult,
    kept: list[tuple[Attempt, Path, str]],
    errors: list[dict[str, Any]],
    *,
    reported_commits: Sequence[dict[str, str]] = (),
) -> dict[str, Any]:
    raw_entries: list[dict[str, str | None]] = []
    for attempt, _, _ in kept:
        raw = attempt.stdout_path
        if raw is not None:
            raw_entries.append({"kind": "raw_output", "path": str(raw), "sha256": _raw_sha256(raw)})
    return {
        "scope": "recovery_required",
        "target": {
            "kind": "attempt",
            "revision": request.revision,
            "attempts": [
                {"path": str(work), "agent_id": attempt.agent_id, "commit": commit} for attempt, work, commit in kept
            ],
        },
        "errors": errors,
        "preserved": [*raw_entries, *(_commit_entry(*item) for item in kept), *reported_commits],
        "next_operations": [
            {
                "operation": f"implement_task.py resubmit --run-dir {shlex.quote(str(batch.artifact_dir))} "
                f"--attempt {shlex.quote(str(work))} --output-dir <new RUN_DIR>",
                "when": "recovery.retry is true and within the (d) retry limit; before cleanup of this RUN_DIR",
                "effect": f"ask {attempt.agent_id} only to resubmit its result for commit {commit}",
            }
            for attempt, work, commit in reversed(kept)
        ],
        "history": [],
    }


def _assess_format_failure(request: TaskRequest, batch: BatchResult, failed: Assessment) -> Assessment:
    kept = _checked_candidates(request, batch, failed)
    errors: list[dict[str, Any]] = []
    for attempt, work, commit in kept:
        can_reconstruct, status, declarations = _declared(request, batch, attempt)
        if len(kept) == 1 and can_reconstruct:
            try:
                return _reconstruct(request, attempt, work, commit, status)
            except subprocess.SubprocessError, OSError:
                failed.reasons.append(f"pre-check of {work}: the runner worktree cannot be read with git")
                return failed
        errors.extend({**error, "attempt": str(work), "state": attempt.state} for error in declarations)
    if len(kept) > 1:
        errors.append(_declaration_error("multiple_candidates", "attempts", f"{len(kept)} attempts passed pre-check"))
    if kept:
        failed.rejection = _rejection(request, batch, kept, errors)
    return failed


def _assess_attribution(request: TaskRequest, batch: BatchResult, rejected: Assessment) -> Assessment:
    kept = _checked_candidates(request, batch, rejected)
    if len(kept) != 1:
        return rejected
    attempt, work, commit = kept[0]
    reported = rejected.commit
    reported_commits: list[dict[str, str]] = []
    if reported is None:
        error = _declaration_error("attribution_missing", "commit", rejected.reasons[0])
    else:
        parsed = _git(work, "rev-parse", "--verify", "--quiet", f"{reported}^{{commit}}", check=False)
        if parsed.returncode != 0:
            error = _declaration_error("attribution_unresolved", "commit", rejected.reasons[0])
        else:
            resolved = _text(parsed.stdout)
            in_range = is_ancestor(work, resolved, commit) and not is_ancestor(work, resolved, request.revision)
            error = _declaration_error("attribution_other_commit", "commit", rejected.reasons[0])
            error["actual"] = "in revision..HEAD" if in_range else "outside revision..HEAD"
            reported_commits.append(_commit_entry(attempt, work, resolved))
    error.update(expected=commit, reported=reported)
    rejected.rejection = _rejection(request, batch, kept, [error], reported_commits=reported_commits)
    return rejected


def assess(request: TaskRequest, batch: BatchResult) -> Assessment:
    """runner の結果と試行の worktree の今の状態から、取り込めるかを決める。"""
    attempts = [attempt for outcome in batch.results for attempt in outcome.attempts]
    unstopped = [attempt.agent_id for attempt in attempts if not attempt.stop_confirmed]
    if unstopped:
        return Assessment(
            verdict="failed",
            reasons=[f"stop_unconfirmed: attempts of {', '.join(unstopped)}; their areas are retained"],
        )
    if len(batch.results) != 1:
        return Assessment(verdict="failed", reasons=["runner returned an unexpected number of results"])
    outcome = batch.results[0]
    if outcome.state != "success" or not outcome.attempts:
        exhausted = "; fallback exhausted" if outcome.fallback_exhausted else ""
        failed = Assessment(verdict="failed", reasons=[f"runner: {outcome.state}{exhausted}"])
        return _assess_format_failure(request, batch, failed)
    attempt = outcome.attempts[-1]
    work_dir = str(attempt.work_dir) if attempt.work_dir is not None else None
    # run では runner が is_task_result で検査済み。accept が記録を読み直してやり直すときの防御として残す
    try:
        result = TaskResult.model_validate(attempt.payload)
    except ValidationError as error:
        return Assessment(verdict="rejected", reasons=[f"invalid_result: {_fields(error)}"], work_dir=work_dir)
    if batch.outside_changes:
        return Assessment(
            verdict="rejected",
            reasons=[f"outside_changes: {', '.join(batch.outside_changes)}"],
            work_dir=work_dir,
            result=result,
        )
    if result.status in RETRY_STATUSES:
        return Assessment(verdict="retry", reasons=[f"status: {result.status}"], work_dir=work_dir, result=result)
    if attempt.work_dir is None:
        return Assessment(verdict="rejected", reasons=["the successful attempt has no worktree"], result=result)
    try:
        inspected = _inspect(request, result, attempt.work_dir)
    except subprocess.SubprocessError, OSError:
        return Assessment(
            verdict="rejected",
            reasons=["the runner worktree cannot be read with git"],
            work_dir=work_dir,
            result=result,
        )
    if inspected.verdict == "rejected":
        try:
            return _assess_attribution(request, batch, inspected)
        except subprocess.SubprocessError, OSError:
            inspected.reasons.append(f"pre-check of {work_dir}: the runner worktree cannot be read with git")
    return inspected


@cache
def agents_tmp_root() -> Path | None:
    """この helper を置くリポジトリの main worktree から、判定に使う root を求める。"""
    try:
        main_root: Path = agent_tmp.resolve_main_root(ROOT)
        return Path(os.path.realpath(main_root / "tmp/agents"))
    except agent_tmp.AgentTmpError, OSError, subprocess.SubprocessError:
        return None


def retained_outside_agents_tmp(batch: BatchResult) -> list[str]:
    """停止を確認した試行から、tmp/agents の下にあると確かめられない申告を返す。"""
    reported_paths: list[str] = []
    for outcome in batch.results:
        for attempt in outcome.attempts:
            if not attempt.stop_confirmed or attempt.payload is None:
                continue
            try:
                result = TaskResult.model_validate(attempt.payload)
            except ValidationError:
                continue
            reported_paths.extend(result.retained_paths)

    if not reported_paths:
        return []
    root = agents_tmp_root()
    if root is None:
        return reported_paths

    outside: list[str] = []
    for reported in reported_paths:
        if os.path.isabs(reported):
            try:
                resolved = Path(os.path.realpath(reported, strict=os.path.ALLOW_MISSING))
            except ValueError, OSError:
                pass
            else:
                if resolved != root and resolved.is_relative_to(root):
                    continue
        outside.append(reported)
    return outside


def summarize(
    assignment: Assignment, batch: BatchResult, assessment: Assessment, retained_outside: list[str]
) -> dict[str, Any]:
    outcome = batch.results[0] if len(batch.results) == 1 else None
    attempts = outcome.attempts if outcome is not None else []
    return {
        "verdict": assessment.verdict,
        "reasons": assessment.reasons,
        "assignment": assignment.model_dump(mode="json"),
        "requested_agent": outcome.requested_agent if outcome is not None else None,
        "actual_agent": outcome.actual_agent if outcome is not None else None,
        "identity": attempts[-1].identity.model_dump(mode="json") if attempts else None,
        "attempts": [
            {
                "agent_id": attempt.agent_id,
                "state": attempt.state,
                "reported_state": attempt.reported_state,
                "collection_diagnostic": (
                    attempt.collection_diagnostic.model_dump(mode="json")
                    if attempt.collection_diagnostic is not None
                    else None
                ),
                "preparation_diagnostic": (
                    diagnostic.model_dump(mode="json")
                    if (diagnostic := valid_preparation_diagnostic(attempt.preparation_diagnostic)) is not None
                    else None
                ),
                "elapsed_seconds": attempt.elapsed_seconds,
                "stop_confirmed": attempt.stop_confirmed,
                "sensitive_paths": [str(path) for path in attempt.sensitive_paths],
                "exit_code": attempt.exit_code,
                "work_dir": str(attempt.work_dir) if attempt.work_dir is not None else None,
                "token_usage": (
                    attempt.token_usage.model_dump(mode="json") if attempt.token_usage is not None else None
                ),
            }
            for attempt in attempts
        ],
        "work_dir": assessment.work_dir,
        "commit": assessment.commit,
        "helper_commit": assessment.helper_commit,
        "changed_files": assessment.changed_files,
        "result": assessment.result.model_dump(mode="json") if assessment.result is not None else None,
        "reconstruction": assessment.reconstruction,
        "rejection": assessment.rejection,
        "retained_outside_agents_tmp": retained_outside,
        "outside_changes": batch.outside_changes,
        "unprotected_changes": batch.unprotected_changes,
        "elapsed_seconds": batch.elapsed_seconds,
        "artifact_dir": str(batch.artifact_dir),
    }


def _blockers(batch: BatchResult, *, all_states: bool = True) -> set[str]:
    result_states, attempt_states = _RESULT_STATE_BLOCKERS, _ATTEMPT_STATE_BLOCKERS
    if all_states:
        result_states = attempt_states = result_states | attempt_states
    found: set[str] = set()
    for outcome in batch.results:
        if outcome.state in result_states:
            found.add(outcome.state)
        for attempt in outcome.attempts:
            if not attempt.stop_confirmed:
                found.add("stop_unconfirmed")
            if attempt.sensitive_paths:
                found.add("sensitive_paths")
            if attempt.state in attempt_states:
                found.add(attempt.state)
    if batch.outside_changes:
        found.add("outside_changes")
    return found


def _blocked(batch: BatchResult) -> bool:
    return bool(_blockers(batch))


def recovery_of(batch: BatchResult, assessment: Assessment, *, pinned: bool) -> dict[str, Any]:
    """再依頼（retry）と引き取り（takeover）の可否と、許可しなかった理由を返す。"""
    found = _blockers(batch, all_states=False)
    if pinned:
        found.add("pinned")
    blockers = [name for name in RECOVERY_BLOCKERS if name in found]
    verdict_denial = [] if assessment.verdict in RECOVERABLE_VERDICTS else ["verdict"]
    denied_by = {
        "retry": [*verdict_denial, *(name for name in blockers if name != "pinned")],
        "takeover": [*verdict_denial, *(name for name in blockers if name != "unsupported")],
    }
    return {
        "retry": not denied_by["retry"],
        "takeover": not denied_by["takeover"],
        "blockers": blockers,
        "denied_by": denied_by,
    }


def pending_path(run_dir: Path) -> Path:
    return run_dir.with_name(run_dir.name + ".pending.json")


def _link_new_json(path: Path, model: BaseModel) -> None:
    """同じディレクトリの一時ファイルに書き終えてから、既存のファイルを上書きせずに公開する。"""
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=path.parent, prefix=f".{path.name}.", delete_on_close=False
    ) as temporary:
        temporary.write(model.model_dump_json())
        temporary.flush()
        os.fsync(temporary.fileno())
        os.link(temporary.name, path)


def _write_pending(path: Path, pending: PendingRequest) -> None:
    try:
        _link_new_json(path, pending)
    except FileExistsError:
        raise TaskInputError("the output directory name is already used by a pending request") from None


def _require_stopped_session(output_dir: Path) -> None:
    """前の依頼が停止したと確かめられない間は、次の担当を起動しない。"""
    pending = pending_path(output_dir)
    unfinished: list[str] = []
    for path in sorted(output_dir.parent.iterdir()):
        if path.is_dir(follow_symlinks=False):
            task = path / "task.json"
            try:
                task.lstat()
            except FileNotFoundError:
                continue  # start.json だけの自己実装など、runner の記録が無いディレクトリ。
            except OSError:
                unfinished.append(str(task))
                continue
            try:
                batch = load_record(path).batch
                if any(not attempt.stop_confirmed for outcome in batch.results for attempt in outcome.attempts):
                    unfinished.append(str(task))
            except OSError, TaskInputError:
                unfinished.append(str(task))
        elif path.name.endswith(".pending.json") and path != pending:
            unfinished.append(str(path))
        elif path.name.endswith(".record.json"):
            try:
                if not stat.S_ISREG(path.lstat().st_mode):
                    unfinished.append(str(path))
                    continue
                record = TaskRecord.model_validate_json(path.read_bytes())
                if any(item["reason"].startswith("stop not confirmed") for item in record.cleanup.retained):
                    unfinished.append(str(path))
            except OSError, ValidationError, KeyError:
                unfinished.append(str(path))
    if unfinished:
        raise UnfinishedRequests(unfinished)


def run(
    config: Config,
    request: TaskRequest,
    output_dir: Path,
    *,
    adapter_loader: Callable[[str], Adapter] = load_adapter,
    pinned: bool = False,
) -> dict[str, Any]:
    """Task 1 つを runner で依頼し（concurrency 1）、判定と記録を output_dir/task.json に残す。"""
    return _launch(
        project(config),
        request,
        output_dir,
        compose_prompt(request),
        adapter_loader=adapter_loader,
        pinned=pinned,
        extra_record={},
    )


def _launch(
    selected_config: Config,
    request: TaskRequest,
    output_dir: Path,
    prompt: str,
    *,
    adapter_loader: Callable[[str], Adapter],
    pinned: bool,
    extra_record: dict[str, Any],
) -> dict[str, Any]:
    assignment = assignment_of(selected_config)
    if assignment.agents == ["self"]:
        raise TaskInputError("issue.implement is self: the controller implements the Task itself (no runner launch)")
    repository = Path(request.repository)
    check_feature(repository, request.revision)
    if request.branch is not None:
        current = _git(repository, "symbolic-ref", "-q", "HEAD", check=False)
        if current.returncode != 0 or _text(current.stdout) != f"refs/heads/{request.branch}":
            raise TaskInputError("branch must be the current branch of the feature worktree")
    if output_dir.exists() or output_dir.is_symlink():
        raise TaskInputError("output directory must be new")
    if task_record_path(output_dir).exists() or task_record_path(output_dir).is_symlink():
        raise TaskInputError("the output directory name is already used by a task record")
    require_auditable_checkouts(repository)
    _require_stopped_session(output_dir)
    write_exceptions = implement_write_exceptions(repository)
    owner = liveness.current_stamp()
    pending = pending_path(output_dir)
    _write_pending(
        pending,
        PendingRequest(
            schema_version=1,
            task=request.task,
            repository=request.repository,
            revision=request.revision,
            branch=request.branch,
            owner=owner,
        ),
    )
    try:
        try:
            batch = run_workflow(
                selected_config,
                WORKFLOW,
                prompt,
                repository,
                revision=request.revision,
                concurrency=1,
                output_dir=output_dir,
                adapter_loader=adapter_loader,
                payload_check=is_task_result,
                write_exceptions=write_exceptions,
            )
        except BaseException:
            stamp = None
            with contextlib.suppress(OSError, ValueError):
                stamp = liveness.read_run_stamp(output_dir)
            if stamp is None or stamp.owner != owner:
                pending.unlink(missing_ok=True)
            raise
        assessment = assess(request, batch)
        retained_outside = retained_outside_agents_tmp(batch)
        recovery = recovery_of(batch, assessment, pinned=pinned)
        record = {
            "request": request.model_dump(mode="json"),
            "assignment": assignment.model_dump(mode="json"),
            "batch": batch.model_dump(mode="json"),
            "assessment": assessment.model_dump(mode="json"),
            "retained_outside_agents_tmp": retained_outside,
            "pinned": pinned,
            "recovery": recovery,
            **extra_record,
        }
        _write_json_atomic(batch.artifact_dir / "task.json", record)
        pending.unlink(missing_ok=True)
        summary = summarize(assignment, batch, assessment, retained_outside)
        summary["recovery"] = recovery
        return summary
    except Exception as error:
        raise LaunchFailed(failure_reason(error)) from error


def _resubmission_prompt(
    request: TaskRequest, rejection: dict[str, Any], attempt: Path, agent_id: str, commit: str
) -> str:
    errors = json.dumps(rejection["errors"], ensure_ascii=False, indent=2)
    prefix = [
        f"RESULT RESUBMISSION. A previous attempt of this Task by you ({agent_id}) committed {commit} "
        f"(worktree {attempt}) but its result could not be accepted:",
        errors,
        f"Do not redo the work. If {commit} is your work for this Task, run `git merge --ff-only {commit}` "
        "in this worktree, run the related tests and static checks, and return only the JSON object below with "
        f"commit set to the full SHA of HEAD. If you cannot confirm that {commit} is your work, or something "
        "is missing, do not redo the work: return status NEEDS_CONTEXT and explain why in incomplete.",
    ]
    for entry in rejection["preserved"]:
        if entry["kind"] == "commit" and entry["path"] == str(attempt) and entry["commit"] != commit:
            other = entry["commit"]
            prefix.append(
                f"Choose which commit is your result: attempt HEAD {commit} or previously reported commit {other}; "
                f"if you confirm {other}, fast-forward to that commit and report it as HEAD."
            )
        elif entry["kind"] == "raw_output" and Path(entry["path"]).parent == attempt.parent:
            prefix.append(f"The original output is recorded at {entry['path']}.")
    return "\n".join([*prefix, "", compose_prompt(request, include_red=False)])


def resubmit(
    config: Config,
    run_dir: Path,
    attempt: Path,
    output_dir: Path,
    *,
    adapter_loader: Callable[[str], Adapter] = load_adapter,
) -> dict[str, Any]:
    run_dir, attempt = run_dir.absolute(), attempt.absolute()
    record = load_record(run_dir)
    rejection = record.assessment.rejection
    if rejection is None:
        raise TaskInputError("the run has no rejection to resubmit")
    candidate = next((entry for entry in rejection["target"]["attempts"] if entry["path"] == str(attempt)), None)
    if candidate is None:
        raise TaskInputError("the attempt is not a resubmission candidate")
    commit, agent_id = candidate["commit"], candidate["agent_id"]
    if not isinstance(commit, str) or not SHA.fullmatch(commit) or _precheck(record.request, attempt, commit):
        raise TaskInputError("the attempt is unavailable or no longer passes pre-check at the recorded commit")
    if agent_id not in record.assignment.agents + record.assignment.fallback or agent_id not in config.agents:
        raise TaskInputError("the attempt's agent is not in the recorded assignment")
    selected = project(config)
    selected.workflows[WORKFLOW].assignments[ROLE] = Assignment(agents=[agent_id])
    return _launch(
        validate_config(selected, WORKFLOW),
        record.request,
        output_dir,
        _resubmission_prompt(record.request, rejection, attempt, agent_id, commit),
        adapter_loader=adapter_loader,
        pinned=bool(record.pinned),
        extra_record={"resubmission_of": {"run_dir": str(run_dir), "attempt": str(attempt), "commit": commit}},
    )


def _fields(error: ValidationError) -> str:
    """検査に失敗した項目の位置だけ（値は出さない）。"""
    locations = {
        ".".join(str(part) for part in detail["loc"]) or "(root)"
        for detail in error.errors(include_url=False, include_input=False)
    }
    return ", ".join(sorted(locations))


def read_request(path: Path) -> TaskRequest:
    try:
        return TaskRequest.model_validate_json(path.read_bytes())
    except ValidationError as error:
        raise TaskInputError(f"invalid request: {_fields(error)}") from None


# --- 取り込みと後片付け -------------------------------------------------------------------------------------------


class AcceptRefused(TaskInputError):
    """取り込みの前の確認に反したので取り込まない（終了コード 1）。

    feature worktree の作業ツリー・index は変えていない。隔離の途中で HEAD を detached にし、
    branch を動かしたことがある（isolation に記録）。
    """

    def __init__(
        self, message: str, *, isolation: dict[str, Any] | None = None, red: dict[str, Any] | None = None
    ) -> None:
        super().__init__(message)
        self.isolation = isolation
        self.red = red


class AcceptedRecord(_Strict):
    """accept が取り込みを完了した結果。"""

    state: Literal["accepted"]
    commit: str
    helper_commit: bool
    changed_files: list[str]
    worktree: str | None = None
    isolation: dict[str, Any] | None = None
    red: dict[str, Any] | None = None

    @field_validator("commit")
    @classmethod
    def _commit(cls, value: str) -> str:
        return _sha(value)


class RefusedRecord(_Strict):
    """accept が取り込みを拒否した結果。未実行（accept.json なし）と区別する。"""

    state: Literal["refused"]
    reason: str
    worktree: str | None = None
    isolation: dict[str, Any] | None = None
    red: dict[str, Any] | None = None


AcceptResult = Annotated[AcceptedRecord | RefusedRecord, Field(discriminator="state")]
_ACCEPT_FILE = TypeAdapter[AcceptResult](AcceptResult)


class ImportIntent(_Strict):
    """merge の直前に記録する、取り込み元と取り込み先。"""

    schema_version: Literal[1]
    revision: str
    branch: str | None
    work_dir: str
    commit: str
    helper_commit: bool
    changed_files: list[str]
    target: str
    target_ref: str | None
    common_dir: str
    isolation: dict[str, Any] | None
    red: dict[str, Any] | None = None

    @field_validator("revision", "commit")
    @classmethod
    def _commit_hash(cls, value: str) -> str:
        return _sha(value)

    @field_validator("work_dir", "target", "common_dir")
    @classmethod
    def _absolute(cls, value: str) -> str:
        if not Path(value).is_absolute():
            raise ValueError("worktree and common directory paths must be absolute")
        return value

    def accepted_record(self) -> AcceptedRecord:
        return AcceptedRecord(
            state="accepted",
            commit=self.commit,
            helper_commit=self.helper_commit,
            changed_files=self.changed_files,
            worktree=self.target,
            isolation=self.isolation,
            red=self.red,
        )


@dataclass(frozen=True)
class ImportCheck:
    state: Literal["imported", "absent", "unknown"]
    accepted: AcceptedRecord | None = None
    reason: str | None = None


class PreservedCommit(_Strict):
    """preserve または cleanup が ref に残した、試行の commit。"""

    path: str
    commit: str
    ref: str

    @field_validator("commit")
    @classmethod
    def _commit(cls, value: str) -> str:
        return _sha(value)


class CleanupRecord(_Strict):
    """片付けと保全の結果（外した・残したパスと ref に残した commit）。"""

    removed_worktrees: list[str]
    retained: list[dict[str, str]]
    # この項目の無い既存の記録も読める
    preserved_commits: list[PreservedCommit] = Field(default_factory=list[PreservedCommit])


class TaskRecord(_Strict):
    """RUN_DIR の兄弟に残す Task の依頼記録。prompt 全文や生ログは複製しない。"""

    schema_version: Literal[1]
    task: str
    run_dir: str
    revision: str
    summary: dict[str, Any]
    accept: AcceptResult | None
    cleanup: CleanupRecord

    @field_validator("run_dir")
    @classmethod
    def _run_dir(cls, value: str) -> str:
        if not Path(value).is_absolute():
            raise ValueError("run_dir must be absolute")
        return value

    @field_validator("revision")
    @classmethod
    def _revision(cls, value: str) -> str:
        return _sha(value)


def task_record_path(run_dir: Path) -> Path:
    """RUN_DIR の兄弟に置く Task 記録のパス。"""
    return run_dir.with_name(run_dir.name + ".record.json")


# --- 採用した SHA（Spec 4.4） -------------------------------------------------------------------------------------


def _session_task_records(session: Path) -> list[TaskRecord]:
    """実装セッションの直下にある TASK_RECORD（RUN_DIR の兄弟）。読めない記録は ValueError。

    採用した SHA の計算に使う記録が壊れていると、たどれる途中より古い SHA を採用して、
    この run が取り込んだ commit を外部の commit として PR から外してしまうので、読み飛ばさない。
    """
    physical = session.resolve()
    records: list[TaskRecord] = []
    for path in sorted(session.glob("*.record.json")):
        if path.is_symlink() or not path.is_file():
            continue
        try:
            record = TaskRecord.model_validate_json(path.read_bytes())
        except OSError, ValidationError:
            raise ValueError("a task record of the implement session could not be read") from None
        if Path(record.run_dir).parent.resolve() != physical:
            continue
        records.append(record)
    return records


def _read_session_plan(session: Path) -> dict[str, Any]:
    try:
        plan: object = json.loads((session / "plan.json").read_text(encoding="utf-8"))
    except OSError, ValueError:
        raise ValueError("plan.json could not be read") from None
    if not isinstance(plan, dict):
        raise ValueError("plan.json is not an object")
    return cast(dict[str, Any], plan)


def adopted_from_session(session: Path) -> tuple[str, str, Path]:
    """実装セッションの採用した SHA（Spec 4.4 の PR の作成前）と branch・worktree。

    plan.json の base（最初の採用した SHA）から、同じセッションの accepted の TASK_RECORD を
    revision → commit の順にたどった先端を返す。plan.json が読めない・base が無い・同じ revision の
    accepted が 2 つ以上・連鎖が輪になっているときは ValueError（呼び出し側は何も動かさない）。
    """
    data = _read_session_plan(session)
    base = data.get("base")
    if not isinstance(base, str) or SHA.fullmatch(base) is None:
        raise ValueError("plan.json must have base (the first adopted SHA); use --adopted instead")
    branch, worktree = data.get("branch"), data.get("worktree")
    if not isinstance(branch, str) or not isinstance(worktree, str) or not Path(worktree).is_absolute():
        raise ValueError("plan.json must have branch and an absolute worktree")
    by_revision: dict[str, list[str]] = {}
    for record in _session_task_records(session):
        if isinstance(record.accept, AcceptedRecord):
            by_revision.setdefault(record.revision, []).append(record.accept.commit)
    adopted = base
    seen = {base}
    while (commits := by_revision.get(adopted)) is not None:
        if len(commits) > 1:
            raise ValueError("more than one accepted task record has the same revision")
        adopted = commits[0]
        if adopted in seen:
            raise ValueError("the accepted task records do not form a linear chain")
        seen.add(adopted)
    return adopted, branch, Path(worktree)


def _write_json_atomic(path: Path, payload: object) -> None:
    """同じディレクトリの一意な一時ファイルに書いてから置き換える。失敗したら元のファイルを残す。"""
    descriptor, temporary = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    temp = Path(temporary)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            stream.write(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            temp.unlink()
        raise


def load_record(run_dir: Path) -> RunFile:
    path = run_dir / "task.json"
    if run_dir.is_symlink() or not run_dir.is_dir() or path.is_symlink() or not path.is_file():
        raise TaskInputError("run directory must be a real directory with task.json written by run")
    try:
        return RunFile.model_validate_json(path.read_bytes())
    except ValidationError:
        raise TaskInputError("task.json is not a record written by run") from None


def _load_accept(run_dir: Path) -> AcceptResult | None:
    path = run_dir / "accept.json"
    if not path.exists() and not path.is_symlink():
        return None
    if path.is_symlink() or not path.is_file():
        raise TaskInputError("accept.json must be a regular file written by accept")
    try:
        return _ACCEPT_FILE.validate_json(path.read_bytes())
    except ValidationError:
        raise TaskInputError("accept.json is not a record written by accept") from None


def _write_accept(run_dir: Path, accepted: AcceptedRecord | RefusedRecord) -> dict[str, Any]:
    value = accepted.model_dump(mode="json")
    _write_json_atomic(run_dir / "accept.json", value)
    return value


def _write_import_intent(run_dir: Path, intent: ImportIntent) -> None:
    _write_json_atomic(run_dir / "import-intent.json", intent.model_dump(mode="json"))


def _prepare_import(
    run_dir: Path,
    request: TaskRequest,
    assessment: Assessment,
    *,
    commit: str,
    target: Path,
    isolation: dict[str, Any] | None,
    red: dict[str, Any],
) -> ImportIntent:
    symbolic = _git(target, "symbolic-ref", "-q", "HEAD", check=False)
    if symbolic.returncode not in {0, 1}:
        raise TaskInputError("the import target's symbolic HEAD could not be read")
    target_ref = _text(symbolic.stdout) if symbolic.returncode == 0 else None
    if request.branch is not None and target_ref != f"refs/heads/{request.branch}":
        raise TaskInputError("the import target no longer has the requested branch checked out")
    try:
        common_dir = git_common_dir(target)
    except WorkspaceError:
        raise TaskInputError("the import target's Git common directory could not be read") from None
    assert assessment.work_dir is not None
    intent = ImportIntent(
        schema_version=1,
        revision=request.revision,
        branch=request.branch,
        work_dir=assessment.work_dir,
        commit=commit,
        helper_commit=assessment.helper_commit,
        changed_files=assessment.changed_files,
        target=str(target.absolute()),
        target_ref=target_ref,
        common_dir=str(common_dir),
        isolation=isolation,
        red=red,
    )
    _write_import_intent(run_dir, intent)
    return intent


def _rollback_helper_commit(work: Path, revision: str, commit: str) -> None:
    # 同じ RUN_DIR で accept をやり直せるよう、ステージ済みの変更を残して helper の commit だけ戻す。
    with contextlib.suppress(subprocess.SubprocessError, OSError):
        if head(work) == commit:
            _git(work, "reset", "-q", "--soft", revision)


def _prepare_import_or_rollback(
    run_dir: Path,
    request: TaskRequest,
    assessment: Assessment,
    *,
    work: Path,
    commit: str,
    target: Path,
    isolation: dict[str, Any] | None,
    red: dict[str, Any],
) -> ImportIntent:
    try:
        return _prepare_import(
            run_dir, request, assessment, commit=commit, target=target, isolation=isolation, red=red
        )
    except OSError:
        if assessment.helper_commit:
            _rollback_helper_commit(work, request.revision, commit)
        raise


def _check_import(run_dir: Path, request: TaskRequest) -> ImportCheck | None:
    """前回の merge の記録を、取り込み先の ref または detached HEAD と照合する。"""
    path = run_dir / "import-intent.json"
    try:
        try:
            mode = path.lstat().st_mode
        except FileNotFoundError:
            return None
        if not stat.S_ISREG(mode):
            return ImportCheck("unknown", reason="import-intent.json is not a regular file")
        intent = ImportIntent.model_validate_json(path.read_bytes())
    except OSError, ValidationError:
        return ImportCheck("unknown", reason="import-intent.json could not be read as an import record")
    if (intent.revision, intent.branch) != (request.revision, request.branch):
        return ImportCheck("unknown", reason="import-intent.json does not match the task revision and branch")

    common_dir, target = Path(intent.common_dir), Path(intent.target)
    for git_root in (target, Path(request.repository), Path(intent.work_dir)):
        try:
            if git_common_dir(git_root) == common_dir:
                break
        except OSError, ValueError, subprocess.SubprocessError, WorkspaceError:
            continue
    else:
        return ImportCheck("unknown", reason="no checkout matches the recorded Git common directory")

    target_ref = intent.target_ref
    try:
        if target_ref is None:
            target_path = target.resolve()
            if not _worktree_matches_repository(target, common_dir) or not any(
                entry.detached and not entry.prunable and entry.path.resolve() == target_path
                for entry in worktree_isolation.list_worktrees(git_root)
            ):
                return ImportCheck("unknown", reason="the recorded target is no longer a detached worktree")
            tip = head(target)
        else:
            try:
                tip = _text(_git(git_root, "show-ref", "--verify", "--hash", "--", target_ref).stdout)
            except subprocess.CalledProcessError:
                return ImportCheck("unknown", reason="the recorded target ref is missing or unreadable")

        if tip == intent.revision:
            return ImportCheck("absent")
        if tip != intent.commit and not is_ancestor(git_root, intent.commit, tip):
            if target_ref is None:
                return ImportCheck("unknown", reason="the detached target HEAD does not contain the recorded commit")
            return ImportCheck("absent")
        if target_ref is not None:
            target_path = target.resolve()
            if not any(
                entry.branch == target_ref and not entry.prunable and entry.path.resolve() == target_path
                for entry in worktree_isolation.list_worktrees(git_root)
            ):
                return ImportCheck("unknown", reason="the recorded ref is not checked out at the recorded target")
    except OSError, ValueError, subprocess.SubprocessError:
        return ImportCheck("unknown", reason="the recorded import could not be checked in Git")
    return ImportCheck("imported", accepted=intent.accepted_record())


_IMPORT_UNCONFIRMED = "cannot confirm whether the previous accept imported the task"


def _import_target(
    run_dir: Path,
    request: TaskRequest,
    work: Path,
    task_paths: Sequence[str],
    branch: str,
    added: Sequence[str],
) -> tuple[Path, dict[str, Any]]:
    """branch のある依頼の取り込み先。plan.json と branch を照合し、isolate（Spec 5.2）でずれを調べる。

    helper の commit の前に呼ぶ。ずれが無ければ今の worktree、ずれていれば外部の変更を残して隔離した
    新しい worktree を返す。
    隔離の失敗は AcceptRefused（.result を拒否の記録に入れる）。
    """
    plan_path = run_dir.parent / "plan.json"
    if plan_path.is_file():
        try:
            plan: object = json.loads(plan_path.read_text(encoding="utf-8"))
        except OSError, ValueError:
            raise AcceptRefused("plan.json could not be read") from None
        if not isinstance(plan, dict):
            raise AcceptRefused("plan.json is not an object")
        if cast(dict[str, Any], plan).get("branch") != branch:
            raise AcceptRefused("branch does not match plan.json")
    try:
        result = worktree_isolation.isolate(
            Path(request.repository),
            request.revision,
            branch,
            git_root=work,
            task_paths=task_paths,
            added_paths=added,
            implement_session=run_dir.parent,
        )
    except worktree_isolation.IsolationFailed as error:
        raise AcceptRefused("isolation failed", isolation=error.result) from None
    return Path(result["worktree"]), result


def accept(
    run_dir: Path,
    *,
    red: red_check.RedSpec | None = None,
    withdraw_red: bool = False,
    red_timeout_seconds: float = 1200.0,
) -> dict[str, Any]:
    """今の状態で判定をやり直し、RED の確認を通った importable な結果を --ff-only で取り込む。

    branch があれば、採用した SHA（revision）と今の worktree のずれを isolate で調べ、ずれていれば
    外部の変更を残して隔離した新しい worktree に取り込む。Task が新しく追跡するパスと重なる ignore されたファイルも
    ずれとして扱い、取り込みは ``--no-overwrite-ignore`` で ignore されたファイルを上書きしない（検査の後に置かれて
    取り込みが止まったときは、観測し直して隔離する）。plan.json の照合と隔離（branch が null なら
    check_feature）は helper の commit の前に行い、拒否の後のやり直しを assess と D の使い直しで続けられるようにする。
    取り込み済みで accept.json の保存だけが失敗していたら記録を復旧し、保存済みならやり直しを拒否する。
    """
    if red is not None and withdraw_red:
        raise TaskInputError("--red and --no-red cannot be used together")
    if not math.isfinite(red_timeout_seconds) or red_timeout_seconds <= 0:
        raise TaskInputError("--red-timeout-seconds must be finite and positive")
    record = load_record(run_dir)
    prior_accept = _load_accept(run_dir)
    if isinstance(prior_accept, AcceptedRecord):
        raise AcceptRefused("the task was already accepted")
    request, batch = record.request, record.batch
    checked = _check_import(run_dir, request)
    if checked is not None:
        if checked.state == "imported":
            assert checked.accepted is not None
            return {**_write_accept(run_dir, checked.accepted), "recovered": True}
        if checked.state == "unknown":
            raise TaskInputError(f"{_IMPORT_UNCONFIRMED}: {checked.reason}")
    red_record: dict[str, Any] | None = None
    try:
        prior = record.assessment.reconstruction
        if prior is not None:
            prior_work, prior_commit = prior.get("work_dir"), prior.get("commit")
            if not isinstance(prior_work, str) or not isinstance(prior_commit, str) or not SHA.fullmatch(prior_commit):
                raise AcceptRefused("not importable (reconstructed): invalid attempt or commit in task.json")
            try:
                current = head(Path(prior_work))
            except subprocess.SubprocessError, OSError:
                raise AcceptRefused("not importable (reconstructed): the attempt HEAD could not be read") from None
            if current != prior_commit:
                raise AcceptRefused(
                    f"not importable (reconstructed): the attempt HEAD moved from {prior_commit} to {current}"
                )
        assessment = assess(request, batch)
        if assessment.verdict != "importable" or assessment.work_dir is None:
            raise AcceptRefused(f"not importable ({assessment.verdict}): {'; '.join(assessment.reasons)}")
        if prior is not None:
            rechecked = assessment.reconstruction
            if rechecked is None or (rechecked["work_dir"], rechecked["commit"]) != (
                prior["work_dir"],
                prior["commit"],
            ):
                raise AcceptRefused(
                    "not importable (reconstructed): the same attempt and commit could not be confirmed"
                )
        if red is not None:
            spec, source = red, "accept"
        elif withdraw_red:
            spec, source = None, "withdrawn"
        else:
            spec, source = request.red, "request" if request.red is not None else "none"
        work = Path(assessment.work_dir)
        commit = assessment.commit
        tree = red_check.candidate_tree(work, request.revision, commit)
        red_result = red_check.verify(
            work, request.revision, tree, spec, source, run_dir, timeout_seconds=red_timeout_seconds
        )
        red_record = red_result.model_dump(mode="json")
        if red_result.state == "refused":
            raise AcceptRefused("red check refused: " + "; ".join(red_result.reasons), red=red_record)
        again = assess(request, batch)
        if (again.verdict, again.work_dir, again.commit, again.changed_files) != (
            assessment.verdict,
            assessment.work_dir,
            assessment.commit,
            assessment.changed_files,
        ):
            raise AcceptRefused("the attempt changed during the red check", red=red_record)

        isolation_result: dict[str, Any] | None = None
        try:
            # plan.json の照合と隔離（branch が null なら check_feature）を helper の commit の前に。
            # 後ろで拒否すると試行の worktree の HEAD が動き、やり直しが assess で rejected になる
            added = added_paths(work, request.revision, assessment.changed_files)
            task_paths: Sequence[str] = ()
            if request.branch is not None:
                # helper が commit する経路の task_paths は、後段の diff_paths の照合で commit の範囲と一致する
                task_paths = (
                    assessment.changed_files
                    if assessment.helper_commit
                    else range_paths(work, request.revision, cast(str, commit))
                )
                target, isolation_result = _import_target(run_dir, request, work, task_paths, request.branch, added)
                if not isolation_result.get("isolated"):
                    isolation_result = None
            else:
                target = Path(request.repository)
                try:
                    check_feature(target, request.revision)
                except TaskInputError as error:
                    raise AcceptRefused(str(error)) from None
            if assessment.helper_commit:
                _git(work, "add", "-A")
                staged = _git(work, "diff", "--cached", "--name-only", "-z", "--no-renames").stdout
                if sorted(os.fsdecode(entry) for entry in staged.split(b"\x00") if entry) != assessment.changed_files:
                    raise AcceptRefused("the staged paths differ from the checked changes")
                # hook は迂回しない。行頭の # を残すため、メッセージは空白の整理だけにする
                _git(work, "commit", "-q", "--cleanup=whitespace", "-m", request.commit_message)
                commit = head(work)
            assert commit is not None
            if red_check.candidate_tree(work, request.revision, commit) != tree:
                if assessment.helper_commit:
                    _rollback_helper_commit(work, request.revision, commit)
                raise AcceptRefused("red check: the commit tree differs from the verified tree", red=red_record)
            if assessment.helper_commit and diff_paths(work, request.revision, commit) != assessment.changed_files:
                raise AcceptRefused("the helper commit differs from the checked changes")
            intent = _prepare_import_or_rollback(
                run_dir,
                request,
                assessment,
                work=work,
                commit=commit,
                target=target,
                isolation=isolation_result,
                red=red_record,
            )
            try:
                _git(target, "merge", "--ff-only", "--no-overwrite-ignore", "-q", commit)
            except subprocess.CalledProcessError:
                if request.branch is None or isolation_result is not None or head(target) != request.revision:
                    raise
                target, isolation_result = _import_target(run_dir, request, work, task_paths, request.branch, added)
                if not isolation_result.get("isolated"):
                    isolation_result = None
                    raise
                intent = _prepare_import_or_rollback(
                    run_dir,
                    request,
                    assessment,
                    work=work,
                    commit=commit,
                    target=target,
                    isolation=isolation_result,
                    red=red_record,
                )
                _git(target, "merge", "--ff-only", "--no-overwrite-ignore", "-q", commit)
            if head(target) != commit:
                raise AcceptRefused("the feature worktree HEAD is not the imported commit after the merge")
        except subprocess.CalledProcessError as error:
            raise AcceptRefused(
                f"git {error.cmd[3] if len(error.cmd) > 3 else ''} failed".strip(), isolation=isolation_result
            ) from None
        except AcceptRefused as error:
            # isolate の後の失敗（helper の commit・D への取り込み）にも隔離の結果を記録する
            if error.isolation is None:
                error.isolation = isolation_result
            raise
    except AcceptRefused as error:
        if error.red is None:
            error.red = red_record
        _write_accept(
            run_dir, RefusedRecord(state="refused", reason=str(error), isolation=error.isolation, red=error.red)
        )
        raise
    return _write_accept(run_dir, intent.accepted_record())


def _registered_heads(repository: Path) -> dict[str, str | None]:
    """本体が消えた worktree も含め、登録されたパスと HEAD の対応を読む。"""
    return {str(entry.path): entry.head for entry in worktree_isolation.list_worktrees(repository)}


def _worktree_common_dir(work: Path) -> Path:
    """親の checkout ではなく、指定された worktree の共通ディレクトリを読む。"""
    if not _is_worktree_root(work):
        raise PreservationFailed("the git location is not a worktree root")
    return git_common_dir(work)


_ATTEMPT_REPOSITORY_MISMATCH = "the attempt is not a worktree of the repository"


def _worktree_matches_repository(work: Path, common_dir: Path, *, allow_missing: bool = False) -> bool:
    """本体があればリポジトリを照合する。本体が無い試行の保全には登録の HEAD を使える。"""
    try:
        work.lstat()
    except FileNotFoundError:
        return allow_missing
    except OSError, ValueError:
        return False
    try:
        return _worktree_common_dir(work) == common_dir
    except OSError, ValueError, subprocess.SubprocessError, WorkspaceError, PreservationFailed:
        return False


def _remove_worktree(repository: Path, worktree: Path) -> str | None:
    return remove_worktree(repository, worktree, env=_git_env())


@contextlib.contextmanager
def _lock_run_dir(run_dir: Path) -> Generator[None]:
    """worktree の登録解除と記録の書き込みが preserve と cleanup で重ならないようにする。"""
    try:
        fd = os.open(run_dir, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except OSError:
        raise TaskInputError("run directory must be a real directory") from None
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        # ロック待ちの間に、先に片付けた cleanup がディレクトリを消すことがある。
        try:
            current = run_dir.lstat()
        except OSError:
            raise TaskInputError("run directory is no longer available") from None
        if not os.path.samestat(current, os.fstat(fd)):
            raise TaskInputError("run directory changed while waiting for its lock")
        yield
    finally:
        os.close(fd)


# --- 引き取った Task の作業領域と記録 -----------------------------------------------------------------------------


class _SelfRun(_Strict):
    schema_version: Literal[1]
    revision: str
    branch: str
    created_at: str

    @field_validator("revision")
    @classmethod
    def _revision(cls, value: str) -> str:
        return _sha(value)


class _SelfStart(_SelfRun):
    worktree: str
    feature_worktree: str

    @field_validator("worktree", "feature_worktree")
    @classmethod
    def _absolute(cls, value: str) -> str:
        if not Path(value).is_absolute() or "\x00" in value:
            raise ValueError("worktree must be an absolute path without NUL")
        return value


class _SelfCheckResult(SelfCommand):
    log: str
    exit_code: int | None
    error: str | None


class _SelfImport(_SelfRun):
    base: str
    commit: str
    checks: list[_SelfCheckResult] = Field(min_length=1)

    @field_validator("base", "commit")
    @classmethod
    def _base_or_commit(cls, value: str) -> str:
        return _sha(value)

    @field_validator("checks")
    @classmethod
    def _passed(cls, value: list[_SelfCheckResult]) -> list[_SelfCheckResult]:
        if any(item.exit_code != 0 or item.error is not None for item in value):
            raise ValueError("import intent must contain only passing checks")
        return value

    def identity(self) -> tuple[str, str, str, str]:
        return self.revision, self.branch, self.base, self.commit


class _SelfWriteError(OSError):
    """取り込みの意図と Task 記録の書き込み失敗を区別し、やり直し先を伝える。"""

    def __init__(self, subject: str, error: OSError, worktree: Path) -> None:
        super().__init__(f"could not save {subject}: {type(error).__name__}")
        self.worktree = worktree


def _self_read[Model: _Strict](path: Path, model: type[Model]) -> Model:
    try:
        if not path.is_file(follow_symlinks=False):
            raise TaskInputError(f"{path.name} must be a regular file")
        return model.model_validate_json(path.read_bytes())
    except OSError, ValidationError:
        raise TaskInputError(f"{path.name} could not be read") from None


def _self_import_intent(path: Path) -> _SelfImport | None:
    return _self_read(path, _SelfImport) if path.exists(follow_symlinks=False) else None


def _self_session(session: Path) -> tuple[str, str, Path]:
    try:
        revision, branch, feature = adopted_from_session(session)
        worktree_isolation.check_branch(branch)
        return revision, branch, feature.resolve()
    except ValueError as error:
        raise TaskInputError(str(error)) from None


def _self_current_worktree(session: Path, fallback: Path) -> Path:
    """連鎖を読めないときも、やり直しに使う最新の worktree を plan.json から拾う。"""
    with contextlib.suppress(OSError, ValueError):
        worktree = _read_session_plan(session).get("worktree")
        if isinstance(worktree, str) and Path(worktree).is_absolute():
            return Path(worktree).resolve()
    return fallback


def _self_common_dir(work: Path) -> Path:
    try:
        return _worktree_common_dir(work)
    except OSError, ValueError, subprocess.SubprocessError, WorkspaceError, PreservationFailed:
        raise TaskInputError("the feature worktree is not a readable git worktree root") from None


def _self_timestamp() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def self_start(session: Path) -> dict[str, Any]:
    """採用した SHA から、引き取った Task の専用 worktree を作る。"""
    session = session.resolve()
    with _lock_run_dir(session):
        revision, branch, feature = _self_session(session)
        _self_common_dir(feature)
        commit = _git(feature, "rev-parse", "--verify", f"{revision}^{{commit}}", check=False)
        if commit.returncode or _text(commit.stdout) != revision:
            raise TaskInputError("the adopted revision is not a commit in the feature worktree's repository")
        number = 0
        while True:
            number += 1
            run_dir = session / f"self-{number}"
            if task_record_path(run_dir).exists(follow_symlinks=False):
                continue
            try:
                run_dir.mkdir(mode=0o700)
            except FileExistsError:
                continue
            break
        work = run_dir / "worktree"
        try:
            _git(feature, "worktree", "add", "--detach", "--", str(work), revision, timeout=600)
            start = _SelfStart(
                schema_version=1,
                revision=revision,
                branch=branch,
                worktree=str(work),
                feature_worktree=str(feature),
                created_at=_self_timestamp(),
            )
            _write_json_atomic(run_dir / "start.json", start.model_dump(mode="json"))
        except OSError, subprocess.SubprocessError:
            with contextlib.suppress(OSError, subprocess.SubprocessError):
                if str(work) in _registered_heads(feature):
                    _remove_worktree(feature, work)
                run_dir.rmdir()
            raise
    return {
        "status": "started",
        "run_dir": str(run_dir),
        "worktree": str(work),
        "revision": revision,
        "branch": branch,
    }


def _self_target(run_dir: Path, request: TaskRequest, start: _SelfStart) -> tuple[Path, str]:
    if task_record_path(run_dir).exists(follow_symlinks=False):
        raise TaskInputError("the self task was already recorded")
    revision, branch, target = _self_session(run_dir.parent)
    if request.revision != revision or request.revision != start.revision:
        raise TaskInputError("request.revision must match start.json and the adopted revision")
    if request.branch != branch or request.branch != start.branch:
        raise TaskInputError("request.branch must match start.json and plan.json")
    try:
        matches = Path(request.repository).resolve() == target
    except ValueError:
        matches = False
    if not matches:
        raise TaskInputError("request.repository must match plan.json")
    return target, branch


def _self_work_head(work: Path, target: Path, common: Path) -> str:
    """専用の worktree の root・登録・リポジトリを照合して HEAD を読む。"""
    if work.is_symlink() or not work.is_dir() or not _is_worktree_root(work):
        raise AcceptRefused("the dedicated worktree is not a linked worktree root")
    try:
        matches = git_common_dir(work) == common
    except WorkspaceError:
        raise AcceptRefused("the dedicated worktree's git common directory could not be read") from None
    if not matches:
        raise TaskInputError("the dedicated and feature worktrees must share the same git common directory")
    git_dir = _git(work, "rev-parse", "--path-format=absolute", "--git-dir")
    if Path(_text(git_dir.stdout)).resolve() == common or str(work) not in _registered_heads(target):
        raise AcceptRefused("the dedicated worktree is not a linked worktree root")
    return head(work)


def _self_check(command: SelfCommand, work: Path, path: Path, timeout_seconds: float) -> _SelfCheckResult:
    """出力をファイルに直接書き、実行できなかったコマンドも結果に残す。"""
    code: int | None = None
    error: str | None = None
    try:
        fd, temporary = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
        try:
            with os.fdopen(fd, "wb") as log:
                # やり直しでは以前のログを置き換える。実行中に中断してもログは所定の名前で残す。
                os.replace(temporary, path)
                with subprocess.Popen(
                    command.argv,
                    cwd=work,
                    env=_git_env(),
                    stdin=subprocess.DEVNULL,
                    stdout=log,
                    stderr=subprocess.STDOUT,
                    start_new_session=True,
                ) as process:
                    try:
                        code = process.wait(timeout=timeout_seconds)
                    except BaseException:
                        # 期限切れや中断時は uv などが起動した子も止め、やり直し中に worktree を変えないようにする。
                        with contextlib.suppress(ProcessLookupError):
                            os.killpg(process.pid, signal.SIGKILL)
                        raise
        finally:
            with contextlib.suppress(FileNotFoundError):
                Path(temporary).unlink()
    except subprocess.TimeoutExpired:
        error = "timed out"
    except (OSError, ValueError) as exc:
        error = f"could not run or log the check: {type(exc).__name__}"
    return _SelfCheckResult(argv=command.argv, log=str(path), exit_code=code, error=error)


def _self_refused(
    run_dir: Path,
    request: TaskRequest,
    target: Path,
    commit: str | None,
    reasons: list[str],
    checks: list[_SelfCheckResult],
    isolation: dict[str, Any] | None,
) -> dict[str, Any]:
    work = run_dir / "worktree"
    preserved: list[dict[str, Any]] = []
    if work.exists(follow_symlinks=False):
        preserved.append({"kind": "worktree", "path": str(work)})
    preserved.extend({"kind": "check_log", "path": str(log)} for log in sorted(run_dir.glob("check-*.log")))
    recovery = False
    if isolation is not None:
        new_worktree = isolation.get("new_worktree") or (isolation.get("isolated") and isolation.get("worktree"))
        if new_worktree:
            preserved.append({"kind": "worktree", "path": new_worktree})
        preserved.extend({"kind": "ref", "ref": ref, "commit": sha} for ref, sha in isolation.get("refs", {}).items())
        # 段階 5 以降の失敗では、HEAD の detach や branch の更新を済ませた可能性がある。
        recovery = bool(isolation.get("isolated")) or isolation.get("stage", 0) >= 5
    results = [check.model_dump(mode="json") for check in checks]
    return {
        "status": "refused",
        "reasons": reasons,
        "checks": results,
        "worktree": str(target),
        "isolation": isolation,
        "rejection": {
            "scope": "recovery_required" if recovery else "operation",
            "target": {"kind": "self_task", "worktree": str(work), "revision": request.revision, "head": commit},
            "errors": [{"message": reason} for reason in reasons]
            + [result for result in results if result["error"] is not None or result["exit_code"] != 0],
            "preserved": preserved,
            "next_operations": [
                {
                    "operation": f"implement_task.py record-self --run-dir {shlex.quote(str(run_dir))} "
                    "--request <REQUEST_JSON> --checks <CHECKS_JSON>",
                    "when": "after fixing the refusal; after isolation set request.repository to worktree",
                    "effect": "retry recording the same self task",
                }
            ],
            "history": [],
        },
    }


def _self_cleanup(target: Path, work: Path) -> CleanupRecord:
    """登録を外せなくても、取り込みの結果は記録する。"""
    path = str(work)
    try:
        if path not in _registered_heads(target) and not work.exists(follow_symlinks=False):
            return CleanupRecord(removed_worktrees=[path], retained=[])
        reason = _remove_worktree(target, work)
        if reason is None:
            return CleanupRecord(removed_worktrees=[path], retained=[])
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        reason = f"worktree removal failed: {type(error).__name__}"
    return CleanupRecord(removed_worktrees=[], retained=[{"path": path, "reason": reason}])


def _self_prior_isolation(session: Path, target: Path, branch: str, base: str) -> dict[str, Any] | None:
    """やり直し時に、取り込み先を作った隔離の結果を新しい順に探す。"""
    paths = (
        (int(match[1]), path)
        for path in session.glob("isolation-*.json")
        if (match := re.fullmatch(r"isolation-([1-9][0-9]*)", path.stem)) is not None
    )
    for _, path in sorted(paths, reverse=True):
        try:
            data: object = json.loads(path.read_bytes())
        except OSError, ValueError:
            continue
        if not isinstance(data, dict):
            continue
        result = cast(dict[str, Any], data)
        if (
            result.get("isolated") is True
            and result.get("worktree") == str(target)
            and result.get("branch") == branch
            and result.get("adopted") == base
        ):
            return result
    return None


def _self_follow_isolation(session: Path, previous: Path, target: Path) -> None:
    """既定の命名規則外の実装セッションでも、隔離先を plan.json に反映してから取り込む。"""
    _, _, current = _self_session(session)
    if current == target.resolve():
        return
    if current != previous:
        raise AcceptRefused("plan.json changed during isolation")
    # 通常の issue-N-implement.* は隔離側が更新する。任意名のセッションでは、取り込み後の
    # record-self も同じ取り込み先を読めるよう、このセッションだけを更新する。
    plan = _read_session_plan(session)
    plan["worktree"] = str(target)
    _write_json_atomic(session / "plan.json", plan)


def _self_write_import_intent(path: Path, intent: _SelfImport, target: Path) -> None:
    try:
        _write_json_atomic(path, intent.model_dump(mode="json"))
    except OSError as error:
        raise _SelfWriteError("the self task import intent", error, target) from error


def _self_ff(
    run_dir: Path,
    request: TaskRequest,
    work: Path,
    target: Path,
    intent: _SelfImport,
) -> tuple[Path, dict[str, Any] | None]:
    """検証した commit だけを取り込む。再開時は取り込み済みの先端を隔離の基準にする。"""
    branch, base, commit = intent.branch, intent.base, intent.commit
    isolation: dict[str, Any] | None = None
    try:
        ref = f"refs/heads/{branch}"
        task_paths = range_paths(work, request.revision, commit)
        added = added_paths(work, base, diff_paths(work, base, commit))
        import_request = request.model_copy(update={"revision": base, "repository": str(target)})
        previous = target
        target, result = _import_target(run_dir, import_request, work, task_paths, branch, added)
        if result.get("isolated"):
            isolation = result
            try:
                _self_follow_isolation(run_dir.parent, previous, target)
            except OSError, ValueError:
                raise AcceptRefused("could not confirm the isolation destination in plan.json") from None
        if head(target) != base or _text(_git(target, "symbolic-ref", "HEAD").stdout) != ref:
            raise AcceptRefused("the feature worktree changed before the merge")
        # 隔離に失敗したときは、外部 commit が先端に残っていても同じ Task をやり直せるようにする。
        _self_write_import_intent(run_dir / "import.json", intent, target)
        _git(target, "merge", "--ff-only", "--no-overwrite-ignore", "-q", commit)
        if head(target) != commit or _ref_commit(target, ref) != commit:
            raise AcceptRefused("the feature worktree or branch is not at the imported commit after the merge")
    except _SelfWriteError:
        raise
    except OSError, subprocess.SubprocessError:
        raise AcceptRefused("git failed while importing the self task", isolation=isolation) from None
    except AcceptRefused as error:
        if error.isolation is None:
            error.isolation = isolation
        raise
    return target, isolation


def record_self(
    run_dir: Path,
    request: TaskRequest,
    checks: SelfChecks,
    *,
    timeout_seconds: float = 3600.0,
) -> dict[str, Any]:
    """検証が通った専用 worktree の成果だけを取り込み、Task の連鎖に記録する。"""
    if not math.isfinite(timeout_seconds) or timeout_seconds <= 0:
        raise TaskInputError("timeout-seconds must be finite and positive")
    if re.fullmatch(r"self-[1-9][0-9]*", run_dir.name) is None:
        raise TaskInputError("run directory must be an implement session's self-<number> directory")
    run_dir = run_dir.parent.resolve() / run_dir.name
    with _lock_run_dir(run_dir):
        return _record_self_locked(run_dir, request, checks, timeout_seconds)


def _record_self_locked(
    run_dir: Path,
    request: TaskRequest,
    checks: SelfChecks,
    timeout_seconds: float,
) -> dict[str, Any]:
    session = run_dir.parent
    start = _self_read(run_dir / "start.json", _SelfStart)
    work = run_dir / "worktree"
    if work != Path(start.worktree):
        raise TaskInputError("start.json does not name this run's dedicated worktree")
    target, branch = _self_target(run_dir, request, start)
    common = _self_common_dir(target)
    original = Path(start.feature_worktree)
    if original != target and original.is_dir() and _self_common_dir(original) != common:
        raise TaskInputError("the feature worktrees in start.json and plan.json are from different repositories")
    revision = request.revision
    ref = f"refs/heads/{branch}"
    intent_path = run_dir / "import.json"
    commit: str | None = None
    results: list[_SelfCheckResult] = []
    isolation: dict[str, Any] | None = None

    def refused(*reasons: str) -> dict[str, Any]:
        current = _self_current_worktree(session, target)
        return _self_refused(run_dir, request, current, commit, list(reasons), results, isolation)

    try:
        changed: list[str] = []
        if work.exists(follow_symlinks=False):
            commit = _self_work_head(work, target, common)
            if leftovers := status_paths(work):
                return refused(f"the dedicated worktree has uncommitted changes: {', '.join(leftovers)}")
            if commit != revision:
                changed, range_errors = _inspect_commit_range(request, work, commit)
                if range_errors:
                    return refused(*range_errors)
        prior = _self_import_intent(intent_path)
        old_tip = None
        imported = False
        base = revision
        if prior is not None:
            if (prior.revision, prior.branch) != (revision, branch):
                raise TaskInputError("import.json does not match the self task's revision and branch")
            # 変更なしの Task は merge しないので、branch の先端によらず記録を続ける。
            if prior.commit != prior.base:
                old_tip = _ref_commit(target, ref)
            if (
                prior.commit == prior.base
                or old_tip == prior.commit
                or (old_tip is not None and is_ancestor(target, prior.commit, old_tip))
            ):
                if commit is None:
                    if str(work) in _registered_heads(target):
                        raise TaskInputError("the dedicated worktree is missing but still registered")
                    commit = prior.commit
                    changed, range_errors = _inspect_commit_range(request, target, commit)
                    if range_errors:
                        return refused(*range_errors)
                if commit == prior.commit:
                    imported = True
                    results = prior.checks
                    # 開始時点の取り込み先を作った隔離は、この Task の取り込みではない。
                    if target != original.resolve():
                        isolation = _self_prior_isolation(session, target, branch, prior.base)
                elif is_ancestor(work, prior.commit, commit):
                    base = prior.commit
                else:
                    return refused("the dedicated HEAD does not descend from the imported commit")
            else:
                # 未取り込みなら前回と同じ base で検証し、外部の先端は取り込み時の隔離で残す。
                base = prior.base
                if not is_ancestor(target, revision, base):
                    return refused("the base in import.json does not descend from revision")
                if commit is not None and not is_ancestor(work, base, commit):
                    return refused("the dedicated HEAD does not descend from the base in import.json")
        if commit is None:
            raise TaskInputError("the dedicated worktree is missing before import")
        if not imported:
            if target != original.resolve():
                isolation = _self_prior_isolation(session, target, branch, base)
            results = [
                _self_check(command, work, run_dir / f"check-{number}.log", timeout_seconds)
                for number, command in enumerate(checks.commands, 1)
            ]
            failed = [
                f"check-{number}: {item.error or f'exit code {item.exit_code}'}"
                for number, item in enumerate(results, 1)
                if item.error is not None or item.exit_code != 0
            ]
            if failed:
                return refused(*failed)

        # 同じセッションの別の record-self が、採用した SHA の再確認から記録までの間に入らないようにする。
        with _lock_run_dir(session):
            try:
                if _self_target(run_dir, request, start) != (target, branch) or _self_common_dir(target) != common:
                    return refused("the feature worktree changed during the checks")
                if work.exists(follow_symlinks=False):
                    if _self_work_head(work, target, common) != commit or status_paths(work):
                        return refused("the dedicated worktree HEAD or status changed during the checks")
                elif not imported or str(work) in _registered_heads(target):
                    return refused("the dedicated worktree disappeared during the checks")
                current = _self_import_intent(intent_path)
            except TaskInputError as error:
                return refused(str(error))
            if (current.identity() if current else None) != (prior.identity() if prior else None):
                return refused("the import intent changed during the checks")
            if prior is not None and prior.commit != prior.base and _ref_commit(target, ref) != old_tip:
                return refused("the branch tip changed since import.json was checked")
            if not imported:
                intent = _SelfImport(
                    schema_version=1,
                    revision=revision,
                    branch=branch,
                    base=base,
                    commit=commit,
                    checks=results,
                    created_at=_self_timestamp(),
                )
                if commit == revision:
                    _self_write_import_intent(intent_path, intent, target)
                else:
                    try:
                        target, new_isolation = _self_ff(run_dir, request, work, target, intent)
                        isolation = new_isolation or isolation
                    except AcceptRefused as error:
                        isolation = error.isolation or {
                            **(isolation or {}),
                            "status": "failed",
                            "reason": str(error),
                        }
                        return refused(str(error))
            return _finish_self_record(run_dir, request, work, target, commit, changed, results, isolation)
    except AcceptRefused as error:
        return refused(str(error))
    except subprocess.SubprocessError:
        return refused("git failed while checking the self task")


def _finish_self_record(
    run_dir: Path,
    request: TaskRequest,
    work: Path,
    target: Path,
    commit: str,
    changed: list[str],
    checks: list[_SelfCheckResult],
    isolation: dict[str, Any] | None,
) -> dict[str, Any]:
    cleanup_result = _self_cleanup(target, work)
    accepted = None
    verdict = "no_changes"
    if commit != request.revision:
        verdict = "self"
        accepted = AcceptedRecord(
            state="accepted",
            commit=commit,
            helper_commit=False,
            changed_files=changed,
            worktree=str(target),
            isolation=isolation,
        )
    summary = {
        "verdict": verdict,
        "reasons": [],
        "checks": [check.model_dump(mode="json") for check in checks],
        "commit": commit,
        "changed_files": changed,
        "work_dir": str(work),
    }
    path = task_record_path(run_dir)
    record = TaskRecord(
        schema_version=1,
        task=request.task,
        run_dir=str(run_dir),
        revision=request.revision,
        summary=summary,
        accept=accepted,
        cleanup=cleanup_result,
    )
    try:
        _link_new_json(path, record)
    except OSError as error:
        raise _SelfWriteError("the self task record", error, target) from error
    return {
        "status": "recorded",
        "task_record": str(path),
        "verdict": verdict,
        "revision": request.revision,
        "commit": commit,
        "changed_files": changed,
        "worktree": str(target),
        "isolation": isolation,
        "checks": summary["checks"],
        "retained": cleanup_result.retained,
    }


def _self_imported(run_dir: Path, request: TaskRequest) -> bool:
    """書き込み失敗時、plan.json の取り込み先で意図した commit が branch にあるかを再確認する。"""
    try:
        intent = _self_read(run_dir / "import.json", _SelfImport)
        _, branch, target = _self_session(run_dir.parent)
        return (
            intent.revision == request.revision
            and intent.branch == request.branch == branch
            and (tip := _ref_commit(target, f"refs/heads/{branch}")) is not None
            and is_ancestor(target, intent.commit, tip)
        )
    except TaskInputError, OSError, subprocess.SubprocessError:
        return False


def _is_request_id(name: str) -> bool:
    try:
        _REQUEST_ID.validate_python(name)
    except ValidationError:
        return False
    return True


def observed_commits(repository: Path, run_id: str, run_dir: Path) -> list[PreservedCommit]:
    """途中の保全で作った ref を、以前の TASK_RECORD ではなく git から読み取る。"""
    prefix = f"refs/agent-attempts/{run_id}/"
    output = _git(repository, "for-each-ref", "--format=%(refname) %(objectname)", prefix).stdout
    preserved: list[PreservedCommit] = []
    for line in _text(output).splitlines():
        ref, _, commit = line.partition(" ")
        if not ref.startswith(prefix):
            continue
        parts = ref[len(prefix) :].split("/")
        if len(parts) != 4:
            continue
        request_id, kind, attempt, sha = parts
        if (
            kind == "observed"
            and _is_request_id(request_id)
            and _ATTEMPT_NAME.fullmatch(attempt)
            and SHA.fullmatch(sha)
            and commit == sha
        ):
            work = run_dir / request_id / attempt / "worktree"
            preserved.append(PreservedCommit(path=str(work), commit=sha, ref=ref))
    return sorted(preserved, key=lambda item: item.ref)


def _copy_raw_output(run_dir: Path, source: Path, expected_sha: str | None) -> dict[str, str] | None:
    try:
        source.lstat()
    except FileNotFoundError:
        return None
    request_id, attempt, name = source.relative_to(run_dir).parts
    if (
        not _is_request_id(request_id)
        or not _ATTEMPT_NAME.fullmatch(attempt)
        or name != "stdout.log"
        or source.resolve() != run_dir.resolve() / request_id / attempt / name
    ):
        raise ValueError("not an attempt's stdout.log")
    sha = _raw_sha256(source)
    if sha is None or (expected_sha is not None and sha != expected_sha):
        raise ValueError("the raw output is not readable at its recorded digest")
    directory = run_dir.with_name(run_dir.name + ".raw")
    directory.mkdir(exist_ok=True)
    if directory.is_symlink():
        raise ValueError("the raw output directory must not be a symlink")
    destination = directory / f"{request_id}-{attempt}.stdout.log"
    if not destination.exists() and not destination.is_symlink():
        # 書きかけの写しを公開せず、別の処理が先に置いた写しも上書きしない。
        with tempfile.NamedTemporaryFile(dir=directory, delete_on_close=False) as temporary:
            shutil.copyfile(source, temporary.name)
            if _raw_sha256(Path(temporary.name)) != sha:
                raise ValueError("the raw output changed while being copied")
            with contextlib.suppress(FileExistsError):
                os.link(temporary.name, destination)
    if _raw_sha256(destination) != sha:
        raise ValueError("the saved output does not match the source")
    return {"source": str(source), "path": str(destination), "sha256": sha}


def _save_raw_outputs(run_dir: Path, assessment: Assessment, retained: list[dict[str, str]]) -> list[dict[str, str]]:
    entries: list[tuple[dict[str, Any], str, str]] = []
    if assessment.reconstruction is not None:
        entries.append((assessment.reconstruction, "raw_output", "raw_sha256"))
    if assessment.rejection is not None:
        entries.extend(
            (entry, "path", "sha256") for entry in assessment.rejection["preserved"] if entry["kind"] == "raw_output"
        )
    saved: dict[str, dict[str, str] | None] = {}
    for entry, path_key, sha_key in entries:
        source = entry.get(path_key)
        if not isinstance(source, str):
            continue
        if source not in saved:
            try:
                saved[source] = _copy_raw_output(run_dir.absolute(), Path(source), entry.get(sha_key))
            except OSError, ValueError, RuntimeError:
                saved[source] = None
                retained.append(
                    {"path": source, "reason": "the raw output could not be saved next to the run directory"}
                )
        if (copy := saved[source]) is not None:
            entry["raw_output_original"] = source
            entry[path_key] = copy["path"]
            entry[sha_key] = copy["sha256"]
    return [copy for copy in saved.values() if copy is not None]


def _preserve_reported_commits(
    repository: Path, record: RunFile, retained: list[dict[str, str]], *, common_dir: Path
) -> list[PreservedCommit]:
    rejection = record.assessment.rejection
    if rejection is None:
        return []
    heads = {entry["path"]: entry["commit"] for entry in rejection["target"]["attempts"]}
    refs = {
        str(work): f"refs/agent-attempts/{record.batch.run_id}/{outcome.request_id}/reported-{work.parent.name}"
        for outcome in record.batch.results
        for attempt in outcome.attempts
        if (work := attempt.work_dir) is not None and _ATTEMPT_NAME.fullmatch(work.parent.name)
    }
    preserved: list[PreservedCommit] = []
    for entry in rejection["preserved"]:
        if entry["kind"] != "commit":
            continue
        path, commit = entry["path"], entry["commit"]
        if path not in heads or commit == heads[path]:
            continue  # HEAD の保全は remove_attempts が行う。
        if not _worktree_matches_repository(Path(path), common_dir, allow_missing=True):
            retained.append({"path": path, "reason": _ATTEMPT_REPOSITORY_MISMATCH})
            continue
        try:
            if not SHA.fullmatch(commit):
                raise PreservationFailed("the reported commit is not a full SHA")
            kept = _preserve_commit(repository, path, commit, refs.get(path))
        except subprocess.SubprocessError, OSError, PreservationFailed:
            retained.append({"path": path, "reason": "the reported commit could not be saved to a ref"})
        else:
            if kept is not None:
                preserved.append(kept)
    return preserved


def _recorded_worktrees(accepted: AcceptResult | None, session: Path) -> Iterator[Path]:
    if accepted is not None and accepted.worktree is not None:
        yield Path(accepted.worktree)
    plan_path = session / "plan.json"
    if plan_path.is_file():
        with contextlib.suppress(ValueError):
            worktree = _read_session_plan(session).get("worktree")
            if isinstance(worktree, str):
                yield Path(worktree)


def _git_root(repository: Path, *, accepted: AcceptResult | None, run_dir: Path) -> Path:
    """片付けの記録があれば、元のパスも含めて記録の共通ディレクトリと照合する。"""
    session = run_dir.parent
    marker = run_dir / "cleanup-repository.json"
    try:
        marker_mode = marker.lstat().st_mode
    except FileNotFoundError:
        pass
    else:
        if not stat.S_ISREG(marker_mode):
            raise PreservationFailed("cleanup repository record is not a regular file")
        data: object = json.loads(marker.read_text(encoding="utf-8"))
        saved = cast(dict[str, object], data) if isinstance(data, dict) else {}
        version = saved.get("schema_version")
        location, common = saved.get("repository"), saved.get("common_dir")
        if type(version) is not int or version != 1 or not isinstance(location, str) or not isinstance(common, str):
            raise PreservationFailed("invalid cleanup repository record")
        saved_common = Path(common)
        if not saved_common.is_absolute():
            raise PreservationFailed("invalid cleanup repository common directory")
        for candidate in chain((repository, Path(location)), _recorded_worktrees(accepted, session)):
            if candidate.is_absolute() and _worktree_matches_repository(candidate, saved_common):
                return candidate
        raise PreservationFailed("no worktree matches the recorded cleanup repository")

    if repository.exists() or repository.is_symlink():
        return repository

    # 依頼には元のパスしかない。回収済みなら、そのパスを記録した依頼の試行でリポジトリを確かめる。
    worktrees: list[Path] = []
    try:
        entries = list(session.iterdir())
    except OSError:
        return repository
    for entry in entries:
        if entry.is_symlink() or not entry.is_dir():
            continue
        try:
            record = load_record(entry)
        except OSError, TaskInputError:
            with contextlib.suppress(OSError, TaskInputError):
                pending, _ = _preserve_source(entry)
                if Path(pending.repository) == repository:
                    worktrees.extend(attempt / "worktree" for _, _, attempt in _observed_attempts(entry))
        else:
            if Path(record.request.repository) != repository:
                continue
            try:
                physical = entry.resolve()
            except OSError, ValueError:
                continue
            for outcome in record.batch.results:
                for attempt in outcome.attempts:
                    if (work := attempt.work_dir) is None:
                        continue
                    with contextlib.suppress(OSError, ValueError):
                        if work.resolve().is_relative_to(physical):
                            worktrees.append(work)
    if not worktrees:
        return repository

    for candidate in _recorded_worktrees(accepted, session):
        if not candidate.is_absolute() or not candidate.is_dir():
            continue
        try:
            common_dir = _worktree_common_dir(candidate)
            registered = {os.path.realpath(path) for path in _registered_heads(candidate)}
        except OSError, ValueError, subprocess.SubprocessError, WorkspaceError, PreservationFailed:
            continue
        # 本体と登録がそろう試行だけを共通ディレクトリで照合する。
        for work in worktrees:
            with contextlib.suppress(OSError, ValueError):
                if os.path.realpath(work) in registered and _worktree_matches_repository(work, common_dir):
                    return candidate
    return repository


def cleanup(run_dir: Path) -> dict[str, Any]:
    """停止を確認した試行の worktree を片付け、Task の記録を RUN_DIR の外へ保存する。

    登録を外す前に実行場所と必要な保全 ref を残し、Task の記録を保存してから不要な RUN_DIR を消す。
    """
    record = load_record(run_dir)
    accepted = _load_accept(run_dir)
    path = task_record_path(run_dir).absolute()
    with _lock_run_dir(run_dir):
        if not isinstance(accepted, AcceptedRecord):
            checked = _check_import(run_dir, record.request)
            if checked is not None:
                if checked.state == "imported":
                    raise TaskInputError(
                        "the task was imported but accept.json does not record it; run accept again on this RUN_DIR"
                    )
                if checked.state == "unknown":
                    raise TaskInputError(f"{_IMPORT_UNCONFIRMED}: {checked.reason}")
        observed: list[PreservedCommit] = []
        retained: list[dict[str, str]] = []
        try:
            repository = _git_root(Path(record.request.repository), accepted=accepted, run_dir=run_dir)
            common_dir = _worktree_common_dir(repository)
            _registered_heads(repository)
        except OSError, ValueError, subprocess.SubprocessError, WorkspaceError, PreservationFailed:
            cleaned = CleanupRecord(removed_worktrees=[], retained=[])
            retained.append({"path": str(run_dir), "reason": "the attempts' repository could not be confirmed"})
            raw_outputs = _save_raw_outputs(run_dir, record.assessment, retained)
        else:
            marker = run_dir / "cleanup-repository.json"
            # 試行が別のリポジトリにあると確かめられたときは記録しない（誤った場所を指す記録を残さない）。
            # 読めない試行は判断の材料にせず、今までどおり記録する。
            matches: list[bool] = []
            for outcome in record.batch.results:
                for attempt in outcome.attempts:
                    if attempt.work_dir is None:
                        continue
                    with contextlib.suppress(
                        OSError, ValueError, subprocess.SubprocessError, WorkspaceError, PreservationFailed
                    ):
                        matches.append(_worktree_common_dir(attempt.work_dir) == common_dir)
            if marker.exists(follow_symlinks=False) or any(matches) or not matches:
                _write_json_atomic(
                    marker,
                    {"schema_version": 1, "repository": str(repository.resolve()), "common_dir": str(common_dir)},
                )
            with contextlib.suppress(OSError, subprocess.SubprocessError):
                # 既存の ref を追記できなくても、試行ごとの片付けと記録は続ける。
                observed = observed_commits(repository, record.batch.run_id, run_dir.absolute())
            reported = _preserve_reported_commits(repository, record, retained, common_dir=common_dir)
            keep_worktrees = frozenset(item["path"] for item in retained)
            raw_outputs = _save_raw_outputs(run_dir, record.assessment, retained)
            cleaned = remove_attempts(
                repository, record.batch, record.request.revision, keep_worktrees=keep_worktrees, common_dir=common_dir
            )
            cleaned.preserved_commits.extend(reported)
        cleaned.retained.extend(retained)
        retained_outside = record.retained_outside_agents_tmp
        if retained_outside is None:
            retained_outside = retained_outside_agents_tmp(record.batch)
        existing = {item.ref for item in cleaned.preserved_commits}
        added = [item for item in observed if item.ref not in existing]
        cleaned.preserved_commits.extend(added)
        summary = summarize(record.assignment, record.batch, record.assessment, retained_outside)
        if record.recovery is not None:
            summary["recovery"] = record.recovery
        summary["raw_outputs"] = raw_outputs
        if added:
            summary["sensitive_paths_checked"] = False
        task_record = TaskRecord(
            schema_version=1,
            task=record.request.task,
            run_dir=str(run_dir.absolute()),
            revision=record.request.revision,
            summary=summary,
            accept=accepted,
            cleanup=cleaned,
        )
        _write_json_atomic(path, task_record.model_dump(mode="json"))
        pending_path(run_dir).unlink(missing_ok=True)
        removed_run_dir = not cleaned.retained
        if removed_run_dir:
            shutil.rmtree(run_dir)
    return {
        **cleaned.model_dump(mode="json"),
        "removed_run_dir": removed_run_dir,
        "task_record": str(path),
        "raw_outputs": raw_outputs,
        "rejection": record.assessment.rejection,
        **({"sensitive_paths_checked": False} if added else {}),
    }


class PreservationFailed(RuntimeError):
    """試行の commit を ref に残せなかった（git は失敗していない）。"""


def _attempt_ref(batch: BatchResult, request_id: str, work: Path) -> str | None:
    """試行の commit を残す ref 名。親ディレクトリ名が attempt-<n> でなければ None。"""
    name = work.parent.name
    if _ATTEMPT_NAME.fullmatch(name) is None:
        return None
    return f"refs/agent-attempts/{batch.run_id}/{request_id}/{name}"


def _ref_commit(repository: Path, ref: str) -> str | None:
    """ref が指す commit。ref が無ければ None。git の失敗は例外。"""
    result = _git(repository, "rev-parse", "--verify", "--quiet", ref, check=False)
    if result.returncode == 0:
        return _text(result.stdout)
    if result.returncode == 1:
        return None
    raise subprocess.CalledProcessError(result.returncode, "git rev-parse --verify --quiet")


def _in_some_ref(repository: Path, commit: str) -> bool:
    """commit がどの ref からも辿れるか。"""
    output = _git(repository, "for-each-ref", "--count=1", "--format=%(refname)", "--contains", commit).stdout
    return bool(output.strip())


def _preserve_commit(repository: Path, path: str, commit: str, ref: str | None) -> PreservedCommit | None:
    """試行の commit を ref に残す。保存も記録も要らなければ None。失敗は例外。"""
    if ref is not None:
        existing = _ref_commit(repository, ref)
        if existing is not None:
            if existing != commit:
                raise PreservationFailed("the attempt's ref points at another commit")
            return PreservedCommit(path=path, commit=commit, ref=ref)
    if _in_some_ref(repository, commit):
        return None
    if ref is None:
        raise PreservationFailed("the attempt's path has no ref name")
    # 作成専用にする（既存の ref を上書きしない）
    _git(repository, "update-ref", ref, commit, "0" * len(commit))
    return PreservedCommit(path=path, commit=commit, ref=ref)


def _preserve(repository: Path, work: Path, ref: str | None) -> PreservedCommit | None:
    return _preserve_commit(repository, str(work), head(work), ref)


_MISSING = "registered but missing; remove the registration by hand"
_MISSING_UNSAVED = (
    "registered but missing and its commit could not be saved to a ref;"
    " check the registration's HEAD by hand before removing it"
)
_MISSING_REVISION = (
    "registered but missing; its HEAD is the request's revision and no ref was found to contain it;"
    " check the HEAD by hand before removing the registration"
)


def _preserve_missing(
    repository: Path, path: str, commit: str | None, ref: str | None, revision: str
) -> tuple[PreservedCommit | None, str]:
    """本体の無い試行を登録の HEAD から保存し、記録と retained の理由を返す。"""
    if commit is None:
        return None, _MISSING_UNSAVED
    if commit == revision:
        # 担当が commit していないので、試行の ref は作成も記録もしない。
        try:
            reachable = _in_some_ref(repository, commit)
        except subprocess.SubprocessError, OSError:
            reachable = False
        return None, _MISSING if reachable else _MISSING_REVISION
    try:
        kept = _preserve_commit(repository, path, commit, ref)
    except subprocess.SubprocessError, OSError, PreservationFailed:
        return None, _MISSING_UNSAVED
    if kept is None:
        return None, _MISSING
    return kept, (
        f"registered but missing; its commit was saved to {kept.ref};"
        " check the ref, then remove the registration by hand"
    )


def _require_unfinished_run(run_dir: Path) -> None:
    try:
        load_record(run_dir)
    except TaskInputError, OSError:
        return
    raise TaskInputError("task.json exists; use cleanup")


def _preserve_source(run_dir: Path) -> tuple[PendingRequest, liveness.RunStamp]:
    """依頼と runner の識別情報が一致することを確かめる。"""
    path = pending_path(run_dir)
    if path.is_symlink() or not path.is_file():
        raise TaskInputError("preserve requires a regular pending request file")
    try:
        pending = PendingRequest.model_validate_json(path.read_bytes())
    except OSError, ValidationError:
        raise TaskInputError("the pending request could not be read") from None
    try:
        stamp = liveness.read_run_stamp(run_dir)
    except OSError, ValueError:
        raise TaskInputError("the run stamp could not be read") from None
    if stamp is None or stamp.owner != pending.owner:
        raise TaskInputError("the run stamp does not match the pending request")
    return pending, stamp


def _require_incomplete_record(path: Path, run_dir: Path) -> None:
    try:
        mode = path.lstat().st_mode
    except FileNotFoundError:
        return
    except OSError:
        raise TaskInputError("the existing task record could not be read") from None
    if not stat.S_ISREG(mode):
        raise TaskInputError("the existing task record must be a regular file")
    try:
        record = TaskRecord.model_validate_json(path.read_bytes())
    except OSError, ValidationError:
        raise TaskInputError("the existing task record could not be read") from None
    if (
        record.accept is not None
        or record.summary.get("verdict") != "incomplete"
        or os.path.realpath(record.run_dir) != str(run_dir)
    ):
        raise TaskInputError("preserve will not overwrite the existing task record")


def _observed_attempts(run_dir: Path) -> Iterator[tuple[str, int, Path]]:
    for request in sorted(run_dir.iterdir()):
        if not _is_request_id(request.name) or request.is_symlink() or not request.is_dir():
            continue
        attempts: list[tuple[int, Path]] = []
        for attempt in request.iterdir():
            match = _ATTEMPT_NAME.fullmatch(attempt.name)
            if match and not attempt.is_symlink() and attempt.is_dir():
                attempts.append((int(match[1]), attempt))
        for number, attempt in sorted(attempts):
            yield request.name, number, attempt


def _preserve_observed_attempt(
    repository: Path, work: Path, commit: str | None, revision: str, ref: str | None
) -> str:
    """登録で読んだ HEAD だけを使って保全し、試行を残した理由を返す。"""
    try:
        if not work.exists():
            _, reason = _preserve_missing(repository, str(work), commit, ref, revision)
            return f"stop not confirmed; {reason}"
        if commit is None:
            raise PreservationFailed("the registered HEAD could not be read")
        if commit != revision:
            _preserve_commit(repository, str(work), commit, ref)
    except subprocess.SubprocessError, OSError, PreservationFailed:
        return "stop not confirmed; the attempt's commits could not be saved to a ref; check them by hand"
    return "stop not confirmed"


def preserve(run_dir: Path) -> dict[str, Any]:
    """停止は確かめず、登録・RUN_DIR・pending を残したまま依頼と commit を記録する。"""
    if run_dir.is_symlink() or not run_dir.is_dir():
        raise TaskInputError("run directory must be a real directory")
    run_dir = run_dir.resolve()
    try:
        pending, stamp = _preserve_source(run_dir)
    except TaskInputError:
        # 完了済みの run では pending が無いので、cleanup を案内する。
        _require_unfinished_run(run_dir)
        raise
    path = task_record_path(run_dir)
    with _lock_run_dir(run_dir):
        _require_unfinished_run(run_dir)
        _require_incomplete_record(path, run_dir)
        repository = Path(pending.repository)
        incomplete = "the runner did not write task.json"
        run_reason = f"stop not confirmed; {incomplete}"
        try:
            repository = _git_root(repository, accepted=None, run_dir=run_dir)
            common_dir = _worktree_common_dir(repository)
            heads = {os.path.realpath(path): commit for path, commit in _registered_heads(repository).items()}
        except OSError, ValueError, subprocess.SubprocessError, WorkspaceError, PreservationFailed:
            common_dir = None
            heads = {}
            run_reason += "; the attempts' repository could not be confirmed"
        retained = [{"path": str(run_dir), "reason": run_reason}]
        attempts: list[dict[str, Any]] = []
        for request_id, number, attempt in _observed_attempts(run_dir):
            work = attempt / "worktree"
            work_realpath = os.path.realpath(work)
            matched = False
            commit = None
            if common_dir is None:
                attempt_reason = "stop not confirmed; the attempt's repository could not be confirmed"
            elif work_realpath not in heads:
                attempt_reason = "stop not confirmed; not a registered worktree of the repository"
            elif not _worktree_matches_repository(work, common_dir, allow_missing=True):
                attempt_reason = f"stop not confirmed; {_ATTEMPT_REPOSITORY_MISMATCH}"
            else:
                matched = True
                commit = heads[work_realpath]
                ref = (
                    f"refs/agent-attempts/{stamp.run_id}/{request_id}/observed/{attempt.name}/{commit}"
                    if commit is not None
                    else None
                )
                attempt_reason = _preserve_observed_attempt(repository, work, commit, pending.revision, ref)
            retained.append({"path": str(attempt), "reason": attempt_reason})
            attempts.append(
                {
                    "request_id": request_id,
                    "attempt": number,
                    "work_dir": str(work) if matched else None,
                    "head": commit,
                }
            )
        cleaned = CleanupRecord(
            removed_worktrees=[],
            retained=retained,
            preserved_commits=observed_commits(repository, stamp.run_id, run_dir) if common_dir is not None else [],
        )
        record = TaskRecord(
            schema_version=1,
            task=pending.task,
            run_dir=str(run_dir),
            revision=pending.revision,
            summary={
                "verdict": "incomplete",
                "reasons": [incomplete],
                "run_id": stamp.run_id,
                "attempts": attempts,
                "artifact_dir": str(run_dir),
                "sensitive_paths_checked": False,
            },
            accept=None,
            cleanup=cleaned,
        )
        _write_json_atomic(path, record.model_dump(mode="json"))
    return {
        **cleaned.model_dump(mode="json"),
        "removed_run_dir": False,
        "task_record": str(path),
        "incomplete": True,
        "sensitive_paths_checked": False,
    }


def remove_attempts(
    repository: Path,
    batch: BatchResult,
    revision: str,
    *,
    keep_worktrees: frozenset[str] = frozenset(),
    common_dir: Path | None = None,
) -> CleanupRecord:
    """停止を確認した試行の worktree の登録を外す（force しない）。

    外す前に、どの ref からも辿れない試行の commit を ref に残して記録する。
    ref に残せない試行は worktree を残し、理由を retained に足す。
    本体が消えた試行は登録の HEAD が依頼の revision と異なる場合に保存を試み、登録は外さない。
    cleanup が common_dir を渡したときは、試行の本体が同じリポジトリにあるかを照合する。
    """
    removed: list[str] = []
    retained: list[dict[str, str]] = []
    preserved: list[PreservedCommit] = []
    for outcome in batch.results:
        for attempt in outcome.attempts:
            if attempt.work_dir is None:
                continue
            work = attempt.work_dir
            path = str(work)
            if path in keep_worktrees:
                continue  # 報告の commit を保全できなかった。cleanup が理由を記録する。
            if not attempt.stop_confirmed:
                retained.append({"path": str(work.parent), "reason": "stop not confirmed"})
                continue
            if attempt.sensitive_paths:
                retained.append({"path": str(work.parent), "reason": "sensitive paths may hold secrets"})
                continue
            if common_dir is not None and not _worktree_matches_repository(work, common_dir, allow_missing=True):
                retained.append({"path": path, "reason": _ATTEMPT_REPOSITORY_MISMATCH})
                continue
            ref = _attempt_ref(batch, outcome.request_id, work)
            if not work.exists():
                heads = _registered_heads(repository)
                if path in heads:
                    kept, reason = _preserve_missing(repository, path, heads[path], ref, revision)
                    if kept is not None:
                        preserved.append(kept)
                    retained.append({"path": path, "reason": reason})
                    continue
                if ref is not None:
                    existing = _ref_commit(repository, ref)
                    if existing is not None:
                        preserved.append(PreservedCommit(path=path, commit=existing, ref=ref))
                continue
            try:
                kept = _preserve(repository, work, ref)
            except subprocess.SubprocessError, OSError, PreservationFailed:
                retained.append(
                    {
                        "path": path,
                        "reason": "the attempt's commits could not be saved to a ref; check them by hand",
                    }
                )
                continue
            if kept is not None:
                preserved.append(kept)
            reason = _remove_worktree(repository, work)
            if reason is None:
                removed.append(path)
            else:
                retained.append({"path": path, "reason": reason})
    return CleanupRecord(removed_worktrees=removed, retained=retained, preserved_commits=preserved)


# --- CLI ----------------------------------------------------------------------------------------------------------


def failure_reason(error: Exception) -> str:
    if isinstance(error, TaskInputError):
        return str(error)
    if isinstance(error, ConfigError):
        return f"config: {error.category}"
    if isinstance(error, RunnerError):
        return f"runner: {error.category}"
    return type(error).__name__


def _add_config_arguments(parser: argparse.ArgumentParser) -> None:
    """check と run が同じ定義で受け付ける設定の引数。"""
    parser.add_argument("--template", type=Path, default=DEFAULT_TEMPLATE)
    parser.add_argument("--implement", metavar="AGENT", help="その回だけ issue.implement の一次担当を置き換える")


def _isolate_arguments(args: argparse.Namespace) -> tuple[Path, str, str, Path | None]:
    """isolate の 2 つの形（Spec 5.3）を解釈し、作業 worktree・採用した SHA・branch・実装セッションを返す。

    入力の誤りは TaskInputError（終了コード 2）。--implement-session の形では branch を plan.json から読む。
    """
    session: Path | None = args.implement_session.absolute() if args.implement_session is not None else None
    if session is not None:
        if args.repository is not None or args.adopted is not None or args.branch is not None:
            raise TaskInputError("--implement-session cannot be combined with --repository, --adopted or --branch")
        try:
            adopted, branch, worktree = adopted_from_session(session)
        except ValueError as error:
            raise TaskInputError(str(error)) from None
        return worktree, adopted, branch, session
    if args.repository is None or args.adopted is None or args.branch is None:
        raise TaskInputError("isolate needs --implement-session, or --repository with --adopted and --branch")
    return args.repository.absolute(), args.adopted, args.branch, None


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(prog="implement_task.py", description=__doc__)
    commands = root.add_subparsers(dest="command", required=True)
    _add_config_arguments(commands.add_parser("check", help="設定だけを検査する（worktree・runner に触れない）"))
    launch = commands.add_parser("run", help="Task 1 つを runner で依頼し、取り込めるかを判定する")
    launch.add_argument("--request", type=Path, required=True, help="TaskRequest の JSON")
    launch.add_argument("--output-dir", type=Path, required=True, help="runner の出力先（存在しないパス）")
    _add_config_arguments(launch)
    resend = commands.add_parser("resubmit", help="元の試行の担当に結果だけの出し直しを依頼する")
    resend.add_argument("--run-dir", type=Path, required=True)
    resend.add_argument("--attempt", type=Path, required=True)
    resend.add_argument("--output-dir", type=Path, required=True)
    resend.add_argument("--template", type=Path, default=DEFAULT_TEMPLATE)
    importer = commands.add_parser("accept", help="判定をやり直して RED を確かめ、--ff-only で取り込む")
    importer.add_argument("--run-dir", type=Path, required=True)
    red = importer.add_mutually_exclusive_group()
    red.add_argument("--red", type=Path)
    red.add_argument("--no-red", action="store_true")
    importer.add_argument("--red-timeout-seconds", type=float, default=1200.0)
    for name, help_text in (
        ("cleanup", "runner の worktree の登録を外し、何も残らなければ出力先を消す"),
        ("preserve", "task.json が読めない run の依頼と試行の commit を記録する（登録や出力先は残す）"),
    ):
        commands.add_parser(name, help=help_text).add_argument("--run-dir", type=Path, required=True)
    takeover = commands.add_parser("self-start", help="引き取った Task の専用 worktree を作る")
    takeover.add_argument("--implement-session", type=Path, required=True)
    record = commands.add_parser("record-self", help="専用 worktree を検証して取り込み、Task を記録する")
    record.add_argument("--run-dir", type=Path, required=True)
    record.add_argument("--request", type=Path, required=True)
    record.add_argument("--checks", type=Path, required=True)
    record.add_argument("--timeout-seconds", type=float, default=3600.0)
    isolation = commands.add_parser(
        "isolate", help="採用した SHA と作業 worktree のずれを調べ、ずれていれば外部の変更を残して隔離する"
    )
    isolation.add_argument(
        "--implement-session",
        type=Path,
        help="実装セッション（plan.json の base と accepted の TASK_RECORD から採用した SHA を計算する）",
    )
    isolation.add_argument("--repository", type=Path, help="作業 worktree（--adopted・--branch と一緒に指定する）")
    isolation.add_argument("--adopted", help="採用した SHA（完全な SHA）")
    isolation.add_argument("--branch", help="この run の branch")
    isolation.add_argument(
        "--git-root",
        type=Path,
        required=True,
        help="作業 worktree が無くなっていても git を実行できる同じリポジトリの checkout",
    )
    return root


def _error(reason: str, **extra: object) -> int:
    print(json.dumps({"status": "error", "reason": reason, **extra}, ensure_ascii=False))
    return 2


def main(argv: Sequence[str] | None = None) -> int:
    args = parser().parse_args(argv)
    prelaunch = {"launched": False} if args.command in {"run", "resubmit"} else {}
    try:
        if args.command == "isolate":
            worktree, adopted, branch, session = _isolate_arguments(args)
            try:
                payload = worktree_isolation.isolate(
                    worktree, adopted, branch, git_root=args.git_root.absolute(), implement_session=session
                )
            except ValueError as error:
                raise TaskInputError(str(error)) from None
            code = 0
        elif args.command == "self-start":
            payload = self_start(args.implement_session)
            code = 0
        elif args.command == "record-self":
            run_dir = args.run_dir.absolute()
            request = read_request(args.request)
            try:
                checks = SelfChecks.model_validate_json(args.checks.read_bytes())
            except ValidationError as error:
                raise TaskInputError(f"invalid checks: {_fields(error)}") from None
            try:
                payload = record_self(run_dir, request, checks, timeout_seconds=args.timeout_seconds)
            except _SelfWriteError as error:
                return _error(
                    str(error),
                    imported=_self_imported(run_dir, request),
                    worktree=str(_self_current_worktree(run_dir.parent, error.worktree)),
                )
            code = 0 if payload["status"] == "recorded" else 1
        elif args.command == "accept":
            red = None
            if args.red is not None:
                try:
                    red = red_check.RedSpec.model_validate_json(args.red.read_bytes())
                except ValidationError as error:
                    raise TaskInputError(f"red: invalid red: {_fields(error)}") from None
                except OSError:
                    raise TaskInputError("red: invalid red: the file could not be read") from None
            payload = accept(
                args.run_dir.absolute(),
                red=red,
                withdraw_red=args.no_red,
                red_timeout_seconds=args.red_timeout_seconds,
            )
            code = 0
        elif args.command in {"cleanup", "preserve"}:
            action = {"cleanup": cleanup, "preserve": preserve}[args.command]
            payload = action(args.run_dir.absolute())
            code = 1 if payload.get("retained") else 0
        else:
            template = args.template.resolve()
            if args.command == "check":
                payload = check(template, args.implement)
                code = 0
            elif args.command == "resubmit":
                payload = resubmit(
                    load_config(template, workflow=WORKFLOW), args.run_dir, args.attempt, args.output_dir.absolute()
                )
                code = exit_code_for(payload["verdict"])
            else:
                request = read_request(args.request)
                payload = run(
                    load(template, args.implement),
                    request,
                    args.output_dir.absolute(),
                    pinned=args.implement is not None,
                )
                code = exit_code_for(payload["verdict"])
    except AcceptRefused as error:
        refused: dict[str, Any] = {"status": "refused", "reason": str(error)}
        if error.isolation is not None:
            refused["isolation"] = error.isolation
        if error.red is not None:
            refused["red"] = error.red
        print(json.dumps(refused, ensure_ascii=False))
        return 1
    except worktree_isolation.IsolationFailed as error:
        # 隔離の失敗（status="failed"・stage・作った ref と D）をそのまま出す。終了コード 1
        print(json.dumps(error.result, ensure_ascii=False))
        return 1
    except LaunchFailed as error:
        return _error(error.reason, launched=True)
    except UnfinishedRequests as error:
        return _error(str(error), unfinished=error.paths, launched=False)
    except CheckoutAuditError as error:
        return _error(
            "checkout_audit: registered checkouts cannot be audited before launch",
            checkout_audit=[finding.model_dump(mode="json") for finding in error.findings],
            **prelaunch,
        )
    except (ConfigError, TaskInputError, RunnerError, OSError, subprocess.SubprocessError) as error:
        return _error(failure_reason(error), **prelaunch)
    print(json.dumps(payload, ensure_ascii=False))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
