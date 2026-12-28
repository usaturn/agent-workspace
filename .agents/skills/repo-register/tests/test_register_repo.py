import importlib.util
import json
import shutil
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

from tools.test_support.repos import Workspace, create_workspace
from tools.workspace import load_registry, which
from tools.workspace.registry import parse_registry

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "register_repo.py"
SPEC = importlib.util.spec_from_file_location("register_repo", SCRIPT)
assert SPEC is not None and SPEC.loader is not None
register_repo = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = register_repo
SPEC.loader.exec_module(register_repo)
create_repo = register_repo.create_repo


def git(cwd: Path, *args: str) -> str:
    return subprocess.check_output(["git", "-C", str(cwd), *args], text=True).strip()


def bare_main(origin: Path) -> str:
    return git(origin, "rev-parse", "refs/heads/main")


@pytest.fixture
def isolated_git(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    config = tmp_path / "gitconfig"
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(config))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    for role in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{role}_NAME", "Repo Register Test")
        monkeypatch.setenv(f"GIT_{role}_EMAIL", "repo-register@example.invalid")
    return config


class FakeGh:
    def __init__(self, ws: Workspace, ws_repo: str) -> None:
        self.ws = ws
        self.ws_repo = ws_repo
        self.pr_url = f"https://github.com/{ws_repo}/pull/7"
        self.calls: list[tuple[str, ...]] = []
        self.branch: str | None = None
        self.body: str | None = None
        self.title: str | None = None
        self.merged = False
        self.conclusion = "SUCCESS"
        self.files = [
            {"filename": "projects.toml", "status": "modified"},
            {"filename": ".agents/projects/new-repo.md", "status": "added"},
        ]

    def __call__(self, args: Sequence[str], input_text: str | None = None) -> subprocess.CompletedProcess[str]:
        self.calls.append(tuple(args))
        if tuple(args[:3]) == ("pr", "view", self.pr_url):
            assert self.branch is not None
            view = {
                "headRefOid": git(self.ws.origin, "rev-parse", self.branch),
                "statusCheckRollup": [
                    {"__typename": "CheckRun", "name": "devenv", "status": "COMPLETED", "conclusion": self.conclusion}
                ],
            }
            return subprocess.CompletedProcess(args, 0, json.dumps(view), "")
        assert args[0] == "api"
        method, endpoint = (args[2], args[3]) if args[1] == "--method" else ("GET", args[1])
        url = urlsplit(endpoint)
        body: dict[str, object] = {} if input_text is None else json.loads(input_text)
        result = self.respond(method, url.path, parse_qs(url.query), body)
        return subprocess.CompletedProcess(args, 0, json.dumps(result), "")

    def pull(self) -> dict[str, object]:
        assert self.branch is not None
        repo = {"full_name": self.ws_repo}
        return {
            "number": 7,
            "html_url": self.pr_url,
            "title": self.title,
            "body": self.body,
            "state": "closed" if self.merged else "open",
            "merged": self.merged,
            "merged_at": "2026-11-22T00:00:00Z" if self.merged else None,
            "draft": False,
            "base": {"ref": "main", "repo": repo},
            "head": {"ref": self.branch, "repo": repo, "sha": git(self.ws.origin, "rev-parse", self.branch)},
        }

    def respond(self, method: str, path: str, query: dict[str, list[str]], body: dict[str, object]) -> object:
        if (method, path) == ("GET", "repos/usaturn/new-repo"):
            return {"id": 123, "full_name": "usaturn/new-repo"}
        if (method, path) == ("GET", "repos/usaturn/new-repo/actions/permissions"):
            return {"enabled": False}
        ws = f"repos/{self.ws_repo}"
        if (method, path) == ("GET", f"{ws}/pulls"):
            if self.branch is None or (self.merged and query.get("state") == ["open"]):
                return []
            return [self.pull()]
        if (method, path) == ("POST", f"{ws}/pulls"):
            self.branch, self.body, self.title = str(body["head"]), str(body["body"]), str(body["title"])
            return self.pull()
        if (method, path) == ("GET", f"{ws}/pulls/7"):
            return self.pull()
        if (method, path) == ("GET", f"{ws}/pulls/7/files"):
            return self.files
        if (method, path) == ("POST", f"{ws}/issues/7/comments"):
            return {"id": 8, "html_url": f"{self.pr_url}#issuecomment-8"}
        if (method, path) == ("PATCH", f"{ws}/git/refs/heads/main"):
            sha = str(body["sha"])
            assert body["force"] is False
            git(self.ws.origin, "merge-base", "--is-ancestor", "refs/heads/main", sha)
            git(self.ws.origin, "update-ref", "refs/heads/main", sha)
            self.merged = True
            return {"object": {"sha": sha}}
        raise AssertionError(f"予期しない API 呼び出し: {method} {path}")


def registration_fixture(tmp_path: Path, gitconfig: Path) -> tuple[Workspace, Path, FakeGh]:
    ws = create_workspace(tmp_path / "ws", projects=())
    clone = tmp_path / "update-ws"
    git(tmp_path, "clone", str(ws.origin), str(clone))
    issue_format = clone / ".agents/issue-format.md"
    issue_format.parent.mkdir()
    shutil.copyfile(SCRIPT.parents[3] / "issue-format.md", issue_format)
    verify = clone / "scripts/ci/verify-devenv.sh"
    verify.parent.mkdir(parents=True)
    verify.write_text("#!/usr/bin/env bash\nexit 0\n", encoding="utf-8")
    verify.chmod(0o755)
    registry = clone / "projects.toml"
    registry.write_text(
        registry.read_text(encoding="utf-8").replace(
            "ci_required = false", 'ci_required = true\nrequired_checks = ["devenv"]\nlocal_verify = "true"'
        ),
        encoding="utf-8",
    )
    git(clone, "add", ".agents/issue-format.md", "scripts/ci/verify-devenv.sh", "projects.toml")
    git(clone, "commit", "-m", "Add fixture verification and issue format")
    git(clone, "push", "origin", "HEAD:refs/heads/main")
    git(ws.root, "fetch", "origin")
    git(ws.root, "checkout", "-q", "--detach", "origin/main")

    source = tmp_path / "new-repo"
    remote = tmp_path / "new-repo.git"
    git(tmp_path, "init", "-b", "main", str(source))
    project_verify = source / "scripts/verify.sh"
    project_verify.parent.mkdir()
    shutil.copy(verify, project_verify)
    git(source, "add", "scripts/verify.sh")
    git(source, "commit", "-m", "Initial commit")
    git(tmp_path, "clone", "--bare", str(source), str(remote))
    git(
        tmp_path,
        "config",
        "--file",
        str(gitconfig),
        f"url.{remote.as_uri()}.insteadOf",
        "https://github.com/usaturn/new-repo.git",
    )

    work = tmp_path / "work"
    work.mkdir()
    head = bare_main(remote)
    now = "2026-11-22T00:00:00Z"
    create_repo.save_state(
        work,
        create_repo.State(
            inputs=create_repo.Inputs(
                owner="usaturn", name="new-repo", visibility="private", kind="generic", verify="./scripts/verify.sh"
            ),
            commit=head,
            scanned=head,
            pushed=head,
            create=create_repo.CreateRecord(
                attempted_at=now,
                nonce="fixture",
                repo_id=123,
                html_url="https://github.com/usaturn/new-repo",
                created_at=now,
            ),
            actions_disabled=True,
            completed_at=now,
        ),
    )
    ws_repo = parse_registry(ws.registry.read_text(encoding="utf-8")).workspace.repo
    return ws, work, FakeGh(ws, ws_repo)


def register_alias(gh: FakeGh, work: Path, name: str) -> tuple[int, dict[str, object]]:
    gh.files[1]["filename"] = f".agents/projects/{name}.md"
    return register_repo.execute(["--work-dir", str(work), "--project-name", name], gh=gh, workspace_root=gh.ws.root)


def test_other_checkout_allows_another_name(tmp_path: Path, isolated_git: Path) -> None:
    ws, work, gh = registration_fixture(tmp_path, isolated_git)
    occupied = ws.root / "projects/occupied"
    git(tmp_path, "clone", str(ws.origin), str(occupied))
    git(occupied, "remote", "set-url", "origin", "https://github.com/usaturn/other.git")
    original = (occupied / "projects.toml").read_bytes()

    code, result = register_alias(gh, work, "occupied")
    assert code == 2, result
    assert not (work / "register.json").exists()
    assert gh.branch is None

    code, result = register_alias(gh, work, "available")
    assert code == 0, result
    clone = ws.root / "projects/available"
    located = which(load_registry(ws.registry), clone)
    assert located.checkout == clone and located.entry.repo == "usaturn/new-repo"
    assert (occupied / "projects.toml").read_bytes() == original


def test_registered_path_blocks_the_name(tmp_path: Path, isolated_git: Path) -> None:
    _, work, gh = registration_fixture(tmp_path, isolated_git)
    # 親の checkout は古いまま、取り込み先だけで別の登録がパスを使い始める。
    update = tmp_path / "update-ws"
    with (update / "projects.toml").open("a", encoding="utf-8") as registry:
        registry.write('\n[projects.other]\nrepo = "usaturn/other"\nverify = "true"\npath = "projects/reserved"\n')
    git(update, "commit", "-m", "Reserve a clone path", "--", "projects.toml")
    git(update, "push", "origin", "HEAD:refs/heads/main")

    code, result = register_alias(gh, work, "reserved")
    assert code == 2, result
    assert not (work / "register.json").exists()
    assert gh.branch is None


def test_skipped_required_check_reports_the_pr_and_never_moves_main(tmp_path: Path, isolated_git: Path) -> None:
    ws, work, gh = registration_fixture(tmp_path, isolated_git)
    gh.conclusion = "SKIPPED"
    main_before = bare_main(ws.origin)
    code, out = register_repo.execute(["--work-dir", str(work)], gh=gh, workspace_root=ws.root)
    assert code == 1 and out["stage"] == "verify", out
    assert out["pr_url"] == f"https://github.com/{gh.ws_repo}/pull/7"
    assert sum(call[:4] == ("api", "--method", "POST", f"repos/{gh.ws_repo}/pulls") for call in gh.calls) == 1
    assert not any("git/refs/heads/main" in arg for call in gh.calls for arg in call)
    assert bare_main(ws.origin) == main_before


def test_extra_file_in_the_pr_never_moves_main(tmp_path: Path, isolated_git: Path) -> None:
    ws, work, gh = registration_fixture(tmp_path, isolated_git)
    gh.files.append({"filename": "tools/workspace/registry.py", "status": "modified"})
    main_before = bare_main(ws.origin)
    code, out = register_repo.execute(["--work-dir", str(work)], gh=gh, workspace_root=ws.root)
    assert code == 1 and out["stage"] == "merge", out
    assert out["pr_url"] == gh.pr_url
    assert ("api", f"repos/{gh.ws_repo}/pulls/7/files") in gh.calls
    assert not any("git/refs/heads/main" in arg for call in gh.calls for arg in call)
    assert bare_main(ws.origin) == main_before


def test_local_commit_in_the_main_worktree_stops_the_update(tmp_path: Path, isolated_git: Path) -> None:
    ws, work, gh = registration_fixture(tmp_path, isolated_git)
    local = ws.root / "LOCAL.md"
    local.write_text("Local work\n", encoding="utf-8")
    git(ws.root, "add", "LOCAL.md")
    git(ws.root, "commit", "-m", "Keep local work in detached HEAD")
    local_head = git(ws.root, "rev-parse", "HEAD")

    code, out = register_repo.execute(["--work-dir", str(work)], gh=gh, workspace_root=ws.root)

    assert code == 1 and out["stage"] == "update-main", out
    assert git(ws.root, "rev-parse", "HEAD") == local_head
    assert local.is_file()


def test_pr_not_created_by_the_helper_never_moves_main(tmp_path: Path, isolated_git: Path) -> None:
    ws, work, gh = registration_fixture(tmp_path, isolated_git)

    class FailedPostGh(FakeGh):
        sent: dict[str, object] | None = None

        def __call__(self, args: Sequence[str], input_text: str | None = None) -> subprocess.CompletedProcess[str]:
            if tuple(args[:4]) == ("api", "--method", "POST", f"repos/{self.ws_repo}/pulls"):
                self.calls.append(tuple(args))
                assert input_text is not None
                FailedPostGh.sent = json.loads(input_text)
                return subprocess.CompletedProcess(args, 1, "", "HTTP 502")
            return super().__call__(args, input_text)

    failing = FailedPostGh(ws, gh.ws_repo)
    code, out = register_repo.execute(["--work-dir", str(work)], gh=failing, workspace_root=ws.root)
    assert code == 1 and out["stage"] == "pr", out
    sent = FailedPostGh.sent
    assert sent is not None

    # 人が同じ branch・同じタイトルで PR を開く。作業領域に helper の本文が残っていれば、それを使う。
    left = sorted(work.rglob("body.md"))
    manual = FakeGh(ws, gh.ws_repo)
    manual.branch, manual.title = str(sent["head"]), str(sent["title"])
    manual.body = left[0].read_text(encoding="utf-8") if left else "Manually opened registration PR"
    main_before = bare_main(ws.origin)
    code, out = register_repo.execute(["--work-dir", str(work)], gh=manual, workspace_root=ws.root)

    assert code == 1 and out["stage"] == "pr", out
    assert out["pr_url"] == manual.pr_url
    assert json.loads((work / "register.json").read_text(encoding="utf-8"))["pr"] is None
    assert not any(arg.endswith("/comments") or "git/refs/heads/main" in arg for call in manual.calls for arg in call)
    assert bare_main(ws.origin) == main_before
