"""PR 修正ループ（pr-review-fix-loop）の helper。

司令塔が start → cycle-begin → review → （review-fix-planning）→ cycle-end → … → finish を順に呼ぶ。
状態は ``<review_dir>/loop/`` に保存し、どのサブコマンドも標準出力に 1 つの JSON を書く。JSON の ``next`` は、
次に実行する完全なコマンド（argv の配列）である。レビュアーは agent-runner で起動し、判断の記録は
``.agents/scripts/review_records.py`` で照合する。形式を足さず、既存の成果をパスと SHA-256 で参照する。

終了コード: 0 成功、1 想定外の内部エラー（stderr に traceback）、2 引数・入力の誤り、3 排他・状態の順序の違反、
4 対象の食い違い、5 外部（GitHub・git・runner）の失敗、6 全レビュアーの失敗、7 資源の停止を確認できない。
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import uuid
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from types import ModuleType
from typing import Any, Literal, cast

from pydantic import BaseModel, ConfigDict, Field, ValidationError

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT))

from tools.agent_runner import ConfigError, load_config, resolve_config_path  # noqa: E402

SCHEMA = "pr-review-fix-loop/v1"
HELPER = Path(__file__).resolve()
DEFAULT_TEMPLATE = ROOT / ".devcontainer/agent-runner.toml"
RUNTIMES = ("claude-code", "devin", "pi", "codex", "cursor", "grok-build")
FIX_ROLES = ("implement", "self-review", "fix-check")
ROLES = ("inspect", *FIX_ROLES)
OUTCOMES = ("fixes_pushed", "no_fix_needed", "stopped")
STOP_REASON = re.compile(r"(?:permission|environment|external): \S.*", re.DOTALL)
MAX_CYCLES_LIMIT = 10
_HISTORY_ROW = re.compile(
    r"^\|[^|\n]*\|\s*`?(?P<head>[0-9a-f]{12})`?\s*\|\s*(?:Initial|Update)\s*\|\s*$", re.MULTILINE
)


def _load(name: str, path: Path) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


target = _load("pr_review_fix_loop_review_target", ROOT / ".agents/scripts/review_target.py")
records = _load("pr_review_fix_loop_review_records", ROOT / ".agents/scripts/review_records.py")
findings = _load("pr_review_fix_loop_review_findings", ROOT / ".agents/scripts/review_findings.py")


class LoopError(Exception):
    """利用者・司令塔に返す失敗。``code`` は終了コード、``stage`` は拒否した段階。"""

    def __init__(self, code: int, stage: str, reason: str, *, next_command: list[str] | None = None) -> None:
        super().__init__(reason)
        self.code = code
        self.stage = stage
        self.reason = reason
        self.next_command = next_command


# --- 記録のモデル -------------------------------------------------------------------------------------------------


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_by_name=True, validate_by_alias=True, serialize_by_alias=True)


class PrRef(StrictModel):
    repository: str
    number: int
    url: str

    def key(self) -> dict[str, Any]:
        """判断の記録・候補一覧の ``pr`` と同じ形。"""
        return {"repository": self.repository, "number": self.number}


class LockRecord(StrictModel):
    schema_: Literal["pr-review-fix-loop/v1"] = Field(default="pr-review-fix-loop/v1", alias="schema")
    kind: Literal["lock"] = "lock"
    run_id: str
    pr: PrRef
    run_dir: str
    created_at: str


class Controller(StrictModel):
    model: str
    runtime: str


class Options(StrictModel):
    max_cycles: int
    hold_action: Literal["skip", "fix"] | None
    assign: dict[str, list[str]]
    template: str
    config: str | None
    fresh_review: bool


class Resource(StrictModel):
    path: str
    kind: Literal["runner_output"] = "runner_output"
    cycle: int
    state: Literal["created", "removed", "retained"]
    reason: str | None = None


class RunResult(StrictModel):
    outcome: Literal["fixes_pushed", "no_fix_needed", "stopped"]
    ended_by: Literal["outcome", "cycle_limit", "abort"]
    stop_reason: str | None
    merged: bool
    cycles: int


class RunRecord(StrictModel):
    schema_: Literal["pr-review-fix-loop/v1"] = Field(default="pr-review-fix-loop/v1", alias="schema")
    kind: Literal["run"] = "run"
    run_id: str
    pr: PrRef
    review_dir: str
    tool_root: str
    tool_commit: str
    controller: Controller
    options: Options
    assignments: dict[str, dict[str, Any]]
    started_at: str
    state: Literal["running", "ended", "held", "abandoned"]
    ended_at: str | None = None
    result: RunResult | None = None
    resources: list[Resource] = Field(default_factory=list[Resource])
    notes: list[str] = Field(default_factory=list[str])


class ReviewerEntry(StrictModel):
    requested_agent: str
    actual_agent: str
    runner_state: str
    verdict: Literal["accepted", "rejected"]
    reason: str | None = None
    identity: dict[str, Any] = Field(default_factory=dict[str, Any])
    reviewer: dict[str, Any] | None = None
    timing: dict[str, Any] | None = None
    review_file: str | None = None
    review_sha256: str | None = None
    findings_file: str | None = None
    findings_sha256: str | None = None
    active_findings: int | None = None
    cleanup: str | None = None
    warnings: list[str] = Field(default_factory=list[str])
    retained_paths: list[str] = Field(default_factory=list[str])


class ReusedReview(StrictModel):
    model: str
    runtime: str
    review_file: str
    review_sha256: str
    findings_file: str
    findings_sha256: str
    reviewed_head: str
    active_findings: int


class BatchInfo(StrictModel):
    run_id: str
    state: str
    assignments: dict[str, list[str]]
    result_file: str
    outside_changes: list[str]


class CleanupInfo(StrictModel):
    state: Literal["removed", "retained"]
    retained: list[str]


class ReviewPart(StrictModel):
    mode: Literal["run", "reuse"]
    output_dir: str | None = None
    comments_file: str | None = None
    started_at: str | None = None
    ended_at: str | None = None
    seconds: float | None = None
    batch: BatchInfo | None = None
    reviewers: list[ReviewerEntry] = Field(default_factory=list[ReviewerEntry])
    reused: list[ReusedReview] = Field(default_factory=list[ReusedReview])
    cleanup: CleanupInfo | None = None


class RoleRun(StrictModel):
    dir: str
    state: str
    assignments: dict[str, list[str]]
    results: list[dict[str, Any]]


class FinalizePart(StrictModel):
    result_file: str
    result: dict[str, Any]
    round_dir: str | None


class PlanningPart(StrictModel):
    round: int
    comment_id: int | None
    posted: bool
    outcome: Literal["fixes_pushed", "no_fix_needed", "stopped"]
    commit: str | None
    stop_reason: str | None
    merged: bool
    decisions: dict[str, dict[str, int]]
    planning_file: str | None
    planning_sha256: str | None
    verified_file: str | None
    verified_sha256: str | None
    finalize: FinalizePart | None
    role_runs: list[RoleRun]
    ended_at: str


class CycleRecord(StrictModel):
    schema_: Literal["pr-review-fix-loop/v1"] = Field(default="pr-review-fix-loop/v1", alias="schema")
    kind: Literal["cycle"] = "cycle"
    run_id: str
    cycle: int
    head: str
    started_at: str
    ended_at: str | None = None
    state: Literal["reviewing", "planning", "ended"]
    review: ReviewPart
    planning: PlanningPart | None = None


# --- 入出力 -------------------------------------------------------------------------------------------------------


def now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 16), b""):
            digest.update(block)
    return digest.hexdigest()


def write_json(path: Path, value: BaseModel | Mapping[str, Any] | Sequence[Any]) -> None:
    """同じディレクトリの一時ファイルに書いてから置き換える（途中の状態を残さない）。"""
    data = value.model_dump(mode="json") if isinstance(value, BaseModel) else value
    text = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    descriptor, temporary = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise


def read_json(path: Path, *, stage: str = "arguments") -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise LoopError(2, stage, f"{path} を JSON として読めない: {error}") from error


def read_model[M: BaseModel](path: Path, model: type[M]) -> M:
    try:
        return model.model_validate_json(path.read_text(encoding="utf-8"))
    except OSError as error:
        raise LoopError(2, "arguments", f"{path} を読めない: {error}") from error
    except ValidationError as error:
        raise LoopError(
            2, "arguments", f"{path} は {SCHEMA} の記録として読めない: {error.error_count()} 件の問題"
        ) from error


def loop_dir(review_dir: Path) -> Path:
    return review_dir / "loop"


def lock_path(review_dir: Path) -> Path:
    return loop_dir(review_dir) / "lock.json"


def cycle_path(run_dir: Path, number: int) -> Path:
    return run_dir / f"cycle-{number}.json"


def cycle_dir(run_dir: Path, number: int) -> Path:
    return run_dir / f"cycle-{number}"


def load_run(run_dir: Path) -> RunRecord:
    return read_model(run_dir / "run.json", RunRecord)


def save_run(run_dir: Path, run: RunRecord) -> None:
    write_json(run_dir / "run.json", run)


def load_cycles(run_dir: Path) -> list[CycleRecord]:
    found: list[CycleRecord] = []
    number = 1
    while cycle_path(run_dir, number).exists():
        found.append(read_model(cycle_path(run_dir, number), CycleRecord))
        number += 1
    return found


def save_cycle(run_dir: Path, cycle: CycleRecord) -> None:
    write_json(cycle_path(run_dir, cycle.cycle), cycle)


def command(subcommand: str, *args: str) -> list[str]:
    """この helper を同じ版で呼び直す完全なコマンド。"""
    return [
        "uv",
        "run",
        "--project",
        str(ROOT / "tools/devenv"),
        "--locked",
        "python",
        str(HELPER),
        subcommand,
        *args,
    ]


def git_output(root: Path, *args: str) -> str:
    result = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, check=False)
    if result.returncode:
        raise LoopError(5, "git", f"git {' '.join(args[:2])} が失敗した: {result.stderr.strip()[:300]}")
    return result.stdout.strip()


# --- ロック -------------------------------------------------------------------------------------------------------


def read_lock(review_dir: Path) -> LockRecord | None:
    path = lock_path(review_dir)
    if not path.exists():
        return None
    return read_model(path, LockRecord)


def acquire_lock(review_dir: Path, lock: LockRecord) -> None:
    """PR ごとのロックを新規作成で取る。既にあれば、古くても上書きしない。"""
    path = lock_path(review_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        try:
            holder = read_lock(review_dir)
        except LoopError:
            holder = None
        if holder is None:
            raise LoopError(3, "lock_held", f"読めないロック {path} がある。中身を確かめてから扱う") from None
        raise LoopError(
            3,
            "lock_held",
            f"この PR は run {holder.run_id}（{holder.run_dir}、{holder.created_at} 開始）が使用中",
            next_command=command("status", "--run", holder.run_dir),
        ) from None
    with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
        stream.write(json.dumps(lock.model_dump(mode="json"), ensure_ascii=False, indent=2) + "\n")


def release_lock(review_dir: Path, run_id: str) -> bool:
    """自分の run のロックだけを消す。"""
    lock = read_lock(review_dir)
    if lock is None or lock.run_id != run_id:
        return False
    lock_path(review_dir).unlink()
    return True


def require_owner(run: RunRecord) -> None:
    lock = read_lock(Path(run.review_dir))
    if lock is None or lock.run_id != run.run_id:
        holder = "無い" if lock is None else f"run {lock.run_id} のもの"
        raise LoopError(3, "not_owner", f"この PR のロックは {holder}。run {run.run_id} は操作できない")


# --- GitHub -------------------------------------------------------------------------------------------------------

GhRunner = Callable[[Sequence[str]], "subprocess.CompletedProcess[str]"]


def _run_gh(argv: Sequence[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(list(argv), capture_output=True, text=True, check=False)


class PullState(StrictModel):
    repository: str
    number: int
    url: str
    state: str
    merged: bool
    head_sha: str
    head_ref: str

    @property
    def open(self) -> bool:
        return self.state == "open" and not self.merged


class GitHub:
    """gh の読み取りだけを行う。実行関数は差し替えられる（テストでは偽の gh）。"""

    def __init__(self, runner: GhRunner = _run_gh) -> None:
        self.runner = runner

    def _api(self, *args: str) -> Any:
        result = self.runner(["gh", "api", *args])
        if result.returncode != 0:
            detail = (result.stderr or "").strip()[:300]
            raise LoopError(5, "github", f"gh api {args[-1]} が失敗した（終了コード {result.returncode}）: {detail}")
        try:
            return json.loads(result.stdout)
        except ValueError as error:
            raise LoopError(5, "github", f"gh api {args[-1]} の出力が JSON ではない") from error

    def pull(self, repository: str, number: int) -> PullState:
        data = self._api(f"repos/{repository}/pulls/{number}")
        try:
            value = cast(dict[str, Any], data)
            head = cast(dict[str, Any], value["head"])
            state = PullState(
                repository=repository,
                number=value["number"],
                url=value["html_url"],
                state=value["state"],
                merged=value["merged"],
                head_sha=head["sha"],
                head_ref=head["ref"],
            )
        except (KeyError, TypeError, ValidationError) as error:
            raise LoopError(5, "github", f"{repository}#{number} の PR の応答を読めない") from error
        if state.number != number or re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", state.head_sha) is None:
            raise LoopError(5, "github", f"{repository}#{number} の PR の応答が依頼と食い違う")
        return state

    def comments(self, repository: str, number: int) -> Any:
        """``gh api --paginate --slurp`` の出力（ページの配列）をそのまま返す。"""
        return self._api("--paginate", "--slurp", f"repos/{repository}/issues/{number}/comments")


# --- 設定と割り当て -----------------------------------------------------------------------------------------------


def parse_assign(entries: Sequence[str]) -> dict[str, list[str]]:
    result: dict[str, list[str]] = {}
    for entry in entries:
        role, separator, value = entry.partition("=")
        names = [name.strip() for name in value.split(",")]
        if not separator or role not in ROLES or role in result or not value or any(not name for name in names):
            raise LoopError(
                2, "arguments", f"--assign は ROLE=AGENT[,AGENT]（ROLE は {', '.join(ROLES)}、各 1 回）: {entry}"
            )
        if role == "inspect" and "self" in names:
            raise LoopError(
                2, "arguments", "レビュアー（inspect）に self は使えない。runner で起動する agent を指定する"
            )
        if role in FIX_ROLES and len(names) != 1:
            raise LoopError(2, "arguments", f"{role} の担当は 1 つだけ指定する: {entry}")
        result[role] = names
    return result


def load_assignments(
    template: Path, config: Path | None, assign: Mapping[str, list[str]]
) -> dict[str, dict[str, Any]]:
    """雛形 < 個人設定 < --assign で読み込み、review の inspect と fix の各役割の有効な割り当てを返す。"""
    personal = config
    if personal is None:
        candidate = resolve_config_path()
        personal = candidate if candidate.exists() else None
    inspect = {role: agents for role, agents in assign.items() if role == "inspect"}
    fix = {role: agents for role, agents in assign.items() if role in FIX_ROLES}
    try:
        review_config = load_config(template, personal, assignments=inspect or None, workflow="review")
        fix_config = load_config(template, personal, assignments=fix or None, workflow="fix")
    except ConfigError as error:
        raise LoopError(2, "config", f"agent-runner の設定を使えない（{error.category}）") from error
    review_assignments = review_config.workflows["review"].assignments
    fix_assignments = fix_config.workflows["fix"].assignments
    if "inspect" not in review_assignments or review_assignments["inspect"].agents == ["self"]:
        raise LoopError(2, "config", "workflows.review の inspect に runner で起動する agent が割り当てられていない")
    missing = [role for role in FIX_ROLES if role not in fix_assignments]
    if missing:
        raise LoopError(2, "config", f"workflows.fix に {', '.join(missing)} の割り当てが無い")
    return {
        "review": {"inspect": review_assignments["inspect"].model_dump(mode="json")},
        "fix": {role: fix_assignments[role].model_dump(mode="json") for role in FIX_ROLES},
    }


def planning_guidance(run: RunRecord) -> dict[str, Any]:
    """司令塔が review-fix-planning と run_roles.py に渡す値（組み立て直させない）。"""
    options: list[str] = ["--template", run.options.template]
    if run.options.config is not None:
        options += ["--config", run.options.config]
    for role in FIX_ROLES:
        if role in run.options.assign:
            options += ["--assign", f"{role}={run.options.assign[role][0]}"]
    return {
        "review_dir": run.review_dir,
        "pr_url": run.pr.url,
        "hold_action": run.options.hold_action,
        "run_roles_options": options,
    }


# --- PR の解決 ----------------------------------------------------------------------------------------------------


def _target_error(error: Exception) -> LoopError:
    code = cast(int, getattr(error, "code", 0))
    if code in {2, 10, 11}:
        return LoopError(2, "arguments", str(error))
    if code == 7:
        return LoopError(5, "parent", str(error))
    return LoopError(5, "github", str(error))


def resolve_pr(argument: str, parent_root: Path | None) -> tuple[Path, str, int]:
    try:
        root = cast(Path, target.require_parent_root(parent_root) if parent_root else target.default_parent_root())
        parsed = target.parse_pull_request_argument(argument)
        repository = cast(str, parsed.repository or target.parent_repository(root))
        target.require_planning_owner(repository)
    except target.TargetError as error:
        raise _target_error(error) from error
    return root, repository, cast(int, parsed.number)


def review_dir_for(root: Path, pull: PullState) -> Path:
    try:
        return cast(Path, target.review_directory(root, pull.repository, pull.number, pull.head_ref))
    except target.TargetError as error:
        raise _target_error(error) from error


# --- 再利用できる成果 ---------------------------------------------------------------------------------------------


def last_history_head(markdown: str) -> str | None:
    rows = _HISTORY_ROW.findall(markdown)
    return cast(str, rows[-1]) if rows else None


def find_reusable(review_dir: Path, pr: PrRef, head: str) -> list[ReusedReview]:
    """現在の HEAD を対象にした、検査を通る成果 2 件（候補一覧と、対になる本文）を探す。"""
    folder = review_dir / "findings"
    if not folder.is_dir() or folder.is_symlink():
        return []
    suffix = f"-{head[:12]}.json"
    found: list[ReusedReview] = []
    for path in sorted(folder.glob(f"*{suffix}")):
        review = review_dir / (path.name.removesuffix(suffix) + ".md")
        if path.is_symlink() or not path.is_file() or review.is_symlink() or not review.is_file():
            continue
        try:
            document = cast(dict[str, Any], findings.validate_document(json.loads(path.read_text(encoding="utf-8"))))
            markdown = review.read_text(encoding="utf-8")
            if (
                document["kind"] != "candidates"
                or document["reviewed_head"] != head
                or document["pr"] != pr.key()
                or last_history_head(markdown) != head[:12]
            ):
                continue
            findings.check_pair(markdown, document)
        except OSError, ValueError:
            continue
        reviewer = cast(dict[str, Any], document["reviewer"])
        found.append(
            ReusedReview(
                model=reviewer["model"],
                runtime=reviewer["runtime"],
                review_file=str(review),
                review_sha256=sha256_file(review),
                findings_file=str(path),
                findings_sha256=sha256_file(path),
                reviewed_head=head,
                active_findings=len(cast(list[Any], document["findings"])),
            )
        )
    return found


# --- 資源 ---------------------------------------------------------------------------------------------------------


def audit_resources(run: RunRecord) -> list[str]:
    """停止を確認できない資源の完全パス。"""
    return [
        resource.path for resource in run.resources if resource.state == "created" and Path(resource.path).exists()
    ]


# --- サブコマンド -------------------------------------------------------------------------------------------------


def start(
    argument: str,
    *,
    controller_model: str,
    controller_runtime: str,
    max_cycles: int = 3,
    hold_action: str | None = None,
    assign: Sequence[str] = (),
    template: Path = DEFAULT_TEMPLATE,
    config: Path | None = None,
    fresh_review: bool = False,
    github: GitHub | None = None,
    parent_root: Path | None = None,
    tool_root: Path = ROOT,
) -> dict[str, Any]:
    if controller_runtime not in RUNTIMES or not controller_model.strip():
        raise LoopError(
            2, "arguments", f"--controller-runtime は {', '.join(RUNTIMES)}、--controller-model は空にしない"
        )
    if type(max_cycles) is not int or not 1 <= max_cycles <= MAX_CYCLES_LIMIT:
        raise LoopError(2, "arguments", f"--max-cycles は 1〜{MAX_CYCLES_LIMIT}")
    if hold_action not in (None, "skip", "fix"):
        raise LoopError(2, "arguments", "--hold-action は skip か fix")
    requested = parse_assign(assign)
    github = github or GitHub()
    root, repository, number = resolve_pr(argument, parent_root)
    assignments = load_assignments(template, config, requested)
    pull = github.pull(repository, number)
    if not pull.open:
        raise LoopError(
            4, "pr_not_open", f"{repository}#{number} は open ではない（state={pull.state}、merged={pull.merged}）"
        )
    review_dir = review_dir_for(root, pull)
    tool_commit = git_output(tool_root, "rev-parse", "HEAD")
    warnings: list[str] = []
    if git_output(tool_root, "status", "--porcelain", "--untracked-files=no"):
        warnings.append(f"{tool_root} に未 commit の変更がある。レビュアーは commit {tool_commit[:12]} のスキルを読む")
    run_id = uuid.uuid4().hex
    run_dir = loop_dir(review_dir) / run_id
    pr = PrRef(repository=pull.repository, number=pull.number, url=pull.url)
    acquire_lock(review_dir, LockRecord(run_id=run_id, pr=pr, run_dir=str(run_dir), created_at=now()))
    try:
        run_dir.mkdir()
        run = RunRecord(
            run_id=run_id,
            pr=pr,
            review_dir=str(review_dir),
            tool_root=str(tool_root),
            tool_commit=tool_commit,
            controller=Controller(model=controller_model, runtime=controller_runtime),
            options=Options(
                max_cycles=max_cycles,
                hold_action=hold_action,
                assign=requested,
                template=str(template),
                config=str(config) if config is not None else None,
                fresh_review=fresh_review,
            ),
            assignments=assignments,
            started_at=now(),
            state="running",
        )
        save_run(run_dir, run)
    except BaseException:
        release_lock(review_dir, run_id)
        raise
    return {
        "status": "ok",
        "run_id": run_id,
        "run_dir": str(run_dir),
        "review_dir": str(review_dir),
        "pr": pr.model_dump(mode="json"),
        "head": pull.head_sha,
        "assignments": assignments,
        "warnings": warnings,
        "next": command("cycle-begin", "--run", str(run_dir)),
    }


def cycle_begin(run_dir: Path, *, github: GitHub | None = None) -> dict[str, Any]:
    run = load_run(run_dir)
    require_owner(run)
    if run.state != "running" or run.result is not None:
        raise LoopError(3, "state", f"run {run.run_id} は {run.state} で終わっている。新しいサイクルを始めない")
    existing = load_cycles(run_dir)
    if existing and existing[-1].state != "ended":
        raise LoopError(3, "state", f"サイクル {existing[-1].cycle} が {existing[-1].state} のまま")
    number = len(existing) + 1
    if number > run.options.max_cycles:
        raise LoopError(3, "state", f"サイクルの上限 {run.options.max_cycles} に達している")
    github = github or GitHub()
    pull = github.pull(run.pr.repository, run.pr.number)
    if not pull.open:
        raise LoopError(4, "pr_not_open", f"PR は open ではない（state={pull.state}、merged={pull.merged}）")
    notes: list[str] = []
    if existing and existing[-1].planning is not None and existing[-1].planning.commit not in (None, pull.head_sha):
        notes.append(f"PR の HEAD が前のサイクルで push した commit {existing[-1].planning.commit} から動いている")
    reused = [] if run.options.fresh_review else find_reusable(Path(run.review_dir), run.pr, pull.head_sha)
    cycle = CycleRecord(
        run_id=run.run_id,
        cycle=number,
        head=pull.head_sha,
        started_at=now(),
        state="planning" if reused else "reviewing",
        review=ReviewPart(mode="reuse" if reused else "run", reused=reused),
    )
    cycle_dir(run_dir, number).mkdir(exist_ok=True)
    save_cycle(run_dir, cycle)
    output: dict[str, Any] = {
        "status": "ok",
        "cycle": number,
        "head": pull.head_sha,
        "review": {"mode": cycle.review.mode, "reused": [item.model_dump(mode="json") for item in reused]},
        "notes": notes,
    }
    if reused:
        output["planning"] = planning_guidance(run)
        output["next"] = command("cycle-end", "--run", str(run_dir))
    else:
        output["next"] = command("review", "--run", str(run_dir))
    return output


def _decision_counts(record: Mapping[str, Any]) -> dict[str, dict[str, int]]:
    counts: dict[str, dict[str, int]] = {"state": {}, "change": {}}
    for item in cast(list[dict[str, Any]], record["decisions"]):
        for key in ("state", "change"):
            value = cast(str, item[key])
            counts[key][value] = counts[key].get(value, 0) + 1
    return counts


def _read_finalize(path: Path) -> dict[str, Any]:
    value = read_json(path)
    if (
        not isinstance(value, dict)
        or cast(dict[str, Any], value).get("outcome") not in ("no_fix_needed", "stopped")
        or not isinstance(cast(dict[str, Any], value).get("merged"), bool)
        or not isinstance(cast(dict[str, Any], value).get("issues"), list)
    ):
        raise LoopError(2, "arguments", f"{path} は finalize.py の結果（outcome・merged・issues）ではない")
    return cast(dict[str, Any], value)


def _read_role_run(path: Path) -> RoleRun:
    from tools.agent_runner.models import BatchResult

    roles = read_json(path / "roles.json")
    try:
        batch = BatchResult.model_validate(cast(dict[str, Any], roles)["batch"])
    except (KeyError, TypeError, ValidationError) as error:
        raise LoopError(2, "arguments", f"{path}/roles.json は run_roles.py の出力ではない") from error
    results = [
        {
            "role": item.role,
            "requested_agent": item.requested_agent,
            "actual_agent": item.actual_agent,
            "state": item.state,
            "identity": item.attempts[-1].identity.model_dump(mode="json") if item.attempts else None,
        }
        for item in batch.results
    ]
    return RoleRun(dir=str(path.resolve()), state=batch.state, assignments=batch.assignments, results=results)


def _hash_if_file(path: Path) -> tuple[str | None, str | None]:
    if path.is_file() and not path.is_symlink():
        return str(path), sha256_file(path)
    return None, None


def cycle_end(
    run_dir: Path,
    *,
    finalize_result: Path | None = None,
    round_dir: Path | None = None,
    role_runs: Sequence[Path] = (),
    record_file: Path | None = None,
    github: GitHub | None = None,
) -> dict[str, Any]:
    run = load_run(run_dir)
    require_owner(run)
    existing = load_cycles(run_dir)
    if not existing or existing[-1].state != "planning" or run.result is not None:
        state = existing[-1].state if existing else "未開始"
        raise LoopError(3, "state", f"計画の段階のサイクルが無い（最後のサイクル: {state}）")
    cycle = existing[-1]
    github = github or GitHub()
    pr_key = run.pr.key()
    try:
        comments = cast(
            list[dict[str, Any]], records.comments_from_api(github.comments(run.pr.repository, run.pr.number))
        )
        state = cast(dict[str, Any], records.read_state(comments, expected_pr=pr_key))
    except records.RecordError as error:
        raise LoopError(4, "record_inconsistent", "; ".join(error.problems)[:600]) from error
    matching = [entry for entry in cast(list[dict[str, Any]], state["rounds"]) if entry["reviewed_head"] == cycle.head]
    comment_id: int | None = None
    if matching:
        latest = max(matching, key=lambda entry: (entry["round"], entry["comment_id"]))
        comment_id = cast(int, latest["comment_id"])
        body = next(cast(str, comment["body"]) for comment in comments if comment["id"] == comment_id)
        record = cast(dict[str, Any], records.extract_record(body))
        prior = records.read_state(comments, expected_pr=pr_key, exclude_comment_ids=[comment_id])
    elif record_file is not None:
        try:
            record = cast(dict[str, Any], records.validate_record(read_json(record_file)))
        except records.RecordError as error:
            raise LoopError(4, "record_inconsistent", "; ".join(error.problems)[:600]) from error
        if record["reviewed_head"] != cycle.head or record["pr"] != pr_key:
            raise LoopError(4, "record_inconsistent", "--record-file の記録は、このサイクルの PR・HEAD のものではない")
        prior = state
    else:
        raise LoopError(
            4,
            "record_missing",
            f"サイクル {cycle.cycle} の HEAD {cycle.head[:12]} の判断の記録が PR に無い。"
            "計画を続け、状況コメントを投稿してから cycle-end を呼ぶ",
            next_command=command("cycle-end", "--run", str(run_dir)),
        )
    try:
        records.check_against(record, prior)
    except records.RecordError as error:
        raise LoopError(4, "record_inconsistent", "; ".join(error.problems)[:600]) from error
    outcome = cast(str, record["outcome"])
    if outcome not in OUTCOMES:
        raise LoopError(
            4, "record_inconsistent", f"新しい loop は結果 {outcome} を受け付けない（{', '.join(OUTCOMES)}）"
        )

    pull = github.pull(run.pr.repository, run.pr.number)
    final_outcome = outcome
    stop_reason = cast(str | None, record.get("stop_reason"))
    merged = False
    finalize: FinalizePart | None = None
    if outcome == "fixes_pushed":
        commit = cast(str, record["commit"])
        if commit == cycle.head or not pull.open or pull.head_sha != commit:
            raise LoopError(
                4,
                "pushed_head_mismatch",
                f"記録の commit {commit[:12]} と PR の HEAD {pull.head_sha[:12]}（state={pull.state}）が一致しない",
            )
    elif outcome == "no_fix_needed":
        if finalize_result is None:
            raise LoopError(
                2, "arguments", "no_fix_needed の記録には --finalize-result（finalize.py の結果ファイル）が要る"
            )
        result = _read_finalize(finalize_result)
        finalize = FinalizePart(
            result_file=str(finalize_result.resolve()),
            result=result,
            round_dir=str(round_dir.resolve()) if round_dir is not None else None,
        )
        merged = cast(bool, result["merged"])
        if merged and (not pull.merged or pull.head_sha != cycle.head):
            raise LoopError(
                4,
                "merge_mismatch",
                f"finalize はマージ済みと返したが、PR は merged={pull.merged}・HEAD {pull.head_sha[:12]}",
            )
        if result["outcome"] == "no_fix_needed":
            if not merged:
                raise LoopError(4, "merge_mismatch", "finalize の結果が no_fix_needed なのにマージされていない")
        else:
            final_outcome = "stopped"
            stop_reason = cast(str | None, result.get("stop_reason")) or "external: finalize が停止理由を返さなかった"

    planning_file, planning_sha = _hash_if_file(Path(run.review_dir) / "verified" / f"{cycle.head[:12]}.planning.json")
    verified_file, verified_sha = _hash_if_file(Path(run.review_dir) / "verified" / f"{cycle.head[:12]}.json")
    cycle.planning = PlanningPart(
        round=cast(int, record["round"]),
        comment_id=comment_id,
        posted=comment_id is not None,
        outcome=final_outcome,
        commit=cast(str | None, record.get("commit")),
        stop_reason=stop_reason if final_outcome == "stopped" else None,
        merged=merged,
        decisions=_decision_counts(record),
        planning_file=planning_file,
        planning_sha256=planning_sha,
        verified_file=verified_file,
        verified_sha256=verified_sha,
        finalize=finalize,
        role_runs=[_read_role_run(path) for path in role_runs],
        ended_at=now(),
    )
    cycle.state = "ended"
    cycle.ended_at = cycle.planning.ended_at
    if final_outcome == "fixes_pushed" and cycle.cycle < run.options.max_cycles:
        next_command = command("cycle-begin", "--run", str(run_dir))
    else:
        run.result = RunResult(
            outcome=final_outcome,
            ended_by="cycle_limit" if final_outcome == "fixes_pushed" else "outcome",
            stop_reason=stop_reason if final_outcome == "stopped" else None,
            merged=merged,
            cycles=cycle.cycle,
        )
        next_command = command("finish", "--run", str(run_dir))
    save_cycle(run_dir, cycle)
    save_run(run_dir, run)
    return {
        "status": "ok",
        "cycle": cycle.cycle,
        "round": record["round"],
        "comment_id": comment_id,
        "outcome": final_outcome,
        "merged": merged,
        "stop_reason": cycle.planning.stop_reason,
        "next": next_command,
    }


def _cycle_summary(cycle: CycleRecord) -> dict[str, Any]:
    return {
        "cycle": cycle.cycle,
        "head": cycle.head,
        "state": cycle.state,
        "review_mode": cycle.review.mode,
        "reviewers": [
            {"agent": item.actual_agent, "verdict": item.verdict, "reason": item.reason}
            for item in cycle.review.reviewers
        ],
        "outcome": cycle.planning.outcome if cycle.planning else None,
        "round": cycle.planning.round if cycle.planning else None,
        "commit": cycle.planning.commit if cycle.planning else None,
    }


def finish(run_dir: Path, *, abort: str | None = None) -> dict[str, Any]:
    run = load_run(run_dir)
    require_owner(run)
    if run.state not in ("running", "held"):
        raise LoopError(3, "state", f"run {run.run_id} は {run.state}")
    existing = load_cycles(run_dir)
    if abort is not None:
        if STOP_REASON.fullmatch(abort) is None:
            raise LoopError(2, "arguments", "--abort は「permission|environment|external: <具体的な障害>」の形で書く")
        if run.result is not None:
            raise LoopError(3, "state", "run は既に結果が決まっている。--abort なしで finish する")
        run.result = RunResult(
            outcome="stopped", ended_by="abort", stop_reason=abort, merged=False, cycles=len(existing)
        )
    elif run.result is None:
        raise LoopError(3, "state", "run はまだ終わっていない。サイクルの途中で止めるときは --abort を付ける")
    unconfirmed = audit_resources(run)
    if unconfirmed:
        run.state = "held"
        save_run(run_dir, run)
        raise LoopError(
            7,
            "resources",
            "停止を確認できない資源があるので、ロックを保持する: " + ", ".join(unconfirmed),
            next_command=command("recover", "--run", str(run_dir)),
        )
    run.state = "ended"
    run.ended_at = now()
    save_run(run_dir, run)
    released = release_lock(Path(run.review_dir), run.run_id)
    return {
        "status": "ok",
        "run_id": run.run_id,
        "pr": run.pr.model_dump(mode="json"),
        "result": run.result.model_dump(mode="json"),
        "cycles": [_cycle_summary(cycle) for cycle in existing],
        "lock_released": released,
        "retained": [resource.path for resource in run.resources if resource.state == "retained"],
    }


def _next_step(run: RunRecord, existing: Sequence[CycleRecord], run_dir: Path) -> list[str] | None:
    if run.state in ("ended", "abandoned"):
        return None
    if run.state == "held":
        return command("recover", "--run", str(run_dir))
    if run.result is not None:
        return command("finish", "--run", str(run_dir))
    if not existing or existing[-1].state == "ended":
        return command("cycle-begin", "--run", str(run_dir))
    if existing[-1].state == "reviewing":
        return command("review", "--run", str(run_dir))
    return command("cycle-end", "--run", str(run_dir))


def status(
    run_dir: Path | None = None,
    *,
    argument: str | None = None,
    github: GitHub | None = None,
    parent_root: Path | None = None,
) -> dict[str, Any]:
    """読み取りだけ。ロックの持ち主、run の状態、次の操作を返す。"""
    if run_dir is None:
        if argument is None:
            raise LoopError(2, "arguments", "status には PR か --run を指定する")
        root, repository, number = resolve_pr(argument, parent_root)
        pull = (github or GitHub()).pull(repository, number)
        review_dir = review_dir_for(root, pull)
        lock = read_lock(review_dir)
        if lock is None:
            return {"status": "ok", "review_dir": str(review_dir), "lock": None, "next": None}
        run_dir = Path(lock.run_dir)
    run = load_run(run_dir)
    lock = read_lock(Path(run.review_dir))
    existing = load_cycles(run_dir)
    return {
        "status": "ok",
        "run_id": run.run_id,
        "run_dir": str(run_dir),
        "pr": run.pr.model_dump(mode="json"),
        "state": run.state,
        "lock_owner": lock.run_id if lock else None,
        "owns_lock": lock is not None and lock.run_id == run.run_id,
        "result": run.result.model_dump(mode="json") if run.result else None,
        "cycles": [_cycle_summary(cycle) for cycle in existing],
        "next": _next_step(run, existing, run_dir),
    }


# --- CLI ----------------------------------------------------------------------------------------------------------


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(prog="loop.py", description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    commands = root.add_subparsers(dest="command", required=True)
    begin = commands.add_parser("start", help="ロックを取り、run を作る")
    begin.add_argument("pr", help="PR の番号（#N・N。親の origin）か URL")
    begin.add_argument("--controller-model", required=True, help="司令塔の正確なモデル ID")
    begin.add_argument("--controller-runtime", required=True, choices=RUNTIMES)
    begin.add_argument("--max-cycles", type=int, default=3)
    begin.add_argument("--hold-action", choices=("skip", "fix"))
    begin.add_argument("--assign", action="append", default=[], metavar="ROLE=AGENT[,AGENT]")
    begin.add_argument("--template", type=Path, default=DEFAULT_TEMPLATE)
    begin.add_argument("--config", type=Path)
    begin.add_argument("--fresh-review", action="store_true", help="現在の HEAD の成果があってもレビュアーを起動する")
    for name in ("cycle-begin", "review"):
        sub = commands.add_parser(name)
        sub.add_argument("--run", type=Path, required=True)
    end = commands.add_parser("cycle-end")
    end.add_argument("--run", type=Path, required=True)
    end.add_argument("--finalize-result", type=Path)
    end.add_argument("--round-dir", type=Path)
    end.add_argument("--role-run", type=Path, action="append", default=[])
    end.add_argument("--record-file", type=Path)
    done = commands.add_parser("finish")
    done.add_argument("--run", type=Path, required=True)
    done.add_argument("--abort", help="permission|environment|external: <具体的な障害>")
    show = commands.add_parser("status")
    show.add_argument("pr", nargs="?")
    show.add_argument("--run", type=Path)
    rescue = commands.add_parser("recover")
    rescue.add_argument("--run", type=Path, required=True)
    rescue.add_argument("--operator-confirmed-stopped", help="停止を確かめた事実（記録に残す）")
    return root


def dispatch(args: argparse.Namespace) -> dict[str, Any]:
    name = cast(str, args.command)
    if name == "start":
        return start(
            args.pr,
            controller_model=args.controller_model,
            controller_runtime=args.controller_runtime,
            max_cycles=args.max_cycles,
            hold_action=args.hold_action,
            assign=args.assign,
            template=args.template.resolve(),
            config=args.config.resolve() if args.config else None,
            fresh_review=args.fresh_review,
        )
    if name == "cycle-begin":
        return cycle_begin(args.run.resolve())
    if name == "cycle-end":
        return cycle_end(
            args.run.resolve(),
            finalize_result=args.finalize_result,
            round_dir=args.round_dir,
            role_runs=args.role_run,
            record_file=args.record_file,
        )
    if name == "finish":
        return finish(args.run.resolve(), abort=args.abort)
    if name == "status":
        return status(args.run.resolve() if args.run else None, argument=args.pr)
    raise LoopError(2, "arguments", f"未対応のサブコマンド: {name}")


def main(argv: Sequence[str] | None = None) -> int:
    args = parser().parse_args(argv)
    try:
        output = dispatch(args)
    except LoopError as error:
        run = getattr(args, "run", None)
        print(
            json.dumps(
                {
                    "status": "error",
                    "stage": error.stage,
                    "reason": error.reason,
                    "run_dir": str(run) if run is not None else None,
                    "next": error.next_command,
                },
                ensure_ascii=False,
            )
        )
        return error.code
    print(json.dumps(output, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
