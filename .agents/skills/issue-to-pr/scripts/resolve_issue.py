"""Resolve an open GitHub Issue without modifying Git or GitHub state."""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

ROOT = Path(__file__).resolve().parents[4]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from tools.workspace import Entry, Registry, WorkspaceError, load_registry, which  # noqa: E402

ISSUE_URL = re.compile(r"https://github\.com/([A-Za-z0-9-]+/[A-Za-z0-9._-]+)/issues/([1-9][0-9]*)/?")
REPO_REF = re.compile(r"([A-Za-z0-9-]+/[A-Za-z0-9._-]+)#([1-9][0-9]*)")
NAME_REF = re.compile(r"([A-Za-z0-9][A-Za-z0-9._-]*)#([1-9][0-9]*)")
NUMBER = re.compile(r"#([1-9][0-9]*)")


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


def resolve_issue(argument: str, registry: Registry, cwd: Path) -> dict[str, str | int]:
    entry, number = resolve_target(argument, registry, cwd)
    repo = entry.repo
    response = run_readonly(
        "gh", "issue", "view", str(number), "--repo", repo, "--json", "number,title,body,state,url"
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
    parser.add_argument("--registry", type=Path, default=None, help="projects.toml（既定はこの checkout の root）")
    parser.add_argument("issue", help="Issue URL、owner/repo#N、<name>#N、または現在の checkout の #N")
    args = parser.parse_args()
    try:
        registry = load_registry(args.registry)
        payload = resolve_issue(args.issue.strip(), registry, Path.cwd())
    except ValidationError:
        print("issue-to-pr: GitHub 応答の形式が不正です", file=sys.stderr)
        return 2
    except (ValueError, OSError, subprocess.TimeoutExpired, WorkspaceError) as exc:
        print(f"issue-to-pr: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(payload, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
