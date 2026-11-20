"""PR 修正ループ（pr-review-fix-loop）の helper。

司令塔が start → cycle-begin → review → （review-fix-planning）→ cycle-end → … → finish を順に呼ぶ。
check-options は start と同じオプションと agent-runner の設定だけを検査し、PR・ロック・run・GitHub に触れない
（issue-to-pr が worktree を作る前に使う）。
状態は ``<review_dir>/loop/`` に保存し、どのサブコマンドも標準出力に 1 つの JSON を書く。JSON の ``next`` は、
次に実行する完全なコマンド（argv の配列）である。レビュアーは agent-runner で起動し、判断の記録は
``.agents/scripts/review_records.py`` で照合する。形式を足さず、既存の成果をパスと SHA-256 で参照する。

終了コード: 0 成功、1 想定外の内部エラー（stderr に traceback）、2 引数・入力の誤り、3 排他・状態の順序の違反、
4 対象の食い違い、5 外部（GitHub・git・runner）の失敗、6 全レビュアーの失敗、7 資源の停止を確認できない。
"""

from __future__ import annotations

import argparse
import errno
import hashlib
import importlib.util
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from types import ModuleType
from typing import Any, Literal, cast

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT))

from tools.agent_runner import (  # noqa: E402
    Assignment,
    BatchResult,
    Config,
    ConfigError,
    Request,
    Result,
    RunnerError,
    agent_environment,
    load_config,
    run_workflow,
    with_keys,  # noqa: E402
)
from tools.agent_runner.adapters import Adapter, load_adapter  # noqa: E402
from tools.agent_runner.hooks import run_after_run  # noqa: E402
from tools.agent_runner.models import Runtime  # noqa: E402
from tools.agent_runner.worktree_git import remove_guard, retry_any, retry_git  # noqa: E402

SCHEMA = "pr-review-fix-loop/v1"
HELPER = Path(__file__).resolve()
DEFAULT_TEMPLATE = ROOT / ".devcontainer/agent-runner.toml"
RUNTIMES = ("claude-code", "devin", "pi", "codex", "cursor")
FIX_ROLES = ("implement", "self-review", "fix-check")
ROLES = ("inspect", *FIX_ROLES)
OUTCOMES = ("fixes_pushed", "no_fix_needed", "stopped")
STOP_REASON = re.compile(r"(?:permission|environment|external): \S.*", re.DOTALL)
# commit の完全な SHA（GitHub の REST が返す形）
SHA_PATTERN = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")
MAX_CYCLES_LIMIT = 10
# 使い捨ての runner の出力を置く /tmp のディレクトリ名（AGENTS.md の「PR 修正ループの所有 worktree」と同じ接頭辞）
TMP_PREFIX = "agent-workspace-pr-loop-"
# 段階 2（#628）より前の接頭辞。旧い run が記録した出力ディレクトリも cleanup_output で回収する
LEGACY_TMP_PREFIXES = ("maatlog-pr-loop-",)
# start が現在の Herdr ペインの名前を変えるときの herdr の期限（秒）。応答が無くても start を待たせ続けない
HERDR_TIMEOUT_SECONDS: float = 10
_HISTORY_ROW = re.compile(r"^\|[^|\n]*\|\s*`?(?P<head>[0-9a-f]+)`?\s*\|\s*(?:Initial|Update)\s*\|\s*$", re.MULTILINE)


def _load(name: str, path: Path) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


diagnostics = _load("pr_review_fix_loop_diagnostics", HELPER.with_name("diagnostics.py"))


target = _load("pr_review_fix_loop_review_target", ROOT / ".agents/scripts/review_target.py")
# 固定した run の batch と保存成果の対応。通常入口（review_target --for-planning）と共有する
source_identity = _load(
    "pr_review_fix_loop_review_source_identity", ROOT / ".agents/scripts/review_source_identity.py"
)
records = _load("pr_review_fix_loop_review_records", ROOT / ".agents/scripts/review_records.py")
findings = _load("pr_review_fix_loop_review_findings", ROOT / ".agents/scripts/review_findings.py")
review_entry = _load("pr_review_fix_loop_review_run", ROOT / ".agents/skills/pr-review/scripts/review_run.py")
review_identity = _load(
    "pr_review_fix_loop_review_identity", ROOT / ".agents/skills/pr-review/scripts/review_identity.py"
)
run_roles = _load("pr_review_fix_loop_run_roles", ROOT / ".agents/skills/review-fix-planning/scripts/run_roles.py")


class LoopError(Exception):
    """利用者・司令塔に返す失敗。``code`` は終了コード、``stage`` は拒否した段階。"""

    def __init__(
        self,
        code: int,
        stage: str,
        reason: str,
        *,
        next_command: list[str] | None = None,
        requires_input: dict[str, str] | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(reason)
        self.code = code
        self.stage = stage
        self.reason = reason
        self.next_command = next_command
        # next_command に足す引数のうち、司令塔が事実を確かめて書く値（{オプション: 書く内容}）。
        # 書きかけの値を実行させないよう、next_command には含めない
        self.requires_input = requires_input
        self.details = details


_PLACEHOLDER = re.compile(r"<[^<>]*>")
# recover が求める確認の事実（LoopError.requires_input）
CONFIRM_STOPPED = {
    "--operator-confirmed-stopped": (
        "runner とレビュアーのプロセスが残っていないことを確かめた事実（例: 確かめたコマンドと結果）"
    )
}


def require_fact(option: str, value: str) -> str:
    """司令塔が書く値を検査する。空や、<...> のような書きかけの値を受け付けない。"""
    text = value.strip()
    if not text or _PLACEHOLDER.search(text):
        raise LoopError(2, "arguments", f"{option} には確かめた事実を具体的に書く（空や <...> の形は受け付けない）")
    return text


# --- 記録のモデル -------------------------------------------------------------------------------------------------


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_by_name=True, validate_by_alias=True, serialize_by_alias=True)


# diagnostics.py と同じ列挙値。diagnostics は実行時に読み込むため、型検査のためにここでも定義する
Cause = Literal[
    "preparation",
    "launcher_setup",
    "authentication",
    "approval",
    "rate_limit",
    "sandbox",
    "timeout",
    "connection",
    "runtime_error",
    "response_extraction",
    "review_tool_changed",
    "unknown",
]
Repair = Literal[
    "setup_pi_superagents",
    "install_opendesign_go_reasoning",
    "setup_provider",
    "forward_env",
    "refresh_pi_models",
]
NextAction = Literal[
    "run_setup",
    "forward_env",
    "provide_credential",
    "install_bwrap",
    "update_pi",
    "inspect_launcher",
    "refresh_pi_models",
]


class LauncherPreflight(StrictModel):
    """ランチャーが Pi を起動する前に止まった理由（diagnostics.LauncherPreflight と同じ形）。"""

    launcher: str
    kind: Literal["setup", "credential"]
    repair: Repair | None = None
    setup_script: str | None = None
    missing_env: str | None = None
    next_action: NextAction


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
    # 旧 run の履歴。新しい run は None。ファイルは開かない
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


class HerdrPane(StrictModel):
    """start が現在の Herdr ペインの名前を変えた結果。"""

    state: Literal["renamed", "skipped", "failed"]
    pane_id: str | None
    label: str
    reason: str | None = None


class BaseMerge(StrictModel):
    """base を取り込んだ merge commit とその親。親は GitHub の順序のまま（1 つ目が feature 側、2 つ目が base 側）。"""

    commit: str
    parents: list[str]


class RepairRecord(StrictModel):
    """1 回の修復の実行。stdout・stderr の本文と値は記録しない。"""

    cycle: int
    repair: Repair
    setup_script: str | None
    missing_env: str | None
    agent: str
    state: Literal["started", "succeeded", "failed", "timed_out", "unavailable"]
    exit_code: int | None
    started_at: str
    ended_at: str | None
    seconds: float | None
    tool_commit: str
    rewrote_all_tiers: bool
    next_action: NextAction | None


class RepairProbe(StrictModel):
    """修復した担当のランチャーを ``--version`` で確かめた結果。"""

    exit_code: int | None
    cause: Cause | None


class RepairTarget(StrictModel):
    """修復の対象の担当と、その試行の診断への参照。"""

    agent: str
    request_id: str
    diagnostic_file: str | None
    preflight: LauncherPreflight
    state: Literal["pending", "succeeded", "failed"]
    next_action: NextAction | None
    probes: list[RepairProbe]

    @field_validator("preflight", mode="before")
    @classmethod
    def _preflight(cls, value: object) -> object:
        """diagnostics.LauncherPreflight のインスタンスも、同じ形の model として受け付ける。"""
        if isinstance(value, LauncherPreflight):
            return value
        dump = getattr(value, "model_dump", None)
        return cast(Any, dump)(mode="json") if callable(dump) else value


class RepairPart(StrictModel):
    """レビューの 1 回目の batch の後に提案した修復と、その結果。"""

    state: Literal["pending", "done"]
    targets: list[RepairTarget]


class RunRecord(StrictModel):
    schema_: Literal["pr-review-fix-loop/v1"] = Field(default="pr-review-fix-loop/v1", alias="schema")
    kind: Literal["run"] = "run"
    run_id: str
    pr: PrRef
    review_dir: str
    tool_root: str
    tool_commit: str
    # この印がある run は、レビュアーの skill・参照文書・helper を tool_commit に固定する。
    # 印の無い旧 run では項目を保存しない（新 run を旧版が厳格検証で拒否できるようにする）
    pinned_review_tools: Literal[True] | None = None
    controller: Controller
    options: Options
    assignments: dict[str, dict[str, Any]]
    started_at: str
    state: Literal["running", "ended", "held", "abandoned"]
    ended_at: str | None = None
    aborted_at: str | None = None
    result: RunResult | None = None
    resources: list[Resource] = Field(default_factory=list[Resource])
    notes: list[str] = Field(default_factory=list[str])
    # この項目より前に作った run には無い
    herdr_pane: HerdrPane | None = None
    # --base-merge で渡された merge commit。この run のすべてのサイクルの依頼文に入れる
    base_merge: BaseMerge | None = None
    # 修復の実行結果と、転送した環境変数の名前（値は持たない）。この項目より前に作った run には無い
    repairs: list[RepairRecord] = Field(default_factory=list[RepairRecord])
    env_overrides: dict[str, list[str]] = Field(default_factory=dict[str, list[str]])
    repaired_agents: list[str] = Field(default_factory=list[str])


RejectedStage = Literal["runner", "payload", "binding", "head", "artifacts"]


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
    # 却下したときの段階と、却下した試行に実際に渡した指示（request.json の写し）。stdout・stderr は写さない
    rejected_stage: RejectedStage | None = None
    # 受け入れに必要な検査（agy の runner の成功・停止・exit0 と帰属の照合、新しい run の固定した
    # レビュー用 checkout の照合）の失敗。他の成功レビューでも工程を止め、再実行しない
    identity_rejected: bool = False
    request_file: str | None = None
    request_sha256: str | None = None
    # 回収前に保存した診断への参照。保存不能なら diagnostic_error を返して出力を保持する。
    diagnostic_file: str | None = None
    diagnostic_sha256: str | None = None
    diagnostic_error: str | None = None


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
    # 非 blocking な観測。ほかの checkout の変化・回収と clean な main HEAD の移動。古い記録は空
    unprotected_changes: list[str] = Field(default_factory=list[str])


class CleanupInfo(StrictModel):
    state: Literal["removed", "retained"]
    retained: list[str]


class RerunPart(StrictModel):
    """runner は成功したが loop が受け付けなかったレビュアーの、同じサイクルでの 1 回だけの再実行。"""

    agents: list[str]
    # 再実行で置き換えた 1 回目の記録
    replaced: list[ReviewerEntry]
    # 修復して再実行に載せた担当（既存の再実行に足した分を含む）
    repaired: list[str] = Field(default_factory=list[str])
    output_dir: str | None = None
    # 起動の前に決めて保存した runner の run ID。成果の provenance の run_id と対応する
    reserved_run_id: str | None = None
    started_at: str | None = None
    ended_at: str | None = None
    seconds: float | None = None
    batch: BatchInfo | None = None
    after_run_started: bool = False
    after_run: list[dict[str, Any]] | None = None
    cleanup: CleanupInfo | None = None


class ReviewPart(StrictModel):
    mode: Literal["run", "reuse"]
    output_dir: str | None = None
    # 起動の前に決めて保存した runner の run ID。成果の provenance の run_id と対応する
    reserved_run_id: str | None = None
    comments_file: str | None = None
    started_at: str | None = None
    ended_at: str | None = None
    seconds: float | None = None
    batch: BatchInfo | None = None
    after_run_started: bool = False
    after_run: list[dict[str, Any]] | None = None
    reviewers: list[ReviewerEntry] = Field(default_factory=list[ReviewerEntry])
    reused: list[ReusedReview] = Field(default_factory=list[ReusedReview])
    cleanup: CleanupInfo | None = None
    rerun: RerunPart | None = None
    repair: RepairPart | None = None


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
    # cycle-begin の時点で PR にあった判断の記録の最大の round。cycle-end はこれより後の記録だけを受け付ける
    prior_round: int = 0
    review: ReviewPart
    planning: PlanningPart | None = None


class Reconciliation(StrictModel):
    """原記録を変更せず、マージ後の中断について後から照合した証拠を保存する。"""

    schema_: Literal["pr-review-fix-loop/v1"] = Field(default="pr-review-fix-loop/v1", alias="schema")
    kind: Literal["reconcile"] = "reconcile"
    run_id: str
    pr: PrRef
    cycle: int
    head: str
    run_sha256: str
    cycle_sha256: str
    finalize: FinalizePart
    finalize_sha256: str
    comment_id: int
    comment_sha256: str
    comment_created_at: str
    comment_updated_at: str
    merged_at: str
    round: int
    result: RunResult
    reconciled_at: str


# --- 入出力 -------------------------------------------------------------------------------------------------------


def now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 16), b""):
            digest.update(block)
    return digest.hexdigest()


def write_json(path: Path, value: BaseModel | Mapping[str, Any] | Sequence[Any], *, exclusive: bool = False) -> None:
    """一時ファイルから公開する。exclusive=True では既存ファイルを上書きしない。"""
    data = value.model_dump(mode="json") if isinstance(value, BaseModel) else value
    text = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    descriptor, temporary = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        if exclusive:
            os.link(temporary, path)
            Path(temporary).unlink()
        else:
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
    """run を保存する。旧 run では固定の印を書き足さない（読み取り後の更新でも省く）。"""
    data = run.model_dump(mode="json")
    if data.get("pinned_review_tools") is None:
        data.pop("pinned_review_tools", None)
    write_json(run_dir / "run.json", data)


def load_cycles(run_dir: Path) -> list[CycleRecord]:
    found: list[CycleRecord] = []
    number = 1
    while cycle_path(run_dir, number).exists():
        found.append(read_model(cycle_path(run_dir, number), CycleRecord))
        number += 1
    return found


def save_cycle(run_dir: Path, cycle: CycleRecord) -> None:
    """cycle を保存する。予約の無い run・part では起動前の run ID を書き足さない（旧 run を旧版で読める形に保つ）。"""
    data: dict[str, Any] = cycle.model_dump(mode="json")
    review = data.get("review")
    if isinstance(review, dict):
        review = cast(dict[str, Any], review)
        parts: list[dict[str, Any]] = [review]
        rerun = review.get("rerun")
        if isinstance(rerun, dict):
            parts.append(cast(dict[str, Any], rerun))
        for part in parts:
            if part.get("reserved_run_id") is None:
                part.pop("reserved_run_id", None)
    write_json(cycle_path(run_dir, cycle.cycle), data)


def command(subcommand: str, *args: str) -> list[str]:
    """この helper を同じ版で呼び直す完全なコマンド。

    review は runner を起動するので、ランチャー起動セッションでも key を届けるため with_keys.py 経由にする。
    """
    if subcommand == "review":
        return [
            "uv",
            "run",
            "--project",
            str(ROOT / "tools/devenv"),
            "--locked",
            "python",
            str(ROOT / "tools/agent_runner/with_keys.py"),
            "--",
            "python",
            str(HELPER),
            "review",
            *args,
        ]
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


def _check_git_result(args: tuple[str, ...], result: subprocess.CompletedProcess[str]) -> str:
    if result.returncode:
        raise LoopError(5, "git", f"git {' '.join(args[:2])} が失敗した: {result.stderr.strip()[:300]}")
    return result.stdout.strip()


def git_output(root: Path, *args: str) -> str:
    result = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, check=False)
    return _check_git_result(args, result)


_REPAIR_TIMEOUT_SECONDS = 600.0
_PROBE_TIMEOUT_SECONDS = 60.0
_BWRAP_MISSING = "bwrap (bubblewrap) が見つかりません"


def child_environment(config: Config, agents: Iterable[str], overrides: Mapping[str, Sequence[str]]) -> dict[str, str]:
    """runner と probe の子に渡す元の環境。担当の env と転送の上書きの不足だけを with_keys の読み元から補う。"""
    names: set[str] = set()
    for agent in agents:
        agent_config = config.agents.get(agent)
        if agent_config is not None:
            names.update(agent_config.env)
        names.update(overrides.get(agent, ()))
    environment, _ = with_keys.fill_environment(os.environ, names, with_keys.key_sources())
    return environment


def run_repair_command(
    argv: Sequence[str], *, cwd: Path, env: Mapping[str, str], timeout: float
) -> tuple[int | None, str]:
    """許可した修復のコマンドを起動する。stdout は捨て、stderr はメモリでだけ読む。"""
    try:
        result = subprocess.run(
            list(argv),
            cwd=cwd,
            env=dict(env),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            text=True,
            check=False,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return None, ""
    except OSError:
        return 127, ""
    return result.returncode, result.stderr or ""


def probe_launcher(argv: Sequence[str], *, env: Mapping[str, str], timeout: float) -> tuple[int | None, str, str]:
    """ランチャーを ``--version`` で起動し、終了コード・stdout・stderr をメモリだけで返す。"""
    try:
        result = subprocess.run(
            list(argv),
            env=dict(env),
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            check=False,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return None, "", ""
    except OSError:
        return 127, "", ""
    return result.returncode, result.stdout or "", result.stderr or ""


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
    # 中身を書いた一時ファイルを link で置く（新規作成だけで、空や書きかけのロックを残さない）
    descriptor, temporary = tempfile.mkstemp(dir=path.parent, prefix=".lock.", suffix=".tmp")
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            stream.write(lock.model_dump_json(indent=2) + "\n")
        os.link(temporary, path)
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
    finally:
        Path(temporary).unlink(missing_ok=True)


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
    merged_at: str | None = None
    # REST の mergeable・mergeable_state・base.ref。mergeable は計算中なら null
    mergeable: bool | None = None
    mergeable_state: str | None = None
    base_ref: str | None = None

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
            base = cast(dict[str, Any], value["base"])
            # 正式な名前（base 側の full_name）を使う。大文字小文字の違う指定で、ロックや保存先が分かれないようにする
            canonical = cast(str, cast(dict[str, Any], base["repo"])["full_name"])
            state = PullState(
                repository=canonical,
                number=value["number"],
                url=value["html_url"],
                state=value["state"],
                merged=value["merged"],
                head_sha=head["sha"],
                head_ref=head["ref"],
                merged_at=value.get("merged_at"),
                mergeable=value.get("mergeable"),
                mergeable_state=value.get("mergeable_state"),
                base_ref=base.get("ref"),
            )
        except (KeyError, TypeError, ValidationError) as error:
            raise LoopError(5, "github", f"{repository}#{number} の PR の応答を読めない") from error
        if (
            state.number != number
            or state.repository.lower() != repository.lower()
            or SHA_PATTERN.fullmatch(state.head_sha) is None
        ):
            raise LoopError(5, "github", f"{repository}#{number} の PR の応答が依頼と食い違う")
        return state

    def commit_parents(self, repository: str, sha: str) -> list[str]:
        """commit の親の SHA（GitHub の順序）。親の checkout は対象の commit を持たないので API で読む。"""
        data = self._api(f"repos/{repository}/commits/{sha}")
        try:
            value = cast(dict[str, Any], data)
            if value["sha"] != sha:
                raise LoopError(5, "github", f"{repository}@{sha} の commit の応答が依頼と食い違う")
            parents = [cast(str, cast(dict[str, Any], item)["sha"]) for item in cast(list[Any], value["parents"])]
        except (KeyError, TypeError) as error:
            raise LoopError(5, "github", f"{repository}@{sha} の commit の応答を読めない") from error
        if any(SHA_PATTERN.fullmatch(parent) is None for parent in parents):
            raise LoopError(5, "github", f"{repository}@{sha} の commit の応答が依頼と食い違う")
        return parents

    def compare_status(self, repository: str, base: str, head: str) -> str:
        """``compare/<base>...<head>`` の status（identical・ahead・behind・diverged）。"""
        data = self._api(f"repos/{repository}/compare/{base}...{head}")
        if not isinstance(data, dict) or not isinstance(cast(dict[str, Any], data).get("status"), str):
            raise LoopError(5, "github", f"{repository} の compare {base}...{head} の応答を読めない")
        return cast(str, cast(dict[str, Any], data)["status"])

    def comments(self, repository: str, number: int) -> Any:
        """``gh api --paginate --slurp`` の出力（ページの配列）をそのまま返す。"""
        return self._api("--paginate", "--slurp", f"repos/{repository}/issues/{number}/comments")

    def comment(self, repository: str, comment_id: int) -> dict[str, Any]:
        """判断の記録の正規化では落ちる、投稿・更新日時も取得する。"""
        value = self._api(f"repos/{repository}/issues/comments/{comment_id}")
        if not isinstance(value, dict) or cast(dict[str, Any], value).get("id") != comment_id:
            raise LoopError(5, "github", "指定コメントの応答が依頼と食い違う")
        return cast(dict[str, Any], value)


# --- Herdr --------------------------------------------------------------------------------------------------------


def rename_pane(number: int, *, repository: str, issue_number: int | None = None) -> HerdrPane:
    """現在の Herdr ペインを、Issue 起点なら repo と Issue 番号、それ以外なら PR 番号で命名する。

    ほかのペインやフォーカスは変えない。ペインの名前は表示だけの情報なので、失敗しても例外にせず結果で返す。
    """
    label = f"{repository.rsplit('/', 1)[-1]}:#{issue_number}" if issue_number is not None else f"PR#{number}"
    pane_id = os.environ.get("HERDR_PANE_ID", "")
    if os.environ.get("HERDR_ENV") != "1":
        return HerdrPane(state="skipped", pane_id=None, label=label, reason="HERDR_ENV が 1 ではない（Herdr の外）")
    if not pane_id.strip():
        return HerdrPane(state="skipped", pane_id=None, label=label, reason="HERDR_PANE_ID が空")
    try:
        result = subprocess.run(
            ["herdr", "pane", "rename", pane_id, label],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            check=False,
            timeout=HERDR_TIMEOUT_SECONDS,
        )
    except FileNotFoundError:
        reason = "herdr が PATH に無い"
    except subprocess.TimeoutExpired:
        reason = f"herdr pane rename が {HERDR_TIMEOUT_SECONDS:g} 秒以内に終わらなかった"
    except OSError as error:
        reason = f"herdr を起動できない: {error}"
    else:
        if result.returncode == 0:
            return HerdrPane(state="renamed", pane_id=pane_id, label=label)
        detail = (result.stderr or "").strip()[:300]
        reason = f"herdr pane rename が終了コード {result.returncode} で失敗した: {detail}"
    return HerdrPane(state="failed", pane_id=pane_id, label=label, reason=reason)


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


def _refuse_retired_config(run: RunRecord) -> None:
    if run.options.config is not None:
        raise LoopError(
            2,
            "config",
            "廃止した --config で始めた run のため続けられない。finish --abort で終えてから start し直す",
        )


def load_review_config(run: RunRecord) -> Config:
    _refuse_retired_config(run)
    inspect = {"inspect": run.options.assign["inspect"]} if "inspect" in run.options.assign else None
    try:
        return load_config(Path(run.options.template), assignments=inspect, workflow="review")
    except ConfigError as error:
        raise LoopError(2, "config", f"agent-runner の設定を使えない（{error.category}）") from error


def load_assignments(template: Path, assign: Mapping[str, list[str]]) -> dict[str, dict[str, Any]]:
    """雛形 < --assign で読み込み、review の inspect と fix の各役割の有効な割り当てを返す。

    read-only の sandbox で helper を起動できない codex の担当は、レビュアー（inspect）にも割り当てられない（#731）。
    inspect・self-review は pr-review の prepare 対応外の runtime の担当も、起動の前に拒否する（#971）。
    """
    inspect = {role: agents for role, agents in assign.items() if role == "inspect"}
    fix = {role: agents for role, agents in assign.items() if role in FIX_ROLES}
    try:
        review_config = load_config(template, assignments=inspect or None, workflow="review")
        fix_config = load_config(template, assignments=fix or None, workflow="fix")
    except ConfigError as error:
        raise LoopError(2, "config", f"agent-runner の設定を使えない（{error.category}）") from error
    review_assignments = review_config.workflows["review"].assignments
    fix_assignments = fix_config.workflows["fix"].assignments
    if "inspect" not in review_assignments or review_assignments["inspect"].agents == ["self"]:
        raise LoopError(2, "config", "workflows.review の inspect に runner で起動する agent が割り当てられていない")
    try:
        run_roles.reject_review_agents(review_config, "review", ("inspect",))
    except run_roles.RoleInputError as error:
        raise LoopError(
            2,
            "config",
            f"レビュアー（inspect）に使えない担当（{error}）。--assign inspect=… か --template の設定を直す",
        ) from error
    missing = [role for role in FIX_ROLES if role not in fix_assignments]
    if missing:
        raise LoopError(2, "config", f"workflows.fix に {', '.join(missing)} の割り当てが無い")
    try:
        run_roles.project(fix_config, "implement")
        review_roles = run_roles.project(fix_config, "self-review")
        run_roles.reject_review_agents(review_roles, "fix", ("self-review", "fix-check"))
    except (ConfigError, run_roles.RoleInputError) as error:
        raise LoopError(
            2,
            "config",
            f"run_roles.py が拒否する fix の割り当て（{run_roles.failure_reason(error)}）。"
            "--assign か --template の設定を直す",
        ) from error
    return {
        "review": {"inspect": review_assignments["inspect"].model_dump(mode="json")},
        "fix": {role: fix_assignments[role].model_dump(mode="json") for role in FIX_ROLES},
    }


def check_options(
    *,
    max_cycles: int,
    hold_action: str | None,
    assign: Sequence[str],
    template: Path,
    fresh_review: bool = False,
) -> tuple[Options, dict[str, dict[str, Any]]]:
    """start のオプションと agent-runner の設定を検査し、run に保存する options と有効な割り当てを返す。

    start と check-options の両方から呼び、検査が食い違わないようにする（#678）。PR・ロック・GitHub に触れない。
    """
    if type(max_cycles) is not int or not 1 <= max_cycles <= MAX_CYCLES_LIMIT:
        raise LoopError(2, "arguments", f"--max-cycles は 1〜{MAX_CYCLES_LIMIT}")
    if hold_action not in (None, "skip", "fix"):
        raise LoopError(2, "arguments", "--hold-action は skip か fix")
    requested = parse_assign(assign)
    assignments = load_assignments(template, requested)
    options = Options(
        max_cycles=max_cycles,
        hold_action="skip" if hold_action is None else hold_action,
        assign=requested,
        template=str(template),
        config=None,
        fresh_review=fresh_review,
    )
    return options, assignments


def planning_guidance(run: RunRecord) -> dict[str, Any]:
    """司令塔が review-fix-planning と run_roles.py に渡す値（組み立て直させない）。"""
    _refuse_retired_config(run)
    options: list[str] = ["--template", run.options.template]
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


def history_matches_head(markdown: str, head: str) -> bool:
    """最後の history 行の HEAD 全体が、対象の完全 SHA の前置になっているか。"""
    history_head = last_history_head(markdown)
    return history_head is not None and len(history_head) >= 12 and head.startswith(history_head)


def find_reusable(review_dir: Path, pr: PrRef, head: str, *, config: Config, reuse: bool = True) -> list[ReusedReview]:
    """現在の HEAD を対象にした、検査を通る成果 2 件（候補一覧と、対になる本文）を探す。

    agy の成果は対応する実行記録の runner 欄を照合する。固定した run の成果は、その run のサイクル記録で
    受け付けたものだけを使う。未照合・不一致の agy 成果は再利用リストから省くだけでなく、
    全件収集へ混ざる前に工程を止める（LoopError）。保存済み成果は改変・削除しない。
    再利用するのは provenance の role が inspect で、agent_id が実効 inspect の一次担当・fallback にある成果だけ
    （司令塔の自己レビューなどはレビュアーの代わりにしない）。
    reuse=False（fresh_review）は再利用こそしないが、agy 成果の未照合の検出は同じく行う。固定した run の
    受け付けの照合は再利用するときだけ行い、そうでないときはレビュアーを起動して成果を置き換えさせる
    （置き換えられなかったときは計画の直前の照合が止める）。
    """
    folder = review_dir / "findings"
    if not folder.is_dir() or folder.is_symlink():
        return []
    review_workflow = config.workflows.get("review")
    inspect = review_workflow.assignments.get("inspect") if review_workflow is not None else None
    inspect_agents: set[str] = set()
    if inspect is not None:
        inspect_agents = set(inspect.agents) | set(inspect.fallback)
    suffix = f"-{head[:12]}.json"
    pinned = source_identity.pinned_batches(review_dir)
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
                or not history_matches_head(markdown, head)
            ):
                continue
            findings.check_pair(markdown, document)
        except OSError, ValueError:
            continue
        try:
            review_identity.validate_reusable(
                document, findings_path=path, review_path=review, review_dir=review_dir, config=config
            )
        except ValueError as error:
            raise LoopError(
                4,
                "reuse",
                f"agy の保存済み成果 {path.name} を照合できない: {error}。"
                "未照合の成果を計画へ渡さない。成果は変更・削除しない",
            ) from error
        reviewer = cast(dict[str, Any], document["reviewer"])
        provenance = cast(dict[str, Any], reviewer.get("provenance") or {})
        if not reuse:
            continue
        if reviewer.get("review_file") != review.name:
            continue
        if provenance.get("role") != "inspect" or provenance.get("agent_id") not in inspect_agents:
            continue
        blocks, has_invalid = findings.parse_execution_blocks(markdown)
        if has_invalid or len(blocks) > 1:
            continue
        if blocks and (
            blocks[0].get("reviewed_head") != head
            or blocks[0].get("reviewer") != document.get("reviewer")
            or blocks[0].get("timing") != document.get("timing")
        ):
            continue
        review_sha256 = sha256_file(review)
        findings_sha256 = sha256_file(path)
        if (
            source_identity.pinned_acceptance(
                pinned, provenance.get("run_id"), review_sha256=review_sha256, findings_sha256=findings_sha256
            )
            is False
        ):
            raise LoopError(
                4,
                "reuse",
                f"固定した run の保存済み成果 {path} は、その run のサイクル記録で受け付けられていない。"
                "未照合の成果を計画へ渡さない。手で変更・削除しない。"
                "同じ担当を残して新しい HEAD または --fresh-review で置き換えるか、"
                "担当を外す場合はこの run を止めた後、次の run でレビューを起動する前に "
                f"archive-rejected --run <次のrun_dir> --findings {path} で本文を履歴へ保全する",
            )
        found.append(
            ReusedReview(
                model=reviewer["model"],
                runtime=reviewer["runtime"],
                review_file=str(review),
                review_sha256=review_sha256,
                findings_file=str(path),
                findings_sha256=findings_sha256,
                reviewed_head=head,
                active_findings=len(cast(list[Any], document["findings"])),
            )
        )
    return found


# --- レビュアー ---------------------------------------------------------------------------------------------------


def review_write_exceptions(run: RunRecord) -> tuple[str, ...]:
    """inspect のレビュアーに、runner の作業範囲の指示への例外として載せる書き込み先。

    helper が管理する書き込み先は pr-review の ``review_run.helper_write_exceptions`` が定める（review-fix-planning の
    self-review と同じ一覧）。
    最後の行（ランタイムが自分で作るファイル。loop が回収でディレクトリごと捨てる）は loop だけのもの。
    """
    review_dir = Path(run.review_dir)
    parent = review_dir.parents[3]
    common = git_output(parent, "rev-parse", "--path-format=absolute", "--git-common-dir")
    return (
        *review_entry.helper_write_exceptions(
            tool_root=Path(run.tool_root),
            parent=parent,
            parent_git=Path(common),
            review_dir=str(review_dir),
            number=run.pr.number,
            pinned=bool(run.pinned_review_tools),
        ),
        "files that the agent runtime or its extensions create by themselves in the directory you were launched in: "
        "they belong to the runtime, not to you. Do not edit or delete them, and do not count them as your "
        "modifications; the caller discards that directory",
    )


def reviewer_prompt(
    *,
    tool_root: Path,
    pr: PrRef,
    head: str,
    comments_file: Path,
    runtimes: Mapping[str, str],
    base_merge: BaseMerge | None = None,
    tool_commit: str | None = None,
) -> str:
    """全レビュアーに同じものを渡す依頼文。値は末尾の JSON ブロックに置く。

    tool_commit がある新 run では、起動した cwd（runner の attempt worktree）の skill・参照文書・helper を
    その commit に固定する。無い旧 run は従来の source checkout（tool_root）を指す。
    """
    pinned = tool_commit is not None
    parameters: dict[str, Any] = {
        "pr_url": pr.url,
        "pr_head": head,
        "records_comments": str(comments_file),
        "tool_root": str(tool_root),
        "skill": (
            ".agents/skills/pr-review/SKILL.md" if pinned else str(tool_root / ".agents/skills/pr-review/SKILL.md")
        ),
        "helper": (
            ".agents/skills/pr-review/scripts/review_run.py"
            if pinned
            else str(tool_root / ".agents/skills/pr-review/scripts/review_run.py")
        ),
        "runtimes": dict(sorted(runtimes.items())),
    }
    if pinned:
        parameters["tool_commit"] = tool_commit
        steps = [
            "最初に、起動した cwd（runner の worktree）にある `skill`（pr-review の SKILL.md）と、"
            "その参照文書（references/time-budget.md・evidence.md・noninteractive.md）を全文読み、その手順に従う。"
            "`skill`・`helper` は起動した cwd からの相対パスで、その cwd は `tool_commit` の checkout である。"
            "skill・参照文書・helper は起動した cwd の版だけを使い、"
            "`tool_root`（親の main checkout）や他の checkout にある同名のものは使わない"
            "（版の混用を防ぐため）。`tool_root` は Python 環境"
            "（`uv run --project <tool_root>/tools/devenv --locked`）のためだけに使う。"
            "helper は `helper` を `uv run --project <tool_root>/tools/devenv --locked python` で実行する。",
            "prepare には `--pr <pr_url>`、`--runtime <runtimes の、自分の Request.agent_id の値>`、"
            "`--request <起動した cwd の親にある request.json>`、`--records-comments <records_comments>`、"
            "`--tool-commit <tool_commit>` を渡す。"
            "モデル名は pr-review のランタイムごとの規則に従う"
            "（Codex は省略、Pi は PI_PROVIDER と PI_MODEL を確かめる）。"
            "`--review-commit` は付けない。complete も起動した cwd から呼ぶ。"
            "state を作る前の fail には `--tool-commit <tool_commit>` を渡し、state がある fail には付けない。",
            "prepare が返した reviewed_head が pr_head と違うときは、レビューせずに fail で終える"
            "（PR の HEAD が動いた）。",
        ]
    else:
        steps = [
            "最初に `skill`（pr-review の SKILL.md）と、その参照文書（references/time-budget.md・evidence.md・"
            "noninteractive.md）を全文読み、その手順に従う。"
            "`tool_root` は skill と helper の置き場所（source checkout）で、起動した cwd（runner の worktree）とは"
            "別の checkout である。skill・参照文書・helper は `tool_root` の版だけを使い、"
            "起動した cwd や他の checkout にある同名のものは使わない"
            "（版の混用を防ぐため。`tool_root` の版を使うことはこの禁止に当たらない）。"
            "helper は `helper` を `uv run --project <tool_root>/tools/devenv --locked python` で実行する。",
            "prepare には `--pr <pr_url>`、`--runtime <runtimes の、自分の Request.agent_id の値>`、"
            "`--request <起動した cwd の親にある request.json>`、`--records-comments <records_comments>` を渡す。"
            "モデル名は pr-review のランタイムごとの規則に従う"
            "（Codex は省略、Pi は PI_PROVIDER と PI_MODEL を確かめる）。"
            "`--review-commit` は付けない。complete も起動した cwd から呼ぶ。",
            "prepare が返した reviewed_head が pr_head と違うときは、レビューせずに fail で終える"
            "（PR の HEAD が動いた）。",
        ]
    if base_merge is not None:
        parameters["base_merge"] = base_merge.model_dump(mode="json")
        steps.append(
            "`base_merge` はこの PR に base を取り込んだ最新の merge commit とその 2 つの親である。"
            "PR 全体の差分に加えて、"
            "`git rev-list --first-parent --merges <base_merge.commit> --not <base_merge.parents[1]>` が出す"
            " merge commit のすべて（PR の first-parent の履歴にある merge commit。最新の `base_merge.commit`、"
            "前の run がレビューを経ずに終わった取り込み、前の起動の取り込みを含む。件数は決まっていないので、"
            "出力をすべて読む）について、`git show --remerge-diff <commit>` と 2 つの親"
            "（1 つ目が feature 側、2 つ目が base 側）を読み、"
            "競合の箇所で両側の変更が残っているかを確かめる"
            "（merge-base からの差分には、解消で落として base と同じになった変更が現れないため）。"
            "remerge-diff に競合の箇所の外の変更（base 側の変更に PR 側を合わせる追随）があれば、"
            "PR の差分の行だけを base の新しい形に合わせたもので、"
            "base 側が入れた変更と PR の差分に無い箇所を変えていないかも確かめる。"
            "落ちた変更・両側の変更の食い違い・追随の範囲の外の変更は、通常の指摘として報告する。",
        )
    steps.append(
        "してはいけないこと: 別のエージェントの起動・再委譲、追跡ファイルの変更、commit・push、"
        "GitHub への書き込み（コメントを含む）、他のレビュアーの成果を読むこと、"
        "`./scripts/ci/verify.sh`・`./scripts/ci/verify-devenv.sh` の実行。"
        "冒頭の runner の writes=False と「この worktree だけ」の指示は、"
        "レビュー対象（prepare が作る review worktree の追跡ファイルを含む）・どの checkout の追跡ファイル・"
        "他のレビュアーの成果を変えないという意味で、"
        "冒頭に列挙された例外（helper が管理する実行記録・セッション・保存・ロックなど）はこれに当たらない。\n"
        "保存は通常の helper を bash から呼び、sandbox の拒否は設定変更や別経路で再試行しない。",
    )
    steps.append(
        "最後に complete か fail の JSON を 1 回だけ返す。途中に説明文を出さない。"
        "ランタイムが devin のときだけ、その JSON を 1 つの json コードフェンスで囲む。",
    )
    body = "".join(f"{number}. {step}\n" for number, step in enumerate(steps, start=1))
    return (
        "あなたは PR 修正ループのレビュアーとして、pr-review を非対話で 1 回だけ実行する。"
        "値は末尾の JSON ブロックを使う。\n\n"
        + body
        + "\n```json\n"
        + json.dumps(parameters, ensure_ascii=False, indent=2)
        + "\n```\n"
    )


def _artifact(review_dir: Path, value: object) -> Path | None:
    """レビューディレクトリの中の通常のファイル（symlink でない絶対パス）だけを受け付ける。"""
    if not isinstance(value, str) or not value:
        return None
    path = Path(value)
    if not path.is_absolute() or path.is_symlink():
        return None
    resolved = path.resolve()
    if not resolved.is_relative_to(review_dir.resolve()) or not resolved.is_file():
        return None
    return path


def _tool_blob_sha256(worktree: Path, commit: str, path: str) -> str | None:
    """固定した commit にあるファイルの SHA-256。パスを commit の外へ解釈させない。"""
    relative = PurePosixPath(path)
    if relative.is_absolute() or ".." in relative.parts or not relative.parts:
        return None
    try:
        result = subprocess.run(
            ["git", "-C", str(worktree), "cat-file", "blob", f"{commit}:{relative}"],
            capture_output=True,
            check=False,
        )
    except OSError:
        return None
    if result.returncode:
        return None
    return hashlib.sha256(result.stdout).hexdigest()


def verify_reviewer(
    result: Result,
    *,
    runtimes: Mapping[str, Runtime],
    pr: PrRef,
    head: str,
    review_dir: Path,
    pinned_tool_commit: str | None = None,
) -> ReviewerEntry:
    """runner の外側の結果と pr-review の payload・成果 2 件を照合する。失敗を指摘 0 件にしない。

    runtimes は担当の ID から設定のランタイムへの対応。runtime は実際の担当（actual_agent）の runner 設定。
    agy は受け入れ前に必須の照合（runner の成功・停止・exit0 と identity・帰属の照合）を行い、どの失敗も工程停止へ
    反映する。同じ実行で失敗した agy 試行が残した未照合の成果も、fallback の成否に関わらず工程停止へ反映する。
    pinned_tool_commit がある新 run は、payload の review_tools を停止確認済みの attempt.work_dir とこの commit に
    照合し、worktree の実状態と候補の主スキル path/hash（その commit の blob）も確かめる。旧 helper の成果や
    照合できない成果は工程停止へ反映し、全件収集で計画へ混ざらないようにする。
    """
    runtime = runtimes[result.actual_agent]
    attempt = result.attempts[-1] if result.attempts else None
    entry = ReviewerEntry(
        requested_agent=result.requested_agent,
        actual_agent=result.actual_agent,
        runner_state=result.state,
        verdict="rejected",
        identity=attempt.identity.model_dump(mode="json") if attempt is not None else {},
    )

    def reject(stage: RejectedStage, reason: str) -> ReviewerEntry:
        entry.rejected_stage = stage
        entry.reason = reason
        # agy の必須照合は runner の成功・停止・exit0 を含む。停止確認後の却下は早期 return でも工程停止へ反映する。
        # 停止未確認は review の停止確認で hold になり、計画へ進まない
        if acceptance_checks and runtime == "agy":
            entry.identity_rejected = True
        return entry

    def reject_pinned(stage: RejectedStage, reason: str) -> ReviewerEntry:
        """固定した版を照合できない成果は、他のレビューが成功しても計画へ進めない。"""
        entry.identity_rejected = True
        return reject(stage, reason)

    acceptance_checks = False
    if attempt is None or not all(item.stop_confirmed for item in result.attempts):
        return reject("runner", "runner が試行の停止を確認できていない")
    # runner は成果保存後の非0終了でも payload と成果を保持しうる（response_failed）。agy はこれも必須照合の失敗にする
    acceptance_checks = True
    # fallback の成否に関わらず、同じ実行で失敗した試行が残した未照合の成果は全件収集に入り得るので工程を
    # 止める。runner 結果の success 判定より先に見て、fallback も失敗した結果での取りこぼしを防ぐ。固定した版の
    # run は、payload の有無にかかわらず停止確認済み試行の保存成果を照合し、固定版を確かめられないもの（旧 helper
    # を含む）を止める。成果を残さない失敗からの正常な fallback は妨げない。保存済み成果は変更・削除しない
    if pinned_tool_commit is not None:
        leftover = review_identity.stopped_failed_artifacts(result, review_dir=review_dir)
        if leftover:
            entry.identity_rejected = True
            names = ", ".join(path.name for path in leftover)
            return reject("artifacts", f"固定した run の停止確認済み試行が未照合の成果を残している: {names}")
    else:
        leftover = review_identity.failed_agy_artifacts(result, runtimes=runtimes, review_dir=review_dir)
        if leftover:
            entry.identity_rejected = True
            names = ", ".join(path.name for path in leftover)
            return reject("artifacts", f"失敗した agy 試行が未照合の成果を残している: {names}")
    if result.state != "success" or attempt.state != "success" or attempt.exit_code != 0:
        return reject("runner", f"runner の結果が success ではない（{result.state}、終了コード {attempt.exit_code}）")
    if not isinstance(attempt.payload, dict):
        return reject("payload", "payload が JSON object ではない")
    payload = attempt.payload
    cleanup = payload.get("cleanup")
    entry.cleanup = cleanup if isinstance(cleanup, str) else None
    # 失敗した結果でも、pr-review が残したパス（worktree・draft・session など）は報告する
    retained = payload.get("retained_paths")
    if isinstance(retained, dict):
        retained = list(cast(dict[str, object], retained).values())
    if isinstance(retained, list):
        entry.retained_paths = sorted({str(item) for item in cast(list[object], retained) if isinstance(item, str)})
    if payload.get("status") != "success":
        return reject(
            "payload", f"pr-review の結果が success ではない（{payload.get('status')}: {payload.get('reason')}）"
        )
    if attempt.request_path is None:
        return reject("binding", "試行の request.json が無い")
    try:
        request = Request.model_validate_json(attempt.request_path.read_text(encoding="utf-8"))
    except OSError, ValidationError:
        return reject("binding", "試行の request.json を読めない")
    for key in ("run_id", "request_id", "agent_id", "role"):
        if payload.get(key) != getattr(request, key):
            return reject("binding", f"payload の {key} が依頼と一致しない")
    if payload.get("agent_id") != result.actual_agent:
        return reject("binding", "payload の agent_id が実際の担当と一致しない")
    if payload.get("repository") != pr.repository or payload.get("pr_number") != pr.number:
        return reject("binding", "payload が別の PR を指す")
    if payload.get("pr_head") != head or payload.get("reviewed_head") != head:
        return reject("head", "レビューした HEAD がサイクルの HEAD と一致しない")
    pinned_worktree: Path | None = None
    if pinned_tool_commit is not None:
        tools = payload.get("review_tools")
        if not isinstance(tools, dict):
            return reject_pinned("artifacts", "固定した run の結果に review_tools が無い（旧 helper の成果）")
        tools_map = cast(dict[str, Any], tools)
        commit, worktree = tools_map.get("commit"), tools_map.get("worktree")
        if commit != pinned_tool_commit:
            return reject_pinned("artifacts", "結果の review_tools.commit が run の tool_commit と違う")
        if not isinstance(worktree, str) or not worktree or attempt.work_dir is None:
            return reject_pinned("artifacts", "結果の review_tools.worktree を試行の work_dir と照合できない")
        try:
            pinned_worktree = Path(worktree).resolve(strict=True)
            attempt_worktree = attempt.work_dir.resolve(strict=True)
        except OSError as error:
            return reject_pinned("artifacts", f"固定したレビュー用 checkout を読めない: {error}")
        if pinned_worktree != attempt_worktree:
            return reject_pinned("artifacts", "結果の review_tools.worktree が試行の work_dir と違う")
        try:
            review_entry.verify_review_tools(pinned_worktree, pinned_tool_commit)
        except (OSError, ValueError, RuntimeError) as error:
            return reject_pinned("artifacts", f"固定したレビュー用 checkout の版を照合できない: {str(error)[:200]}")
    review = _artifact(review_dir, payload.get("review_file"))
    candidates = _artifact(review_dir, payload.get("findings_file"))
    if review is None or candidates is None:
        return reject("artifacts", "成果のパスが、レビューディレクトリの中の通常のファイルではない")
    if (
        review.resolve().parent != review_dir.resolve()
        or candidates.resolve().parent != (review_dir / "findings").resolve()
        or candidates.name != f"{review.stem}-{head[:12]}.json"
    ):
        return reject("artifacts", "成果 2 件の置き場所・名前が pr-review の保存の規則と合わない")
    try:
        document = cast(dict[str, Any], findings.validate_document(json.loads(candidates.read_text(encoding="utf-8"))))
        markdown = review.read_text(encoding="utf-8")
        if document["kind"] != "candidates" or document["reviewed_head"] != head or document["pr"] != pr.key():
            return reject("artifacts", "候補一覧が別の対象を指す")
        if not history_matches_head(markdown, head):
            return reject("artifacts", "レビューファイルの最後の Review history の HEAD がサイクルの HEAD と違う")
        findings.check_pair(markdown, document)
        blocks, has_invalid = findings.parse_execution_blocks(markdown)
        if has_invalid or len(blocks) > 1:
            return reject("artifacts", "レビューファイルの実行情報（pr-review:execution）の形式が不正")
        if blocks and (
            blocks[0].get("reviewed_head") != head
            or blocks[0].get("reviewer") != document.get("reviewer")
            or blocks[0].get("timing") != document.get("timing")
        ):
            return reject("artifacts", "レビューファイルの実行情報（pr-review:execution）が候補一覧と一致しない")
    except (OSError, ValueError) as error:
        return reject("artifacts", f"成果 2 件の検査に失敗した: {str(error)[:200]}")
    active = len(cast(list[Any], document["findings"]))
    if payload.get("active_findings") != active:
        return reject("artifacts", "payload の active_findings が候補一覧と一致しない")
    document_reviewer = cast(dict[str, Any], document["reviewer"])
    if document_reviewer.get("review_file") != review.name:
        return reject("binding", "候補一覧の reviewer.review_file が本文のファイル名と一致しない")
    provenance = document_reviewer.get("provenance")
    if not isinstance(provenance, dict):
        return reject("binding", "候補一覧の reviewer.provenance が無い")
    provenance_map = cast(dict[str, Any], provenance)
    if pinned_worktree is not None and pinned_tool_commit is not None:
        skill = document.get("skill")
        expected_path = review_entry.SKILL_PATH
        expected_digest = _tool_blob_sha256(pinned_worktree, pinned_tool_commit, expected_path)
        expected = {"path": expected_path, "sha256": expected_digest}
        if expected_digest is None or skill != expected:
            return reject_pinned("artifacts", "候補一覧の主スキル path/hash が固定した tool_commit と違う")
        provenance_skills = provenance_map.get("skills")
        if not isinstance(provenance_skills, list) or expected not in provenance_skills:
            return reject_pinned("artifacts", "候補一覧の provenance.skills が主スキルの path/hash を含まない")
    for key in ("run_id", "request_id", "agent_id", "role"):
        if provenance_map.get(key) != getattr(request, key):
            return reject("binding", f"候補一覧の reviewer.provenance.{key} が依頼と一致しない")
    if provenance_map.get("agent_id") != result.actual_agent:
        return reject("binding", "候補一覧の reviewer.provenance.agent_id が実際の担当と一致しない")
    try:
        review_identity.validate_result(
            result,
            runtime=runtime,
            repository=pr.repository,
            pr_number=pr.number,
            pr_head=head,
            reviewed_head=head,
            review_dir=review_dir,
        )
    except ValueError as error:
        entry.identity_rejected = True
        return reject("binding", f"agy の必須照合に失敗した: {error}")
    reviewer = payload.get("reviewer")
    timing = payload.get("timing")
    entry.verdict = "accepted"
    entry.reason = None
    entry.reviewer = cast(dict[str, Any], reviewer) if isinstance(reviewer, dict) else None
    entry.timing = cast(dict[str, Any], timing) if isinstance(timing, dict) else None
    entry.review_file = str(review)
    entry.review_sha256 = sha256_file(review)
    entry.findings_file = str(candidates)
    entry.findings_sha256 = sha256_file(candidates)
    entry.active_findings = active
    if entry.cleanup != "success":
        entry.warnings.append(f"pr-review の後片付けが {entry.cleanup}。残ったパスを確かめる")
    return entry


# --- 資源 ---------------------------------------------------------------------------------------------------------


def _output_dir(resource: Resource) -> Path:
    return Path(resource.path) / f"cycle-{resource.cycle}-review"


def _read_batch(path: Path) -> BatchResult | None:
    if not path.is_file() or path.is_symlink():
        return None
    try:
        return BatchResult.model_validate_json(path.read_text(encoding="utf-8"))
    except OSError, ValidationError:
        return None


def _stopped(batch: BatchResult) -> bool:
    return all(attempt.stop_confirmed for result in batch.results for attempt in result.attempts)


def _registered_worktrees(root: Path) -> list[Path]:
    args = ("worktree", "list", "--porcelain", "-z")
    result = retry_git(
        lambda remaining: subprocess.run(
            ["git", "-C", str(root), *args],
            capture_output=True,
            text=True,
            check=False,
            timeout=remaining,
        ),
        retry_any,
    )
    listing = _check_git_result(args, result)
    return [Path(field.removeprefix("worktree ")) for field in listing.split("\x00") if field.startswith("worktree ")]


def _remove_worktree(root: Path, worktree: Path, *, force: bool) -> None:
    args = ("worktree", "remove", *(["--force"] if force else []), str(worktree))
    result = retry_git(
        lambda _remaining: subprocess.run(
            ["git", "-C", str(root), *args],
            capture_output=True,
            text=True,
            check=False,
        ),
        remove_guard(root, worktree),
    )
    _check_git_result(args, result)


def cleanup_output(
    tool_root: Path,
    resource: Resource,
    batch: BatchResult | None,
    *,
    force: bool = False,
    reason: str | None = None,
    keep: str | None = None,
) -> list[str]:
    """記録した出力ディレクトリの資源だけを回収する。残したパスを返し、resource.state を更新する。

    停止を確認できない（force でない）ときは何も消さない。worktree は対象の checkout から外す
    （force のときだけ --force）。秘密が残りうる sensitive_paths は消さずに残して報告する。
    keep があれば worktree の登録だけを安全条件に従って外し、ログを含む出力を保持する。
    """
    parent = Path(resource.path)
    if not parent.name.startswith((TMP_PREFIX, *LEGACY_TMP_PREFIXES)) or parent.is_symlink():
        resource.state = "retained"
        resource.reason = "記録した出力ディレクトリの名前・種類が想定と違うので消さない"
        return [str(parent)]
    try:
        parent.lstat()
    except FileNotFoundError:
        try:
            registrations = [
                str(path)
                for path in _registered_worktrees(tool_root)
                if path.absolute().is_relative_to(parent.absolute())
            ]
        except LoopError:
            resource.state = "retained"
            resource.reason = "Git登録を照合できないので回収完了としない"
            return [str(parent)]
        if registrations:
            resource.state = "retained"
            resource.reason = "親ディレクトリは不在だがGit登録が残る。移動・所有・停止の確認が必要"
            return registrations
        resource.state = "removed"
        resource.reason = reason
        return []
    except OSError:
        resource.state = "retained"
        resource.reason = "親ディレクトリを調べられないので回収完了としない"
        return [str(parent)]
    if not force and (batch is None or not _stopped(batch)):
        return [str(parent)]
    retained: list[str] = []
    owned = parent.resolve()
    for worktree in _registered_worktrees(tool_root):
        if not worktree.resolve().is_relative_to(owned):
            continue
        try:
            _remove_worktree(tool_root, worktree, force=force)
        except LoopError:
            retained.append(str(worktree))
    if batch is not None:
        retained += [
            str(path) for item in batch.results for attempt in item.attempts for path in attempt.sensitive_paths
        ]
    else:
        # runner の結果が無いと、秘密が残りうるファイル（receipt など）を判別できないので、ディレクトリごと残す
        retained.append(str(parent))
        reason = reason or "runner の結果が無く、秘密が残りうるファイルを判別できない"
    if keep is not None and str(parent) not in retained:
        retained.append(str(parent))
        reason = reason or keep
    if retained:
        resource.state = "retained"
        resource.reason = reason or "外せない worktree か、秘密が残りうるファイルがある"
        return retained
    shutil.rmtree(parent)
    resource.state = "removed"
    resource.reason = reason
    return []


def audit_resources(run: RunRecord) -> list[str]:
    """停止を確認できない資源の完全パス。停止を確認できた資源は、ここで回収し直す。"""
    unconfirmed: list[str] = []
    for resource in run.resources:
        if resource.state == "removed":
            continue
        if not Path(resource.path).exists():
            if cleanup_output(Path(run.tool_root), resource, None):
                unconfirmed.append(resource.path)
            continue
        if resource.state != "created":
            continue
        batch = _read_batch(_output_dir(resource) / "result.json")
        if batch is None or not _stopped(batch):
            unconfirmed.append(resource.path)
            continue
        cleanup_output(Path(run.tool_root), resource, batch)
    return unconfirmed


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
    fresh_review: bool = False,
    issue_number: int | None = None,
    base_merge: str | None = None,
    github: GitHub | None = None,
    parent_root: Path | None = None,
    tool_root: Path = ROOT,
    pin_review_tools: bool = True,
) -> dict[str, Any]:
    if controller_runtime not in RUNTIMES or not controller_model.strip():
        raise LoopError(
            2, "arguments", f"--controller-runtime は {', '.join(RUNTIMES)}、--controller-model は空にしない"
        )
    if issue_number is not None and issue_number < 1:
        raise LoopError(2, "arguments", "--issue-number は正整数にする")
    if base_merge is not None and SHA_PATTERN.fullmatch(base_merge) is None:
        raise LoopError(2, "arguments", "--base-merge は完全な SHA（40 桁か 64 桁の小文字の 16 進）にする")
    options, assignments = check_options(
        max_cycles=max_cycles,
        hold_action=hold_action,
        assign=assign,
        template=template,
        fresh_review=fresh_review,
    )
    github = github or GitHub()
    root, repository, number = resolve_pr(argument, parent_root)
    pull = github.pull(repository, number)
    if not pull.open:
        raise LoopError(
            4, "pr_not_open", f"{repository}#{number} は open ではない（state={pull.state}、merged={pull.merged}）"
        )
    merge: BaseMerge | None = None
    if base_merge is not None:
        # 親の checkout は対象リポジトリの commit を持たないので、検査は GitHub API で行う
        parents = github.commit_parents(pull.repository, base_merge)
        if len(parents) != 2:
            raise LoopError(2, "arguments", f"--base-merge {base_merge[:12]} は 2 つの親を持つ merge commit ではない")
        status = github.compare_status(pull.repository, base_merge, pull.head_sha)
        if status not in ("identical", "ahead"):
            raise LoopError(
                2,
                "arguments",
                f"--base-merge {base_merge[:12]} は PR の HEAD の祖先ではない（compare status={status}）",
            )
        merge = BaseMerge(commit=base_merge, parents=parents)
    review_dir = review_dir_for(root, pull)
    tool_commit = git_output(tool_root, "rev-parse", "HEAD")
    warnings: list[str] = []
    if git_output(tool_root, "status", "--porcelain", "--untracked-files=no"):
        if pin_review_tools:
            warnings.append(
                f"{tool_root} に未 commit の変更がある。レビュアーは commit {tool_commit[:12]} の worktree で動き、"
                "スキル・参照文書・helper もその commit のものを使う。未 commit の変更はレビュー用の版に含まれない"
            )
        else:
            warnings.append(
                f"{tool_root} に未 commit の変更がある。レビュアーは commit {tool_commit[:12]} の worktree で動くが、"
                f"スキルと helper は {tool_root} の作業ツリーのもの（未 commit の変更を含む）を読む"
            )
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
            pinned_review_tools=True if pin_review_tools else None,
            controller=Controller(model=controller_model, runtime=controller_runtime),
            options=options,
            assignments=assignments,
            started_at=now(),
            state="running",
            base_merge=merge,
        )
        save_run(run_dir, run)
        # run を始めた後だけ変える（失敗する start や、別の run が使っている PR では変えない）
        pane = rename_pane(pr.number, repository=pr.repository, issue_number=issue_number)
        run.herdr_pane = pane
        save_run(run_dir, run)
    except BaseException:
        release_lock(review_dir, run_id)
        raise
    if pane.state == "failed":
        warnings.append(
            f"現在の Herdr ペイン（{pane.pane_id}）の名前を {pane.label} に変えられなかった: {pane.reason}。"
            "run は続ける"
        )
    return {
        "status": "ok",
        "run_id": run_id,
        "run_dir": str(run_dir),
        "review_dir": str(review_dir),
        "pr": pr.model_dump(mode="json"),
        "head": pull.head_sha,
        "assignments": assignments,
        "herdr_pane": pane.model_dump(mode="json"),
        "warnings": warnings,
        "next": command("cycle-begin", "--run", str(run_dir)),
    }


def _validate_saved_sources(run_dir: Path, run: RunRecord, *, stage: str, pinned: bool = True) -> None:
    """保存済み成果の共通照合を実行し、違反時は finish --abort を案内して停止する。

    agy の実行記録の照合に加え、固定した run が残した未受け付けの成果も、計画の全件収集へ渡す前に止める。
    pinned=False は、cycle-begin でレビュアーを起動する前に agy の照合だけを行う場合（固定した run の
    受け付けの照合は、計画へ進む直前と、再利用で計画へ進む cycle-begin で行う）。
    """
    try:
        review_identity.validate_saved_sources(
            Path(run.review_dir), repository=run.pr.repository, pr_number=run.pr.number, config=load_review_config(run)
        )
    except ValueError as error:
        raise LoopError(
            4,
            stage,
            f"保存済み agy 成果の共通照合に失敗した（{error}）",
            next_command=command("finish", "--run", str(run_dir), "--abort=external: 保存済み成果を照合できない"),
        ) from error
    if not pinned:
        return
    rejected = source_identity.rejected_pinned_artifact(Path(run.review_dir))
    if rejected is not None:
        raise LoopError(
            4,
            stage,
            f"固定した run の保存済み成果 {rejected} は、その run のサイクル記録で受け付けられていない。"
            "未照合の成果を計画へ渡さない。手で変更・削除しない。"
            "同じ担当を残して新しい HEAD または --fresh-review で置き換えるか、"
            "担当を外す場合はこの run を止めた後、次の run でレビューを起動する前に "
            f"archive-rejected --run <次のrun_dir> --findings {rejected} で本文を履歴へ保全する",
            next_command=command("finish", "--run", str(run_dir), "--abort=external: 保存済み成果を照合できない"),
        )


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
    if pull.mergeable is False and pull.mergeable_state == "dirty":
        # 競合中のレビューはマージが必ず止まるため無駄になる。サイクルを作らず、取り込みの手順へ渡す
        raise LoopError(
            4,
            "base_conflict",
            f"PR が base（{pull.base_ref}）と競合している（mergeable_state=dirty）。"
            "サイクルを始めず、base-conflict の手順で base を取り込んで解消する",
            next_command=command(
                "finish",
                "--run",
                str(run_dir),
                f"--abort=external: PR が base（{pull.base_ref}）と競合している（mergeable_state=dirty）",
            ),
        )
    notes: list[str] = []
    if existing and existing[-1].planning is not None and existing[-1].planning.commit not in (None, pull.head_sha):
        notes.append(f"PR の HEAD が前のサイクルで push した commit {existing[-1].planning.commit} から動いている")
    reused: list[ReusedReview]
    # fresh_review（再利用しない）でも、未照合の保存済み agy 成果が全件収集へ混ざらないよう同じ検査を通す。
    # 固定した run の未受け付けの成果は、再利用で計画へ進む場合と、計画へ進む直前（review・repair）で止める。
    # cycle-begin でレビュアーを起動する場合は、新しい HEAD で成果を置き換えられるよう、起動の前に止めない
    _validate_saved_sources(run_dir, run, stage="reuse", pinned=False)
    config = load_review_config(run)
    # base_merge のある run の 1 サイクル目は、同じ HEAD の成果があっても必ずレビュアーを起動して解消を確かめる
    reuse = not run.options.fresh_review and not (run.base_merge is not None and number == 1)
    try:
        reused = find_reusable(Path(run.review_dir), run.pr, pull.head_sha, config=config, reuse=reuse)
    except LoopError as error:
        error.next_command = command("finish", "--run", str(run_dir), "--abort=external: 保存済み成果を照合できない")
        raise
    if reused:
        # 再利用はレビュアーを起動せずに計画へ進む。計画担当が読む本文と対応する世代の成果を、すべて照合する
        _validate_saved_sources(run_dir, run, stage="reuse")
    prior = _read_records(github, run)[1]
    cycle = CycleRecord(
        run_id=run.run_id,
        cycle=number,
        head=pull.head_sha,
        started_at=now(),
        state="planning" if reused else "reviewing",
        prior_round=max((cast(int, entry["round"]) for entry in prior["rounds"]), default=0),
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


def _read_records(github: GitHub, run: RunRecord) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """PR の全コメントと、判断の記録の現在の状態。壊れた記録は終了コード 4。"""
    try:
        comments = cast(
            list[dict[str, Any]], records.comments_from_api(github.comments(run.pr.repository, run.pr.number))
        )
        state = cast(dict[str, Any], records.read_state(comments, expected_pr=run.pr.key()))
    except records.RecordError as error:
        raise LoopError(4, "record_inconsistent", "; ".join(error.problems)[:600]) from error
    return comments, state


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
    roles = read_json(path / "roles.json")
    try:
        # roles.json は JSON なので、strict な runner のモデルも JSON として検証する（パスは文字列で入っている）
        batch = BatchResult.model_validate_json(json.dumps(cast(dict[str, Any], roles)["batch"]))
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
    comments, state = _read_records(github, run)
    # このサイクルの記録は、cycle-begin の後に投稿された（round が増えた）ものだけ。
    # 前の run の同じ HEAD の記録を拾わない
    matching = [
        entry
        for entry in cast(list[dict[str, Any]], state["rounds"])
        if entry["reviewed_head"] == cycle.head and entry["round"] > cycle.prior_round
    ]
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
        if record["reviewed_head"] != cycle.head or record["pr"] != pr_key or record["round"] <= cycle.prior_round:
            raise LoopError(
                4, "record_inconsistent", "--record-file の記録は、このサイクルの PR・HEAD・round のものではない"
            )
        prior = state
        try:
            records.check_input_basis(record, prior)
        except records.RecordError as error:
            raise LoopError(4, "record_inconsistent", "; ".join(error.problems)[:600]) from error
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
    collect_records("cycle_end", run_dir, run, cycle, record_file=record_file, finalize_result=finalize_result)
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


def _reviewer_summary(entry: ReviewerEntry) -> dict[str, Any]:
    return {
        "agent": entry.actual_agent,
        "requested": entry.requested_agent,
        "verdict": entry.verdict,
        "reason": entry.reason,
        "rejected_stage": entry.rejected_stage,
        "model": entry.identity.get("model"),
        "active_findings": entry.active_findings,
        "review_file": entry.review_file,
        "warnings": entry.warnings,
        "diagnostic_file": entry.diagnostic_file,
        "diagnostic_error": entry.diagnostic_error,
    }


def _failed_review_reason(entries: Sequence[ReviewerEntry]) -> str:
    reasons = "; ".join(f"{entry.actual_agent}: {entry.reason}" for entry in entries) or "担当が無い"
    # 書きかけの値（<...>）と取り違えないよう、理由の中の山括弧を全角にする
    reasons = reasons.replace("<", "＜").replace(">", "＞")[:400]
    return f"external: 全レビュアーの結果を受け付けられなかった（{reasons}）"


def _all_failed(run_dir: Path, entries: Sequence[ReviewerEntry]) -> LoopError:
    reason = _failed_review_reason(entries)
    return LoopError(
        6,
        "review",
        reason.removeprefix("external: ") + "。指摘 0 件としては扱わない。"
        "停止の理由が外部ではなく環境・権限なら、--abort の分類を書き換える",
        next_command=command("finish", "--run", str(run_dir), f"--abort={reason}"),
        details={"rejected": [_reviewer_summary(entry) for entry in entries if entry.verdict == "rejected"]},
    )


def _apply_env_overrides(config: Config, run: RunRecord) -> None:
    """設定ファイルを書き換えず、run に記録した転送の上書きを担当の env に足す。"""
    for agent, names in run.env_overrides.items():
        agent_config = config.agents.get(agent)
        if agent_config is None:
            continue
        for name in names:
            if name not in agent_config.env:
                agent_config.env.append(name)


def _repair_key(repair: str, setup_script: str | None, missing_env: str | None) -> tuple[str, str | None, str | None]:
    return repair, setup_script, missing_env


def _find_repair(run: RunRecord, key: tuple[str, str | None, str | None]) -> RepairRecord | None:
    """この run で同じ鍵の修復を実行した記録（成否によらず）。"""
    return next(
        (
            record
            for record in run.repairs
            if _repair_key(record.repair, record.setup_script, record.missing_env) == key
        ),
        None,
    )


def _has_started_repair(run: RunRecord) -> bool:
    """結果を保存する前に止まった修復があるか。"""
    return any(record.state == "started" for record in run.repairs)


def _saved_diagnostic(entry: ReviewerEntry) -> Any | None:
    if entry.diagnostic_file is None:
        return None
    try:
        return read_model(Path(entry.diagnostic_file), diagnostics.ReviewerDiagnostic)
    except LoopError:
        return None


def _repair_targets(run: RunRecord, cycle: CycleRecord) -> list[RepairTarget]:
    """1 回目の batch の後、修復を提案できる担当。全員が runner で失敗したサイクルでは提案しない。"""
    rerun = cycle.review.rerun
    if not any(entry.verdict == "accepted" for entry in cycle.review.reviewers) and (
        rerun is None or not rerun.agents
    ):
        return []
    executed = {_repair_key(record.repair, record.setup_script, record.missing_env) for record in run.repairs}
    repaired = set(run.repaired_agents)
    targets: list[RepairTarget] = []
    for entry in cycle.review.reviewers:
        if entry.verdict != "rejected" or entry.rejected_stage != "runner" or entry.identity_rejected:
            continue
        if entry.actual_agent in repaired:
            continue
        diagnostic = _saved_diagnostic(entry)
        if diagnostic is None or not diagnostic.attempts:
            continue
        preflight = diagnostic.attempts[-1].launcher_preflight
        if preflight is None or preflight.repair is None:
            continue
        key = _repair_key(preflight.repair, preflight.setup_script, preflight.missing_env)
        if key in executed:
            continue
        targets.append(
            RepairTarget(
                agent=entry.actual_agent,
                request_id=diagnostic.request_id,
                diagnostic_file=entry.diagnostic_file,
                preflight=preflight,
                state="pending",
                next_action=None,
                probes=[],
            )
        )
    return targets


def _repair_argv(run: RunRecord, repair: str, setup_script: str | None, *, launcher: str | None) -> list[str] | None:
    """修復の許可リストから argv を作る。実行の直前にも条件を確かめ、使えなければ None。"""
    if repair == "setup_pi_superagents":
        return ["zsh", "scripts/setup_pi_superagents.zsh"]
    if repair == "install_opendesign_go_reasoning":
        home = os.environ.get("HOME", "")
        if not home:
            return None
        target = Path(home) / ".local/bin/pi-opendesign-go-reasoning.ts"
        return ["install", "-m", "0644", ".devcontainer/pi-opendesign-go-reasoning.ts", str(target)]
    if repair == "setup_provider":
        if (
            launcher is None
            or setup_script is None
            or not diagnostics.is_provider_setup_script(setup_script, launcher=launcher)
        ):
            return None
        path = Path(run.tool_root) / "scripts" / setup_script
        if not path.is_file() or path.is_symlink():
            return None
        return ["zsh", f"scripts/{setup_script}"]
    if repair == "refresh_pi_models":
        return ["pi", "update", "--models"]
    return None


def _agent_pi_environment(
    config: Config, run: RunRecord, agent: str, *, extra_names: Sequence[str] = ()
) -> dict[str, str] | None:
    """``refresh_pi_models``（``pi update --models``）と ``setup_provider`` の修復の環境。

    どちらも失敗した担当が読む ``models.json``・カタログを書くため、probe と同じ担当の環境で実行する。
    書き換え先が利用者の許可した ``<HOME>/.pi/agent`` の中にあるときだけ環境を返す。担当の環境に
    ``HOME`` が無い、または agent dir（``PI_CODING_AGENT_DIR`` があれば、Pi と同じく ``~``・``~/``
    を ``HOME`` へ展開したもの、無ければ ``HOME/.pi/agent``）が ``HOME/.pi/agent`` でないときは ``None``。
    ``PI_CODING_AGENT_DIR`` が設定されていれば、検査した agent dir の絶対パスに置き換えて返す。setup や
    ``pi update --models`` がコマンドの cwd に依らず検査した場所を書くため（未設定なら足さない）。
    ``extra_names`` は担当の ``env`` に無くても ``child_environment`` と同じ読み元から補い、返す環境に
    足す（``agent_environment`` は担当の ``env`` の名前だけを転送するため）。
    """
    agent_config = config.agents.get(agent)
    if agent_config is None:
        return None
    names = [*run.env_overrides.get(agent, ()), *extra_names]
    ambient = child_environment(config, [agent], {**run.env_overrides, agent: names})
    environment = agent_environment(ambient, agent_config)
    for name in extra_names:
        if ambient.get(name):
            environment[name] = ambient[name]
    home = environment.get("HOME", "")
    if not home:
        return None
    configured = environment.get("PI_CODING_AGENT_DIR")
    if not configured:
        agent_dir = Path(home) / ".pi/agent"
    elif configured == "~":
        agent_dir = Path(home)
    elif configured.startswith("~/"):
        agent_dir = Path(home) / configured[2:]
    else:
        agent_dir = Path(configured)
    if agent_dir.resolve() != (Path(home) / ".pi/agent").resolve():
        return None
    if configured:
        environment["PI_CODING_AGENT_DIR"] = str(agent_dir.resolve())
    return environment


def _repair_summary(part: RepairPart) -> dict[str, Any]:
    return {
        "state": part.state,
        "targets": [
            {
                "agent": target.agent,
                "cause": diagnostics.preflight_cause(target.preflight),
                "repair": target.preflight.repair,
                "setup_script": target.preflight.setup_script,
                "missing_env": target.preflight.missing_env,
                "state": target.state,
                "next_action": target.next_action,
                "probes": [probe.model_dump(mode="json") for probe in target.probes],
            }
            for target in part.targets
        ],
    }


def _add_env_override(run: RunRecord, agent: str, name: str) -> None:
    names = run.env_overrides.setdefault(agent, [])
    if name not in names:
        names.append(name)


def _complete_repair(
    run_dir: Path,
    run: RunRecord,
    record: RepairRecord,
    *,
    state: Literal["succeeded", "failed", "timed_out", "unavailable"],
    exit_code: int | None,
    next_action: str | None,
    started: float,
    rewrote_all_tiers: bool = False,
) -> None:
    record.state = state
    record.exit_code = exit_code
    record.ended_at = now()
    record.seconds = max(0.0, time.monotonic() - started)
    record.rewrote_all_tiers = rewrote_all_tiers
    record.next_action = cast(Any, next_action)
    save_run(run_dir, run)


def _fail_target(target: RepairTarget, next_action: str | None, probes: Sequence[RepairProbe]) -> None:
    target.state = "failed"
    target.next_action = cast(Any, next_action)
    target.probes = list(probes)


def _repair_target(run_dir: Path, run: RunRecord, cycle: CycleRecord, target: RepairTarget, config: Config) -> None:
    """1 人の担当の修復を最大 3 種類まで行い、コマンドが成功したときだけ probe する。"""
    current = _repair_key(
        cast(str, target.preflight.repair), target.preflight.setup_script, target.preflight.missing_env
    )
    probes: list[RepairProbe] = []
    last_next: str | None = None
    for attempt in range(3):
        repair_name, setup_script, missing_env = current
        record = _find_repair(run, current)
        if record is None:
            started = time.monotonic()
            record = RepairRecord(
                cycle=cycle.cycle,
                repair=cast(Any, repair_name),
                setup_script=setup_script,
                missing_env=missing_env,
                agent=target.agent,
                state="started",
                exit_code=None,
                started_at=now(),
                ended_at=None,
                seconds=None,
                tool_commit=run.tool_commit,
                rewrote_all_tiers=False,
                next_action=None,
            )
            run.repairs.append(record)
            save_run(run_dir, run)
            if repair_name == "forward_env":
                agent_config = config.agents.get(target.agent)
                names = list(run.env_overrides.get(target.agent, []))
                if missing_env is not None and missing_env not in names:
                    names.append(missing_env)
                environment = child_environment(config, [target.agent], {**run.env_overrides, target.agent: names})
                if (
                    agent_config is None
                    or missing_env is None
                    or missing_env in agent_config.env
                    or not environment.get(missing_env)
                ):
                    unavailable = agent_config is None or missing_env is None or missing_env in agent_config.env
                    _complete_repair(
                        run_dir,
                        run,
                        record,
                        state="unavailable" if unavailable else "failed",
                        exit_code=None,
                        next_action="provide_credential",
                        started=started,
                    )
                    _fail_target(target, record.next_action, probes)
                    return
                _add_env_override(run, target.agent, missing_env)
                _complete_repair(
                    run_dir, run, record, state="succeeded", exit_code=None, next_action=None, started=started
                )
                target.state = "succeeded"
                target.next_action = None
                target.probes = probes
                return
            agent_config = config.agents.get(target.agent)
            launcher = Path(agent_config.command[0]).name if agent_config is not None else None
            argv = _repair_argv(run, repair_name, setup_script, launcher=launcher)
            credentials = (
                diagnostics.PROVIDER_SETUP_EXCEPTIONS.get((launcher, setup_script))
                if repair_name == "setup_provider" and launcher is not None and setup_script is not None
                else None
            )
            environment: Mapping[str, str] | None = os.environ
            if repair_name in ("refresh_pi_models", "setup_provider"):
                # 失敗した担当が読む models.json・カタログを書くため、probe と同じ担当の環境で実行する
                environment = _agent_pi_environment(config, run, target.agent, extra_names=credentials or ())
            if argv is None or environment is None:
                _complete_repair(
                    run_dir,
                    run,
                    record,
                    state="unavailable",
                    exit_code=None,
                    next_action=target.preflight.next_action,
                    started=started,
                )
                _fail_target(target, record.next_action, probes)
                return
            if any(not environment.get(name) for name in credentials or ()):
                _complete_repair(
                    run_dir,
                    run,
                    record,
                    state="failed",
                    exit_code=None,
                    next_action="provide_credential",
                    started=started,
                )
                _fail_target(target, record.next_action, probes)
                return
            exit_code, stderr = run_repair_command(
                argv, cwd=Path(run.tool_root), env=environment, timeout=_REPAIR_TIMEOUT_SECONDS
            )
            if exit_code is None:
                _complete_repair(
                    run_dir,
                    run,
                    record,
                    state="timed_out",
                    exit_code=None,
                    next_action="inspect_launcher",
                    started=started,
                )
            elif exit_code != 0:
                next_action = "install_bwrap" if _BWRAP_MISSING in stderr else "inspect_launcher"
                _complete_repair(
                    run_dir,
                    run,
                    record,
                    state="failed",
                    exit_code=exit_code,
                    next_action=next_action,
                    started=started,
                )
            else:
                _complete_repair(
                    run_dir,
                    run,
                    record,
                    state="succeeded",
                    exit_code=0,
                    next_action=None,
                    started=started,
                    rewrote_all_tiers=repair_name == "setup_pi_superagents",
                )
            if record.state != "succeeded":
                _fail_target(target, record.next_action, probes)
                return
            last_next = None
        else:
            if record.state != "succeeded":
                _fail_target(target, record.next_action or target.preflight.next_action, probes)
                return
            if repair_name == "forward_env":
                # forward_env の成功の保存の後、対象の状態の保存の前で止まった run を再開すると、
                # 直前の _apply_env_overrides が担当の env に名前を足しているので、担当の設定は判定に使えない。
                # 転送した名前は env_overrides に残っているので、そこで決め直す（書き込みと保存は要らない）
                if missing_env is not None and missing_env in run.env_overrides.get(target.agent, []):
                    target.state = "succeeded"
                    target.next_action = None
                    target.probes = probes
                    return
                agent_config = config.agents.get(target.agent)
                if agent_config is None or missing_env is None or missing_env in agent_config.env:
                    _fail_target(target, "provide_credential", probes)
                    return
                _add_env_override(run, target.agent, missing_env)
                save_run(run_dir, run)
                target.state = "succeeded"
                target.next_action = None
                target.probes = probes
                return
        agent_config = config.agents.get(target.agent)
        if agent_config is None:
            _fail_target(target, "inspect_launcher", probes)
            return
        environment = agent_environment(child_environment(config, [target.agent], run.env_overrides), agent_config)
        exit_code, stdout, stderr = probe_launcher(
            [*agent_config.command, "--version"], env=environment, timeout=_PROBE_TIMEOUT_SECONDS
        )
        if exit_code is None:
            probes.append(RepairProbe(exit_code=None, cause=None))
            _fail_target(target, "inspect_launcher", probes)
            return
        if exit_code == 0:
            probes.append(RepairProbe(exit_code=0, cause=None))
            target.state = "succeeded"
            target.next_action = None
            target.probes = probes
            return
        preflight = diagnostics.launcher_preflight(
            stdout,
            stderr,
            launcher=Path(agent_config.command[0]).name,
            tool_root=Path(run.tool_root),
            agent_env=agent_config.env,
        )
        cause = diagnostics.preflight_cause(preflight) if preflight is not None else None
        probes.append(RepairProbe(exit_code=exit_code, cause=cause))
        last_next = preflight.next_action if preflight is not None else "inspect_launcher"
        if preflight is not None and preflight.repair in ("refresh_pi_models", "setup_provider"):
            repaired = _find_repair(run, _repair_key(preflight.repair, preflight.setup_script, preflight.missing_env))
            if repaired is not None and repaired.state == "succeeded":
                # 修復が成功してもモデルが無い。同じ修復を再び勧めず、案内の後段へ回す
                last_next = "inspect_launcher"
        if preflight is not None and preflight.repair is not None and attempt < 2:
            candidate = _repair_key(preflight.repair, preflight.setup_script, preflight.missing_env)
            if candidate != current and _find_repair(run, candidate) is None:
                current = candidate
                continue
        _fail_target(target, last_next, probes)
        return
    _fail_target(target, last_next or target.preflight.next_action, probes)


def keep_rejected_request(result: Result, entry: ReviewerEntry, directory: Path) -> None:
    """却下した試行に実際に渡した指示（runner が書いた request.json）を ``<request_id>.json`` に写す。

    runner の request.json は環境の値を含まない（tools/agent_runner/interfaces.rst）。通常のファイル（symlink でない）
    だけを写し、秘密が残りうる stdout・stderr は写さない。
    """
    attempt = result.attempts[-1] if result.attempts else None
    # 停止を確かめられない試行のファイルは、生きた書き手が差し替えうるので読まない（runner と同じ方針）
    if entry.verdict != "rejected" or attempt is None or attempt.request_path is None or not attempt.stop_confirmed:
        return
    source = attempt.request_path
    if source.is_symlink() or not source.is_file() or Path(result.request_id).name != result.request_id:
        return
    directory.mkdir(parents=True, exist_ok=True)
    destination = directory / f"{result.request_id}.json"
    shutil.copyfile(source, destination)
    entry.request_file = str(destination)
    entry.request_sha256 = sha256_file(destination)


def _error_name(error: Exception) -> str:
    """errno の名前か例外の型の名前。パスや例外の文を記録に入れない。"""
    number = getattr(error, "errno", None)
    return errno.errorcode.get(number, type(error).__name__) if isinstance(number, int) else type(error).__name__


def keep_diagnostic(
    result: Result,
    entry: ReviewerEntry,
    directory: Path,
    output_dir: Path,
    runtimes: Mapping[str, str],
    *,
    launchers: Mapping[str, str] = {},
    agent_envs: Mapping[str, Collection[str]] = {},
    tool_root: Path | None = None,
) -> bool:
    """失敗した担当のいるレビュアーの診断を、回収の前に ``<request_id>.json`` に保存する（#789）。

    対象は却下したレビュアーと、success 以外の試行（fallback で失敗した担当）があるレビュアーで、ほかは何も書かずに
    True を返す。生の stdout・stderr・session は写さない。保存できなければ理由を ``entry.diagnostic_error`` に書いて
    False を返す（呼び出し側はログを含む出力を消さずに残す）。``runtimes`` は担当の ID から設定のランタイムへの対応。
    ``launchers`` は担当の ID から ``command[0]`` の basename、``agent_envs`` は担当の ID から env の名前の集合。
    """
    if entry.verdict != "rejected" and all(attempt.state == "success" for attempt in result.attempts):
        return True
    try:
        if Path(result.request_id).name != result.request_id:
            raise ValueError("request_id is not a file name")
        diagnostic = diagnostics.ReviewerDiagnostic(
            request_id=result.request_id,
            role=result.role,
            requested_agent=result.requested_agent,
            actual_agent=result.actual_agent,
            verdict=entry.verdict,
            stage=entry.rejected_stage,
            state=result.state,
            attempts=[
                diagnostics.diagnose_attempt(
                    attempt,
                    output_dir,
                    runtime=runtimes.get(attempt.agent_id),
                    launcher=launchers.get(attempt.agent_id),
                    tool_root=tool_root,
                    agent_env=agent_envs.get(attempt.agent_id, ()),
                )
                for attempt in result.attempts
            ],
        )
        directory.mkdir(parents=True, exist_ok=True)
        destination = directory / f"{result.request_id}.json"
        write_json(destination, diagnostic)
        digest = sha256_file(destination)
    except (OSError, ValueError) as error:
        entry.diagnostic_file = entry.diagnostic_sha256 = None
        entry.diagnostic_error = f"診断を保存できない（{_error_name(error)}）"
        return False
    entry.diagnostic_file, entry.diagnostic_sha256, entry.diagnostic_error = str(destination), digest, None
    return True


def _require_open_pull_at(run_dir: Path, run: RunRecord, cycle: CycleRecord, github: GitHub | None) -> None:
    """レビューを始める・計画へ進める前に、対象の PR が open でサイクルと同じ HEAD であることを確かめる。

    計画の工程（修正の push と最終化）は取り消せないので、古い HEAD のサイクルを計画へ進めない。
    """
    github = github or GitHub()
    pull = github.pull(run.pr.repository, run.pr.number)
    if not pull.open:
        raise LoopError(
            4,
            "pr_not_open",
            f"PR は open ではない（state={pull.state}、merged={pull.merged}）",
            next_command=command("finish", "--run", str(run_dir), "--abort=external: PR が open ではない"),
        )
    if pull.head_sha != cycle.head:
        raise LoopError(
            4,
            "head_moved",
            f"cycle-begin の後に PR の HEAD が {cycle.head[:12]} から {pull.head_sha[:12]} に動いた。"
            "この run を止め、新しい run で始め直す",
            next_command=command(
                "finish", "--run", str(run_dir), "--abort=external: レビュー前に PR の HEAD が動いた"
            ),
        )


def _review_batch(
    run_dir: Path,
    run: RunRecord,
    cycle: CycleRecord,
    part: ReviewPart | RerunPart,
    *,
    github: GitHub | None,
    adapter_loader: Callable[[str], Adapter],
    tmp_root: Path | None,
) -> tuple[BatchResult, list[ReviewerEntry], list[str]]:
    """runner の 1 回の実行（起動 → 後処理 → 検査 → 回収）。part は 1 回目か再実行の記録。

    途中で止まっても part の記録から同じ段を再開し、レビュアーを起動し直さない。戻り値は runner の結果、
    検査した記録、回収できずに残ったパス。
    """
    rerun = part if isinstance(part, RerunPart) else None
    prefix = "rerun-" if rerun is not None else ""
    review_dir = Path(run.review_dir)
    work = cycle_dir(run_dir, cycle.cycle)
    if part.output_dir is not None:
        output_dir = Path(part.output_dir)
        batch = _read_batch(output_dir / "result.json")
        if batch is None:
            raise LoopError(
                3,
                "interrupted_review",
                f"前回のレビューの出力 {output_dir} に結果が無い（中断の跡）。レビュアーを起動し直さない。"
                "runner とレビュアーのプロセスが残っていないことを確かめてから recover で回収する",
                next_command=command("recover", "--run", str(run_dir)),
                requires_input=CONFIRM_STOPPED,
            )
    else:
        github = github or GitHub()
        _require_open_pull_at(run_dir, run, cycle, github)
        config = load_review_config(run)
        _apply_env_overrides(config, run)
        if rerun is not None:
            # 受け付けなかった実担当だけを、同じ role の期限で起動し直す。fallback や別モデルへは切り替えない
            config.workflows["review"].assignments["inspect"] = Assignment(agents=list(rerun.agents), fallback=[])
        inspect = config.workflows["review"].assignments["inspect"]
        runtimes = {name: config.agents[name].runtime for name in [*inspect.agents, *inspect.fallback]}
        work.mkdir(exist_ok=True)
        if rerun is None:
            comments_file = work / "comments.json"
            write_json(comments_file, cast(Sequence[Any], github.comments(run.pr.repository, run.pr.number)))
        else:
            # 同じサイクルの計画の前なので、判断の記録は 1 回目と同じ。同じ入力を渡す
            comments_file = Path(cast(str, cycle.review.comments_file))
        parent = Path(tempfile.mkdtemp(prefix=TMP_PREFIX, dir=tmp_root))
        resource = Resource(path=str(parent), cycle=cycle.cycle, state="created")
        output_dir = _output_dir(resource)
        run.resources.append(resource)
        save_run(run_dir, run)
        part.output_dir = str(output_dir)
        cycle.review.comments_file = str(comments_file)
        part.started_at = now()
        # 実際に使う batch の run ID をこの時点で決めて保存する。成果が最初に保存されるより前なので、
        # 後処理や照合の前に止まっても、保存された成果の provenance を固定した run のものと区別できる。
        # 固定した run だけが予約を持ち、旧 run は従来どおり runner の既定の run ID を使う（記録の形も変えない）
        reserved_run_id = uuid.uuid4().hex if run.pinned_review_tools else None
        part.reserved_run_id = reserved_run_id
        save_cycle(run_dir, cycle)
        prompt = reviewer_prompt(
            tool_root=Path(run.tool_root),
            pr=run.pr,
            head=cycle.head,
            comments_file=comments_file,
            runtimes=runtimes,
            base_merge=run.base_merge,
            tool_commit=run.tool_commit if run.pinned_review_tools else None,
        )
        inspect_agents = [*inspect.agents, *inspect.fallback]
        try:
            batch = run_workflow(
                config,
                "review",
                prompt,
                Path(run.tool_root),
                revision=run.tool_commit,
                concurrency=len(inspect.agents),
                output_dir=output_dir,
                adapter_loader=adapter_loader,
                environment=child_environment(config, inspect_agents, run.env_overrides),
                write_exceptions=review_write_exceptions(run),
                run_id=reserved_run_id,
            )
        except (ConfigError, RunnerError) as error:
            if output_dir.exists():
                raise LoopError(
                    5,
                    "runner",
                    f"runner でレビュアーを起動できない（{type(error).__name__}）。出力 {output_dir} が残っている",
                    next_command=command("status", "--run", str(run_dir)),
                ) from error
            # runner が何も作らずに拒否した（設定・入れ子の起動など）。何も起動していないので、やり直せる状態に戻す
            parent.rmdir()
            resource.state = "removed"
            resource.reason = f"runner が起動の前に拒否した（{type(error).__name__}）"
            part.output_dir = None
            part.reserved_run_id = None
            part.started_at = None
            save_run(run_dir, run)
            save_cycle(run_dir, cycle)
            raise LoopError(
                5,
                "runner",
                f"runner でレビュアーを起動できない（{type(error).__name__}）。何も起動していない。"
                "原因（設定・入れ子の起動など）を直してから review をやり直す",
                next_command=command("review", "--run", str(run_dir)),
            ) from error
        # 親の確定より前に runner の結果を残す。途中で止まっても、再開が同じ親の確定から続ける
        write_json(output_dir / "result.json", batch)
    config = load_review_config(run)
    _apply_env_overrides(config, run)
    if part.after_run is None:
        if part.after_run_started:
            raise LoopError(7, "after_run", "前回の後処理の停止・結果が未確認。再実行せず recover で回収する")
        part.after_run_started = True
        save_cycle(run_dir, cycle)
        reports = run_after_run(
            config.workflows["review"].after_run,
            result_path=output_dir / "result.json",
            cwd=Path(run.tool_root),
            cancel=threading.Event(),
        )
        # Keep evidence outside the disposable output before cleanup removes it.
        for report in reports:
            for key in ("stdout_path", "stderr_path"):
                source = Path(str(report[key]))
                destination = work / f"{prefix}{source.name}"
                if source.is_file():
                    shutil.copyfile(source, destination)
                    report[key] = str(destination)
        part.after_run = cast(list[dict[str, Any]], reports)
        save_cycle(run_dir, cycle)
    if any(report.get("stop_confirmed") is not True for report in part.after_run):
        raise LoopError(7, "after_run", "後処理の停止を確認できない。出力を保持して recover で回収する")
    if any(report.get("state") != "success" for report in part.after_run):
        raise LoopError(5, "after_run", "レビュー後処理が失敗した。結果とログを保持し、再実行しない")
    # 後処理は result.json を更新しうる。新規・再開とも、保存された結果をレビュアーの検査に使う
    saved = _read_batch(output_dir / "result.json")
    if saved is None:
        raise LoopError(5, "after_run", f"後処理の後の結果 {output_dir / 'result.json'} を読めない。再実行しない")
    batch = saved
    agent_runtimes: dict[str, Runtime] = {name: agent.runtime for name, agent in config.agents.items()}
    agent_launchers = {name: Path(agent.command[0]).name for name, agent in config.agents.items()}
    agent_envs = {name: agent.env for name, agent in config.agents.items()}
    entries = [
        verify_reviewer(
            item,
            runtimes=agent_runtimes,
            pr=run.pr,
            head=cycle.head,
            review_dir=review_dir,
            pinned_tool_commit=run.tool_commit if run.pinned_review_tools else None,
        )
        for item in batch.results
    ]
    # 回収前に診断を保存する。保存不能ならログを含む出力を保持する。
    unsaved = False
    for item, entry in zip(batch.results, entries, strict=True):
        keep_rejected_request(item, entry, work / "requests")
        if not keep_diagnostic(
            item,
            entry,
            work / "diagnostics",
            output_dir,
            agent_runtimes,
            launchers=agent_launchers,
            agent_envs=agent_envs,
            tool_root=Path(run.tool_root),
        ):
            unsaved = True
    result_copy = work / f"{prefix or 'review-'}result.json"
    write_json(result_copy, batch)
    resource = next((item for item in run.resources if _output_dir(item) == output_dir), None)
    keep = "失敗した担当の診断を保存できなかったので、ログを含む出力を消さずに残す" if unsaved else None
    retained = (
        cleanup_output(Path(run.tool_root), resource, batch, keep=keep) if resource is not None else [str(output_dir)]
    )
    part.batch = BatchInfo(
        run_id=batch.run_id,
        state=batch.state,
        assignments=batch.assignments,
        result_file=str(result_copy),
        outside_changes=batch.outside_changes,
        unprotected_changes=batch.unprotected_changes,
    )
    part.ended_at = now()
    part.seconds = batch.elapsed_seconds
    part.cleanup = CleanupInfo(
        state="removed" if resource is not None and resource.state == "removed" else "retained", retained=retained
    )
    return batch, entries, retained


# --- 収集（Issue #835） ------------------------------------------------------------------------------------------


def _read_bytes(path: Path | None) -> bytes | None:
    if path is None:
        return None
    try:
        return path.read_bytes()
    except OSError:
        return None


def _round_record(path: Path | None, round_: int, head: str) -> bytes | None:
    """``--record-file`` の bytes。このサイクルの round・HEAD の記録でなければ None（別の記録を対応付けない）。"""
    data = _read_bytes(path)
    try:
        value: object = json.loads(data) if data is not None else None
    except ValueError:
        return None
    record = cast(dict[str, Any], value) if isinstance(value, dict) else {}
    return data if record.get("round") == round_ and record.get("reviewed_head") == head else None


def collect_records(
    event: str,
    run_dir: Path,
    run: RunRecord,
    cycle: CycleRecord | None = None,
    *,
    record_file: Path | None = None,
    finalize_result: Path | None = None,
) -> None:
    """保存した記録を私有の保存先へ写す。loop の状態・出力・終了コードを変えず、例外を出さない。

    レビュアー（runner の子）は収集しないので、その成果はここの sweep が取る。cycle-end では判断の記録と
    finalize の結果の bytes を review-fix-planning の保存点と同じ仮想パスで渡す（同じ bytes は 1 つの observation）。
    finish・recover では、この run のサイクルの記録が参照する版がすべて取れているかも確かめる。
    """
    try:
        from tools.review_eval.capture import VirtualRecord, collect

        files = [run_dir / "run.json"]
        records: list[VirtualRecord] = []
        context: dict[str, Any] = {
            "run_id": run.run_id,
            "state": run.state,
            "outcome": run.result.outcome if run.result is not None else None,
        }
        if cycle is not None:
            attachments = cycle_dir(run_dir, cycle.cycle)
            files += [cycle_path(run_dir, cycle.cycle), *sorted(attachments.rglob("*.json"))]
            context.update(cycle=cycle.cycle, mode=cycle.review.mode, cycle_state=cycle.state)
            planning = cycle.planning
            if planning is not None:
                context["outcome"] = planning.outcome
                record = _round_record(record_file, planning.round, cycle.head)
                if record is not None:
                    records.append(VirtualRecord(f"@pr-comment/round-{planning.round}/record.json", record))
                result = _read_bytes(finalize_result) if planning.finalize is not None else None
                if result is not None:
                    records.append(VirtualRecord(f"@finalize/{cycle.head[:12]}/result.json", result))
        collect(
            route="pr-review-fix-loop",
            event=event,
            review_dir=Path(run.review_dir),
            files=files,
            records=records,
            repository=run.pr.repository,
            pr=run.pr.number,
            context=context,
            verify_loop_run=run.run_id if event in ("finish", "recover") else None,
        )
    except Exception:  # noqa: BLE001 - 収集の失敗で loop の結果を変えない
        return


def _review_stop_error(run_dir: Path) -> LoopError:
    return LoopError(
        7,
        "resources",
        "全試行の停止を確認できないため、計画へ進まずロックと資源を保持する",
        next_command=command("recover", "--run", str(run_dir)),
        requires_input=CONFIRM_STOPPED,
    )


def _identity_stop(run_dir: Path, entries: Sequence[ReviewerEntry]) -> LoopError:
    reasons = "; ".join(f"{entry.actual_agent}: {entry.reason}" for entry in entries)
    return LoopError(
        4,
        "review",
        f"レビュー成果の必須照合に失敗したレビュアーがいる: {reasons}。"
        "他の成功レビューだけでは計画へ進まない。保存済み成果は変更・削除しない",
        next_command=command(
            "finish", "--run", str(run_dir), "--abort=external: レビュー成果の版または帰属を照合できない"
        ),
        details={"rejected": [_reviewer_summary(entry) for entry in entries]},
    )


def _raise_identity_stop(run_dir: Path, entries: Sequence[ReviewerEntry]) -> None:
    failed = [entry for entry in entries if entry.identity_rejected]
    if failed:
        raise _identity_stop(run_dir, failed)


def review(
    run_dir: Path,
    *,
    github: GitHub | None = None,
    adapter_loader: Callable[[str], Adapter] = load_adapter,
    tmp_root: Path | None = None,
) -> dict[str, Any]:
    run = load_run(run_dir)
    require_owner(run)
    existing = load_cycles(run_dir)
    if run.state == "held":
        raise _review_stop_error(run_dir)
    if not existing or existing[-1].state != "reviewing" or run.result is not None:
        raise LoopError(3, "state", "レビューの段階のサイクルが無い（reuse のサイクルではレビュアーを起動しない）")
    cycle = existing[-1]
    # 記録済みの必須照合（agy の帰属・固定したレビュー用 checkout）の失敗は、再実行や再呼び出しでも工程を止め続ける
    _raise_identity_stop(run_dir, cycle.review.reviewers)
    # 修復の結果を保存する前に止まっている。修復を起動し直さず、停止の確認へ渡す
    if _has_started_repair(run):
        raise LoopError(
            3,
            "interrupted_repair",
            "結果の無い修復が残っている。修復のコマンドを実行し直さず、"
            "修復のプロセスが残っていないことを確かめて recover で回収する",
            next_command=command("recover", "--run", str(run_dir)),
            requires_input=CONFIRM_STOPPED,
        )
    # 修復の提案が残っている間に review を受け付けると、修復より先に再実行を始めたり、
    # 受け付けたレビューがあるのに全員失敗として止めたりする。必ず repair を先に終える
    if cycle.review.repair is not None and cycle.review.repair.state == "pending":
        raise LoopError(
            3,
            "state",
            "修復の提案がまだ実行されていない。review を始めず、先に repair で修復を終える",
            next_command=command("repair", "--run", str(run_dir)),
        )
    first_batch = cycle.review.batch is None
    if first_batch:
        batch, entries, retained = _review_batch(
            run_dir, run, cycle, cycle.review, github=github, adapter_loader=adapter_loader, tmp_root=tmp_root
        )
        cycle.review.reviewers = entries
        # 受け付けた成果と、この batch に対する次の状態（再実行・修復・停止）は、決定をすべて終えた
        # 同じ保存で書く。ここで先に保存すると、直後に中断した再開が「この batch の判断は済み」と取り違える
        again = [
            entry
            for entry in entries
            if entry.verdict == "rejected" and entry.rejected_stage != "runner" and not entry.identity_rejected
        ]
        # runner は成功したのに受け付けなかったレビュアー（レビューの未実施・成果の欠落・HEAD の不一致など）は、
        # 同じサイクルで 1 回だけ起動し直す。runner の失敗（期限切れ・認証待ち・起動失敗）は再実行しない。
        # 再実行は依存する仕事なので、別の担当でも停止を確かめられない試行があれば始めない（recover の経路に残す）
        if again and _stopped(batch):
            cycle.review.rerun = RerunPart(agents=[entry.actual_agent for entry in again], replaced=again)
    elif cycle.review.rerun is not None and cycle.review.rerun.batch is None:
        batch, entries, retained = _review_batch(
            run_dir, run, cycle, cycle.review.rerun, github=github, adapter_loader=adapter_loader, tmp_root=tmp_root
        )
        rerun_entries = {entry.actual_agent: entry for entry in entries}
        cycle.review.reviewers = [rerun_entries.get(entry.actual_agent, entry) for entry in cycle.review.reviewers]
    else:
        # 前の review が照合で止まった（または停止未確認のまま held を保存する前に中断した）サイクルを再開する。
        # レビュアーは起動し直さず、保存済みの runner の結果で停止と照合をやり直す
        parts: list[ReviewPart | RerunPart] = [cycle.review]
        if cycle.review.rerun is not None:
            parts.append(cycle.review.rerun)
        stopped = True
        for part in parts:
            assert part.batch is not None
            saved_batch = _read_batch(Path(part.batch.result_file))
            if saved_batch is None or not _stopped(saved_batch):
                stopped = False
                break
        if not stopped:
            run.state = "held"
            save_run(run_dir, run)
            raise _review_stop_error(run_dir)
        entries = cycle.review.reviewers
        if not any(entry.verdict == "accepted" for entry in entries):
            # 前の review（と再実行）が全レビュアーの失敗で終わった。同じ結果を返す
            raise _all_failed(run_dir, entries)
        # 照合の失敗は保存せずに伝える。前の review が保存したサイクルと run を変えない
        _validate_saved_sources(run_dir, run, stage="review")
        # 照合で止まっている間に PR が変わっていれば、古い HEAD のサイクルを計画へ進めない
        _require_open_pull_at(run_dir, run, cycle, github)
        cycle.state = "planning"
        save_cycle(run_dir, cycle)
        save_run(run_dir, run)
        collect_records("review", run_dir, run, cycle)
        last = cycle.review.rerun if cycle.review.rerun is not None else cycle.review
        assert last.batch is not None
        accepted = [entry for entry in entries if entry.verdict == "accepted"]
        reviewer_retained = [path for entry in entries for path in entry.retained_paths]
        retained = list(last.cleanup.retained) if last.cleanup is not None else []
        output: dict[str, Any] = {
            "status": "ok",
            "cycle": cycle.cycle,
            "head": cycle.head,
            "accepted": [_reviewer_summary(entry) for entry in accepted],
            "rejected": [_reviewer_summary(entry) for entry in entries if entry.verdict == "rejected"],
            "outside_changes": last.batch.outside_changes,
            "unprotected_changes": last.batch.unprotected_changes,
            "retained": retained + reviewer_retained,
        }
        if cycle.review.rerun is not None:
            output["rerun"] = {"agents": list(cycle.review.rerun.agents)}
        output["planning"] = planning_guidance(run)
        output["next"] = command("cycle-end", "--run", str(run_dir))
        return output
    # 初回・再実行とも、成果の採否とは別に全 attempt の停止を確認する。部分成功でも計画へ進めない。
    if not _stopped(batch):
        run.state = "held"
        save_cycle(run_dir, cycle)
        save_run(run_dir, run)
        raise _review_stop_error(run_dir)
    entries = cycle.review.reviewers
    # 必須照合の失敗は、他の成功レビューや再実行の有無に関わらず工程を止める。却下の記録は残す
    if any(entry.identity_rejected for entry in entries):
        save_cycle(run_dir, cycle)
        save_run(run_dir, run)
        _raise_identity_stop(run_dir, entries)
    accepted = [entry for entry in entries if entry.verdict == "accepted"]
    pending = cycle.review.rerun is not None and cycle.review.rerun.batch is None
    repair_pending = False
    if first_batch:
        targets = _repair_targets(run, cycle)
        if targets:
            cycle.review.repair = RepairPart(state="pending", targets=targets)
            for target in targets:
                if target.agent not in run.repaired_agents:
                    run.repaired_agents.append(target.agent)
            repair_pending = True
    if accepted and not pending and not repair_pending:
        # 受け付けた成果と、この batch に対する次の状態（再実行・修復）を、計画へ進む条件を評価した後で
        # 同じ保存で書く。記録を読み直す照合はこの保存を根拠にし、直後に中断しても再開が判断を落とさない
        save_cycle(run_dir, cycle)
        try:
            _validate_saved_sources(run_dir, run, stage="review")
        except LoopError:
            save_run(run_dir, run)
            raise
        cycle.state = "planning"
    save_cycle(run_dir, cycle)
    save_run(run_dir, run)
    collect_records("review", run_dir, run, cycle)
    if not accepted and not pending and not repair_pending:
        raise _all_failed(run_dir, entries)
    reviewer_retained = [path for entry in entries for path in entry.retained_paths]
    output: dict[str, Any] = {
        "status": "ok",
        "cycle": cycle.cycle,
        "head": cycle.head,
        "accepted": [_reviewer_summary(entry) for entry in accepted],
        "rejected": [_reviewer_summary(entry) for entry in entries if entry.verdict == "rejected"],
        "outside_changes": batch.outside_changes,
        "unprotected_changes": batch.unprotected_changes,
        "retained": retained + reviewer_retained,
    }
    if cycle.review.rerun is not None:
        output["rerun"] = {"agents": list(cycle.review.rerun.agents)}
    if repair_pending:
        assert cycle.review.repair is not None
        output["repair"] = _repair_summary(cycle.review.repair)
        output["next"] = command("repair", "--run", str(run_dir))
        return output
    if pending:
        output["next"] = command("review", "--run", str(run_dir))
        return output
    output["planning"] = planning_guidance(run)
    output["next"] = command("cycle-end", "--run", str(run_dir))
    return output


def repair(run_dir: Path) -> dict[str, Any]:
    """提案済みの修復を実行し、成功した担当を 1 回だけ再実行の対象にする。"""
    run = load_run(run_dir)
    require_owner(run)
    existing = load_cycles(run_dir)
    if run.state != "running" or run.result is not None or not existing:
        raise LoopError(3, "state", "修復の段階のサイクルが無い（review が修復を提案していない）")
    cycle = existing[-1]
    part = cycle.review.repair
    if cycle.state != "reviewing" or part is None or part.state != "pending":
        raise LoopError(3, "state", "修復の段階のサイクルが無い（review が修復を提案していない）")
    # 前回の修復が結果を残さずに終わっている。コマンドを実行し直さず、停止の確認へ渡す
    if _has_started_repair(run):
        raise LoopError(
            3,
            "interrupted_repair",
            "結果の無い修復が残っている。修復のコマンドを実行し直さず、"
            "修復のプロセスが残っていないことを確かめて recover で回収する",
            next_command=command("recover", "--run", str(run_dir)),
            requires_input=CONFIRM_STOPPED,
        )
    # 修復の前から再実行が終わっている記録は矛盾している。終わった再実行の記録を上書きしない
    if cycle.review.rerun is not None and cycle.review.rerun.batch is not None:
        raise LoopError(
            4,
            "record_inconsistent",
            "修復の提案が残ったまま、同じサイクルの再実行が終わっている。記録が矛盾している",
        )
    config = load_review_config(run)
    _apply_env_overrides(config, run)
    for target in part.targets:
        if target.state != "pending":
            continue
        _repair_target(run_dir, run, cycle, target, config)
        save_cycle(run_dir, cycle)
        save_run(run_dir, run)
    succeeded = [target for target in part.targets if target.state == "succeeded"]
    if succeeded:
        rerun = cycle.review.rerun
        if rerun is None:
            rerun = RerunPart(agents=[], replaced=[])
            cycle.review.rerun = rerun
        for target in succeeded:
            if target.agent not in rerun.agents:
                rerun.agents.append(target.agent)
            original = next((entry for entry in cycle.review.reviewers if entry.actual_agent == target.agent), None)
            if original is not None and all(entry.actual_agent != target.agent for entry in rerun.replaced):
                rerun.replaced.append(original)
            if target.agent not in rerun.repaired:
                rerun.repaired.append(target.agent)
    output: dict[str, Any] = {
        "status": "ok",
        "cycle": cycle.cycle,
        "head": cycle.head,
    }
    rerun = cycle.review.rerun
    if rerun is not None and rerun.batch is None and rerun.agents:
        part.state = "done"
        save_cycle(run_dir, cycle)
        save_run(run_dir, run)
        output["repair"] = _repair_summary(part)
        output["rerun"] = {"agents": list(rerun.agents)}
        output["next"] = command("review", "--run", str(run_dir))
        return output
    accepted = [entry for entry in cycle.review.reviewers if entry.verdict == "accepted"]
    if accepted:
        # 照合で止まったときは pending のまま保存せずに例外を伝える。再開した repair は
        # 処理済みの対象を実行し直さず（pending でないため）、この照合からやり直す
        _validate_saved_sources(run_dir, run, stage="review")
        part.state = "done"
        cycle.state = "planning"
        save_cycle(run_dir, cycle)
        save_run(run_dir, run)
        output["repair"] = _repair_summary(part)
        output["accepted"] = [_reviewer_summary(entry) for entry in accepted]
        output["rejected"] = [
            _reviewer_summary(entry) for entry in cycle.review.reviewers if entry.verdict == "rejected"
        ]
        output["planning"] = planning_guidance(run)
        output["next"] = command("cycle-end", "--run", str(run_dir))
        return output
    part.state = "done"
    save_cycle(run_dir, cycle)
    save_run(run_dir, run)
    raise _all_failed(run_dir, cycle.review.reviewers)


def _require_real_dir(path: Path, label: str) -> Path:
    if path.is_symlink():
        raise LoopError(4, "archive", f"{label} に symlink は許可されない: {path}")
    try:
        st = path.lstat()
    except OSError as error:
        raise LoopError(4, "archive", f"{label} を開けない: {path}: {error}") from error
    if not stat.S_ISDIR(st.st_mode):
        raise LoopError(4, "archive", f"{label} がディレクトリではない: {path}")
    return path


def _cycle_batch_ids(cycle: CycleRecord) -> set[str]:
    ids: set[str] = set()
    for part in (cycle.review, cycle.review.rerun):
        if part is None:
            continue
        if part.reserved_run_id:
            ids.add(part.reserved_run_id)
        if part.batch is not None and part.batch.run_id:
            ids.add(part.batch.run_id)
    return ids


def _find_pinned_source_run(review_dir: Path, batch_run_id: str) -> tuple[Path, RunRecord, CycleRecord] | None:
    root = loop_dir(review_dir)
    if root.is_symlink() or not root.is_dir():
        return None
    for entry in sorted(root.iterdir()):
        if entry.is_symlink() or not entry.is_dir():
            continue
        run_file = entry / "run.json"
        if run_file.is_symlink() or not run_file.is_file():
            continue
        source_run = load_run(entry)
        if source_run.pinned_review_tools is not True:
            continue
        for cycle in load_cycles(entry):
            if batch_run_id in _cycle_batch_ids(cycle):
                return entry, source_run, cycle
    return None


def archive_rejected(run_dir: Path, *, findings_file: Path) -> dict[str, Any]:
    """停止確認済みの固定 run が残した未受理のレビュー本文 1 件を、新しい run でレビューを起動する前に保全する。"""
    run = load_run(run_dir)
    require_owner(run)
    if run.state != "running" or run.result is not None:
        raise LoopError(3, "state", f"run {run.run_id} は {run.state}。保全は実行中の新しい run で行う")
    existing = load_cycles(run_dir)
    if existing:
        last = existing[-1]
        if last.state == "planning" or (
            last.state == "reviewing"
            and (
                last.review.output_dir is not None
                or last.review.batch is not None
                or last.review.reserved_run_id is not None
                or last.review.rerun is not None
                or last.review.repair is not None
            )
        ):
            raise LoopError(
                3, "state", "現在の run は既にレビューまたは計画を始めているため、未受理成果を保全できない"
            )
    if _has_started_repair(run) or any(resource.state == "created" for resource in run.resources):
        raise LoopError(3, "state", "現在の run に進行中または未回収の資源があるため、保全できない")

    review_dir = _require_real_dir(Path(run.review_dir), "レビューディレクトリ")
    if len(review_dir.parents) < 4 or review_dir.parents[2].name != "reviews":
        raise LoopError(5, "parent", f"レビューディレクトリの配置が不正です: {review_dir}")
    parent = review_dir.parents[3]
    _require_real_dir(parent, "親リポジトリ")
    findings_dir = _require_real_dir(review_dir / "findings", "候補一覧ディレクトリ")
    _require_real_dir(loop_dir(review_dir), "loop ディレクトリ")

    if any(part == ".." for part in findings_file.parts):
        raise LoopError(2, "arguments", f"--findings に '..' を含むパスは使えない: {findings_file}")
    candidate = findings_file if findings_file.is_absolute() else Path.cwd() / findings_file
    if candidate.is_symlink():
        raise LoopError(4, "archive", f"symlink の候補一覧は保全の対象にしない: {findings_file}")
    try:
        candidate_parent = candidate.parent.resolve(strict=True)
        findings_resolved = findings_dir.resolve(strict=True)
    except OSError as error:
        raise LoopError(4, "archive", f"候補一覧 {findings_file} を参照できない: {error}") from error
    if candidate_parent != findings_resolved or candidate.suffix != ".json":
        raise LoopError(4, "archive", f"候補一覧 {findings_file} は対象 PR の findings/ 直下の .json ではない")
    target_findings = findings_dir / candidate.name
    if target_findings.is_symlink():
        raise LoopError(4, "archive", f"symlink の候補一覧は保全の対象にしない: {target_findings}")
    try:
        st = target_findings.lstat()
    except OSError as error:
        raise LoopError(4, "archive", f"候補一覧 {target_findings} を読めない: {error}") from error
    if not stat.S_ISREG(st.st_mode):
        raise LoopError(4, "archive", f"候補一覧 {target_findings} が通常ファイルではない")

    with review_entry.workspace.review_save_lock(parent):
        raw_doc = read_json(target_findings, stage="archive")
        if not isinstance(raw_doc, dict):
            raise LoopError(4, "archive", f"{target_findings} は候補一覧（kind=candidates）ではない")
        document = cast(dict[str, Any], raw_doc)
        if document.get("kind") != "candidates":
            raise LoopError(4, "archive", f"{target_findings} は候補一覧（kind=candidates）ではない")
        pr_info = document.get("pr")
        if (
            not isinstance(pr_info, dict)
            or str(cast(dict[str, Any], pr_info).get("repository", "")).casefold() != run.pr.repository.casefold()
            or cast(dict[str, Any], pr_info).get("number") != run.pr.number
        ):
            raise LoopError(
                4, "archive", f"{target_findings} は対象 PR（{run.pr.repository} #{run.pr.number}）ではない"
            )
        reviewer = document.get("reviewer")
        if not isinstance(reviewer, dict):
            raise LoopError(4, "archive", f"{target_findings} に reviewer が無い")
        reviewer_map = cast(dict[str, Any], reviewer)
        review_path = source_identity._saved_review_markdown(review_dir, reviewer_map.get("review_file"))
        if review_path is None:
            raise LoopError(
                4,
                "archive",
                f"{target_findings} が指すレビュー本文がレビューディレクトリ直下の通常ファイルとして存在しない",
            )
        reviewed_head = document.get("reviewed_head")
        if (
            not isinstance(reviewed_head, str)
            or len(reviewed_head) < 12
            or target_findings.name != f"{review_path.stem}-{reviewed_head[:12]}.json"
        ):
            raise LoopError(4, "archive", f"{target_findings.name} のファイル名が reviewed_head・本文と一致しない")
        provenance = reviewer_map.get("provenance")
        if not isinstance(provenance, dict):
            raise LoopError(4, "archive", f"{target_findings} に reviewer.provenance が無い")
        batch_run_id = cast(dict[str, Any], provenance).get("run_id")
        if not isinstance(batch_run_id, str) or not batch_run_id.strip() or batch_run_id == "unknown":
            raise LoopError(4, "archive", f"{target_findings} は固定 run の帰属（run_id）を持たないため対象外")

        markdown = review_path.read_text(encoding="utf-8")
        records_list = source_identity._load_run_outputs(review_dir)
        if not source_identity._same_review_generation(
            markdown, document, review_path=review_path, records=records_list
        ):
            raise LoopError(
                4,
                "archive",
                f"レビュー本文 {review_path.name} は既に別の世代に置き換わっているため保全しない",
            )

        matched = _find_pinned_source_run(review_dir, batch_run_id)
        if matched is None:
            raise LoopError(4, "archive", f"{target_findings.name} に対応する固定した run の記録が見つからない")
        _source_dir, source_run, source_cycle = matched
        if source_run.run_id == run.run_id:
            raise LoopError(3, "state", "現在の run 自身の成果は保全できない")
        if (
            source_run.pr.repository.casefold() != run.pr.repository.casefold()
            or source_run.pr.number != run.pr.number
        ):
            raise LoopError(4, "archive", "別の PR の run に属する成果は保全できない")
        if source_run.state not in ("ended", "abandoned"):
            raise LoopError(
                3,
                "state",
                f"元の run {source_run.run_id} はまだ停止確定・終了していない（state={source_run.state}）",
            )
        if _has_started_repair(source_run) or any(res.state == "created" for res in source_run.resources):
            raise LoopError(
                3,
                "state",
                f"元の run {source_run.run_id} に停止未確認の資源または修復が残っているため保全できない",
            )

        review_sha256 = sha256_file(review_path)
        findings_sha256 = sha256_file(target_findings)
        batches = source_identity.pinned_batches(review_dir)
        acceptance = source_identity.pinned_acceptance(
            batches, batch_run_id, review_sha256=review_sha256, findings_sha256=findings_sha256
        )
        if acceptance is not False:
            raise LoopError(4, "archive", f"{target_findings.name} は未受理の固定 run 成果ではない")

        current_dir = loop_dir(review_dir)
        for part_name in ("rejected", source_run.run_id, f"cycle-{source_cycle.cycle}"):
            current_dir = current_dir / part_name
            if current_dir.is_symlink():
                raise LoopError(4, "archive", f"保全先に symlink がある: {current_dir}")
            if current_dir.exists():
                if not current_dir.is_dir():
                    raise LoopError(4, "archive", f"保全先がディレクトリではない: {current_dir}")
            else:
                current_dir.mkdir()
        archived_path = current_dir / review_path.name
        if archived_path.is_symlink():
            raise LoopError(4, "archive", f"保全先 {archived_path} が既に存在するため上書きしない")
        if archived_path.exists():
            try:
                archived_st = archived_path.lstat()
                review_st = review_path.lstat()
            except OSError as error:
                raise LoopError(4, "archive", f"保全先 {archived_path} を参照できない: {error}") from error
            if (
                not stat.S_ISREG(archived_st.st_mode)
                or not os.path.samestat(archived_st, review_st)
                or sha256_file(archived_path) != review_sha256
            ):
                raise LoopError(4, "archive", f"保全先 {archived_path} が既に存在するため上書きしない")
        else:
            try:
                os.link(review_path, archived_path)
            except FileExistsError:
                raise LoopError(4, "archive", f"保全先 {archived_path} が既に存在するため上書きしない") from None
            if sha256_file(archived_path) != review_sha256:
                archived_path.unlink(missing_ok=True)
                raise LoopError(4, "archive", f"保全した本文のハッシュが一致しない: {archived_path}")
        review_path.unlink()
        run.notes.append(
            f"{now()} archive-rejected: {review_path.name} ({target_findings.name}, source_run={source_run.run_id}) "
            f"-> {archived_path}"
        )
        save_run(run_dir, run)

    collect_records("archive_rejected", run_dir, run)
    next_cmd = (
        command("cycle-begin", "--run", str(run_dir))
        if not existing or existing[-1].state == "ended"
        else command("review", "--run", str(run_dir))
    )
    return {
        "status": "ok",
        "run_id": run.run_id,
        "pr": run.pr.model_dump(mode="json"),
        "source_run_id": source_run.run_id,
        "source_cycle": source_cycle.cycle,
        "batch_run_id": batch_run_id,
        "findings_file": str(target_findings),
        "findings_sha256": findings_sha256,
        "original_review_file": str(review_path),
        "archived_review_file": str(archived_path),
        "review_sha256": review_sha256,
        "next": next_cmd,
    }


def recover(run_dir: Path, *, operator_confirmed_stopped: str | None = None) -> dict[str, Any]:
    """中断・保持した run の、記録した資源だけを回収してロックを解放する。"""
    run = load_run(run_dir)
    require_owner(run)
    if run.state in ("ended", "abandoned"):
        raise LoopError(3, "state", f"run {run.run_id} は {run.state}")
    confirmation = (
        require_fact("--operator-confirmed-stopped", operator_confirmed_stopped)
        if operator_confirmed_stopped is not None
        else None
    )
    unconfirmed = audit_resources(run)
    interrupted = _has_started_repair(run)
    retained: list[str] = []
    if unconfirmed or interrupted:
        if confirmation is None:
            save_run(run_dir, run)
            reasons: list[str] = []
            if unconfirmed:
                reasons.append("停止を確認できない資源がある: " + ", ".join(unconfirmed))
            if interrupted:
                reasons.append("結果の無い修復が残っている")
            raise LoopError(
                7 if unconfirmed else 3,
                "resources" if unconfirmed else "interrupted_repair",
                "。".join(reasons) + "。runner・レビュアー・修復のプロセスが残っていないことを確かめ、"
                "その事実を --operator-confirmed-stopped で渡す",
                next_command=command("recover", "--run", str(run_dir)),
                requires_input=CONFIRM_STOPPED,
            )
        for resource in run.resources:
            if resource.path in unconfirmed:
                batch = _read_batch(_output_dir(resource) / "result.json")
                retained += cleanup_output(
                    Path(run.tool_root), resource, batch, force=True, reason=f"operator: {confirmation}"
                )
        run.notes.append(f"{now()} recover: {confirmation}")
    run.state = "ended" if run.result is not None else "abandoned"
    run.ended_at = now()
    save_run(run_dir, run)
    released = release_lock(Path(run.review_dir), run.run_id)
    collect_records("recover", run_dir, run)
    return {
        "status": "ok",
        "run_id": run.run_id,
        "state": run.state,
        "result": run.result.model_dump(mode="json") if run.result else None,
        "lock_released": released,
        "retained": sorted({*retained, *(resource.path for resource in run.resources if resource.state != "removed")}),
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
        if STOP_REASON.fullmatch(abort) is None or _PLACEHOLDER.search(abort):
            raise LoopError(2, "arguments", "--abort は「permission|environment|external: 具体的な障害」の形で書く")
        if run.result is not None:
            raise LoopError(3, "state", "run は既に結果が決まっている。--abort なしで finish する")
        run.result = RunResult(
            outcome="stopped", ended_by="abort", stop_reason=abort, merged=False, cycles=len(existing)
        )
        if run.aborted_at is None:
            run.aborted_at = now()
        # 資源監査の中断や held からの回収でも、最初に受理した abort の時刻を失わない。
        save_run(run_dir, run)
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
            requires_input=CONFIRM_STOPPED,
        )
    if _has_started_repair(run):
        run.state = "held"
        save_run(run_dir, run)
        raise LoopError(
            3,
            "interrupted_repair",
            "結果の無い修復が残っているので、ロックを保持する。修復のプロセスが残っていないことを確かめ、"
            "recover にその事実を渡す",
            next_command=command("recover", "--run", str(run_dir)),
            requires_input=CONFIRM_STOPPED,
        )
    run.state = "ended"
    run.ended_at = now()
    save_run(run_dir, run)
    released = release_lock(Path(run.review_dir), run.run_id)
    collect_records("finish", run_dir, run)
    return {
        "status": "ok",
        "run_id": run.run_id,
        "pr": run.pr.model_dump(mode="json"),
        "result": run.result.model_dump(mode="json"),
        "cycles": [_cycle_summary(cycle) for cycle in existing],
        "lock_released": released,
        "retained": [resource.path for resource in run.resources if resource.state == "retained"],
    }


def _reconcile_cycle(run: RunRecord, existing: Sequence[CycleRecord]) -> CycleRecord:
    if (
        run.state != "ended"
        or run.result is None
        or run.result.outcome != "stopped"
        or run.result.ended_by != "abort"
        or not existing
        or existing[-1].state != "planning"
        or existing[-1].planning is not None
        or run.result.cycles != len(existing)
        or existing[-1].run_id != run.run_id
    ):
        raise LoopError(3, "state", "照合の対象は、最後のサイクルの計画中に abort で終了した run だけ")
    return existing[-1]


def _reconciled_result(cycle: int) -> RunResult:
    return RunResult(outcome="no_fix_needed", ended_by="outcome", stop_reason=None, merged=True, cycles=cycle)


def _check_reconcile_times(
    run: RunRecord, cycle: CycleRecord, *, created_at: object, updated_at: object, merged_at: object
) -> None:
    values = [cycle.started_at, created_at, updated_at, merged_at, run.aborted_at]
    if any(not isinstance(value, str) for value in values):
        raise LoopError(4, "record_inconsistent", "照合にはコメント・マージ・元の中断の日時が要る")
    try:
        times = [datetime.fromisoformat(cast(str, value)) for value in values]
    except ValueError as error:
        raise LoopError(4, "record_inconsistent", "照合対象の日時を読み取れない") from error
    if any(value.utcoffset() is None for value in times):
        raise LoopError(4, "record_inconsistent", "照合対象の日時にはタイムゾーンが要る")
    started, created, updated, merged, aborted = times
    # 元の記録と GitHub は秒単位。同じ秒の中断と最終化は順序を確定できないので受け付けない。
    if not (started <= created <= updated < aborted and created <= merged < aborted):
        raise LoopError(4, "record_inconsistent", "コメントとマージが対象サイクルの中断前に完了していない")


def _read_reconciliation(run_dir: Path, run: RunRecord, existing: Sequence[CycleRecord]) -> Reconciliation:
    try:
        saved = read_model(run_dir / "reconcile.json", Reconciliation)
        cycle = _reconcile_cycle(run, existing)
    except LoopError as error:
        raise LoopError(4, "record_inconsistent", "照合結果または元の中断記録を読み取れない") from error
    if (
        saved.run_id != run.run_id
        or saved.pr != run.pr
        or saved.cycle != cycle.cycle
        or saved.head != cycle.head
        or saved.round <= cycle.prior_round
        or saved.run_sha256 != sha256_file(run_dir / "run.json")
        or saved.cycle_sha256 != sha256_file(cycle_path(run_dir, cycle.cycle))
        or saved.result != _reconciled_result(cycle.cycle)
    ):
        raise LoopError(4, "record_inconsistent", "照合結果と元の PR・run・サイクルが一致しない")
    _check_reconcile_times(
        run, cycle, created_at=saved.comment_created_at, updated_at=saved.comment_updated_at, merged_at=saved.merged_at
    )
    return saved


def reconcile(
    run_dir: Path, *, finalize_result: Path, comment_id: int, github: GitHub | None = None
) -> dict[str, Any]:
    """マージ後に abort した run を読み取り専用の GitHub 照合で確定し、別ファイルへ追記する。"""
    run = load_run(run_dir)
    cycle = _reconcile_cycle(run, load_cycles(run_dir))
    lock = read_lock(Path(run.review_dir))
    if lock is not None:
        raise LoopError(
            3,
            "lock_held",
            f"run {lock.run_id} のロックがあるため照合しない",
            next_command=command("status", "--run", lock.run_dir),
        )
    if comment_id <= 0:
        raise LoopError(2, "arguments", "--comment-id には投稿済みコメントの正の ID が要る")
    result = _read_finalize(finalize_result)
    comment = result.get("comment")
    if (
        result["outcome"] != "no_fix_needed"
        or result["merged"] is not True
        or not isinstance(comment, dict)
        or cast(dict[str, Any], comment).get("comment_id") != comment_id
    ):
        raise LoopError(4, "record_inconsistent", "finalize の成功結果と指定コメントが一致しない")
    github = github or GitHub()
    pull = github.pull(run.pr.repository, run.pr.number)
    if not pull.merged or pull.head_sha != cycle.head:
        raise LoopError(4, "merge_mismatch", "PR のマージ済み状態または HEAD が元のサイクルと一致しない")
    comments, state = _read_records(github, run)
    if not any(entry["comment_id"] == comment_id for entry in cast(list[dict[str, Any]], state["rounds"])):
        raise LoopError(4, "record_missing", "指定コメントは対象 PR で採用された判断の記録ではない")
    posted = github.comment(run.pr.repository, comment_id)
    body = next(cast(str, item["body"]) for item in comments if item["id"] == comment_id)
    if posted.get("body") != body:
        raise LoopError(4, "record_inconsistent", "コメントが判断の記録の取得後に変更された")
    _check_reconcile_times(
        run, cycle, created_at=posted.get("created_at"), updated_at=posted.get("updated_at"), merged_at=pull.merged_at
    )
    try:
        record = cast(dict[str, Any] | None, records.extract_record(body))
        if (
            record is None
            or record["pr"] != run.pr.key()
            or record["reviewed_head"] != cycle.head
            or record["round"] <= cycle.prior_round
            or record["outcome"] != "no_fix_needed"
        ):
            raise LoopError(4, "record_inconsistent", "指定コメントがこのサイクルの成功記録ではない")
        prior = records.read_state(comments, expected_pr=run.pr.key(), exclude_comment_ids=[comment_id])
        records.check_against(record, prior)
    except records.RecordError as error:
        raise LoopError(4, "record_inconsistent", "; ".join(error.problems)[:600]) from error
    evidence = Reconciliation(
        run_id=run.run_id,
        pr=run.pr,
        cycle=cycle.cycle,
        head=cycle.head,
        run_sha256=sha256_file(run_dir / "run.json"),
        cycle_sha256=sha256_file(cycle_path(run_dir, cycle.cycle)),
        finalize=FinalizePart(result_file=str(finalize_result.resolve()), result=result, round_dir=None),
        finalize_sha256=sha256_file(finalize_result),
        comment_id=comment_id,
        comment_sha256=hashlib.sha256(body.encode("utf-8")).hexdigest(),
        comment_created_at=posted["created_at"],
        comment_updated_at=posted["updated_at"],
        merged_at=cast(str, pull.merged_at),
        round=record["round"],
        result=_reconciled_result(cycle.cycle),
        reconciled_at=now(),
    )
    try:
        write_json(run_dir / "reconcile.json", evidence, exclusive=True)
    except FileExistsError:
        saved = _read_reconciliation(run_dir, run, load_cycles(run_dir))
        if saved.model_dump(exclude={"reconciled_at"}) != evidence.model_dump(exclude={"reconciled_at"}):
            raise LoopError(4, "record_inconsistent", "既存の照合結果と証拠が違うため上書きしない") from None
    return status(run_dir)


def _next_step(run: RunRecord, existing: Sequence[CycleRecord], run_dir: Path) -> list[str] | None:
    if run.state in ("ended", "abandoned"):
        return None
    if run.state == "held":
        return command("recover", "--run", str(run_dir))
    if run.result is not None:
        return command("finish", "--run", str(run_dir))
    if _has_started_repair(run):
        return command("recover", "--run", str(run_dir))
    if not existing or existing[-1].state == "ended":
        return command("cycle-begin", "--run", str(run_dir))
    if existing[-1].state == "reviewing":
        repair = existing[-1].review.repair
        if repair is not None and repair.state == "pending":
            return command("repair", "--run", str(run_dir))
        rerun = existing[-1].review.rerun
        if existing[-1].review.batch is not None and (rerun is None or rerun.batch is not None):
            reviewers = existing[-1].review.reviewers
            # 照合（または held の保存）で止まったサイクルは、review が停止と照合を確かめ直す。
            # 受け付けたレビュアーがいない（全員の失敗）サイクルは review をやり直さずに止める
            if any(entry.verdict == "accepted" for entry in reviewers) and not any(
                entry.identity_rejected for entry in reviewers
            ):
                return command("review", "--run", str(run_dir))
            return command("finish", "--run", str(run_dir), f"--abort={_failed_review_reason(reviewers)}")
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
    output: dict[str, Any] = {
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
    if (run_dir / "reconcile.json").exists():
        saved = _read_reconciliation(run_dir, run, existing)
        output["original_result"] = output["result"]
        output["result"] = saved.result.model_dump(mode="json")
        output["reconciled"] = saved.model_dump(mode="json")
        output["cycles"][-1].update(state="ended", outcome=saved.result.outcome, round=saved.round)
    return output


# --- CLI ----------------------------------------------------------------------------------------------------------


def _add_option_arguments(sub: argparse.ArgumentParser) -> None:
    """start と check-options が同じ定義で受け付けるオプション（--fresh-review は start だけ）。"""
    sub.add_argument("--max-cycles", type=int, default=3)
    sub.add_argument("--hold-action", choices=("skip", "fix"), default="skip", help="Hold の方針（既定: skip）")
    sub.add_argument("--assign", action="append", default=[], metavar="ROLE=AGENT[,AGENT]")
    sub.add_argument("--template", type=Path, default=DEFAULT_TEMPLATE)


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(prog="loop.py", description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    commands = root.add_subparsers(dest="command", required=True)
    begin = commands.add_parser("start", help="ロックを取り、run を作る")
    begin.add_argument("pr", help="PR の番号（#N・N。親の origin）か URL")
    begin.add_argument("--controller-model", required=True, help="司令塔の正確なモデル ID")
    begin.add_argument("--controller-runtime", required=True, choices=RUNTIMES)
    begin.add_argument("--issue-number", type=int, help="issue-to-pr が解決済みの対象 Issue 番号（表示用）")
    begin.add_argument(
        "--base-merge",
        metavar="SHA",
        help="base を取り込んだ merge commit の完全な SHA（司令塔が渡す内部の文脈。check-options の対象外）",
    )
    _add_option_arguments(begin)
    begin.add_argument("--fresh-review", action="store_true", help="現在の HEAD の成果があってもレビュアーを起動する")
    check = commands.add_parser(
        "check-options",
        help="start のオプションと agent-runner の設定だけを検査する（PR・ロック・run・GitHub に触れない）",
    )
    _add_option_arguments(check)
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
    reconcile_command = commands.add_parser("reconcile", help="マージ後に abort した run の証拠を照合し、追記する")
    reconcile_command.add_argument("--run", type=Path, required=True)
    reconcile_command.add_argument("--finalize-result", type=Path, required=True)
    reconcile_command.add_argument("--comment-id", type=int, required=True)
    show = commands.add_parser("status")
    show.add_argument("pr", nargs="?")
    show.add_argument("--run", type=Path)
    rescue = commands.add_parser("recover")
    rescue.add_argument("--run", type=Path, required=True)
    rescue.add_argument("--operator-confirmed-stopped", help="停止を確かめた事実（記録に残す）")
    repair_command = commands.add_parser("repair", help="提案された起動前の設定不足を修復する")
    repair_command.add_argument("--run", type=Path, required=True)
    archive = commands.add_parser(
        "archive-rejected",
        help="停止確認済みの固定 run が残した未受理のレビュー本文 1 件を、新しい run でレビューを起動する前に保全する",
    )
    archive.add_argument("--run", type=Path, required=True)
    archive.add_argument("--findings", type=Path, required=True, help="未受理の候補一覧 JSON のパス")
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
            fresh_review=args.fresh_review,
            issue_number=args.issue_number,
            base_merge=args.base_merge,
        )
    if name == "check-options":
        options, assignments = check_options(
            max_cycles=args.max_cycles,
            hold_action=args.hold_action,
            assign=args.assign,
            template=args.template.resolve(),
        )
        # PR がまだ無いので、次に実行するループのコマンドは無い（記録も書かない）
        return {
            "status": "ok",
            "options": options.model_dump(mode="json", exclude={"fresh_review"}),
            "assignments": assignments,
            "next": None,
        }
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
    if name == "reconcile":
        return reconcile(args.run.resolve(), finalize_result=args.finalize_result, comment_id=args.comment_id)
    if name == "status":
        return status(args.run.resolve() if args.run else None, argument=args.pr)
    if name == "review":
        return review(args.run.resolve())
    if name == "repair":
        return repair(args.run.resolve())
    if name == "recover":
        return recover(args.run.resolve(), operator_confirmed_stopped=args.operator_confirmed_stopped)
    if name == "archive-rejected":
        return archive_rejected(args.run.resolve(), findings_file=args.findings)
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
                    "requires_input": error.requires_input,
                    **(error.details or {}),
                },
                ensure_ascii=False,
            )
        )
        return error.code
    print(json.dumps(output, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
