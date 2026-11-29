"""Plan と Spec の組を、一時 Git リポジトリと偽の担当を使ってレビューする。"""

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
# 起動するのは偽の担当だけなので、テストの中だけ runner の depth を外す。
pytestmark = pytest.mark.usefixtures("outside_runner")

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "review_plan.py"


def plan_module() -> Any:
    spec = importlib.util.spec_from_file_location("issue_review_plan", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


PROGRAM = r"""
import json, pathlib, re, sys
request = json.load(sys.stdin)
scenario_path = pathlib.Path(sys.argv[1])
scenario = json.loads(scenario_path.read_text(encoding='utf-8'))
scenario_path.with_suffix('.request.json').write_text(json.dumps(request), encoding='utf-8')
keys = ('review_id', 'spec_sha256')
echo = {key: re.search('^' + key + r': (\S+)$', request['prompt'], re.M).group(1) for key in keys}
payload = {key: echo[key] if value == 'ECHO' else value for key, value in scenario['payload'].items()}
if 'touch' in scenario:
    with pathlib.Path(scenario['touch']).open('ab') as file:
        file.write('依頼後の変更\n'.encode('utf-8'))
receipt = {key: request[key] for key in ('schema_version', 'run_id', 'request_id', 'agent_id', 'role')}
receipt.update(status='success', payload='レビュー結果\n```json\n' + json.dumps(payload, ensure_ascii=False) + '\n```')
pathlib.Path(sys.argv[2]).write_text(json.dumps(receipt), encoding='utf-8')
"""

SPEC_TEXT = (
    '# 設計\r\n\r\n| 列 | 値 |\r\n| --- | --- |\r\n| a | `b` |\r\n\r\n```bash\r\necho "$HOME" `date`\r\n```\r\n'
)
PLAN_TEXT = (
    '# 実装計画\r\n\r\n| 担当 | 作業 |\r\n| --- | --- |\r\n| a | `src/a.py` |\r\n\r\n```bash\r\nls "$PWD"\r\n```\r\n'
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


def completed(severity: str) -> dict[str, object]:
    return {
        "review_id": "ECHO",
        "spec_sha256": "ECHO",
        "status": "completed",
        "findings": [
            {
                "id": "S1",
                "section": "検証",
                "problem": "検証が足りない",
                "evidence": "受け入れ条件の 2 番目",
                "impact": "誤りを見逃す",
                "severity": severity,
                "suggestion": "検証を追加する",
            }
        ],
        "incomplete": [],
    }


class Fixture:
    def __init__(self, tmp_path: Path) -> None:
        self.tmp = tmp_path
        main = tmp_path / "repo"
        (main / "src").mkdir(parents=True)
        git(main, "init", "-q", "-b", "main")
        git(main, "config", "user.name", "Fixture")
        git(main, "config", "user.email", "fixture@example.invalid")
        (main / "src/a.py").write_text("a = 1\n", encoding="utf-8")
        git(main, "add", "-A")
        git(main, "commit", "-qm", "base")
        self.feature = tmp_path / "feature"
        git(main, "worktree", "add", "-q", "-b", "feature", str(self.feature))
        self.revision = git(self.feature, "rev-parse", "HEAD")
        draft = tmp_path / "docs_draft/superpowers"
        draft.mkdir(parents=True)
        self.spec = draft / "x-design.md"
        self.spec.write_bytes(SPEC_TEXT.encode("utf-8"))
        self.plan = draft / "x-plan.md"
        self.plan.write_bytes(PLAN_TEXT.encode("utf-8"))

    def scenario(self, name: str, payload: dict[str, object], *, touch: Path | None = None) -> Path:
        path = self.tmp / f"{name}.json"
        record: dict[str, object] = {"payload": payload}
        if touch is not None:
            record["touch"] = str(touch)
        path.write_text(json.dumps(record), encoding="utf-8")
        return path

    def config(self, scenario: Path | None = None, *, role: str = "plan-review") -> Config:
        agents = (
            {"a": Agent(runtime="pi", command=[sys.executable, "-c", PROGRAM, str(scenario)], model="a", env=["PATH"])}
            if scenario is not None
            else {}
        )
        return Config(
            agents=agents,
            roles={role: Role(writes=False, deadline_seconds=60.0, result_shape="json")},
            workflows={"issue": Workflow(assignments={role: Assignment(agents=["a" if agents else "self"])})},
        )

    def request(self, mod: Any) -> Any:
        return mod.PlanReviewRequest(
            plan_path=str(self.plan),
            spec_path=str(self.spec),
            repository=str(self.feature),
            revision=self.revision,
            issue={
                "repo": "owner/repo",
                "number": 1,
                "url": "https://github.com/owner/repo/issues/1",
                "title": "Plan レビュー",
                "body": "本文\n",
            },
            context="コメントは無い。\n",
        ).to_review_request()

    def run_external(self, mod: Any, scenario: Path) -> dict[str, Any]:
        result: dict[str, Any] = mod.review(
            self.config(scenario),
            self.request(mod),
            self.tmp / f"{scenario.stem}-runner",
            adapter_loader=FakeAdapter(),
        )
        return result

    def decisions(self, kind: str) -> Path:
        path = self.tmp / "decisions.json"
        item = {
            "id": "S1",
            "decision": kind,
            "changes_spec_meaning": False,
            "reason": "受け入れ条件と照合した",
            "reflected_in": "検証" if kind == "adopt" else None,
        }
        path.write_text(json.dumps({"decisions": [item]}, ensure_ascii=False), encoding="utf-8")
        return path

    def reflect(self) -> None:
        with self.plan.open("ab") as file:
            file.write("検証を追加した。\n".encode("utf-8"))


@pytest.fixture
def fx(tmp_path: Path) -> Fixture:
    return Fixture(tmp_path)


@pytest.mark.parametrize(("mode", "changed"), [("external", "spec"), ("self", "plan")])
def test_result_after_a_change_to_the_spec_or_the_plan_is_not_accepted(fx: Fixture, mode: str, changed: str) -> None:
    mod = plan_module()
    if mode == "external":
        summary = fx.run_external(mod, fx.scenario("first", completed("minor"), touch=getattr(fx, changed)))
        review_dir = Path(summary["review_dir"])
    else:
        started = mod.review(fx.config(), fx.request(mod), None)
        review_dir = Path(started["review_dir"])
        payload = completed("minor") | {key: started[key] for key in ("review_id", "spec_sha256")}
        submitted = fx.tmp / "result.json"
        submitted.write_text(json.dumps(payload), encoding="utf-8")
        path: Path = getattr(fx, changed)
        with path.open("ab") as file:
            file.write("依頼後の変更\n".encode("utf-8"))
        summary = mod.submit(review_dir, submitted)

    assert summary["state"] == "failed"
    assert mod.review_spec.SPEC_CHANGED in summary["reasons"]
    with pytest.raises(mod.ReviewInputError):
        mod.decide(review_dir, fx.decisions("reject"))
    assert not (review_dir / "decisions.json").exists()


def test_unchanged_result_is_accepted_and_the_reflected_adoption_is_decided(fx: Fixture) -> None:
    mod = plan_module()
    scenario = fx.scenario("first", completed("minor"))
    summary = fx.run_external(mod, scenario)
    assert summary["state"] == "completed", summary
    prompt = json.loads(scenario.with_suffix(".request.json").read_text(encoding="utf-8"))["prompt"]
    assert SPEC_TEXT in prompt and PLAN_TEXT in prompt
    assert prompt.index(SPEC_TEXT) < prompt.index(PLAN_TEXT)

    fx.reflect()
    outcome = mod.decide(Path(summary["review_dir"]), fx.decisions("adopt"))
    assert outcome["next"] == "implement"
    assert outcome["reflected_plan_sha256"] != outcome["reviewed_plan_sha256"]
    assert outcome["reflected_spec_sha256"] == outcome["reviewed_spec_sha256"]
    assert outcome["unreviewed_reflection"] is True


def test_second_round_goes_to_implement_and_no_third_round_starts(fx: Fixture) -> None:
    mod = plan_module()
    first = fx.run_external(mod, fx.scenario("first", completed("important")))
    assert first["state"] == "completed", first
    fx.reflect()
    assert mod.decide(Path(first["review_dir"]), fx.decisions("adopt"))["next"] == "rereview"

    second = fx.run_external(mod, fx.scenario("second", completed("important")))
    assert second["state"] == "completed", second
    fx.reflect()
    outcome = mod.decide(Path(second["review_dir"]), fx.decisions("adopt"))
    assert outcome["next"] == "implement"
    assert outcome["unreviewed_reflection"] is True
    with pytest.raises(mod.ReviewInputError):
        fx.run_external(mod, fx.scenario("third", completed("important")))
    assert sorted(path.name for path in mod.ledger_dir(fx.plan).iterdir()) == ["review-1", "review-2"]


def test_broken_decisions_are_kept_and_decided_again(fx: Fixture) -> None:
    mod = plan_module()
    summary = fx.run_external(mod, fx.scenario("first", completed("minor")))
    assert summary["state"] == "completed", summary
    review_dir = Path(summary["review_dir"])
    decisions = fx.decisions("reject")
    assert mod.decide(review_dir, decisions)["next"] == "implement"
    record = review_dir / "decisions.json"
    record.write_text("{", encoding="utf-8")

    assert mod.decide(review_dir, decisions)["next"] == "implement"
    assert json.loads(record.read_text(encoding="utf-8"))["next"] == "implement"
    (kept,) = review_dir.glob("decisions.broken-*.json")
    assert kept.read_text(encoding="utf-8") == "{"


def test_kind_and_pairing_mismatch_is_rejected_before_any_record(fx: Fixture) -> None:
    mod = plan_module()
    request = fx.request(mod)
    with pytest.raises(mod.ReviewInputError):
        mod.review_spec.review(fx.config(role="spec-review"), request, None)
    assert not mod.review_spec.ledger_dir(fx.plan).exists()
    assert not mod.review_spec.ledger_dir(fx.spec).exists()

    with pytest.raises(mod.ReviewInputError):
        mod.review(fx.config(), request.model_copy(update={"paired_spec_path": None}), None)
    assert not mod.ledger_dir(fx.plan).exists()


def skip_record(fx: Fixture) -> Path:
    path = fx.tmp / "skip.json"
    path.write_text(
        json.dumps(
            {
                "cause": "reviewer_failed",
                "reason": "担当の結果を受理できなかった",
                "recovery": [{"means": "同じ担当に再依頼した", "result": "結果が返らなかった"}],
                "not_checked": ["Plan と Spec の整合性"],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    return path


@pytest.mark.parametrize("state", ["no_result", "undecided", "stopped"])
def test_unresolved_review_neither_proceeds_nor_skips(fx: Fixture, state: str) -> None:
    mod = plan_module()
    summary = fx.run_external(mod, fx.scenario("first", completed("minor")))
    assert summary["state"] == "completed", summary
    review_dir = Path(summary["review_dir"])
    if state == "no_result":
        (review_dir / "review.json").unlink()
    elif state == "stopped":
        assert mod.decide(review_dir, fx.decisions("needs_judgment"))["next"] == "stop"

    assert mod.status(fx.plan, fx.spec)["proceed"] is False
    with pytest.raises(mod.review_spec.AdmissionRejected):
        mod.skip(fx.plan, fx.spec, fx.feature, skip_record(fx))
    assert not list(review_dir.parent.glob("skip-*.json"))


def test_rereview_pending_does_not_proceed(fx: Fixture) -> None:
    mod = plan_module()
    summary = fx.run_external(mod, fx.scenario("first", completed("important")))
    assert summary["state"] == "completed", summary
    fx.reflect()
    assert mod.decide(Path(summary["review_dir"]), fx.decisions("adopt"))["next"] == "rereview"
    assert mod.status(fx.plan, fx.spec)["proceed"] is False


def test_repeated_timeouts_are_skipped_and_the_run_proceeds_unreviewed(fx: Fixture) -> None:
    mod = plan_module()
    config = Config(
        agents={"a": Agent(runtime="pi", command=[sys.executable, "-c", "import time; time.sleep(120)"], model="a")},
        roles={"plan-review": Role(writes=False, deadline_seconds=1, result_shape="json")},
        workflows={"issue": Workflow(assignments={"plan-review": Assignment(agents=["a"])})},
    )
    for name in ("first", "second"):
        summary = mod.review(config, fx.request(mod), fx.tmp / f"{name}-runner", adapter_loader=FakeAdapter())
        assert summary["state"] == "failed", summary
        record = json.loads((Path(summary["review_dir"]) / "review.json").read_text(encoding="utf-8"))
        (attempt,) = record["attempts"]
        assert attempt["state"] == "timed_out" and attempt["stop_confirmed"] is True, attempt

    mod.skip(fx.plan, fx.spec, fx.feature, skip_record(fx))
    outcome = mod.status(fx.plan, fx.spec)
    assert outcome["proceed"] is True
    assert outcome["basis"] == "skipped"
    assert outcome["reviewed"] is False
    assert outcome["pair_matches"] is True


def test_result_submitted_after_the_skip_is_not_read_as_skipped(fx: Fixture) -> None:
    mod = plan_module()
    started = mod.review(fx.config(), fx.request(mod), None)
    review_dir = Path(started["review_dir"])
    mod.skip(fx.plan, fx.spec, fx.feature, skip_record(fx))
    result = fx.tmp / "result.json"
    result.write_text(
        json.dumps(completed("minor") | {key: started[key] for key in ("review_id", "spec_sha256")}),
        encoding="utf-8",
    )
    assert mod.submit(review_dir, result)["state"] == "completed"

    outcome = mod.status(fx.plan, fx.spec)
    assert outcome["proceed"] is False
    assert outcome["basis"] is None


def test_decision_for_another_spec_is_not_read_as_this_pair(fx: Fixture) -> None:
    mod = plan_module()
    summary = fx.run_external(mod, fx.scenario("first", completed("minor")))
    assert summary["state"] == "completed", summary
    assert mod.decide(Path(summary["review_dir"]), fx.decisions("reject"))["next"] == "implement"
    other_spec = fx.spec.with_name("other-design.md")
    other_spec.write_bytes(fx.spec.read_bytes())

    outcome = mod.status(fx.plan, other_spec)
    assert outcome["proceed"] is True
    assert outcome["pair_matches"] is False


def test_broken_decisions_block_the_skip(fx: Fixture) -> None:
    mod = plan_module()
    summary = fx.run_external(mod, fx.scenario("first", completed("minor")))
    assert summary["state"] == "completed", summary
    review_dir = Path(summary["review_dir"])
    assert mod.decide(review_dir, fx.decisions("reject"))["next"] == "implement"
    (review_dir / "decisions.json").write_text("{", encoding="utf-8")

    with pytest.raises(mod.review_spec.AdmissionRejected) as raised:
        mod.skip(fx.plan, fx.spec, fx.feature, skip_record(fx))
    assert raised.value.check == "invalid_record"


def test_redecision_with_the_stopped_pair_is_rejected(fx: Fixture) -> None:
    mod = plan_module()
    summary = fx.run_external(mod, fx.scenario("first", completed("minor")))
    assert summary["state"] == "completed", summary
    review_dir = Path(summary["review_dir"])
    fx.reflect()  # 元のレビューとは異なるが、停止時の組を決め直す前には変えない。
    assert mod.decide(review_dir, fx.decisions("needs_judgment"))["next"] == "stop"

    with pytest.raises(mod.ReviewInputError):
        mod.decide(review_dir, fx.decisions("adopt"))
    assert not (review_dir / "redecision.json").exists()
    assert mod.status(fx.plan, fx.spec)["proceed"] is False


def test_a_superseded_decision_does_not_proceed_even_after_the_pair_is_restored(fx: Fixture) -> None:
    mod = plan_module()
    first = fx.run_external(mod, fx.scenario("first", completed("minor")))
    assert first["state"] == "completed", first
    assert mod.decide(Path(first["review_dir"]), fx.decisions("reject"))["next"] == "implement"
    original = fx.spec.read_bytes()
    fx.spec.write_bytes(original + "採否の後の変更\n".encode("utf-8"))
    assert mod.status(fx.plan, fx.spec)["proceed"] is False

    second = fx.run_external(mod, fx.scenario("second", completed("minor")))
    assert second["state"] == "completed", second
    fx.spec.write_bytes(original)
    assert mod.status(fx.plan, fx.spec)["proceed"] is False


def test_unexplained_changes_survive_the_redecision(fx: Fixture) -> None:
    mod = plan_module()
    summary = fx.run_external(mod, fx.scenario("first", completed("minor")))
    assert summary["state"] == "completed", summary
    review_dir = Path(summary["review_dir"])
    stopped = json.loads(fx.decisions("needs_judgment").read_text(encoding="utf-8"))
    stopped["unexplained_changes"] = "受理の後に説明できない変更がある"
    path = fx.tmp / "stopped.json"
    path.write_text(json.dumps(stopped, ensure_ascii=False), encoding="utf-8")
    assert mod.decide(review_dir, path)["next"] == "stop"

    assert mod.decide(review_dir, fx.decisions("reject"))["next"] == "implement"
    assert mod.status(fx.plan, fx.spec)["proceed"] is False


def test_a_readable_stop_blocks_the_skip_even_when_the_result_is_broken(fx: Fixture) -> None:
    mod = plan_module()
    summary = fx.run_external(mod, fx.scenario("first", completed("minor")))
    assert summary["state"] == "completed", summary
    review_dir = Path(summary["review_dir"])
    assert mod.decide(review_dir, fx.decisions("needs_judgment"))["next"] == "stop"
    result = review_dir / "review.json"
    record = json.loads(result.read_text(encoding="utf-8"))
    record["result"]["findings"] = "壊れた結果"
    result.write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")

    with pytest.raises(mod.review_spec.AdmissionRejected) as raised:
        mod.skip(fx.plan, fx.spec, fx.feature, skip_record(fx))
    assert raised.value.check == "redecide"


def test_a_skip_recorded_before_the_decision_does_not_cover_it(fx: Fixture) -> None:
    mod = plan_module()
    started = mod.review(fx.config(), fx.request(mod), None)
    review_dir = Path(started["review_dir"])
    mod.skip(fx.plan, fx.spec, fx.feature, skip_record(fx))
    result = fx.tmp / "result.json"
    result.write_text(
        json.dumps(completed("minor") | {key: started[key] for key in ("review_id", "spec_sha256")}),
        encoding="utf-8",
    )
    assert mod.submit(review_dir, result)["state"] == "completed"

    path = fx.decisions("reject")
    decisions = json.loads(path.read_text(encoding="utf-8"))
    decisions["unexplained_changes"] = "受理の後に説明できない変更がある"
    path.write_text(json.dumps(decisions, ensure_ascii=False), encoding="utf-8")
    assert mod.decide(review_dir, path)["next"] == "implement"

    assert mod.status(fx.plan, fx.spec)["proceed"] is False
