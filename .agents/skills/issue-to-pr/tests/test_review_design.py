"""Run review_design.py against real Git worktrees with scripted fake reviewers; no wrong review is adopted."""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from tools.agent_runner import Config
from tools.agent_runner.adapters import AdapterContext, AdapterOutcome, Capabilities, LaunchSpec
from tools.agent_runner.models import Agent, Assignment, Identity, Receipt, Role, Workflow

pytest_plugins = ("tools.test_support.plugin",)
# 偽の担当（PROGRAM）だけを起動するので、runner の担当（AGENT_RUNNER_DEPTH=1）の中でもテストの中だけ depth を外す
pytestmark = pytest.mark.usefixtures("outside_runner")

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "review_design.py"
SPEC = importlib.util.spec_from_file_location("issue_review_design", SCRIPT)
assert SPEC is not None and SPEC.loader is not None
mod: Any = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = mod
SPEC.loader.exec_module(mod)

# 偽の reviewer。受け取った Request をシナリオの隣に写し、payload の "ECHO" をプロンプトの
# review_id・spec_sha256 の行の値にして返す
PROGRAM = r"""
import json, pathlib, re, sys
request = json.load(sys.stdin)
scenario_path = pathlib.Path(sys.argv[1])
scenario = json.loads(scenario_path.read_text(encoding='utf-8'))
scenario_path.with_suffix('.request.json').write_text(json.dumps(request), encoding='utf-8')
keys = ('review_id', 'spec_sha256')
echo = {key: re.search('^' + key + r': (\S+)$', request['prompt'], re.M).group(1) for key in keys}
payload = {key: echo[key] if value == 'ECHO' else value for key, value in scenario['payload'].items()}
receipt = {key: request[key] for key in ('schema_version', 'run_id', 'request_id', 'agent_id', 'role')}
receipt.update(status='success', payload=json.dumps(payload, ensure_ascii=False))
pathlib.Path(sys.argv[2]).write_text(json.dumps(receipt), encoding='utf-8')
"""

# 他の役割の担当。起動されたら印を残す（設計レビューでは起動されてはいけない）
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


def git(repo: Path, *args: str) -> str:
    return subprocess.check_output(["git", "-C", str(repo), *args], text=True).strip()


def completed(verdict: str, concerns: list[dict[str, str]], questions: list[str] | None = None) -> dict[str, object]:
    return {
        "review_id": "ECHO",
        "spec_sha256": "ECHO",
        "status": "completed",
        "verdict": verdict,
        "assessment": "総評。\n「引用」を含む",
        "concerns": concerns,
        "questions_for_user": questions or [],
        "incomplete": [],
    }


def concern(identifier: str, severity: str, recommendation: str = "change") -> dict[str, str]:
    return {
        "id": identifier,
        "decision_ref": "D3",
        "problem": "別案のほうが良い",
        "evidence": "Spec の 4 節",
        "alternative": "既存の仕組みを使う",
        "tradeoffs": "差分が小さい",
        "impact": "内部構造だけ",
        "recommendation": recommendation,
        "severity": severity,
    }


def decision(identifier: str, kind: str, *, changes: bool = False) -> dict[str, object]:
    return {
        "id": identifier,
        "decision": kind,
        "changes_what_is_built": changes,
        "reason": "Issue と照合した",
        "reflected_in": "4 節" if kind == "adopt" else None,
    }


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
        self.spec = tmp_path / "docs_draft/superpowers/x-design.md"
        self.spec.parent.mkdir(parents=True)
        self.spec.write_bytes(SPEC_TEXT.encode("utf-8"))
        self.markers = {"spec-review": tmp_path / "spec-review-launched", "implement": tmp_path / "implement-launched"}
        self.runs = 0

    def scenario(self, name: str, payload: dict[str, object]) -> Path:
        path = self.tmp / f"{name}.json"
        path.write_text(json.dumps({"payload": payload}), encoding="utf-8")
        return path

    def agent(self, model: str, scenario: Path) -> Agent:
        return Agent(runtime="pi", command=[sys.executable, "-c", PROGRAM, str(scenario)], model=model, env=["PATH"])

    def config(self, scenario: Path, *, with_other_roles: bool = False) -> Config:
        agents = {"a": self.agent("a", scenario)}
        roles = {"design-review": Role(writes=False, deadline_seconds=60.0, result_shape="json")}
        assignments = {"design-review": Assignment(agents=["a"])}
        if with_other_roles:
            for role, marker in self.markers.items():
                command = [sys.executable, "-c", MARKER, str(marker)]
                agents[role] = Agent(runtime="pi", command=command, model=role, env=["PATH"])
                roles[role] = Role(writes=role == "implement", deadline_seconds=60.0, result_shape="json")
                assignments[role] = Assignment(agents=[role])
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
                    "title": "設計レビュー",
                    "body": "本文\n",
                },
                "context": "コメントは無い。\n",
            }
        )

    def run_external(self, scenario: Path, *, with_other_roles: bool = False) -> dict[str, Any]:
        self.runs += 1
        return mod.review(
            self.config(scenario, with_other_roles=with_other_roles),
            self.request(),
            self.tmp / f"runner-{self.runs}",
            adapter_loader=FakeAdapter(),
        )

    def completed_review(self, payload: dict[str, object]) -> Path:
        summary = self.run_external(self.scenario(f"review-{self.runs + 1}", payload))
        assert summary["state"] == "completed", summary
        return Path(summary["review_dir"])

    def decisions(self, items: list[dict[str, object]], *, answers: list[dict[str, object]] | None = None) -> Path:
        path = self.tmp / f"decisions-{len(list(self.tmp.glob('decisions-*.json')))}.json"
        payload: dict[str, object] = {"decisions": items}
        if answers is not None:
            payload["answers"] = answers
        path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        return path

    def reflect(self) -> None:
        self.spec.write_bytes(self.spec.read_bytes() + "反映した節\n".encode())


@pytest.fixture
def fx(tmp_path: Path) -> Fixture:
    return Fixture(tmp_path)


AGENT_TOML = """
schema_version = 1

[agents.a]
runtime = "pi"
command = ["fake"]
model = "model-a"

[roles.design-review]
writes = false
deadline_seconds = 60
result_shape = "json"

[workflows.issue.assignments.design-review]
agents = ["self"]
"""


def test_review_without_design_review_creates_no_record(fx: Fixture) -> None:
    # 雛形に design-review の割り当て（self）があっても、引数が無ければレビューの記録を作らない
    template = fx.tmp / "agent-runner.toml"
    template.write_text(AGENT_TOML, encoding="utf-8")
    request = fx.tmp / "request.json"
    request.write_text(fx.request().model_dump_json(), encoding="utf-8")

    result = subprocess.run(
        [sys.executable, str(SCRIPT), "review", "--template", str(template), "--request", str(request)],
        capture_output=True,
        text=True,
    )

    assert result.returncode != 0
    assert not mod.ledger_dir(fx.spec).exists()


def test_external_review_runs_only_the_design_review_role(fx: Fixture) -> None:
    scenario = fx.scenario("a", completed("sound", []))

    summary = fx.run_external(scenario, with_other_roles=True)

    assert summary["state"] == "completed", summary
    review_dir = Path(summary["review_dir"])
    assert not any(marker.exists() for marker in fx.markers.values())
    record = json.loads((review_dir / "review.json").read_text(encoding="utf-8"))
    assert list(record["batch"]["assignments"]) == ["design-review"]
    prompt = json.loads(scenario.with_suffix(".request.json").read_text(encoding="utf-8"))["prompt"]
    assert fx.spec.read_bytes().decode("utf-8") in prompt


@pytest.mark.parametrize("kind", ["other_spec", "incomplete"])
def test_unadoptable_results_are_not_decided(fx: Fixture, kind: str) -> None:
    payload = completed("sound", [])
    if kind == "other_spec":
        payload["spec_sha256"] = "0" * 64
    else:
        payload.update(status="incomplete", incomplete=["文脈が足りない"])

    summary = fx.run_external(fx.scenario("a", payload))

    assert summary["state"] == "failed"
    review_dir = Path(summary["review_dir"])
    with pytest.raises(mod.ReviewInputError):
        mod.decide(review_dir, fx.decisions([]))
    assert not (review_dir / "decisions.json").exists()


def test_unresolved_question_does_not_pass_the_gate(fx: Fixture) -> None:
    review_dir = fx.completed_review(completed("concerns", [concern("D1", "blocking")], ["移行は自動か手動か"]))
    fx.reflect()
    held: dict[str, object] = {
        "question": 1,
        "decision": "needs_judgment",
        "answer": None,
        "reason": "権限が要る",
        "reflected_in": None,
    }
    assert mod.decide(review_dir, fx.decisions([decision("D1", "adopt")], answers=[held]))["next"] == "stop"
    with pytest.raises(mod.ReviewInputError):  # 問いに答えない決め直し
        mod.decide(review_dir, fx.decisions([decision("D1", "adopt")]))
    assert not (review_dir / "redecision.json").exists()
    answered: dict[str, object] = {
        "question": 1,
        "decision": "answered",
        "answer": "自動\n（Issue の目的）",
        "reason": "Issue の作るもの 2",
        "reflected_in": "4 節",
    }
    with pytest.raises(mod.ReviewInputError):  # 決め直しで新たに答えた問いを、停止の時点から Spec に反映していない
        mod.decide(review_dir, fx.decisions([decision("D1", "adopt")], answers=[answered]))
    assert not (review_dir / "redecision.json").exists()
    fx.reflect()
    assert mod.decide(review_dir, fx.decisions([decision("D1", "adopt")], answers=[answered]))["next"] == "continue"


def test_recheck_runs_once_and_a_closed_gate_is_not_redecided(fx: Fixture) -> None:
    first = fx.completed_review(completed("concerns", [concern("D1", "blocking")]))
    fx.reflect()
    outcome = mod.decide(first, fx.decisions([decision("D1", "adopt")]))
    assert (outcome["next"], outcome["recheck"]) == ("continue", True)
    with pytest.raises(mod.ReviewInputError):  # continue の門は決め直せない
        mod.decide(first, fx.decisions([decision("D1", "adopt")]))
    assert not (first / "redecision.json").exists()
    second = fx.completed_review(completed("sound", []))
    assert mod.decide(second, fx.decisions([]))["recheck"] is False
    with pytest.raises(mod.ReviewInputError):  # 3 回目は始めない
        fx.run_external(fx.scenario("third", completed("sound", [])))
    assert sorted(path.name for path in mod.ledger_dir(fx.spec).iterdir()) == ["review-1", "review-2"]


def test_spec_review_does_not_start_while_the_design_gate_is_unresolved(fx: Fixture) -> None:
    first = fx.completed_review(completed("concerns", [concern("D1", "blocking")]))
    fx.reflect()
    assert mod.decide(first, fx.decisions([decision("D1", "adopt")]))["recheck"] is True
    spec_config = Config(
        agents={"a": fx.agent("a", fx.scenario("spec", completed("sound", [])))},
        roles={"spec-review": Role(writes=False, deadline_seconds=60.0, result_shape="json")},
        workflows={"issue": Workflow(assignments={"spec-review": Assignment(agents=["a"])})},
    )
    with pytest.raises(mod.ReviewInputError):
        mod.review_spec.review(spec_config, fx.request(), fx.tmp / "spec-runner", adapter_loader=FakeAdapter())
    assert not mod.review_spec.ledger_dir(fx.spec).exists()
    second = fx.completed_review(completed("concerns", [concern("D1", "blocking")]))
    assert mod.decide(second, fx.decisions([decision("D1", "needs_judgment")]))["next"] == "stop"
    with pytest.raises(mod.ReviewInputError):  # 再確認の結果が stop のまま
        mod.review_spec.review(spec_config, fx.request(), fx.tmp / "spec-runner", adapter_loader=FakeAdapter())
    assert not mod.review_spec.ledger_dir(fx.spec).exists()


def test_design_review_does_not_start_after_the_spec_review(fx: Fixture) -> None:
    fx.spec.with_suffix(".spec-review").mkdir()

    with pytest.raises(mod.ReviewInputError):
        fx.run_external(fx.scenario("a", completed("sound", [])))

    assert not mod.ledger_dir(fx.spec).exists()


def test_design_review_runs_once_after_the_decisions(fx: Fixture) -> None:
    review_dir = fx.completed_review(completed("concerns", [concern("D1", "worth_considering")]))
    fx.reflect()
    assert mod.decide(review_dir, fx.decisions([decision("D1", "adopt")]))["next"] == "continue"

    with pytest.raises(mod.ReviewInputError):
        fx.run_external(fx.scenario("again", completed("sound", [])))

    assert [path.name for path in mod.ledger_dir(fx.spec).iterdir()] == ["review-1"]
