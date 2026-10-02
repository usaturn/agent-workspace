"""`herdr-pr-review <PR> --loop` の再現性のある起動ランチャー（#510）。

起動前チェック（preflight）→ セッション準備 → デタッチ起動 → 監視に必要な情報の記録と
出力を 1 コマンドで行う。`--check` はチェックだけで何も作らない。`--wait` は起動後に
ループの終了まで待ち、終了コードをそのまま返す（完了通知を持たないランタイム向け）。

`~/bin/herdr-pr-review-launch`（.devcontainer/herdr-pr-review-launch.bash への symlink）から
python -m で呼ばれる。実行するループはこのランチャーの checkout に属する
.devcontainer/herdr-pr-review.bash なので、PATH や呼び出し元の cwd に依存しない。

終了コード: 0（チェック合格 / 起動済み / --wait でループが 0）、2（入力の誤り）、
3（herdr 外）、4（チェック不合格または起動失敗）、6（起動したプロセスが EXIT= を残さず消えた）、
7（--wait のタイムアウト）、130（中断）。--wait ではループ自身の終了コードをそのまま返す。
"""

from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import BinaryIO, Protocol

import tools.herdr_pr_review.cli as _cli
from tools.herdr_pr_review.cli import (
    HERDR_ENV_VAR,
    WORKSPACE_ENV_VAR,
    MakeClient,
    RepoRootError,
    resolve_repo_root,
)
from tools.herdr_pr_review.config import ConfigError, ConfigNotFoundError, load_config, resolve_config_path
from tools.herdr_pr_review.herdr import HerdrError
from tools.herdr_pr_review.herdr_cli import CliHerdrClient
from tools.herdr_pr_review.instructions import TargetError, agent_name_prefix, parse_target, tab_label
from tools.herdr_pr_review.loop_git import GitPrAdapter, PullRequestSnapshot
from tools.herdr_pr_review.loop_models import EffectiveLoopSettings, resolve_loop_settings
from tools.herdr_pr_review.loop_store import LoopStore
from tools.herdr_pr_review.models import PullRequestTarget, ReviewConfig

PROG = "herdr-pr-review-launch"
TAB_ENV_VAR = "HERDR_TAB_ID"
PANE_ENV_VAR = "HERDR_PANE_ID"
EXIT_OK = 0
EXIT_USAGE = 2
EXIT_OUTSIDE_HERDR = 3
EXIT_FAILED = 4
EXIT_ABNORMAL = 6
EXIT_WAIT_TIMEOUT = 7
EXIT_INTERRUPTED = 130

DEFAULT_POLL_INTERVAL_SECONDS = 10.0
DEFAULT_STALL_AFTER_SECONDS = 600.0
DEFAULT_WAIT_TIMEOUT_SECONDS = 4 * 3600.0

SCRIPT_NAME = "run-loop.sh"
LOG_NAME = "herdr-pr-review-loop.log"
PID_NAME = "herdr-pr-review-loop.pid"
RECORD_NAME = "launch.json"

_EXIT_MARKER = re.compile(r"^EXIT=([0-9]+)$", re.MULTILINE)
_RECOVERY_DOC = ".devcontainer/README.md の「owner record の復旧」"
_RECOVERY_SKILL = ".agents/skills/pr-review-fix-loop/SKILL.md の「失敗・中断時の後処理」"


def _resolve_source_root() -> Path:
    return _cli._resolve_source_root()  # pyright: ignore[reportPrivateUsage]


def _resolve_target_root(target: PullRequestTarget, main_root: Path) -> Path:
    return _cli._resolve_target_root(target, main_root)  # pyright: ignore[reportPrivateUsage]


def _validate_main_root(root: Path) -> Path:
    return LoopStore._validate_main_root(root)  # pyright: ignore[reportPrivateUsage]


def _create_agent_tmp_session(main_root: Path, topic: str) -> Path:
    return LoopStore._create_agent_tmp_session(main_root, topic)  # pyright: ignore[reportPrivateUsage]


def _positive_integer(value: str) -> int:
    if re.fullmatch(r"[0-9]+", value) is None or int(value) < 1:
        raise argparse.ArgumentTypeError("正の整数を指定してください")
    return int(value)


@dataclass(frozen=True)
class Check:
    """preflight の 1 項目。ng は起動を止める。warn と skip は止めない。"""

    name: str
    level: str  # "ok" | "warn" | "ng" | "skip"
    detail: str = ""
    action: str = ""


@dataclass
class _Context:
    """preflight で確定した値。起動には検査済みのものだけを使う。"""

    workspace_id: str | None = None
    main_root: Path | None = None
    source_root: Path | None = None
    wrapper: Path | None = None
    target_root: Path | None = None
    config_path: Path | None = None
    config: ReviewConfig | None = None
    settings: EffectiveLoopSettings | None = None
    snapshot: PullRequestSnapshot | None = None


@dataclass(frozen=True)
class LaunchPlan:
    """起動に必要な、preflight で検証済みの値。"""

    target: PullRequestTarget
    main_root: Path
    source_root: Path
    wrapper: Path
    target_root: Path
    config_path: Path
    config: ReviewConfig
    settings: EffectiveLoopSettings
    snapshot: PullRequestSnapshot


@dataclass(frozen=True)
class LaunchSession:
    session_dir: Path
    script: Path
    log: Path
    pid_file: Path


class SpawnedProcess(Protocol):
    pid: int


def lock_key(target: PullRequestTarget) -> str:
    """LoopStore._lock_paths と同じ SHA-256 鍵（作成の副作用を避けるためここで計算する）。"""
    return hashlib.sha256(f"{target.repository.value}#{target.number}".encode()).hexdigest()


def _lock_paths(main_root: Path, target: PullRequestTarget) -> tuple[Path, Path]:
    locks = (main_root / ".git").resolve() / "herdr-pr-review" / "locks"
    return locks / f"{lock_key(target)}.lock", locks / f"{lock_key(target)}.owner.json"


def _pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _find_loop_processes(proc_root: Path, target: PullRequestTarget) -> tuple[tuple[int, str], ...]:
    """同じ PR の動作中ループを proc の cmdline から探す。

    `-m tools.herdr_pr_review` の直後にある最初の非オプション引数を PR 指定として解釈する。
    このランチャー自身（tools.herdr_pr_review.launch）や --max-iterations の値は当たらない。
    """
    found: list[tuple[int, str]] = []
    try:
        entries = sorted(proc_root.iterdir())
    except OSError:
        return ()
    for entry in entries:
        if not entry.name.isdigit() or int(entry.name) == os.getpid():
            continue
        try:
            raw = (entry / "cmdline").read_bytes()
        except OSError:
            continue
        argv = [part.decode("utf-8", "replace") for part in raw.split(b"\0") if part]
        if "tools.herdr_pr_review" not in argv:
            continue
        rest = argv[argv.index("tools.herdr_pr_review") + 1 :]
        if "--loop" not in rest:
            continue
        spec_text = next((item for item in rest if not item.startswith("-")), "")
        if not spec_text:
            continue
        try:
            spec = parse_target(spec_text)
        except TargetError:
            continue
        if spec == target:
            found.append((int(entry.name), " ".join(argv[-6:])))
    return tuple(found)


def _list_worktrees(main_root: Path) -> tuple[tuple[Path, str], ...]:
    """`git worktree list --porcelain` の (path, branch) 一覧。失敗時は例外。"""
    result = subprocess.run(
        ["git", "-C", str(main_root), "worktree", "list", "--porcelain", "-z"],
        check=False,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if result.returncode != 0:
        raise RepoRootError(f"作業ツリーの一覧を取得できません: {main_root}")
    entries: list[tuple[Path, str]] = []
    path: Path | None = None
    branch = ""
    for field in [*result.stdout.split("\0"), ""]:
        if field.startswith("worktree "):
            path = Path(field.removeprefix("worktree "))
            branch = ""
        elif field.startswith("branch "):
            branch = field.removeprefix("branch refs/heads/")
        elif field == "" and path is not None:
            entries.append((path, branch))
            path = None
    return tuple(entries)


def _worktree_state(worktree: Path) -> tuple[bool, str]:
    """(clean か, HEAD の SHA)。取得できない値は空。"""
    status = subprocess.run(
        ["git", "-C", str(worktree), "status", "--porcelain"],
        check=False,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
    )
    head = subprocess.run(
        ["git", "-C", str(worktree), "rev-parse", "HEAD"],
        check=False,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
    )
    clean = status.returncode == 0 and not status.stdout.strip()
    head_sha = head.stdout.strip() if head.returncode == 0 else ""
    return clean, head_sha


def _check_pr_state(context: _Context, target: PullRequestTarget) -> Check:
    if context.target_root is None or context.config is None:
        return Check("PR の状態", "skip", "前提のチェックが失敗したため未実施")
    try:
        snapshot = GitPrAdapter(
            context.target_root,
            verification_timeout_seconds=context.config.review_timeout_seconds,
        ).snapshot(target)
    except Exception as error:  # 個別チェックは preflight 全体を止めない
        return Check("PR の状態", "ng", f"取得できません: {error}", "PR 番号とリポジトリ、gh の認証を確認してください")
    context.snapshot = snapshot
    if snapshot.state != "OPEN":
        return Check("PR の状態", "ng", f"{snapshot.state}（起動できるのは OPEN の PR だけです）")
    return Check("PR の状態", "ok", f"OPEN、head {snapshot.head_sha[:12]}、branch {snapshot.head_branch}")


def _check_owner_record(main_root: Path, target: PullRequestTarget) -> Check:
    _lock_path, owner_path = _lock_paths(main_root, target)
    if not owner_path.exists():
        return Check("owner record", "ok", "なし")
    try:
        owner = json.loads(owner_path.read_text(encoding="utf-8"))
        pid = owner.get("pid")
        session = owner.get("session_dir", "?")
        liveness = f"pid={pid} は停止済み" if isinstance(pid, int) and not _pid_alive(pid) else f"pid={pid} は稼働中"
        detail = f"{owner_path} が残っています（{liveness}、session {session}）"
    except OSError, ValueError:
        detail = f"{owner_path} が残っています（JSON を読めません）"
    return Check(
        "owner record",
        "ng",
        detail,
        f"所有者の停止を確認してから回収してください（{_RECOVERY_DOC}、{_RECOVERY_SKILL}）",
    )


def _check_lock(main_root: Path, target: PullRequestTarget) -> Check:
    lock_path, _owner_path = _lock_paths(main_root, target)
    if not lock_path.exists():
        return Check("排他ロック", "ok", "なし")
    lock_file: BinaryIO | None = None
    try:
        lock_file = lock_path.open("r+b")
        fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return Check(
            "排他ロック",
            "ng",
            f"{lock_path} を保持するプロセスがあります",
            "稼働中のループを確認してください。停止済みなら owner record の回収へ進んでください",
        )
    except OSError as error:
        return Check("排他ロック", "warn", f"確認できません: {error}")
    finally:
        if lock_file is not None:
            try:
                fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)
            except OSError:
                pass
            lock_file.close()
    return Check("排他ロック", "ok", "空き")


def _check_herdr_leftovers(
    make_client: MakeClient | None,
    context: _Context,
    target: PullRequestTarget,
    env: Mapping[str, str],
) -> Check:
    if context.workspace_id is None:
        return Check("Herdr の残存", "skip", "前提のチェックが失敗したため未実施")
    if make_client is None:
        return Check("Herdr の残存", "skip", "herdr client を作れないため未実施")
    try:
        client = make_client(context.workspace_id)
        tabs = client.list_tabs()
        agents = client.list_agents()
    except (HerdrError, ValueError) as error:
        return Check("Herdr の残存", "warn", f"一覧を取得できません: {error}")
    # 呼び出し元自身がいるタブは残存とみなさない（閉じると呼び出し元ごと消える）。
    # -loop 付きタブはループ専用の命名なので、自分のタブでも残存として報告する。
    own_tab = env.get(TAB_ENV_VAR, "")
    own_pane = env.get(PANE_ENV_VAR, "")
    tab_prefix = tab_label(target)
    leftover_tabs = tuple(
        tab
        for tab in tabs
        if (tab.label or "").startswith(f"{tab_prefix}-loop") or (tab.label == tab_prefix and tab.tab_id != own_tab)
    )
    agent_prefix = agent_name_prefix(target)
    leftover_agents = tuple(
        agent for agent in agents if agent.pane_id != own_pane and (agent.name or "").startswith(agent_prefix)
    )
    if not leftover_tabs and not leftover_agents:
        return Check("Herdr の残存", "ok", "なし")
    detail = ", ".join(
        [*(f"タブ {tab.tab_id}（{tab.label}）" for tab in leftover_tabs)]
        + [*(f"エージェント {agent.name}（{agent.pane_id}）" for agent in leftover_agents)]
    )
    return Check(
        "Herdr の残存",
        "ng",
        detail,
        f"残っているタブ・ペインを確認して閉じてから再実行してください（確認手順は {_RECOVERY_SKILL}）",
    )


def _check_branch_worktree(context: _Context) -> Check:
    """対象ブランチを持つ既存 worktree を注意喚起する。ループは専用の一時 worktree を使うため起動は止めない。"""
    if context.main_root is None or context.snapshot is None:
        return Check("対象ブランチの worktree", "skip", "前提のチェックが失敗したため未実施")
    branch = context.snapshot.head_branch
    try:
        worktrees = _list_worktrees(context.main_root)
    except RepoRootError as error:
        return Check("対象ブランチの worktree", "warn", str(error))
    matched = [path for path, branch_name in worktrees if branch_name == branch]
    if not matched:
        return Check("対象ブランチの worktree", "ok", "なし")
    details: list[str] = []
    for path in matched:
        try:
            clean, head_sha = _worktree_state(path)
        except OSError:
            details.append(f"{path}（状態を確認できません）")
            continue
        state = "clean" if clean else "変更あり"
        match = "head 一致" if head_sha == context.snapshot.head_sha else f"head 不一致（{head_sha[:12] or '?'}）"
        details.append(f"{path}（{state}、{match}）")
    return Check(
        "対象ブランチの worktree",
        "warn",
        "、".join(details),
        "ループは専用の一時 worktree を使うため起動はできますが、別作業が残っていないか確認してください",
    )


def _preflight(
    args: argparse.Namespace,
    target: PullRequestTarget,
    *,
    env: Mapping[str, str],
    cwd: Path,
    home: Path,
    make_client: MakeClient | None,
    proc_root: Path,
) -> tuple[list[Check], _Context]:
    checks: list[Check] = []
    context = _Context()

    workspace = env.get(WORKSPACE_ENV_VAR, "")
    if env.get(HERDR_ENV_VAR) != "1" or not workspace.strip():
        checks.append(
            Check(
                "herdr 環境",
                "ng",
                f"{HERDR_ENV_VAR}={env.get(HERDR_ENV_VAR, '')!r}、{WORKSPACE_ENV_VAR}={workspace!r}",
                "herdr のペインの中で実行してください",
            )
        )
    else:
        context.workspace_id = workspace
        checks.append(Check("herdr 環境", "ok", f"{HERDR_ENV_VAR}=1、{WORKSPACE_ENV_VAR}={workspace}"))

    try:
        context.main_root = _validate_main_root(resolve_repo_root(cwd))
        checks.append(Check("親リポジトリ", "ok", str(context.main_root)))
    except Exception as error:  # 個別チェックは preflight 全体を止めない
        checks.append(
            Check(
                "親リポジトリ",
                "ng",
                str(error),
                "親リポジトリ usaturn/maatlog-poc のメインの checkout の中で実行してください",
            )
        )

    try:
        context.source_root = _resolve_source_root()
        wrapper = context.source_root / ".devcontainer" / "herdr-pr-review.bash"
        if not wrapper.is_file() or not os.access(wrapper, os.X_OK):
            raise RepoRootError(f"ループの起動ラッパーがありません: {wrapper}")
        context.wrapper = wrapper
        checks.append(Check("実行元", "ok", str(wrapper)))
    except Exception as error:
        checks.append(
            Check("実行元", "ng", str(error), "親リポジトリの checkout を参照するラッパーから実行してください")
        )

    if context.main_root is None:
        checks.append(Check("対象 checkout", "skip", "前提のチェックが失敗したため未実施"))
    else:
        try:
            context.target_root = _resolve_target_root(target, context.main_root)
            checks.append(Check("対象 checkout", "ok", str(context.target_root)))
        except RepoRootError as error:
            checks.append(
                Check(
                    "対象 checkout",
                    "ng",
                    str(error),
                    "公開リポジトリの PR には登録済み public/ submodule が必要です",
                )
            )

    config_path = cwd / resolve_config_path(env, home=home)
    try:
        context.config_path = config_path
        context.config = load_config(config_path)
        checks.append(Check("個人設定", "ok", str(config_path)))
    except ConfigNotFoundError as error:
        checks.append(
            Check("個人設定", "ng", str(error), "雛形 .devcontainer/herdr-pr-review.toml から作成してください")
        )
    except ConfigError as error:
        checks.append(Check("個人設定", "ng", str(error), "個人設定を直してください"))

    if context.config is None:
        checks.append(Check("ループ設定", "skip", "前提のチェックが失敗したため未実施"))
    else:
        try:
            context.settings = resolve_loop_settings(
                context.config.loop,
                max_iterations=args.max_iterations,
                hold_action=args.hold_action,
            )
            settings = context.settings
            checks.append(
                Check(
                    "ループ設定",
                    "ok",
                    f"max_iterations={settings.max_iterations} ({settings.max_iterations_provenance.value})、"
                    f"hold_action={settings.hold_action} ({settings.hold_action_provenance.value})",
                )
            )
        except (ValueError, ConfigError) as error:
            checks.append(
                Check("ループ設定", "ng", str(error), "--max-iterations / --hold-action の値を確認してください")
            )

    checks.append(_check_pr_state(context, target))

    if context.main_root is None:
        checks.append(Check("owner record", "skip", "前提のチェックが失敗したため未実施"))
        checks.append(Check("排他ロック", "skip", "前提のチェックが失敗したため未実施"))
    else:
        checks.append(_check_owner_record(context.main_root, target))
        checks.append(_check_lock(context.main_root, target))

    leftovers = _find_loop_processes(proc_root, target)
    if leftovers:
        detail = "、".join(f"pid {pid}（{summary}）" for pid, summary in leftovers)
        checks.append(
            Check(
                "残存ループプロセス",
                "ng",
                detail,
                "稼働状況を確認し、停止してから再実行してください",
            )
        )
    else:
        checks.append(Check("残存ループプロセス", "ok", "なし"))

    checks.append(_check_herdr_leftovers(make_client, context, target, env))
    checks.append(_check_branch_worktree(context))
    return checks, context


def _require_plan(context: _Context, target: PullRequestTarget) -> LaunchPlan | None:
    """preflight が全項目を実施した場合だけ起動計画を返す。"""
    if (
        context.main_root is None
        or context.source_root is None
        or context.wrapper is None
        or context.target_root is None
        or context.config_path is None
        or context.config is None
        or context.settings is None
        or context.snapshot is None
    ):
        return None
    return LaunchPlan(
        target=target,
        main_root=context.main_root,
        source_root=context.source_root,
        wrapper=context.wrapper,
        target_root=context.target_root,
        config_path=context.config_path,
        config=context.config,
        settings=context.settings,
        snapshot=context.snapshot,
    )


def _prepare(plan: LaunchPlan, args: argparse.Namespace, factory: Callable[[Path, str], Path]) -> LaunchSession:
    session_dir = factory(plan.main_root, f"herdr-pr-review-{plan.target.number}")
    session = LaunchSession(
        session_dir=session_dir,
        script=session_dir / SCRIPT_NAME,
        log=session_dir / LOG_NAME,
        pid_file=session_dir / PID_NAME,
    )
    inner = [str(plan.wrapper), args.pr, "--loop"]
    if args.max_iterations is not None:
        inner += ["--max-iterations", str(args.max_iterations)]
    if args.hold_action is not None:
        inner += ["--hold-action", args.hold_action]
    script = f"""#!/bin/bash
# {PROG} が生成した起動スクリプト。終了時にログへ EXIT=<code> を記録する。
set -u
echo $$ > {shlex.quote(str(session.pid_file))}
cd {shlex.quote(str(plan.main_root))} || {{ echo "EXIT=90"; exit 90; }}
{shlex.join(inner)}
status=$?
echo "EXIT=${{status}}"
exit "${{status}}"
"""
    session.script.write_text(script, encoding="utf-8")
    session.script.chmod(0o755)
    return session


def _write_record(session: LaunchSession, plan: LaunchPlan, argv: Sequence[str], pid: int) -> None:
    settings = plan.settings
    payload = {
        "schema_version": 1,
        "created_at": datetime.now(UTC).isoformat(),
        "target": {
            "repository": plan.target.repository.value,
            "number": plan.target.number,
        },
        "pid": pid,
        "argv": list(argv),
        "session_dir": str(session.session_dir),
        "log": str(session.log),
        "pid_file": str(session.pid_file),
        "main_root": str(plan.main_root),
        "source_root": str(plan.source_root),
        "wrapper": str(plan.wrapper),
        "config_path": str(plan.config_path),
        "settings": {
            "max_iterations": {
                "value": settings.max_iterations,
                "provenance": settings.max_iterations_provenance.value,
            },
            "hold_action": {
                "value": settings.hold_action,
                "provenance": settings.hold_action_provenance.value,
            },
        },
        "head_sha": plan.snapshot.head_sha,
        "head_branch": plan.snapshot.head_branch,
    }
    descriptor, name = tempfile.mkstemp(prefix=".launch.", suffix=".tmp", dir=session.session_dir)
    temporary = Path(name)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(json.dumps(payload, indent=2, ensure_ascii=False, sort_keys=True).encode("utf-8"))
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, session.session_dir / RECORD_NAME)
    finally:
        temporary.unlink(missing_ok=True)


def _spawn_detached(argv: Sequence[str], *, cwd: Path, log: Path) -> subprocess.Popen[bytes]:
    log.parent.mkdir(parents=True, exist_ok=True)
    handle = log.open("ab", buffering=0)
    try:
        process = subprocess.Popen(
            list(argv),
            stdin=subprocess.DEVNULL,
            stdout=handle,
            stderr=subprocess.STDOUT,
            cwd=cwd,
            close_fds=True,
        )
    finally:
        handle.close()
    return process


def _read_exit_code(log: Path) -> int | None:
    try:
        with log.open("rb") as stream:
            stream.seek(0, os.SEEK_END)
            size = stream.tell()
            stream.seek(max(0, size - 8192))
            tail = stream.read().decode("utf-8", "replace")
    except OSError:
        return None
    matches = _EXIT_MARKER.findall(tail)
    return int(matches[-1]) if matches else None


def _activity_signature(log: Path, agents_root: Path) -> tuple[tuple[int, int] | None, int]:
    """進行の観測値。ループ本体のログは完了まで静かなため、ループが作業する
    `tmp/agents/` 配下（session dir・ledger・results）の最新更新も併せて見る。"""
    try:
        stat_result = log.stat()
        log_signature: tuple[int, int] | None = (stat_result.st_mtime_ns, stat_result.st_size)
    except OSError:
        log_signature = None
    latest = 0
    try:
        for path in agents_root.rglob("*"):
            try:
                latest = max(latest, path.stat().st_mtime_ns)
            except OSError:
                continue
    except OSError:
        pass
    return log_signature, latest


def _wait(
    session: LaunchSession,
    alive: Callable[[], bool],
    pid: int,
    *,
    poll_interval: float,
    stall_after: float,
    timeout: float,
    sleep: Callable[[float], None],
    monotonic: Callable[[], float],
    activity_root: Path,
) -> int:
    start = monotonic()
    last_signature = _activity_signature(session.log, activity_root)
    last_change = start
    stall_reported = False
    while True:
        code = _read_exit_code(session.log)
        if code is not None:
            print(f"EXIT={code}（{session.log}）", flush=True)
            return code
        if not alive():
            print(
                f"EXIT= 行を残さず pid {pid} が停止しました。ログを確認してください: {session.log}",
                flush=True,
            )
            return EXIT_ABNORMAL
        now = monotonic()
        if now - start >= timeout:
            print(
                f"監視がタイムアウトしました（{timeout:.0f} 秒）。対象は稼働中のままです。"
                f"pid {pid}、ログ {session.log}",
                flush=True,
            )
            return EXIT_WAIT_TIMEOUT
        signature = _activity_signature(session.log, activity_root)
        if signature != last_signature:
            last_signature, last_change, stall_reported = signature, now, False
        elif not stall_reported and now - last_change >= stall_after:
            print(
                f"stall 候補: ログと tmp/agents が {stall_after:.0f} 秒以上更新されていません"
                f"（pid {pid} は稼働中。調査してください）",
                flush=True,
            )
            stall_reported = True
        sleep(poll_interval)


def _print_report(checks: list[Check]) -> None:
    markers = {"ok": "[ok]", "warn": "[warn]", "ng": "[NG]", "skip": "[skip]"}
    for check in checks:
        print(f"{markers[check.level]} {check.name}: {check.detail}", flush=True)
        if check.action:
            print(f"     → {check.action}", flush=True)


def _print_launch(session: LaunchSession, plan: LaunchPlan, spawned: SpawnedProcess) -> None:
    settings = plan.settings
    print(f"セッション: {session.session_dir}", flush=True)
    print(f"  起動スクリプト: {session.script}", flush=True)
    print(f"  ログ: {session.log}（終了時に末尾へ EXIT=<code>）", flush=True)
    print(f"  PID ファイル: {session.pid_file}", flush=True)
    print(f"  起動記録: {session.session_dir / RECORD_NAME}", flush=True)
    print(f"起動しました（pid {spawned.pid}、setsid+nohup で切り離し）", flush=True)
    print(
        f"設定: max_iterations={settings.max_iterations} ({settings.max_iterations_provenance.value})、"
        f"hold_action={settings.hold_action} ({settings.hold_action_provenance.value})",
        flush=True,
    )
    print("監視:", flush=True)
    print(f"  終了条件: ログの EXIT=<code> 行、または pid {spawned.pid} の停止", flush=True)
    print(f"  進行: tail -f {session.log}", flush=True)
    print(
        "  stall 判定: ログと tmp/agents の更新が 10 分間隔の確認で 2 回連続不変"
        "（ループ本体のログは完了まで静か。プロセスは止めない）",
        flush=True,
    )
    print(f"回収手順: {_RECOVERY_DOC}、{_RECOVERY_SKILL}", flush=True)


def run(
    argv: Sequence[str],
    *,
    env: Mapping[str, str],
    cwd: Path,
    home: Path,
    make_client: MakeClient | None = None,
    spawn: Callable[..., SpawnedProcess] | None = None,
    session_dir_factory: Callable[[Path, str], Path] | None = None,
    sleep: Callable[[float], None] = time.sleep,
    monotonic: Callable[[], float] = time.monotonic,
    proc_root: Path = Path("/proc"),
) -> int:
    """ランチャーの本体。結果を stdout、エラーを stderr に書き、終了コードを返す。"""
    parser = argparse.ArgumentParser(
        prog=PROG,
        description="herdr-pr-review <PR> --loop の起動前チェック・デタッチ起動・監視を 1 コマンドで行う",
    )
    parser.add_argument("pr", help="PR の指定（番号、#番号、owner/repo#番号、PR の URL）")
    parser.add_argument("--max-iterations", type=_positive_integer, help="実装開始回数の上限")
    parser.add_argument("--hold-action", choices=("skip", "fix"), help="Hold 指摘の扱い")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--check", action="store_true", help="起動前チェックだけを実行して終了する")
    modes.add_argument("--wait", action="store_true", help="起動後、ログの EXIT= かプロセスの停止まで待つ")
    parser.add_argument(
        "--wait-timeout", type=float, default=DEFAULT_WAIT_TIMEOUT_SECONDS, help="--wait の総上限（秒）"
    )
    parser.add_argument(
        "--poll-interval", type=float, default=DEFAULT_POLL_INTERVAL_SECONDS, help="--wait の確認間隔（秒）"
    )
    parser.add_argument(
        "--stall-after", type=float, default=DEFAULT_STALL_AFTER_SECONDS, help="ログ不変を stall とみなす秒数"
    )
    try:
        args = parser.parse_args(list(argv))
    except SystemExit as stop:
        return stop.code if isinstance(stop.code, int) else EXIT_USAGE
    try:
        target = parse_target(args.pr)
    except TargetError as error:
        print(f"{PROG}: {error}", file=sys.stderr, flush=True)
        return EXIT_USAGE
    if env.get(HERDR_ENV_VAR) != "1" or not env.get(WORKSPACE_ENV_VAR, "").strip():
        print(
            f"{PROG}: herdr のペインの中で実行してください（{HERDR_ENV_VAR}=1 ではありません）",
            file=sys.stderr,
            flush=True,
        )
        return EXIT_OUTSIDE_HERDR

    checks, context = _preflight(
        args,
        target,
        env=env,
        cwd=cwd,
        home=home,
        make_client=make_client,
        proc_root=proc_root,
    )
    print(f"{target.repository.value}#{target.number} の起動前チェック", flush=True)
    _print_report(checks)
    problems = [check for check in checks if check.level == "ng"]
    if problems:
        print(f"{len(problems)} 件の問題があるため起動していません", flush=True)
        return EXIT_FAILED
    if args.check:
        print("すべてのチェックを通過しました（--check のため起動していません）", flush=True)
        return EXIT_OK
    plan = _require_plan(context, target)
    if plan is None:
        print(f"{PROG}: 前提のチェックが未実施のため起動していません", file=sys.stderr, flush=True)
        return EXIT_FAILED

    factory = session_dir_factory or _create_agent_tmp_session
    try:
        session = _prepare(plan, args, factory)
    except (OSError, ValueError) as error:
        print(f"{PROG}: セッションを準備できません: {error}", file=sys.stderr, flush=True)
        return EXIT_FAILED
    detached = ["setsid", "nohup", "bash", str(session.script)]
    try:
        spawned = (spawn or _spawn_detached)(detached, cwd=plan.main_root, log=session.log)
    except OSError as error:
        print(f"{PROG}: 起動できません: {error}", file=sys.stderr, flush=True)
        return EXIT_FAILED
    _write_record(session, plan, detached, spawned.pid)
    _print_launch(session, plan, spawned)
    if not args.wait:
        return EXIT_OK
    if isinstance(spawned, subprocess.Popen):

        def alive() -> bool:
            return spawned.poll() is None

    else:

        def alive() -> bool:
            return _pid_alive(spawned.pid)

    return _wait(
        session,
        alive,
        spawned.pid,
        poll_interval=args.poll_interval,
        stall_after=args.stall_after,
        timeout=args.wait_timeout,
        sleep=sleep,
        monotonic=monotonic,
        activity_root=plan.main_root / "tmp" / "agents",
    )


def main(argv: Sequence[str] | None = None) -> int:
    """実際の環境（os.environ・cwd・HOME・herdr・実時間）で run を実行する。"""
    try:
        return run(
            sys.argv[1:] if argv is None else argv,
            env=os.environ,
            cwd=Path.cwd(),
            home=Path.home(),
            make_client=lambda workspace_id: CliHerdrClient(workspace_id=workspace_id),
        )
    except KeyboardInterrupt:
        print(f"{PROG}: 中断しました", file=sys.stderr, flush=True)
        return EXIT_INTERRUPTED


if __name__ == "__main__":
    raise SystemExit(main())
