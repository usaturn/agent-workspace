"""issue-to-pr の base を解決し、前回の run と照合・再確認して作業 branch に結び付ける。

終了コード: 0 = 成功、1 = 想定された停止、2 = 入力の誤り、3 = ツールの失敗。
成功・想定された停止の結果は stdout に 1 つの JSON で、理由は stderr に出す。
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Literal, Self, cast, get_args

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

ROOT = Path(__file__).resolve().parents[4]
SHA_PATTERN = r"^[0-9a-f]{40}$"
Source = Literal["default", "option", "board"]


class BaseInfo(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    schema_version: Literal[1]
    remote: Literal["origin"]
    branch: str
    ref: str
    sha: str = Field(pattern=SHA_PATTERN)
    source: Source
    resolved_at: int

    @field_validator("schema_version", mode="before")
    @classmethod
    def schema_version_is_integer(cls, value: object) -> int:
        # Literal[1] は strict でも true と 1.0 を受け付ける。
        if type(value) is not int:
            raise ValueError("schema_version は整数でなければなりません")
        return value

    @model_validator(mode="after")
    def ref_matches_branch(self) -> Self:
        if self.ref != f"refs/heads/{self.branch}":
            raise ValueError("ref と branch が一致しません")
        return self


class InputError(Exception):
    """入力の誤り（exit 2）。"""


class ToolError(Exception):
    """ツールの失敗（exit 3）。"""


class Stop(Exception):
    """処理を続けられないことが確認できた場合の停止（exit 1）。"""

    def __init__(self, state: str, reason: str, **details: object) -> None:
        super().__init__(reason)
        self.state = state
        self.payload: dict[str, object] = {"state": state, **details, "reasons": [reason]}


def _git(checkout: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    try:
        result = subprocess.run(["git", "-C", str(checkout), *args], capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired, UnicodeError) as exc:
        raise ToolError(f"git {args[0]} の実行に失敗しました: {exc}") from exc
    if check and result.returncode:
        raise _git_failure(args[0], result)
    return result


def _git_failure(command: str, result: subprocess.CompletedProcess[str]) -> ToolError:
    detail = result.stderr.strip() or f"終了コード {result.returncode}"
    return ToolError(f"git {command} に失敗しました: {detail}")


def validate_branch(name: str) -> None:
    if not name or "\x00" in name or name.startswith(("refs/", "-")) or name == "HEAD":
        raise ValueError(f"branch 名として指定できません: {name!r}")
    result = _git(ROOT, "check-ref-format", f"refs/heads/{name}", check=False)
    if result.returncode == 1:
        raise ValueError(f"不正な branch 名です: {name!r}")
    if result.returncode:
        raise _git_failure("check-ref-format", result)


def validate_branch_for_issue(name: str, number: int) -> None:
    validate_branch(name)
    if re.search(rf"(?<![0-9A-Za-z])issue-{number}(?![0-9])", name):
        raise ValueError(f"branch 名に対象 Issue の issue-{number} を含めることはできません: {name!r}")


def _require_branch(name: str) -> None:
    try:
        validate_branch(name)
    except ValueError as exc:
        raise InputError(str(exc)) from exc


def load_base_info(path: Path) -> BaseInfo:
    try:
        info = BaseInfo.model_validate_json(path.read_bytes())
    except OSError as exc:
        raise InputError(f"base の情報を読み込めません: {exc}") from exc
    _require_branch(info.branch)
    return info


def _remote_tip(checkout: Path, ref: str) -> str | None:
    result = _git(checkout, "ls-remote", "--exit-code", "origin", ref, check=False)
    if result.returncode == 2:
        return None
    if result.returncode:
        raise _git_failure("ls-remote", result)
    sha, sep, reported_ref = result.stdout.removesuffix("\n").partition("\t")
    if not sep or reported_ref != ref or re.fullmatch(SHA_PATTERN, sha) is None:
        raise ToolError(f"git ls-remote が {ref} の SHA を返しませんでした")
    return sha


def _publish_base_info(path: Path, info: BaseInfo) -> None:
    temporary_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as temporary:
            temporary_path = Path(temporary.name)
            temporary.write(info.model_dump_json() + "\n")
        try:
            os.link(temporary_path, path)
        except FileExistsError:
            raise InputError(f"出力先は既にあります: {path}") from None
    finally:
        if temporary_path is not None:
            temporary_path.unlink()


def resolve(checkout: Path, branch: str, source: Source, issue: int, output: Path) -> dict[str, object]:
    if issue < 1:
        raise InputError("Issue 番号には正の整数を指定してください")
    try:
        validate_branch_for_issue(branch, issue)
    except ValueError as exc:
        raise InputError(str(exc)) from exc
    ref = f"refs/heads/{branch}"
    tip = _remote_tip(checkout, ref)
    if tip is None:
        raise InputError(f"origin に branch {branch} がありません")
    local = _git(checkout, "rev-parse", "--verify", f"refs/remotes/origin/{branch}^{{commit}}", check=False)
    if local.returncode or local.stdout.strip() != tip:
        raise ToolError("fetch してからやり直してください")
    if output.exists(follow_symlinks=False):
        raise InputError(f"出力先は既にあります: {output}")
    info = BaseInfo(
        schema_version=1, remote="origin", branch=branch, ref=ref, sha=tip, source=source, resolved_at=int(time.time())
    )
    _publish_base_info(output, info)
    return info.model_dump()


def _matches_record_url(path: Path, url: str) -> bool:
    try:
        result: object = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError, UnicodeError, json.JSONDecodeError:
        return False
    if not isinstance(result, dict):
        return False
    fields = cast(dict[str, object], result)
    return fields.get("status") in ("posted", "already_posted") and fields.get("url") == url


def _matching_sessions(state_root: Path, issue: int, current_session: Path, url: str | None) -> list[Path]:
    if not url:
        return []
    return [
        candidate
        for candidate in state_root.glob(f"issue-{issue}-run-record.*")
        if candidate.is_dir(follow_symlinks=False)
        and candidate.resolve() != current_session
        and any(_matches_record_url(result, url) for result in candidate.glob("record/*/result.json"))
    ]


def adopt(session: Path, repository: str, issue: int, state_root: Path) -> dict[str, object]:
    # resolve_issue.py が base の入力検査に使うときは、再開検査の依存を読み込まない。
    spec = importlib.util.spec_from_file_location(
        "issue_to_pr_resume_check_for_base_info", Path(__file__).resolve().with_name("resume_check.py")
    )
    assert spec is not None and spec.loader is not None
    resume_check: Any = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = resume_check
    spec.loader.exec_module(resume_check)

    if issue < 1:
        raise InputError("Issue 番号には正の整数を指定してください")
    if resume_check.REPOSITORY.fullmatch(repository) is None:
        raise InputError("--repo は OWNER/NAME の形で指定してください")
    pending = session / "base.pending.json"
    adopted = session / "base.json"
    if adopted.exists(follow_symlinks=False):
        raise InputError(f"出力先は既にあります: {adopted}")
    info = load_base_info(pending)
    current = info.model_dump()

    def unknown(reason: str, previous: dict[str, str] | None = None) -> Stop:
        recovery = (
            "再開するには、実行記録の URL と result.json で前回の run の session を特定し、"
            "人が確かめた base をその session に base.json の形式で保存してから adopt をやり直してください。"
        )
        return Stop("unknown", f"{reason}。{recovery}", current=current, previous=previous)

    try:
        records = resume_check.read_record_entries(repository, issue)
    except resume_check.Failure as exc:
        raise ToolError(str(exc)) from exc
    if records.unreadable:
        raise unknown("信頼できる作者の実行記録を読めません")

    entries: list[tuple[Any, str | None]] = records.entries
    entries.sort(key=lambda entry: entry[0].ended_at, reverse=True)
    current_session = session.resolve()
    previous: dict[str, str] | None = None
    for index, (record, url) in enumerate(entries):
        if index + 1 < len(entries) and record.ended_at == entries[index + 1][0].ended_at:
            raise unknown("照合対象の実行記録の ended_at が同着です")
        if record.outcome != "stopped":
            if index == 0:
                break
            raise unknown("base の照合で停止した run より前に stopped でない実行記録があります")
        candidates = _matching_sessions(state_root, issue, current_session, url)
        if len(candidates) != 1:
            raise unknown(f"実行記録 ({url or 'URL 不明'}) に対応する session を 1 つに特定できません")
        candidate = candidates[0]
        saved_path = candidate / "base.json"
        if saved_path.exists(follow_symlinks=False):
            try:
                saved = load_base_info(saved_path)
            except InputError, ValidationError:
                raise unknown(f"前回の base の情報を読めません: {saved_path}") from None
            previous = {"remote": saved.remote, "branch": saved.branch, "source": "recorded"}
        elif (candidate / "base.pending.json").exists(follow_symlinks=False):
            # 照合で停止した run は base を採用していないため、次に古い記録を見る。
            continue
        else:
            previous = {"remote": "origin", "branch": "main", "source": "legacy"}
        break
    else:
        if entries:
            raise unknown("照合で停止した run より前の実行記録がありません")

    if previous is not None and (previous["remote"], previous["branch"]) != (info.remote, info.branch):
        if previous["source"] == "legacy":
            raise unknown("base の記録がない旧 run は origin/main 以外で再開できません", previous)
        raise Stop(
            "mismatch",
            f"前回の base ({previous['remote']}/{previous['branch']}) は"
            f"指定された base ({info.remote}/{info.branch}) と異なります",
            current=current,
            previous=previous,
        )

    if adopted.exists(follow_symlinks=False):
        raise InputError(f"出力先は既にあります: {adopted}")
    os.rename(pending, adopted)
    return {"state": "first" if previous is None else "match", "current": current, "previous": previous, "reasons": []}


def check(checkout: Path, info: BaseInfo) -> dict[str, object]:
    tip = _remote_tip(checkout, info.ref)
    if tip is None:
        raise Stop("missing", f"origin に branch {info.branch} がありません", recorded=info.sha, tip=None)
    if tip == info.sha:
        return {"state": "same", "recorded": info.sha, "tip": tip, "reasons": []}
    present = _git(checkout, "cat-file", "-e", f"{tip}^{{commit}}", check=False)
    if present.returncode:
        raise ToolError("現在の base の commit を手元で確認できません。fetch してからやり直してください")
    ancestor = _git(checkout, "merge-base", "--is-ancestor", info.sha, tip, check=False)
    if ancestor.returncode == 1:
        raise Stop("diverged", "記録した SHA は現在の base の祖先ではありません", recorded=info.sha, tip=tip)
    if ancestor.returncode:
        raise _git_failure("merge-base", ancestor)
    return {"state": "advanced", "recorded": info.sha, "tip": tip, "reasons": ["base が記録時点から前進しました"]}


def _read_binding_value(checkout: Path, feature: str, key: str) -> str | None:
    result = _git(checkout, "config", "--get", f"branch.{feature}.{key}", check=False)
    if result.returncode == 1:
        return None
    if result.returncode:
        raise _git_failure("config", result)
    return result.stdout.removesuffix("\n")


def _write_binding(checkout: Path, feature: str, ref: str, start: str) -> None:
    _git(checkout, "config", f"branch.{feature}.issueToPrBaseRef", ref)
    _git(checkout, "config", f"branch.{feature}.issueToPrBaseStart", start)


def bind(checkout: Path, info: BaseInfo, feature: str, start: str | None, *, verify_only: bool) -> dict[str, object]:
    _require_branch(feature)
    if start is not None and re.fullmatch(SHA_PATTERN, start) is None:
        raise InputError("--start には 40 桁の小文字 16 進の SHA を指定してください")
    ref = _read_binding_value(checkout, feature, "issueToPrBaseRef")
    saved_start = _read_binding_value(checkout, feature, "issueToPrBaseStart")
    saved: dict[str, object] = {"branch": feature, "ref": ref, "start": saved_start}
    if (ref is None) != (saved_start is None):
        raise Stop("unknown", "base の結び付けの記録が片方しかありません", **saved)
    if ref is not None and saved_start is not None:
        if ref != info.ref:
            raise Stop("mismatch", f"branch の base ({ref}) は指定された base ({info.ref}) と異なります", **saved)
        if re.fullmatch(SHA_PATTERN, saved_start) is None:
            raise Stop("unknown", "記録した作業の起点が不正です", **saved)
        if verify_only:
            return {"state": "verified", **saved, "reasons": []}
        if start is None:
            raise InputError("作業の起点を更新するには --start を指定してください")
        _git(checkout, "config", f"branch.{feature}.issueToPrBaseStart", start)
        return {"state": "updated", **saved, "start": start, "reasons": []}

    if info.branch != "main":
        raise Stop("unknown", "main 以外の base との結び付けを確認できません", **saved)
    if start is None:
        common = _git(checkout, "merge-base", f"refs/heads/{feature}", "refs/remotes/origin/main", check=False)
        if common.returncode:
            raise Stop("unknown", "origin/main から分かれた点を確認できません", **saved)
        start = common.stdout.strip()
        if re.fullmatch(SHA_PATTERN, start) is None:
            raise ToolError("git merge-base が作業の起点の SHA を返しませんでした")
    _write_binding(checkout, feature, info.ref, start)
    return {"state": "bound", "branch": feature, "ref": info.ref, "start": start, "reasons": []}


def worktree(checkout: Path, info: BaseInfo, path: Path, feature: str) -> dict[str, object]:
    _require_branch(feature)
    if feature in {"main", info.branch}:
        raise InputError(f"作業 branch に base または main は使えません: {feature}")
    exists = _git(checkout, "show-ref", "--exists", f"refs/heads/{feature}", check=False)
    if exists.returncode == 0:
        raise InputError(f"作業 branch は既にあります: {feature}")
    if exists.returncode != 2:
        raise _git_failure("show-ref", exists)
    path = path.absolute()
    if path.exists(follow_symlinks=False):
        raise InputError(f"worktree の作成先は既にあります: {path}")
    _git(checkout, "worktree", "add", "--no-track", "-b", feature, str(path), info.sha)
    head = _git(path, "rev-parse", "--verify", "HEAD").stdout.strip()
    if head != info.sha:
        raise ToolError("作成した worktree の HEAD が記録した base の SHA と一致しません")
    _write_binding(checkout, feature, info.ref, info.sha)
    return {"worktree": str(path), "branch": feature, "head": head}


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="base_info", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    resolve_parser = commands.add_parser("resolve", help="origin の base を解決して記録する")
    resolve_parser.add_argument("--checkout", type=Path, required=True)
    resolve_parser.add_argument("--branch", required=True)
    resolve_parser.add_argument("--source", choices=get_args(Source), required=True)
    resolve_parser.add_argument("--issue", type=int, required=True)
    resolve_parser.add_argument("--output", type=Path, required=True)

    adopt_parser = commands.add_parser("adopt", help="前回の run の base と照合して採用する")
    adopt_parser.add_argument("--session", type=Path, required=True)
    adopt_parser.add_argument("--repo", required=True, metavar="OWNER/NAME")
    adopt_parser.add_argument("--issue", type=int, required=True)
    adopt_parser.add_argument("--state-root", type=Path, required=True)

    check_parser = commands.add_parser("check", help="記録した base と origin の現在の tip を比べる")
    worktree_parser = commands.add_parser("worktree", help="記録した SHA から作業 worktree を作る")
    bind_parser = commands.add_parser("bind", help="作業 branch と base の結び付けを作成・照合・更新する")
    for command in (check_parser, worktree_parser, bind_parser):
        command.add_argument("--base-info", type=Path, required=True)
        command.add_argument("--checkout", type=Path, required=True)
    worktree_parser.add_argument("--path", type=Path, required=True)
    worktree_parser.add_argument("--branch", required=True)
    bind_parser.add_argument("--branch", required=True)
    bind_parser.add_argument("--start")
    bind_parser.add_argument("--verify-only", action="store_true")
    return parser.parse_args()


def _run(args: argparse.Namespace) -> dict[str, object]:
    if args.command == "resolve":
        return resolve(args.checkout, args.branch, args.source, args.issue, args.output)
    if args.command == "adopt":
        return adopt(args.session, args.repo, args.issue, args.state_root)
    info = load_base_info(args.base_info)
    if args.command == "check":
        return check(args.checkout, info)
    if args.command == "worktree":
        return worktree(args.checkout, info, args.path, args.branch)
    return bind(args.checkout, info, args.branch, args.start, verify_only=args.verify_only)


def main() -> int:
    args = _parse_args()
    exit_code = 0
    try:
        payload = _run(args)
    except Stop as exc:
        payload = exc.payload
        exit_code = 1
    except ValidationError as exc:
        print(f"base_info: base の情報の形式が不正です: {exc}", file=sys.stderr)
        return 2
    except InputError as exc:
        print(f"base_info: {exc}", file=sys.stderr)
        return 2
    except (ToolError, OSError) as exc:
        print(f"base_info: {exc}", file=sys.stderr)
        return 3
    for reason in cast("list[str]", payload.get("reasons", [])):
        print(f"base_info: {reason}", file=sys.stderr)
    print(json.dumps(payload, ensure_ascii=False))
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
