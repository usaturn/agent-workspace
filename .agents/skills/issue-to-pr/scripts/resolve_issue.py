"""Git や GitHub の状態を変えずに、open な Issue と issue-to-pr の引数（--base BRANCH など）を解決する。"""

from __future__ import annotations

import argparse
import importlib.util
import json
import re
import shlex
import subprocess
import sys
from pathlib import Path
from types import ModuleType
from typing import Any, Literal, TypedDict

from pydantic import BaseModel, ConfigDict, Field, ValidationError

ROOT = Path(__file__).resolve().parents[4]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from tools.workspace import Entry, Registry, WorkspaceError, load_registry, which  # noqa: E402


def _load_module(name: str, path: Path) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    # pydantic のモデルが型を解決できるように、実行前に登録する。
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


base_info: Any = _load_module("issue_to_pr_base_info_for_resolve_issue", Path(__file__).with_name("base_info.py"))

ISSUE_URL = re.compile(r"https://github\.com/([A-Za-z0-9-]+/[A-Za-z0-9._-]+)/issues/([1-9][0-9]*)/?")
REPO_REF = re.compile(r"([A-Za-z0-9-]+/[A-Za-z0-9._-]+)#([1-9][0-9]*)")
NAME_REF = re.compile(r"([A-Za-z0-9][A-Za-z0-9._-]*)#([1-9][0-9]*)")
NUMBER = re.compile(r"#([1-9][0-9]*)")

# 利用者の引数で受け付けるオプション（名前 → 種類）。merge は値を取らない。loop はループ用オプションで、名前・値・
# 意味は pr-review-fix-loop の start と同じ（loop.py check-options が start と同じ関数で検査する）。implement は
# Plan の Task の実装の担当（implement_task.py check が検査する）。spec_review は Spec レビューの担当
# （review_spec.py check が検査する）。design_review は設計レビューの担当（review_design.py check が検査する）。
# plan_review は Plan レビューの担当（review_plan.py check が検査する）。
# ここでは語の並び（どの語がどのオプションの値か）
# だけを決める。新しい引数はこの表に足す
Kind = Literal["merge", "loop", "implement", "spec_review", "design_review", "plan_review", "base"]
OPTIONS: dict[str, Kind] = {
    "--merge": "merge",
    "--base": "base",
    "--max-cycles": "loop",
    "--hold-action": "loop",
    "--assign": "loop",
    "--template": "loop",
    "--implement": "implement",
    "--spec-review": "spec_review",
    "--design-review": "design_review",
    "--plan-review": "plan_review",
}
# 値を 1 つだけ取り、重複を拒否する種類（担当と base の指定）
SINGLE_VALUE_KINDS: frozenset[Kind] = frozenset({"implement", "spec_review", "design_review", "plan_review", "base"})
# 起動したときの cwd を基準に絶対パスにするオプション（引数はシェルを通らないので ~ も展開する）
PATH_OPTIONS = frozenset({"--template"})
# start にはあるが issue-to-pr では受け付けないオプションと、その理由
REFUSED_OPTIONS = {"--fresh-review": "PR を作ったばかりで、再利用するレビュー結果が無い"}


class Issue(BaseModel):
    model_config = ConfigDict(strict=True)

    number: int = Field(gt=0)
    title: str
    body: str
    state: Literal["OPEN", "CLOSED", "MERGED"]
    url: str


def run_readonly(*args: str) -> str:
    result = subprocess.run(args, capture_output=True, text=True, timeout=60)
    if result.returncode:
        raise ValueError(f"{args[0]} の読み取りに失敗: {result.stderr.strip()}")
    return result.stdout.strip()


class ParsedInput(BaseModel):
    model_config = ConfigDict(strict=True)

    reference: str
    loop_args: list[str] | None
    implement: str | None
    spec_review: str | None
    design_review: str | None
    plan_review: str | None
    base: str | None


def parse_input(text: str, cwd: Path) -> ParsedInput:
    """利用者が書いた引数の文字列を、Issue の参照・ループ用オプションの列と、
    --implement・--spec-review・--design-review・--plan-review・--base BRANCH の値に分ける。

    ループ用オプションは書いた順のまま返す（--opt=value は 2 語に分け、パスは絶対パスにする）。
    --merge が無ければ loop_args は None。担当と base の指定は位置に関係なくループ用オプションに入れない。
    """
    try:
        words = shlex.split(text)
    except ValueError as exc:
        raise ValueError(f"引数を語に分けられません（{exc}）") from exc
    references: list[str] = []
    merge = 0
    loop_args: list[str] = []
    single_values: dict[str, list[str]] = {}
    index = 0
    while index < len(words):
        word = words[index]
        index += 1
        if not word.startswith("-"):
            references.append(word)
            continue
        name, separator, value = word.partition("=")
        if name in REFUSED_OPTIONS:
            raise ValueError(f"{name} は使えません（{REFUSED_OPTIONS[name]}）")
        if name not in OPTIONS:
            raise ValueError(f"未知のオプションです: {word}")
        kind = OPTIONS[name]
        if kind == "merge":
            if separator:
                raise ValueError(f"{name} は値を取りません: {word}")
            merge += 1
            continue
        if not separator:
            if index == len(words) or words[index].startswith("--"):
                raise ValueError(f"{name} の値がありません")
            value = words[index]
            index += 1
        if not value:
            raise ValueError(f"{name} の値が空です")
        if kind in SINGLE_VALUE_KINDS:
            single_values.setdefault(name, []).append(value)
            continue
        if name in PATH_OPTIONS:
            value = str((cwd / Path(value).expanduser()).resolve())
        loop_args += [name, value]
    if merge > 1:
        raise ValueError("--merge は 1 回だけ指定してください")
    for name, values in single_values.items():
        if len(values) > 1:
            raise ValueError(f"{name} は 1 回だけ指定してください")
    if loop_args and not merge:
        raise ValueError(f"{loop_args[0]} などのループ用オプションは、--merge と一緒のときだけ指定できます")
    if len(references) != 1:
        raise ValueError(f"Issue を 1 つだけ指定してください（指定された語: {references or 'なし'}）")
    base = single_values.get("--base", [None])[0]
    if base is not None:
        base_info.split_base(base)
    return ParsedInput(
        reference=references[0],
        loop_args=loop_args if merge else None,
        implement=single_values.get("--implement", [None])[0],
        spec_review=single_values.get("--spec-review", [None])[0],
        design_review=single_values.get("--design-review", [None])[0],
        plan_review=single_values.get("--plan-review", [None])[0],
        base=base,
    )


def resolve_target(argument: str, registry: Registry, cwd: Path) -> tuple[Entry, int]:
    for pattern in (ISSUE_URL, REPO_REF):
        if match := pattern.fullmatch(argument):
            entry = registry.find_repo(match[1])
            if entry is None:
                raise ValueError(f"{match[1]} は projects.toml に登録されていません")
            return entry, int(match[2])
    if match := NAME_REF.fullmatch(argument):
        entry = registry.find_name(match[1])
        if entry is None:
            raise ValueError(f"{match[1]} という名前は projects.toml にありません")
        return entry, int(match[2])
    if match := NUMBER.fullmatch(argument):
        try:
            return which(registry, cwd).entry, int(match[1])
        except WorkspaceError as exc:
            raise ValueError(f"現在の checkout の origin が対象リポジトリではありません（{exc}）") from exc
    raise ValueError(
        "登録されたリポジトリの https://github.com/<owner>/<repo>/issues/N、<owner>/<repo>#N、"
        "<name>#N、#N のいずれかを指定してください（PR は対象外）"
    )


class ResolvedIssue(TypedDict):
    repo: str
    name: str
    number: int
    url: str
    title: str
    body: str


def resolve_issue(argument: str, registry: Registry, cwd: Path, *, upstream_base: bool = False) -> ResolvedIssue:
    entry, number = resolve_target(argument, registry, cwd)
    repo = entry.repo
    gh_repo = f"github.com/{repo}" if upstream_base else repo
    response = run_readonly(
        "gh", "issue", "view", str(number), "--repo", gh_repo, "--json", "number,title,body,state,url"
    )
    issue = Issue.model_validate_json(response)
    url_match = ISSUE_URL.fullmatch(issue.url)
    # Ignore casing only in owner/repo; keep the response URL's other parts exact.
    if (
        issue.number != number
        or url_match is None
        or url_match[1].casefold() != repo.casefold()
        or issue.url != f"https://github.com/{url_match[1]}/issues/{number}"
    ):
        raise ValueError("応答は指定した Issue ではありません（PR または URL/番号の不一致）")
    if issue.state != "OPEN":
        raise ValueError(f"Issue は closed です: {issue.url}")
    return {
        "repo": repo,
        "name": entry.name,
        "number": number,
        "url": issue.url,
        "title": issue.title,
        "body": issue.body,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--registry",
        type=Path,
        default=None,
        help="projects.toml（既定はこの checkout の root。上流の base では main worktree の一覧を使う）",
    )
    parser.add_argument(
        "input",
        help="利用者が書いた引数の先頭から、Issue の参照とオプションのうち最後のものまでを書かれたまま切り出した"
        "文字列（後ろに続く自然文は含めない）。Issue は URL、owner/repo#N、<name>#N、現在の checkout の #N。"
        "オプションは --implement AGENT、--spec-review AGENT、--design-review AGENT、--plan-review AGENT、"
        "--base BRANCH|upstream:BRANCH、--merge とループ用オプション。"
        "- で始まりうるので、前に -- を置いて渡す",
    )
    args = parser.parse_args()
    try:
        cwd = Path.cwd()
        parsed = parse_input(args.input, cwd)
        upstream_base = parsed.base is not None and parsed.base.startswith(base_info.UPSTREAM_PREFIX)
        registry: Registry = base_info.load_publish_registry() if upstream_base else load_registry(args.registry)
        resolved = resolve_issue(parsed.reference, registry, cwd, upstream_base=upstream_base)
        if upstream_base:
            entry = registry.find_repo(resolved["repo"])
            if entry is None or entry.upstream is None:
                raise ValueError(f"{resolved['repo']} は upstream を宣言していません")
            resume_check: Any = _load_module(
                "issue_to_pr_resume_check_for_resolve_issue", Path(__file__).with_name("resume_check.py")
            )
            if resume_check._has_board_child_marker(resolved["body"]):
                raise ValueError("ボードの子 Issue では --base upstream:<branch> は使えません")
        payload: dict[str, object] = {
            **resolved,
            "merge": None if parsed.loop_args is None else {"loop_args": parsed.loop_args},
            "implement": parsed.implement,
            "spec_review": parsed.spec_review,
            "design_review": parsed.design_review,
            "plan_review": parsed.plan_review,
            "base": parsed.base,
        }
    except ValidationError:
        print("issue-to-pr: GitHub 応答の形式が不正です", file=sys.stderr)
        return 2
    except (ValueError, OSError, subprocess.TimeoutExpired, WorkspaceError, base_info.ToolError) as exc:
        print(f"issue-to-pr: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(payload, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
