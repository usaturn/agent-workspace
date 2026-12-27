"""Run review_spec.py against real Git worktrees with scripted fake reviewers, and check no wrong review is adopted."""

from __future__ import annotations

import errno
import importlib.util
import json
import os
import signal
import subprocess
import sys
import time
import uuid
from pathlib import Path
from typing import Any, cast

import pytest

from tools.agent_runner import Config, liveness
from tools.agent_runner.adapters import AdapterContext, AdapterOutcome, Capabilities, LaunchSpec, load_adapter
from tools.agent_runner.models import Agent, Assignment, CollectionDiagnostic, Identity, Receipt, Role, Workflow
from tools.test_support.agy import write_agy_cli

pytest_plugins = ("tools.test_support.plugin",)
# 偽の担当（PROGRAM）だけを起動するので、runner の担当（AGENT_RUNNER_DEPTH=1）の中でもテストの中だけ depth を外す
pytestmark = pytest.mark.usefixtures("outside_runner")

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "review_spec.py"
SPEC = importlib.util.spec_from_file_location("issue_review_spec", SCRIPT)
assert SPEC is not None and SPEC.loader is not None
mod: Any = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = mod
SPEC.loader.exec_module(mod)

# 偽の reviewer。受け取った Request をシナリオの隣に写し、シナリオの手順（runner の worktree への書き込み・削除、
# 絶対パスのファイルへの追記）を行ってから、payload の "ECHO" をプロンプトの review_id・spec_sha256 の行の値にする。
# text 経路では receipt の payload を文字列にし、raw があればその本文を、無ければ JSON にした payload を使う
PROGRAM = r"""
import json, pathlib, re, shutil, sys
request = json.load(sys.stdin)
scenario_path = pathlib.Path(sys.argv[1])
scenario = json.loads(scenario_path.read_text(encoding='utf-8'))
scenario_path.with_suffix('.request.json').write_text(json.dumps(request), encoding='utf-8')
work = pathlib.Path(request['work_dir'])
for step in scenario.get('steps', []):
    if step['kind'] == 'write':
        (work / step['path']).write_text('changed\n', encoding='utf-8')
    elif step['kind'] == 'delete':
        shutil.rmtree(work)
    elif step['kind'] == 'append':
        with open(step['path'], 'ab') as stream:
            stream.write(step['content'].encode('utf-8'))
keys = ('review_id', 'spec_sha256')
echo = {key: re.search('^' + key + r': (\S+)$', request['prompt'], re.M).group(1) for key in keys}
payload = {key: echo[key] if value == 'ECHO' else value for key, value in scenario['payload'].items()}
if request['result_shape'] == 'text':
    if 'raw' in scenario:
        payload = (scenario['raw'].replace('ECHO_UPPER_REVIEW_ID', echo['review_id'].upper())
                   .replace('ECHO_REVIEW_ID', echo['review_id']).replace('ECHO_SPEC_SHA256', echo['spec_sha256']))
    else:
        payload = json.dumps(payload, ensure_ascii=False)
receipt = {key: request[key] for key in ('schema_version', 'run_id', 'request_id', 'agent_id', 'role')}
receipt.update(status=scenario.get('status', 'success'), payload=payload)
pathlib.Path(sys.argv[2]).write_text(json.dumps(receipt), encoding='utf-8')
"""

# implement の担当。起動されたら印を残す（Spec レビューでは起動されてはいけない）
MARKER = "import pathlib, sys; pathlib.Path(sys.argv[1]).write_text('launched', encoding='utf-8')"

# 日本語・CRLF・表・コードブロック・引用符・$・バッククォートを含む Spec
SPEC_TEXT = (
    "# 設計\r\n\r\n| 列 | 値 |\r\n| --- | --- |\r\n| a | `b` |\r\n\r\n"
    "```bash\r\necho \"$HOME\" `date`\r\n```\r\n\r\n> 「引用」と '引用'\n"
)


class FakeAdapter:
    capabilities = Capabilities()

    def __call__(self, runtime: str) -> FakeAdapter:
        return self

    def prepare(self, context: AdapterContext) -> LaunchSpec:
        return LaunchSpec(
            argv=(*context.agent.command, str(context.receipt_path)),
            stdin=context.request.model_dump_json().encode(),
        )

    def collect(self, context: AdapterContext, stdout_path: Path, stderr_path: Path) -> AdapterOutcome:
        if not context.receipt_path.exists():
            return AdapterOutcome(identity=Identity(model=context.agent.model))
        return AdapterOutcome(
            Receipt.model_validate_json(context.receipt_path.read_bytes()),
            Identity(model=context.agent.model, session_id=f"session-{context.agent.model}"),
        )


def fail_if_called(runtime: str) -> FakeAdapter:
    raise AssertionError("the self review must not load an adapter")


def git(repo: Path, *args: str) -> str:
    return subprocess.check_output(["git", "-C", str(repo), *args], text=True).strip()


def registered(repo: Path) -> list[str]:
    output = git(repo, "worktree", "list", "--porcelain")
    return [line.removeprefix("worktree ") for line in output.splitlines() if line.startswith("worktree ")]


def completed(findings: list[dict[str, str]]) -> dict[str, object]:
    return {"review_id": "ECHO", "spec_sha256": "ECHO", "status": "completed", "findings": findings, "incomplete": []}


def finding(identifier: str, severity: str) -> dict[str, str]:
    return {
        "id": identifier,
        "section": "4 節",
        "problem": "受け入れ基準が無い",
        "evidence": "Spec の 4 節",
        "impact": "Plan の検証が決まらない",
        "severity": severity,
        "suggestion": "基準を足す",
    }


def raw_result(findings: list[dict[str, str]]) -> str:
    payload = completed(findings)
    payload["review_id"] = "ECHO_REVIEW_ID"
    payload["spec_sha256"] = "ECHO_SPEC_SHA256"
    return json.dumps(payload, ensure_ascii=False, indent=2)


def adopt(identifier: str) -> dict[str, object]:
    return {"id": identifier, "decision": "adopt", "reason": "Issue の受け入れ基準と照合した", "reflected_in": "4 節"}


def reject(identifier: str) -> dict[str, object]:
    return {"id": identifier, "decision": "reject", "reason": "Issue の対象外", "reflected_in": None}


class Fixture:
    def __init__(self, tmp_path: Path) -> None:
        self.tmp = tmp_path
        self.main = tmp_path / "repo"
        (self.main / "src").mkdir(parents=True)
        git(self.main, "init", "-q", "-b", "main")
        git(self.main, "config", "user.name", "Fixture")
        git(self.main, "config", "user.email", "fixture@example.invalid")
        (self.main / "src/a.py").write_text("a = 1\n", encoding="utf-8")
        git(self.main, "add", "-A")
        git(self.main, "commit", "-qm", "base")
        self.feature = tmp_path / "feature"
        git(self.main, "worktree", "add", "-q", "-b", "feature", str(self.feature))
        self.revision = git(self.feature, "rev-parse", "HEAD")
        self.context = "コメントは無い。\n"
        self.spec = tmp_path / "docs_draft/superpowers/x-design.md"
        self.spec.parent.mkdir(parents=True)
        self.spec.write_bytes(SPEC_TEXT.encode("utf-8"))
        self.implement_marker = tmp_path / "implement-launched"
        self.runs = 0

    def scenario(
        self,
        name: str,
        payload: dict[str, object],
        steps: list[dict[str, str]] | None = None,
        *,
        raw: str | None = None,
        status: str | None = None,
    ) -> Path:
        path = self.tmp / f"{name}.json"
        data: dict[str, object] = {"payload": payload, "steps": steps or []}
        if raw is not None:
            data["raw"] = raw
        if status is not None:
            data["status"] = status
        path.write_text(json.dumps(data), encoding="utf-8")
        return path

    def agent(self, model: str, scenario: Path) -> Agent:
        return Agent(runtime="pi", command=[sys.executable, "-c", PROGRAM, str(scenario)], model=model, env=["PATH"])

    def config(
        self, assignment: Assignment, agents: dict[str, Agent] | None = None, *, with_implement: bool = False
    ) -> Config:
        agents = dict(agents or {})
        roles = {"spec-review": Role(writes=False, deadline_seconds=60.0, result_shape="json")}
        assignments = {"spec-review": assignment}
        if with_implement:
            command = [sys.executable, "-c", MARKER, str(self.implement_marker)]
            agents["b"] = Agent(runtime="pi", command=command, model="b", env=["PATH"])
            roles["implement"] = Role(writes=True, deadline_seconds=60.0, result_shape="json")
            assignments["implement"] = Assignment(agents=["b"])
        return Config(agents=agents, roles=roles, workflows={"issue": Workflow(assignments=assignments)})

    def request(self) -> Any:
        return mod.ReviewRequest.model_validate(
            {
                "spec_path": str(self.spec),
                "repository": str(self.feature),
                "revision": self.revision,
                "issue": {
                    "repo": "owner/repo",
                    "number": 1,
                    "url": "https://github.com/owner/repo/issues/1",
                    "title": "Spec レビュー",
                    "body": "本文\n",
                },
                "context": self.context,
            }
        )

    def runner_dir(self) -> Path:
        self.runs += 1
        return self.tmp / f"runner-{self.runs}"

    def run_external(self, scenario: Path, *, with_implement: bool = False) -> dict[str, Any]:
        config = self.config(Assignment(agents=["a"]), {"a": self.agent("a", scenario)}, with_implement=with_implement)
        return mod.review(config, self.request(), self.runner_dir(), adapter_loader=FakeAdapter())

    def run_external_with_fallback(self, primary: Path, fallback: Path) -> dict[str, Any]:
        agents = {"a": self.agent("a", primary), "c": self.agent("c", fallback)}
        config = self.config(Assignment(agents=["a"], fallback=["c"]), agents)
        return mod.review(config, self.request(), self.runner_dir(), adapter_loader=FakeAdapter())

    def completed_review(self, findings: list[dict[str, str]]) -> Path:
        summary = self.run_external(self.scenario(f"review-{self.runs + 1}", completed(findings)))
        assert summary["state"] == "completed", summary
        return Path(summary["review_dir"])

    def decisions(self, items: list[dict[str, object]]) -> Path:
        path = self.tmp / f"decisions-{len(list(self.tmp.glob('decisions-*.json')))}.json"
        path.write_text(json.dumps({"decisions": items}, ensure_ascii=False), encoding="utf-8")
        return path

    def result(self, summary: dict[str, Any], findings: list[dict[str, str]]) -> Path:
        payload = {**completed(findings), "review_id": summary["review_id"], "spec_sha256": summary["spec_sha256"]}
        path = self.tmp / "self-result.json"
        path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        return path

    def repairable_review(self, item: dict[str, str]) -> tuple[dict[str, Any], Path]:
        raw = raw_result([item])
        marker = '\n  ],\n  "incomplete"'
        assert marker in raw
        raw = raw.replace(marker, ',\n  ],\n  "incomplete"', 1)
        summary = self.run_external(self.scenario("repair", completed([]), raw=raw))
        return self.legacy_repairable(summary), Path(summary["review_dir"])

    def legacy_repairable(self, summary: dict[str, Any]) -> dict[str, Any]:
        # 受け取り時に補正していなかった版の記録。実際の依頼・原文・runner の記録はそのまま使う。
        path = Path(summary["review_dir"]) / "review.json"
        record = json.loads(path.read_text(encoding="utf-8"))
        record.pop("correction", None)
        record.update(state="failed", reasons=["unreadable_response"], recovery="repairable", result=None)
        path.write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")
        return mod._summary(path.parent, record)

    def candidate(self, summary: dict[str, Any], *, problem: str | None = None, severity: str | None = None) -> Path:
        response = Path(summary["response_path"]).read_text(encoding="utf-8")
        payload = json.loads(response.replace(',\n  ],\n  "incomplete"', '\n  ],\n  "incomplete"', 1))
        if problem is not None:
            payload["findings"][0]["problem"] = problem
        if severity is not None:
            payload["findings"][0]["severity"] = severity
        path = self.tmp / "candidate.json"
        path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        return path


@pytest.fixture
def fx(tmp_path: Path) -> Fixture:
    return Fixture(tmp_path)


def test_self_review_launches_nothing_and_waits_for_submit(fx: Fixture) -> None:
    config = fx.config(Assignment(agents=["self"]))
    runner_dir = fx.tmp / "runner"

    summary = mod.review(config, fx.request(), runner_dir, adapter_loader=fail_if_called)

    assert summary["state"] == "self"
    assert not runner_dir.exists()
    assert registered(fx.main) == [str(fx.main), str(fx.feature)]
    review_dir = Path(summary["review_dir"])
    # 担当の解決（self）だけではレビュー済みにならない: submit の前は採否を記録できず、次のレビューも始めない
    with pytest.raises(mod.ReviewInputError):
        mod.decide(review_dir, fx.decisions([]))
    with pytest.raises(mod.ReviewInputError):
        mod.review(config, fx.request(), None, adapter_loader=fail_if_called)
    assert mod.submit(review_dir, fx.result(summary, []))["state"] == "completed"
    assert json.loads((review_dir / "review.json").read_text(encoding="utf-8"))["mode"] == "self"


def test_external_review_runs_only_spec_review_and_keeps_spec_bytes(fx: Fixture) -> None:
    scenario = fx.scenario("a", completed([finding("S1", "minor")]))

    summary = fx.run_external(scenario, with_implement=True)

    assert summary["state"] == "completed", summary
    assert summary["requested_agent"] == summary["actual_agent"] == "a"
    assert summary["identity"]["model"] == "a"
    review_dir = Path(summary["review_dir"])
    assert (review_dir / "spec.md").read_bytes() == fx.spec.read_bytes()
    prompt = json.loads(scenario.with_suffix(".request.json").read_text(encoding="utf-8"))["prompt"]
    assert fx.spec.read_bytes().decode("utf-8") in prompt
    assert not fx.implement_marker.exists()
    record = json.loads((review_dir / "review.json").read_text(encoding="utf-8"))
    assert list(record["batch"]["assignments"]) == ["spec-review"]


def test_controller_cannot_complete_an_external_review_by_submit(fx: Fixture) -> None:
    incomplete = {**completed([]), "status": "incomplete", "incomplete": ["参照先が分からない"]}
    summary = fx.run_external(fx.scenario("incomplete", incomplete))
    review_dir = Path(summary["review_dir"])
    assert summary["state"] == "failed"

    with pytest.raises(mod.ReviewInputError):
        mod.submit(review_dir, fx.result(summary, []))

    assert json.loads((review_dir / "review.json").read_text(encoding="utf-8"))["state"] == "failed"


def _has_restricted_process_environment() -> bool:
    uid = str(os.getuid()).encode()
    for process in Path("/proc").iterdir():
        if not process.name.isdecimal():
            continue
        try:
            status = dict(
                line.split(b":", 1) for line in (process / "status").read_bytes().splitlines() if b":" in line
            )
            if status[b"Uid"].split()[0] != uid or status[b"State"].split()[0] in (b"Z", b"X"):
                continue
            try:
                with (process / "environ").open("rb") as stream:
                    stream.read(1)
            except PermissionError:
                return True
        except FileNotFoundError, ProcessLookupError:
            continue
    return False


def test_orphaned_reviewer_blocks_close_review_and_cleanup_until_it_stops(fx: Fixture) -> None:
    pid_path = fx.tmp / "reviewer.pid"
    sleep_program = """\
import os, pathlib, sys, time
pid_path = pathlib.Path(sys.argv[1])
temporary = pid_path.with_suffix('.tmp')
temporary.write_text(str(os.getpid()))
temporary.replace(pid_path)
time.sleep(120)
"""
    agent = Agent(runtime="pi", command=[sys.executable, "-c", sleep_program, str(pid_path)], model="a", env=["PATH"])
    config = fx.config(Assignment(agents=["a"]), {"a": agent})
    runner_dir = fx.runner_dir()
    driver_path = fx.tmp / "driver.py"
    driver_path.write_text(
        """\
import importlib.util, sys
from pathlib import Path

script, config_json, request_json, runner_dir = sys.argv[1:]
spec = importlib.util.spec_from_file_location('orphaned_review_spec', script)
mod = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = mod
spec.loader.exec_module(mod)

from tools.agent_runner.adapters import AdapterOutcome, Capabilities, LaunchSpec
from tools.agent_runner.models import Identity

class Adapter:
    capabilities = Capabilities()

    def prepare(self, context):
        return LaunchSpec(argv=tuple(context.agent.command), stdin=context.request.model_dump_json().encode())

    def collect(self, context, stdout_path, stderr_path):
        return AdapterOutcome(identity=Identity(model=context.agent.model))

mod.review(mod.Config.model_validate_json(config_json), mod.ReviewRequest.model_validate_json(request_json),
           Path(runner_dir), adapter_loader=lambda runtime: Adapter())
""",
        encoding="utf-8",
    )
    driver = subprocess.Popen(
        [
            sys.executable,
            str(driver_path),
            str(SCRIPT),
            config.model_dump_json(),
            fx.request().model_dump_json(),
            str(runner_dir),
        ]
    )
    reviewer_fd: int | None = None
    try:
        until = time.monotonic() + 10
        while not pid_path.exists() and driver.poll() is None and time.monotonic() < until:
            time.sleep(0.02)
        assert pid_path.is_file(), "the reviewer did not start"
        reviewer_pid = int(pid_path.read_text(encoding="utf-8"))
        reviewer_fd = os.pidfd_open(reviewer_pid)
        driver.kill()
        driver.wait(timeout=10)
        review_dir = mod.ledger_dir(fx.spec) / "review-1"
        (attempt_worktree,) = runner_dir.glob("*/attempt-*/worktree")
        blocked = mod.close(review_dir)
        if blocked["state"] == "unknown":
            try:
                with Path(f"/proc/{reviewer_pid}/environ").open("rb") as stream:
                    stream.read(1)
            except PermissionError:
                pytest.skip("the environment of the orphaned reviewer cannot be read in this test environment")
        assert blocked["state"] == "running", blocked
        assert not (review_dir / "close.json").exists() and not (review_dir / "review.json").exists()
        completion = fx.scenario("after-stop", completed([]))
        with pytest.raises(mod.ReviewInputError):
            fx.run_external(completion)
        with pytest.raises(mod.ReviewInputError):
            mod.cleanup(review_dir)
        assert runner_dir.is_dir() and str(attempt_worktree) in registered(fx.main)

        signal.pidfd_send_signal(reviewer_fd, signal.SIGKILL)
        until = time.monotonic() + 10
        closed = mod.close(review_dir)
        while closed["state"] != "closed" and time.monotonic() < until:
            if closed["state"] == "unknown" and _has_restricted_process_environment():
                pytest.skip("the test environment restricts reads of same-UID process environments")
            time.sleep(0.02)
            closed = mod.close(review_dir)
        assert closed["state"] == "closed" and closed["kind"] == "no_result", closed
        mod.cleanup(review_dir)
        assert str(attempt_worktree) not in registered(fx.main)
        assert fx.run_external(completion)["state"] == "completed"
    finally:
        if driver.poll() is None:
            driver.kill()
            driver.wait(timeout=10)
        if reviewer_fd is not None:
            try:
                signal.pidfd_send_signal(reviewer_fd, signal.SIGKILL)
            except ProcessLookupError:
                pass
            finally:
                os.close(reviewer_fd)


def test_runner_dir_with_another_owners_stamp_is_neither_closed_nor_cleaned(fx: Fixture) -> None:
    stopped_owner = liveness.ProcessStamp.model_validate_json(
        subprocess.check_output(
            [
                sys.executable,
                "-c",
                "from tools.agent_runner.liveness import current_stamp; print(current_stamp().model_dump_json())",
            ]
        )
    )
    runner_dir = fx.runner_dir()
    runner_dir.mkdir()
    liveness.write_run_stamp(runner_dir, uuid.uuid4().hex)
    review_dir = mod.ledger_dir(fx.spec) / "review-1"
    review_dir.mkdir(parents=True)
    mod._write_new(
        review_dir / "request.json",
        {
            "mode": "external",
            "request": fx.request().model_dump(mode="json"),
            "runner_dir": str(runner_dir),
            "owner": stopped_owner.model_dump(mode="json"),
        },
    )
    mod._write_new(
        review_dir / "review.json", mod._record("external", reasons=["the runner did not finish"], elapsed_seconds=0.0)
    )

    closed = mod.close(review_dir)
    mod.cleanup(review_dir)

    assert runner_dir.is_dir()
    assert (runner_dir / liveness.RUN_STAMP).is_file()
    assert closed["state"] != "closed"
    assert not (review_dir / "close.json").exists()


def test_result_for_another_spec_version_is_not_adopted(fx: Fixture) -> None:
    payload = {**completed([]), "spec_sha256": "0" * 64}

    summary = fx.run_external(fx.scenario("a", payload))

    assert summary["state"] == "failed"
    assert summary["recovery"] == "retryable"


def test_a_result_with_another_review_id_is_not_corrected(fx: Fixture) -> None:
    raw = raw_result([finding("S1", "important")]).replace("ECHO_REVIEW_ID", "0" * 32)
    summary = fx.run_external(fx.scenario("other", completed([]), raw=raw))
    assert summary["state"] == "failed"
    assert summary["recovery"] == "retryable"
    record = json.loads((Path(summary["review_dir"]) / "review.json").read_text(encoding="utf-8"))
    assert record["result"] is None and record["correction"] is None


def test_correction_keeps_findings_verdict_and_severity(fx: Fixture) -> None:
    item = {**finding("S1", "important"), "severity": "Important", "note": ""}
    payload: dict[str, object] = {**completed([item]), "review_id": "ECHO_UPPER_REVIEW_ID", "extra": None}
    payload["spec_sha256"] = "ECHO_SPEC_SHA256"
    del payload["incomplete"]
    raw = json.dumps(payload, ensure_ascii=False, indent=2)
    summary = fx.run_external(fx.scenario("corrected", completed([]), raw=raw))
    assert summary["state"] == "completed", summary
    result = json.loads((Path(summary["review_dir"]) / "review.json").read_text(encoding="utf-8"))["result"]
    assert result["status"] == "completed"
    assert result["findings"] == [finding("S1", "important")]


def test_corrected_trailing_comma_response_is_preserved(fx: Fixture) -> None:
    item = finding("S1", "minor")
    item["problem"] = '受け入れ基準が「無い」\n引用符 " を含む'
    raw = raw_result([item])
    marker = '\n  ],\n  "incomplete"'
    assert marker in raw
    raw = raw.replace(marker, ',\n  ],\n  "incomplete"', 1)

    summary = fx.run_external(fx.scenario("a", completed([]), raw=raw))

    assert summary["state"] == "completed"
    assert any(item["kind"] == "trailing_commas" for item in summary["correction"]["items"])
    review_dir = Path(summary["review_dir"])
    expected = raw.replace("ECHO_REVIEW_ID", summary["review_id"]).replace("ECHO_SPEC_SHA256", summary["spec_sha256"])
    assert Path(summary["response_path"]).read_text(encoding="utf-8") == expected
    record = json.loads((review_dir / "review.json").read_text(encoding="utf-8"))
    assert all(attempt["payload"] is None for result in record["batch"]["results"] for attempt in result["attempts"])
    mod.cleanup(review_dir)
    assert (review_dir / "response.txt").is_file()


@pytest.mark.parametrize(
    "raw",
    [
        '{"review_id": "a", "value": 1}\n{"review_id": "b", "value": 2}',
        '{"review_id": "a"}\n{"review_id": "b"}\n{"review_id": "a"}',
        json.dumps([completed([]), completed([])], ensure_ascii=False),
        f"```json\n[{raw_result([])}]\n```",
        f"[{raw_result([])},",
        f"{raw_result([])}\n{{",
    ],
)
def test_ambiguous_response_is_not_completed(fx: Fixture, raw: str) -> None:
    summary = fx.run_external(fx.scenario("a", completed([]), raw=raw))

    assert summary["state"] == "failed"
    assert summary["recovery"] == "retryable"


@pytest.mark.parametrize("trailing_comma", [False, True])
def test_duplicate_keys_are_not_completed_or_repaired(fx: Fixture, trailing_comma: bool) -> None:
    raw = raw_result([finding("S1", "important")])
    marker = '\n  "incomplete"'
    assert marker in raw
    duplicated = raw.replace(marker, '\n  "findings": [],\n  "incomplete"', 1)
    if trailing_comma:
        duplicated = duplicated.replace("\n}", ",\n}", 1)

    summary = fx.run_external(fx.scenario("a", completed([]), raw=duplicated))

    assert summary["state"] == "failed"
    assert summary["recovery"] == "retryable"
    assert summary["findings"] is None
    if trailing_comma:
        with pytest.raises(mod.ReviewInputError):
            mod.repair(Path(summary["review_dir"]), fx.result(summary, []), "重複キーを残した")


def test_repaired_trailing_comma_reaches_decide_and_rereview(fx: Fixture) -> None:
    summary, review_dir = fx.repairable_review(finding("S1", "important"))

    repaired = mod.repair(review_dir, fx.candidate(summary), "末尾カンマを除いた")

    assert repaired["state"] == "completed", repaired
    assert repaired["repaired"] is True
    repair = json.loads((review_dir / "repair.json").read_text(encoding="utf-8"))
    assert repair["normalization"] == ["trailing_commas"]
    assert json.loads((review_dir / "review.json").read_text(encoding="utf-8"))["state"] == "failed"
    fx.spec.write_bytes(fx.spec.read_bytes() + "反映した節\n".encode())
    assert mod.decide(review_dir, fx.decisions([adopt("S1")]))["next"] == "rereview"

    second = fx.run_external(fx.scenario("second", completed([])))

    assert second["state"] == "completed", second
    assert second["round"] == 2
    assert mod.decide(Path(second["review_dir"]), fx.decisions([]))["next"] == "plan"


def test_interrupted_repair_is_not_read_as_completed(fx: Fixture) -> None:
    summary, review_dir = fx.repairable_review(finding("S1", "important"))
    (review_dir / "candidate.json").write_bytes(fx.candidate(summary).read_bytes())
    (review_dir / "repair.json").write_text('{"reason": "末尾カンマ', encoding="utf-8")
    fx.spec.write_bytes(fx.spec.read_bytes() + "反映した節\n".encode())
    with pytest.raises(mod.ReviewInputError):
        mod.decide(review_dir, fx.decisions([adopt("S1")]))
    assert not (review_dir / "decisions.json").exists()
    with pytest.raises(mod.ReviewInputError):
        mod.next_round(review_dir.parent)


def test_repair_refuses_a_changed_finding(fx: Fixture) -> None:
    summary, review_dir = fx.repairable_review(finding("S1", "minor"))

    with pytest.raises(mod.ReviewInputError):
        mod.repair(review_dir, fx.candidate(summary, severity="important"), "重要度を変えた")

    assert not (review_dir / "candidate.json").exists()
    assert not (review_dir / "repair.json").exists()


def test_replaced_candidate_is_refused_by_decide(fx: Fixture) -> None:
    summary, review_dir = fx.repairable_review(finding("S1", "minor"))
    mod.repair(review_dir, fx.candidate(summary), "末尾カンマを除いた")
    candidate_path = review_dir / "candidate.json"
    changed = json.loads(candidate_path.read_text(encoding="utf-8"))
    changed["findings"][0]["problem"] = "差し替えた指摘"
    candidate_path.write_text(json.dumps(changed, ensure_ascii=False), encoding="utf-8")

    with pytest.raises(mod.ReviewInputError):
        mod.decide(review_dir, fx.decisions([reject("S1")]))

    assert not (review_dir / "decisions.json").exists()


def test_repair_refuses_after_head_moved(fx: Fixture) -> None:
    summary, review_dir = fx.repairable_review(finding("S1", "minor"))
    (fx.feature / "src/a.py").write_text("a = 2\n", encoding="utf-8")
    git(fx.feature, "add", "-A")
    git(fx.feature, "commit", "-qm", "moved")

    with pytest.raises(mod.ReviewInputError):
        mod.repair(review_dir, fx.candidate(summary), "末尾カンマを除いた")


def test_retry_after_invalid_shape_completes_in_the_same_round(fx: Fixture) -> None:
    missing = completed([])
    del missing["findings"]
    first = fx.run_external(fx.scenario("first", missing))
    assert first["state"] == "failed"
    assert first["recovery"] == "retryable"

    retried = mod.retry(
        fx.config(Assignment(agents=["a"]), {"a": fx.agent("a", fx.scenario("retry", completed([])))}),
        Path(first["review_dir"]),
        fx.runner_dir(),
        adapter_loader=FakeAdapter(),
    )

    assert retried["state"] == "completed", retried
    assert retried["retry_of"] == "review-1"
    assert retried["round"] == 1
    assert mod.decide(Path(retried["review_dir"]), fx.decisions([]))["next"] == "plan"


def test_second_failure_after_retry_stops_without_launching(fx: Fixture) -> None:
    counter = fx.tmp / "launches"
    steps = [{"kind": "append", "path": str(counter), "content": "x"}]
    first = fx.run_external(fx.scenario("first", completed([]), steps, raw="not JSON"))
    assert first["state"] == "failed"
    assert first["recovery"] == "retryable"
    retry_scenario = fx.scenario("retry", completed([]), steps, raw="still not JSON")
    retried = mod.retry(
        fx.config(Assignment(agents=["a"]), {"a": fx.agent("a", retry_scenario)}),
        Path(first["review_dir"]),
        fx.runner_dir(),
        adapter_loader=FakeAdapter(),
    )
    assert retried["state"] == "failed"
    assert retried["recovery"] == "retryable"
    assert counter.read_text(encoding="utf-8") == "xx"

    with pytest.raises(mod.ReviewInputError):
        mod.retry(
            fx.config(Assignment(agents=["a"]), {"a": fx.agent("a", fx.scenario("third", completed([]), steps))}),
            Path(retried["review_dir"]),
            fx.runner_dir(),
            adapter_loader=FakeAdapter(),
        )
    with pytest.raises(mod.ReviewInputError):
        fx.run_external(fx.scenario("again", completed([]), steps))

    assert counter.read_text(encoding="utf-8") == "xx"
    assert not (mod.ledger_dir(fx.spec) / "review-3").exists()


def test_same_request_after_reviewer_wrote_is_refused_without_launching(fx: Fixture) -> None:
    counter = fx.tmp / "launches"
    steps = [{"kind": "append", "path": str(counter), "content": "x"}]
    first = fx.run_external(fx.scenario("first", completed([]), [*steps, {"kind": "write", "path": "src/a.py"}]))
    assert first["state"] == "failed"
    assert any(cause["kind"] == "reviewer_wrote" for cause in first["failure"]["causes"])
    review_dir = Path(first["review_dir"])
    reviews_before = set(review_dir.parent.iterdir())

    with pytest.raises(mod.AdmissionRejected) as error:
        fx.run_external(fx.scenario("again", completed([]), steps))

    assert error.value.check == "resubmit_unsafe"

    assert counter.read_text(encoding="utf-8") == "x"
    assert set(review_dir.parent.iterdir()) == reviews_before


def test_same_request_limit_still_applies_after_a_different_request(fx: Fixture) -> None:
    counter = fx.tmp / "launches"
    steps = [{"kind": "append", "path": str(counter), "content": "x"}]
    first = fx.run_external(fx.scenario("first", completed([]), steps, raw="not JSON"))
    assert first["state"] == "failed"
    assert first["recovery"] == "retryable"
    retry_scenario = fx.scenario("retry", {}, steps, status="response_failed")
    retried = mod.retry(
        fx.config(Assignment(agents=["a"]), {"a": fx.agent("a", retry_scenario)}),
        Path(first["review_dir"]),
        fx.runner_dir(),
        adapter_loader=FakeAdapter(),
    )
    assert retried["state"] == "failed"
    assert retried["recovery"] is None

    for name in ("again-1", "again-2"):
        resubmitted = fx.run_external(fx.scenario(name, {}, steps, status="response_failed"))
        assert resubmitted["state"] == "failed"
    context = fx.context
    fx.context += "追加のコメントを確認した。\n再現条件も追記した。\n"
    other = fx.run_external(fx.scenario("other-context", {}, steps, status="response_failed"))
    assert other["state"] == "failed"
    fx.context = context
    assert counter.read_text(encoding="utf-8") == "xxxxx"
    reviews_before = sorted(path.name for path in mod.ledger_dir(fx.spec).iterdir())

    with pytest.raises(mod.AdmissionRejected):
        fx.run_external(fx.scenario("again-3", completed([]), steps))

    assert counter.read_text(encoding="utf-8") == "xxxxx"
    assert sorted(path.name for path in mod.ledger_dir(fx.spec).iterdir()) == reviews_before


def test_retry_refuses_a_changed_spec_or_head(fx: Fixture) -> None:
    first = fx.run_external(fx.scenario("first", completed([]), raw="not JSON"))
    assert first["recovery"] == "retryable"
    fx.spec.write_bytes(fx.spec.read_bytes() + "変更\n".encode())
    runner_dir = fx.runner_dir()

    with pytest.raises(mod.ReviewInputError):
        mod.retry(
            fx.config(Assignment(agents=["a"]), {"a": fx.agent("a", fx.scenario("retry", completed([])))}),
            Path(first["review_dir"]),
            runner_dir,
            adapter_loader=FakeAdapter(),
        )

    assert not (mod.ledger_dir(fx.spec) / "review-2").exists()
    assert not runner_dir.exists()


@pytest.mark.parametrize("changed", ["none", "spec", "head", "spec_reverted", "context", "repository"])
def test_a_changed_request_is_not_blocked_by_a_format_only_failure(fx: Fixture, changed: str) -> None:
    first = fx.run_external(fx.scenario("first", completed([]), raw="not JSON"))
    assert first["state"] == "failed"
    assert first["recovery"] == "retryable"
    scenario = fx.scenario("second", completed([]))
    if changed == "none":
        with pytest.raises(mod.ReviewInputError):
            fx.run_external(scenario)
        assert not scenario.with_suffix(".request.json").exists()
        return
    if changed == "spec":
        fx.spec.write_bytes(fx.spec.read_bytes() + "改訂\n".encode())
    elif changed == "spec_reverted":
        original = fx.spec.read_bytes()
        fx.spec.write_bytes(original + "改訂\n".encode())
        middle = fx.run_external(fx.scenario("middle", completed([]), raw="not JSON"))
        assert middle["state"] == "failed"
        assert middle["recovery"] == "retryable"
        fx.spec.write_bytes(original)
    elif changed == "head":
        (fx.feature / "src/a.py").write_text("a = 2\n", encoding="utf-8")
        git(fx.feature, "add", "-A")
        git(fx.feature, "commit", "-qm", "moved")
        fx.revision = git(fx.feature, "rev-parse", "HEAD")
    elif changed == "context":
        fx.context += "追加のコメントを確認した。\n"
    elif changed == "repository":
        isolated = fx.tmp / "isolated"
        git(fx.main, "worktree", "add", "-q", "--detach", str(isolated), fx.revision)
        fx.feature = isolated

    second = fx.run_external(scenario)

    assert second["state"] == "completed", second


def test_repair_of_a_retry_response(fx: Fixture) -> None:
    missing = completed([])
    del missing["findings"]
    first = fx.run_external(fx.scenario("first", missing))
    assert first["recovery"] == "retryable"
    raw = raw_result([finding("S1", "minor")])
    marker = '\n  ],\n  "incomplete"'
    assert marker in raw
    raw = raw.replace(marker, ',\n  ],\n  "incomplete"', 1)

    retried = mod.retry(
        fx.config(Assignment(agents=["a"]), {"a": fx.agent("a", fx.scenario("retry", completed([]), raw=raw))}),
        Path(first["review_dir"]),
        fx.runner_dir(),
        adapter_loader=FakeAdapter(),
    )
    retried = fx.legacy_repairable(retried)

    repaired = mod.repair(Path(retried["review_dir"]), fx.candidate(retried), "末尾カンマを除いた")

    assert repaired["state"] == "completed", repaired
    repair = json.loads((Path(retried["review_dir"]) / "repair.json").read_text(encoding="utf-8"))
    assert "trailing_commas" in repair["normalization"]


def test_secret_in_response_is_not_saved(fx: Fixture, monkeypatch: pytest.MonkeyPatch) -> None:
    secret = "secret-" + uuid.uuid4().hex
    monkeypatch.setenv("REVIEW_SPEC_TEST_TOKEN", secret)
    item = finding("S1", "minor")
    item["problem"] = f"回答に {secret} が入る"

    summary = fx.run_external(fx.scenario("a", completed([]), raw=raw_result([item])))

    assert summary["state"] == "completed", summary
    response = Path(summary["response_path"]).read_text(encoding="utf-8")
    record = (Path(summary["review_dir"]) / "review.json").read_text(encoding="utf-8")
    assert secret not in response
    assert secret not in record


def test_oversized_response_keeps_runner_dir(fx: Fixture, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(mod, "RESPONSE_LIMIT", 8)

    summary = fx.run_external(fx.scenario("a", completed([]), raw=raw_result([finding("S1", "minor")])))

    assert summary["state"] == "failed"
    assert summary["recovery"] == "retryable"
    review_dir = Path(summary["review_dir"])
    assert not (review_dir / "response.txt").exists()
    request = json.loads((review_dir / "request.json").read_text(encoding="utf-8"))
    runner_dir = Path(request["runner_dir"])

    cleaned = mod.cleanup(review_dir)

    assert cleaned["removed_runner_dir"] is False
    assert runner_dir.is_dir()
    assert any(item["path"] == str(runner_dir) for item in cleaned["retained"])


def test_spec_changed_during_review_is_not_adopted(fx: Fixture) -> None:
    steps = [{"kind": "append", "path": str(fx.spec), "content": "追記\n"}]

    assert fx.run_external(fx.scenario("a", completed([]), steps))["state"] == "failed"


def test_rerequest_after_a_spec_change_is_limited_to_once(fx: Fixture) -> None:
    counter = fx.tmp / "launches"
    steps = [
        {"kind": "append", "path": str(fx.spec), "content": "追記\n"},
        {"kind": "append", "path": str(counter), "content": "x"},
    ]
    first = fx.run_external(fx.scenario("first", completed([]), steps))
    assert first["state"] == "failed"
    assert first["recovery"] == "rerequestable"

    # 同じ担当の通常の review は、記録の付かない新しい依頼で上限を迂回できない
    with pytest.raises(mod.ReviewInputError):
        fx.run_external(fx.scenario("again", completed([]), steps))
    assert counter.read_text(encoding="utf-8") == "x"

    config = fx.config(Assignment(agents=["a"]), {"a": fx.agent("a", fx.scenario("second", completed([]), steps))})
    second = mod.rerequest(
        config, Path(first["review_dir"]), fx.request(), fx.runner_dir(), adapter_loader=FakeAdapter()
    )
    assert second["state"] == "failed"
    assert second["rerequest_of"] == Path(first["review_dir"]).name
    assert second["recovery"] is None

    with pytest.raises(mod.ReviewInputError):
        mod.rerequest(config, Path(second["review_dir"]), fx.request(), fx.runner_dir(), adapter_loader=FakeAdapter())
    assert counter.read_text(encoding="utf-8") == "xx"


def test_spec_change_with_another_failure_is_not_rerequestable(fx: Fixture) -> None:
    steps = [
        {"kind": "append", "path": str(fx.spec), "content": "追記\n"},
        {"kind": "write", "path": "src/a.py"},
    ]
    summary = fx.run_external(fx.scenario("a", completed([]), steps))
    assert summary["state"] == "failed"
    assert len(summary["reasons"]) > 1
    assert summary["recovery"] is None


def test_changes_in_a_failed_primary_worktree_block_the_fallback_result(fx: Fixture) -> None:
    # 一次担当は自分の worktree を変えて実行に失敗し、fallback は正しく終える
    primary = fx.scenario("a", {}, [{"kind": "write", "path": "src/a.py"}], status="response_failed")
    fallback = fx.scenario("c", completed([]))

    summary = fx.run_external_with_fallback(primary, fallback)

    assert summary["actual_agent"] == "c"
    assert summary["state"] == "failed"


@pytest.mark.parametrize(
    ("primary_status", "invalid_response", "spec_changed", "state", "recovery"),
    [
        pytest.param("awaiting_approval", True, False, "failed", None, id="invalid-response"),
        pytest.param("awaiting_approval", False, True, "failed", None, id="changed-spec-pending-approval"),
        pytest.param("response_failed", False, True, "failed", "rerequestable", id="changed-spec-ordinary-failure"),
        pytest.param("awaiting_approval", False, False, "completed", None, id="unchanged-spec"),
    ],
)
def test_pending_primary_approval_blocks_recovery_after_fallback(
    fx: Fixture, primary_status: str, invalid_response: bool, spec_changed: bool, state: str, recovery: str | None
) -> None:
    primary = fx.scenario("a", {}, status=primary_status)
    steps = [{"kind": "append", "path": str(fx.spec), "content": "追記\n"}] if spec_changed else []
    raw = "not JSON" if invalid_response else raw_result([]).removesuffix("\n}") + ",\n}"
    fallback = fx.scenario("c", completed([]), steps, raw=raw)
    config = fx.config(
        Assignment(agents=["a"], fallback=["c"]), {"a": fx.agent("a", primary), "c": fx.agent("c", fallback)}
    )

    summary = mod.review(config, fx.request(), fx.runner_dir(), adapter_loader=FakeAdapter())

    assert summary["actual_agent"] == "c"
    assert summary["state"] == state
    assert summary["recovery"] == recovery
    if spec_changed and recovery is None:
        assert len(summary["reasons"]) > 1
        # 以前の版が Spec の変更だけを理由に再依頼できると記録した場合も、起動前に止める。
        review_dir = Path(summary["review_dir"])
        path = review_dir / "review.json"
        record = json.loads(path.read_text(encoding="utf-8"))
        record.update(reasons=[mod.SPEC_CHANGED], recovery="rerequestable")
        path.write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")
        runner_dir = fx.runner_dir()

        with pytest.raises(mod.ReviewInputError):
            mod.rerequest(config, review_dir, fx.request(), runner_dir, adapter_loader=FakeAdapter())
        assert not runner_dir.exists()


def test_review_whose_reviewer_deleted_its_worktree_is_not_adopted(fx: Fixture) -> None:
    # 担当が自分の worktree を消すと、writes = false の違反を確かめられないまま正しい形の結果が戻る
    scenario = fx.scenario("a", completed([]), [{"kind": "delete"}])

    assert fx.run_external(scenario)["state"] == "failed"


def test_agy_diagnostic_survives_cleanup_without_input_text(fx: Fixture, tmp_path: Path) -> None:
    # agy の拒否理由と後続終端は有限分類だけを review.json に残し、入力本文は診断へ写さない。
    # 同じ成功宣言でも拒否の起点が異なれば別の分類が残り、cleanup の後も review.json から読める。
    sentinel = "agy-diagnostic-sentinel-" + uuid.uuid4().hex
    context = "文脈マーカー「非 ASCII」の 1 行目。\n改行した 2 行目。\n" + sentinel
    request = fx.request()
    request.context = context
    diagnostics: list[dict[str, object]] = []
    for scenario in ("response_before_input", "changed_step_type"):
        cli = write_agy_cli(tmp_path / f"agy-cli-{scenario}", scenario=scenario)
        agent = Agent(runtime="agy", command=[sys.executable, str(cli)], model="model-a", env=["PATH"])
        runner_dir = fx.runner_dir()

        summary = mod.review(
            fx.config(Assignment(agents=["a"]), {"a": agent}), request, runner_dir, adapter_loader=load_adapter
        )

        assert summary["state"] == "failed", summary
        review_dir = Path(summary["review_dir"])
        before = json.loads((review_dir / "review.json").read_text(encoding="utf-8"))
        stdout_path = Path(before["batch"]["results"][0]["attempts"][0]["stdout_path"])
        # sentinel と非 ASCII の本文は collector が実際に読んだ生出力へ届いていた
        # （空振りの診断を合格にしない）
        stdout = stdout_path.read_text(encoding="utf-8")
        assert sentinel in stdout and "文脈マーカー" in stdout

        mod.cleanup(review_dir)

        # cleanup の後も、保存済みの review.json から診断を欠落なく読める
        after = json.loads((review_dir / "review.json").read_text(encoding="utf-8"))
        found = [
            attempt["collection_diagnostic"] for result in after["batch"]["results"] for attempt in result["attempts"]
        ]
        assert len(found) == 1
        diagnostic = cast(dict[str, object], found[0])
        # cleanup の前後で分類が変わらず、有限の語彙の値として読める
        assert diagnostic == before["batch"]["results"][0]["attempts"][0]["collection_diagnostic"]
        CollectionDiagnostic.model_validate(diagnostic)
        diagnostics.append(diagnostic)

    # 両方とも終端の宣言は同じだが、拒否の起点が異なるため理由は別の有限分類になる
    assert len({diagnostic["terminal"] for diagnostic in diagnostics}) == 1
    assert len({diagnostic["reason"] for diagnostic in diagnostics}) == 2
    saved = json.dumps(diagnostics, ensure_ascii=False)
    assert sentinel not in saved and context not in saved


def test_decide_refuses_missing_or_unreflected_decisions(fx: Fixture) -> None:
    review_dir = fx.completed_review([finding("S1", "important"), finding("S2", "minor")])

    with pytest.raises(mod.ReviewInputError):  # 採用があるのに Spec が変わっていない
        mod.decide(review_dir, fx.decisions([adopt("S1"), reject("S2")]))
    fx.spec.write_bytes(fx.spec.read_bytes() + "反映した節\n".encode())
    with pytest.raises(mod.ReviewInputError):  # S2 の採否が無い
        mod.decide(review_dir, fx.decisions([adopt("S1")]))

    assert not (review_dir / "decisions.json").exists()


def test_no_new_review_after_the_first_review_leads_to_the_plan(fx: Fixture) -> None:
    first = fx.completed_review([finding("S1", "minor")])
    assert mod.decide(first, fx.decisions([reject("S1")]))["next"] == "plan"

    with pytest.raises(mod.ReviewInputError):
        fx.run_external(fx.scenario("again", completed([])))


def test_important_adoption_leads_to_one_rereview_of_the_current_spec(fx: Fixture) -> None:
    first = fx.completed_review([finding("S1", "important")])
    fx.spec.write_bytes(fx.spec.read_bytes() + "反映した節\n".encode())
    assert mod.decide(first, fx.decisions([adopt("S1")]))["next"] == "rereview"

    second = fx.run_external(fx.scenario("second", completed([])))

    assert second["state"] == "completed", second
    assert second["round"] == 2
    prompt = (Path(second["review_dir"]) / "prompt.txt").read_text(encoding="utf-8")
    assert "反映した節" in prompt
    assert "Issue の受け入れ基準と照合した" in prompt  # 前回の採否の理由
    assert mod.decide(Path(second["review_dir"]), fx.decisions([]))["next"] == "plan"
    with pytest.raises(mod.ReviewInputError):  # 3 回目は始めない
        fx.run_external(fx.scenario("third", completed([])))


AGENT_TOML = """
schema_version = 1

[agents.a]
runtime = "pi"
command = ["fake"]
model = "model-a"

[agents.b]
runtime = "pi"
command = ["fake"]
model = "model-b"

[agents.c]
runtime = "pi"
command = ["fake"]
model = "model-c"

[roles.spec-review]
writes = false
deadline_seconds = 60
result_shape = "json"
"""


def run_cli(tmp_path: Path, assignment: str, *args: str) -> subprocess.CompletedProcess[str]:
    """helper を実際に起動する。"""
    template = tmp_path / "agent-runner.toml"
    template.write_text(AGENT_TOML + assignment, encoding="utf-8")
    return subprocess.run(
        [sys.executable, str(SCRIPT), args[0], "--template", str(template), *args[1:]],
        capture_output=True,
        text=True,
    )


def test_review_without_spec_review_creates_no_record(fx: Fixture) -> None:
    # 雛形に spec-review の割り当て（self）があっても、引数が無ければレビューの記録を作らない
    request = fx.tmp / "request.json"
    request.write_text(fx.request().model_dump_json(), encoding="utf-8")

    result = run_cli(
        fx.tmp, '\n[workflows.issue.assignments.spec-review]\nagents = ["self"]\n', "review", "--request", str(request)
    )

    assert result.returncode != 0
    assert not mod.ledger_dir(fx.spec).exists()


def test_check_replaces_the_configured_reviewer(tmp_path: Path) -> None:
    # 設定の agents ではなく引数の担当を選び、設定の fallback は保つ
    assignment = '\n[workflows.issue.assignments.spec-review]\nagents = ["a"]\nfallback = ["c"]\n'

    result = run_cli(tmp_path, assignment, "check", "--spec-review", "b")

    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload["assignment"] == {"agents": ["b"], "fallback": ["c"]}
    assert payload["self"] is False


def test_rereview_with_another_assignment_is_refused(fx: Fixture) -> None:
    first = fx.completed_review([finding("S1", "important")])
    fx.spec.write_bytes(fx.spec.read_bytes() + "反映した節\n".encode())
    assert mod.decide(first, fx.decisions([adopt("S1")]))["next"] == "rereview"
    other = fx.config(Assignment(agents=["c"]), {"c": fx.agent("c", fx.scenario("c", completed([])))})

    with pytest.raises(mod.ReviewInputError):
        mod.review(other, fx.request(), fx.runner_dir(), adapter_loader=FakeAdapter())

    assert [path.name for path in mod.ledger_dir(fx.spec).iterdir()] == ["review-1"]


# stdout を空にし、stderr に argv[1] の文を書いて、receipt を書かずに終了コード 1 で終わる担当
FAILING = "import sys; sys.stderr.write(sys.argv[1]); sys.exit(1)"


def failing_agent(message: str) -> Agent:
    return Agent(runtime="pi", command=[sys.executable, "-c", FAILING, message], model="a", env=["PATH"])


def preflight_message(name: str) -> str:
    """Pi のランチャーの起動前確認（資格情報の不足）に当たる stderr。name は設定の env に無い名前。"""
    return f"[{Path(sys.executable).name}] {name} is not set\n非 ASCII の 2 行目「設定」\n"


def test_failed_review_diagnostic_survives_cleanup_without_log_text(fx: Fixture) -> None:
    secret = "X" + uuid.uuid4().hex.upper() + "_TOKEN"
    config = fx.config(Assignment(agents=["a"]), {"a": failing_agent(preflight_message(secret))})

    summary = mod.review(config, fx.request(), fx.runner_dir(), adapter_loader=FakeAdapter())

    assert summary["state"] == "failed", summary
    review_dir = Path(summary["review_dir"])
    before = json.loads((review_dir / "review.json").read_text(encoding="utf-8"))
    stderr_path = Path(before["batch"]["results"][0]["attempts"][0]["stderr_path"])
    assert secret in stderr_path.read_text(encoding="utf-8")

    cleaned = mod.cleanup(review_dir)

    assert cleaned["removed_runner_dir"] is True
    runner_dir = Path(json.loads((review_dir / "request.json").read_text(encoding="utf-8"))["runner_dir"])
    assert not runner_dir.exists()
    record = json.loads((review_dir / "review.json").read_text(encoding="utf-8"))
    assert [d["cause"] for d in record["diagnostics"]] == ["authentication"]
    assert [d["cause"] for d in summary["diagnostics"]] == ["authentication"]
    for path in review_dir.rglob("*"):
        if path.is_file() and not path.is_symlink():
            assert secret not in path.read_text(encoding="utf-8")
    assert secret not in json.dumps(summary, ensure_ascii=False)


def test_unsaved_diagnostic_keeps_runner_logs_and_review_result(fx: Fixture, monkeypatch: pytest.MonkeyPatch) -> None:
    baseline_config = fx.config(
        Assignment(agents=["a"]),
        {"a": failing_agent(preflight_message("X" + uuid.uuid4().hex.upper() + "_TOKEN"))},
    )
    baseline_summary = mod.review(baseline_config, fx.request(), fx.runner_dir(), adapter_loader=FakeAdapter())
    baseline_dir = Path(baseline_summary["review_dir"])
    baseline_record = json.loads((baseline_dir / "review.json").read_text(encoding="utf-8"))
    mod.cleanup(baseline_dir)

    hidden = "diagnostic-error-sentinel-" + uuid.uuid4().hex

    def fail_diagnose(*_args: object, **_kwargs: object) -> Any:
        raise OSError(errno.EACCES, f"{hidden} {fx.tmp}")

    monkeypatch.setattr(mod.diagnostics, "diagnose_attempt", fail_diagnose)

    config = fx.config(
        Assignment(agents=["a"]),
        {"a": failing_agent(preflight_message("X" + uuid.uuid4().hex.upper() + "_TOKEN"))},
    )
    runner_dir = fx.runner_dir()
    summary = mod.review(config, fx.request(), runner_dir, adapter_loader=FakeAdapter())

    review_dir = Path(summary["review_dir"])
    record = json.loads((review_dir / "review.json").read_text(encoding="utf-8"))
    assert record["diagnostics"] is None
    assert isinstance(record["diagnostic_error"], str) and record["diagnostic_error"]
    assert record["batch"] is not None
    assert {k: record[k] for k in ("state", "reasons", "recovery")} == {
        k: baseline_record[k] for k in ("state", "reasons", "recovery")
    }
    assert summary["diagnostic_error"] == record["diagnostic_error"]
    for path in review_dir.rglob("*"):
        if path.is_file() and not path.is_symlink():
            assert hidden not in path.read_text(encoding="utf-8")
    assert hidden not in json.dumps(summary, ensure_ascii=False)

    cleaned = mod.cleanup(review_dir)

    assert runner_dir.is_dir()
    assert cleaned["removed_runner_dir"] is False
    assert str(runner_dir) in [item["path"] for item in cleaned["retained"]]


def test_failure_guidance_preserves_blocking_cause(fx: Fixture) -> None:
    """再依頼できる失敗と未分類の原因が混じれば再依頼を保留し、停止条件も断定しない。"""
    config = fx.config(Assignment(agents=["a"]), {"a": failing_agent("connection reset")})
    summary = mod.review(config, fx.request(), fx.runner_dir(), adapter_loader=FakeAdapter())
    review_dir = Path(summary["review_dir"])
    record = json.loads((review_dir / "review.json").read_text(encoding="utf-8"))
    assert mod.failure_guidance(review_dir, record)["next_operations"]
    record["reasons"].append("unrecognized failure during collection")
    guidance = mod.failure_guidance(review_dir, record)
    assert not guidance["next_operations"]
    assert guidance["stop"]["condition"] is None
    mod.cleanup(review_dir)


def test_unclassified_failure_keeps_runner_logs(fx: Fixture) -> None:
    message = "Error: Operation canceled by user\n非 ASCII の 2 行目「中断」\n"
    config = fx.config(Assignment(agents=["a"]), {"a": failing_agent(message)})
    runner_dir = fx.runner_dir()

    summary = mod.review(config, fx.request(), runner_dir, adapter_loader=FakeAdapter())

    assert summary["state"] == "failed", summary
    review_dir = Path(summary["review_dir"])
    record = json.loads((review_dir / "review.json").read_text(encoding="utf-8"))
    assert [(d["state"] != "success", d["cause"]) for d in record["diagnostics"]] == [(True, "unknown")]
    stderr_path = Path(record["batch"]["results"][0]["attempts"][0]["stderr_path"])

    cleaned = mod.cleanup(review_dir)

    assert cleaned["removed_runner_dir"] is False
    assert runner_dir.is_dir()
    reasons = [item["reason"] for item in cleaned["retained"] if item["path"] == str(runner_dir)]
    assert len(reasons) == 1 and reasons[0]
    assert "Operation canceled by user" in stderr_path.read_text(encoding="utf-8")
