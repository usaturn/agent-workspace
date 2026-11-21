"""制作用の studio worktree を作り、ResoLoop の実行前に所有 state を確認する。Issue #1199。"""

from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
import uuid
from collections.abc import Generator, Sequence
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal, Never, TypedDict, cast

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from tools.workspace import Registry, WorkspaceError, load_registry, which  # noqa: E402

LOCK_REASON_PREFIX = "agent-studio:"
RECORD_NAME = "agent-studio.json"
LEDGER_NAME = "agent-studio-state.json"
LOCKFILE_NAME = "agent-studio.lock"
STAMP_RELATIVE = Path(".resoloop/agent-studio-owner.json")
EXCLUDE_LINE = f"/{STAMP_RELATIVE.as_posix()}"
KEY_PATTERN = re.compile(r"[A-Za-z0-9]([A-Za-z0-9._-]*[A-Za-z0-9])?")


class StudioError(Exception):
    """安全に進められない（終了コード 1）。"""


class UsageError(Exception):
    """引数が不正（終了コード 2）。"""


def _git(cwd: Path, *args: str) -> str:
    try:
        result = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, errors="replace")
    except OSError as exc:
        raise StudioError(f"git を起動できない: {exc}") from exc
    if result.returncode:
        raise StudioError(f"git {' '.join(args)} に失敗した（{cwd}）: {result.stderr.strip()}")
    return result.stdout.rstrip("\n")


def _git_dir(path: Path, flag: str) -> Path:
    return Path(_git(path, "rev-parse", "--path-format=absolute", flag)).resolve()


def _lock_reason(repository: str) -> str:
    return f"{LOCK_REASON_PREFIX} {repository}"


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _json_text(data: object) -> str:
    return json.dumps(data, ensure_ascii=False) + "\n"


def _atomic_json(path: Path, data: object) -> None:
    with tempfile.NamedTemporaryFile(dir=path.parent, mode="w", encoding="utf-8", delete_on_close=False) as tmp:
        tmp.write(_json_text(data))
        tmp.close()
        os.replace(tmp.name, path)


def _occupied(path: Path) -> bool:
    # 壊れた symlink も「既に何かある」と扱う。
    try:
        path.lstat()
    except FileNotFoundError:
        return False
    return True


def _worktree_records(clone: Path) -> list[list[str]]:
    return [
        record.split("\0") for record in _git(clone, "worktree", "list", "--porcelain", "-z").split("\0\0") if record
    ]


def _require_free_branch(clone: Path, branch: str) -> None:
    ref = f"refs/heads/{branch}"
    if ref in _git(clone, "for-each-ref", "--format=%(refname)", ref).splitlines():
        raise StudioError(f"branch が既にある: {branch}")


def _exclude_stamp(common_dir: Path) -> None:
    path = common_dir / "info" / "exclude"
    path.parent.mkdir(parents=True, exist_ok=True)
    # Git の exclude に UTF-8 以外のパターンがあっても、そのまま残す。
    line = EXCLUDE_LINE.encode("ascii")
    with path.open("a+b") as file:
        file.seek(0)
        original = file.read()
        if line not in original.splitlines():
            file.write((b"\n" if original and not original.endswith(b"\n") else b"") + line + b"\n")


def make_studio_worktree(clone: Path, path: Path, branch: str, *, repository: str, project: str) -> Path:
    """origin/main から worktree を作り、ロックと記録を付ける。fetch は呼び出し元で行う。"""
    reserved = added = locked = False
    try:
        if _occupied(path):
            raise StudioError(f"置き場所が既に使われている: {path}")
        path = path.resolve()
        worktree_field = f"worktree {path}"
        if any(worktree_field in record for record in _worktree_records(clone)):
            raise StudioError(f"置き場所の worktree が既に登録されている: {path}")
        _require_free_branch(clone, branch)
        # 同じ場所への作成が重なっても、失敗した側がもう一方の作業を片付けないようにする。
        path.mkdir(parents=True, exist_ok=False)
        reserved = True
        try:
            _git(clone, "worktree", "add", "-b", branch, str(path), "origin/main")
        except StudioError:
            # post-checkout hook などが失敗すると、add が失敗しても登録が残る。
            branch_field = f"branch refs/heads/{branch}"
            added = any(worktree_field in record and branch_field in record for record in _worktree_records(clone))
            raise
        added = True
        _git(clone, "worktree", "lock", "--reason", _lock_reason(repository), str(path))
        locked = True
        _atomic_json(
            _git_dir(path, "--git-dir") / RECORD_NAME,
            {
                "schema_version": 1,
                "repository": repository,
                "project": project,
                "worktree": str(path),
                "id": str(uuid.uuid4()),
                "created_at": _now(),
            },
        )
        _exclude_stamp(_git_dir(path, "--git-common-dir"))
    except (StudioError, OSError) as exc:
        failures: list[str] = []
        if added:
            steps: list[tuple[str, ...]] = [
                ("worktree", "remove", "--force", str(path)),
                ("branch", "-D", "--", branch),
            ]
            if locked:
                steps.insert(0, ("worktree", "unlock", str(path)))
            for step in steps:
                try:
                    _git(clone, *step)
                except StudioError as cleanup_error:
                    failures.append(str(cleanup_error))
        elif reserved:
            try:
                path.rmdir()
            except FileNotFoundError:
                pass
            except OSError as cleanup_error:
                failures.append(str(cleanup_error))
        details = f"; 後片付けに失敗: {'; '.join(failures)}" if failures else ""
        raise StudioError(f"{exc}{details}") from exc
    return path


def create(registry: Registry, name: str, branch: str) -> dict[str, object]:
    entry = registry.find_name(name)
    if entry is None or entry.kind != "project":
        raise StudioError(f"登録されたプロジェクトではない: {name}")
    clone = entry.path.resolve()
    located = which(registry, clone)
    if located.entry.repo != entry.repo or located.checkout != clone:
        raise StudioError(f"登録先の clone と一致しない: {clone}")
    common_dir = _git_dir(clone, "--git-common-dir")
    if _git_dir(clone, "--git-dir") != common_dir:
        raise StudioError(f"登録された clone が linked worktree になっている: {clone}")
    if not branch.startswith("studio/"):
        raise UsageError("branch の先頭は studio/ にする")
    try:
        _git(clone, "check-ref-format", f"refs/heads/{branch}")
    except StudioError as exc:
        raise UsageError(f"branch 名が不正: {branch}") from exc
    workspace = next(entry for entry in registry.entries if entry.kind == "workspace")
    path = workspace.path / ".claude" / "worktrees" / f"studio-{name}"
    if _occupied(path):
        raise StudioError(f"置き場所が既に使われている: {path}")
    records = _worktree_records(clone)
    if any(item.startswith(f"locked {LOCK_REASON_PREFIX}") for record in records for item in record):
        raise StudioError(f"{entry.repo} に studio worktree のロックが既にある")
    # 本体の無い登録やロックを外した登録も、共通 git dir から記録を探す。
    registrations = common_dir / "worktrees"
    if _occupied(registrations) and any(_occupied(directory / RECORD_NAME) for directory in registrations.iterdir()):
        raise StudioError(f"{entry.repo} に studio worktree の記録が既にある")
    _require_free_branch(clone, branch)
    _git(clone, "fetch", "origin", "main")
    path = make_studio_worktree(clone, path, branch, repository=entry.repo, project=name)
    return {"status": "ok", "worktree": str(path), "branch": branch, "repository": entry.repo}


State = Literal["initial", "running", "recorded"]


StateEntry = TypedDict(
    "StateEntry",
    {"status": State, "from": Literal["initial", "recorded"] | None, "sha256": str | None, "updated_at": str},
)
type Ledger = dict[str, StateEntry]


@dataclass(slots=True)
class Report:
    worktree: Path
    ownership: str | None = None
    state: State | None = None
    reasons: list[str] = field(default_factory=list[str])
    exit_code: int | None = None

    def output(self, *, run: bool) -> dict[str, object]:
        result: dict[str, object] = {
            "status": "stop" if self.reasons else "ok",
            "worktree": str(self.worktree),
            "ownership": self.ownership,
            "state": self.state,
            "reasons": self.reasons,
        }
        if run:
            result["exit_code"] = self.exit_code
        return result


@dataclass(frozen=True, slots=True)
class Inputs:
    declaration: Path
    key: str
    state_path: Path
    stamp_to_write: dict[str, object] | None


def _json_object(value: object) -> dict[str, object] | None:
    # JSON object のキーは文字列。
    return cast("dict[str, object]", value) if isinstance(value, dict) else None


def _name_matches(name: str, canonical: str) -> bool:
    return name.lower() == canonical or name.upper() == canonical.upper()


@dataclass(frozen=True, slots=True)
class _JsonPairs:
    pairs: list[tuple[str, object]]

    def canonical_value(self, name: str) -> object:
        matches = [(key, value) for key, value in self.pairs if _name_matches(key, name)]
        if len(matches) == 1 and matches[0][0] == name:
            return matches[0][1]
        return None


def _read_json(path: Path, *, preserve_pairs: bool = False) -> object:
    try:
        if not path.is_file():
            raise StudioError(f"通常のファイルが必要: {path}")
        return json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=_JsonPairs if preserve_pairs else None)
    except (ValueError, OSError, RecursionError) as exc:
        raise StudioError(f"JSON を読めない（{path}）: {exc}") from exc


def _read_object(path: Path) -> dict[str, object]:
    value = _json_object(_read_json(path))
    if value is None:
        raise StudioError(f"JSON object が必要: {path}")
    return value


def _version_ok(value: dict[str, object]) -> bool:
    version = value.get("schema_version")
    return type(version) is int and version == 1


def _valid_uuid(value: object) -> bool:
    if not isinstance(value, str):
        return False
    try:
        identifier = uuid.UUID(value)
    except ValueError:
        return False
    return identifier.version == 4 and str(identifier) == value


def _valid_timestamp(value: object) -> bool:
    if not isinstance(value, str):
        return False
    try:
        return datetime.fromisoformat(value).tzinfo == UTC
    except ValueError:
        return False


def _linked_git_dir(root: Path) -> Path:
    if Path(_git(root, "rev-parse", "--show-toplevel")).resolve() != root:
        raise StudioError(f"worktree の root を指定する: {root}")
    git_dir = _git_dir(root, "--git-dir")
    if git_dir == _git_dir(root, "--git-common-dir"):
        raise StudioError(f"linked worktree ではない: {root}")
    return git_dir


def _studio_context(registry: Registry, report: Report, git_dir: Path) -> str | None:
    root = report.worktree
    repository: str | None = None
    try:
        located = which(registry, root)
        if located.entry.kind != "project" or located.checkout != root:
            raise StudioError(f"登録されたプロジェクトの worktree ではない: {root}")
        repository = located.entry.repo
    except (StudioError, WorkspaceError) as exc:
        report.reasons.append(str(exc))

    try:
        locked = git_dir / "locked"
        if not locked.is_file():
            raise StudioError(f"studio worktree のロックが無い: {root}")
        reason = locked.read_text(encoding="utf-8").removesuffix("\n")
        if not reason.startswith(LOCK_REASON_PREFIX) or (
            repository is not None and reason != _lock_reason(repository)
        ):
            raise StudioError(f"studio worktree のロックの理由が一致しない: {root}")
    except (StudioError, OSError, UnicodeError) as exc:
        report.reasons.append(str(exc))

    try:
        record = _read_object(git_dir / RECORD_NAME)
    except StudioError as exc:
        report.reasons.append(str(exc))
        return None
    identifier, project, repo = record.get("id"), record.get("project"), record.get("repository")
    if (
        not _version_ok(record)
        or not (isinstance(identifier, str) and _valid_uuid(identifier))
        or not (isinstance(project, str) and project)
        or not (isinstance(repo, str) and repo)
        or not _valid_timestamp(record.get("created_at"))
    ):
        report.reasons.append(f"studio worktree の記録の形式が不正: {git_dir / RECORD_NAME}")
        return None
    if record.get("worktree") != str(root):
        report.reasons.append(f"記録の worktree が一致しない: {root}")
    if repository is not None and repo != repository:
        report.reasons.append(f"記録のリポジトリが登録先と一致しない: {repository}")
    return identifier


def _declaration(root: Path, apply_file: Path) -> tuple[Path, str]:
    path = (root / apply_file).resolve()
    if not path.is_relative_to(root):
        raise StudioError(f"宣言が worktree の外にある: {path}")
    # ResoLoop は名前の大文字小文字を区別しない。照合対象の名前は重複を含めて確認する。
    data = _read_json(path, preserve_pairs=True)
    if not isinstance(data, _JsonPairs):
        raise StudioError(f"JSON object が必要: {path}")
    if any(_name_matches(name, "origin") for name, _ in data.pairs):
        raise StudioError(f"宣言に origin がある: {path}")
    ownership = data.canonical_value("ownership")
    key = ownership.canonical_value("key") if isinstance(ownership, _JsonPairs) else None
    if not isinstance(key, str) or KEY_PATTERN.fullmatch(key) is None:
        raise StudioError(f"宣言の ownership.key が不正: {path}")
    return path, key


def _fixed_path(path: Path) -> Path:
    if path.resolve() != path:
        raise StudioError(f"stamp や state の置き場所を symlink で変更できない: {path}")
    return path


def _inspect(
    registry: Registry, report: Report, git_dir: Path | None, apply_file: Path, *, binding: bool = False
) -> Inputs | None:
    root = report.worktree
    stamp_to_write: dict[str, object] | None = None
    if git_dir is not None:
        identifier = _studio_context(registry, report, git_dir)
        try:
            stamp_path = _fixed_path(root / STAMP_RELATIVE)
            if binding and not _occupied(stamp_path):
                if identifier is not None:
                    stamp_to_write = {"schema_version": 1, "id": identifier, "worktree": str(root)}
            else:
                stamp = _read_object(stamp_path)
                if (
                    not _version_ok(stamp)
                    or not _valid_uuid(stamp.get("id"))
                    or (identifier is not None and stamp.get("id") != identifier)
                    or stamp.get("worktree") != str(root)
                ):
                    raise StudioError(f"owner stamp がこの studio worktree と一致しない: {stamp_path}")
        except (StudioError, OSError) as exc:
            report.reasons.append(str(exc))
    try:
        declaration, key = _declaration(root, apply_file)
        report.ownership = key
        state_path = root / ".resoloop" / "state" / f"{key}.json"
    except (StudioError, OSError) as exc:
        report.reasons.append(str(exc))
        return None
    return Inputs(declaration, key, state_path, stamp_to_write)


def _read_ledger(git_dir: Path) -> Ledger:
    path = git_dir / LEDGER_NAME
    if not _occupied(path):
        return {}
    ledger = _read_object(path)
    keys = _json_object(ledger.get("keys"))
    if not _version_ok(ledger) or keys is None:
        raise StudioError(f"台帳の形式が不正: {path}")
    for key, value in keys.items():
        entry = _json_object(value)
        if entry is None or not _valid_entry(entry) or KEY_PATTERN.fullmatch(key) is None:
            raise StudioError(f"台帳のキーの記録が不正（{key!r}）: {path}")
    return cast("Ledger", keys)


def _valid_entry(entry: dict[str, object]) -> bool:
    status, previous, digest = (entry.get(key) for key in ("status", "from", "sha256"))
    if "from" not in entry or "sha256" not in entry or not _valid_timestamp(entry.get("updated_at")):
        return False
    if status == "running":
        if previous not in ("initial", "recorded"):
            return False
        status = previous
    elif previous is not None:
        return False
    if status == "initial":
        return digest is None
    return status == "recorded" and isinstance(digest, str) and re.fullmatch(r"[0-9a-f]{64}", digest) is not None


def _save_state(git_dir: Path, ledger: Ledger, key: str, entry: StateEntry) -> None:
    _atomic_json(git_dir / LEDGER_NAME, {"schema_version": 1, "keys": {**ledger, key: entry}})
    ledger[key] = entry


def _state_sha(path: Path) -> str | None:
    _fixed_path(path)
    try:
        mode = path.stat().st_mode
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(mode):
        raise StudioError(f"state が通常のファイルではない: {path}")
    with path.open("rb") as state:
        return hashlib.file_digest(state, "sha256").hexdigest()


def _check_state(report: Report, inputs: Inputs, entry: StateEntry | None) -> None:
    report.state = entry["status"] if entry is not None else None
    if entry is None:
        report.reasons.append(f"state が台帳に登録されていない: {inputs.key}")
    elif entry["status"] == "running":
        report.reasons.append(f"前回の apply の結果が確認されていない: {inputs.key}")
    elif entry["status"] == "initial":
        if _occupied(_fixed_path(inputs.state_path)):
            report.reasons.append(f"初回の apply 用のキーに state が既にある: {inputs.state_path}")
    else:
        digest = _state_sha(inputs.state_path)
        if digest is None:
            report.reasons.append(f"台帳に記録した state が無い: {inputs.state_path}")
        elif digest != entry["sha256"]:
            report.reasons.append(f"state の SHA-256 が台帳と一致しない: {inputs.state_path}")


@contextmanager
def _exclusive(git_dir: Path) -> Generator[None]:
    with (git_dir / LOCKFILE_NAME).open("a", encoding="utf-8") as lock:
        try:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise StudioError(f"studio worktree の排他ロックを取れない: {git_dir}") from exc
        yield


def _new_entry(status: Literal["initial", "recorded"], digest: str | None = None) -> StateEntry:
    return {"status": status, "from": None, "sha256": digest, "updated_at": _now()}


def _bind(git_dir: Path, inputs: Inputs, ledger: Ledger, mode: str, report: Report) -> None:
    previous = ledger.get(inputs.key)
    report.state = previous["status"] if previous is not None else None
    if mode == "initial":
        if _occupied(_fixed_path(inputs.state_path)):
            raise StudioError(f"初回の apply 用のキーに state が既にある: {inputs.state_path}")
        if previous is not None and not (previous["status"] == "running" and previous["from"] == "initial"):
            raise StudioError(f"台帳のキーを初回の apply 用に登録できない: {inputs.key}")
        entry = _new_entry("initial")
    elif mode == "accept-current":
        digest = _state_sha(inputs.state_path)
        if digest is None:
            raise StudioError(f"state が無い: {inputs.state_path}")
        entry = _new_entry("recorded", digest)
    else:
        if previous is None or previous["status"] not in ("recorded", "running"):
            raise StudioError(f"reset の対象になる台帳の記録が無い: {inputs.key}")
        if _state_sha(inputs.state_path) is not None:
            timestamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
            backup = inputs.state_path.with_suffix(f".json.reset-{timestamp}")
            if _occupied(backup):
                raise StudioError(f"state の退避先が既にある: {backup}")
            inputs.state_path.rename(backup)
        entry = _new_entry("initial")
    if inputs.stamp_to_write is not None:
        path = report.worktree / STAMP_RELATIVE
        path.parent.mkdir(parents=True, exist_ok=True)
        _atomic_json(path, inputs.stamp_to_write)
    _save_state(git_dir, ledger, inputs.key, entry)
    report.state = entry["status"]


def _run(git_dir: Path, inputs: Inputs, ledger: Ledger, args: Arguments, report: Report) -> None:
    previous = ledger[inputs.key]
    applying = args.mode == "apply"
    if applying:
        old_status = previous["status"]
        assert old_status != "running"  # check で拒否済み。
        running: StateEntry = {
            "status": "running",
            "from": old_status,
            "sha256": previous["sha256"],
            "updated_at": _now(),
        }
        _save_state(git_dir, ledger, inputs.key, running)
        report.state = "running"
    try:
        child = subprocess.run(
            [args.resoloop, args.mode, str(inputs.declaration), "--state", str(inputs.state_path), *args.extra[1:]],
            cwd=report.worktree,
            stdout=sys.stderr,
            stderr=sys.stderr,
            check=False,
        )
    except OSError as exc:
        if applying:
            _save_state(git_dir, ledger, inputs.key, previous)
            report.state = previous["status"]
        raise StudioError(f"ResoLoop を起動できない: {exc}") from exc
    report.exit_code = child.returncode
    # 起動前の state の有無と SHA-256 は台帳と照合済み。diff では台帳を更新しない。
    if not applying and _state_sha(inputs.state_path) != previous["sha256"]:
        report.reasons.append(
            f"diff の間に state が変わったため check は通らない: {inputs.state_path}。"
            "Resonite 側を確認してから bind-state で復旧する"
        )
    if child.returncode != 0:
        raise StudioError(f"ResoLoop が失敗した（終了コード {child.returncode}）")
    if not applying:
        return
    digest = _state_sha(inputs.state_path)
    if digest is None:
        raise StudioError(f"apply 後の state が無い: {inputs.state_path}")
    _save_state(git_dir, ledger, inputs.key, _new_entry("recorded", digest))
    report.state = "recorded"


class Arguments(argparse.Namespace):
    registry: Path
    command: str
    name: str
    branch: str
    path: Path
    apply_file: Path
    binding: str
    mode: str
    resoloop: str
    extra: list[str]


class Parser(argparse.ArgumentParser):
    def error(self, message: str) -> Never:
        raise UsageError(message)


def _parse(argv: Sequence[str] | None) -> Arguments:
    parser = Parser(description=__doc__)
    parser.add_argument("--registry", type=Path, default=ROOT / "projects.toml")
    sub = parser.add_subparsers(dest="command", required=True)
    creation = sub.add_parser("create")
    creation.add_argument("name")
    creation.add_argument("--branch", required=True)
    check, bind, run = (sub.add_parser(command) for command in ("check", "bind-state", "run"))
    for command in (check, bind, run):
        command.add_argument("--path", type=Path, default=Path("."))
        command.add_argument("--apply-file", type=Path, required=True)
    modes = bind.add_mutually_exclusive_group(required=True)
    for mode in ("initial", "accept-current", "reset-after-cleanup"):
        modes.add_argument(f"--{mode}", dest="binding", action="store_const", const=mode)
    run.add_argument("--mode", choices=("apply", "diff"), required=True)
    run.add_argument("--resoloop", default="resoloop")
    run.add_argument("extra", nargs=argparse.REMAINDER)
    return parser.parse_args(argv, namespace=Arguments())


def _validate_extra(extra: list[str]) -> None:
    if extra and extra[0] != "--":
        raise UsageError("追加の引数は -- の後に指定する")
    if any(arg.startswith("--") and _name_matches(arg[2:].partition("=")[0], "state") for arg in extra[1:]):
        raise UsageError("--state は helper が指定する")


def _operate(registry: Registry, args: Arguments, report: Report) -> None:
    git_dir: Path | None = None
    try:
        git_dir = _linked_git_dir(report.worktree)
    except (StudioError, OSError) as exc:
        report.reasons.append(str(exc))
    binding = args.command == "bind-state"
    checking = args.command == "check"
    # 記録の無い worktree にはロックファイルを作らず、読める範囲だけ確認する。
    lock_dir = git_dir if git_dir is not None and not checking and _occupied(git_dir / RECORD_NAME) else None
    with _exclusive(lock_dir) if lock_dir is not None else nullcontext():
        inputs = _inspect(registry, report, git_dir, args.apply_file, binding=binding)
        if git_dir is None or inputs is None or (binding and report.reasons):
            return
        if not checking and lock_dir is None:
            if not report.reasons:
                raise StudioError("studio worktree の記録が確認中に変わった")
            return
        ledger = _read_ledger(git_dir)
        if binding:
            _bind(git_dir, inputs, ledger, args.binding, report)
        else:
            _check_state(report, inputs, ledger.get(inputs.key))
            if not checking and not report.reasons:
                _run(git_dir, inputs, ledger, args, report)


def main(argv: Sequence[str] | None = None) -> int:
    report: Report | None = None
    is_run = False
    try:
        args = _parse(argv)
        is_run = args.command == "run"
        if args.command != "create":
            report = Report(args.path.resolve())
        if is_run:
            _validate_extra(args.extra)
        registry = load_registry(args.registry)
        if report is None:
            print(_json_text(create(registry, args.name, args.branch)), end="")
            return 0
        _operate(registry, args, report)
    except UsageError as exc:
        if report is None:
            output = {"status": "stop", "reasons": [str(exc)]}
        else:
            report.reasons.append(str(exc))
            output = report.output(run=is_run)
        print(_json_text(output), end="")
        return 2
    except (StudioError, WorkspaceError, OSError) as exc:
        if report is None:
            print(_json_text({"status": "stop", "reasons": [str(exc)]}), end="")
            return 1
        report.reasons.append(str(exc))
    assert report is not None
    print(_json_text(report.output(run=is_run)), end="")
    return int(bool(report.reasons))


if __name__ == "__main__":
    sys.exit(main())
