"""上流宛て PR の作成と、外部への操作前に行う検査を確かめる。"""

import importlib.util
import json
import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType
from typing import cast

import pytest

from tools.test_support.registry import point_origin, write_registry
from tools.workspace import load_registry

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
FORK = "usaturn/resoloop"
UPSTREAM = "orange3134/resoloop"
BASE = "release/2.x"
HEAD = "feat/issue-12-x"
HEAD_SHA = "a" * 40
TITLE = "題名\n補足"


def _load_script(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(f"{name}_upstream_pr_test", SCRIPTS / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


run_record = _load_script("run_record")
base_info = _load_script("base_info")

FAKE_GH = r"""#!/usr/bin/env python3
import json
import os
import sys
from pathlib import Path
from urllib.parse import unquote

argv = sys.argv[1:]
call = {"argv": argv}
try:
    if argv[:1] == ["api"] and "--input" in argv:
        call["payload"] = json.loads(Path(argv[argv.index("--input") + 1]).read_text(encoding="utf-8"))
finally:
    with Path(os.environ["FAKE_GH_LOG"]).open("a", encoding="utf-8") as log:
        log.write(json.dumps(call) + "\n")
prs = Path(os.environ["FAKE_GH_PRS"])
if argv[:2] == ["pr", "list"]:
    if "FAKE_GH_REGISTRY" in os.environ:
        registry = Path(os.environ["FAKE_GH_REGISTRY"])
        lines = registry.read_text(encoding="utf-8").splitlines(keepends=True)
        registry.write_text("".join(line for line in lines if not line.startswith("upstream =")), encoding="utf-8")
    print(prs.read_text(encoding="utf-8"))
    raise SystemExit(0)
if argv[:1] == ["api"] and "POST" not in argv:
    endpoint = next(arg for arg in argv if arg.startswith("repos/"))
    repository, _, branch = endpoint.removeprefix("repos/").partition("/git/ref/heads/")
    hostname = argv[argv.index("--hostname") + 1] if "--hostname" in argv else os.environ.get("GH_HOST", "github.com")
    sha = json.loads(os.environ["FAKE_GH_REFS"]).get(repository)
    if hostname != "github.com" or not branch or sha is None:
        raise SystemExit(1)
    print(json.dumps({"ref": f"refs/heads/{unquote(branch)}", "object": {"sha": sha}}))
    raise SystemExit(0)
if argv[:1] == ["api"] and "POST" in argv:
    endpoint = next(arg for arg in argv if arg.startswith("repos/"))
    _, owner, name, _ = endpoint.split("/")
    payload = call["payload"]
    head_owner, head = payload["head"].split(":", 1)
    pr = {
        "number": 17, "url": f"https://github.com/{owner}/{name}/pull/17",
        "state": "OPEN", "baseRefName": payload["base"], "headRefName": head,
        "headRefOid": os.environ["FAKE_GH_HEAD_SHA"], "isCrossRepository": True,
        "headRepositoryOwner": {"login": head_owner}, "headRepository": {"name": name},
    }
    other_fork = {**pr, "number": 16, "url": f"https://github.com/{owner}/{name}/pull/16",
                  "headRepositoryOwner": {"login": "unrelated"}}
    current = json.loads(prs.read_text(encoding="utf-8"))
    prs.write_text(json.dumps([*current, other_fork, pr]), encoding="utf-8")
    print(json.dumps({"html_url": pr["url"]}))
    raise SystemExit(0)
raise SystemExit(2)
"""


@dataclass(frozen=True)
class _GhCall:
    argv: list[str]
    payload: dict[str, str] | None = None

    @property
    def creates_pr(self) -> bool:
        return self.argv[:2] == ["pr", "create"] or (self.argv[:1] == ["api"] and "POST" in self.argv)


@pytest.fixture
def gh_log(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    gh = bin_dir / "gh"
    gh.write_text(FAKE_GH, encoding="utf-8")
    gh.chmod(0o700)
    log = tmp_path / "gh.jsonl"
    prs = tmp_path / "prs.json"
    prs.write_text("[]", encoding="utf-8")
    monkeypatch.setenv("PATH", str(bin_dir), prepend=os.pathsep)
    monkeypatch.setenv("FAKE_GH_LOG", str(log))
    monkeypatch.setenv("FAKE_GH_PRS", str(prs))
    monkeypatch.setenv("FAKE_GH_HEAD_SHA", HEAD_SHA)
    monkeypatch.setenv("FAKE_GH_REFS", json.dumps({FORK: HEAD_SHA}))
    return log


def _gh_calls(log: Path) -> list[_GhCall]:
    if not log.exists():
        return []
    return [_GhCall(**json.loads(line)) for line in log.read_text(encoding="utf-8").splitlines()]


def _registry(path: Path, upstream: str | None, monkeypatch: pytest.MonkeyPatch) -> None:
    _git(path.parent, "init")  # load_registry は一覧の場所から main worktree を求める。
    project = {"repo": FORK, "verify": "./scripts/verify.sh"}
    if upstream is not None:
        project["upstream"] = upstream
    write_registry(path, workspace_repo="usaturn/agent-workspace", projects={"resoloop": project})
    monkeypatch.setattr(run_record, "_publish_registry", lambda: load_registry(path))
    monkeypatch.setattr(base_info, "load_publish_registry", lambda: load_registry(path))


def _write_base(path: Path) -> None:
    path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "remote": "upstream",
                "branch": BASE,
                "ref": f"refs/heads/{BASE}",
                "sha": "b" * 40,
                "source": "option",
                "resolved_at": 1,
                "repository": UPSTREAM,
            }
        ),
        encoding="utf-8",
    )


def _target_args(base_json: Path) -> list[str]:
    return ["--repo", UPSTREAM, "--head-repo", FORK, "--base", BASE, "--base-info", str(base_json)]


def _create_args(base_json: Path, body: Path, output: Path) -> list[str]:
    body.write_text("日本語の本文\n\n複数行の説明。\n", encoding="utf-8")
    return [
        "pr-create",
        *_target_args(base_json),
        "--head",
        HEAD,
        "--head-sha",
        HEAD_SHA,
        "--title",
        TITLE,
        "--body-file",
        str(body),
        "--output",
        str(output),
        "--reread-interval",
        "0",
    ]


@pytest.mark.parametrize("upstream", [None, "someone/other"])
def test_pr_create_to_an_undeclared_upstream_writes_nothing(
    upstream: str | None,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    gh_log: Path,
) -> None:
    _registry(tmp_path / "projects.toml", upstream, monkeypatch)
    base_json = tmp_path / "base.json"
    _write_base(base_json)
    output = tmp_path / "pr.json"

    assert run_record.main(_create_args(base_json, tmp_path / "body.md", output)) == 2
    assert json.loads(capsys.readouterr().out)["status"] == "rejected"
    assert _gh_calls(gh_log) == []
    assert not output.exists()


def test_pr_create_rechecks_the_declaration_right_before_creating(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], gh_log: Path
) -> None:
    registry = tmp_path / "projects.toml"
    _registry(registry, UPSTREAM, monkeypatch)
    monkeypatch.setenv("FAKE_GH_REGISTRY", str(registry))
    base_json = tmp_path / "base.json"
    _write_base(base_json)
    output = tmp_path / "pr.json"

    assert run_record.main(_create_args(base_json, tmp_path / "body.md", output)) == 2
    assert json.loads(capsys.readouterr().out)["status"] == "rejected"
    calls = _gh_calls(gh_log)
    assert any(call.argv[:2] == ["pr", "list"] for call in calls)
    assert not any(call.argv[:1] == ["api"] or call.creates_pr for call in calls)
    assert not output.exists()


def test_upstream_pr_does_not_create_when_only_the_upstream_has_the_expected_head(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, gh_log: Path
) -> None:
    _registry(tmp_path / "projects.toml", UPSTREAM, monkeypatch)
    monkeypatch.setenv("FAKE_GH_REFS", json.dumps({FORK: "b" * 40, UPSTREAM: HEAD_SHA}))
    base_json = tmp_path / "base.json"
    _write_base(base_json)
    output = tmp_path / "pr.json"

    code = run_record.main(_create_args(base_json, tmp_path / "body.md", output))

    assert not any(call.creates_pr for call in _gh_calls(gh_log))
    assert not output.exists()
    assert code != 0


def _git(checkout: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(checkout), *args], check=True, capture_output=True, text=True)


def _github_url(repo: str) -> str:
    return f"https://github.com/{repo}.git"


def test_upstream_pr_targets_the_declared_upstream_branch_and_fork_head(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], gh_log: Path
) -> None:
    _registry(tmp_path / "projects.toml", UPSTREAM, monkeypatch)
    monkeypatch.setenv("GIT_ALLOW_PROTOCOL", "file")
    monkeypatch.setenv("GH_HOST", "example.invalid")
    fork = tmp_path / "fork.git"
    upstream = tmp_path / "upstream.git"
    seed = tmp_path / "seed"
    checkout = tmp_path / "checkout"
    _git(tmp_path, "init", "--bare", "--initial-branch", "main", str(fork))
    _git(tmp_path, "init", "--bare", "--initial-branch", BASE, str(upstream))
    _git(tmp_path, "init", "--initial-branch", BASE, str(seed))
    _git(seed, "-c", "user.name=Test", "-c", "user.email=test@example.com", "commit", "--allow-empty", "-m", "base")
    _git(fork, "fetch", str(seed), "HEAD:refs/heads/main")
    _git(upstream, "fetch", str(seed), f"HEAD:refs/heads/{BASE}")
    _git(tmp_path, "clone", str(fork), str(checkout))
    point_origin(checkout, github_repo=FORK)
    _git(checkout, "remote", "add", "upstream", _github_url(UPSTREAM))
    _git(checkout, "config", f"url.{upstream.as_uri()}.insteadOf", _github_url(UPSTREAM))
    _git(checkout, "fetch", "upstream", "+refs/heads/*:refs/remotes/upstream/*")
    base_json = tmp_path / "base.json"
    base_info.resolve(checkout, f"upstream:{BASE}", "option", 12, base_json)
    body = tmp_path / "body.md"

    code = run_record.main(_create_args(base_json, body, tmp_path / "pr.json"))
    result = json.loads(capsys.readouterr().out)
    assert code == 0 and result["status"] == "created"
    assert result["pr"]["base"] == BASE
    assert result["pr"]["head"] == HEAD and result["pr"]["head_sha"] == HEAD_SHA
    assert result["pr"]["url"].startswith(f"https://github.com/{UPSTREAM}/pull/")
    calls = _gh_calls(gh_log)
    for call in calls:
        if call.argv[:2] == ["pr", "list"]:
            assert call.argv[call.argv.index("--repo") + 1] == f"github.com/{UPSTREAM}"
    (create,) = [call for call in calls if call.creates_pr]
    assert f"repos/{UPSTREAM}/pulls" in create.argv
    assert create.argv[create.argv.index("--hostname") + 1] == "github.com"
    assert create.payload is not None
    assert create.payload["head"] == f"{FORK.split('/')[0]}:{HEAD}"
    assert create.payload["base"] == BASE
    assert create.payload["title"] == TITLE
    assert create.payload["body"] == body.read_text(encoding="utf-8")
    assert "head_repo" not in create.payload


def test_pr_check_rejects_an_upstream_run_whose_push_url_is_not_the_fork(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _registry(tmp_path / "projects.toml", UPSTREAM, monkeypatch)
    checkout = tmp_path / "checkout"
    _git(tmp_path, "init", str(checkout))
    _git(checkout, "remote", "add", "origin", _github_url(FORK))
    _git(checkout, "remote", "add", "upstream", _github_url(UPSTREAM))
    base_json = tmp_path / "base.json"
    _write_base(base_json)
    args = ["pr-check", *_target_args(base_json), "--checkout", str(checkout)]

    assert run_record.main(args) == 0
    assert json.loads(capsys.readouterr().out)["push_checked"] is True

    _git(checkout, "config", "remote.origin.pushurl", _github_url(UPSTREAM))
    assert run_record.main(args) == 2
    errors = cast(list[dict[str, str]], json.loads(capsys.readouterr().out)["rejection"]["errors"])
    assert [error["check"] for error in errors] == ["push_destination"]
