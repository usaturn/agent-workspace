"""レビュアーが受け取る依頼（runner の作業範囲の指示 + loop の依頼文）と、実際の pr-review helper をつないで動かす。

レビュアーは、指示を字義どおりに読む偽の Pi CLI（runner が起動するサブプロセス）。``writes=False`` のもとで
helper の置き場所（``tool_root``）への例外が指示に無ければ、helper の ``fail`` で終える（Issue #644 で観測した失敗）。
例外があれば、依頼文の値で実際の helper の ``prepare`` → draft の記入 → ``complete`` を呼ぶ。
PR は bare remote と偽の ``gh`` 実行ファイルで、GitHub には触れない。
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast

import pytest

from tools.agent_runner import load_config
from tools.agent_runner.models import BatchResult

pytest_plugins = ("tools.test_support.plugin",)
# 偽の担当だけを起動するので、runner の担当（AGENT_RUNNER_DEPTH=1）の中でもテストの中だけ depth を外す
pytestmark = pytest.mark.usefixtures("outside_runner")

REPO_ROOT = Path(__file__).resolve().parents[4]
# 固定した版の照合に使う、レビュアーが読む skill・参照文書・規約・helper
VERSION_FILES = (
    ".agents/skills/pr-review/SKILL.md",
    ".agents/skills/pr-review/references/evidence.md",
    ".agents/skills/pr-review/references/noninteractive.md",
    ".agents/skills/pr-review/references/time-budget.md",
    ".agents/review-findings.md",
    ".agents/skills/pr-review/scripts/review_run.py",
)

# 偽の gh。``api -i repos/<repo>/pulls/<N>`` にだけ、bare remote の PR branch の head で答える。
FAKE_GH = r"""
import json, os, subprocess, sys
state = json.loads(open(os.environ["FAKE_GH_STATE"], encoding="utf-8").read())
with open(state["log"], "a", encoding="utf-8") as log:
    log.write(json.dumps(sys.argv[1:]) + "\n")
endpoint = f"repos/{state['repository']}/pulls/{state['number']}"
if sys.argv[1:] != ["api", "-i", endpoint]:
    print(f"fake gh does not support {sys.argv[1:]}", file=sys.stderr)
    sys.exit(1)
head = subprocess.run(
    ["git", "-C", state["remote"], "rev-parse", f"refs/heads/{state['branch']}"],
    check=True, capture_output=True, text=True,
).stdout.strip()
body = {
    "number": state["number"],
    "html_url": f"https://github.com/{state['repository']}/pull/{state['number']}",
    "state": "open",
    "merged": False,
    "head": {"sha": head, "ref": state["branch"], "repo": {"full_name": state["repository"]}},
    "base": {"ref": "main", "repo": {"full_name": state["repository"], "clone_url": state["clone_url"]}},
}
print("HTTP/2 200 OK\n\n" + json.dumps(body))
"""

# 偽の Pi CLI。stdin の Request を読み、最初の空行までを runner の作業範囲の指示として字義どおりに解釈する。
LITERAL_REVIEWER = r"""
import hashlib, json, os, pathlib, re, subprocess, sys
request = json.load(sys.stdin)
receipt_path, scenario = pathlib.Path(sys.argv[1]), json.loads(pathlib.Path(sys.argv[2]).read_text(encoding="utf-8"))
copies = pathlib.Path(scenario["copies"])
agent = request["agent_id"]
(copies / f"request-{agent}.json").write_text(json.dumps(request), encoding="utf-8")
prompt = request["prompt"]
scope = prompt.split("\n\n", 1)[0].splitlines()
parameters = json.loads(re.search(r"```json\n(.*?)\n```", prompt, re.DOTALL).group(1))
tool_root, helper = parameters["tool_root"], parameters["helper"]
tool_commit = parameters.get("tool_commit")
pinned = isinstance(tool_commit, str)
helper_path = pathlib.Path.cwd() / helper if pinned else pathlib.Path(helper)
granted = [line[2:].split(": ", 1)[0] for line in scope if line.startswith("- /")]
read_only = any(line.startswith("writes=False") for line in scope)
request_file = str(pathlib.Path.cwd().parent / "request.json")
(copies / f"attempt-request-{agent}.json").write_text(
    json.dumps({"path": request_file, "content": json.loads(pathlib.Path(request_file).read_text(encoding="utf-8"))}),
    encoding="utf-8",
)
env = {
    "PATH": scenario["fake_bin"] + os.pathsep + os.defpath,
    "HOME": scenario["home"],
    "TMPDIR": scenario["session_tmp"],
    "UV_CACHE_DIR": scenario["uv_cache"],
    "UV_NO_PROGRESS": "1",
    "PYTHONDONTWRITEBYTECODE": "1",
    "PI_PROVIDER": "fake-provider",
    "PI_MODEL": scenario["model"],
    "FAKE_GH_STATE": scenario["gh_state"],
    "GIT_CONFIG_COUNT": "1",
    "GIT_CONFIG_KEY_0": f"url.{scenario['remote_uri']}.insteadOf",
    "GIT_CONFIG_VALUE_0": scenario["clone_url"],
}

def git_head(root):
    return subprocess.run(
        ["git", "-C", str(root), "rev-parse", "HEAD"], check=True, capture_output=True, text=True
    ).stdout.strip()

version = {
    "cwd": str(pathlib.Path.cwd()),
    "cwd_head": git_head(pathlib.Path.cwd()),
    "parent_head": git_head(tool_root),
    "parent_detached": subprocess.run(
        ["git", "-C", str(tool_root), "symbolic-ref", "-q", "HEAD"], capture_output=True, text=True
    ).returncode != 0,
    "files": {
        relative: hashlib.sha256((pathlib.Path.cwd() / relative).read_bytes()).hexdigest()
        for relative in scenario["version_files"]
    },
}
(copies / f"version-{agent}.json").write_text(json.dumps(version), encoding="utf-8")

def helper_call(*args):
    # 旧 run は指定された source（tool_root）の helper、固定した run は起動した cwd の helper を使い、
    # Python は依頼文の tool_root にある親の tools/devenv project から取る
    if pinned:
        assert helper_path.is_relative_to(pathlib.Path.cwd())
        assert not pathlib.Path.cwd().is_relative_to(tool_root)
        command = [
            scenario["uv"], "run", "--project", str(pathlib.Path(tool_root) / "tools/devenv"),
            "--locked", "--offline", "python", str(helper_path),
        ]
    else:
        assert pathlib.Path(helper).is_relative_to(tool_root) and not pathlib.Path.cwd().is_relative_to(tool_root)
        command = [sys.executable, str(helper_path)]
    result = subprocess.run([*command, *args], env=env, capture_output=True, text=True)
    with (copies / f"helper-{agent}.log").open("a", encoding="utf-8") as log:
        log.write(
            json.dumps(
                {
                    "args": list(args),
                    "helper": str(helper_path),
                    "cwd": str(pathlib.Path.cwd()),
                    "exit": result.returncode,
                    "stderr": result.stderr,
                }
            )
            + "\n"
        )
    return json.loads(result.stdout)

if read_only and not pinned and tool_root not in granted:
    payload = helper_call("fail", "--request", request_file, "--reason", "writes=False forbids the helper's writes")
else:
    prepare_args = [
        "prepare", "--pr", parameters["pr_url"], "--runtime", parameters["runtimes"][request["agent_id"]],
        "--request", request_file, "--records-comments", parameters["records_comments"],
    ]
    if pinned:
        prepare_args.extend(["--tool-commit", tool_commit])
    payload = helper_call(*prepare_args)
    if payload.get("status") == "prepared":
        head = payload["reviewed_head"][:12]
        pathlib.Path(payload["draft"]).write_text(
            f"- 対象: PR #{scenario['number']} / head {head} / 2026-10-16\n"
            f"- レビュアー: {scenario['model']}（ランタイム: pi）\n\n"
            "## Review history\n\n| Reviewed at (UTC) | HEAD | Mode |\n|---|---|---|\n"
            f"| 2026-10-16T00:00:00Z | `{head}` | Initial |\n\n## Summary\n\n{agent}: 全体差分を確認した。\n",
            encoding="utf-8",
        )
        findings = pathlib.Path(payload["findings_draft"])
        document = json.loads(findings.read_text(encoding="utf-8"))
        document["coverage"]["read"] = ["PR 全体の差分と change.txt の全文"]
        findings.write_text(json.dumps(document, ensure_ascii=False), encoding="utf-8")
        payload = helper_call("complete", "--state", payload["state_file"])
status = subprocess.run(["git", "status", "--porcelain", "--ignored"], capture_output=True, text=True, check=True)
(copies / f"status-{agent}.txt").write_text(status.stdout, encoding="utf-8")
receipt = {key: request[key] for key in ("schema_version", "run_id", "request_id", "agent_id", "role")}
receipt.update(status="success", payload=payload)
receipt_path.write_text(json.dumps(receipt), encoding="utf-8")
"""


class LiteralReviewerAdapter:
    """tools.agent_runner の Adapter。LITERAL_REVIEWER を起動する。"""

    def __init__(self, scenario: Path) -> None:
        from tools.agent_runner.adapters import Capabilities

        self.capabilities = Capabilities()
        self.scenario = scenario

    def __call__(self, runtime: str) -> LiteralReviewerAdapter:
        return self

    def prepare(self, context: Any) -> Any:
        from tools.agent_runner.adapters import LaunchSpec

        return LaunchSpec(
            argv=(sys.executable, "-c", LITERAL_REVIEWER, str(context.receipt_path), str(self.scenario)),
            stdin=context.request.model_dump_json().encode(),
        )

    def collect(self, context: Any, stdout_path: Path, stderr_path: Path) -> Any:
        from tools.agent_runner.adapters import AdapterOutcome
        from tools.agent_runner.models import Identity, Receipt

        return AdapterOutcome(
            Receipt.model_validate_json(context.receipt_path.read_bytes()),
            Identity(model=context.agent.model, provider="fake-provider", session_id="fake-session"),
        )


@dataclass
class Protocol:
    adapter: LiteralReviewerAdapter
    copies: Path
    session_tmp: Path
    auxiliary: tuple[Path, ...]


def _copy_tree(source: Path, destination: Path) -> None:
    shutil.copytree(source, destination, ignore=shutil.ignore_patterns("tests", "evals", "__pycache__"))


@pytest.fixture
def protocol(env: Any, kit: Any, tmp_path: Path) -> Protocol:
    """tool_root（env.parent）に実際の helper とその依存を置き、偽の gh・レビュアーの設定を作る。"""
    parent = env.parent
    _copy_tree(REPO_ROOT / ".agents/skills/pr-review", parent / ".agents/skills/pr-review")
    shutil.copyfile(REPO_ROOT / ".agents/review-findings.md", parent / ".agents/review-findings.md")
    (parent / ".agents/scripts").mkdir(parents=True)
    for script in (REPO_ROOT / ".agents/scripts").glob("*.py"):
        shutil.copyfile(script, parent / ".agents/scripts" / script.name)
    (parent / "tools").mkdir()
    shutil.copyfile(REPO_ROOT / "tools/__init__.py", parent / "tools/__init__.py")
    _copy_tree(REPO_ROOT / "tools/agent_runner", parent / "tools/agent_runner")
    # 固定した run のレビュアーは、helper の Python 環境だけを親の tools/devenv から取る
    (parent / "tools/devenv").mkdir()
    for name in ("pyproject.toml", "uv.lock"):
        shutil.copyfile(REPO_ROOT / "tools/devenv" / name, parent / "tools/devenv" / name)
    # 実際の親と同じく、helper の bytecode・スクラッチ・仮想環境は Git に無視される
    with (parent / ".gitignore").open("a", encoding="utf-8") as stream:
        stream.write("__pycache__/\ntmp\n.venv/\n")
    kit.git(parent, "add", "-A")
    kit.git(parent, "commit", "-qm", "pr-review helper")
    kit.git(env.remote, "update-ref", f"refs/pull/{kit.number}/head", env.gh.head())

    fake_bin, copies, session_tmp, home = (tmp_path / name for name in ("fake-bin", "copies", "session-tmp", "home"))
    for directory in (fake_bin, copies, session_tmp, home):
        directory.mkdir()
    gh = fake_bin / "gh"
    gh.write_text(f"#!{sys.executable}\n{FAKE_GH}", encoding="utf-8")
    gh.chmod(0o755)
    clone_url = f"https://github.com/{kit.repository}.git"
    gh_state = tmp_path / "gh-state.json"
    gh_state.write_text(
        json.dumps(
            {
                "log": str(copies / "gh.log"),
                "repository": kit.repository,
                "number": kit.number,
                "remote": str(env.remote),
                "branch": kit.branch,
                "clone_url": clone_url,
            }
        ),
        encoding="utf-8",
    )
    # 子の一時 HOME に切り替える前に、正式検証と同じ uv から実際のキャッシュの場所を取る。
    # uv は UV_CACHE_DIR・XDG_CACHE_HOME で変わるので、パスを組み立てずに uv 自身に答えさせる
    uv = shutil.which("uv") or "uv"
    uv_cache = subprocess.run([uv, "cache", "dir"], check=True, capture_output=True, text=True).stdout.strip()
    scenario = tmp_path / "literal-reviewer.json"
    scenario.write_text(
        json.dumps(
            {
                "copies": str(copies),
                "fake_bin": str(fake_bin),
                "home": str(home),
                "session_tmp": str(session_tmp),
                "gh_state": str(gh_state),
                "remote_uri": env.remote.as_uri(),
                "clone_url": clone_url,
                "model": "alpha-model",
                "number": kit.number,
                "uv": uv,
                "uv_cache": uv_cache,
                "version_files": list(VERSION_FILES),
            }
        ),
        encoding="utf-8",
    )
    return Protocol(LiteralReviewerAdapter(scenario), copies, session_tmp, (fake_bin, home))


def _tree_state(root: Path) -> dict[Path, tuple[int, int, int, int]]:
    """root の下の全ファイル（symlink を含む。たどらない）の lstat の要約。"""
    state: dict[Path, tuple[int, int, int, int]] = {}
    for directory, _subdirectories, files in os.walk(root):
        for name in files:
            path = Path(directory) / name
            info = path.lstat()
            state[path] = (info.st_size, info.st_mtime_ns, info.st_ino, info.st_mode)
    return state


def _declared(scope: list[str], tool_root: str) -> list[str]:
    """作業範囲の指示の例外のうち、先頭がパスのもの（読むだけの tool_root を除く）。

    ``*`` を含むパスは ``*`` より前を名前の接頭辞とし、それ以外はそのディレクトリ自身と配下を表す。
    """
    paths = [line[2:].split(": ", 1)[0] for line in scope if line.startswith("- /")]
    return [path.split("*", 1)[0] if "*" in path else path + "/" for path in paths if path != tool_root]


def _covered(path: Path, prefixes: list[str]) -> bool:
    return any(f"{path}/".startswith(prefix) for prefix in prefixes)


def test_literal_reviewer_completes_the_real_helper_within_the_declared_exceptions(
    loop: Any, env: Any, protocol: Protocol
) -> None:
    run_dir = Path(env.start(assign=["inspect=alpha"])["run_dir"])
    loop.cycle_begin(run_dir, github=env.github)
    before = _tree_state(env.root)
    reviewed = loop.review(run_dir, github=env.github, adapter_loader=protocol.adapter, tmp_root=env.tmp_root)
    after = _tree_state(env.root)

    assert [item["agent"] for item in reviewed["accepted"]] == ["alpha"], reviewed["rejected"]
    request = json.loads((protocol.copies / "request-alpha.json").read_text(encoding="utf-8"))
    candidates = json.loads(Path(loop.load_cycles(run_dir)[-1].review.reviewers[0].findings_file).read_text())
    provenance = candidates["reviewer"]["provenance"]
    assert {key: provenance[key] for key in ("run_id", "request_id", "agent_id", "role")} == {
        key: request[key] for key in ("run_id", "request_id", "agent_id", "role")
    }
    assert candidates["reviewed_head"] == env.gh.head()
    # レビュー対象・追跡ファイル・runner の worktree は変わらない
    assert reviewed["outside_changes"] == []
    assert (protocol.copies / "status-alpha.txt").read_text(encoding="utf-8") == ""
    # ファイルシステム上の変更は、指示が宣言した例外・runner の出力・セッション用の一時領域・テストの補助の中だけ
    scope = request["prompt"].split("\n\n", 1)[0].splitlines()
    tool_root = json.loads(request["prompt"].rsplit("```json\n", 1)[1].split("\n```", 1)[0])["tool_root"]
    allowed = [
        *_declared(scope, tool_root),
        *(f"{path}/" for path in (env.tmp_root, protocol.session_tmp, protocol.copies, *protocol.auxiliary)),
    ]
    changed = sorted(path for path in before.keys() | after.keys() if before.get(path) != after.get(path))
    assert changed, "helper が何も書かなかった（レビューが行われていない）"
    assert [path for path in changed if not _covered(path, allowed)] == []


def _blob_sha256(root: Path, revision: str, relative: str) -> str:
    data = subprocess.run(
        ["git", "-C", str(root), "cat-file", "blob", f"{revision}:{relative}"],
        check=True,
        capture_output=True,
    ).stdout
    return hashlib.sha256(data).hexdigest()


def _detached(root: Path) -> bool:
    return subprocess.run(["git", "-C", str(root), "symbolic-ref", "-q", "HEAD"], capture_output=True).returncode != 0


def test_pinned_literal_reviewer_uses_the_attempt_worktree_after_the_parent_moves(
    loop: Any, env: Any, kit: Any, protocol: Protocol
) -> None:
    pinned = kit.git(env.parent, "rev-parse", "HEAD")
    kit.git(env.parent, "checkout", "--detach", pinned)
    run_dir = Path(env.start(assign=["inspect=alpha"], pinned=True)["run_dir"])
    loop.cycle_begin(run_dir, github=env.github)
    assert loop.load_run(run_dir).tool_commit == pinned
    # レビュー開始後、親 checkout を別の commit へ切り替える。SKILL.md・参照文書・規約・helper をすべて変える
    for relative in VERSION_FILES:
        path = env.parent / relative
        marker = "# parent moved after the run started\n" if relative.endswith(".py") else "親 checkout の別版\n"
        path.write_text(path.read_text(encoding="utf-8") + "\n" + marker, encoding="utf-8")
    kit.git(env.parent, "add", "-A")
    kit.git(env.parent, "commit", "-qm", "parent moved after the run started")
    moved = kit.git(env.parent, "rev-parse", "HEAD")
    assert moved != pinned
    assert _detached(env.parent)

    reviewed = loop.review(run_dir, github=env.github, adapter_loader=protocol.adapter, tmp_root=env.tmp_root)

    assert [item["agent"] for item in reviewed["accepted"]] == ["alpha"], reviewed["rejected"]
    calls = [
        json.loads(line) for line in (protocol.copies / "helper-alpha.log").read_text(encoding="utf-8").splitlines()
    ]
    assert [call["args"][0] for call in calls] == ["prepare", "complete"]
    # 親 checkout を切り替えても、起動した cwd（固定版の attempt worktree）の helper で prepare と complete を通す
    assert all(Path(call["helper"]).is_relative_to(Path(call["cwd"])) for call in calls)
    assert all(not Path(call["helper"]).is_relative_to(env.parent) for call in calls)
    # レビュアーが見た版は run の tool_commit。親の現在の commit ではない
    evidence = json.loads((protocol.copies / "version-alpha.json").read_text(encoding="utf-8"))
    assert evidence["cwd"] == calls[0]["cwd"]
    assert evidence["cwd_head"] == pinned
    assert evidence["parent_head"] == moved
    assert evidence["parent_detached"] is True
    for relative in VERSION_FILES:
        assert evidence["files"][relative] == _blob_sha256(env.parent, pinned, relative)
        assert evidence["files"][relative] != _blob_sha256(env.parent, moved, relative)


def _configure_two_pi_agents(env: Any) -> list[str]:
    agents = ["alpha", "gamma"]
    template = env.template.read_text(encoding="utf-8")
    template = template.replace('agents = ["alpha", "beta"]', f"agents = {json.dumps(agents)}")
    template += '\n[agents.gamma]\nruntime = "pi"\ncommand = ["fake-gamma"]\nmodel = "alpha-model"\n'
    env.template.write_text(template, encoding="utf-8")
    return agents


def test_two_reviewers_with_the_same_observed_model_keep_their_own_artifacts(
    loop: Any, env: Any, kit: Any, protocol: Protocol
) -> None:
    agents = _configure_two_pi_agents(env)
    run_dir = Path(env.start(assign=[f"inspect={','.join(agents)}"])["run_dir"])
    loop.cycle_begin(run_dir, github=env.github)
    reviewed = loop.review(run_dir, github=env.github, adapter_loader=protocol.adapter, tmp_root=env.tmp_root)

    assert sorted(item["agent"] for item in reviewed["accepted"]) == sorted(agents), reviewed["rejected"]
    assert reviewed["rejected"] == []

    cycle = loop.load_cycles(run_dir)[-1]
    entries = {entry.actual_agent: entry for entry in cycle.review.reviewers}
    assert len({entry.review_file for entry in entries.values()}) == 2
    assert len({entry.findings_file for entry in entries.values()}) == 2

    batch = BatchResult.model_validate_json(
        Path(cast(str, cycle.review.batch.result_file)).read_text(encoding="utf-8")
    )
    results = {item.actual_agent: item for item in batch.results}

    for agent in agents:
        entry = entries[agent]
        assert entry.review_file is not None and entry.findings_file is not None
        request = json.loads((protocol.copies / f"request-{agent}.json").read_text(encoding="utf-8"))
        candidates = json.loads(Path(entry.findings_file).read_text(encoding="utf-8"))
        provenance = candidates["reviewer"]["provenance"]
        assert {key: provenance[key] for key in ("run_id", "request_id", "agent_id", "role")} == {
            key: request[key] for key in ("run_id", "request_id", "agent_id", "role")
        }
        assert provenance["agent_id"] == agent
        markdown = Path(entry.review_file).read_text(encoding="utf-8")
        assert any(line.startswith(f"{agent}: ") for line in markdown.split("## Summary", 1)[1].splitlines())

        helper_calls = [
            json.loads(line)
            for line in (protocol.copies / f"helper-{agent}.log").read_text(encoding="utf-8").splitlines()
        ]
        assert [call["args"][0] for call in helper_calls] == ["prepare", "complete"]
        assert all(call["exit"] == 0 for call in helper_calls)

        attempt_request = results[agent].attempts[-1].request_path
        assert attempt_request is not None
        assert attempt_request.parent.name == "attempt-1"
        assert attempt_request.parent.parent.name == results[agent].request_id
        captured = json.loads((protocol.copies / f"attempt-request-{agent}.json").read_text(encoding="utf-8"))
        assert Path(captured["path"]) == attempt_request
        assert captured["content"]["agent_id"] == agent
        assert captured["content"]["request_id"] == results[agent].request_id

    run_records = [
        json.loads(path.read_text(encoding="utf-8")) for path in sorted((env.review_dir / "runs").glob("*.json"))
    ]
    assert len(run_records) == 2
    assert sorted(record["reviewer"]["provenance"]["agent_id"] for record in run_records) == sorted(agents)

    pr = loop.PrRef(
        repository=kit.repository, number=kit.number, url=f"https://github.com/{kit.repository}/pull/{kit.number}"
    )
    reused = loop.find_reusable(env.review_dir, pr, env.gh.head(), config=load_config(env.template, workflow="review"))
    assert len(reused) == 2
    assert {Path(item.review_file) for item in reused} == {Path(cast(str, entries[a].review_file)) for a in agents}
    assert {Path(item.findings_file) for item in reused} == {Path(cast(str, entries[a].findings_file)) for a in agents}


def test_payload_pointing_at_another_reviewers_artifacts_is_rejected(
    loop: Any, env: Any, kit: Any, protocol: Protocol
) -> None:
    agents = _configure_two_pi_agents(env)
    run_dir = Path(env.start(assign=[f"inspect={','.join(agents)}"])["run_dir"])
    loop.cycle_begin(run_dir, github=env.github)
    reviewed = loop.review(run_dir, github=env.github, adapter_loader=protocol.adapter, tmp_root=env.tmp_root)
    assert sorted(item["agent"] for item in reviewed["accepted"]) == sorted(agents)

    cycle = loop.load_cycles(run_dir)[-1]
    batch = BatchResult.model_validate_json(
        Path(cast(str, cycle.review.batch.result_file)).read_text(encoding="utf-8")
    )
    results = {item.actual_agent: item for item in batch.results}
    agent_a, agent_b = agents
    result_a, result_b = results[agent_a], results[agent_b]
    attempt_a, attempt_b = result_a.attempts[-1], result_b.attempts[-1]
    payload_b = dict(cast(dict[str, Any], attempt_b.payload))
    payload_a = {
        **cast(dict[str, Any], attempt_a.payload),
        "review_file": payload_b["review_file"],
        "findings_file": payload_b["findings_file"],
    }
    tampered_a = result_a.model_copy(
        update={
            "attempts": [
                attempt_a.model_copy(
                    update={"request_path": protocol.copies / f"request-{agent_a}.json", "payload": payload_a}
                )
            ]
        }
    )
    intact_b = result_b.model_copy(
        update={
            "attempts": [attempt_b.model_copy(update={"request_path": protocol.copies / f"request-{agent_b}.json"})]
        }
    )
    pr = loop.PrRef(
        repository=kit.repository, number=kit.number, url=f"https://github.com/{kit.repository}/pull/{kit.number}"
    )
    runtimes = {agent_a: "pi", agent_b: "pi"}
    head = env.gh.head()

    entry_a = loop.verify_reviewer(tampered_a, runtimes=runtimes, pr=pr, head=head, review_dir=env.review_dir)
    assert entry_a.verdict == "rejected" and entry_a.rejected_stage == "binding"

    entry_b = loop.verify_reviewer(intact_b, runtimes=runtimes, pr=pr, head=head, review_dir=env.review_dir)
    assert entry_b.verdict == "accepted"
