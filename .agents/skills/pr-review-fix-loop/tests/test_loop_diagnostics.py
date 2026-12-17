"""回収前の診断保存と、秘密・未確認のファイルを読まない境界の回帰テスト。"""

from __future__ import annotations

import hashlib
import json
import os
import shlex
import shutil
import subprocess
import sys
import uuid
from pathlib import Path
from typing import Any

import pytest

from tools.agent_runner.adapters import AdapterOutcome, Capabilities, LaunchSpec
from tools.agent_runner.models import Attempt, BatchResult, Identity, PreparationDiagnostic
from tools.test_support.pi import install_pi_superagents

pytest_plugins = ("tools.test_support.plugin",)
pytestmark = pytest.mark.usefixtures("outside_runner")

REPO_ROOT = Path(__file__).resolve().parents[4]


class MixedReviewers:
    """外部 CLI の失敗だけを置き換え、成功は既存の reviewer fixture で実行する。"""

    def __init__(self, others: Any, failures: dict[str, dict[str, Any]]) -> None:
        self.capabilities = Capabilities()
        self.others = others
        self.failures = failures

    def __call__(self, runtime: str) -> MixedReviewers:
        return self

    def prepare(self, context: Any) -> LaunchSpec:
        failure = self.failures.get(context.request.agent_id)
        if failure is None:
            return self.others.prepare(context)
        program = (
            "import json,sys; spec=json.loads(sys.argv[1]); "
            "sys.stdout.write(spec.get('stdout','')); sys.stderr.write(spec.get('stderr','')); "
            "sys.exit(spec.get('exit',1))"
        )
        return LaunchSpec(argv=(sys.executable, "-c", program, json.dumps(failure)), stdin=b"")

    def collect(self, context: Any, stdout_path: Path, stderr_path: Path) -> AdapterOutcome:
        failure = self.failures.get(context.request.agent_id)
        if failure is None:
            return self.others.collect(context, stdout_path, stderr_path)
        return AdapterOutcome(
            identity=Identity(model=context.agent.model),
            state="response_failed",
            reported_state=failure.get("reported"),
        )


def started_cycle(loop: Any, env: Any) -> Path:
    run_dir = Path(env.start()["run_dir"])
    loop.cycle_begin(run_dir, github=env.github)
    return run_dir


def read_diagnostic(loop: Any, entry: Any) -> Any:
    assert entry.diagnostic_file is not None
    data = Path(entry.diagnostic_file).read_bytes()
    assert hashlib.sha256(data).hexdigest() == entry.diagnostic_sha256
    return loop.diagnostics.ReviewerDiagnostic.model_validate_json(data)


def test_distinct_failures_survive_cleanup_without_copying_secrets(
    loop: Any, env: Any, capsys: pytest.CaptureFixture[str]
) -> None:
    # 診断保存の省略、全失敗の同一分類、生ログの複製のいずれでも失敗する。
    run_dir = started_cycle(loop, env)
    secret = "sentinel-" + uuid.uuid4().hex
    adapter = MixedReviewers(
        env.reviewers({}),
        {
            "alpha": {"stderr": f"Error: read ECONNRESET token={secret}\n"},
            "beta": {
                "stderr": f'Traceback (most recent call last):\n File "{secret}", line 401\nRuntimeError: boom\n'
            },
        },
    )
    first = loop.review(run_dir, github=env.github, adapter_loader=adapter, tmp_root=env.tmp_root)
    assert secret not in json.dumps(first)
    with pytest.raises(loop.LoopError) as error:
        loop.review(run_dir, github=env.github, adapter_loader=adapter, tmp_root=env.tmp_root)
    assert error.value.code == 6
    part = loop.load_cycles(run_dir)[-1].review
    for entries in (part.reviewers, part.rerun.replaced):
        causes = {entry.actual_agent: read_diagnostic(loop, entry).attempts[0].cause for entry in entries}
        assert causes == {"alpha": "connection", "beta": "runtime_error"}
    # 再度の CLI 呼び出しも起動し直さず、保存済み診断への参照を controller に返す。
    assert loop.main(["review", "--run", str(run_dir)]) == 6
    resources = loop.load_run(run_dir).resources
    assert len(resources) == 2
    assert all(resource.state == "removed" and not Path(resource.path).exists() for resource in resources)
    controller = capsys.readouterr().out
    assert {item["diagnostic_file"] for item in json.loads(controller)["rejected"]} == {
        entry.diagnostic_file for entry in part.reviewers
    }
    assert secret not in controller
    assert all(secret not in path.read_text() for path in env.review_dir.rglob("*") if path.is_file())


def failed_attempt(output: Path, *, stdout: str = "", stderr: str = "", **updates: Any) -> Attempt:
    output.mkdir(parents=True, exist_ok=True)
    out, err = output / "stdout.log", output / "stderr.log"
    out.write_text(stdout)
    err.write_text(stderr)
    return Attempt(
        agent_id="alpha",
        state="response_failed",
        exit_code=1,
        elapsed_seconds=1,
        stop_confirmed=True,
        stdout_path=out,
        stderr_path=err,
    ).model_copy(update=updates)


@pytest.mark.parametrize("guard", ["running", "sensitive", "symlink", "ancestor", "fifo", "other_run"])
def test_unsafe_logs_are_neither_read_nor_removed(loop: Any, tmp_path: Path, guard: str) -> None:
    # 各 guard は別の安全条件。解除すると禁止されたログから authentication が混入する。
    output = tmp_path / "batch"
    attempt = failed_attempt(output)
    target = output / "private" / "terminal.log"
    target.parent.mkdir()
    target.write_text("HTTP 401 Unauthorized")
    updates: dict[str, Any] = {"stderr_path": target}
    if guard == "running":
        updates["stop_confirmed"] = False
    elif guard == "sensitive":
        updates["sensitive_paths"] = [target.parent / ".." / "private"]
    elif guard == "symlink":
        link = output / "link.log"
        link.symlink_to(target)
        updates["stderr_path"] = link
    elif guard == "ancestor":
        link = output / "linked-directory"
        link.symlink_to(target.parent, target_is_directory=True)
        updates["stderr_path"] = link / target.name
    elif guard == "fifo":
        fifo = output / "pipe.log"
        os.mkfifo(fifo)
        updates["stderr_path"] = fifo
    elif guard == "other_run":
        other = tmp_path / "other-batch.log"
        other.write_text(target.read_text())
        updates["stderr_path"] = other
    diagnostic = loop.diagnostics.diagnose_attempt(attempt.model_copy(update=updates), output, runtime="pi")
    assert diagnostic.cause == "unknown"
    assert "stderr" in diagnostic.unavailable
    assert target.read_text() == "HTTP 401 Unauthorized"
    assert Path(updates["stderr_path"]).exists()


def test_review_tool_change_comes_from_the_payload_and_wins_over_log_text(loop: Any, tmp_path: Path) -> None:
    output = tmp_path / "batch"
    for payload in (
        {"status": "failed", "reason_code": "review_tool_changed"},
        {"status": "failed", "reason": "loaded review skill changed during review"},
    ):
        attempt = failed_attempt(output, stderr="connection refused\n", payload=payload)
        assert loop.diagnostics.diagnose_attempt(attempt, output, runtime="pi").cause == "review_tool_changed"
    # ログに見える文言だけでは版の変化にしない
    attempt = failed_attempt(
        output, stderr="connection refused\n", payload={"status": "failed", "reason": "review interrupted"}
    )
    assert loop.diagnostics.diagnose_attempt(attempt, output, runtime="pi").cause == "connection"


def test_tail_limit_keeps_terminal_pi_failure_but_does_not_infer_missing_history(loop: Any, tmp_path: Path) -> None:
    # 全量読み込みなら古い認証失敗を拾い、小さすぎる上限なら大きい agent_end の終端失敗を落とす。
    output = tmp_path / "batch"
    attempt = failed_attempt(output, exit_code=0)
    assert attempt.stdout_path is not None
    final = {"role": "assistant", "stopReason": "error", "errorMessage": "connection refused"}
    event = {"type": "agent_end", "messages": [{"role": "user", "content": "x" * (2 << 20)}, final]}
    with attempt.stdout_path.open("wb") as stream:
        stream.write(b'{"type":"error","message":"HTTP 401 Unauthorized"}\n')
        stream.seek((64 << 20) + 100)
        stream.write(b"\n" + json.dumps(event).encode() + b"\n")
    diagnostic = loop.diagnostics.diagnose_attempt(attempt, output, runtime="pi")
    assert diagnostic.cause == "connection"
    assert diagnostic.unavailable["stdout"] == "partial"
    # 観測できない先頭に終端失敗が隠れうるので、exit 0 だけで抽出失敗と推測しない。
    with attempt.stdout_path.open("wb") as stream:
        stream.seek((64 << 20) + 100)
        stream.write(b"\n")
    assert loop.diagnostics.diagnose_attempt(attempt, output, runtime="pi").cause == "unknown"


def test_unsaved_diagnostic_preserves_logs_and_detaches_only_owned_worktrees(loop: Any, env: Any) -> None:
    # 保存不能を成功扱いしてログを消す、または worktree 登録まで残す変更を検出する。
    run_dir = started_cycle(loop, env)
    (run_dir / "cycle-1" / "diagnostics").write_text("not a directory")
    adapter = MixedReviewers(env.reviewers({"alpha": "success"}), {"beta": {"stderr": "connection refused"}})
    reviewed = loop.review(run_dir, github=env.github, adapter_loader=adapter, tmp_root=env.tmp_root)
    assert len(reviewed["accepted"]) == 1
    (rejected,) = reviewed["rejected"]
    assert rejected["diagnostic_file"] is None and rejected["diagnostic_error"]
    (resource,) = loop.load_run(run_dir).resources
    assert resource.state == "retained" and resource.path in reviewed["retained"]
    cycle = loop.load_cycles(run_dir)[-1]
    batch = BatchResult.model_validate_json(Path(cycle.review.batch.result_file).read_bytes())
    beta = next(result for result in batch.results if result.actual_agent == "beta")
    stderr_path = beta.attempts[-1].stderr_path
    assert stderr_path is not None and stderr_path.read_text() == "connection refused"
    listing = subprocess.run(
        ["git", "-C", str(env.parent), "worktree", "list", "--porcelain"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    assert [line for line in listing.splitlines() if line.startswith("worktree ")] == [f"worktree {env.parent}"]
    # finish は診断を再生成せず、保持した資源を回収し直さない。
    assert resource.path in loop.finish(run_dir, abort="environment: diagnostics unavailable")["retained"]
    assert stderr_path.exists()


def test_unclassified_failure_keeps_logs_for_the_user(loop: Any, env: Any) -> None:
    # 原因を分類できなかった失敗のログを回収で消す変更を検出する。
    run_dir = started_cycle(loop, env)
    adapter = MixedReviewers(
        env.reviewers({"alpha": "success"}),
        {"beta": {"stderr": "Error: Operation canceled by user\n"}},
    )
    reviewed = loop.review(run_dir, github=env.github, adapter_loader=adapter, tmp_root=env.tmp_root)
    beta = next(entry for entry in loop.load_cycles(run_dir)[-1].review.reviewers if entry.actual_agent == "beta")
    assert [attempt.cause for attempt in read_diagnostic(loop, beta).attempts] == ["unknown"]
    (resource,) = loop.load_run(run_dir).resources
    assert resource.state == "retained" and Path(resource.path).exists()
    assert resource.path in reviewed["retained"]
    finished = loop.finish(run_dir, abort="external: テスト")
    assert finished["lock_released"] is True
    assert resource.path in finished["retained"] and Path(resource.path).exists()


def test_rerun_keeps_the_replaced_request_diagnostic(loop: Any, env: Any) -> None:
    # 再実行の同名保存で最初の payload 却下の証跡が上書きされる欠陥を防ぐ。
    run_dir = started_cycle(loop, env)
    adapter = env.reviewers({"alpha": "success", "beta": "failed"})
    first_output = loop.review(run_dir, github=env.github, adapter_loader=adapter, tmp_root=env.tmp_root)
    assert first_output["next"][-3:] == ["review", "--run", str(run_dir)]
    second_output = loop.review(run_dir, github=env.github, adapter_loader=adapter, tmp_root=env.tmp_root)
    assert second_output["next"][-3:] == ["cycle-end", "--run", str(run_dir)]
    cycle = loop.load_cycles(run_dir)[-1]
    (first,) = cycle.review.rerun.replaced
    second = next(entry for entry in cycle.review.reviewers if entry.actual_agent == "beta")
    before, after = read_diagnostic(loop, first), read_diagnostic(loop, second)
    assert before.request_id != after.request_id
    assert before.stage == after.stage == "payload"
    assert len(list((run_dir / "cycle-1" / "diagnostics").iterdir())) == 2
    assert all(item.cause == "unknown" for item in [*before.attempts, *after.attempts])


def test_successful_fallback_includes_failed_and_successful_attempts(loop: Any, env: Any) -> None:
    # accepted の診断省略や最後の attempt だけの保存で、fallback 元の失敗が消える。
    env.template.write_text(
        env.template.read_text().replace('agents = ["alpha", "beta"]', 'agents = ["alpha"]\nfallback = ["beta"]')
    )
    run_dir = started_cycle(loop, env)
    adapter = MixedReviewers(
        env.reviewers({"beta": "success"}),
        {"alpha": {"stdout": json.dumps({"type": "error", "message": "HTTP 401 Unauthorized"})}},
    )
    reviewed = loop.review(run_dir, github=env.github, adapter_loader=adapter, tmp_root=env.tmp_root)
    assert reviewed["rejected"] == []
    (entry,) = loop.load_cycles(run_dir)[-1].review.reviewers
    diagnostic = read_diagnostic(loop, entry)
    assert diagnostic.verdict == "accepted" and diagnostic.stage is None
    assert [item.agent_id for item in diagnostic.attempts] == ["alpha", "beta"]
    assert diagnostic.attempts[0].cause == "authentication"
    assert diagnostic.attempts[1].state == "success"


def test_model_prose_stdout_is_not_read_even_when_it_looks_like_a_failure(
    loop: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # 行頭の Error や JSON だけではモデル本文と CLI 診断を区別できない。
    output = tmp_path / "batch"
    attempt = failed_attempt(
        output, stdout='Error: HTTP 401 Unauthorized\n{"type":"error","error":"rate limit"}\n', exit_code=0
    )
    original = loop.diagnostics.read_log_tail

    def stderr_only(path: Path | None, current: Attempt, directory: Path) -> Any:
        assert path != current.stdout_path, "model prose must not be read"
        return original(path, current, directory)

    monkeypatch.setattr(loop.diagnostics, "read_log_tail", stderr_only)
    for runtime in ("devin", None):
        diagnostic = loop.diagnostics.diagnose_attempt(attempt, output, runtime=runtime)
        assert diagnostic.cause == "unknown"
        assert "stdout" in diagnostic.unavailable


def test_recovered_retry_and_model_content_do_not_hide_the_terminal_failure(loop: Any, tmp_path: Path) -> None:
    # retry の認証失敗とモデル本文を拾う変更なら、最後の接続失敗を誤分類する。
    events = [
        {"type": "error", "message": "HTTP 401 Unauthorized"},
        {"type": "system", "subtype": "api_retry", "error": {"status": 401, "message": "Unauthorized"}},
        {"type": "message_end", "message": {"role": "assistant", "stopReason": "error", "errorMessage": "rate limit"}},
        {"type": "auto_retry_start", "error": "rate limit"},
        {"type": "auto_retry_end", "success": True},
        {
            "type": "message_end",
            "message": {
                "role": "assistant",
                "stopReason": "stop",
                "content": [{"type": "text", "text": "HTTP 401 Unauthorized"}],
            },
        },
        {"type": "tool_execution_end", "result": {"content": [{"type": "text", "text": "HTTP 401 Unauthorized"}]}},
        {"type": "auto_retry_end", "success": False, "finalError": "connection refused"},
    ]
    output = tmp_path / "batch"
    attempt = failed_attempt(
        output,
        stdout="\n".join(json.dumps(event) for event in events),
        stderr="Retrying after HTTP 401 Unauthorized\n",
        exit_code=0,
    )
    diagnostic = loop.diagnostics.diagnose_attempt(attempt, output, runtime="pi")
    assert diagnostic.cause == "connection"
    assert diagnostic.reported_state is None
    assert diagnostic.unavailable["reported_state"] == "not_observed"
    # 成功した fallback attempt の一時的な失敗も、成功の原因にはしない。
    recovered = failed_attempt(
        tmp_path / "recovered",
        stdout="\n".join(json.dumps(event) for event in events[:-1]),
        stderr="Retrying after HTTP 401 Unauthorized\n",
        exit_code=0,
        state="success",
        reported_state="success",
    )
    assert loop.diagnostics.diagnose_attempt(recovered, tmp_path / "recovered", runtime="pi").cause == "unknown"


def test_extraction_is_inferred_only_without_reported_or_unobserved_failures(loop: Any, tmp_path: Path) -> None:
    # 正常な応答は失敗の報告ではないので、取り出しの失敗の推測を妨げない。
    output = tmp_path / "batch"
    normal = {"type": "message_end", "message": {"role": "assistant", "stopReason": "stop"}}
    attempt = failed_attempt(output, stdout=json.dumps(normal) + "\n", exit_code=0)
    assert loop.diagnostics.diagnose_attempt(attempt, output, runtime="pi").cause == "response_extraction"
    assert attempt.stdout_path is not None
    attempt.stdout_path.write_text('{"type":"error","message":"unrecognized terminal failure"}\n')
    assert loop.diagnostics.diagnose_attempt(attempt, output, runtime="pi").cause == "unknown"
    attempt.stdout_path.unlink()
    diagnostic = loop.diagnostics.diagnose_attempt(attempt, output, runtime="pi")
    assert diagnostic.cause == "unknown" and "stdout" in diagnostic.unavailable


def test_tail_drops_only_a_truncated_first_line(loop: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # tail の先頭がモデル本文の途中でも、Error: から始まるだけで CLI の失敗にしない。
    suffix = 'Error: HTTP 401 Unauthorized"}\n'
    output = tmp_path / "batch"
    attempt = failed_attempt(output, stdout='{"type":"assistant","text":"' + "x" * 512 + suffix, exit_code=0)
    monkeypatch.setattr(loop.diagnostics, "DIAGNOSTIC_READ_BYTES", len(suffix.encode()))
    diagnostic = loop.diagnostics.diagnose_attempt(attempt, output, runtime="pi")
    assert diagnostic.cause == "unknown" and diagnostic.unavailable["stdout"] == "partial"
    # 行境界から始まる tail の最初の行は完全な行なので、唯一の終端失敗でも捨てない。
    terminal = '{"type":"error","message":"HTTP 401 Unauthorized"}\n'
    assert attempt.stdout_path is not None
    attempt.stdout_path.write_text('{"type":"assistant","text":"' + "x" * 512 + '"}\n' + terminal)
    monkeypatch.setattr(loop.diagnostics, "DIAGNOSTIC_READ_BYTES", len(terminal.encode()))
    diagnostic = loop.diagnostics.diagnose_attempt(attempt, output, runtime="pi")
    assert diagnostic.cause == "authentication" and diagnostic.unavailable["stdout"] == "partial"


def test_failed_result_does_not_classify_the_review_body(loop: Any, tmp_path: Path) -> None:
    # is_error の結果でも result はモデル本文。イベント丸ごとの照合なら認証失敗に誤分類する。
    output = tmp_path / "batch"
    event = {
        "type": "result",
        "subtype": "success",
        "is_error": True,
        "result": "Review: the sample code handles HTTP 401 Unauthorized and rate limits.",
    }
    attempt = failed_attempt(output, stdout=json.dumps(event) + "\n", exit_code=0)
    diagnostic = loop.diagnostics.diagnose_attempt(attempt, output, runtime="cursor")
    assert diagnostic.cause == "unknown"


def test_completed_response_does_not_reuse_unordered_stderr(loop: Any, tmp_path: Path) -> None:
    # 正常応答で消した認証失敗を、時系列の不明な stderr から復活させない。
    output = tmp_path / "batch"
    events = [
        {"type": "error", "message": "HTTP 401 Unauthorized"},
        {"type": "turn.completed"},
    ]
    attempt = failed_attempt(
        output,
        stdout="\n".join(json.dumps(event) for event in events),
        stderr="HTTP 401 Unauthorized\n",
        exit_code=1,
    )
    assert loop.diagnostics.diagnose_attempt(attempt, output, runtime="codex").cause == "unknown"


def test_normal_pi_response_keeps_stderr_unless_it_discarded_a_failure(loop: Any, tmp_path: Path) -> None:
    # 正常応答だけで stderr を捨てると CLI の例外を落とし、消した失敗を stderr から復活させると
    # 回復済みの失敗を原因にする。
    output = tmp_path / "batch"
    normal = {"type": "message_end", "message": {"role": "assistant", "stopReason": "stop"}}
    attempt = failed_attempt(
        output,
        stdout=json.dumps(normal) + "\n",
        stderr='Traceback (most recent call last):\n  File "cli.py", line 3\nRuntimeError: boom\n',
    )
    assert loop.diagnostics.diagnose_attempt(attempt, output, runtime="pi").cause == "runtime_error"
    failure = {"type": "message_end", "message": {"role": "assistant", "stopReason": "error", "errorMessage": "x"}}
    assert attempt.stdout_path is not None and attempt.stderr_path is not None
    attempt.stdout_path.write_text("\n".join(json.dumps(event) for event in (failure, normal)) + "\n")
    attempt.stderr_path.write_text("HTTP 401 Unauthorized\n")
    assert loop.diagnostics.diagnose_attempt(attempt, output, runtime="pi").cause == "unknown"


def test_launcher_text_in_model_output_is_not_a_preflight_failure(loop: Any, tmp_path: Path) -> None:
    # stdout のイベントがある試行を起動前確認にすると、モデル本文の引用で全 tier を上書きする。
    output = tmp_path / "batch"
    text = "[piodg] tier 設定を読めないか、子 Pi 用の拡張が指定されていません: x"
    event = {"type": "message_end", "message": {"role": "assistant", "content": [{"type": "text", "text": text}]}}
    attempt = failed_attempt(output, stdout=json.dumps(event) + "\n", stderr=text + "\n")
    diagnostic = loop.diagnostics.diagnose_attempt(
        attempt, output, runtime="pi", launcher="piodg", tool_root=tmp_path, agent_env=[]
    )
    assert diagnostic.launcher_preflight is None
    assert diagnostic.cause != "launcher_setup"


@pytest.mark.parametrize(
    ("stderr", "agent_env", "missing_env"),
    [
        pytest.param(
            "[piodg] ERROR: pi-superagents の子 Pi が tier のモデルを使えません。\n"
            "  OPENDESIGN_GO_API_KEY を export してください。\n"
            "  zsh scripts/setup_pi_superagents.zsh\n",
            ["HOME", "PATH", "OPENDESIGN_GO_API_KEY"],
            "OPENDESIGN_GO_API_KEY",
            id="env-name",
        ),
        pytest.param(
            "[piodg] ERROR: pi-superagents の子 Pi が tier のモデルを使えません。\n"
            "\n"
            '  provider "anthropic" の資格情報がありません（auth.json に OAuth の認証がありません）。\n'
            "  素の pi で /login anthropic を実行してください。\n",
            ["HOME", "PATH"],
            None,
            id="helper-message-without-env-name",
        ),
    ],
)
def test_missing_credential_is_authentication_without_setup_repair(
    loop: Any, tmp_path: Path, stderr: str, agent_env: list[str], missing_env: str | None
) -> None:
    # 資格情報不足を設定の不足として修復すると、setup を実行しても直らない失敗を繰り返す。
    output = tmp_path / "batch"
    attempt = failed_attempt(output, stderr=stderr)
    diagnostic = loop.diagnostics.diagnose_attempt(
        attempt,
        output,
        runtime="pi",
        launcher="piodg",
        tool_root=tmp_path,
        agent_env=agent_env,
    )
    assert diagnostic.cause == "authentication"
    assert diagnostic.launcher_preflight is not None
    assert diagnostic.launcher_preflight.kind == "credential"
    assert diagnostic.launcher_preflight.missing_env == missing_env
    assert diagnostic.launcher_preflight.repair is None
    assert diagnostic.launcher_preflight.next_action == "provide_credential"


def test_preparation_failure_with_auth_path_and_canary_survives_cleanup(
    loop: Any, env: Any, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # 準備失敗が cleanup 後も cause="preparation" として残り、パス内の認証風語や秘密が誤分類・複製されない。
    env.template.write_text(
        env.template.read_text().replace('agents = ["alpha", "beta"]', 'agents = ["alpha"]\nfallback = ["beta"]')
    )
    run_dir = started_cycle(loop, env)
    canary = "prep-secret-" + uuid.uuid4().hex
    monkeypatch.setenv("SERVICE_TOKEN", canary)
    auth_tmp = env.tmp_root / "認証-authentication-HTTP-401-Unauthorized"
    auth_tmp.mkdir()
    marker = env.root / "prep-once.marker"
    hook = env.parent / ".git" / "hooks" / "post-checkout"
    hook.write_text(
        f"#!{sys.executable}\n"
        "import os, pathlib, sys\n"
        f"marker = pathlib.Path({str(marker)!r})\n"
        "if not marker.exists():\n"
        "    marker.write_text('1')\n"
        "    sys.stderr.write(f\"fatal: '{os.getcwd()}' is a missing but already registered worktree;\\n\")\n"
        f"    sys.stderr.write({canary!r} + '\\n')\n"
        "    sys.exit(128)\n"
    )
    hook.chmod(0o755)
    adapter = MixedReviewers(
        env.reviewers({}),
        {"beta": {"stderr": "connection refused\n", "exit": 128}},
    )
    with pytest.raises(loop.LoopError) as error:
        loop.review(run_dir, github=env.github, adapter_loader=adapter, tmp_root=auth_tmp)
    assert error.value.code == 6
    (resource,) = loop.load_run(run_dir).resources
    assert resource.state == "removed" and not Path(resource.path).exists()
    (entry,) = loop.load_cycles(run_dir)[-1].review.reviewers
    diagnostic = read_diagnostic(loop, entry)
    prep_attempt, cli_attempt = diagnostic.attempts
    assert prep_attempt.agent_id == "alpha"
    assert prep_attempt.cause == "preparation"
    assert prep_attempt.preparation_diagnostic == PreparationDiagnostic(stage="worktree", reason="already_registered")
    assert cli_attempt.agent_id == "beta"
    assert cli_attempt.exit_code == 128
    assert cli_attempt.cause == "connection"
    assert cli_attempt.preparation_diagnostic is None
    assert loop.main(["review", "--run", str(run_dir)]) == 6
    controller = capsys.readouterr().out
    assert canary not in controller
    assert all(canary not in path.read_text() for path in env.review_dir.rglob("*") if path.is_file())


def test_corrupted_preparation_diagnostic_is_dropped_and_legacy_reads_none(loop: Any, tmp_path: Path) -> None:
    canary = "corrupt-prep-" + uuid.uuid4().hex
    output = tmp_path / "batch"
    corrupt = PreparationDiagnostic(stage="worktree", reason="unknown").model_copy(update={"reason": canary})
    attempt = failed_attempt(output, stderr="connection refused\n", preparation_diagnostic=corrupt)
    diagnostic = loop.diagnostics.diagnose_attempt(attempt, output, runtime="pi")
    assert diagnostic.preparation_diagnostic is None
    assert canary not in diagnostic.model_dump_json()

    # フィールド追加前の旧記録 JSON でも preparation_diagnostic=None として読める。
    legacy = json.loads(diagnostic.model_dump_json())
    del legacy["preparation_diagnostic"]
    loaded = loop.diagnostics.AttemptDiagnostic.model_validate(legacy)
    assert loaded.preparation_diagnostic is None


def _tier_guard_entry() -> str:
    """リポジトリの tier 設定が `superagents.extensions` に挙げる tier guard（~/ で始まる 1 つだけ）。"""
    entries: set[str] = set()
    for config in (REPO_ROOT / ".devcontainer/pi-superagents").glob("*.json"):
        extensions = json.loads(config.read_text(encoding="utf-8"))["superagents"].get("extensions", [])
        guards = {entry for entry in extensions if Path(entry).name == "pi-superagents-tier-guard.ts"}
        assert len(guards) == 1, (config, guards)
        entries.update(guards)
    assert len(entries) == 1, entries
    (entry,) = entries
    assert entry.startswith("~/"), entry
    return entry


@pytest.mark.skipif(
    not all(shutil.which(command) for command in ("zsh", "node", "bwrap", "pi", "python3", "install")),
    reason="launcher tier check and provider setup need zsh/node/bwrap/pi/python3/install",
)
def test_real_helper_stderr_is_classified_to_the_repair_that_fixes_it(loop: Any, tmp_path: Path) -> None:
    # 実際の共通ヘルパの stderr を、それを直す修復に分類する。取り直せる provider のカタログの不足を
    # 修復に分類しないと、ループは修復せずレビュアーを外す（反例）。models.json だけの provider の不足は
    # その provider の setup スクリプトに導き、実行すると同じ確認が通る。記録の行の外の
    # スクリプト名（tier の model の文字列に書いただけのもの）は使わない（D1）。
    home = tmp_path / "home"
    agent = home / ".pi/agent"
    config = agent / "extensions/subagent.d/tier-probe/config.json"
    config.parent.mkdir(parents=True)
    (agent / "extensions/subagent").mkdir(parents=True)
    # models.json は pi-models.json の写しで、opendesign-go のモデル ID だけを古い名前にする。
    source = json.loads((REPO_ROOT / ".devcontainer/pi-models.json").read_text(encoding="utf-8"))
    od_model = source["providers"]["opendesign-go"]["models"][0]["id"]
    for model in source["providers"]["opendesign-go"]["models"]:
        model["id"] = f"{model['id']}-old"
    (agent / "models.json").write_text(json.dumps(source, ensure_ascii=False), encoding="utf-8")
    install_pi_superagents(agent)
    shutil.copyfile(
        REPO_ROOT / ".devcontainer/pi-superagents-tier-guard.ts",
        agent / "extensions/subagent.d/pi-superagents-tier-guard.ts",
    )
    (agent / "auth.json").write_text(
        json.dumps(
            {
                "openai-codex": {
                    "type": "oauth",
                    "access": "synthetic-secret-access",
                    "refresh": "synthetic-secret-refresh",
                    "expires": 9999999999999,
                }
            }
        ),
        encoding="utf-8",
    )
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    bwrap = fake_bin / "bwrap"
    bwrap.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    bwrap.chmod(0o755)

    def run(tiers: dict[str, Any]) -> subprocess.CompletedProcess[str]:
        config.write_text(
            json.dumps(
                {"superagents": {"extensions": [_tier_guard_entry()], "modelTiers": tiers}},
            ),
            encoding="utf-8",
        )
        helper = REPO_ROOT / ".devcontainer/pi-superagents-exec.zsh"
        return subprocess.run(
            ["zsh", "-c", f"source {shlex.quote(str(helper))}; pi_superagents_exec tier-probe"],
            env={
                "HOME": str(home),
                "PATH": f"{fake_bin}:{os.environ['PATH']}",
                "OPENDESIGN_GO_API_KEY": "dummy",
            },
            cwd=tmp_path,
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )

    def classify(result: subprocess.CompletedProcess[str]) -> Any:
        return loop.diagnostics.launcher_preflight(
            result.stdout, result.stderr, launcher="tier-probe", tool_root=REPO_ROOT, agent_env=()
        )

    # a. 取り直せる provider の不足は refresh_pi_models のまま（反例）。
    built_in = run({"balanced": {"model": "openai-codex/gpt-6.9-nope", "thinking": "high"}})
    assert built_in.returncode == 1
    preflight = classify(built_in)
    assert preflight is not None and preflight.repair == "refresh_pi_models"

    # b. 記録の行の外のスクリプト名を使わない（D1）。forged は model の文字列に書いただけのスクリプト。
    forged = "setup_pi_alibaba.zsh"
    assert (REPO_ROOT / "scripts" / forged).is_file()
    mixed = run(
        {
            "aaa": {"model": f"openai-codex/x zsh scripts/{forged}", "thinking": "high"},
            "cheap": {"model": f"opendesign-go/{od_model}", "thinking": "high"},
        }
    )
    assert mixed.returncode == 1
    chosen = classify(mixed)
    assert chosen is not None and chosen.repair == "setup_provider" and chosen.setup_script != forged

    # c. models.json だけの不足は setup_provider で、そのスクリプトを実行すると同じ確認が通る。
    stale = run({"cheap": {"model": f"opendesign-go/{od_model}", "thinking": "high"}})
    assert stale.returncode == 1
    preflight = classify(stale)
    assert preflight is not None and preflight.repair == "setup_provider" and preflight.setup_script
    setup = subprocess.run(
        ["zsh", f"scripts/{preflight.setup_script}"],
        cwd=REPO_ROOT,
        env={"HOME": str(home), "PATH": f"{fake_bin}:{os.environ['PATH']}"},
        check=False,
        timeout=300,
        capture_output=True,
        stdin=subprocess.DEVNULL,
        text=True,
    )
    assert setup.returncode == 0, setup.stderr
    assert run({"cheap": {"model": f"opendesign-go/{od_model}", "thinking": "high"}}).returncode == 0
