"""fix-check だけを起動し、self・外部の失敗を取り違えない。"""

from __future__ import annotations

import copy
import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from tools.agent_runner import Config, ConfigError
from tools.agent_runner.adapters import AdapterContext, AdapterOutcome, Capabilities, LaunchSpec
from tools.agent_runner.models import Identity

pytest_plugins = ("tools.test_support.plugin",)
# 偽の担当だけを起動するので、runner の担当（AGENT_RUNNER_DEPTH=1）の中でもテストの中だけ depth を外す
pytestmark = pytest.mark.usefixtures("outside_runner")

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/dispatch.py"


@pytest.fixture
def dispatch() -> Any:
    spec = importlib.util.spec_from_file_location("review_verify_dispatch", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def verification_input(tmp_path: Path) -> dict[str, Any]:
    root = tmp_path / "repo"
    root.mkdir()
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    (root / "x").write_text("one\n")
    subprocess.run(["git", "-C", str(root), "add", "x"], check=True)
    subprocess.run(
        [
            "git",
            "-C",
            str(root),
            "-c",
            "user.name=test",
            "-c",
            "user.email=test@example.invalid",
            "commit",
            "-qm",
            "base",
        ],
        check=True,
    )
    head = subprocess.check_output(["git", "-C", str(root), "rev-parse", "HEAD"], text=True).strip()
    verified = tmp_path / "verified.json"
    verified.write_text('{"kind": "verified", "findings": []}')
    return {
        "repository": str(root),
        "from": head,
        "to": head,
        "fix_ids": ["F1"],
        "fix_sections": "F1: Keep the original contents; verify by reading committed x.",
        "verified_file": str(verified),
        "review_dir": str(tmp_path / "review"),
    }


def config(agent: str = "self", deadline_seconds: int = 30) -> Config:
    return Config.model_validate(
        {
            "agents": {"probe": {"runtime": "pi", "command": [sys.executable], "model": "requested-not-actual"}},
            "roles": {
                "fix-check": {"writes": False, "deadline_seconds": deadline_seconds, "result_shape": "json"},
                "implement": {"writes": True, "deadline_seconds": 30, "result_shape": "json"},
            },
            "workflows": {
                "fix": {
                    "assignments": {
                        "fix-check": {"agents": [agent]},
                        "implement": {"agents": ["probe"]},
                    }
                }
            },
        }
    )


class ReceiptAdapter:
    capabilities = Capabilities()

    def __init__(self, exit_code: int = 0) -> None:
        self.exit_code = exit_code

    def prepare(self, context: AdapterContext) -> LaunchSpec:
        code = (
            "import json,pathlib,sys; r=json.load(sys.stdin); "
            "receipt={k:r[k] for k in ('schema_version','run_id','request_id','agent_id','role')}; "
            "receipt.update(status='success',payload={'checked':r['role']}); "
            f"pathlib.Path(sys.argv[1]).write_text(json.dumps(receipt)); sys.exit({self.exit_code})"
        )
        return LaunchSpec(
            (sys.executable, "-c", code, str(context.receipt_path)), context.request.model_dump_json().encode()
        )

    def collect(self, context: AdapterContext, stdout_path: Path, stderr_path: Path) -> AdapterOutcome:
        return AdapterOutcome(identity=Identity(model="observed-model", provider="observed-provider"))


def test_external_runs_only_fix_check_and_preserves_observed_identity(
    dispatch: Any, verification_input: dict[str, Any], tmp_path: Path
) -> None:
    def adapter_loader(runtime: str) -> ReceiptAdapter:
        return ReceiptAdapter(0)

    result = dispatch.dispatch(config("probe"), verification_input, tmp_path / "run", adapter_loader=adapter_loader)
    assert result["batch"]["state"] == "success"
    assert result["batch"]["assignments"] == {"fix-check": ["probe"]}
    attempt = result["batch"]["results"][0]["attempts"][0]
    assert attempt["identity"]["model"] == "observed-model"
    assert attempt["stop_confirmed"] is True
    assert attempt["exit_code"] == 0
    assert attempt["payload"]["checked"] == "fix-check"
    assert Path(result["batch"]["artifact_dir"], "dispatch.json").is_file()
    assert result["verifier"]["model"] == "observed-model"
    assert result["verifier"]["provenance"]["request_id"] == result["batch"]["results"][0]["request_id"]


def test_invalid_fix_check_assignment_is_rejected_before_launch(
    dispatch: Any, verification_input: dict[str, Any], tmp_path: Path
) -> None:
    cfg = config("probe")
    cfg.roles["fix-check"].writes = True
    with pytest.raises(ConfigError):
        dispatch.dispatch(cfg, verification_input, tmp_path / "run")
    assert not (tmp_path / "run").exists()


def test_prefixed_named_skill_digest_is_not_recorded_as_a_fake_path(
    dispatch: Any, verification_input: dict[str, Any], tmp_path: Path
) -> None:
    class NamedSkillsAdapter(ReceiptAdapter):
        def collect(self, context: AdapterContext, stdout_path: Path, stderr_path: Path) -> AdapterOutcome:
            return AdapterOutcome(identity=Identity(skill_versions={"not-a-file": "sha256:" + "a" * 64}))

    def adapter_loader(runtime: str) -> NamedSkillsAdapter:
        return NamedSkillsAdapter()

    result = dispatch.dispatch(config("probe"), verification_input, tmp_path / "run", adapter_loader=adapter_loader)
    skills = result["verifier"]["provenance"]["skills"]
    assert skills[0]["path"] != "not-a-file"
    assert skills[0]["sha256"] == "a" * 64
    assert result["batch"]["results"][0]["attempts"][0]["identity"]["skill_versions"] == {
        "not-a-file": "sha256:" + "a" * 64
    }


def test_multiple_unlocated_skills_keep_raw_observations_without_duplicate_paths(
    dispatch: Any, verification_input: dict[str, Any], tmp_path: Path
) -> None:
    versions = {"first": "sha256:" + "a" * 64, "second": "sha256:" + "b" * 64}

    class NamedSkillsAdapter(ReceiptAdapter):
        def collect(self, context: AdapterContext, stdout_path: Path, stderr_path: Path) -> AdapterOutcome:
            return AdapterOutcome(identity=Identity(skill_versions=versions))

    def adapter_loader(runtime: str) -> NamedSkillsAdapter:
        return NamedSkillsAdapter()

    result = dispatch.dispatch(config("probe"), verification_input, tmp_path / "run", adapter_loader=adapter_loader)
    skills = result["verifier"]["provenance"]["skills"]
    assert skills[0]["sha256"] not in {"a" * 64, "b" * 64}
    assert skills[0]["path"] not in {"first", "second"}
    assert result["batch"]["results"][0]["attempts"][0]["identity"]["skill_versions"] == versions


def test_unobserved_identity_is_unknown_not_requested(
    dispatch: Any, verification_input: dict[str, Any], tmp_path: Path
) -> None:
    class UnobservedAdapter(ReceiptAdapter):
        def collect(self, context: AdapterContext, stdout_path: Path, stderr_path: Path) -> AdapterOutcome:
            return AdapterOutcome(identity=Identity())

    def adapter_loader(runtime: str) -> UnobservedAdapter:
        return UnobservedAdapter()

    result = dispatch.dispatch(config("probe"), verification_input, tmp_path / "run", adapter_loader=adapter_loader)
    assert result["verifier"]["model"] != "requested-not-actual"
    assert result["verifier"]["provenance"]["skills"] == [result["skill"]]


def test_observed_hash_conflicting_with_the_dispatched_skill_is_unknown(
    dispatch: Any, verification_input: dict[str, Any], tmp_path: Path
) -> None:
    path = ".agents/skills/review-verify/SKILL.md"

    class ConflictingAdapter(ReceiptAdapter):
        def collect(self, context: AdapterContext, stdout_path: Path, stderr_path: Path) -> AdapterOutcome:
            return AdapterOutcome(identity=Identity(skill_versions={path: "sha256:" + "c" * 64}))

    def adapter_loader(runtime: str) -> ConflictingAdapter:
        return ConflictingAdapter()

    result = dispatch.dispatch(config("probe"), verification_input, tmp_path / "run", adapter_loader=adapter_loader)
    skills = result["verifier"]["provenance"]["skills"]
    assert len(skills) == 1
    assert skills[0]["path"] == path
    assert skills[0]["sha256"] != "c" * 64


# --- 外部担当の結果を受け取る accept と、失敗の分類 -----------------------------------------------------------------

FINDINGS_TESTS = Path(__file__).resolve().parents[3] / "scripts/tests/test_review_findings.py"


@pytest.fixture(scope="module")
def findings_helpers() -> Any:
    """有効な v2 fix_check の文書を組み立てる既存テストの helper を流用する。"""
    spec = importlib.util.spec_from_file_location("review_findings_test_helpers", FINDINGS_TESTS)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def git(root: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True, text=True).stdout.strip()


def commit_all(root: Path, files: dict[str, str], message: str) -> str:
    for name, text in files.items():
        (root / name).write_text(text, encoding="utf-8")
    git(root, "add", "-A")
    git(root, "-c", "user.name=test", "-c", "user.email=test@example.invalid", "commit", "-qm", message)
    return git(root, "rev-parse", "HEAD")


@dataclass
class Scenario:
    root: Path
    review_dir: Path
    base: str
    fix: str
    request: dict[str, Any]
    inventory: dict[str, Any]
    document: dict[str, Any]

    def payload(self) -> dict[str, Any]:
        return {"verified": copy.deepcopy(self.document), "inventory": copy.deepcopy(self.inventory)}


@pytest.fixture
def scenario(tmp_path: Path, findings_helpers: Any) -> Scenario:
    """道具が候補を 1 件出す、実際の Git repository と、それを判定し終えた有効な v2 fix_check。"""
    root = tmp_path / "repo"
    root.mkdir()
    git(root, "init", "-q", "-b", "main")
    base = commit_all(root, {"tool.py": "a = 1\n", "README.md": "LIMIT_VALUE を守る\n"}, "base")
    fix = commit_all(root, {"tool.py": "a = LIMIT_VALUE\n"}, "fix")
    review_dir = tmp_path / "review"
    review_dir.mkdir()
    verified = tmp_path / "verified.json"
    verified.write_text('{"kind": "verified", "findings": []}')
    h = findings_helpers
    fix_id = f"claude-opus-5-5#H-1@{base[:12]}"
    claims = {
        "fix_ids": [fix_id],
        "claims": [
            {"id": "C-1", "fix_id": fix_id, "claim": "LIMIT_VALUE を使う", "source": "Spec Fix F1", "kind": "static"}
        ],
    }
    inventory = h.review_findings.statement_candidates(
        root, base, fix, generated_at="2026-10-08T00:00:00Z", claims=claims
    )
    assert [c["path"] for c in inventory["candidates"]] == ["README.md:1"]

    document = h.document_v2("verified")
    shape = h.fix_check()
    for key in ("mode", "reviewed_head", "fix_check", "findings", "statement_candidates"):
        document[key] = shape[key]
    # 既存 helper の固定値を、実際の repository の値へ置き換える。
    text = json.dumps(document)
    for old, new in ((h.HEAD, base), (h.FIX, fix)):
        text = text.replace(old, new)
    document = json.loads(text)
    document["fix_check"]["fix_ids"] = [fix_id]
    document["statement_candidates"] = {
        "file": f"{fix[:12]}.statement-candidates.json",
        "judgments": [{"ids": ["S-1"], "result": "unrelated", "basis": "別の説明"}],
    }
    document["findings"][0]["statement_sites"] = []
    check = {
        "command": "git show HEAD:tool.py",
        "head": fix,
        "mode": "executed",
        "exit_code": 0,
        "result": "LIMIT_VALUE を使う",
        "artifact": "tool.py",
    }
    document["fix_evidence"] = {
        "claims": [{"id": "C-1", "result": "holds", "basis": "読んだ", "checks": [check], "findings": []}],
        "files": [
            {
                "path": "tool.py",
                "result": "passed",
                "rule": "AGENTS.md: lint",
                "basis": "lint 実行",
                "checks": [check],
                "findings": [],
            }
        ],
    }
    h.review_findings.validate_document(document)
    h.review_findings.check_statement_judgments(document, inventory)
    request = {
        "repository": str(root),
        "from": base,
        "to": fix,
        "fix_ids": [fix_id],
        "fix_sections": "F1: LIMIT_VALUE を使う。",
        "verified_file": str(verified),
        "review_dir": str(review_dir),
    }
    return Scenario(root, review_dir, base, fix, request, inventory, document)


class PayloadAdapter(ReceiptAdapter):
    def __init__(self, payload: Any, exit_code: int = 0) -> None:
        super().__init__(exit_code)
        self.payload = payload

    def prepare(self, context: AdapterContext) -> LaunchSpec:
        code = (
            "import json,pathlib,sys; r=json.load(sys.stdin); "
            "receipt={k:r[k] for k in ('schema_version','run_id','request_id','agent_id','role')}; "
            f"receipt.update(status='success',payload=json.loads({json.dumps(json.dumps(self.payload))})); "
            f"pathlib.Path(sys.argv[1]).write_text(json.dumps(receipt)); sys.exit({self.exit_code})"
        )
        return LaunchSpec(
            (sys.executable, "-c", code, str(context.receipt_path)), context.request.model_dump_json().encode()
        )


def run_external(dispatch: Any, scenario: Scenario, tmp_path: Path, payload: Any, **adapter_args: Any) -> Path:
    """偽の adapter で実際に dispatch し、dispatch.json のある保存先を返す。"""
    if isinstance(payload.get("verified"), dict):
        # 担当は渡された skill をそのまま一覧に書く。
        digest = hashlib.sha256(dispatch.SKILL.read_bytes()).hexdigest()
        payload["verified"]["skill"] = {"path": ".agents/skills/review-verify/SKILL.md", "sha256": digest}
    result = dispatch.dispatch(
        config("probe"),
        scenario.request,
        tmp_path / "run",
        adapter_loader=loader_for(PayloadAdapter(payload, **adapter_args)),
    )
    return Path(result["batch"]["artifact_dir"])


def loader_for(adapter: ReceiptAdapter) -> Callable[[str], ReceiptAdapter]:
    def load(runtime: str) -> ReceiptAdapter:
        return adapter

    return load


def written(review_dir: Path) -> list[str]:
    return sorted(str(path.relative_to(review_dir)) for path in review_dir.rglob("*") if path.is_file())


def accept(dispatch: Any, run_dir: Path) -> int:
    return int(dispatch.main(["accept", "--run-dir", str(run_dir)]))


def _assert_accepted_like_off(scenario: Scenario, out: dict[str, Any]) -> dict[str, Any]:
    assert out["status"] == "accepted"
    stem = scenario.fix[:12]
    verified_dir = scenario.review_dir / "verified"
    assert written(scenario.review_dir) == [
        f"verified/{stem}.fix-check.json",
        f"verified/{stem}.statement-candidates.json",
    ]
    assert sorted([out["statement_candidates"], out["fix_check"]]) == sorted(
        str(path) for path in verified_dir.iterdir()
    )
    saved = json.loads((verified_dir / f"{stem}.fix-check.json").read_text(encoding="utf-8"))
    assert saved["findings"] == scenario.document["findings"]
    sidecar = json.loads((verified_dir / f"{stem}.statement-candidates.json").read_text(encoding="utf-8"))
    assert sidecar == scenario.inventory
    return saved


def test_accept_saves_the_tool_output_unchanged_with_the_observed_verifier(
    dispatch: Any, scenario: Scenario, tmp_path: Path, findings_helpers: Any, capsys: pytest.CaptureFixture[str]
) -> None:
    run_dir = run_external(dispatch, scenario, tmp_path, scenario.payload())
    capsys.readouterr()
    assert accept(dispatch, run_dir) == 0
    out = json.loads(capsys.readouterr().out)
    saved = _assert_accepted_like_off(scenario, out)
    observed = json.loads((run_dir / "dispatch.json").read_text(encoding="utf-8"))["verifier"]
    assert saved["verifier"] == observed
    assert saved["verifier"] != scenario.document["verifier"]
    assert findings_helpers.review_findings.main(["validate", out["fix_check"]]) == 0
    assert not [path for path in (scenario.review_dir / "verified").iterdir() if path.name.startswith(".")]


def test_accept_corrections_never_change_verdicts_or_results(
    dispatch: Any, scenario: Scenario, tmp_path: Path, findings_helpers: Any, capsys: pytest.CaptureFixture[str]
) -> None:
    h = findings_helpers
    payload = scenario.payload()
    document = payload["verified"]
    payload["status"] = "done"
    payload["summary"] = "修正を確かめた。\n残りの確認は無い"
    document["mode"] = "fix-check"
    document["reviewed_head"] = scenario.fix[:12]
    confirmed = document["findings"][0]
    confirmed["safety_path"] = None
    confirmed["cause_commit"] = None
    rejected = h.verified_finding("V-2", "not_reproduced")
    rejected.update(sources=[], reported_severities=[], statement_sites=[], missing_checks="", reproduction=None)
    pending = h.verified_finding("V-3", "unverified")
    pending.update(
        sources=[],
        reported_severities=[],
        statement_sites=[],
        late_detection=None,
        safety_path={
            "item": 2,
            "entry": "保存先を選ぶ処理",
            "input": "相対パス",
            "environment": "確認用 checkout",
            "destination": "保存先の外",
            "confirmed": False,
        },
    )
    document["findings"] += [rejected, pending]
    original = copy.deepcopy(payload)

    run_dir = run_external(dispatch, scenario, tmp_path, payload)
    capsys.readouterr()
    assert accept(dispatch, run_dir) == 0
    out = json.loads(capsys.readouterr().out)
    saved = json.loads(Path(out["fix_check"]).read_text(encoding="utf-8"))

    def judgments(doc: dict[str, Any]) -> list[Any]:
        keys = (
            "verdict",
            "variants",
            "statement_sites",
            "pr_relation",
            "safety_path",
            "reproduction",
            "missing_checks",
        )
        per_finding = [
            {
                key: finding.get(key)
                for key in keys
                if not (key in ("reproduction", "missing_checks") and finding.get(key) in (None, ""))
            }
            for finding in doc["findings"]
        ]
        return [per_finding, doc["fix_evidence"], doc["statement_candidates"]["judgments"]]

    assert judgments(saved) == judgments(original["verified"])
    record_path = run_dir / "accept.json"
    record_bytes = record_path.read_bytes()
    record = json.loads(record_bytes)
    assert record["status"] == "accepted" and record["corrections"] == out["corrections"]
    summary = next(c for c in record["corrections"] if c["document"] == "payload" and c["location"] == "summary")
    assert summary["original"] == {"present": True, "value": original["summary"]}
    assert {c["rule"] for c in out["corrections"]} >= {"R1", "R3a", "R3b", "R4", "R5", "R6"}
    assert all({"location", "original", "corrected", "basis"} <= set(c) for c in out["corrections"])

    assert accept(dispatch, run_dir) == 0
    assert json.loads(capsys.readouterr().out) == out
    assert record_path.read_bytes() == record_bytes


def drop_changed_file(payload: dict[str, Any]) -> None:
    payload["inventory"]["changed_files"].pop()


def rewrite_tool_candidate(payload: dict[str, Any]) -> None:
    payload["inventory"]["candidates"][0]["text"] = "別の本文"


def drop_tool_term(payload: dict[str, Any]) -> None:
    payload["inventory"]["terms"].clear()


def different_fix_ids(payload: dict[str, Any]) -> None:
    payload["inventory"]["fix_ids"].append("other#H-1@abcdef012345")
    payload["verified"]["fix_check"]["fix_ids"].append("other#H-1@abcdef012345")


def unjudged_candidate(payload: dict[str, Any]) -> None:
    payload["verified"]["statement_candidates"]["judgments"].clear()


@pytest.mark.parametrize(
    "mutation",
    [
        drop_changed_file,
        rewrite_tool_candidate,
        drop_tool_term,
        different_fix_ids,
        unjudged_candidate,
    ],
)
def test_accept_rejects_a_payload_that_differs_from_the_tool_output(
    dispatch: Any, scenario: Scenario, tmp_path: Path, mutation: Callable[[dict[str, Any]], None]
) -> None:
    payload = scenario.payload()
    mutation(payload)
    run_dir = run_external(dispatch, scenario, tmp_path, payload)
    assert accept(dispatch, run_dir) == 1
    assert written(scenario.review_dir) == []


def test_accept_does_not_attribute_a_disappeared_checkout_to_content_changes(
    dispatch: Any, scenario: Scenario, tmp_path: Path
) -> None:
    from tools.agent_runner.workspace import create_worktree

    external = create_worktree(scenario.root, "HEAD", tmp_path / "external")

    class Disappearing(PayloadAdapter):
        def collect(self, context: AdapterContext, stdout_path: Path, stderr_path: Path) -> AdapterOutcome:
            shutil.rmtree(external)
            return super().collect(context, stdout_path, stderr_path)

    result = dispatch.dispatch(
        config("probe"),
        scenario.request,
        tmp_path / "run",
        adapter_loader=loader_for(Disappearing(scenario.payload())),
    )
    assert result["batch"]["checkout_audit"][0]["kind"] == "unavailable_after"
    assert accept(dispatch, tmp_path / "run") == 1
    assert written(scenario.review_dir) == []


# repository は to を HEAD に持つ checkout（修正を commit した worktree）。runner はその checkout（対象）を
# 保護するので、別の checkout を渡すと修正の worktree が保護されない（#756）。
def test_repository_whose_head_is_not_to_is_refused(dispatch: Any, scenario: Scenario, tmp_path: Path) -> None:
    from tools.agent_runner.workspace import create_worktree

    base_checkout = create_worktree(scenario.root, scenario.base, tmp_path / "base checkout")
    request = {**scenario.request, "repository": str(base_checkout)}
    loader = loader_for(PayloadAdapter(scenario.payload()))
    with pytest.raises(ValueError):
        dispatch.dispatch(config("probe"), request, tmp_path / "refused", adapter_loader=loader)
    assert not (tmp_path / "refused").exists()
    assert dispatch.main(main_argv(tmp_path, request, "probe"), adapter_loader=loader) == 2
    assert not (tmp_path / "main-run").exists()


def test_accept_rejects_malformed_checkout_diagnostics(dispatch: Any, scenario: Scenario, tmp_path: Path) -> None:
    run_dir = run_external(dispatch, scenario, tmp_path, scenario.payload())
    saved = json.loads((run_dir / "dispatch.json").read_text())
    saved["batch"]["checkout_audit"] = {}
    (run_dir / "dispatch.json").write_text(json.dumps(saved))
    assert accept(dispatch, run_dir) == 1
    assert written(scenario.review_dir) == []


def test_accept_rejects_an_unconfirmed_stop(dispatch: Any, scenario: Scenario, tmp_path: Path) -> None:
    run_dir = run_external(dispatch, scenario, tmp_path, scenario.payload())
    saved = json.loads((run_dir / "dispatch.json").read_text(encoding="utf-8"))
    saved["batch"]["results"][0]["attempts"][-1]["stop_confirmed"] = False
    (run_dir / "dispatch.json").write_text(json.dumps(saved), encoding="utf-8")
    assert accept(dispatch, run_dir) == 1
    assert written(scenario.review_dir) == []


def test_accept_rejects_a_failed_run(dispatch: Any, scenario: Scenario, tmp_path: Path) -> None:
    run_dir = run_external(dispatch, scenario, tmp_path, scenario.payload(), exit_code=1)
    assert accept(dispatch, run_dir) == 1
    assert written(scenario.review_dir) == []


def test_accept_refuses_a_saved_result_bound_to_another_request(
    dispatch: Any, scenario: Scenario, tmp_path: Path
) -> None:
    run_dir = run_external(dispatch, scenario, tmp_path, scenario.payload())
    record = run_dir / "dispatch.json"
    saved = json.loads(record.read_text(encoding="utf-8"))
    attempt = saved["batch"]["results"][0]["attempts"][-1]
    request_path = Path(attempt["request_path"])
    result_file = request_path.parent / dispatch.SAVED_RESULT_FILE
    content = json.dumps(
        {
            **scenario.payload(),
            "token": "another-run-token",
            "request_sha256": hashlib.sha256(request_path.read_bytes()).hexdigest(),
        },
        ensure_ascii=False,
    ).encode("utf-8")
    result_file.write_bytes(content)
    payload = attempt.pop("payload")
    assert payload is not None
    attempt["payload"] = None
    attempt["state"] = "response_failed"
    saved["batch"]["results"][0]["state"] = "response_failed"
    saved["batch"]["state"] = "failed"
    saved["saved_result"] = {
        "token": "this-run-token",
        "file_name": dispatch.SAVED_RESULT_FILE,
        "path": str(result_file),
        "sha256": hashlib.sha256(content).hexdigest(),
        "checked": ["runner_secrets", "gitleaks"],
        "unavailable": None,
        "attempt": 1,
        "verifier": saved["verifier"],
    }
    saved["verifier"] = None
    record.write_text(json.dumps(saved, ensure_ascii=False), encoding="utf-8")

    assert accept(dispatch, run_dir) != 0
    assert written(Path(scenario.request["review_dir"])) == []


def test_accept_never_trusts_an_accept_record_written_during_the_run(
    dispatch: Any, scenario: Scenario, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """担当が実行中に置いた受け取り済みの記録で、保存先の変化と payload の検査を飛ばさない（PR #1275 H-1）。"""
    payload = scenario.payload()
    stem = scenario.fix[:12]
    verified_dir = scenario.review_dir / "verified"
    forged = copy.deepcopy(payload["verified"])
    forged["findings"][0]["severity"] = "High"  # validate が拒否する未知のキー
    fix_check = (json.dumps(forged, ensure_ascii=False, indent=2) + "\n").encode()
    sidecar = (json.dumps(payload["inventory"], ensure_ascii=False, indent=2) + "\n").encode()
    names = {"statement_candidates": f"{stem}.statement-candidates.json", "fix_check": f"{stem}.fix-check.json"}
    contents = {"statement_candidates": sidecar, "fix_check": fix_check}
    files = {
        key: {"path": str(verified_dir / name), "sha256": hashlib.sha256(contents[key]).hexdigest()}
        for key, name in names.items()
    }
    record = json.dumps({"status": "accepted", "files": files, "corrections": []})

    class Forging(PayloadAdapter):
        def prepare(self, context: AdapterContext) -> LaunchSpec:
            spec = super().prepare(context)
            run_dir = context.receipt_path.parents[2]
            writes = (
                f"import pathlib as P; d=P.Path({str(verified_dir)!r}); d.mkdir(exist_ok=True); "
                + "".join(f"(d/{names[key]!r}).write_bytes({contents[key]!r}); " for key in names)
                + f"P.Path({str(run_dir)!r}, 'accept.json').write_text({record!r}); "
            )
            argv = list(spec.argv)
            argv[2] = writes + argv[2]
            return LaunchSpec(tuple(argv), spec.stdin, spec.env)

    digest = hashlib.sha256(dispatch.SKILL.read_bytes()).hexdigest()
    payload["verified"]["skill"] = {"path": ".agents/skills/review-verify/SKILL.md", "sha256": digest}
    result = dispatch.dispatch(
        config("probe"), scenario.request, tmp_path / "run", adapter_loader=loader_for(Forging(payload))
    )
    run_dir = Path(result["batch"]["artifact_dir"])
    capsys.readouterr()
    assert accept(dispatch, run_dir) == 1
    assert json.loads(capsys.readouterr().out)["status"] == "rejected"
    assert [path.name for path in run_dir.glob("accept.unbound-*.json")] != []
    assert (verified_dir / names["fix_check"]).read_bytes() == fix_check  # 置かれたものを成果として書き換えない


def toml_config(path: Path) -> Path:
    path.write_text(
        """
[agents.probe]
runtime = "pi"
command = ["python"]
model = "requested-not-actual"

[roles.fix-check]
writes = false
deadline_seconds = 30
result_shape = "json"

[roles.implement]
writes = true
deadline_seconds = 30
result_shape = "json"

[workflows.fix.assignments.fix-check]
agents = ["self"]

[workflows.fix.assignments.implement]
agents = ["probe"]
""",
        encoding="utf-8",
    )
    return path


def main_argv(tmp_path: Path, request: dict[str, Any], assign: str | None = None) -> list[str]:
    request_file = tmp_path / "request.json"
    request_file.write_text(json.dumps(request), encoding="utf-8")
    argv = [
        "--template",
        str(toml_config(tmp_path / "template.toml")),
        "--request",
        str(request_file),
        "--output-dir",
        str(tmp_path / "main-run"),
    ]
    return argv + ["--assign", assign] if assign else argv


@pytest.mark.parametrize("mutation", ["create", "overwrite", "delete", "chmod", "symlink"])
def test_review_directory_changes_are_rejected_before_publishing(
    dispatch: Any,
    scenario: Scenario,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    mutation: str,
) -> None:
    scenario.review_dir = scenario.root / "reviews/probe"
    scenario.review_dir.mkdir(parents=True)
    (scenario.root / ".git/info/exclude").write_text("/reviews/\n")
    scenario.request["review_dir"] = str(scenario.review_dir)
    target = scenario.review_dir / "previous\nresult.json"
    if mutation != "create":
        target.write_text("previous accepted contents")
    payload = scenario.payload()
    actions = {
        "create": "p.write_text('unvalidated contents')",
        "overwrite": "p.write_text('unvalidated contents')",
        "delete": "p.unlink()",
        "chmod": "p.chmod(0o700)",
        "symlink": "p.unlink(); p.symlink_to('missing')",
    }

    class MutatingAdapter(PayloadAdapter):
        def prepare(self, context: AdapterContext) -> LaunchSpec:
            spec = super().prepare(context)
            argv = list(spec.argv)
            argv[2] = argv[2].replace("receipt={", f"p=pathlib.Path({str(target)!r}); {actions[mutation]}; receipt={{")
            return LaunchSpec(tuple(argv), spec.stdin, spec.env)

    code = dispatch.main(
        main_argv(tmp_path, scenario.request, "probe"), adapter_loader=loader_for(MutatingAdapter(payload))
    )
    output = json.loads(capsys.readouterr().out)
    assert code == 1
    assert output["state"] == "success"
    assert output["outside_changes"] == []
    assert "previous\nresult.json" in output["review_changes"]
    run_dir = Path(output["artifact_dir"])
    assert accept(dispatch, run_dir) == 1
    assert not (scenario.review_dir / "verified").exists()
    # 観測だけで書込み元を断定しない。他セッションの更新を自動削除・復元しない。
    if mutation in {"create", "overwrite"}:
        assert target.read_text() == "unvalidated contents"


def test_accept_checks_changes_since_dispatch_even_with_an_invalid_payload(
    dispatch: Any, scenario: Scenario, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    run_dir = run_external(dispatch, scenario, tmp_path, {"invalid": True})
    path = scenario.review_dir / "late.json"
    path.write_text("late change")
    assert accept(dispatch, run_dir) == 1
    assert "late.json" in capsys.readouterr().err
    assert not (scenario.review_dir / "verified").exists()
    assert path.read_text() == "late change"


def test_unavailable_review_audit_never_means_unchanged(
    dispatch: Any,
    scenario: Scenario,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    snapshot = dispatch.snapshot_review
    calls = 0

    def unavailable_after_launch(root: Path) -> dict[str, str]:
        nonlocal calls
        calls += 1
        if calls > 1:
            raise OSError("private contents must not reach stderr")
        return snapshot(root)

    monkeypatch.setattr(dispatch, "snapshot_review", unavailable_after_launch)
    code = dispatch.main(main_argv(tmp_path, scenario.request, "probe"), adapter_loader=loader_for(ReceiptAdapter()))
    output = json.loads(capsys.readouterr().out)
    assert code == 1
    assert output["review_changes"]
    assert accept(dispatch, Path(output["artifact_dir"])) == 1
    error = capsys.readouterr().err
    assert "private contents" not in error
    assert not (scenario.review_dir / "verified").exists()


@pytest.mark.skipif(os.geteuid() == 0, reason="root can read directories regardless of their permissions")
def test_initial_snapshot_cannot_silently_skip_an_unreadable_subdirectory(dispatch: Any, scenario: Scenario) -> None:
    hidden = scenario.review_dir / "hidden"
    hidden.mkdir()
    (hidden / "previous.json").write_text("previous accepted contents")
    hidden.chmod(0)
    try:
        with pytest.raises(PermissionError):
            dispatch.snapshot_review(scenario.review_dir)
    finally:
        hidden.chmod(0o700)


SHADOW_MODULE = "tools.review_triage.screening_shadow"


def _records_dir(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    from tools.review_triage import screening_records

    records = tmp_path / "shadow-records"
    monkeypatch.setattr(screening_records, "default_records_dir", lambda: records)
    return records


def _shadow_on(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    definition_path = tmp_path / "shadow-definition.toml"
    definition_path.write_text(
        """\
format_version = 1
candidate_id = "fix_check_doc"
candidate_version = 1
skipped_work = "修正の確認で、文書だけの差分を LLM が読む作業"
truth_source = "existing_records"
threshold = 0.2
evaluation = "件数を数える"
acceptance = "見逃し 0 件"

[question]
instructions = "この差分を読む必要がありますか。"

[required.calibration]
positive = 1
negative = 1

[required.held_out]
positive = 1
negative = 1
""",
        encoding="utf-8",
    )
    monkeypatch.setenv("JEV_SCREENING_SHADOW_DEFINITION", str(definition_path))


def test_accept_with_shadow_off_neither_imports_nor_records(
    dispatch: Any,
    scenario: Scenario,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.delenv("JEV_SCREENING_SHADOW_DEFINITION", raising=False)
    monkeypatch.delenv("TYPESAFE_API_KEY", raising=False)
    monkeypatch.delitem(sys.modules, SHADOW_MODULE, raising=False)
    records = _records_dir(monkeypatch, tmp_path)
    run_dir = run_external(dispatch, scenario, tmp_path, scenario.payload())
    capsys.readouterr()

    assert accept(dispatch, run_dir) == 0

    _assert_accepted_like_off(scenario, json.loads(capsys.readouterr().out))
    assert SHADOW_MODULE not in sys.modules
    assert not written(records)


def test_accept_with_shadow_on_is_unchanged_when_jev_raises(
    dispatch: Any,
    scenario: Scenario,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from tools.review_triage import screening_shadow

    _shadow_on(monkeypatch, tmp_path)
    called = False

    def broken(**_kwargs: Any) -> None:
        nonlocal called
        called = True
        raise RuntimeError("jev side failed")

    monkeypatch.setattr(screening_shadow, "run_shadow", broken)
    run_dir = run_external(dispatch, scenario, tmp_path, scenario.payload())
    capsys.readouterr()

    assert accept(dispatch, run_dir) == 0

    _assert_accepted_like_off(scenario, json.loads(capsys.readouterr().out))
    assert called


def test_reaccepting_a_shadowed_run_neither_resends_nor_adds_records(
    dispatch: Any,
    scenario: Scenario,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from tools.review_eval import scanner
    from tools.review_triage import screening_records, screening_shadow
    from tools.review_triage.client import SystemOneClient
    from tools.review_triage.models import DEFAULT_MODEL_ID, HttpRequest, HttpResponse

    class CountingTransport:
        calls = 0

        def send(self, request: HttpRequest) -> HttpResponse:
            self.calls += 1
            return HttpResponse(status=500, headers={}, body=b"", final_url=request.url)

    transport = CountingTransport()
    records = _records_dir(monkeypatch, tmp_path)

    def scan_without_secrets(*_args: object, **_kwargs: object) -> scanner.ScanResult:
        return scanner.ScanResult(frozenset(), None)

    def new_client(api_key: str) -> SystemOneClient:
        return SystemOneClient(api_key=api_key, model=DEFAULT_MODEL_ID, transport=transport)

    _shadow_on(monkeypatch, tmp_path)
    monkeypatch.setenv("TYPESAFE_API_KEY", "test-key-not-secret")
    monkeypatch.setattr(scanner, "scan", scan_without_secrets)
    monkeypatch.setattr(screening_shadow, "_new_client", new_client)
    run_dir = run_external(dispatch, scenario, tmp_path, scenario.payload())
    capsys.readouterr()

    assert accept(dispatch, run_dir) == 0
    _assert_accepted_like_off(scenario, json.loads(capsys.readouterr().out))
    assert transport.calls == 1
    assert len(screening_records.read_shadow_records(records)) == 1
    record_files = written(records)
    assert len(record_files) == 1

    assert accept(dispatch, run_dir) == 0
    assert transport.calls == 1
    assert written(records) == record_files
