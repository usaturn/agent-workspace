"""review-fix-planning の role-run が残した worktree を、停止確認済みのものだけ登録解除する。
未追跡・ignore の成果が残る worktree は外さない。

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

from tools.agent_runner import liveness  # noqa: E402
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
    """後片付けの前に見つかった入力エラー。従来どおり最初の理由を例外の文にする。"""

    def __init__(self, errors: list[dict[str, str]]) -> None:
        super().__init__(errors[0]["message"])
        self.errors = errors


def input_error(check: str, location: Path, message: str) -> CleanupInputError:
    return CleanupInputError([{"check": check, "location": str(location), "message": message}])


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
        raise input_error("git", repository, "git cannot be executed") from None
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
        raise input_error("git", repository, "git cannot be executed") from None
    if result.returncode != 0:
        raise input_error("git.registrations", repository, "registered worktrees cannot be read")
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
            raise input_error("path", path, "path cannot be inspected") from None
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
        raise input_error("git.worktree", work_dir, "worktree cannot be inspected")
    git_dir = Path(text(git_dir_output)).resolve()
    return common, git_dir != common


def load_record(run_dir: Path) -> tuple[Any, BatchResult]:
    if not run_dir.is_absolute():
        raise input_error("run_dir", run_dir, "run-dir must be absolute")
    if has_symlink(run_dir):
        raise input_error("run_dir", run_dir, "run-dir must not contain a symlink")
    if not run_dir.is_dir():
        raise input_error("run_dir", run_dir, "run-dir must be a real directory")
    path = run_dir / "roles.json"
    if path.is_symlink() or not path.is_file():
        raise input_error("roles.json", run_dir, "roles.json must be a real file in run-dir")
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
        request = RoleInput.model_validate_json(json.dumps(record["request"]))
        batch = BatchResult.model_validate_json(json.dumps(record["batch"]))
    except KeyError, TypeError, ValueError:
        raise input_error("roles.json", run_dir, "roles.json is not a record written by run_roles") from None
    except OSError:
        raise input_error("roles.json", run_dir, "cleanup failed") from None
    if not batch.artifact_dir.is_absolute() or batch.artifact_dir != run_dir:
        raise input_error("run_dir", run_dir, "artifact_dir does not match run-dir")
    return request, batch


def validate_worktree(run_dir: Path, result: Result, attempt: Attempt, index: int) -> None:
    """削除の前に、work_dir がこの run のその試行の所有パスかを検査する。"""
    work_dir = attempt.work_dir
    if work_dir is None:
        return
    if not work_dir.is_absolute():
        raise input_error("attempt.work_dir", work_dir, "attempt work_dir must be absolute")
    if has_symlink(work_dir):
        raise input_error("attempt.work_dir", work_dir, "attempt work_dir must not contain a symlink")
    expected = (*run_dir.parts, result.request_id, f"attempt-{index}", "worktree")
    if work_dir.parts != expected:
        raise input_error("attempt.work_dir", work_dir, "attempt work_dir is outside this run's attempt path")
    match = ATTEMPT.fullmatch(work_dir.parts[-2])
    if match is None or int(match.group("number")) != index:
        raise input_error("attempt.work_dir", work_dir, "attempt work_dir does not match its attempt number")


def removable_worktree(work_dir: Path, owning_common: Path | None, registered_worktrees: set[str]) -> bool:
    if not work_dir.exists():
        # 登録が残っている missing worktree は remove_attempts の規則に任せる。
        return True
    identity = checkout_identity(work_dir)
    if identity is None:
        return False
    common, linked = identity
    if owning_common is not None and common != owning_common:
        raise input_error("attempt.repository", work_dir, "attempt work_dir belongs to another Git repository")
    return linked and os.path.realpath(work_dir) in registered_worktrees


def preflight(run_dir: Path, repository: Path, batch: BatchResult) -> tuple[list[Result], list[dict[str, str]]]:
    errors: list[dict[str, str]] = []
    owning_common = None
    registered_worktrees: set[str] = set()
    try:
        owning_common = common_dir(repository)
        if owning_common is None:
            raise input_error("git.repository", run_dir, "repository cannot be read with git")
        registered_worktrees = registered(repository)
    except CleanupInputError as failure:
        errors.extend({**item, "location": str(run_dir)} for item in failure.errors)
    except OSError, ValueError:
        errors.append({"check": "git.repository", "location": str(run_dir), "message": "cleanup failed"})

    retained: list[dict[str, str]] = []
    removable: list[Result] = []
    for result in batch.results:
        attempts: list[Attempt] = []
        for index, attempt in enumerate(result.attempts, 1):
            work_dir = attempt.work_dir
            if work_dir is None:
                continue
            location = f"{result.request_id}:attempt-{index}"
            try:
                validate_worktree(run_dir, result, attempt, index)
                if removable_worktree(work_dir, owning_common, registered_worktrees):
                    attempts.append(attempt)
                else:
                    retained.append({"path": str(work_dir), "reason": "not a registered linked worktree"})
            except CleanupInputError as failure:
                errors.extend({**item, "location": location} for item in failure.errors)
            except OSError, ValueError:
                errors.append({"check": "attempt.work_dir", "location": location, "message": "cleanup failed"})
        removable.append(result.model_copy(update={"attempts": attempts}))

    if errors:
        raise CleanupInputError(errors)
    return removable, retained


def stop_failure(run_dir: Path, run_id: str) -> str | None:
    try:
        check = liveness.check_stopped(run_dir, launched=True)
    except Exception:
        # 照合できないときは例外の内容を出さず、停止未確認のまま扱う。
        return "could not check whether the run stopped"
    if check.state == "stopped" and check.run_id == run_id:
        return None
    return check.reason or "run_id mismatch"


def rechecked_worktree_failure(work_dir: Path) -> str | None:
    # 通常の worktree remove が見落とす未追跡・ignore の成果も確認する。
    try:
        status = git(
            work_dir,
            "-c",
            "status.showUntrackedFiles=all",
            "status",
            "--porcelain=v1",
            "-z",
            "--untracked-files=all",
            "--ignored=matching",
        )
    except CleanupInputError:
        status = None
    if status is None:
        return "could not check worktree for untracked or ignored files"
    if status:
        return "untracked or ignored files remain"
    return None


def leftover_reason(work_dir: Path) -> str | None:
    """worktree を外す前に、未追跡・ignore の成果が残っていないかを確かめる。本体が無ければ None。"""
    try:
        work_dir.lstat()
    except FileNotFoundError, NotADirectoryError:
        # 本体が無ければ remove_attempts が登録と保全 ref を照合する。
        return None
    except OSError:
        return "could not inspect worktree path"
    return rechecked_worktree_failure(work_dir)


def cleanup(run_dir: Path) -> dict[str, Any]:
    """停止確認済みの role-run worktree だけを登録解除し、保持したものと理由を返す。"""
    request, batch = load_record(run_dir)
    repository = Path(request.repository)
    removable, retained = preflight(run_dir, repository, batch)
    # git worktree remove は ignore されたファイルを消すので、もともと停止確認済みの試行も外す前に確かめる。
    for index, result in enumerate(removable):
        kept: list[Attempt] = []
        for attempt in result.attempts:
            if attempt.stop_confirmed and attempt.work_dir is not None and not attempt.sensitive_paths:
                reason = leftover_reason(attempt.work_dir)
                if reason is not None:
                    retained.append({"path": str(attempt.work_dir), "reason": reason})
                    continue
            kept.append(attempt)
        removable[index] = result.model_copy(update={"attempts": kept})
    stop_reason = None
    if any(not attempt.stop_confirmed for result in batch.results for attempt in result.attempts):
        stop_reason = stop_failure(run_dir, batch.run_id)
        if stop_reason is None:
            for index, result in enumerate(removable):
                attempts: list[Attempt] = []
                for attempt in result.attempts:
                    if attempt.stop_confirmed:
                        attempts.append(attempt)
                        continue
                    work_dir = attempt.work_dir
                    # 秘密の疑いがある試行は remove_attempts が保持し、その理由を報告する。
                    if work_dir is not None and not attempt.sensitive_paths:
                        reason = leftover_reason(work_dir)
                        if reason is not None:
                            retained.append({"path": str(work_dir), "reason": reason})
                            continue
                    attempts.append(attempt.model_copy(update={"stop_confirmed": True}))
                removable[index] = result.model_copy(update={"attempts": attempts})

    filtered = batch.model_copy(update={"results": removable})
    cleaned = remove_attempts(repository, filtered, request.revision)
    for item in cleaned.retained:
        if stop_reason is not None and item["reason"] == "stop not confirmed":
            retained.append({**item, "reason": f"{item['reason']} ({stop_reason})"})
        else:
            retained.append(item)
    preserved_commits: list[dict[str, str]] = [item.model_dump(mode="json") for item in cleaned.preserved_commits]
    payload: dict[str, Any] = {
        "removed_worktrees": cleaned.removed_worktrees,
        "retained": retained,
        "preserved_commits": preserved_commits,
    }
    if retained:
        payload["rejection"] = retained_rejection(run_dir, retained, preserved_commits)
    return payload


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(prog="cleanup_roles.py", description=__doc__)
    root.add_argument("--run-dir", type=Path, required=True, help="run_roles.py の絶対出力ディレクトリ")
    return root


def error(run_dir: Path, failure: CleanupInputError, *, scope: str = "operation") -> int:
    checks = {item["check"] for item in failure.errors}
    preserved: list[dict[str, str]] = []
    operations: list[dict[str, str]] = []
    if "roles.json" in checks:
        preserved.append({"kind": "run_dir", "path": str(run_dir)})
        operations.append(
            {
                "operation": "出力先を消さず、完全パスを報告する",
                "when": "run_roles の記録を確認できないとき",
                "effect": "本来の作業は、この run の結果を標準出力や runner の出力など別の根拠で扱えるかで判断する",
            }
        )
    elif "run_dir" in checks:
        operations.append(
            {
                "operation": "cleanup_roles.py --run-dir <run_roles.py に渡した絶対の --output-dir>",
                "when": "run_roles.py に渡した絶対の --output-dir を確認できたとき",
                "effect": "正しい run-dir で後片付けを実行し直す",
            }
        )
    elif checks <= {"git", "git.repository", "git.registrations", "git.worktree"}:
        operations.append(
            {
                "operation": "同じコマンドを間をおいて 1 回実行し直す",
                "when": "Git を実行できないか、登録を確認できないとき",
                "effect": "後片付けの前に、登録と試行の所有を照合し直す",
            }
        )
    rejection = {
        "scope": scope,
        "target": {"kind": "cleanup_roles", "path": str(run_dir)},
        "errors": failure.errors,
        "preserved": preserved,
        "next_operations": operations,
    }
    print(json.dumps({"status": "error", "reason": str(failure), "rejection": rejection}, ensure_ascii=False))
    return 2


def retained_rejection(
    run_dir: Path, retained: list[dict[str, str]], preserved_commits: list[dict[str, str]]
) -> dict[str, Any]:
    errors: list[dict[str, str]] = []
    preserved: list[dict[str, str]] = []
    for item in retained:
        path = Path(item["path"])
        reason = item["reason"]
        if reason.startswith("registered but missing; its commit was saved to "):
            # ref は message に埋め込まず、preserved に載せる。
            reason = "registered but missing; check the preserved commit ref before removing the registration"
        errors.append({"check": "cleanup.retained", "location": str(path), "message": reason})
        # remove_attempts は停止未確認・秘密の疑いがある場合は試行ディレクトリを報告する。
        worktree = path if path.name == "worktree" else path / "worktree"
        preserved.append({"kind": "worktree", "path": str(worktree)})
    preserved.extend({"kind": "commit", "ref": item["ref"], "commit": item["commit"]} for item in preserved_commits)
    return {
        "scope": "recovery_required",
        "target": {"kind": "cleanup_roles", "path": str(run_dir)},
        "errors": errors,
        "preserved": preserved,
        "next_operations": [
            {
                "operation": "cleanup_roles.py を同じ --run-dir で実行し直す",
                "when": (
                    "停止を待つか確かめ、秘密の疑いを解消し、"
                    "未 commit・未追跡の成果を差分の保存か commit で保全したとき"
                ),
                "effect": "helper が停止を照合し直し、後片付けできるものだけを外す",
            },
            {
                "operation": "本来の作業を続け、残したパスを最終報告に書く",
                "when": "後片付けだけが残り、この run の成果の受け取り（取り込み・accept）が済んでいるとき",
                "effect": "残したものを消さず、後片付けを本来の作業の完了条件にしない",
            },
        ],
    }


def main(argv: Sequence[str] | None = None) -> int:
    args = parser().parse_args(argv)
    run_dir = args.run_dir
    try:
        payload = cleanup(run_dir)
    except CleanupInputError as failure:
        return error(run_dir, failure)
    except ValidationError, OSError, subprocess.SubprocessError:
        # remove_attempts の途中で失敗した可能性があり、変更が無かったとは言えない。
        return error(run_dir, input_error("cleanup", run_dir, "cleanup failed"), scope="recovery_required")
    print(json.dumps(payload, ensure_ascii=False))
    return 1 if payload["retained"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
