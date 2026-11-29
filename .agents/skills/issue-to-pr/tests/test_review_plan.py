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


def plan_module(name: str = "plan") -> Any:
    spec = importlib.util.spec_from_file_location(f"issue_review_{name}", SCRIPT.with_name(f"review_{name}.py"))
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


def completed(severity: str) -> dict[str, Any]:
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


def write_json(path: Path, data: object) -> Path:
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return path


def impact(fx: Fixture, *, design: bool, spec: bool) -> Path:
    return write_json(
        fx.tmp / "impact.json",
        {
            "design": {"affected": design, "reason": "実装方針への影響を確認した"},
            "spec": {"affected": spec, "reason": "先行 Spec の受け入れ条件と比較した"},
        },
    )


def test_semantic_adoption_needs_the_original_spec_stage_before_plan_decide(fx: Fixture) -> None:
    mod = plan_module()
    summary = fx.run_external(mod, fx.scenario("first", completed("minor")))
    review_dir = Path(summary["review_dir"])
    decisions = fx.decisions("adopt")
    data = json.loads(decisions.read_bytes())
    data["decisions"][0]["changes_spec_meaning"] = True
    decisions.write_text(json.dumps(data), encoding="utf-8")
    fx.spec.write_bytes(fx.spec.read_bytes() + b"\nNew requirement\n")

    with pytest.raises(mod.ReviewInputError):
        mod.decide(review_dir, decisions)
    assert not (review_dir / "decisions.json").exists()

    effects = impact(fx, design=True, spec=True)
    manifest = mod.prepare_reconfirm(review_dir, decisions, effects)
    assert mod.prepare_reconfirm(review_dir, decisions, effects) == manifest
    with pytest.raises(mod.ReviewInputError):
        mod.review_spec.reconfirm(fx.config(role="spec-review"), review_dir, None)
    with pytest.raises(mod.ReviewInputError):
        mod.decide(review_dir, decisions)
    # builder が見た版と反映後の版を区別する。Plan の結果節は最後に追記する。
    fx.spec.write_bytes(fx.spec.read_bytes() + b"Builder clarification\n")
    stage = write_json(
        fx.tmp / "builder.json",
        {
            "outcome": "builder",
            "input_spec_sha256": manifest["spec_sha256"],
            "reason": "builder の質問に回答した",
        },
    )
    mod.record_reconfirm(review_dir, "spec", stage)
    fx.reflect()
    final_spec = fx.spec.read_bytes()
    fx.spec.write_bytes(final_spec + b"Unknown change\n")
    with pytest.raises(mod.ReviewInputError):
        mod.decide(review_dir, decisions)
    fx.spec.write_bytes(final_spec)
    assert mod.decide(review_dir, decisions)["next"] == "rereview"


def test_design_and_spec_reconfirmation_keep_their_own_recovery_and_stop(
    fx: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    mod = plan_module()
    design = plan_module("design")
    spec = mod.review_spec
    origin = fx.request(mod).model_dump()
    origin.update(spec_path=str(fx.spec), paired_spec_path=None)
    original_request = spec.ReviewRequest.model_validate(origin)
    design_config = fx.config(role="design-review")
    sound: dict[str, Any] = {
        "status": "completed",
        "verdict": "sound",
        "assessment": "確認した",
        "concerns": [],
        "questions_for_user": [],
        "incomplete": [],
    }

    def design_submit(started: dict[str, Any], payload: dict[str, Any]) -> Path:
        path = Path(started["review_dir"])
        result = payload | {key: started[key] for key in ("review_id", "spec_sha256")}
        assert design.submit(path, write_json(fx.tmp / "design-result.json", result))["state"] == "completed"
        return path

    started = design.review(design_config, design.ReviewRequest.model_validate(origin), None)
    design_dir = design_submit(started, sound)
    design.decide(design_dir, write_json(fx.tmp / "design-original.json", {"decisions": []}))
    scenario = fx.scenario("spec", completed("important"))
    spec_config = fx.config(scenario, role="spec-review")
    spec_config.agents["first"] = Agent(
        runtime="pi", command=[sys.executable, "-c", "raise SystemExit(1)"], model="first"
    )
    spec_config.workflows["issue"].assignments["spec-review"] = Assignment(agents=["first"], fallback=["a"])
    original = spec.review(spec_config, original_request, fx.tmp / "spec-runner", adapter_loader=FakeAdapter())
    assert original["actual_agent"] == "a", original
    spec_decisions = write_json(
        fx.tmp / "spec-original.json",
        {
            "decisions": [{"id": "S1", "decision": "reject", "reason": "委任内", "reflected_in": None}],
        },
    )
    spec.decide(Path(original["review_dir"]), spec_decisions)
    original_dirs = list(spec.ledger_dir(fx.spec).iterdir()), list(design.ledger_dir(fx.spec).iterdir())

    plan_result = completed("minor")
    plan_result["findings"] = [plan_result["findings"][0], plan_result["findings"][0] | {"id": "S2"}]
    plan_dir = Path(fx.run_external(mod, fx.scenario("plan", plan_result))["review_dir"])
    decision = json.loads(fx.decisions("adopt").read_bytes())["decisions"][0]
    plan_decisions = write_json(
        fx.tmp / "plan-decisions.json",
        {
            "decisions": [decision, decision | {"id": "S2", "changes_spec_meaning": True}],
        },
    )
    fx.spec.write_bytes(fx.spec.read_bytes() + b"Change from the Plan.\n")
    effects = impact(fx, design=True, spec=False)
    manifest = mod.prepare_reconfirm(plan_dir, plan_decisions, effects)
    assert manifest["stages"]["spec"]["source"]["actual_agent"] == "a"
    with pytest.raises(mod.ReviewInputError):
        spec.reconfirm(spec_config, plan_dir, fx.tmp / "too-early")
    started = design.reconfirm(design_config, plan_dir, None)
    design_dir = design_submit(started, sound | {"verdict": "concerns", "questions_for_user": ["条件は何か"]})
    stopped = write_json(
        fx.tmp / "answer.json",
        {
            "decisions": [],
            "answers": [
                {
                    "question": 1,
                    "decision": "needs_judgment",
                    "answer": None,
                    "reason": "利用者に確認",
                    "reflected_in": None,
                }
            ],
        },
    )
    assert design.decide(design_dir, stopped)["next"] == "stop"
    pending = mod.status(fx.plan, fx.spec)
    assert not pending["proceed"] and pending["reconfirmation"]["design"]["review_dir"] == str(design_dir)
    skip = write_json(
        fx.tmp / "budget.json",
        {
            "outcome": "budget",
            "input_spec_sha256": started["spec_sha256"],
            "reason": "枠を使い切った",
        },
    )
    with pytest.raises(mod.ReviewInputError):
        mod.record_reconfirm(plan_dir, "design", skip)
    with pytest.raises(mod.ReviewInputError):
        spec.reconfirm(spec_config, plan_dir, fx.tmp / "still-stopped")
    with pytest.raises(mod.ReviewInputError):
        mod.skip(fx.plan, fx.spec, fx.feature, skip_record(fx))
    fx.spec.write_bytes(fx.spec.read_bytes() + b"Answer to the design question.\n")
    answered = write_json(
        fx.tmp / "resolved.json",
        {
            "decisions": [],
            "answers": [
                {
                    "question": 1,
                    "decision": "answered",
                    "answer": "yes",
                    "reason": "利用者の回答",
                    "reflected_in": "判定条件",
                }
            ],
        },
    )
    design.decide(design_dir, answered)
    assert mod.prepare_reconfirm(plan_dir, plan_decisions, effects) == manifest
    with pytest.raises(mod.ReviewInputError):
        spec.reconfirm(fx.config(role="spec-review"), plan_dir, None)
    # 設計で新しい版になったので、準備時に影響なしとした Spec もそのまま流用できない。
    with pytest.raises(mod.ReviewInputError):
        mod.decide(plan_dir, plan_decisions)
    fx.scenario("spec", completed("important"), touch=fx.spec)
    changed = spec.reconfirm(spec_config, plan_dir, fx.tmp / "reconfirm-runner", adapter_loader=FakeAdapter())
    assert changed["state"] == "failed", changed
    changed_spec = fx.spec.read_bytes()
    fx.spec.write_bytes(changed_spec + b"Change after the failed review")
    with pytest.raises(mod.ReviewInputError):
        spec.rerequest(
            spec_config,
            Path(changed["review_dir"]),
            original_request,
            fx.tmp / "unrelated-change",
            adapter_loader=FakeAdapter(),
        )
    fx.spec.write_bytes(changed_spec)
    fx.scenario("spec", completed("invalid"))
    failed = spec.rerequest(
        spec_config,
        Path(changed["review_dir"]),
        original_request,
        fx.tmp / "rerequest-runner",
        adapter_loader=FakeAdapter(),
    )
    assert failed["state"] == "failed", failed
    assert Path(failed["review_dir"]).parent == Path(changed["review_dir"]).parent
    # 停止未確認の失敗を見送りや再試行で飛ばせない。
    review_path = Path(failed["review_dir"]) / "review.json"
    saved_result = review_path.read_bytes()
    write_json(review_path, json.loads(saved_result) | {"stop_unconfirmed": ["a"]})
    write_json(skip, json.loads(skip.read_bytes()) | {"input_spec_sha256": failed["spec_sha256"]})
    with pytest.raises(mod.ReviewInputError):
        mod.record_reconfirm(plan_dir, "spec", skip)
    with pytest.raises(mod.ReviewInputError):
        spec.retry(spec_config, review_path.parent, fx.tmp / "unconfirmed", adapter_loader=FakeAdapter())
    review_path.write_bytes(saved_result)
    fx.scenario("spec", completed("important"))
    interrupted = spec.retry(spec_config, review_path.parent, fx.tmp / "retry-runner", adapter_loader=FakeAdapter())
    interrupted_dir = Path(interrupted["review_dir"])
    # 結果を書き込む前に再起動した状態にし、実際の close と案内された retry で復旧する。
    (interrupted_dir / "review.json").rename(interrupted_dir / "interrupted-result.json")
    with monkeypatch.context() as patch:
        patch.setattr(spec.liveness, "_boot_id", lambda: "rebooted")
        assert spec.close(interrupted_dir)["state"] == "closed"
    spec.cleanup(interrupted_dir)
    progress = mod.status(fx.plan, fx.spec)["reconfirmation"]["spec"]
    latest = Path(progress["attempts"][-1])
    assert latest == interrupted_dir
    operations = spec.explain(latest)["failure"]["next_operations"]
    assert any(item["operation"] == "retry" for item in operations), operations
    retry_source = latest.parent / json.loads((latest / "request.json").read_bytes())["retry_of"]
    accepted = spec.retry(spec_config, retry_source, fx.tmp / "resumed-retry-runner", adapter_loader=FakeAdapter())
    assert accepted["state"] == "completed", accepted
    assert accepted["actual_agent"] == "a"
    spec_dir = Path(accepted["review_dir"])
    assert spec_dir.parent.parent == plan_dir
    assert (spec_dir / "spec.md").read_bytes() == fx.spec.read_bytes()
    fx.spec.write_bytes(fx.spec.read_bytes() + b"Important finding adopted.\n")
    spec_decisions = write_json(
        fx.tmp / "spec-adoption.json",
        {
            "decisions": [{"id": "S1", "decision": "adopt", "reason": "採用", "reflected_in": "検証"}],
        },
    )
    assert spec.decide(spec_dir, spec_decisions)["next"] == "plan"
    with pytest.raises(mod.ReviewInputError):
        spec.reconfirm(spec_config, plan_dir, fx.tmp / "duplicate")
    fx.reflect()
    with pytest.raises(mod.ReviewInputError):
        mod.decide(
            plan_dir,
            write_json(
                fx.tmp / "changed.json",
                {
                    "decisions": [
                        decision | {"decision": "reject"},
                        decision | {"id": "S2", "changes_spec_meaning": True},
                    ]
                },
            ),
        )
    decided = mod.decide(plan_dir, plan_decisions)
    assert decided["next"] == "rereview"
    (transition,) = decided["reconfirmation"]["spec"]["rerequest_changes"]
    assert transition["from_spec_sha256"] == decided["reconfirmation"]["design"]["output_spec_sha256"]
    assert transition["to_spec_sha256"] == accepted["spec_sha256"]
    assert original_dirs == (list(spec.ledger_dir(fx.spec).iterdir()), list(design.ledger_dir(fx.spec).iterdir()))


def test_editorial_change_reuses_the_preceding_stage_without_a_second_plan_round(fx: Fixture) -> None:
    mod = plan_module()
    summary = fx.run_external(mod, fx.scenario("first", completed("minor")))
    plan_dir = Path(summary["review_dir"])
    decisions = fx.decisions("adopt")
    fx.spec.write_bytes(fx.spec.read_bytes().replace("設計".encode(), "設計書".encode()))
    mod.prepare_reconfirm(plan_dir, decisions, impact(fx, design=False, spec=False))
    result = mod.decide(plan_dir, decisions)
    assert result["next"] == "implement"
    assert result["reconfirmation"]["spec"]["outcome"] == "reused"
    assert mod.status(fx.plan, fx.spec)["proceed"]


def test_budget_skip_can_only_finish_the_prepared_round(fx: Fixture) -> None:
    mod = plan_module()
    first = fx.run_external(mod, fx.scenario("first", completed("important")))
    decisions = fx.decisions("adopt")
    fx.spec.write_bytes(fx.spec.read_bytes() + b"Typo correction\n")
    effects = impact(fx, design=False, spec=True)
    first_dir = Path(first["review_dir"])
    prepared = mod.prepare_reconfirm(first_dir, decisions, effects)
    saved = write_json(
        fx.tmp / "budget.json",
        {
            "outcome": "budget",
            "reason": "builder の枠を取れなかった",
            "input_spec_sha256": prepared["spec_sha256"],
        },
    )
    mod.record_reconfirm(first_dir, "spec", saved)
    assert mod.decide(first_dir, decisions)["next"] == "rereview"

    second = fx.run_external(mod, fx.scenario("second", completed("minor")))
    second_dir = Path(second["review_dir"])
    fx.spec.write_bytes(fx.spec.read_bytes() + b"Second correction\n")
    mod.prepare_reconfirm(second_dir, decisions, effects)
    # 別の回の記録が混入しても実装に進まない。
    record_path = "reconfirm-spec.json"
    (second_dir / record_path).write_bytes((first_dir / record_path).read_bytes())
    with pytest.raises(mod.ReviewInputError):
        mod.decide(second_dir, decisions)
    assert not mod.status(fx.plan, fx.spec)["proceed"]


def test_failed_original_review_needs_a_reason_for_skipping_even_without_impact(fx: Fixture) -> None:
    mod = plan_module()
    spec = mod.review_spec
    original = fx.request(mod).model_copy(update={"spec_path": str(fx.spec), "paired_spec_path": None})
    invalid = fx.scenario("invalid", completed("invalid"))
    failed = spec.review(
        fx.config(invalid, role="spec-review"), original, fx.tmp / "invalid-runner", adapter_loader=FakeAdapter()
    )
    assert failed["state"] == "failed"
    reviewed = fx.run_external(mod, fx.scenario("plan", completed("minor")))
    plan_dir = Path(reviewed["review_dir"])
    fx.spec.write_bytes(fx.spec.read_bytes().replace("設計".encode(), "設計書".encode()))
    decisions = fx.decisions("adopt")
    manifest = mod.prepare_reconfirm(plan_dir, decisions, impact(fx, design=False, spec=False))
    with pytest.raises(mod.ReviewInputError):
        mod.decide(plan_dir, decisions)
    assert not mod.status(fx.plan, fx.spec)["proceed"]
    stage = {"outcome": "reused", "input_spec_sha256": manifest["spec_sha256"], "reason": "表記の変更"}
    with pytest.raises(mod.ReviewInputError):
        mod.record_reconfirm(plan_dir, "spec", write_json(fx.tmp / "reuse.json", stage))
    reason = stage | {"outcome": "unavailable", "reason": "元の担当の結果を受理できなかった"}
    mod.record_reconfirm(plan_dir, "spec", write_json(fx.tmp / "unavailable.json", reason))
    result = mod.decide(plan_dir, decisions)
    assert result["reconfirmation"]["spec"]["outcome"] == "unavailable"
    assert mod.status(fx.plan, fx.spec)["proceed"]


def prepare_external_spec(fx: Fixture, mod: Any) -> tuple[Config, Path, Path, Path]:
    spec = mod.review_spec
    original = fx.request(mod).model_copy(update={"spec_path": str(fx.spec), "paired_spec_path": None})
    no_findings = completed("minor")
    no_findings["findings"] = []
    scenario = fx.scenario("spec", no_findings)
    config = fx.config(scenario, role="spec-review")
    reviewed = spec.review(config, original, fx.tmp / "spec-runner", adapter_loader=FakeAdapter())
    decisions = write_json(fx.tmp / "spec-decisions.json", {"decisions": []})
    spec.decide(Path(reviewed["review_dir"]), decisions)
    plan_dir = Path(fx.run_external(mod, fx.scenario("plan", completed("minor")))["review_dir"])
    fx.spec.write_bytes(fx.spec.read_bytes() + b"Plan correction\n")
    plan_decisions = fx.decisions("adopt")
    mod.prepare_reconfirm(plan_dir, plan_decisions, impact(fx, design=False, spec=True))

    return config, plan_dir, plan_decisions, decisions


def test_reconfirmation_cannot_accept_a_result_for_a_changed_plan(fx: Fixture) -> None:
    mod = plan_module()
    config, plan_dir, plan_decisions, _ = prepare_external_spec(fx, mod)
    fx.scenario("spec", completed("minor"), touch=fx.plan)
    result = mod.review_spec.reconfirm(config, plan_dir, fx.tmp / "reconfirm-runner", adapter_loader=FakeAdapter())
    assert result["state"] == "failed"
    prompt = json.loads((fx.tmp / "spec.request.json").read_bytes())["prompt"]
    assert fx.spec.read_bytes().decode() in prompt and fx.request(mod).issue.body in prompt
    with pytest.raises(mod.ReviewInputError):
        mod.decide(plan_dir, plan_decisions)


def test_resume_can_close_a_broken_repair_in_spec_reconfirmation(fx: Fixture) -> None:
    mod = plan_module()
    spec = mod.review_spec
    config, plan_dir, plan_decisions, decisions = prepare_external_spec(fx, mod)
    summary = spec.reconfirm(config, plan_dir, fx.tmp / "reconfirm-runner", adapter_loader=FakeAdapter())
    attempt = Path(summary["review_dir"])
    result = attempt / "review.json"
    # 保存した応答を手動で補正する旧形式の記録で、repair.json の書き込みが中断された。
    record = json.loads(result.read_bytes())
    record.update(state="failed", reasons=["unreadable_response"], recovery="repairable", result=None)
    record.pop("correction", None)
    write_json(result, record)
    (attempt / "repair.json").write_bytes(b"{")

    progress = mod.status(fx.plan, fx.spec)["reconfirmation"]["spec"]
    assert progress["review_dir"] == str(attempt)
    assert any(item["operation"] == "close" for item in progress["next_operations"])
    closed = spec.close(attempt)
    assert any((attempt / name).read_bytes() == b"{" for name in closed["kept"])
    accepted = spec.retry(config, attempt, fx.tmp / "recovered", adapter_loader=FakeAdapter())
    assert spec.decide(Path(accepted["review_dir"]), decisions)["next"] == "plan"
    assert mod.decide(plan_dir, plan_decisions)["next"] == "implement"
