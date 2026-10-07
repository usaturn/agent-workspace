"""fix-check だけを起動し、self・外部の失敗を取り違えない。"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from tools.agent_runner import Config, ConfigError
from tools.agent_runner.adapters import AdapterContext, AdapterOutcome, Capabilities, LaunchSpec
from tools.agent_runner.models import Identity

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


def test_self_returns_complete_input_without_launching_implementation(
    dispatch: Any, verification_input: dict[str, Any], tmp_path: Path
) -> None:
    def no_launch(runtime: str) -> Any:
        raise AssertionError("self must not load adapters")

    result = dispatch.dispatch(config(), verification_input, tmp_path / "run", adapter_loader=no_launch)
    assert result["batch"]["state"] == "self"
    assert result["batch"]["assignments"] == {"fix-check": ["self"]}
    assert result["request"]["fix_sections"] == verification_input["fix_sections"]
    assert result["verified"]["findings"] == []
    assert result["batch"]["results"][0]["attempts"] == []
    assert result["verifier"] is None


@pytest.mark.parametrize("code,state", [(0, "success"), (1, "failed")])
def test_external_runs_only_fix_check_and_preserves_observed_identity(
    dispatch: Any, verification_input: dict[str, Any], tmp_path: Path, code: int, state: str
) -> None:
    def adapter_loader(runtime: str) -> ReceiptAdapter:
        return ReceiptAdapter(code)

    result = dispatch.dispatch(config("probe"), verification_input, tmp_path / "run", adapter_loader=adapter_loader)
    assert result["batch"]["state"] == state
    assert result["batch"]["assignments"] == {"fix-check": ["probe"]}
    attempt = result["batch"]["results"][0]["attempts"][0]
    assert attempt["identity"]["model"] == "observed-model"
    assert attempt["stop_confirmed"] is True
    assert attempt["exit_code"] == code
    assert attempt["payload"]["checked"] == "fix-check"
    assert Path(result["batch"]["artifact_dir"], "dispatch.json").is_file()
    if state == "success":
        assert result["verifier"]["model"] == "observed-model"
        assert result["verifier"]["provenance"]["role"] == "fix_check"
        assert result["verifier"]["provenance"]["cli_version"] == "unknown"
        assert result["verifier"]["provenance"]["request_id"] == result["batch"]["results"][0]["request_id"]
    else:
        assert result["verifier"] is None


@pytest.mark.parametrize("mutation", ["multi", "writes", "text"])
def test_invalid_fix_check_assignment_is_rejected_before_launch(
    dispatch: Any, verification_input: dict[str, Any], tmp_path: Path, mutation: str
) -> None:
    cfg = config("probe")
    if mutation == "multi":
        cfg.workflows["fix"].assignments["fix-check"].agents.append("self")
    elif mutation == "writes":
        cfg.roles["fix-check"].writes = True
    else:
        cfg.roles["fix-check"].result_shape = "text"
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
    assert result["verifier"]["provenance"]["skills"][0] == {"path": "unknown", "sha256": "a" * 64}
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
    assert result["verifier"]["provenance"]["skills"][0] == {"path": "unknown", "sha256": "unknown"}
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
    assert result["verifier"]["model"] == "unknown"
    assert result["verifier"]["provenance"]["provider"] == "unknown"
    assert result["verifier"]["provenance"]["skills"] == [result["skill"]]


@pytest.mark.parametrize(
    "field,bad", [("to", "HEAD"), ("from", "0" * 40), ("fix_sections", ""), ("fix_ids", []), ("extra", True)]
)
def test_incomplete_or_unresolvable_request_is_rejected_before_output(
    dispatch: Any, verification_input: dict[str, Any], tmp_path: Path, field: str, bad: object
) -> None:
    verification_input[field] = bad
    with pytest.raises(ValueError):
        dispatch.dispatch(config(), verification_input, tmp_path / "run")
    assert not (tmp_path / "run").exists()


STARTED = datetime(2026, 10, 8, 1, 2, 3, tzinfo=UTC)


@pytest.mark.parametrize(
    "deadline,stop_new_checks_at,deadline_at,reserve",
    [
        (1800, "2026-10-08T01:27:03Z", "2026-10-08T01:32:03Z", 300),
        (3600, "2026-10-08T01:27:03Z", "2026-10-08T01:32:03Z", 300),
        (600, "2026-10-08T01:07:03Z", "2026-10-08T01:12:03Z", 300),
        (400, "2026-10-08T01:05:23Z", "2026-10-08T01:08:43Z", 200),
    ],
)
def test_time_limits_follow_the_projected_deadline(
    dispatch: Any,
    verification_input: dict[str, Any],
    tmp_path: Path,
    deadline: int,
    stop_new_checks_at: str,
    deadline_at: str,
    reserve: int,
) -> None:
    result = dispatch.dispatch(
        config(deadline_seconds=deadline), verification_input, tmp_path / "run", clock=lambda: STARTED
    )
    projected = min(deadline, 1800)
    assert result["time_limits"] == {
        "started_at": "2026-10-08T01:02:03Z",
        "stop_new_checks_at": stop_new_checks_at,
        "deadline_at": deadline_at,
        "deadline_seconds": projected,
        "reserve_seconds": reserve,
    }
    saved = json.loads(Path(result["batch"]["artifact_dir"], "dispatch.json").read_text(encoding="utf-8"))
    assert saved["time_limits"] == result["time_limits"]


def test_self_prompt_embeds_the_same_time_limits(
    dispatch: Any, verification_input: dict[str, Any], tmp_path: Path
) -> None:
    result = dispatch.dispatch(config(), verification_input, tmp_path / "run", clock=lambda: STARTED)
    head, _, _ = result["prompt"].partition("\n\nApplied skill:\n")
    embedded = json.loads(head[head.index("{") :])
    assert embedded["time_limits"] == result["time_limits"]


def test_dispatcher_skill_digest_is_the_hash_of_the_file_bytes(
    dispatch: Any, verification_input: dict[str, Any], tmp_path: Path
) -> None:
    result = dispatch.dispatch(config(), verification_input, tmp_path / "run")
    assert result["skill"]["sha256"] == hashlib.sha256(dispatch.SKILL.read_bytes()).hexdigest()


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
    assert result["verifier"]["provenance"]["skills"] == [{"path": path, "sha256": "unknown"}]


def test_observed_hash_matching_the_dispatched_skill_is_kept(
    dispatch: Any, verification_input: dict[str, Any], tmp_path: Path
) -> None:
    path = ".agents/skills/review-verify/SKILL.md"
    digest = hashlib.sha256(dispatch.SKILL.read_bytes()).hexdigest()

    class MatchingAdapter(ReceiptAdapter):
        def collect(self, context: AdapterContext, stdout_path: Path, stderr_path: Path) -> AdapterOutcome:
            return AdapterOutcome(identity=Identity(skill_versions={path: "sha256:" + digest}))

    def adapter_loader(runtime: str) -> MatchingAdapter:
        return MatchingAdapter()

    result = dispatch.dispatch(config("probe"), verification_input, tmp_path / "run", adapter_loader=adapter_loader)
    assert result["verifier"]["provenance"]["skills"] == [{"path": path, "sha256": digest}]
