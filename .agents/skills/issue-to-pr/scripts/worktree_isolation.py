"""issue-to-pr の isolate: 外部の変更のある feature worktree を残し、採用した SHA から作る worktree で続ける。

Issue #1099 の Spec 5.2。作業ツリー・index・ignore されたファイルには触れず、HEAD の detach
（``update-ref --no-deref``）・branch の移動・保全 ref の作成・新しい worktree の作成・ロックだけを行う。
外部の変更は元の worktree と ``refs/agent-external/`` に残し、取り込みには採用した commit だけを載せる。
Task が新しく追跡するパスと重なる ignore されたファイルもずれとして扱い、
取り込みは ignore されたファイルを上書きしない。
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import subprocess
import sys
import tempfile
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast

ROOT = Path(__file__).resolve().parents[4]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.agent_runner.environ import literal_environ  # noqa: E402
from tools.agent_runner.worktree_git import (  # noqa: E402
    add_guard,
    lock_guard,
    retry_any,
    retry_git,
)

LOCK_REASON = "agent-external: issue-to-pr isolated this worktree"
LOCK_PREFIX = "agent-external:"
_SHA = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")
_ATTEMPTS = 3


@dataclass(frozen=True)
class WorktreeEntry:
    """``git worktree list --porcelain -z`` の 1 登録。branch は ``refs/heads/...`` の完全な名前。

    locked はロックの理由（理由の無いロックは空文字列、ロックが無ければ None）。
    """

    path: Path
    head: str | None
    branch: str | None
    detached: bool
    locked: str | None
    prunable: bool
    bare: bool


class IsolationFailed(Exception):
    """隔離の途中で止めた。作業ツリー・index・ignore されたファイルは変えていない。

    result に status="failed" と、その時点の W の HEAD・branch・ロック、``refs/heads/B`` の先端、作った ref と D、
    失敗した stage を持つ。HEAD の detach と branch の移動は起こり得る（result に記録）。
    """

    def __init__(self, result: dict[str, Any]) -> None:
        super().__init__(str(result.get("reason", "isolation failed")))
        self.result = result


class _StageError(Exception):
    """内部用: 失敗した段と固定の理由。isolate が受け取って IsolationFailed の result を組み立てる。"""

    def __init__(self, stage: int, reason: str) -> None:
        super().__init__(reason)
        self.stage = stage
        self.reason = reason


def _git_env() -> dict[str, str]:
    return {key: value for key, value in literal_environ().items() if not key.startswith("GIT_")}


def _git(cwd: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[bytes]:
    """GIT_* の経路指定を除いた環境で git を呼ぶ（implement_task.py と同じ）。"""
    return subprocess.run(
        ["git", "-C", str(cwd), *args],
        capture_output=True,
        check=check,
        timeout=60,
        env=_git_env(),
    )


def _text(output: bytes) -> str:
    return os.fsdecode(output.rstrip(b"\n"))


def _encodable(text: str) -> bool:
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def display_name(text: str) -> str:
    """UTF-8 で書けない名前を報告用に変換する。パスや branch の照合には使わない。"""
    if _encodable(text):
        return text
    try:
        return os.fsencode(text).decode("utf-8", "backslashreplace")
    except UnicodeEncodeError:
        return text.encode("utf-8", "backslashreplace").decode("utf-8")


def _displayable(value: object) -> Any:
    if isinstance(value, str):
        return display_name(value)
    if isinstance(value, dict):
        return {_displayable(key): _displayable(item) for key, item in cast(dict[object, object], value).items()}
    if isinstance(value, (list, tuple)):
        return [_displayable(item) for item in cast(Sequence[object], value)]
    return value


def check_branch(branch: str) -> None:
    """UTF-8 で書けないか、``git check-ref-format --branch`` に通らない branch 名は ValueError。"""
    if (
        not branch
        or not _encodable(branch)
        or branch.startswith("-")
        or "\x00" in branch
        or any(character.isspace() for character in branch)
    ):
        raise ValueError("branch must be a valid branch name")
    try:
        result = subprocess.run(
            ["git", "check-ref-format", "--branch", branch],
            capture_output=True,
            check=False,
            timeout=60,
            env=_git_env(),
        )
    except OSError, subprocess.SubprocessError:
        raise ValueError("branch must be a valid branch name") from None
    if result.returncode != 0:
        raise ValueError("branch must be a valid branch name")


def list_worktrees(git_root: Path) -> list[WorktreeEntry]:
    """``git worktree list --porcelain -z`` を NUL 区切りで読む（改行を含むパス・ロックの理由を正しく扱う）。"""
    env = _git_env()
    result = retry_git(
        lambda remaining: subprocess.run(
            ["git", "-C", str(git_root), "worktree", "list", "--porcelain", "-z"],
            capture_output=True,
            check=False,
            timeout=60 if remaining is None else min(60.0, remaining),
            env=env,
        ),
        retry_any,
    )
    result.check_returncode()
    raw = result.stdout
    entries: list[WorktreeEntry] = []
    for record in raw.split(b"\x00\x00"):
        path: Path | None = None
        head: str | None = None
        branch: str | None = None
        detached = bare = prunable = False
        locked: str | None = None
        for field in record.split(b"\x00"):
            if not field:
                continue
            key, _, value = field.partition(b" ")
            name = os.fsdecode(key)
            text = os.fsdecode(value)
            if name == "worktree":
                path = Path(text)
            elif name == "HEAD":
                head = text
            elif name == "branch":
                branch = text
            elif name == "detached":
                detached = True
            elif name == "bare":
                bare = True
            elif name == "prunable":
                prunable = True
            elif name == "locked":
                locked = text
        if path is not None:
            entries.append(
                WorktreeEntry(
                    path=path, head=head, branch=branch, detached=detached, locked=locked, prunable=prunable, bare=bare
                )
            )
    return entries


def _head(cwd: Path) -> str:
    return _text(_git(cwd, "rev-parse", "--verify", "HEAD").stdout)


def _symbolic_ref(cwd: Path) -> str | None:
    result = _git(cwd, "symbolic-ref", "-q", "HEAD", check=False)
    if result.returncode == 0:
        return _text(result.stdout)
    if result.returncode == 1:
        return None
    raise subprocess.CalledProcessError(result.returncode, "git symbolic-ref")


def _status_raw(cwd: Path) -> bytes:
    return _git(
        cwd, "--no-optional-locks", "status", "--porcelain=v1", "-z", "--untracked-files=all", "--no-renames"
    ).stdout


def _status_paths(cwd: Path) -> list[str]:
    return sorted(os.fsdecode(entry[3:]) for entry in _status_raw(cwd).split(b"\x00") if entry)


def ignored_overlap(worktree: Path, added_paths: Sequence[str]) -> list[str]:
    """Task が新しく追跡するパス（ファイル・親パス・ディレクトリ）と重なる ignore された未追跡パスを返す。"""
    if not added_paths:
        return []
    added_set = set(added_paths)
    ancestors: set[str] = set()
    for path in added_set:
        parts = path.split("/")
        for index in range(1, len(parts)):
            ancestor = "/".join(parts[:index])
            candidate = worktree / ancestor
            if os.path.lexists(candidate) and (os.path.islink(candidate) or not os.path.isdir(candidate)):
                ancestors.add(ancestor)
    specs = sorted(added_set | ancestors)
    output = _git(
        worktree,
        "ls-files",
        "--others",
        "--ignored",
        "--exclude-standard",
        "-z",
        "--",
        *[f":(literal){path}" for path in specs],
    ).stdout
    matched: set[str] = set()
    for raw in output.split(b"\x00"):
        if not raw:
            continue
        found = os.fsdecode(raw)
        if found in added_set or found in ancestors or any(found.startswith(path + "/") for path in added_set):
            matched.add(found)
    return sorted(matched)


def _ref_tip(git_root: Path, ref: str) -> str | None:
    result = _git(git_root, "rev-parse", "--verify", "--quiet", ref, check=False)
    if result.returncode == 0:
        return _text(result.stdout)
    if result.returncode == 1:
        return None
    raise subprocess.CalledProcessError(result.returncode, "git rev-parse")


def _default_branch(git_root: Path) -> str:
    result = _git(git_root, "symbolic-ref", "-q", "--short", "refs/remotes/origin/HEAD", check=False)
    if result.returncode == 0:
        name = _text(result.stdout)
        if name.startswith("origin/"):
            return name[len("origin/") :]
    return "main"


def _is_ancestor(git_root: Path, ancestor: str, commit: str) -> bool:
    result = _git(git_root, "merge-base", "--is-ancestor", ancestor, commit, check=False)
    if result.returncode not in {0, 1}:
        raise subprocess.CalledProcessError(result.returncode, "git merge-base")
    return result.returncode == 0


def _check_checkout(worktree: Path, git_root: Path, entries: list[WorktreeEntry]) -> WorktreeEntry | None:
    """Spec 5.2 の 0。登録された linked worktree の root なら entry、回収済み（登録もパスも無い）なら None。

    main worktree・登録された clone の root・ほかのリポジトリの checkout・worktree の subdirectory・
    登録の無い既存のパス・prunable の登録は、何も動かさずに _StageError(0) にする。
    """
    target = os.path.realpath(worktree)
    entry = next((item for item in entries if os.path.realpath(item.path) == target), None)
    if entry is None:
        if worktree.exists() or worktree.is_symlink():
            raise _StageError(0, "worktree path exists but is not a registered worktree")
        return None
    if entry.prunable:
        raise _StageError(0, "worktree registration is prunable; resolve it by hand")
    if entry.bare or not worktree.is_dir():
        raise _StageError(0, "worktree is not a readable checkout")
    try:
        top = os.path.realpath(_text(_git(worktree, "rev-parse", "--show-toplevel").stdout))
        git_dir = Path(_text(_git(worktree, "rev-parse", "--path-format=absolute", "--git-dir").stdout)).resolve()
        common = Path(
            _text(_git(worktree, "rev-parse", "--path-format=absolute", "--git-common-dir").stdout)
        ).resolve()
        root_common = Path(
            _text(_git(git_root, "rev-parse", "--path-format=absolute", "--git-common-dir").stdout)
        ).resolve()
    except OSError, subprocess.SubprocessError:
        raise _StageError(0, "worktree is not a readable git checkout") from None
    if top != target or git_dir == common or common != root_common:
        raise _StageError(0, "worktree must be the root of a linked worktree of the same repository")
    return entry


def _reusable_destination(worktree: Path, adopted: str, branch: str, entry: WorktreeEntry) -> bool:
    """前の隔離の試みで作った D を使い直せるか（Spec 5.2 の 3）。条件に合わなければ使い直さない。"""
    if not _encodable(str(entry.path)) or os.path.realpath(entry.path.parent) != os.path.realpath(worktree.parent):
        return False
    prefix = f"{worktree.name}-"
    if not entry.path.name.startswith(prefix):
        return False
    suffix = entry.path.name[len(prefix) :]
    if not suffix.isdigit() or int(suffix) < 2 or entry.path.name != f"{worktree.name}-{int(suffix)}":
        return False
    if entry.head != adopted or entry.branch != f"refs/heads/{branch}":
        return False
    if entry.locked is not None or entry.prunable or entry.bare or entry.detached or not entry.path.is_dir():
        return False
    try:
        return not _status_paths(entry.path)
    except OSError, subprocess.SubprocessError:
        return False


def _next_destination(worktree: Path, entries: list[WorktreeEntry]) -> Path:
    """W と同じ親ディレクトリに、まだ無い最小の ``<W の名前>-<k>``（k は 2 から）を選ぶ。"""
    registered = {os.path.realpath(item.path) for item in entries}
    k = 2
    while True:
        candidate = worktree.parent / f"{worktree.name}-{k}"
        if not candidate.exists() and not candidate.is_symlink() and os.path.realpath(candidate) not in registered:
            return candidate
        k += 1


def _commits_with_paths(git_root: Path, adopted: str, tip: str | None) -> list[dict[str, Any]]:
    if tip is None or tip == adopted:
        return []
    output = _git(git_root, "rev-list", f"{adopted}..{tip}").stdout
    commits: list[dict[str, Any]] = []
    for line in output.split():
        commit = os.fsdecode(line)
        paths = _git(git_root, "diff-tree", "--no-commit-id", "--name-only", "--no-renames", "-z", "-r", commit).stdout
        commits.append({"commit": commit, "paths": sorted(os.fsdecode(p) for p in paths.split(b"\x00") if p)})
    return commits


def _external_commits(
    git_root: Path, adopted: str, tip: str | None, head_obs: str | None
) -> tuple[dict[str, list[dict[str, Any]]] | None, bool]:
    """A..T・A..H の commit と変更したパス。A が祖先でなければ null と diverged=True（先端は ref に残る）。"""
    for commit in (tip, head_obs):
        if commit is not None and commit != adopted and not _is_ancestor(git_root, adopted, commit):
            return None, True
    return {
        "branch": _commits_with_paths(git_root, adopted, tip),
        "head": _commits_with_paths(git_root, adopted, head_obs),
    }, False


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


def _save_isolation(session: Path, result: dict[str, Any]) -> None:
    n = 1
    while (session / f"isolation-{n}.json").exists() or (session / f"isolation-{n}.json").is_symlink():
        n += 1
    _write_json_atomic(session / f"isolation-{n}.json", result)


def _read_plan(path: Path) -> dict[str, Any]:
    try:
        data: object = json.loads(path.read_text(encoding="utf-8"))
    except OSError, ValueError:
        raise _StageError(10, "plan.json could not be read") from None
    if not isinstance(data, dict):
        raise _StageError(10, "plan.json is not an object")
    return cast(dict[str, Any], data)


def _rewrite_plans(session: Path, worktree: Path, destination: Path) -> None:
    """Spec 5.2 の 10。同じ Issue の実装セッションの plan.json の worktree だけを D に書き換える。"""
    plan_path = session / "plan.json"
    if not plan_path.is_file():
        return
    plan = _read_plan(plan_path)
    issue = plan.get("issue")
    repository = plan.get("repository")
    if issue is None or repository is None:
        return
    target = os.path.realpath(worktree)
    rewrites: list[tuple[Path, dict[str, Any]]] = []
    for sibling in sorted(session.parent.glob(f"issue-{issue}-implement.*")):
        sibling_plan = sibling / "plan.json"
        if not sibling_plan.is_file():
            continue
        data = _read_plan(sibling_plan)
        if data.get("repository") != repository or data.get("issue") != issue:
            continue
        current = data.get("worktree")
        if not isinstance(current, str):
            continue
        try:
            if os.path.realpath(current) != target:
                continue
        except UnicodeEncodeError:
            # ファイルシステムで表現できないパスは W を指さない。
            continue
        data["worktree"] = str(destination)
        rewrites.append((sibling_plan, data))
    if any(not _encodable(json.dumps(data, ensure_ascii=False, indent=2)) for _, data in rewrites):
        raise _StageError(10, "plan.json could not be written")
    for sibling_plan, data in rewrites:
        _write_json_atomic(sibling_plan, data)


def _failure_result(
    stage: int,
    reason: str,
    worktree: Path,
    adopted: str,
    branch: str,
    git_root: Path,
    removed: bool,
    refs: dict[str, str],
    new_worktree: Path | None,
) -> dict[str, Any]:
    """status="failed" を持つ失敗の結果。失敗の時点の W の HEAD・branch・ロック、refs/heads/B の先端、
    作った ref と D、失敗した段。

    ずれ無しの成功（isolated=False）と、isolated と worktree だけを読む呼び出し側でも区別できる。
    """
    head_obs: str | None = None
    branch_obs: str | None = None
    locked: str | None = None
    if not removed and worktree.is_dir():
        with contextlib.suppress(OSError, subprocess.SubprocessError):
            head_obs = _head(worktree)
        with contextlib.suppress(OSError, subprocess.SubprocessError):
            branch_obs = _symbolic_ref(worktree)
        with contextlib.suppress(OSError, subprocess.SubprocessError):
            entry = next(
                (
                    item
                    for item in list_worktrees(git_root)
                    if os.path.realpath(item.path) == os.path.realpath(worktree)
                ),
                None,
            )
            locked = entry.locked if entry is not None else None
    tip: str | None = None
    with contextlib.suppress(OSError, subprocess.SubprocessError):
        tip = _ref_tip(git_root, f"refs/heads/{branch}")
    return _displayable(
        {
            "status": "failed",
            "isolated": False,
            "stage": stage,
            "reason": reason,
            "worktree": str(worktree),
            "adopted": adopted,
            "branch": branch,
            "previous_head": head_obs,
            "previous_branch": branch_obs,
            "previous_locked": locked,
            "branch_tip": tip,
            "refs": refs,
            "new_worktree": str(new_worktree) if new_worktree is not None else None,
        }
    )


def _lock_worktree(git_root: Path, worktree: Path) -> None:
    env = _git_env()
    result = retry_git(
        lambda _remaining: subprocess.run(
            ["git", "-C", str(git_root), "worktree", "lock", "--reason", LOCK_REASON, "--", str(worktree)],
            capture_output=True,
            check=False,
            timeout=60,
            env=env,
        ),
        lock_guard(git_root, worktree, env=env),
    )
    result.check_returncode()


def isolate(
    worktree: Path,
    adopted: str,
    branch: str,
    git_root: Path,
    *,
    task_paths: Sequence[str] | None = None,
    added_paths: Sequence[str] | None = None,
    implement_session: Path | None = None,
) -> dict[str, Any]:
    """Spec 5.2 の 0〜10。ずれが無ければ ``{"isolated": False, ...}``、隔離すれば 9 の項目を持つ dict。

    ``added_paths`` を渡すと、Task が新しく追跡するパスと重なる ignore されたファイルもずれとして扱う。
    失敗は IsolationFailed（.result に status="failed" と失敗の段落の項目と stage）。
    入力の誤り（SHA の形・branch 名）は ValueError。
    作業ツリー・index・ignore されたファイルには触れない。HEAD の detach は ``update-ref --no-deref`` だけ。
    """
    if _SHA.fullmatch(adopted) is None:
        raise ValueError("adopted must be a full lowercase commit hash")
    check_branch(branch)
    refs: dict[str, str] = {}
    new_worktree: Path | None = None
    removed = False
    stage = 0
    try:
        if not _encodable(str(worktree)):
            raise _StageError(0, "worktree path cannot be written as UTF-8")
        entries = list_worktrees(git_root)
        entry = _check_checkout(worktree, git_root, entries)
        removed = entry is None
        # 既定の branch の拒否は、ずれの判定（2）より前。ずれが無い経路でも既定の branch は動かさない
        if branch == _default_branch(git_root):
            raise _StageError(3, "branch is the default branch")
        ref_name = f"refs/heads/{branch}"
        reused: Path | None = None
        preserved_branch: set[str] = set()
        preserved_head: set[str] = set()
        head_obs: str | None = None
        branch_obs: str | None = None
        dirty: list[str] = []
        ignored: list[str] = []
        status_raw = b""
        tip: str | None = None
        zero = "0" * len(adopted)
        for attempt in range(_ATTEMPTS):
            if attempt:
                entries = list_worktrees(git_root)
            stage = 1
            # 1 観測（W が回収されていれば T だけ）
            if removed:
                head_obs = branch_obs = None
                dirty = []
                ignored = []
            else:
                head_obs = _head(worktree)
                branch_obs = _symbolic_ref(worktree)
                status_raw = _status_raw(worktree)
                dirty = sorted(os.fsdecode(entry[3:]) for entry in status_raw.split(b"\x00") if entry)
                ignored = ignored_overlap(worktree, added_paths) if added_paths is not None else []
            tip = _ref_tip(git_root, ref_name)
            # 2 ずれの判定
            if not removed and head_obs == adopted and branch_obs == ref_name and not dirty and not ignored:
                return {"isolated": False, "worktree": str(worktree), "adopted": adopted}
            stage = 3
            # 3 安全の確認（何かを動かす前。既定の branch の拒否は 0 の直後に済み）
            current = next(
                (item for item in entries if os.path.realpath(item.path) == os.path.realpath(worktree)), None
            )
            reused = None
            for item in entries:
                if os.path.realpath(item.path) == os.path.realpath(worktree) or item.branch != ref_name:
                    continue
                if _reusable_destination(worktree, adopted, branch, item):
                    reused = item.path
                else:
                    raise _StageError(3, "branch is checked out in another worktree")
            if current is not None and current.locked is not None and not current.locked.startswith(LOCK_PREFIX):
                raise _StageError(3, "worktree is locked for another reason")
            resolved = _git(git_root, "rev-parse", "--verify", "--quiet", f"{adopted}^{{commit}}", check=False)
            if resolved.returncode != 0:
                raise _StageError(3, "adopted revision does not resolve to a commit")
            stage = 4
            # 4 保全（作成専用の ref。push しない）
            prefix = f"refs/agent-external/{uuid.uuid4()}"
            if tip is not None and tip != adopted and tip not in preserved_branch:
                ref = f"{prefix}/branch"
                _git(git_root, "update-ref", ref, tip, zero)
                refs[ref] = tip
                preserved_branch.add(tip)
            if head_obs is not None and head_obs != adopted and head_obs != tip and head_obs not in preserved_head:
                ref = f"{prefix}/head"
                _git(git_root, "update-ref", ref, head_obs, zero)
                refs[ref] = head_obs
                preserved_head.add(head_obs)
            stage = 5
            # 5 W を空ける（Bw == B のときだけ detached にする。作業ツリー・index には触れない）
            if not removed and branch_obs == ref_name:
                assert head_obs is not None
                # 観測した HEAD を旧値の条件に渡す。観測の後に外部の commit があれば、黙って戻さずに拒否する
                detached = _git(worktree, "update-ref", "--no-deref", "HEAD", head_obs, head_obs, check=False)
                if detached.returncode != 0:
                    raise _StageError(5, "worktree HEAD moved before detaching")
                if _head(worktree) != head_obs or _status_raw(worktree) != status_raw:
                    raise _StageError(5, "worktree HEAD or status changed while detaching")
            stage = 6
            # 6 branch を A へ（観測した先端を条件に。拒否されたら 1 からやり直す）
            moved = _git(git_root, "update-ref", ref_name, adopted, tip if tip is not None else zero, check=False)
            if moved.returncode == 0:
                break
        else:
            raise _StageError(6, "branch tip kept moving during isolation")
        # 6 新しい worktree D（使い直す D があれば新しく作らない）
        if reused is not None:
            new_worktree = reused
        else:
            new_worktree = _next_destination(worktree, entries)
            env = _git_env()
            add_result = retry_git(
                lambda _remaining: subprocess.run(
                    ["git", "-C", str(git_root), "worktree", "add", "--", str(new_worktree), branch],
                    capture_output=True,
                    check=False,
                    timeout=60,
                    env=env,
                ),
                add_guard(git_root, new_worktree, env=env),
            )
            add_result.check_returncode()
        stage = 7
        # 7 W を残す（agent-external: 以外のロックは 3 で拒否済み。既に agent-external: なら変えない）
        locked = False
        if current is not None and current.locked is None:
            _lock_worktree(git_root, worktree)
            locked = True
        stage = 8
        # 8 確認
        if _head(new_worktree) != adopted or _symbolic_ref(new_worktree) != ref_name or _status_paths(new_worktree):
            raise _StageError(8, "the new worktree is not clean at the adopted revision on the branch")
        # 9 結果
        external, diverged = _external_commits(git_root, adopted, tip, head_obs)
        overlap: list[str] | None = None
        if task_paths is not None:
            external_paths: set[str] = set()
            if external is not None:
                for group in external.values():
                    for item in group:
                        external_paths.update(item["paths"])
            overlap = sorted((set(task_paths) & (set(dirty) | external_paths)) | set(ignored))
        elif ignored:
            overlap = sorted(ignored)
        result: dict[str, Any] = {
            "isolated": True,
            "worktree": str(new_worktree),
            "previous_worktree": str(worktree),
            "previous_removed": removed,
            "adopted": adopted,
            "branch": branch,
            "previous_head": head_obs,
            "previous_branch": display_name(branch_obs) if branch_obs is not None else None,
            "branch_tip": tip,
            "external_commits": (
                {
                    group: [{**item, "paths": [display_name(path) for path in item["paths"]]} for item in commits]
                    for group, commits in external.items()
                }
                if external is not None
                else None
            ),
            "diverged": diverged,
            "dirty_paths": [display_name(path) for path in dirty],
            "overlapping_paths": [display_name(path) for path in overlap] if overlap is not None else None,
            "refs": refs,
            "locked": locked,
        }
        stage = 10
        # 10 実装セッションの記録と plan.json の worktree の書き換え
        if implement_session is not None:
            _save_isolation(implement_session, result)
            _rewrite_plans(implement_session, worktree, new_worktree)
        return result
    except _StageError as error:
        failure = _failure_result(
            error.stage, error.reason, worktree, adopted, branch, git_root, removed, refs, new_worktree
        )
        if implement_session is not None:
            with contextlib.suppress(OSError):
                _save_isolation(implement_session, failure)
        raise IsolationFailed(failure) from None
    except OSError, subprocess.SubprocessError:
        failure = _failure_result(
            stage,
            "git or filesystem operation failed",
            worktree,
            adopted,
            branch,
            git_root,
            removed,
            refs,
            new_worktree,
        )
        if implement_session is not None:
            with contextlib.suppress(OSError):
                _save_isolation(implement_session, failure)
        raise IsolationFailed(failure) from None
