"""review-fix-planning の role-run が残した worktree を、停止確認済みのものだけ登録解除する。

run_roles.py が書いた roles.json を読み、この run の出力配下にある linked worktree だけを
implement_task.py の remove_attempts で外す。外す前に、どの ref からも辿れない commit は ref に残す。
roles.json・ログ・receiver の記録・出力ディレクトリは消さない。
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from pydantic import ValidationError

ROOT = Path(__file__).resolve().parents[4]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.agent_runner.environ import literal_environ  # noqa: E402
from tools.agent_runner.models import Attempt, BatchResult, Result  # noqa: E402
from tools.agent_runner.worktree_git import retry_any, retry_git  # noqa: E402

ATTEMPT = re.compile(r"attempt-(?P<number>[1-9][0-9]*)")


def load_module(name: str, path: Path) -> Any:
    """既存 helper を必要な時だけ読み、同じ module 名の取り違えを避けるため sys.modules に登録する。"""
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


roles = load_module("planning_role_cleanup_roles", ROOT / ".agents/skills/review-fix-planning/scripts/run_roles.py")
implement = load_module(
    "planning_role_cleanup_implement_task", ROOT / ".agents/skills/issue-to-pr/scripts/implement_task.py"
)
RoleInput = roles.RoleInput
remove_attempts = implement.remove_attempts


class CleanupInputError(ValueError):
    """cleanup_roles 自身の入力の誤り。値・パスを含まない固定の文だけを出す。"""


def git(repository: Path, *arguments: str) -> bytes | None:
    """GIT_* の経路指定を除いた環境で git を呼ぶ。失敗は None。"""
    try:
        result = subprocess.run(
            ["git", "-C", str(repository), *arguments],
            capture_output=True,
            check=False,
            timeout=60,
            env={key: value for key, value in literal_environ().items() if not key.startswith("GIT_")},
        )
    except OSError, ValueError, subprocess.SubprocessError:
        raise CleanupInputError("git cannot be executed") from None
    return result.stdout if result.returncode == 0 else None


def text(output: bytes) -> str:
    return os.fsdecode(output.removesuffix(b"\n"))


def common_dir(repository: Path) -> Path | None:
    output = git(repository, "rev-parse", "--path-format=absolute", "--git-common-dir")
    return Path(text(output)).resolve() if output is not None and output.strip() else None


def registered(repository: Path) -> set[str]:
    env = {key: value for key, value in literal_environ().items() if not key.startswith("GIT_")}

    def _run(remaining: float | None) -> subprocess.CompletedProcess[bytes]:
        return subprocess.run(
            ["git", "-C", str(repository), "worktree", "list", "--porcelain", "-z"],
            capture_output=True,
            check=False,
            timeout=60 if remaining is None else min(60.0, remaining),
            env=env,
        )

    try:
        result = retry_git(_run, retry_any)
    except OSError, ValueError, subprocess.SubprocessError:
        raise CleanupInputError("git cannot be executed") from None
    if result.returncode != 0:
        raise CleanupInputError("registered worktrees cannot be read")
    return {
        os.path.realpath(os.fsdecode(field[len(b"worktree ") :]))
        for field in result.stdout.split(b"\x00")
        if field.startswith(b"worktree ")
    }


def has_symlink(path: Path) -> bool:
    """path 自身と、root から path までの既存の祖先に symlink があるか。"""
    current = Path(path.anchor)
    for part in path.parts[1:]:
        current /= part
        try:
            if current.is_symlink():
                return True
        except OSError:
            raise CleanupInputError("path cannot be inspected") from None
    return False


def checkout_identity(work_dir: Path) -> tuple[Path, bool] | None:
    """work_dir 自身が checkout の root なら (common dir, linked worktree か) を返す。"""
    top_output = git(work_dir, "rev-parse", "--show-toplevel")
    if top_output is None or not top_output.strip():
        return None
    if os.path.realpath(text(top_output)) != os.path.realpath(work_dir):
        return None
    common = common_dir(work_dir)
    git_dir_output = git(work_dir, "rev-parse", "--path-format=absolute", "--git-dir")
    if common is None or git_dir_output is None or not git_dir_output.strip():
        raise CleanupInputError("worktree cannot be inspected")
    git_dir = Path(text(git_dir_output)).resolve()
    return common, git_dir != common


def load_record(run_dir: Path) -> tuple[Any, BatchResult]:
    if not run_dir.is_absolute():
        raise CleanupInputError("run-dir must be absolute")
    if has_symlink(run_dir):
        raise CleanupInputError("run-dir must not contain a symlink")
    if not run_dir.is_dir():
        raise CleanupInputError("run-dir must be a real directory")
    path = run_dir / "roles.json"
    if path.is_symlink() or not path.is_file():
        raise CleanupInputError("roles.json must be a real file in run-dir")
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
        request = RoleInput.model_validate_json(json.dumps(record["request"]))
        batch = BatchResult.model_validate_json(json.dumps(record["batch"]))
    except KeyError, TypeError, ValueError:
        raise CleanupInputError("roles.json is not a record written by run_roles") from None
    if not batch.artifact_dir.is_absolute() or batch.artifact_dir != run_dir:
        raise CleanupInputError("artifact_dir does not match run-dir")
    return request, batch


def validate_worktree(run_dir: Path, result: Result, attempt: Attempt, index: int) -> None:
    """削除の前に、work_dir がこの run のその試行の所有パスかを検査する。"""
    work_dir = attempt.work_dir
    if work_dir is None:
        return
    if not work_dir.is_absolute():
        raise CleanupInputError("attempt work_dir must be absolute")
    if has_symlink(work_dir):
        raise CleanupInputError("attempt work_dir must not contain a symlink")
    expected = (*run_dir.parts, result.request_id, f"attempt-{index}", "worktree")
    if work_dir.parts != expected:
        raise CleanupInputError("attempt work_dir is outside this run's attempt path")
    match = ATTEMPT.fullmatch(work_dir.parts[-2])
    if match is None or int(match.group("number")) != index:
        raise CleanupInputError("attempt work_dir does not match its attempt number")


def cleanup(run_dir: Path) -> dict[str, Any]:
    """停止確認済みの role-run worktree だけを登録解除し、保持したものと理由を返す。"""
    request, batch = load_record(run_dir)
    repository = Path(request.repository)
    owning_common = common_dir(repository)
    if owning_common is None:
        raise CleanupInputError("repository cannot be read with git")
    registered_worktrees = registered(repository)

    retained: list[dict[str, str]] = []
    removable: list[Result] = []
    for result in batch.results:
        attempts: list[Attempt] = []
        for index, attempt in enumerate(result.attempts, 1):
            validate_worktree(run_dir, result, attempt, index)
            work_dir = attempt.work_dir
            if work_dir is None:
                continue
            if not work_dir.exists():
                # 登録が残っている missing worktree は remove_attempts の規則に任せる。
                attempts.append(attempt)
                continue
            identity = checkout_identity(work_dir)
            if identity is None:
                retained.append({"path": str(work_dir), "reason": "not a registered linked worktree"})
                continue
            common, linked = identity
            if common != owning_common:
                raise CleanupInputError("attempt work_dir belongs to another Git repository")
            if not linked or os.path.realpath(work_dir) not in registered_worktrees:
                retained.append({"path": str(work_dir), "reason": "not a registered linked worktree"})
                continue
            attempts.append(attempt)
        removable.append(result.model_copy(update={"attempts": attempts}))

    filtered = batch.model_copy(update={"results": removable})
    cleaned = remove_attempts(repository, filtered, request.revision)
    retained.extend(cleaned.retained)
    return {
        "removed_worktrees": cleaned.removed_worktrees,
        "retained": retained,
        "preserved_commits": [item.model_dump(mode="json") for item in cleaned.preserved_commits],
    }


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(prog="cleanup_roles.py", description=__doc__)
    root.add_argument("--run-dir", type=Path, required=True, help="run_roles.py の絶対出力ディレクトリ")
    return root


def error(reason: str) -> int:
    print(json.dumps({"status": "error", "reason": reason}, ensure_ascii=False))
    return 2


def main(argv: Sequence[str] | None = None) -> int:
    args = parser().parse_args(argv)
    try:
        payload = cleanup(args.run_dir.absolute())
    except CleanupInputError as failure:
        return error(str(failure))
    except ValidationError, OSError, subprocess.SubprocessError:
        return error("cleanup failed")
    print(json.dumps(payload, ensure_ascii=False))
    return 1 if payload["retained"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
