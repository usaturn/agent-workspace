"""Issue #483: review_target.py が PR の解決・保存先・レビューディレクトリ・Git 操作の対象を決める仕様。"""

from __future__ import annotations

import importlib.util
import json
import subprocess
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "review_target.py"
SPEC = importlib.util.spec_from_file_location("review_target", SCRIPT)
assert SPEC is not None and SPEC.loader is not None
target = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(target)

PARENT_ORIGIN = "https://github.com/usaturn/maatlog-poc.git"


def git(repo: Path, *args: str) -> str:
    result = subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True)
    return result.stdout.strip()


def make_repo(path: Path) -> Path:
    path.mkdir(parents=True)
    subprocess.run(["git", "init", "-b", "main", str(path)], check=True, capture_output=True)
    git(path, "config", "user.name", "Test User")
    git(path, "config", "user.email", "test@example.com")
    return path.resolve()


def make_parent(path: Path) -> Path:
    parent = make_repo(path)
    (parent / ".gitignore").write_text("/reviews/\n", encoding="utf-8")
    git(parent, "add", ".gitignore")
    git(parent, "commit", "-m", "parent")
    git(parent, "remote", "add", "origin", PARENT_ORIGIN)
    return parent


def make_remote(tmp_path: Path) -> tuple[Path, str]:
    """bare remote に main と head ブランチ hogehoge を置き、refs/pull/3/head を head に向ける。"""
    work = make_repo(tmp_path / "remote-work")
    (work / "README.md").write_text("base\n", encoding="utf-8")
    git(work, "add", "README.md")
    git(work, "commit", "-m", "base")
    git(work, "switch", "-c", "hogehoge")
    (work / "change.txt").write_text("change\n", encoding="utf-8")
    git(work, "add", "change.txt")
    git(work, "commit", "-m", "change")
    head = git(work, "rev-parse", "HEAD")
    remote = tmp_path / "remote.git"
    subprocess.run(["git", "init", "--bare", "-b", "main", str(remote)], check=True, capture_output=True)
    git(work, "push", "-q", str(remote), "main", "hogehoge", "hogehoge:refs/pull/3/head")
    return remote.resolve(), head


def redirect(monkeypatch: pytest.MonkeyPatch, remote: Path, url: str) -> None:
    """GitHub の URL の fetch・clone をローカルの bare remote へ向ける（URL の文字列は変えない）。"""
    monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
    monkeypatch.setenv("GIT_CONFIG_KEY_0", f"url.{remote.as_uri()}.insteadOf")
    monkeypatch.setenv("GIT_CONFIG_VALUE_0", url)


def http(status: int, body: object) -> str:
    return f"HTTP/2.0 {status} Status\nContent-Type: application/json\n\n{json.dumps(body)}"


def pull(repository: str, number: int, head_ref: str) -> dict[str, Any]:
    return {
        "number": number,
        "html_url": f"https://github.com/{repository}/pull/{number}",
        "state": "open",
        "head": {
            "ref": head_ref,
            "sha": "a" * 40,
            "repo": {"full_name": repository},
        },
        "base": {
            "ref": "main",
            "repo": {"full_name": repository, "clone_url": f"https://github.com/{repository}.git"},
        },
    }


class FakeGh:
    """gh api -i の応答を API のパスごとに返す。"""

    def __init__(self, responses: dict[str, tuple[str, str]]) -> None:
        self.responses = responses

    def __call__(self, argv: Sequence[str]) -> subprocess.CompletedProcess[str]:
        assert list(argv[:3]) == ["gh", "api", "-i"], argv
        stdout, stderr = self.responses.get(argv[3], (http(404, {"message": "Not Found"}), ""))
        status = 0 if stdout.startswith("HTTP/2.0 2") else 1
        return subprocess.CompletedProcess(list(argv), status, stdout, stderr)


def gh_for(*pulls: dict[str, Any]) -> FakeGh:
    responses: dict[str, tuple[str, str]] = {}
    for item in pulls:
        repository = item["base"]["repo"]["full_name"]
        responses[f"repos/{repository}/pulls/{item['number']}"] = (http(200, item), "")
        responses[f"repos/{repository}"] = (http(200, {"full_name": repository}), "")
    return FakeGh(responses)


def error_code(excinfo: pytest.ExceptionInfo[Exception]) -> int:
    error: Any = excinfo.value
    return error.code


# 指定の解釈


def test_parse_number_url_and_reject_other() -> None:
    assert target.parse_pull_request_argument(
        "https://github.com/usaturn/wabun-rst-ulint/pull/3/files"
    ) == target.PullRequestArgument("usaturn/wabun-rst-ulint", 3)
    with pytest.raises(target.TargetError) as excinfo:
        target.parse_pull_request_argument("owner/repo#3")
    assert error_code(excinfo) == target.EXIT_USAGE


# resolve（pr-review）


def test_resolve_number_uses_parent_origin(tmp_path: Path) -> None:
    parent = make_parent(tmp_path / "parent")

    result = target.resolve("#4", parent_root=parent, runner=gh_for(pull("usaturn/maatlog-poc", 4, "fix/x")))

    assert result["repository"] == "usaturn/maatlog-poc"


def test_resolve_uses_canonical_repository_name(tmp_path: Path) -> None:
    parent = make_parent(tmp_path / "parent")
    gh = FakeGh({"repos/Usaturn/Maatlog/pulls/3": (http(200, pull("usaturn/maatlog", 3, "feat/x")), "")})

    result = target.resolve("https://github.com/Usaturn/Maatlog/pull/3", parent_root=parent, runner=gh)

    assert result["repository"] == "usaturn/maatlog"
    assert result["review_dir"] == str(target.review_directory(parent, "usaturn/maatlog", 3, "feat/x"))


def test_require_parent_root_needs_ignored_reviews(tmp_path: Path) -> None:
    parent = make_repo(tmp_path / "parent")
    (parent / "README.md").write_text("x\n", encoding="utf-8")
    git(parent, "add", "README.md")
    git(parent, "commit", "-m", "x")

    with pytest.raises(target.TargetError) as excinfo:
        target.require_parent_root(parent)

    assert error_code(excinfo) == target.EXIT_PARENT


def test_require_parent_root_rejects_linked_worktree(tmp_path: Path) -> None:
    parent = make_parent(tmp_path / "parent")
    linked = tmp_path / "linked"
    git(parent, "worktree", "add", "-q", "--detach", str(linked))

    with pytest.raises(target.TargetError) as excinfo:
        target.require_parent_root(linked)

    assert error_code(excinfo) == target.EXIT_PARENT


# レビューディレクトリの探索（review-fix-planning・review-verify）


def review_dir(parent: Path, *parts: str) -> Path:
    directory = parent.joinpath("reviews", *parts)
    directory.mkdir(parents=True)
    (directory / "model.md").write_text("review\n", encoding="utf-8")
    return directory


def test_find_review_directory_does_not_cross_repositories(tmp_path: Path) -> None:
    parent = make_parent(tmp_path / "parent")
    review_dir(parent, "usaturn", "maatlog", "#4-feat-x")

    with pytest.raises(target.TargetError) as excinfo:
        target.find_review_directory(
            "#4", parent_root=parent, for_planning=True, runner=gh_for(pull("usaturn/maatlog-poc", 4, "feat/x"))
        )

    assert error_code(excinfo) == target.EXIT_NO_REVIEW


def test_find_review_directory_lists_multiple_candidates(tmp_path: Path) -> None:
    parent = make_parent(tmp_path / "parent")
    review_dir(parent, "usaturn", "maatlog-poc", "#4-a")
    review_dir(parent, "usaturn", "maatlog-poc", "#4-b")

    with pytest.raises(target.TargetError) as excinfo:
        target.find_review_directory(
            "#4", parent_root=parent, for_planning=False, runner=gh_for(pull("usaturn/maatlog-poc", 4, "b"))
        )

    assert error_code(excinfo) == target.EXIT_AMBIGUOUS


def test_find_review_directory_rejects_other_owner(tmp_path: Path) -> None:
    parent = make_parent(tmp_path / "parent")

    with pytest.raises(target.TargetError) as excinfo:
        target.find_review_directory(
            "https://github.com/someone/x/pull/1",
            parent_root=parent,
            for_planning=True,
            runner=gh_for(pull("someone/x", 1, "y")),
        )

    assert error_code(excinfo) == target.EXIT_OWNER


def write_findings(directory: Path, repository: str, number: int, name: str = "m-0123456789ab.json") -> None:
    findings = directory / "findings"
    findings.mkdir(parents=True, exist_ok=True)
    document = {"pr": {"repository": repository, "number": number}}
    (findings / name).write_text(json.dumps(document), encoding="utf-8")


def test_find_review_directory_rejects_findings_for_another_pr(tmp_path: Path) -> None:
    parent = make_parent(tmp_path / "parent")
    directory = review_dir(parent, "usaturn", "maatlog-poc", "#4-feat-x")
    write_findings(directory, "usaturn/maatlog", 4)

    with pytest.raises(target.TargetError) as excinfo:
        target.find_review_directory(
            str(directory),
            parent_root=parent,
            for_planning=True,
            runner=gh_for(pull("usaturn/maatlog-poc", 4, "feat/x")),
        )

    assert error_code(excinfo) == target.EXIT_PATH


def test_find_review_directory_rejects_other_owner_path(tmp_path: Path) -> None:
    parent = make_parent(tmp_path / "parent")
    directory = review_dir(parent, "someone", "x", "#1-y")

    with pytest.raises(target.TargetError) as excinfo:
        target.find_review_directory(
            str(directory), parent_root=parent, for_planning=True, runner=gh_for(pull("someone/x", 1, "y"))
        )

    assert error_code(excinfo) == target.EXIT_OWNER


# 一時 clone


def clone_target(head_sha: str) -> Any:
    return target.CloneTarget.from_json(
        {
            "repository": "usaturn/wabun-rst-ulint",
            "number": 3,
            "head_ref": "hogehoge",
            "head_sha": head_sha,
            "head_repository": "usaturn/wabun-rst-ulint",
            "clone_url": "https://github.com/usaturn/wabun-rst-ulint.git",
        }
    )


def test_fetch_pull_head_preserves_tracking_refs_tags_and_fetch_head(tmp_path: Path) -> None:
    remote, head = make_remote(tmp_path)
    checkout = tmp_path / "source"
    subprocess.run(
        ["git", "clone", "--quiet", "--no-checkout", "--no-tags", str(remote), str(checkout)],
        check=True,
        capture_output=True,
    )
    git(checkout, "config", "--add", "remote.origin.fetch", "+refs/pull/*/head:refs/remotes/origin/pr-*")
    git(checkout, "config", "remote.origin.tagOpt", "--tags")
    git(remote, "update-ref", "refs/tags/published-after-clone", head)
    fetch_head = checkout / ".git" / "FETCH_HEAD"
    fetch_head.write_text("preserve caller fetch result\n", encoding="utf-8")
    before = git(
        checkout, "for-each-ref", "--format=%(refname) %(objectname)", "refs/heads", "refs/remotes", "refs/tags"
    )

    ref = target.fetch_pull_head(checkout, 3, head)

    assert git(checkout, "rev-parse", ref) == head
    assert (
        git(checkout, "for-each-ref", "--format=%(refname) %(objectname)", "refs/heads", "refs/remotes", "refs/tags")
        == before
    )
    assert fetch_head.read_text(encoding="utf-8") == "preserve caller fetch result\n"


def test_clone_for_fix_stops_when_head_moved(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    remote, _head = make_remote(tmp_path)
    redirect(monkeypatch, remote, "https://github.com/usaturn/wabun-rst-ulint.git")

    with pytest.raises(target.TargetError) as excinfo:
        target.clone_repository(clone_target("b" * 40), tmp_path / "clone", checkout_branch=True)

    assert error_code(excinfo) == target.EXIT_CLONE


def test_clone_target_rejects_clone_url_of_another_repository() -> None:
    with pytest.raises(target.TargetError) as excinfo:
        target.CloneTarget.from_json(
            {
                "repository": "usaturn/wabun-rst-ulint",
                "number": 3,
                "head_ref": "hogehoge",
                "head_sha": "a" * 40,
                "head_repository": "usaturn/wabun-rst-ulint",
                "clone_url": "https://github.com/someone/wabun-rst-ulint.git",
            }
        )

    assert error_code(excinfo) == target.EXIT_USAGE
