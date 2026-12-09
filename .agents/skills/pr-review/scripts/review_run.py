#!/usr/bin/env python3
"""Prepare and complete one noninteractive PR review using the existing workspace helper."""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import re
import shlex
import stat
import subprocess
import sys
import tempfile
import time
import uuid
from collections.abc import Generator, Mapping, Sequence
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from types import ModuleType
from typing import Any, Literal, NamedTuple, Never, cast

# This CLI can be invoked from a different repository's review worktree.
ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT))
from tools.agent_runner.adapters.muse import observe_muse_identity  # noqa: E402
from tools.agent_runner.agy_identity import observe_agy_identity  # noqa: E402
from tools.agent_runner.models import BatchResult, Identity, Request, Runtime  # noqa: E402

BINDING_KEYS = ("run_id", "request_id", "agent_id", "role")
PREPARE_RUNTIMES = ("claude-code", "devin", "pi", "codex", "cursor", "agy", "muse")
SKILL_PATH = ".agents/skills/pr-review/SKILL.md"
EXECUTION_SECTION = "\n## Review timing\n\n<!-- pr-review:execution -->\n"
# 司令塔自身の自己レビュー（--self-review-planning）の binding。agent-runner の設定は担当名 self を予約している
SELF_AGENT = "self"
SELF_REVIEW_ROLE = "self-review"
# 司令塔の単独レビュー（--request・--self-review-planning の無い agy）の binding
STANDALONE_ROLE = "pr-review"
# run_roles.py が planning の隣に置く 1 回枠の証跡。復旧の証跡があればそちらを使う
SLOT_EVIDENCE = (
    ("recovery", "review-fix-planning/self-review-recovery/v1"),
    ("reservation", "review-fix-planning/self-review-reservation/v1"),
)
LOOP_SCHEMA = "pr-review-fix-loop/v1"
CYCLE_FILE = re.compile(r"cycle-([1-9][0-9]*)\.json")


def _workspace() -> ModuleType:
    path = Path(__file__).with_name("pr_review_workspace.py")
    spec = importlib.util.spec_from_file_location("review_workspace", path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


workspace = _workspace()
records = workspace._load_script("review_records", ROOT / ".agents/scripts/review_records.py")
record = workspace._load_script("review_run_record", Path(__file__).with_name("review_run_record.py"))
controllers = workspace._load_script("review_run_controller_runtimes", ROOT / ".agents/scripts/controller_runtimes.py")
FAILURES = (OSError, ValueError, RuntimeError, TypeError, KeyError, subprocess.SubprocessError)
TOOL_COMMIT_PATTERN = re.compile(r"[0-9a-f]{40}\Z")


Action = Literal["fix_draft", "fix_invocation", "retry_once", "stop"]


class Rejected(RuntimeError):
    def __init__(self, action: Action, problems: Sequence[dict[str, Any]], *, reason_code: str | None = None) -> None:
        self.action: Action = action
        self.problems = list(problems)
        self.reason_code = reason_code
        self.session_dir: Path | None = None
        if action == "fix_draft":
            message = "findings draft is invalid: " + "; ".join(f"{p['location']}: {p['message']}" for p in problems)
        else:
            message = "; ".join(str(p["message"]) for p in problems)
        super().__init__(message)


def rejected(action: Action, message: str, *, check: str, reason_code: str | None = None) -> Rejected:
    return Rejected(action, [{"check": check, "location": check, "message": message}], reason_code=reason_code)


def review_tool_changed(message: str, *, check: str = "target.review_tools", action: Action = "stop") -> Rejected:
    return rejected(action, message, check=check, reason_code="review_tool_changed")


def pinned_tool_commit_required(expected: str, actual: str | None) -> Rejected:
    return Rejected(
        "fix_invocation",
        [
            {
                "check": "invocation.tool_commit",
                "location": "--tool-commit",
                "message": f"run prepare from the invocation cwd's checkout with --tool-commit {expected}",
                "expected": expected,
                "actual": actual,
            }
        ],
    )


@contextmanager
def step(check: str, *, default: Action, retry_api: bool = False) -> Generator[None]:
    try:
        yield
    except Rejected:
        raise
    except Exception as error:  # noqa: BLE001 - 想定外の例外も工程名を添えて止める
        target = workspace.load_review_target()
        code = (
            getattr(error, "code", None) if isinstance(error, (workspace.WorkspaceError, target.TargetError)) else None
        )
        # state が object でないなど、呼び方を直しても解消しない内部エラーは止める。
        action: Action = (
            default
            if isinstance(error, (OSError, ValueError, RuntimeError, subprocess.SubprocessError, target.TargetError))
            else "stop"
        )
        if code == target.EXIT_USAGE:
            action = "fix_invocation"
        elif retry_api and code == target.EXIT_API:
            action = "retry_once"
        problems = (
            cast(Any, error).problems
            if isinstance(error, workspace.DraftRejected)
            else [{"check": f"{check}.error", "location": check, "message": str(error)}]
        )
        rejection = Rejected(action, problems)
        session_dir = getattr(error, "session_dir", None)
        if isinstance(session_dir, (str, Path)):
            rejection.session_dir = Path(session_dir)
        raise rejection from error


def review_tools_fields(value: Mapping[str, str] | None) -> dict[str, Any]:
    return {"review_tools": dict(value)} if value is not None else {}


def _startup_root() -> Path:
    """helper 自身の checkout と起動 cwd が同じ場所を指すことを確かめる。"""
    try:
        root = Path(ROOT).resolve(strict=True)
    except OSError as error:
        raise review_tool_changed(f"cannot read the review tool checkout: {error}") from error
    try:
        cwd = Path.cwd().resolve(strict=True)
    except OSError as error:
        raise review_tool_changed(
            f"cannot resolve the invocation cwd; run the helper from {root}: {error}",
            check="invocation.helper_location",
            action="fix_invocation",
        ) from error
    if cwd != root:
        raise review_tool_changed(
            f"run the review helper from its own checkout: {root} != {cwd}",
            check="invocation.helper_location",
            action="fix_invocation",
        )
    return root


def skill_digest(path: Path) -> str:
    """SKILL.md を読み、読めないときも版の不一致として扱う。"""
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError as error:
        raise review_tool_changed(f"cannot read the review skill {path}: {error}", check="target.skill") from error


def _tracked_tool_changes(root: Path) -> bool:
    """index と作業ツリーを読み取りだけで調べ、HEAD に対する追跡差分の有無を返す。

    `git diff <commit>` は既定で stat 情報を index へ書き戻すため使わない。
    `GIT_OPTIONAL_LOCKS=0` で追加のロックを禁じ、`--porcelain` で利用者の設定に
    影響されずに index と作業ツリーの両方の追跡差分を読む。
    `--ignore-submodules=untracked` は未追跡の submodule だけを除外する。
    `=all` だと index に新しく stage した gitlink まで差分から消える。
    `git status` は追跡パスの lstat に失敗しても stderr へ出して 0 で終わるため、
    stderr も検査の失敗として扱う。
    """
    result = subprocess.run(
        [
            "git",
            "-C",
            str(root),
            "status",
            "--porcelain",
            "--untracked-files=no",
            "--ignore-submodules=untracked",
        ],
        check=False,
        capture_output=True,
        text=True,
        env={**os.environ, "GIT_OPTIONAL_LOCKS": "0"},
    )
    if result.returncode or result.stderr.strip():
        raise review_tool_changed(f"cannot inspect the review tool checkout {root}: {result.stderr.strip()}")
    return bool(result.stdout.strip())


def verify_review_tools(root: Path, commit: str) -> None:
    """完全な commit と HEAD の一致、index と作業ツリーを含む追跡差分なしを読み取りだけで確かめる。"""
    if TOOL_COMMIT_PATTERN.fullmatch(commit) is None:
        raise review_tool_changed(f"review tool commit must be a full Git commit: {commit}")
    try:
        checkout = Path(root).resolve(strict=True)
    except OSError as error:
        raise review_tool_changed(f"cannot read the review tool checkout {root}: {error}") from error
    try:
        top = Path(str(workspace.git(checkout, "rev-parse", "--show-toplevel"))).resolve(strict=True)
        head = str(workspace.git(checkout, "rev-parse", "--verify", "HEAD^{commit}"))
        target = str(workspace.git(checkout, "rev-parse", "--verify", f"{commit}^{{commit}}"))
    except (OSError, workspace.WorkspaceError) as error:
        raise review_tool_changed(f"cannot read the review tool checkout {checkout}: {error}") from error
    if top != checkout:
        raise review_tool_changed(f"review tool checkout {checkout} is not a Git worktree root")
    if head != commit or target != commit:
        raise review_tool_changed(f"review tool checkout {checkout} is not at {commit}: HEAD is {head}")
    if _tracked_tool_changes(checkout):
        raise review_tool_changed(f"review tool checkout {checkout} has tracked changes")


def startup_review_tools(commit: str) -> dict[str, str]:
    """起動 checkout を指定 commit に固定し、後段へ渡す値を返す。"""
    root = _startup_root()
    with step("invocation.tool_commit", default="fix_invocation"):
        if TOOL_COMMIT_PATTERN.fullmatch(commit) is None:
            raise review_tool_changed(
                f"review tool commit must be a full Git commit: {commit}", action="fix_invocation"
            )
    verify_review_tools(root, commit)
    return {"commit": commit, "worktree": str(root)}


def requested_review_tools(args: argparse.Namespace) -> dict[str, str] | None:
    commit = getattr(args, "tool_commit", None)
    if commit is None:
        return None
    if not getattr(args, "request", None):
        raise rejected(
            "fix_invocation", "--tool-commit requires the runner's --request", check="invocation.tool_commit"
        )
    return startup_review_tools(commit)


def saved_review_tools(context: Mapping[str, Any]) -> dict[str, str] | None:
    value = context.get("review_tools")
    if value is None:
        return None
    if not isinstance(value, Mapping):
        raise workspace.WorkspaceError("state review_tools must be an object")
    data = cast(Mapping[str, object], value)
    commit, worktree = data.get("commit"), data.get("worktree")
    if not isinstance(commit, str) or not isinstance(worktree, str) or not worktree:
        raise workspace.WorkspaceError("state review_tools is missing its commit or worktree")
    return {"commit": commit, "worktree": worktree}


def verify_saved_review_tools(args: argparse.Namespace, context: Mapping[str, Any]) -> dict[str, str] | None:
    """state に保存した固定値を使い、呼び出し側による上書きを拒否する。"""
    if getattr(args, "tool_commit", None) is not None:
        raise rejected(
            "fix_invocation",
            "--tool-commit cannot override the version saved in the state",
            check="invocation.tool_commit",
        )
    saved = saved_review_tools(context)
    if saved is None:
        return None
    root = _startup_root()
    if not Path(saved["worktree"]).is_absolute() or Path(saved["worktree"]) != root:
        raise review_tool_changed(
            f"review helper is running from {root}, not the pinned checkout {saved['worktree']}",
            check="invocation.helper_location",
            action="fix_invocation",
        )
    verify_review_tools(root, saved["commit"])
    return saved


def read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise workspace.WorkspaceError(f"cannot read JSON {path}: {error}") from error


def command(argv: list[str]) -> str:
    result = subprocess.run(argv, check=False, text=True, capture_output=True)
    if result.returncode:
        raise workspace.WorkspaceError(f"{argv[0]} failed: {result.stderr.strip()}")
    return result.stdout


def _read_request(path: str) -> Request:
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError as error:
        raise rejected(
            "fix_invocation", f"cannot read --request {path}: {error}", check="invocation.request"
        ) from error
    return Request.model_validate_json(text)


def pinned_tool_commit(request_path: str) -> str | None:
    """ループの依頼文の末尾にある JSON ブロックだけから固定値を読む。"""
    prompt = _read_request(request_path).prompt.replace("\r\n", "\n").rstrip()
    _, opening, block = ("\n" + prompt).rpartition("\n```json\n")
    if not opening or not block.endswith("\n```"):
        return None
    try:
        value: object = json.loads(block.removesuffix("\n```"))
    except ValueError, RecursionError:
        return None
    if not isinstance(value, dict):
        return None
    parameters = cast(dict[str, object], value)
    commit = parameters.get("tool_commit")
    if {"tool_root", "skill", "helper"} <= parameters.keys() and isinstance(commit, str):
        if TOOL_COMMIT_PATTERN.fullmatch(commit.lower()) is not None:
            return commit
    return None


def _require_request_cwd(request: Request) -> None:
    expected = request.work_dir.resolve(strict=True)
    with step("invocation.cwd", default="fix_invocation"):
        cwd = Path.cwd().resolve(strict=True)
    if cwd != expected:
        raise rejected("fix_invocation", f"run from the request's invocation cwd: {expected}", check="invocation.cwd")


def _binding(request: Request) -> dict[str, str]:
    return {key: str(getattr(request, key)) for key in BINDING_KEYS}


def request_binding(path: str | None) -> dict[str, str]:
    if path is None:
        return dict.fromkeys(BINDING_KEYS, "unknown")
    request = _read_request(path)
    _require_request_cwd(request)
    if request.result_shape != "json":
        raise workspace.WorkspaceError("noninteractive review requires request result_shape=json")
    return _binding(request)


def request_deadline(path: str) -> float:
    return Request.model_validate_json(Path(path).read_text(encoding="utf-8")).deadline_seconds


def runner_child() -> bool:
    """agent-runner が起動した試行の中なら真。runner は子に必ずどちらかの環境変数を設定する。"""
    return bool(os.environ.get("AGENT_RUNNER_DEPTH") or os.environ.get("AGENT_RUNNER_RUNS"))


def observed_model(runtime: Runtime, supplied: str | None) -> tuple[str | None, str]:
    if runtime == "codex":
        if supplied is not None:
            raise rejected(
                "fix_invocation",
                "Codex model must come from the current rollout, not --model-name",
                check="invocation.model_name",
            )
        return None, "unknown"
    if runtime == "pi":
        provider, model = os.environ.get("PI_PROVIDER"), os.environ.get("PI_MODEL")
        if not provider or not model:
            raise workspace.WorkspaceError("PI_PROVIDER and PI_MODEL must both be observed in this runtime")
        if supplied is not None and supplied != model:
            raise rejected(
                "fix_invocation", "--model-name does not match this runtime's PI_MODEL", check="invocation.model_name"
            )
        return model, provider
    if not supplied:
        raise workspace.WorkspaceError("exact runtime model is unavailable; fail without asking a question")
    return supplied, "unknown"


def observe_attempt_identity(runtime: Runtime, request: Path, *, work_dir: Path) -> Identity:
    """同じ試行の開始情報を読み取る。受け取りの照合でも同じ観測処理を使う。"""
    observers = {"agy": observe_agy_identity, "muse": observe_muse_identity}
    return observers[runtime](request, work_dir=work_dir)


def observed_review_identity(runtime: Runtime, request: str, supplied: str | None) -> Identity:
    identity = observe_attempt_identity(runtime, Path(request), work_dir=Path.cwd())
    if supplied is not None and supplied != identity.model:
        raise rejected(
            "fix_invocation",
            f"--model-name does not match the model observed at {runtime} startup",
            check="invocation.model_name",
        )
    return identity


# --- 司令塔自身の自己レビュー（--self-review-planning） ------------------------------------------------------------


def self_review_refusal(message: str) -> Rejected:
    return rejected("fix_invocation", message, check="prepare.self_review")


def require_self_review_invocation(args: argparse.Namespace) -> None:
    """司令塔自身の経路の呼び方と、司令塔の登録を確かめる。対象を解決する前に止める。"""
    if args.request is not None or getattr(args, "tool_commit", None) is not None:
        raise self_review_refusal("--self-review-planning cannot be combined with --request or --tool-commit")
    if args.review_commit is None or not getattr(args, "self_review_owner", None):
        raise self_review_refusal("--self-review-planning requires --review-commit and --self-review-owner")
    entry = controllers.CONTROLLER_RUNTIMES.get(args.runtime)
    if entry is None or not entry.self_review:
        raise self_review_refusal(
            f"{args.runtime} is not registered as a controller that reviews its own fixes ({controllers.REGISTRY})"
        )


def self_review_model(runtime: Runtime, supplied: str | None) -> tuple[str | None, str]:
    """レビュー時点のモデルと provider。取得元が無ければ未観測の値にし、観測元の矛盾は拒否する。

    開始時に申告したモデル（run.json の controller.model）は、今も有効と確かめられないので使わない。
    agy は試行の init が無いので observe_attempt_identity を呼ばない。
    """
    if supplied is not None:
        try:
            controllers.resolve(runtime, supplied)
        except controllers.ControllerError as error:
            raise rejected("fix_invocation", str(error), check="invocation.model_name") from error
    unobserved = cast(str, controllers.unobserved_model(runtime))
    if runtime == "codex":
        if supplied is None and not os.environ.get("CODEX_THREAD_ID"):
            return unobserved, "unknown"
        return observed_model(runtime, supplied)
    if runtime == "pi" and (os.environ.get("PI_PROVIDER") or os.environ.get("PI_MODEL")):
        return observed_model(runtime, supplied)
    return supplied or unobserved, "unknown"


def _read_slot_json(path: Path, what: str) -> tuple[dict[str, Any], bytes]:
    """symlink をたどらず、通常のファイルだけを JSON object として読む。FIFO でも待たない。"""
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(descriptor, "rb") as stream:
            if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                raise self_review_refusal(f"{what} must be a regular file: {path}")
            data = stream.read()
        value: object = json.loads(data)
    except (OSError, ValueError, RecursionError) as error:
        raise self_review_refusal(f"cannot read {what} {path}: {error}") from error
    if not isinstance(value, dict):
        raise self_review_refusal(f"{what} must be a JSON object: {path}")
    return cast(dict[str, Any], value), data


def _loop_record(path: Path, kind: str) -> dict[str, Any]:
    document, _data = _read_slot_json(path, f"loop {kind}")
    if document.get("schema") != LOOP_SCHEMA or document.get("kind") != kind:
        raise self_review_refusal(f"{path} is not a pr-review-fix-loop {kind} record")
    return document


def _round_record(review_dir: Path, owner: str, pr: Mapping[str, Any]) -> dict[str, Any] | None:
    """review-fix-planning が残した ROUND_DIR の作成の記録を読む。まだ無ければ None。"""
    path = review_dir / "verified" / "round-dirs" / f"{Path(owner).name}.json"
    if not os.path.lexists(path):
        return None
    document, _data = _read_slot_json(path, "round-dir record")
    if (
        document.get("schema") != "review-fix-planning/round-dir/v1"
        or document.get("round_dir") != owner
        or document.get("pr") != f"{pr['repository']}#{pr['number']}"
    ):
        raise self_review_refusal(f"{path} is not the round-dir record of --self-review-owner")
    return document


def require_planning_cycle(
    review_dir: Path,
    pr: Mapping[str, Any],
    runtime: str,
    source_head: str,
    *,
    expected: Mapping[str, Any] | None = None,
) -> None:
    """この PR のループで、この runtime の司令塔が進めている run が source_head のサイクルを計画中であること。"""
    lock = _loop_record(review_dir / "loop" / "lock.json", "lock")
    run_dir = lock.get("run_dir")
    if not isinstance(run_dir, str) or not Path(run_dir).is_absolute():
        raise self_review_refusal("the loop lock does not name an absolute run_dir")
    if expected is not None and run_dir != expected["run"]:
        raise self_review_refusal(f"the round-dir record names another loop run: {run_dir}")
    run = _loop_record(Path(run_dir) / "run.json", "run")
    run_pr, controller = run.get("pr"), run.get("controller")
    if (
        run.get("run_id") != lock.get("run_id")
        or run.get("state") != "running"
        or not isinstance(run_pr, dict)
        or {key: cast(dict[str, Any], run_pr).get(key) for key in pr} != pr
        or not isinstance(controller, dict)
        or cast(dict[str, Any], controller).get("runtime") != runtime
    ):
        raise self_review_refusal(f"the PR's loop has no running run of a {runtime} controller: {run_dir}")
    try:
        numbers = [
            int(found.group(1)) for entry in Path(run_dir).iterdir() if (found := CYCLE_FILE.fullmatch(entry.name))
        ]
    except OSError as error:
        raise self_review_refusal(f"cannot list the loop cycles in {run_dir}: {error}") from error
    if not numbers:
        raise self_review_refusal(f"the loop run has no cycle: {run_dir}")
    cycle_number = max(numbers)
    if expected is not None and cycle_number != expected["cycle"]:
        raise self_review_refusal(f"the round-dir record names another planning cycle: {run_dir}")
    cycle = _loop_record(Path(run_dir) / f"cycle-{cycle_number}.json", "cycle")
    if (
        cycle.get("run_id") != run.get("run_id")
        or cycle.get("state") != "planning"
        or cycle.get("head") != source_head
    ):
        raise self_review_refusal(f"the loop's latest cycle is not planning {source_head[:12]}: {run_dir}")


def _slot_evidence(planning: Path) -> tuple[Path, dict[str, Any]]:
    for suffix, schema in SLOT_EVIDENCE:
        path = planning.with_name(f"{planning.name}.{suffix}")
        if not os.path.lexists(path):
            continue
        evidence, _data = _read_slot_json(path, f"self-review {suffix} evidence")
        if evidence.get("schema") != schema:
            raise self_review_refusal(f"self-review {suffix} evidence has an unknown schema: {path}")
        return path, evidence
    raise self_review_refusal(f"run_roles.py has not reserved the self-review slot for {planning}")


def verify_self_review_slot(
    args: argparse.Namespace, target: Mapping[str, Any]
) -> tuple[dict[str, str], dict[str, str]]:
    """run_roles.py が残した 1 回枠の証跡とその出力に結び付くことを、読み取りだけで確かめる。

    返すのは司令塔自身の binding と、state の run_context.self_review に残す値。
    """
    pr = {"repository": target["repository"], "number": target["number"]}
    review_dir = Path(target["review_dir"])
    planning = Path(args.self_review_planning)
    try:
        inside = planning.is_absolute() and (
            planning.parent.resolve(strict=True) == (review_dir / "verified").resolve(strict=True)
        )
    except OSError:
        inside = False
    if not inside:
        raise self_review_refusal(f"--self-review-planning must be an absolute path in {review_dir / 'verified'}")
    document, _data = _read_slot_json(planning, "planning")
    try:
        record.findings.validate_document(document)
    except record.findings.FindingsError as error:
        raise self_review_refusal(f"planning is not a valid review-findings document: {error}") from error
    source_head = document.get("reviewed_head")
    if (
        document.get("schema") != "review-findings/v2"
        or document.get("kind") != "planning"
        or document.get("pr") != pr
        or not isinstance(source_head, str)
        or planning.name != f"{source_head[:12]}.planning.json"
    ):
        raise self_review_refusal(f"--self-review-planning is not this PR's v2 planning: {planning}")
    round_record = _round_record(review_dir, args.self_review_owner, pr)
    standalone_round = (
        round_record is not None and round_record["run"] == round_record["round_dir"] and round_record["cycle"] is None
    )
    if standalone_round:
        if runner_child():
            raise self_review_refusal("inside an agent-runner attempt, a standalone self-review round is not accepted")
    else:
        require_planning_cycle(review_dir, pr, args.runtime, source_head, expected=round_record)

    evidence_path, evidence = _slot_evidence(planning)
    identity = {"pr": pr, "source_head": source_head, "revision": args.review_commit}
    if any(evidence.get(key) != value for key, value in identity.items()):
        raise self_review_refusal(f"the slot evidence is for another PR, source head or revision: {evidence_path}")
    if evidence.get("owner_id") is None or evidence.get("owner_id") != args.self_review_owner:
        raise self_review_refusal(f"the slot evidence is not owned by --self-review-owner: {evidence_path}")
    output = evidence.get("output_dir")
    if not isinstance(output, str) or "\x00" in output or not Path(output).is_absolute():
        raise self_review_refusal(f"the slot evidence does not name an absolute output_dir: {evidence_path}")

    roles_path = Path(output) / "roles.json"
    roles, roles_data = _read_slot_json(roles_path, "roles.json")
    request = roles.get("request")
    if roles.get("rejection") is not None:
        raise self_review_refusal(f"run_roles.py rejected this batch; do not perform its self prompts: {roles_path}")
    if not isinstance(request, dict) or any(
        cast(dict[str, Any], request).get(key) != value for key, value in identity.items()
    ):
        raise self_review_refusal(f"roles.json is for another PR, source head or revision: {roles_path}")
    try:
        batch = BatchResult.model_validate_json(json.dumps(roles.get("batch")))
    except ValueError as error:
        raise self_review_refusal(f"roles.json has no valid runner batch: {roles_path}: {error}") from error
    results = [result for result in batch.results if result.role == SELF_REVIEW_ROLE]
    prompts = roles.get("self_prompts")
    if (
        len(results) != 1
        or results[0].state != "self"
        or results[0].requested_agent != SELF_AGENT
        or results[0].actual_agent != SELF_AGENT
        or results[0].attempts != []
        or not isinstance(prompts, dict)
        or SELF_REVIEW_ROLE not in prompts
    ):
        raise self_review_refusal(f"roles.json does not assign the self-review to the controller itself: {roles_path}")
    binding = {
        "run_id": batch.run_id,
        "request_id": results[0].request_id,
        "agent_id": SELF_AGENT,
        "role": SELF_REVIEW_ROLE,
    }
    context = {
        "planning_file": str(planning),
        "evidence": str(evidence_path),
        "roles_path": str(roles_path),
        "roles_sha256": hashlib.sha256(roles_data).hexdigest(),
    }
    return binding, context


def fetch_records_comments(target: dict[str, Any]) -> Any:
    endpoint = f"repos/{target['repository']}/issues/{target['number']}/comments"
    text = command(["gh", "api", "--paginate", "--slurp", endpoint])
    try:
        return json.loads(text)
    except ValueError as error:
        raise workspace.WorkspaceError("PR comments API did not return JSON") from error


def read_records(target: dict[str, Any], payload: Any) -> dict[str, Any]:
    comments = records.comments_from_api(payload)
    return dict(
        records.read_state(comments, expected_pr={"repository": target["repository"], "number": target["number"]})
    )


def utc_now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def run_record_path(parent: Path, state: Mapping[str, Any] | None) -> Path | None:
    """state に書いた実行記録のパス。記録を持たない state（この変更より前のセッション）なら None。"""
    context = cast(dict[str, Any], (state or {}).get("run_context") or {})
    relative = context.get("run_record")
    if not relative or state is None:
        return None
    return record.safe_record_path(parent, str(relative), str(state["pr_repo"]))


def locate_record(parent: Path, state: Mapping[str, Any]) -> tuple[Path | None, str | None]:
    """run_record_path の失敗も、レビューの結果を変えない記録の失敗として返す。"""
    try:
        return run_record_path(parent, state), None
    except (*FAILURES, AttributeError) as error:
        return None, f"run record not updated: {error}"


def record_update(parent: Path, path: Path | None, change: Any) -> str | None:
    """実行記録を更新する。失敗してもレビューの結果は変えず、理由を返す（4.1 節）。"""
    if path is None:
        return None
    try:
        record.update(parent, path, change)
    except Exception as error:  # noqa: BLE001 - 記録の失敗で元の結果を上書きしない
        return f"run record not updated: {error}"
    return None


def record_fields(path: Path | None, error: str | None) -> dict[str, Any]:
    fields: dict[str, Any] = {"run_record": str(path) if path is not None else None}
    if error is not None:
        fields["run_record_error"] = error
    return fields


def helper_write_exceptions(
    *,
    tool_root: Path,
    parent: Path,
    parent_git: Path,
    review_dir: str,
    number: int,
    source_git: Path | None = None,
    pinned: bool = False,
) -> tuple[str, ...]:
    """この helper が管理する書き込み先。呼び出し側が runner の作業範囲の指示に、許可する例外として載せる。

    writes=False は、レビュー対象・どの checkout の追跡ファイル・他の担当の成果を変えないという意味で、
    ここに挙げる helper の書き込みはそれに当たらない（references/noninteractive.md）。loop の inspect と
    review-fix-planning の self-review が使う。パスを事前に決められるものは、パスを行の先頭に置く。

    review_dir は保存先のディレクトリで、ブランチ名を知らない呼び出し側は ``#<PR>-*`` のパターンを渡す。
    source_git は ``--source-root`` の checkout の Git の共有ディレクトリ。親（parent_git）と違えば、
    helper は review 用の worktree・ref・オブジェクトをそちらに書き、親には保存ロックだけを書く。
    pinned は新しい run の inspect で、レビュアーが起動した cwd（runner の attempt worktree）の
    skill・参照文書・helper を使う場合に真にする。そのときは tool_root を読む場所として挙げない。
    """
    worktree_data = (
        "the Git objects, refs and worktree registrations that the helper adds and removes for its review worktree"
    )
    if source_git is None or source_git == parent_git:
        git_data = (
            f"{parent_git}: the helper's save lock (pr-review-save.lock) and {worktree_data} (a submodule's Git data "
            "is here too; a repository without a checkout here is cloned inside the helper's session instead)",
        )
    else:
        git_data = (
            f"{parent_git / 'pr-review-save.lock'}: the helper's save lock",
            f"{source_git}: {worktree_data} in the --source-root checkout",
        )
    scratch = (
        f"{parent / 'tmp/agents'}/pr-review-scratch-{number}.*: one scratch directory created with "
        "agent_tmp.py mkdir as pr-review allows; remove it when it is no longer needed"
    )
    if pinned:
        skill_location = (
            "the directory you were launched in (the runner's worktree) that holds the pinned pr-review skill, "
            "its references and its helper at run.tool_commit: read them there and do not edit them"
        )
    else:
        skill_location = (
            f"{tool_root}: the source checkout (tool_root) that holds the pr-review skill, its references and its "
            "helper. Read them and run the helper from there; do not edit it"
        )
    return (
        skill_location,
        f"{review_dir}: the run records and the saved review and candidates that the helper writes; "
        "do not edit them by hand",
        *git_data,
        scratch,
        f"the session that the helper's prepare creates (pr-review-{number}-* in the temporary directory): "
        "its review worktree, backup and state belong to the helper. Write only the "
        "draft and findings_draft that prepare returns, and leave no files in the review worktree",
        f"{tool_root / 'tools/devenv/.venv'} and uv's cache: the environment that "
        "`uv run --project <tool_root>/tools/devenv --locked` maintains",
    )


class Facts:
    """失敗時にも返せるように、操作の途中で確定した情報を保持する。"""

    def __init__(self) -> None:
        self.binding: dict[str, str] | None = None
        self.review_tools: dict[str, str] | None = None
        self.target: dict[str, Any] | None = None
        self.commit: str | None = None
        self.session_dir: Path | None = None
        self.session: dict[str, Any] | None = None
        self.state_file: str | None = None
        self.state: dict[str, Any] | None = None
        self.parent: Path | None = None
        self.record_path: Path | None = None
        self.record_error: str | None = None
        self.stage: str | None = None
        self.inspect_drafts = True
        self.started_monotonic: float | None = None
        self.review_seconds: float | None = None
        self.save_started: float | None = None
        # 司令塔自身の自己レビューで公開を取り消せなかった成果と、取り消す前に済んだ後片付けの結果
        self.kept_outputs: list[Path] = []
        self.cleanup: dict[str, Any] | None = None

    def load_state(self, state_file: str) -> tuple[Path, dict[str, Any]]:
        self.state_file = state_file
        parent, state = workspace.load_state(state_file)
        self.parent, self.state = parent, state
        self.session_dir = Path(state["worktree"]).parent
        self.record_path, self.record_error = locate_record(parent, state)
        return parent, state


def _create_run_record(
    parent: Path,
    target: dict[str, Any],
    *,
    started_at: str,
    model_name: str,
    suffix: str,
    review_commit: str | None,
    reviewer: dict[str, Any],
) -> Path:
    try:
        path = record.safe_record_path(
            parent, record.record_relative(target, started_at, model_name, suffix), str(target["repository"])
        )
        record.create(
            parent,
            path,
            record.started_document(
                target=target,
                review_kind="commit" if review_commit else "pr_head",
                reviewed_head=review_commit or target["head_sha"],
                reviewer=reviewer,
                started_at=started_at,
            ),
        )
        return path
    except FAILURES as error:
        raise workspace.WorkspaceError(f"cannot write run record: {error}") from error


@step("prepare", default="stop")
def prepare(args: argparse.Namespace, facts: Facts | None = None) -> dict[str, Any]:
    facts = facts if facts is not None else Facts()
    started_at, started_monotonic = utc_now(), time.monotonic()
    facts.started_monotonic = started_monotonic
    # 司令塔自身の自己レビュー。入る条件は run_roles.py が残した 1 回枠とその出力に結び付くことだけである
    self_planning = getattr(args, "self_review_planning", None)
    with step("prepare.self_review", default="fix_invocation"):
        if self_planning is not None:
            require_self_review_invocation(args)
        elif getattr(args, "self_review_owner", None) is not None:
            raise self_review_refusal("--self-review-owner requires --self-review-planning")
    with step("prepare.runtime", default="fix_invocation"):
        if args.request is not None:
            if args.runtime not in PREPARE_RUNTIMES:
                raise rejected(
                    "fix_invocation",
                    f"{args.runtime} is not registered for a requested review ({', '.join(PREPARE_RUNTIMES)})",
                    check="prepare.runtime",
                )
        else:
            if runner_child():
                raise rejected(
                    "fix_invocation",
                    "inside an agent-runner attempt, pass --request for the current attempt",
                    check="prepare.runtime",
                )
            if args.runtime not in controllers.CONTROLLER_RUNTIMES:
                raise rejected(
                    "fix_invocation",
                    f"{args.runtime} is not registered as a controller ({controllers.REGISTRY})",
                    check="prepare.runtime",
                )
    with step("prepare.request", default="fix_invocation"):
        binding = facts.binding = request_binding(args.request)
        if args.request:
            pinned = pinned_tool_commit(args.request)
            supplied = getattr(args, "tool_commit", None)
            if pinned is not None and pinned != supplied:
                raise pinned_tool_commit_required(pinned, supplied)
    with step("prepare.review_tools", default="stop"):
        review_tools = facts.review_tools = requested_review_tools(args)
    with step("prepare.model_name", default="fix_invocation"):
        session_id = "unknown"
        if self_planning is not None or args.request is None:
            model, provider = self_review_model(args.runtime, args.model_name)
        elif record.source_identity.requires_runner_identity(args.runtime):
            observed = observed_review_identity(args.runtime, args.request, args.model_name)
            model, provider = observed.model, "unknown"
            session_id = observed.session_id or "unknown"
        else:
            model, provider = observed_model(args.runtime, args.model_name)
        model_name, _source = workspace.resolve_runtime_model_name(model)
    with step("prepare.review_commit", default="fix_invocation"):
        workspace.require_review_commit_format(args.review_commit)
    if args.source_root == "":
        raise rejected("fix_invocation", "--source-root must not be empty", check="prepare.source_root.error")
    with step("prepare.target", default="stop"):
        parent = facts.parent = workspace._target_call("default_parent_root")
        target = facts.target = workspace.resolve_prepare_target(
            args.pr,
            parent_root=parent,
            source_root=args.source_root,
            source_root_check=step("prepare.source_root", default="fix_invocation"),
        )
        facts.commit = args.review_commit or target["head_sha"]
    self_review: dict[str, str] | None = None
    if self_planning is not None:
        with step("prepare.self_review", default="fix_invocation"):
            binding, self_review = verify_self_review_slot(args, target)
        facts.binding = binding
    standalone_controller = args.runtime == "agy" and args.request is None and self_planning is None
    if standalone_controller:
        binding = facts.binding = {
            "run_id": uuid.uuid4().hex,
            "request_id": uuid.uuid4().hex,
            "agent_id": SELF_AGENT,
            "role": STANDALONE_ROLE,
        }
    with step("prepare.skill", default="stop"):
        skill = {"path": SKILL_PATH, "sha256": skill_digest(ROOT / SKILL_PATH)}
    provenance = {
        **binding,
        "provider": provider,
        "effort": "unknown",
        "session_id": session_id,
        "cli_version": "unknown",
        "skills": [skill],
    }
    identity = {"model": model or model_name, "runtime": args.runtime, "provenance": provenance}
    # 外部担当と同じ規則で、保存名に agent_id を含める（単独の /pr-review の保存先と重ならない）
    agent = binding["agent_id"] if args.request or self_review is not None else None
    # 記録の reviewed_head は完全なハッシュなので、create と同じ検査を記録より先に行う
    with step("prepare.artifact_name", default="fix_invocation"):
        workspace.artifact_model(model_name, args.review_commit, agent)
        workspace.require_new_artifact_names(model_name, agent)
    # 記録の名前にセッションの接尾辞を使うので、セッションの名前を先に決めて create に渡す
    session_name, suffix = record.new_session_name(int(target["number"]))
    comments_path = args.records_comments
    with step("prepare.records_comments", default="fix_invocation"):
        comments_payload = read_json(Path(comments_path)) if comments_path is not None else None
    if args.temp_root is None:
        temp_root = Path(tempfile.gettempdir()).resolve()
    else:
        with step("prepare.temp_root", default="fix_invocation"):
            if not args.temp_root:
                raise workspace.WorkspaceError("--temp-root must not be empty")
            temp_root = Path(args.temp_root).resolve()
            temp_root.mkdir(parents=True, exist_ok=True)
            if not os.access(temp_root, os.W_OK | os.X_OK):
                raise workspace.WorkspaceError(f"--temp-root is not writable: {temp_root}")
    with step("prepare.run_record", default="stop"):
        record_path = facts.record_path = _create_run_record(
            parent,
            target,
            started_at=started_at,
            model_name=model_name,
            suffix=suffix,
            review_commit=args.review_commit,
            reviewer=identity,
        )
    facts.stage = "prepare"
    with step("prepare.records", default="stop"):
        if comments_path is None:
            comments_payload = fetch_records_comments(target)
        decision_state = read_records(target, comments_payload)
    with step("prepare.session", default="stop"):
        session = facts.session = cast(
            dict[str, Any],
            workspace.create_from_target(
                argparse.Namespace(
                    model_name=model,
                    review_commit=args.review_commit,
                    source_root=args.source_root,
                    temp_root=str(temp_root),
                    session_dir=str(temp_root / session_name),
                    artifact_agent=agent,
                ),
                json.dumps(target),
                review_commit_check=step("prepare.review_commit", default="fix_invocation"),
            ),
        )
    state_file = Path(session["state_file"])
    facts.state_file = str(state_file)
    facts.session_dir = state_file.parent
    _parent, state = workspace.load_state(str(state_file))
    facts.state = state
    reviewer = {**identity, "review_file": session["review_file"]}
    context = {
        "binding": binding,
        "request_path": str(Path(args.request).resolve(strict=True)) if args.request else None,
        "request_sha256": workspace.file_digest(Path(args.request)) if args.request else None,
        "started_at": started_at,
        "started_monotonic": started_monotonic,
        "reviewer": reviewer,
        "skill": skill,
        "run_record": PurePosixPath(record_path.relative_to(parent)).as_posix(),
    }
    state["run_context"] = context
    if review_tools is not None:
        context["review_tools"] = review_tools
    if self_review is not None:
        context["self_review"] = self_review
    if standalone_controller:
        context["standalone_controller"] = True
    workspace.write_json(state_file, state)
    base_ref = target["base_ref"]
    # Keep the base private to this owned worktree, including during concurrent reviews.
    worktree = Path(session["worktree"])
    ref = "refs/worktree/pr-review-base"
    workspace.git(
        worktree,
        "fetch",
        "--quiet",
        "--no-write-fetch-head",
        "--no-tags",
        "--refmap=",
        "origin",
        f"+refs/heads/{base_ref}:{ref}",
    )
    base = workspace.git(worktree, "merge-base", ref, state["commit"])
    document: dict[str, Any] = {
        "schema": "review-findings/v2",
        "kind": "candidates",
        "source": "reviewer",
        "pr": {"repository": target["repository"], "number": target["number"]},
        "reviewed_head": state["commit"],
        "base": base,
        "reviewer": reviewer,
        "skill": skill,
        "timing": {"started_at": started_at, "finished_at": started_at, "seconds": None, "waiting_seconds": None},
        "coverage": {"read": [], "checks": [], "declined": []},
        "findings": [],
        "unverified_candidates": [],
    }
    context["immutable"] = {
        key: document[key]
        for key in (
            "schema",
            "kind",
            "source",
            "pr",
            "reviewed_head",
            "base",
            "reviewer",
            "skill",
        )
    }
    fingerprint = state["destination_fingerprint"]
    inputs = {
        "request": (
            {"sha256": context["request_sha256"], "deadline_seconds": request_deadline(args.request)}
            if args.request
            else None
        ),
        "previous_review": {"sha256": fingerprint["sha256"]} if fingerprint["kind"] == "file" else None,
        "records": record.records_input(decision_state),
        "diff": record.diff_input(worktree, str(base), state["commit"]),
    }
    context["prepared_monotonic"] = time.monotonic()
    workspace.write_json(state_file, state)
    workspace.write_json(Path(session["findings_draft"]), document)
    record_error = record_update(
        parent,
        record_path,
        record.mark_prepared(
            mode="Update" if state["previous_review"] is not None else "Initial",
            base=str(base),
            inputs=inputs,
            prepare_seconds=context["prepared_monotonic"] - started_monotonic,
        ),
    )
    return {
        **session,
        **binding,
        **review_tools_fields(review_tools),
        "status": "prepared",
        "repository": target["repository"],
        "pr_number": target["number"],
        "pr_url": target["url"],
        "base": base,
        "short_head": state["commit"][:12],
        "started_at": started_at,
        "reviewer": reviewer,
        "records": decision_state,
        "diff_command": ["git", "-C", session["worktree"], "diff", "--find-renames", f"{base}..{state['commit']}"],
        **record_fields(record_path, record_error),
    }


def retained_paths(state: Mapping[str, Any]) -> dict[str, str]:
    paths: dict[str, str] = {}
    worktree, draft, pr_number = state.get("worktree"), state.get("draft"), state.get("pr_number")
    if isinstance(worktree, str):
        paths.update(worktree=worktree, session_dir=str(Path(worktree).parent))
    if isinstance(draft, str):
        paths["draft"] = draft
    if type(pr_number) is int and pr_number > 0:
        paths["pr_ref"] = workspace.pinned_review_ref(pr_number)
    return paths


def _state_context(state: Mapping[str, Any] | None) -> Mapping[str, Any]:
    context = (state or {}).get("run_context")
    return cast(Mapping[str, Any], context) if isinstance(context, Mapping) else {}


def result_fields(state: dict[str, Any] | None = None) -> dict[str, Any]:
    context = _state_context(state)
    binding = context.get("binding")
    fields: dict[str, Any] = {
        "schema_version": 1,
        **(binding if isinstance(binding, Mapping) else dict.fromkeys(BINDING_KEYS, "unknown")),
        "repository": (state or {}).get("pr_repo"),
        "pr_number": (state or {}).get("pr_number"),
        "pr_head": (state or {}).get("pr_head"),
        "reviewed_head": (state or {}).get("commit"),
        "review_file": None,
        "findings_file": None,
        "active_findings": None,
        "cleanup": "not_attempted",
        "cleanup_details": None,
        "retained_paths": None,
        "reason": None,
    }
    saved = context.get("review_tools")
    if isinstance(saved, Mapping):
        fields["review_tools"] = dict(cast(Mapping[str, str], saved))
    return fields


def _complete_draft_paths(state: Mapping[str, Any], state_file: str) -> tuple[Path, Path]:
    """固定パスの内側にある通常ファイルだけを扱う。不在は読み取り時に診断する。"""
    backup_dir = Path(state["backup_dir"])
    expected_backup = Path(state_file).resolve(strict=True).parent / "review-backup"
    if backup_dir != expected_backup or backup_dir.resolve(strict=True) != expected_backup:
        raise workspace.WorkspaceError("backup directory does not match the pinned session path")
    artifact = {
        "pr_number": state["pr_number"],
        "repository": workspace.session_repository(state),
        "review_commit": state.get("review_commit"),
        "agent_id": state.get("artifact_agent"),
    }
    draft, destination = workspace.review_artifact_paths(
        backup_dir, state["head_branch"], state["model_name"], **artifact
    )
    findings, _destination = workspace.findings_artifact_paths(
        backup_dir, state["head_branch"], state["model_name"], commit=state["commit"], **artifact
    )
    if str(draft) != state["draft"] or destination != state["destination"]:
        raise workspace.WorkspaceError("draft or destination does not match the pinned review path")
    for path in (draft, findings):
        if not path.resolve(strict=False).is_relative_to(backup_dir):
            raise workspace.WorkspaceError(f"draft path escapes the session backup directory: {path}")
        try:
            mode = path.lstat().st_mode
        except FileNotFoundError:
            continue  # 固定パスに無いだけならレビュアーが直せる。
        if not stat.S_ISREG(mode):
            raise workspace.WorkspaceError(f"draft must be a regular file, not a symlink or directory: {path}")
    return draft, findings


def _complete_draft_contents(
    draft: Path,
    findings: Path,
    state: Mapping[str, Any],
    context: Mapping[str, Any],
    timing: Mapping[str, Any],
) -> tuple[str, dict[str, Any]]:
    problems: list[dict[str, Any]] = []
    markdown = None
    try:
        text = draft.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as error:
        problems.append({"check": "draft.read", "location": "markdown", "message": str(error)})
    else:
        execution = {
            "reviewer": context["reviewer"],
            "timing": timing,
            "pr_head": state["pr_head"],
            "reviewed_head": state["commit"],
            "review_kind": "commit" if state.get("review_commit") else "pr_head",
        }
        # 保存する本文そのもので照合し、呼び直しでも timing を重ねない。
        markdown = text.split(EXECUTION_SECTION, 1)[0].rstrip() + EXECUTION_SECTION
        markdown += "```json\n" + json.dumps(execution, ensure_ascii=False, indent=2) + "\n```\n"

    document: dict[str, Any] | None = None
    try:
        document = {**workspace.read_findings_draft(findings), "timing": timing}
    except workspace.DraftRejected as error:
        problems.extend(error.problems)

    problems.extend(workspace.findings_draft_problems(document, markdown, state, state["model_name"]))
    if problems:
        raise workspace.DraftRejected(problems)
    assert markdown is not None and document is not None  # 読めなければ上の problems に入っている。
    return markdown, document


def _complete_history(state: Mapping[str, Any] | None) -> list[dict[str, Any]]:
    history = _state_context(state).get("complete_history")
    if not isinstance(history, list):
        return []
    return [cast(dict[str, Any], item) for item in cast(list[object], history) if isinstance(item, dict)]


def _known_draft_paths(state: Mapping[str, Any] | None, state_file: str | None) -> tuple[Path | None, Path | None]:
    if state is not None and state_file is not None:
        try:
            return _complete_draft_paths(state, state_file)
        except Exception:  # noqa: BLE001 - エラーの説明のためにも検査に通らないパスは読まない
            pass
    return None, None


def _is_regular(path: Path) -> bool:
    try:
        return stat.S_ISREG(path.lstat().st_mode)
    except OSError, ValueError:
        return False


def _draft_digest(path: Path | None) -> str | None:
    if path is not None and _is_regular(path):
        try:
            return workspace.file_digest(path)
        except OSError:
            pass
    return None


def _append_complete_rejection(
    error: Rejected, state: dict[str, Any], context: dict[str, Any], state_file: str
) -> None:
    errors = error.problems
    checks = ",".join(sorted({item["check"] for item in errors}))
    draft, findings = _known_draft_paths(state, state_file)
    context["complete_history"] = [
        *_complete_history(state),
        {
            "signature": f"complete:{error.action}:{checks}",
            "means": "complete",
            "result": "rejected",
            "at": utc_now(),
            "action": error.action,
            "draft_sha256": _draft_digest(draft),
            "findings_sha256": _draft_digest(findings),
            "errors": [{key: item[key] for key in ("check", "location", "message")} for item in errors],
        },
    ]
    workspace.write_json(Path(state_file).resolve(strict=True), state)


def _history_action(item: Mapping[str, Any]) -> object:
    # 固定していない旧 state からの呼び直しでも、使った回数は数え直さない。
    if "action" in item:
        return item["action"]
    legacy = item.get("classification")
    if isinstance(legacy, str):
        return {"draft": "fix_draft", "invocation": "fix_invocation", "transient": "retry_once"}.get(legacy)
    return None


def _complete_operations(action: Action, state_file: str, history: list[dict[str, Any]]) -> list[dict[str, str]]:
    if action == "retry_once":
        retry = sum(_history_action(item) == "retry_once" for item in history) == 1
        when = "間をおいて 1 回だけ"
    else:
        unchanged = (
            action == "fix_draft"
            and len(history) >= 2
            and _history_action(history[-2]) == _history_action(history[-1]) == "fix_draft"
            and all(
                history[-2].get(key) == history[-1].get(key) for key in ("draft_sha256", "findings_sha256", "errors")
            )
        )
        count = sum(_history_action(item) in ("fix_draft", "fix_invocation") for item in history)
        # 呼び方の拒否は state に書かないが、今回の分も上限に含める。
        retry = count + (action == "fix_invocation") < 3 and not unchanged
        when = "errors を読み、下書きを直した後" if action == "fix_draft" else "呼び方を直した後"
    state_arg = shlex.quote(state_file)
    operations: list[dict[str, str]] = []
    if retry:
        operations.append(
            {"operation": f"complete --state {state_arg}", "when": when, "effect": "同じ対象を再検査する"}
        )
    operations.append(
        {
            "operation": f"fail --state {state_arg} --reason-code complete_rejected",
            "when": "直せない、または呼び直しの上限に達したとき。--reason に理由を添える",
            "effect": "成果を保存せずにこのセッションを終える",
        }
    )
    return operations


def _next_operations(
    error: Rejected,
    operation: str,
    state_file: str | None,
    history: list[dict[str, Any]],
) -> list[dict[str, str]]:
    action = error.action
    if action != "stop" and operation == "complete" and state_file is not None:
        return _complete_operations(action, state_file, history)
    if action == "fix_invocation":
        retry = operation
        when = "呼び方を直した後"
        if operation == "complete":
            when += "。complete の拒否は下書きの修正と合わせて 3 回まで"
        if operation == "prepare":
            when += "。prepare の呼び直しは 2 回まで"
            for problem in error.problems:
                expected = problem.get("expected")
                if problem["check"] == "invocation.tool_commit" and isinstance(expected, str):
                    retry = f"prepare --tool-commit {shlex.quote(expected)}"
                    when += "。起動した cwd にある helper を使う"
                    break
        operations = [{"operation": retry, "when": when, "effect": "同じ操作をやり直す"}]
        if operation in {"prepare", "complete"}:
            reason = f"{operation}_rejected"
            state_arg = f" --state {shlex.quote(state_file)}" if state_file is not None else ""
            operations.append(
                {
                    "operation": f"fail{state_arg} --reason-code {reason}",
                    "when": "直せない、または呼び直しの上限に達したとき。--reason に理由を添える",
                    "effect": "成果を保存せずに終える",
                }
            )
        return operations
    return [
        {
            "operation": "この payload を最終応答として返す",
            "when": "同じ対象では続けられないとき",
            "effect": "呼び出し側に拒否の理由と残っているものを伝える",
        }
    ]


def build_rejection(
    error: Rejected,
    *,
    operation: str,
    facts: Facts,
) -> dict[str, Any]:
    """保全したパスと呼び直しの可否を、元の失敗の診断と合わせて返す。"""
    state_file = facts.state_file
    draft, findings = _known_draft_paths(facts.state, state_file) if facts.inspect_drafts else (None, None)
    pr = facts.target or {}
    state = facts.state or {"pr_repo": pr.get("repository"), "pr_number": pr.get("number"), "commit": facts.commit}
    target: dict[str, Any]
    if error.action == "fix_draft" and draft is not None and findings is not None:
        target = {
            "kind": "review_candidates",
            "path": str(findings),
            "review_draft": str(draft),
            "revision": state.get("commit"),
            "schema": "review-findings/v2",
            "reference": str(ROOT / ".agents/review-findings.md"),
            "editable": ["coverage", "findings", "unverified_candidates"],
        }
    else:
        target = {"kind": "review_session" if state_file else operation}
        if state_file is not None:
            target["path"] = state_file
        if state.get("pr_repo") is not None and state.get("pr_number") is not None:
            target["pr"] = {"repository": state["pr_repo"], "number": state["pr_number"]}
        if state.get("commit") is not None:
            target["revision"] = state["commit"]

    preserved: list[dict[str, Any]] = []
    if operation == "prepare" and facts.session_dir is not None:
        preserved.append({"kind": "session_dir", "path": str(facts.session_dir)})
    for kind, path in (
        ("review_draft", draft),
        ("review_candidates", findings),
        ("state", Path(state_file) if state_file is not None and facts.session_dir is not None else None),
        ("run_record", facts.record_path),
    ):
        if path is not None and _is_regular(path):
            entry: dict[str, Any] = {"kind": kind, "path": str(path)}
            if kind == "review_candidates":
                entry["sha256"] = _draft_digest(path)
            preserved.append(entry)
    preserved.extend({"kind": "saved_output", "path": str(path)} for path in facts.kept_outputs)
    history = _complete_history(state)
    history_keys = ("signature", "means", "result", "at")
    return {
        "scope": "recovery_required" if facts.record_path is not None or facts.state is not None else "operation",
        "target": target,
        "errors": error.problems,
        "preserved": preserved,
        "next_operations": _next_operations(
            error, operation, state_file if facts.state is not None else None, history
        ),
        "history": [
            {key: item[key] for key in history_keys} for item in history if all(key in item for key in history_keys)
        ],
    }


def _complete_cleanup(state: dict[str, Any], state_file: str) -> dict[str, Any]:
    started = time.monotonic()
    try:
        details = workspace.cleanup(argparse.Namespace(state=state_file))
    except Exception as error:  # noqa: BLE001 - 保存済みの成果は後片付けに失敗しても成功として返す
        return {
            "cleanup": "failed",
            "cleanup_details": {"error": str(error)},
            "retained_paths": retained_paths(state),
            "state_file": state_file,
            "cleanup_seconds": time.monotonic() - started,
        }
    return {"cleanup": "success", "cleanup_details": details, "cleanup_seconds": time.monotonic() - started}


def _terminal_complete_result(parent: Path, state: dict[str, Any], path: Path) -> dict[str, Any] | None:
    """終端の記録では再保存せず、成功なら記録と同じ成果だけを返す。"""
    with workspace.review_save_lock(parent):
        try:
            current = record.read(path)
        except FAILURES:
            return None  # 読めない実行記録を持つ旧セッションでも従来の保存検査を行う。
        if current["status"] == "failed" and current["failed_at"] not in record.REFUSED_BEFORE_SAVING:
            raise workspace.WorkspaceError(f"review run already ended at {current['failed_at']}: {path}")
        if current["status"] != "success":
            return None

        outputs = current["outputs"]
        review_dir = path.parent.parent.relative_to(parent)
        repository = state["pr_repo"]
        review_path: Path = workspace.safe_destination(
            parent, str(review_dir / outputs["review_file"]), repository=repository
        )
        findings_path: Path = workspace.safe_findings_destination(
            parent, str(review_dir / outputs["findings_file"]), repository=repository
        )
        review = workspace.destination_fingerprint(review_path)
        if review["kind"] != "file" or review["sha256"] != outputs["review_sha256"]:
            raise workspace.WorkspaceError(f"saved review does not match the run record: {review_path}")
        if not _is_regular(findings_path):
            raise workspace.WorkspaceError(f"saved findings must be a regular file: {findings_path}")
        candidates = findings_path.read_bytes()
        if hashlib.sha256(candidates).hexdigest() != outputs["findings_sha256"]:
            raise workspace.WorkspaceError(f"saved findings do not match the run record: {findings_path}")
        document = json.loads(candidates)
        return {
            **result_fields(state),
            "status": "success",
            "review_file": str(review_path),
            "findings_file": str(findings_path),
            "active_findings": outputs["active_findings"],
            "reviewer": document["reviewer"],
            "timing": document["timing"],
            "save_seconds": current["timing"]["save_seconds"],
            "total_seconds": current["timing"]["total_seconds"],
            **record_fields(path, None),
        }


def _verify_complete_inputs(context: Mapping[str, Any]) -> None:
    request_path = context["request_path"]
    request = None
    if request_path is not None:
        try:
            data = Path(request_path).read_bytes()
            if hashlib.sha256(data).hexdigest() != context["request_sha256"]:
                raise rejected("stop", "request contents changed during review", check="target.request")
            request = Request.model_validate_json(data)
        except (OSError, ValueError) as error:
            raise rejected("stop", f"cannot read the prepared request: {error}", check="target.request") from error
        if request.result_shape != "json" or _binding(request) != context["binding"]:
            raise rejected("stop", "request binding changed during review", check="target.request")
    if skill_digest(ROOT / SKILL_PATH) != context["skill"]["sha256"]:
        raise review_tool_changed("loaded review skill changed during review", check="target.skill")
    if request is not None:
        _require_request_cwd(request)


class Published(NamedTuple):
    """公開先 1 件の保存前の内容（無ければ None）と、この保存が置く内容のハッシュ。"""

    path: Path
    before: bytes | None
    saved_sha256: str
    # 保存前に親ディレクトリ（候補一覧の findings/）があったか。無ければ保存が作る
    parent_existed: bool


def _self_review_context(context: Mapping[str, Any]) -> Mapping[str, Any] | None:
    value = context.get("self_review")
    return cast(Mapping[str, Any], value) if isinstance(value, Mapping) else None


def _published_bytes(path: Path) -> bytes | None:
    try:
        mode = path.lstat().st_mode
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(mode):
        raise workspace.WorkspaceError(f"saved output must be a regular file: {path}")
    return path.read_bytes()


def snapshot_publication(parent: Path, state: Mapping[str, Any], draft: Path, findings: Path) -> list[Published]:
    """保存の前に、公開先 2 件（レビューファイルと候補一覧）の保存前の状態を保存のロックの中で控える。"""
    repository = workspace.session_repository(state)
    _backup, findings_value = workspace.findings_artifact_paths(
        Path(state["backup_dir"]),
        state["head_branch"],
        state["model_name"],
        pr_number=state["pr_number"],
        commit=state["commit"],
        repository=repository,
        review_commit=state.get("review_commit"),
        agent_id=state.get("artifact_agent"),
    )
    targets = (
        (workspace.safe_destination(parent, state["destination"], repository=repository), draft),
        (workspace.safe_findings_destination(parent, findings_value, repository=repository), findings),
    )
    with workspace.review_save_lock(parent):
        return [
            Published(path, _published_bytes(path), workspace.file_digest(source), path.parent.is_dir())
            for path, source in targets
        ]


def _restore_published(item: Published) -> None:
    if item.before is None:
        item.path.unlink(missing_ok=True)
        if not item.parent_existed:
            try:
                item.path.parent.rmdir()  # 保存が作った空のディレクトリだけを取り除く
            except OSError:
                pass  # ほかの成果が入った、または既に無い
        return
    handle, temporary = tempfile.mkstemp(prefix=f".{item.path.name}.", dir=item.path.parent)
    try:
        with os.fdopen(handle, "wb") as stream:
            stream.write(item.before)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, item.path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise


def withdraw_publication(parent: Path, published: Sequence[Published], reason: str, facts: Facts) -> Rejected:
    """実行記録を確定できなかった成果の公開を取り消し、返す拒否を作る。

    公開先ごとに、この保存が置いた内容のままのものだけを保存前の状態へ戻す。ほかの保存が入っているものと、
    戻せなかったものは残す。
    """
    try:
        with workspace.review_save_lock(parent):
            kept: list[Path] = []
            for item in published:
                if _draft_digest(item.path) != item.saved_sha256:
                    kept.append(item.path)
                    continue
                try:
                    _restore_published(item)
                except OSError:
                    kept.append(item.path)
    except OSError, workspace.WorkspaceError:
        kept = [item.path for item in published]  # 保存のロックを取れなければ、何も戻さずに残す
    facts.kept_outputs = kept
    outcome = "kept the saved outputs listed in preserved" if kept else "withdrew the saved review and candidates"
    problems = [
        {
            "check": "complete.run_record",
            "location": "complete.run_record",
            "message": f"the run record could not be finalized as success ({reason}); {outcome}",
        },
        *(
            {
                "check": "complete.run_record",
                "location": str(path),
                "message": "kept because it no longer holds this review's saved content or could not be restored",
            }
            for path in kept
        ),
    ]
    return Rejected("stop", problems)


def finalize_self_record(parent: Path, path: Path | None, change: Any, outputs: Mapping[str, Any]) -> str | None:
    """記録を success に確定し、確定できなかった理由を返す。規則が書き換えを許さなかった場合も確定とみなさない。"""
    if path is None:
        return "the session has no run record"
    error = record_update(parent, path, change)
    if error is not None:
        return error
    try:
        current = record.read(path)
    except FAILURES as failure:
        return f"run record not readable after the update: {failure}"
    if current["status"] != "success" or current["outputs"] != outputs:
        return f"run record is {current['status']}, not success with the saved outputs"
    return None


def _saved_outputs(saved: Mapping[str, Any], document: Mapping[str, Any]) -> tuple[dict[str, Any] | None, str | None]:
    # 保存は済んでいる。記録の参照を作れなくても、レビューの結果と後片付けは変えない。
    try:
        outputs = record.outputs_document(
            review_path=Path(saved["destination"]),
            findings_path=Path(saved["findings_destination"]),
            document=document,
        )
    except FAILURES as error:
        return None, f"run record not updated: {error}"
    return outputs, None


@step("complete", default="stop")
def complete(args: argparse.Namespace, facts: Facts | None = None) -> dict[str, Any]:
    facts = facts if facts is not None else Facts()
    with step("complete.state", default="fix_invocation"):
        parent, state = facts.load_state(args.state)
    record_path = facts.record_path
    context_value = state.get("run_context")
    if not isinstance(context_value, dict):
        raise workspace.WorkspaceError("state is missing the prepared request context")
    context = cast(dict[str, Any], context_value)
    complete_started = time.monotonic()
    prepared = context.get("prepared_monotonic")
    review_seconds = facts.review_seconds = complete_started - prepared if isinstance(prepared, (int, float)) else None
    facts.stage = "complete" if "immutable" in context else None
    with step("complete.review_tools", default="stop"):
        facts.review_tools = verify_saved_review_tools(args, context)
    if record_path is not None:
        # 終端の記録を確認できないときは、記録や draft を変更しない。
        facts.stage = None
        facts.inspect_drafts = False
        with step("complete.terminal_record", default="stop"):
            terminal = _terminal_complete_result(parent, state, record_path)
        facts.inspect_drafts = True
        if terminal is not None:
            # cleanup は同じロックを取るので、成果の照合を終えてから呼ぶ。
            return {**terminal, **_complete_cleanup(state, args.state)}

    if "immutable" not in context:
        raise workspace.WorkspaceError("state is missing the prepared request context")
    facts.stage = "complete"
    with step("complete.prepared_inputs", default="stop"):
        _verify_complete_inputs(context)
    with step("complete.pinned_paths", default="stop"):
        draft, findings = _complete_draft_paths(state, args.state)
    timing = {
        "started_at": context["started_at"],
        "finished_at": utc_now(),
        "seconds": round(time.monotonic() - context["started_monotonic"], 6),
        "waiting_seconds": None,
    }
    with step("complete.draft", default="fix_draft"):
        markdown, document = _complete_draft_contents(draft, findings, state, context, timing)
    # 司令塔自身のレビューは、実行記録を確定できなければ公開を取り消す（後段の照合が実行記録との一致を求める）
    withdraw_on_record_failure = (
        _self_review_context(context) is not None or context.get("standalone_controller") is True
    )
    published: list[Published] | None = None
    with step("complete.save", default="stop"):
        workspace.write_json(findings, document)
        draft.write_text(markdown, encoding="utf-8")
        if withdraw_on_record_failure:
            published = snapshot_publication(parent, state, draft, findings)
        facts.stage = "save"
        save_started = facts.save_started = time.monotonic()
        saved = workspace.save(
            argparse.Namespace(state=args.state, findings=True),
            pr_head_check=step("complete.pr_head", default="stop", retry_api=True),
            draft_check=step("complete.draft", default="fix_draft"),
        )
    facts.stage = None  # 成果を保存した後は、実行記録を保存前の失敗に戻さない。
    save_seconds = time.monotonic() - save_started
    outputs, output_error = _saved_outputs(saved, document)
    located = facts.record_error or output_error
    result = {
        **result_fields(state),
        "status": "success",
        "review_file": saved["destination"],
        "findings_file": saved["findings_destination"],
        "active_findings": len(document["findings"]),
        "reviewer": context["reviewer"],
        "timing": timing,
        "save_seconds": save_seconds,
        **_complete_cleanup(state, args.state),
    }
    result["total_seconds"] = time.monotonic() - context["started_monotonic"]
    seconds = {
        "review_seconds": review_seconds,
        "save_seconds": save_seconds,
        "cleanup_seconds": result["cleanup_seconds"],
        "total_seconds": result["total_seconds"],
    }
    if outputs is None:
        record_error = located
    else:
        change = record.mark_success(outputs, finished_at=utc_now(), seconds=seconds)
        if withdraw_on_record_failure:
            record_error = finalize_self_record(parent, record_path, change, outputs) or located
        else:
            record_error = record_update(parent, record_path, change) or located
    if withdraw_on_record_failure and record_error is not None:
        assert published is not None  # 取り消す経路では保存の直前に控えている。
        cleanup_keys = ("cleanup", "cleanup_details", "retained_paths", "cleanup_seconds")
        facts.cleanup = {key: result[key] for key in cleanup_keys if key in result}
        raise withdraw_publication(parent, published, record_error, facts)
    result.update(record_fields(record_path, record_error))
    return result


class _ArgumentParser(argparse.ArgumentParser):
    def error(self, message: str) -> Never:
        raise ValueError(message)


def parser() -> argparse.ArgumentParser:
    root = _ArgumentParser(description=__doc__)
    commands = root.add_subparsers(dest="command", required=True)
    start = commands.add_parser("prepare")
    start.add_argument("--pr", required=True)
    start.add_argument(
        "--runtime",
        required=True,
        help="`--request` ありは PREPARE_RUNTIMES、なしは controller_runtimes の登録",
    )
    start.add_argument("--model-name")
    start.add_argument("--request")
    start.add_argument("--tool-commit")
    start.add_argument("--review-commit")
    start.add_argument("--source-root")
    start.add_argument("--records-comments")
    start.add_argument("--temp-root")
    start.add_argument(
        "--self-review-planning",
        help="司令塔自身の自己レビュー。run_roles.py --phase self-review に渡した planning_file",
    )
    start.add_argument(
        "--self-review-owner",
        help="run_roles.py の --owner に渡した自分の ROUND_DIR（1 回枠の証跡の owner_id と照合する）",
    )
    start.set_defaults(handler=prepare)
    finish = commands.add_parser("complete")
    finish.add_argument("--state", required=True)
    finish.set_defaults(handler=complete)
    failure = commands.add_parser("fail")
    failure.add_argument("--state")
    failure.add_argument("--request")
    failure.add_argument("--tool-commit")
    failure.add_argument("--reason", required=True)
    failure.add_argument(
        "--reason-code",
        choices=(
            "prepare_rejected",
            "complete_rejected",
            "target_changed",
            "budget_exhausted",
            "worker_unstopped",
            "missing_input",
            "other",
        ),
    )
    runner = commands.add_parser("attach-runner", help="ランナーの result.json の観測値を実行記録に結び付ける")
    runner.add_argument("--result", required=True, type=Path)
    runner.add_argument("--temp-root", type=Path)
    return root


def fail_review(parent: Path, state: Mapping[str, Any], reason: str) -> dict[str, Any]:
    """成果を保存せずにレビューを終える（failed_at: review）。終端の記録は書き換えない。"""
    path, located = locate_record(parent, state)
    context = cast(dict[str, Any], state.get("run_context") or {})
    now = time.monotonic()
    prepared, started = context.get("prepared_monotonic"), context.get("started_monotonic")
    seconds = {
        "review_seconds": now - prepared if isinstance(prepared, (int, float)) else None,
        "total_seconds": now - started if isinstance(started, (int, float)) else None,
    }
    error = record_update(parent, path, record.mark_failed("review", reason, finished_at=utc_now(), seconds=seconds))
    return record_fields(path, error or located)


def attach_runner(result_path: Path, *, temp_root: Path | None = None) -> dict[str, Any]:
    """書き先は親の main worktree の reviews/ の実行記録だけ。worker が返したパスは使わない。"""
    try:
        parent = workspace._target_call("default_parent_root")
        return record.attach_runner(result_path, parent, temp_root=temp_root)
    except FAILURES as error:
        return {"schema_version": 1, "status": "failed", "result_file": str(result_path), "reason": str(error)}


def _collection_review_dir(parent: Path, state: Mapping[str, Any]) -> Path:
    return cast(
        Path,
        workspace._target_call(
            "review_directory", parent, str(state["pr_repo"]), int(state["pr_number"]), str(state["head_branch"])
        ),
    )


def _collection_files(parent: Path, review_dir: Path, result: Mapping[str, Any]) -> list[Path]:
    paths: list[Path] = []
    for key in ("review_file", "findings_file"):
        value = result.get(key)
        if isinstance(value, str) and value:
            paths.append(parent / value)
    record_file = result.get("run_record")
    if isinstance(record_file, str) and record_file:
        paths.append(Path(record_file))
    return [path for path in paths if path.parent == review_dir or path.parent.parent == review_dir]


def collect_outputs(
    command: str, parent: Path | None, state: Mapping[str, Any] | None, result: Mapping[str, Any]
) -> None:
    """保存点で review 記録を収集する（Issue #835）。結果・終了コード・標準出力を変えず、例外を出さない。"""
    try:
        from tools.review_eval.capture import collect

        if command == "attach-runner":
            # after_run の60秒枠の半分を収集の待ちに使い、残りはfailure保存・出力等の余白にする。
            # 複数 review_dir があっても、scanner / lock の待ちの予算を積み上げない。
            deadline = time.monotonic() + 30.0
            # 実行記録は <review_dir>/runs/<name>.json。review_dir ごとに集める。attach-runner を起動するのは runner の
            # after_run（設定の信頼された argv）だけなので、depth が付いていても収集し、runner の子（レビュアー）が
            # 保存した成果を sweep で取る
            by_dir: dict[Path, list[Path]] = {}
            for key in ("attached", "unchanged"):
                for item in cast(list[Any], result.get(key) or []):
                    path = Path(str(item))
                    by_dir.setdefault(path.parent.parent, []).append(path)
            for review_dir, files in by_dir.items():
                collect(
                    route="pr-review",
                    event=command,
                    review_dir=review_dir,
                    files=files,
                    context={"command": command, "status": result.get("status"), "run_id": result.get("run_id")},
                    allow_runner_child=True,
                    deadline=deadline,
                )
            return
        if command == "prepare" and (parent is None or state is None) and result.get("state_file"):
            parent, state = workspace.load_state(str(result["state_file"]))
        if parent is None or state is None:
            return
        review_dir = _collection_review_dir(parent, state)
        context = cast(dict[str, Any], state.get("run_context") or {})
        binding = cast(dict[str, Any], context.get("binding") or {})
        request_id, run_id = (binding.get(key) for key in ("request_id", "run_id"))
        collect(
            route="pr-review",
            event=command,
            review_dir=review_dir,
            files=_collection_files(parent, review_dir, result) if command in {"complete", "fail"} else [],
            repository=str(state["pr_repo"]),
            pr=int(state["pr_number"]),
            context={
                "command": command,
                "status": result.get("status"),
                "invocation": "runner" if context.get("request_path") else "standalone",
                "request_id": None if request_id == "unknown" else request_id,
                "run_id": None if run_id == "unknown" else run_id,
                "review_kind": "commit" if state.get("review_commit") else "pr_head",
            },
        )
    except Exception:  # noqa: BLE001 - 収集の失敗でレビューの結果を変えない
        return


def _elapsed_since(now: float, started: object) -> float | None:
    if isinstance(started, (int, float)):
        try:
            return now - started
        except OverflowError:
            pass  # 壊れた時刻から経過時間を作らない。
    return None


def _record_rejection(error: Rejected, facts: Facts) -> dict[str, str]:
    """記録の失敗は元の拒否と区別して返す。終端の確認で失敗したときは書き換えない。"""
    now = time.monotonic()
    details: dict[str, str] = {}
    stage, state, state_file = facts.stage, facts.state, facts.state_file
    if stage == "prepare" and facts.started_monotonic is not None:
        elapsed = now - facts.started_monotonic
        seconds: dict[str, float | None] = {"prepare_seconds": elapsed, "total_seconds": elapsed}
    elif stage in {"complete", "save"} and state is not None and state_file is not None:
        if error.action == "fix_invocation":
            return details  # 呼び方の拒否で、読み込んだ state や実行記録を変更しない。
        context = cast(dict[str, Any], state["run_context"])
        seconds = {
            "review_seconds": facts.review_seconds,
            "save_seconds": _elapsed_since(now, facts.save_started),
            "total_seconds": _elapsed_since(now, context.get("started_monotonic")),
        }
        try:
            _append_complete_rejection(error, state, context, state_file)
        except Exception as history_error:  # noqa: BLE001 - 元の拒否は履歴を書けなくても返す
            details["complete_history_error"] = str(history_error)
    else:
        return details
    if facts.parent is not None:
        reason = workspace.session_failure_message(error)
        change = record.mark_failed(stage, reason, finished_at=utc_now(), seconds=seconds)
        facts.record_error = record_update(facts.parent, facts.record_path, change) or facts.record_error
    return details


def _failed_result(args: argparse.Namespace, facts: Facts, error: Rejected | None = None) -> dict[str, Any]:
    result = {
        **result_fields(facts.state),
        **(facts.binding or {}),
        **review_tools_fields(facts.review_tools),
        "status": "failed",
        "reason": workspace.session_failure_message(error) if error is not None else args.reason,
        **record_fields(facts.record_path, facts.record_error),
    }
    reason_code = getattr(args, "reason_code", None)
    if reason_code is not None:
        result["reason_code"] = reason_code
    paths = retained_paths(facts.state or {})
    if facts.target is not None:
        result.update(repository=facts.target["repository"], pr_number=facts.target["number"])
        if facts.session is not None:
            paths = retained_paths({**facts.session, "pr_number": facts.target["number"]})
            result.update(pr_head=facts.session["pr_head"], reviewed_head=facts.session["reviewed_head"])
    if facts.session_dir is not None:
        paths["session_dir"] = str(facts.session_dir)
    if paths:
        result["retained_paths"] = paths
    if facts.cleanup is not None:
        # 公開を取り消す前に後片付けは済んでいる。その結果をそのまま返す
        result.update({"cleanup_details": None, "retained_paths": None, **facts.cleanup})
    if error is not None:
        if error.reason_code is not None:
            result["reason_code"] = error.reason_code
        if facts.state_file is not None:
            result["state_file"] = facts.state_file
        result["rejection"] = build_rejection(error, operation=args.command, facts=facts)
    return result


def _try_request_binding(path: str) -> dict[str, str] | None:
    try:
        return request_binding(path)
    except (*FAILURES, AttributeError):
        return None


@step("fail", default="stop")
def fail(args: argparse.Namespace, facts: Facts) -> dict[str, Any]:
    if args.state is not None:
        with step("fail.state", default="fix_invocation"):
            facts.load_state(args.state)
    state, parent = facts.state, facts.parent
    context = _state_context(state)
    with step("fail.review_tools", default="stop"):
        facts.review_tools = (
            verify_saved_review_tools(args, cast(dict[str, Any], state.get("run_context") or {}))
            if state is not None
            else requested_review_tools(args)
        )
    if args.request is not None:
        with step("fail.request", default="fix_invocation"):
            binding = request_binding(args.request)
            if state is not None and binding != context.get("binding"):
                raise rejected(
                    "fix_invocation",
                    "--request and --state must be from the same review attempt; use the matching pair",
                    check="invocation.request_binding",
                )
            facts.binding = binding
    result = _failed_result(args, facts)
    if parent is not None and state is not None:
        reason = f"{args.reason_code}: {args.reason}" if args.reason_code is not None else args.reason
        result.update(fail_review(parent, state, reason))
    return result


def main(argv: list[str] | None = None) -> int:
    arguments = sys.argv[1:] if argv is None else argv
    args = None
    argument_error = False
    rejection = None
    facts = Facts()
    try:
        with step("main", default="stop"):
            with step("main.arguments", default="fix_invocation"):
                args = parser().parse_args(arguments)
            if args.command == "attach-runner":
                result = attach_runner(args.result, temp_root=args.temp_root)
            else:
                result = fail(args, facts) if args.command == "fail" else args.handler(args, facts)
    except Exception as error:  # noqa: BLE001 - CLI の境界では壊れた state でも JSON を返す
        argument_error = args is None
        if args is None:
            operations = {"prepare", "complete", "fail", "attach-runner"}
            operation = arguments[0] if arguments and arguments[0] in operations else "review_run"
            args = argparse.Namespace(command=operation)
        if args.command == "fail" and getattr(args, "request", None) and facts.state is None:
            facts.binding = _try_request_binding(args.request)
        rejection = error if isinstance(error, Rejected) else rejected("stop", str(error), check="main.error")
        if rejection.session_dir is not None:
            facts.session_dir = rejection.session_dir
        details = _record_rejection(rejection, facts)
        result = {**_failed_result(args, facts, rejection), **details}
    if rejection is None or rejection.action != "fix_invocation":
        collect_outputs(args.command, facts.parent, facts.state, result)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if argument_error:
        return 2
    return 1 if result["status"] == "failed" else 0


if __name__ == "__main__":
    raise SystemExit(main())
