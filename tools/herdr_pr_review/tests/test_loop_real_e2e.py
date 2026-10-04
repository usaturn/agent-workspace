"""herdr-pr-review --loop の 1 巡を、実環境の形の入力と環境で CLI の入口から通す E2E（#490）。

test_loop_e2e.py は Git・PR・worker 側の Git を fake で置き換えて状態遷移を網羅する。この E2E は、
本物の GitPrAdapter・owned worktree・検証コマンドの起動・ローカル bare remote への git push で 1 巡を通す。
差し替えるのは GitHub の API と URL、Herdr、時計、fixture と一致しない checkout の結び付けだけである。
"""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import tempfile
from collections.abc import Callable, Mapping, Sequence
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import cast

import pytest

import tools.herdr_pr_review.cli as cli
import tools.herdr_pr_review.loop_artifacts as loop_artifacts
import tools.herdr_pr_review.loop_worker as loop_worker
from tools.herdr_pr_review.fake_herdr import AgentScript, FakeClock, FakeHerdr
from tools.herdr_pr_review.herdr import AgentInfo, HerdrClient
from tools.herdr_pr_review.loop_git import GitPrAdapter, run_command
from tools.herdr_pr_review.loop_github import GitHubFinalizationAdapter
from tools.herdr_pr_review.loop_models import LoopEventKind, LoopPlan, LoopStatus, LoopSummary, ReviewManifest
from tools.herdr_pr_review.loop_store import LoopRunRecord, LoopStore
from tools.herdr_pr_review.loop_worker import WorkerRequest
from tools.herdr_pr_review.tests.test_loop_github import validate_relation_query
from tools.test_support.repos import ParentRepo, SubmoduleState, create_parent_repo
from tools.test_support.texts import FINDING_CONTENT, FINDING_REASON
from tools.test_support.uv import offline_uv_env

PARENT_REPOSITORY = "usaturn/maatlog-poc"
PUBLIC_REPOSITORY = "usaturn/maatlog"
_IDENTITY = ("-c", "user.name=Loop E2E", "-c", "user.email=loop-e2e@example.invalid", "-c", "commit.gpgsign=false")
_GITIGNORE = "/tmp/\n/reviews/\n/docs_draft/\n.venv/\n__pycache__/\n.pytest_cache/\n.ruff_cache/\n"
# worktree に何も書かず、変更後の値と、実行した場所（owned worktree）だけを確かめる。
_VERIFY_SCRIPT = (
    "#!/bin/sh\nset -eu\ngrep -qx \"VALUE = 'after'\" src/module.py\nprintf 'verified in %s\\n' \"$(pwd -P)\"\n"
)
_PLAN_TEXT = "採用する。\r\n\t- owned worktree の `src/module.py` を直す\n\t- 検証は PR の script で確かめる\n"


def _git(cwd: Path, *args: str) -> str:
    result = subprocess.run(["git", *_IDENTITY, "-C", str(cwd), *args], check=True, capture_output=True, text=True)
    return result.stdout.rstrip("\n")


def _bare(remote: Path, *args: str) -> str:
    result = subprocess.run(["git", "--git-dir", str(remote), *args], check=True, capture_output=True, text=True)
    return result.stdout.strip()


@dataclass(frozen=True)
class PullRequestCase:
    repository: str
    number: int
    branch: str
    remote: Path
    base_sha: str
    script_argv: tuple[str, ...]

    @property
    def cli_target(self) -> str:
        return str(self.number) if self.repository == PARENT_REPOSITORY else f"{self.repository}#{self.number}"


@dataclass(frozen=True)
class LoopFixture:
    parent: ParentRepo
    remotes: Mapping[str, Path]
    pulls: Mapping[str, PullRequestCase]


def _push_pull_request(remote: Path, clone: Path, *, branch: str, script: str) -> str:
    """別の clone で PR head を作って remote へ push する。main checkout はこの commit を持たない。"""
    _git(clone.parent, "clone", "-q", str(remote), str(clone))
    (clone / "src").mkdir()
    (clone / "src" / "module.py").write_text("VALUE = 'before'\n", encoding="utf-8")
    (clone / "tests").mkdir()
    (clone / "tests" / "test_module.py").write_text(
        "from pathlib import Path\n\n\ndef test_value() -> None:\n"
        "    assert \"VALUE = 'after'\" in Path('src/module.py').read_text(encoding='utf-8')\n",
        encoding="utf-8",
    )
    path = clone / script
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(_VERIFY_SCRIPT, encoding="utf-8")
    path.chmod(0o755)
    _git(clone, "add", "src/module.py", "tests/test_module.py", script)
    _git(clone, "commit", "-qm", "PR head before the loop")
    _git(clone, "push", "-q", "origin", f"HEAD:refs/heads/{branch}")
    return _git(clone, "rev-parse", "HEAD")


def build_fixture(base: Path) -> LoopFixture:
    """`+` 状態の public submodule を持つ親に、GitHub 形の URL・ignore・PR branch を足す（Spec §4.3）。"""
    parent = create_parent_repo(base / "repo", submodule_state=SubmoduleState.DIVERGED)
    root = parent.root
    # 実際の Dev Container と同じ GitHub の URL にする。ループのコードは submodule を fetch しない。
    _git(root, "config", "-f", ".gitmodules", "submodule.public.url", f"https://github.com/{PUBLIC_REPOSITORY}.git")
    (root / ".gitignore").write_text(_GITIGNORE, encoding="utf-8")
    _git(root, "add", ".gitmodules", ".gitignore")
    _git(root, "commit", "-qm", "real-shaped remotes and ignores")
    _git(root, "push", "-q", "origin", "HEAD:refs/heads/main")
    _git(root, "submodule", "sync", "-q")
    _git(root, "remote", "set-url", "origin", f"https://github.com/{PARENT_REPOSITORY}.git")
    for key, value in (
        ("user.name", "Loop E2E"),
        ("user.email", "loop-e2e@example.invalid"),
        ("commit.gpgsign", "false"),
    ):
        _git(root / "public", "config", key, value)
    clones = base / "contributors"
    clones.mkdir()
    parent_head = _push_pull_request(
        parent.origin, clones / "parent", branch="feature/loop", script="scripts/ci/verify-devenv.sh"
    )
    public_head = _push_pull_request(
        parent.public_origin, clones / "public", branch="feature/public-loop", script="scripts/ci/verify.sh"
    )
    return LoopFixture(
        parent=parent,
        remotes={PARENT_REPOSITORY: parent.origin, PUBLIC_REPOSITORY: parent.public_origin},
        pulls={
            PARENT_REPOSITORY: PullRequestCase(
                PARENT_REPOSITORY, 482, "feature/loop", parent.origin, parent_head, ("./scripts/ci/verify-devenv.sh",)
            ),
            PUBLIC_REPOSITORY: PullRequestCase(
                PUBLIC_REPOSITORY,
                77,
                "feature/public-loop",
                parent.public_origin,
                public_head,
                ("./scripts/ci/verify.sh", "quick"),
            ),
        },
    )


class FakeGitHub:
    """GitHub の API と URL だけをローカルの bare remote に置き換える（Spec §4.4）。"""

    def __init__(self, remotes: Mapping[str, Path], pulls: Mapping[tuple[str, int], str]) -> None:
        self.remotes = dict(remotes)
        self.urls = {f"https://github.com/{name}.git": str(path) for name, path in remotes.items()}
        self.pulls = dict(pulls)
        self.comments: dict[tuple[str, int], list[dict[str, object]]] = {}
        self.redirected: list[tuple[str, ...]] = []
        self._next_id = 9000
        self.merged: dict[tuple[str, int], str] = {}

    def head(self, repository: str, number: int) -> str:
        return _bare(self.remotes[repository], "rev-parse", f"refs/heads/{self.pulls[(repository, number)]}")

    @staticmethod
    def _result(argv: Sequence[str], payload: object) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(list(argv), 0, json.dumps(payload), "")

    def _pull_request(self, argv: Sequence[str]) -> subprocess.CompletedProcess[str]:
        number = int(argv[3])
        repository = argv[list(argv).index("--repo") + 1]
        name = repository.split("/")[1]
        payload: dict[str, object] = {
            "number": number,
            "state": "MERGED" if (repository, number) in self.merged else "OPEN",
            "headRefName": self.pulls[(repository, number)],
            "baseRefName": "main",
            "headRefOid": self.head(repository, number),
            "headRepository": {"id": f"R_{name}", "name": name, "nameWithOwner": repository},
            "url": f"https://github.com/{repository}/pull/{number}",
            "changedFiles": len(self._files(repository, number)),
        }
        fields = argv[list(argv).index("--json") + 1].split(",")
        return self._result(argv, {field: payload[field] for field in fields})

    def runner(
        self,
        argv: Sequence[str],
        *,
        cwd: Path | None = None,
        check: bool = True,
        shell: bool = False,
        timeout: float | None = None,
        env: Mapping[str, str] | None = None,
    ) -> subprocess.CompletedProcess[str]:
        if list(argv[:3]) == ["gh", "pr", "view"]:
            return self._pull_request(argv)
        if list(argv[:2]) == ["gh", "api"]:
            return self._finalization_api(argv)
        if argv[0] == "gh":
            raise AssertionError(f"unexpected GitHub API call: {argv}")
        translated = [self.urls.get(argument, argument) for argument in argv]
        if translated != list(argv):
            self.redirected.append(tuple(argv))
        return run_command(translated, cwd=cwd, check=check, shell=shell, timeout=timeout, env=env)

    def _files(self, repository: str, number: int) -> list[dict[str, str]]:
        remote = self.remotes[repository]
        # Keep the base before merge for this controlled fixture's complete PR diff.
        head = self.head(repository, number)
        base = _bare(remote, "merge-base", "refs/heads/main", head)
        return [{"filename": path} for path in _bare(remote, "diff", "--name-only", base, head).splitlines()]

    def _finalization_api(self, argv: Sequence[str]) -> subprocess.CompletedProcess[str]:
        endpoint = argv[2]
        if endpoint == "graphql":
            repository = next(value.removeprefix("owner=") for value in argv if value.startswith("owner="))
            assert repository == "usaturn"
            name = next(value.removeprefix("name=") for value in argv if value.startswith("name="))
            number = int(next(value.removeprefix("number=") for value in argv if value.startswith("number=")))
            query = next(value.removeprefix("query=") for value in argv if value.startswith("query="))
            relation = validate_relation_query(query)
            return self._result(
                argv,
                {
                    "data": {
                        "repository": {
                            "pullRequest": {
                                "number": number,
                                "url": f"https://github.com/usaturn/{name}/pull/{number}",
                                relation: {"nodes": [], "pageInfo": {"hasNextPage": False, "endCursor": None}},
                            }
                        }
                    }
                },
            )
        parts = endpoint.split("/")
        assert parts[:1] == ["repos"]
        repository = f"{parts[1]}/{parts[2]}"
        remote = self.remotes[repository]
        if parts[3] == "commits":
            sha = parts[4]
            if parts[5].startswith("check-runs"):
                return self._result(
                    argv,
                    [
                        {
                            "total_count": 1,
                            "check_runs": [
                                {"name": "CI", "head_sha": sha, "status": "completed", "conclusion": "success"}
                            ],
                        }
                    ],
                )
            status_payload: list[dict[str, object]] = [{"sha": sha, "total_count": 0, "statuses": []}]
            return self._result(argv, status_payload)
        assert parts[3] == "pulls"
        number = int(parts[4])
        head = self.head(repository, number)
        if len(parts) > 5 and parts[5].startswith("files"):
            return self._result(argv, [self._files(repository, number)])
        if len(parts) > 5 and parts[5] == "merge":
            assert "sha=" + head in argv and "merge_method=merge" in argv
            assert (repository, number) not in self.merged
            tree = _bare(remote, "rev-parse", f"{head}^{{tree}}")
            base = _bare(remote, "rev-parse", "refs/heads/main")
            completed = subprocess.run(
                [
                    "git",
                    *_IDENTITY,
                    "--git-dir",
                    str(remote),
                    "commit-tree",
                    tree,
                    "-p",
                    base,
                    "-p",
                    head,
                    "-m",
                    "Fake GitHub normal merge",
                ],
                check=True,
                capture_output=True,
                text=True,
            )
            merge = completed.stdout.strip()
            _bare(remote, "update-ref", "refs/heads/main", merge, base)
            self.merged[(repository, number)] = merge
            return self._result(argv, {"merged": True, "sha": merge})
        return self._result(
            argv,
            {
                "number": number,
                "html_url": f"https://github.com/{repository}/pull/{number}",
                "base": {"ref": "main", "sha": "c" * 40},
                "head": {"repo": {"full_name": repository}, "ref": self.pulls[(repository, number)], "sha": head},
                "merged": (repository, number) in self.merged,
                "state": "closed" if (repository, number) in self.merged else "open",
                "draft": False,
                "mergeable": True,
                "mergeable_state": "clean",
                "merge_commit_sha": self.merged.get((repository, number)),
            },
        )

    def comment_runner(
        self, args: Sequence[str], *, input_text: str | None = None, cwd: Path | None = None
    ) -> subprocess.CompletedProcess[str]:
        argv = list(args)
        if argv[:3] == ["gh", "pr", "view"]:
            return self._pull_request(argv)
        if argv[:2] != ["gh", "api"]:
            raise AssertionError(f"unexpected comment command: {argv}")
        if "--method" not in argv:
            _, owner, name, _, number, _ = argv[-1].split("/")
            return self._result(argv, [self.comments.get((f"{owner}/{name}", int(number)), [])])
        method = argv[argv.index("--method") + 1]
        parts = argv[argv.index("--method") + 2].split("/")
        body = json.loads(input_text or "{}")["body"]
        if method == "POST":
            key = (f"{parts[1]}/{parts[2]}", int(parts[4]))
            self._next_id += 1
            comment: dict[str, object] = {
                "id": self._next_id,
                "author_association": "OWNER",
                "body": body,
                "html_url": f"https://github.com/{key[0]}/pull/{key[1]}#issuecomment-{self._next_id}",
            }
            self.comments.setdefault(key, []).append(comment)
            return self._result(argv, comment)
        for comments in self.comments.values():
            for existing in comments:
                if method == "PATCH" and existing["id"] == int(parts[-1]):
                    existing["body"] = body
                    return self._result(argv, existing)
        raise AssertionError(f"unexpected comment write: {argv}")


class WorkerScript:
    """prompt を受けた worker として、実際の worker と同じ helper を `loop_worker.main` で呼ぶ（Spec §4.5）。"""

    def __init__(self, *, root: Path, sessions: list[Path], verification_argv: Sequence[Sequence[str]]) -> None:
        self.root = root
        self.sessions = sessions
        self.verification_argv = [list(argv) for argv in verification_argv]
        self.calls: list[tuple[str, str, int]] = []
        self.failures: list[str] = []
        self.plans: list[LoopPlan] = []
        self.executor_worktrees: list[Path] = []

    def _current_request(self, prompt: str) -> tuple[Path, WorkerRequest]:
        (session,) = self.sessions
        (ledger,) = tuple(session.glob("*.json"))
        record = LoopStore(self.root, session_dir_factory=lambda _root, _topic: session).load_run(ledger.stem)
        path = session / record.current_worker_requests[-1].path
        assert str(path) in prompt, "the worker must find its controller request in the prompt"
        return path, WorkerRequest.model_validate_json(path.read_text(encoding="utf-8"))

    def _helper(
        self, role: str, command: str, request: Path, *options: str, stdin: str = ""
    ) -> dict[str, object] | None:
        stdout, stderr = io.StringIO(), io.StringIO()
        original = sys.stdin
        sys.stdin = io.StringIO(stdin)
        try:
            with redirect_stdout(stdout), redirect_stderr(stderr):
                code = loop_worker.main([command, "--request", str(request), "--main-root", str(self.root), *options])
        finally:
            sys.stdin = original
        self.calls.append((role, command, code))
        if code != 0:
            self.failures.append(stderr.getvalue())
            return None
        return cast(dict[str, object], json.loads(stdout.getvalue()))

    def _stop(self, role: str, request: Path, reason: str) -> None:
        # skill の「停止時の記録」: fail を一度だけ呼ぶ。helper が既に失敗を記録していれば拒否される。
        self._helper(role, "fail", request, "--reason", reason)

    def __call__(self, prompt: str) -> None:
        request_path, request = self._current_request(prompt)
        input_path = self.sessions[0] / request.input_path
        if request.role == "reviewer":
            self._review(request_path, input_path, request.context.round_number)
        elif request.role == "planner":
            self._plan(request_path, input_path)
        else:
            self._implement(request_path, input_path)

    def _review(self, request: Path, input_path: Path, round_number: int) -> None:
        prepared = self._helper("reviewer", "review-prepare", request, "--model-name", "fake-reviewer")
        if prepared is None:
            return self._stop("reviewer", request, "review-prepare rejected the request")
        findings = [] if round_number else [{"id": "F1", "content": FINDING_CONTENT}]
        body = "".join(f"\n## {finding['id']}\n\n{finding['content']}" for finding in findings)
        Path(str(prepared["draft"])).write_text(f"# E2E review\n{body}\n", encoding="utf-8")
        payload = json.dumps({"schema_version": 1, "findings": findings}, ensure_ascii=False)
        if self._helper("reviewer", "input-write", request, stdin=payload) is None:
            return self._stop("reviewer", request, "input-write rejected the review findings")
        state = str(prepared["state_file"])
        if (
            self._helper("reviewer", "review-complete", request, "--state", state, "--findings", str(input_path))
            is None
        ):
            self._stop("reviewer", request, "review-complete rejected the review")

    def _plan(self, request: Path, input_path: Path) -> None:
        inspected = self._helper("planner", "request-inspect", request)
        assert inspected is not None
        manifest = ReviewManifest.model_validate_json(
            Path(str(inspected["manifest_path"])).read_text(encoding="utf-8")
        )
        findings = [
            {
                "id": finding.id,
                "original_disposition": "fix",
                "reason": FINDING_REASON,
                "decision_reason": _PLAN_TEXT,
                "fix_approach": _PLAN_TEXT,
                "change_targets": ["src/"],
                "verification": _PLAN_TEXT,
                "verification_argv": self.verification_argv,
            }
            for finding in manifest.findings
        ]
        payload = json.dumps({"schema_version": 1, "findings": findings}, ensure_ascii=False)
        if self._helper("planner", "input-write", request, stdin=payload) is None:
            return self._stop("planner", request, "input-write rejected the plan")
        completed = self._helper("planner", "plan-complete", request, "--findings", str(input_path))
        if completed is None:
            return self._stop("planner", request, "plan-complete rejected the plan")
        self.plans.append(LoopPlan.model_validate(completed))

    def _implement(self, request: Path, input_path: Path) -> None:
        inspected = self._helper("executor", "request-inspect", request)
        assert inspected is not None
        worktree = Path(str(inspected["worktree"]))
        self.executor_worktrees.append(worktree)
        (worktree / "src" / "module.py").write_text("VALUE = 'after'\n", encoding="utf-8")
        result = {
            "status": "completed",
            "adopted_finding_ids": list(cast(list[str], inspected["adopted_finding_ids"])),
            "changed_files": ["src/module.py"],
            "detail": "owned worktree の src/module.py を直した",
        }
        payload = json.dumps({"schema_version": 1, "result": result}, ensure_ascii=False)
        if self._helper("executor", "input-write", request, stdin=payload) is None:
            return self._stop("executor", request, "input-write rejected the implementation result")
        if self._helper("executor", "implementation-complete", request, "--result-json", str(input_path)) is None:
            self._stop("executor", request, "implementation-complete rejected the result")


class WorkerHerdr(FakeHerdr):
    def __init__(self, clock: FakeClock, script: Callable[[str], None]) -> None:
        super().__init__(
            clock,
            {
                "review-agent": [AgentScript(kind="claude") for _ in range(4)],
                "worker-agent": [AgentScript(kind="claude") for _ in range(6)],
            },
        )
        self.script = script

    def prompt_agent(self, target: str, text: str, *, timeout_ms: int) -> AgentInfo:
        self.script(text)
        return super().prompt_agent(target, text, timeout_ms=timeout_ms)


@dataclass(frozen=True)
class LoopRun:
    code: int
    stdout: str
    stderr: str
    summary: LoopSummary
    record: LoopRunRecord
    github: FakeGitHub
    script: WorkerScript
    session: Path


def run_loop_cli(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    fixture: LoopFixture,
    case: PullRequestCase,
    verification_argv: Sequence[Sequence[str]],
) -> LoopRun:
    """`cli.run([target, "--loop"])` を、差し替えを Spec §4.2 の範囲に限って実行する。"""
    root = fixture.parent.root
    github = FakeGitHub(
        fixture.remotes, {(pull.repository, pull.number): pull.branch for pull in fixture.pulls.values()}
    )
    monkeypatch.setattr(cli, "GitHubFinalizationAdapter", partial(GitHubFinalizationAdapter, runner=github.runner))
    for module in (cli, loop_worker):
        monkeypatch.setattr(
            module, "GitPrAdapter", partial(GitPrAdapter, runner=github.runner, comment_runner=github.comment_runner)
        )
    sessions: list[Path] = []

    def create_session(main_root: Path, topic: str) -> Path:
        agents = main_root / "tmp" / "agents"
        agents.mkdir(parents=True, exist_ok=True)
        sessions.append(Path(tempfile.mkdtemp(prefix=f"{topic}.", dir=agents)))
        return sessions[-1]

    # agent_tmp.py root は helper 自身の checkout（実際のリポジトリ）を返し、fixture の親と一致しない。
    monkeypatch.setattr(LoopStore, "_create_agent_tmp_session", staticmethod(create_session))
    # module のソース checkout と fixture の親は別の repository である（既存 E2E と同じ）。
    monkeypatch.setattr(loop_worker, "_canonical_main_root", lambda: root)
    monkeypatch.setattr(loop_artifacts, "_source_primary_worktree", lambda: root)
    # owned worktree・レビュー用セッション・子プロセスの一時ファイル（uv は venv ごとに uv-<hash>.lock を作る）を
    # /tmp 直下に残さない。
    temporary = tmp_path / "system-tmp"
    temporary.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(temporary))
    monkeypatch.setenv("TMPDIR", str(temporary))

    home = tmp_path / "home"
    config = home / ".config" / "herdr-pr-review" / "config.toml"
    config.parent.mkdir(parents=True)
    config.write_text(
        'reviewers = ["review-agent"]\nplanner = "worker-agent"\n'
        "review_timeout_seconds = 120\ndetect_timeout_seconds = 120\n"
        '[loop]\nmax_iterations = 3\nhold_action = "skip"\n',
        encoding="utf-8",
    )
    script = WorkerScript(root=root, sessions=sessions, verification_argv=verification_argv)
    clock = FakeClock()

    def make_client(_workspace_id: str) -> HerdrClient:
        return WorkerHerdr(clock, script)

    # fake reviewer の明示モデルと、呼び出し元の Codex セッションのモデルを混同しない。
    monkeypatch.delenv("CODEX_THREAD_ID", raising=False)
    code = cli.run(
        [case.cli_target, "--loop"],
        env={"HERDR_ENV": "1", "HERDR_WORKSPACE_ID": "w-e2e"},
        cwd=root,
        home=home,
        make_client=make_client,
        clock=clock,
    )
    captured = capsys.readouterr()
    assert len(sessions) == 1, f"the loop did not start (exit {code}): {captured.err}"
    (session,) = sessions
    (ledger,) = tuple(session.glob("*.json"))
    record = LoopStore(root, session_dir_factory=lambda _root, _topic: session).load_run(ledger.stem)
    assert record.summary is not None, captured.out + captured.err
    return LoopRun(code, captured.out, captured.err, record.summary, record, github, script, session)


@pytest.mark.parametrize("repository", [PARENT_REPOSITORY, PUBLIC_REPOSITORY])
def test_loop_round_completes_from_the_cli_with_multiline_findings_and_a_real_verify_script(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], repository: str
) -> None:
    fixture = build_fixture(tmp_path / "fixture")
    case = fixture.pulls[repository]
    run = run_loop_cli(tmp_path, monkeypatch, capsys, fixture, case, [case.script_argv])

    assert run.code == cli.EXIT_LOOP_NO_ACTIONABLE, run.stdout + run.stderr
    assert run.summary.status is LoopStatus.COMPLETED
    assert run.summary.stop_reason == "no_actionable_fixes"
    assert run.summary.finalization is not None and run.summary.finalization.merge_sha is not None
    assert run.github.merged[(case.repository, case.number)] == run.summary.finalization.merge_sha
    assert run.summary.implementation_starts == 1
    assert [item.round_number for item in run.summary.rounds] == [0, 1]
    assert run.script.failures == []

    # 1 巡の結果が、元の head を親に持つ 1 commit として PR branch へ push された。
    new_head = run.github.head(case.repository, case.number)
    assert run.summary.final_head_sha == new_head != case.base_sha
    assert _bare(case.remote, "rev-parse", f"{new_head}^") == case.base_sha
    assert _bare(case.remote, "diff", "--name-only", case.base_sha, new_head) == "src/module.py"
    assert len(run.github.comments[(case.repository, case.number)]) == 1
    url = f"https://github.com/{case.repository}.git"
    assert any(argv[:2] == ("git", "push") and url in argv for argv in run.github.redirected)
    assert any("fetch" in argv and url in argv for argv in run.github.redirected)

    # 検証 script は、ループが作った owned worktree で実際に動いた。
    (worktree,) = run.script.executor_worktrees
    (verification,) = run.summary.rounds[0].verification_results
    assert verification.argv == case.script_argv and verification.returncode == 0
    assert verification.stdout_log is not None and verification.stdout_log.read_text(encoding="utf-8") == (
        f"verified in {worktree.resolve()}\n"
    )
    assert str(verification.stdout_log) in run.stdout
    assert not worktree.exists() and not run.summary.retained_worktrees

    # 改行・タブ・CRLF・非 ASCII を含む本文と理由が、型付きの manifest と plan に変わらずに残る。
    manifest_path = run.session / "results" / f"review-{run.summary.context.run_id}-r0.json"
    manifest = ReviewManifest.model_validate_json(manifest_path.read_text(encoding="utf-8"))
    assert [finding.content for finding in manifest.findings] == [FINDING_CONTENT]
    assert [finding.reason for finding in run.script.plans[0].findings] == [FINDING_REASON]

    # 親の gitlink と `+` 状態の submodule は、ループの前後で変わらない。
    root = fixture.parent.root
    assert _git(root, "submodule", "status", "--", "public").startswith("+")
    assert _git(root, "ls-files", "-s", "public").split()[1] == fixture.parent.gitlink_sha
    owners = root / ".git" / "herdr-pr-review" / "locks"
    assert not tuple(owners.glob("*.owner.json"))


def test_loop_round_isolates_the_fake_reviewer_from_the_callers_codex_session(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    codex_home = tmp_path / "codex-home"
    sessions = codex_home / "sessions"
    sessions.mkdir(parents=True)
    thread_id = "1d7e7e6f-0b19-4b85-b83f-5a7f1a12a367"
    (sessions / f"rollout-{thread_id}.jsonl").write_text(
        json.dumps({"type": "turn_context", "payload": {"model": "test-runtime-model"}}) + "\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("CODEX_HOME", str(codex_home))
    monkeypatch.setenv("CODEX_THREAD_ID", thread_id)
    fixture = build_fixture(tmp_path / "fixture")
    case = fixture.pulls[PARENT_REPOSITORY]

    with monkeypatch.context() as loop_patch:
        run = run_loop_cli(tmp_path, loop_patch, capsys, fixture, case, [case.script_argv])
        assert "CODEX_THREAD_ID" not in os.environ

    assert os.environ["CODEX_THREAD_ID"] == thread_id
    assert os.environ["CODEX_HOME"] == str(codex_home)
    assert run.code == cli.EXIT_LOOP_NO_ACTIONABLE, run.stdout + run.stderr
    assert run.summary.status is LoopStatus.COMPLETED
    assert run.summary.stop_reason == "no_actionable_fixes"
    assert run.summary.implementation_starts == 1
    assert run.script.failures == []


def test_no_sync_verification_argv_is_rejected_at_plan_time_before_any_owned_worktree(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    fixture = build_fixture(tmp_path / "fixture")
    case = fixture.pulls[PARENT_REPOSITORY]
    no_sync = ["uv", "run", "--no-sync", "pytest", "tests/test_module.py"]
    run = run_loop_cli(tmp_path, monkeypatch, capsys, fixture, case, [no_sync])

    assert run.code == cli.EXIT_LOOP_FAILED, run.stdout + run.stderr
    assert run.summary.status is LoopStatus.FAILED
    assert run.summary.implementation_starts == 0
    assert ("planner", "plan-complete", 2) in run.script.calls
    assert "unsupported verification command" in run.script.failures[0]
    assert not run.script.executor_worktrees
    assert not any(event.kind is LoopEventKind.WORKTREE_ALLOCATED for event in run.record.events)
    assert run.github.head(case.repository, case.number) == case.base_sha
    assert not run.github.comments


def test_allowed_uv_verification_runs_in_the_venvless_owned_worktree_and_reports_its_offline_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # PATH と VIRTUAL_ENV は controller の実際の形（テストを動かす devenv の venv を含む）のまま残す。
    # `--no-sync` ではこの PATH から controller の pytest が黙って使われる（C-M1）。許可された形は
    # worktree の環境を同期しようとし、オフラインかつ空の cache では依存を取得できずに失敗する。
    offline = offline_uv_env(cache_dir=tmp_path / "uv-cache")
    for name in ("UV_OFFLINE", "UV_CACHE_DIR", "UV_PYTHON"):
        monkeypatch.setenv(name, offline[name])
    fixture = build_fixture(tmp_path / "fixture")
    case = fixture.pulls[PARENT_REPOSITORY]
    allowed = ["uv", "run", "--project", "tools/devenv", "--locked", "pytest", "-q", "tests/test_module.py"]
    run = run_loop_cli(tmp_path, monkeypatch, capsys, fixture, case, [allowed])

    assert run.code == cli.EXIT_LOOP_FAILED, run.stdout + run.stderr
    assert run.summary.status is LoopStatus.FAILED
    assert run.summary.stop_reason == "verification_failed"
    assert run.summary.implementation_starts == 1
    (worktree,) = run.script.executor_worktrees
    (verification,) = run.summary.rounds[0].verification_results
    assert verification.argv == tuple(allowed)
    assert verification.returncode not in (0, None)
    assert "Failed to download" in verification.stderr
    # uv は owned worktree の中に環境を作った（controller の環境には頼っていない）。
    assert (worktree / "tools" / "devenv" / ".venv").is_dir()
    assert verification.stderr_log is not None
    assert verification.stderr_log.read_text(encoding="utf-8") == verification.stderr
    assert str(verification.stderr_log) in run.stdout
    assert worktree in run.summary.retained_worktrees
    assert run.github.head(case.repository, case.number) == case.base_sha
    assert not run.github.comments
