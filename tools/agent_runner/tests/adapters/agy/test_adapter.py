"""実プロセスの stream 入出力を通し、欠落と誤成功を検出する。"""

import json
import subprocess
import uuid
from pathlib import Path

import pytest

from tools.agent_runner.models import Attempt
from tools.agent_runner.tests.adapters.agy.conftest import AgyRun

pytest_plugins = ("tools.test_support.plugin",)
pytestmark = pytest.mark.usefixtures("outside_runner")


def _failed(attempt: Attempt) -> None:
    assert attempt.state == "response_failed"
    assert attempt.stop_confirmed and attempt.exit_code == 0


def test_roundtrip_preserves_request_and_final_response(agy_run: AgyRun, monkeypatch: pytest.MonkeyPatch) -> None:
    prompt = '日本語の自由記述\n"authentication required" は成功回答にも含める\n' + uuid.uuid4().hex
    token = uuid.uuid4().hex
    monkeypatch.setenv("AGY_TEST_PARENT_SECRET", token)
    attempt = agy_run.run(prompt, environment={"AGY_TEST_PARENT_SECRET": token})
    assert attempt.state == "success"
    assert attempt.request_path is not None
    request = json.loads(attempt.request_path.read_text(encoding="utf-8"))
    assert isinstance(attempt.payload, dict)
    assert prompt in request["prompt"]
    assert str(attempt.payload["prompt"]).startswith(request["prompt"])
    assert attempt.payload["secret_present"] is False
    assert attempt.identity.model == agy_run.config.agents["agy-test"].model
    assert attempt.identity.provider is None and attempt.identity.effort is None
    assert attempt.identity.cli_version is None and not attempt.identity.skill_versions
    # Fake の途中 text_delta ではなく result.response 全体が保存される。
    assert attempt.stdout_path is not None
    terminal = json.loads(attempt.stdout_path.read_text(encoding="utf-8").splitlines()[-1])
    assert attempt.payload == json.loads(terminal["result"]["response"])


def test_text_roundtrip_preserves_final_response(agy_run: AgyRun) -> None:
    agy_run.config.roles["inspect"].result_shape = "text"
    agy_run.scenario(result_shape="text")
    prompt = 'そのまま保持する\n"引用"\n' + uuid.uuid4().hex
    attempt = agy_run.run(prompt)
    assert attempt.state == "success"
    assert attempt.request_path is not None
    request = json.loads(attempt.request_path.read_text(encoding="utf-8"))
    assert attempt.payload == request["prompt"]
    assert prompt in str(attempt.payload)


def test_observed_model_mismatch_is_not_success(agy_run: AgyRun) -> None:
    observed = uuid.uuid4().hex
    agy_run.scenario(observed_model=observed)
    attempt = agy_run.run()
    _failed(attempt)
    assert attempt.identity.model == observed
    assert attempt.payload is None


def test_authentication_error_cannot_become_success(agy_run: AgyRun) -> None:
    agy_run.scenario("authentication")
    attempt = agy_run.run()
    assert attempt.state == "awaiting_authentication"
    assert attempt.identity.model is None and attempt.payload is None


def test_incomplete_stream_is_not_success(agy_run: AgyRun) -> None:
    agy_run.scenario("incomplete")
    _failed(agy_run.run())


def test_malformed_line_cannot_be_skipped(agy_run: AgyRun) -> None:
    agy_run.scenario("malformed")
    _failed(agy_run.run())


def test_stream_must_belong_to_input(agy_run: AgyRun) -> None:
    agy_run.scenario("response_before_input")
    _failed(agy_run.run())


def test_stream_cannot_mix_conversations(agy_run: AgyRun) -> None:
    agy_run.scenario("mixed_conversation")
    _failed(agy_run.run())


def test_step_type_cannot_change(agy_run: AgyRun) -> None:
    agy_run.scenario("changed_step_type")
    _failed(agy_run.run())


def test_tool_error_without_later_response_is_not_success(agy_run: AgyRun) -> None:
    # tool/ERROR を受理しても、その後に完了した応答が無い stream は成功にしない。
    agy_run.scenario("tool_error_without_response")
    _failed(agy_run.run())


def test_receipt_file_cannot_override_stream(agy_run: AgyRun) -> None:
    agy_run.scenario("receipt")
    attempt = agy_run.run()
    _failed(attempt)
    assert attempt.request_path is not None
    receipt = json.loads(attempt.request_path.with_name("receipt.json").read_text(encoding="utf-8"))
    request = json.loads(attempt.request_path.read_text(encoding="utf-8"))
    assert receipt["request_id"] == request["request_id"]
    assert receipt["status"] == "success"


def test_required_skills_reach_cli(agy_run: AgyRun, tmp_path: Path) -> None:
    source = tmp_path / "source"
    named = source / "named-skill" / "SKILL.md"
    explicit = tmp_path / "explicit" / "SKILL.md"
    directory = agy_run.repository / "relative-skill"
    paths = [named, explicit, directory / "SKILL.md"]
    tokens = [uuid.uuid4().hex for _ in paths]
    for path, token in zip(paths, tokens, strict=True):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(token, encoding="utf-8")
    # 相対パスは run_workflow が作る worktree の tracked ファイルを読む。
    # テスト用 repository にだけ commit し、実 checkout は変更しない。
    subprocess.run(["git", "-C", str(agy_run.repository), "add", "relative-skill"], check=True, capture_output=True)
    subprocess.run(
        ["git", "-C", str(agy_run.repository), "commit", "-qm", "skill fixture"], check=True, capture_output=True
    )
    agy_run.config.agents["agy-test"].skill_sources = [str(source)]
    agy_run.config.roles["inspect"].skills = ["named-skill", str(explicit), "./relative-skill"]
    agy_run.scenario(skill_paths=[str(named), str(explicit), "relative-skill/SKILL.md"])
    attempt = agy_run.run()
    assert attempt.state == "success" and isinstance(attempt.payload, dict)
    assert attempt.payload["skill_contents"] == tokens
    assert not attempt.identity.skill_versions
