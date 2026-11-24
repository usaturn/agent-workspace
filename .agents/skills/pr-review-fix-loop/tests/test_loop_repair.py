"""起動前の設定不足の修復と、修復したレビュアーの 1 回だけの再実行を確かめる。

修復のコマンドと probe は monkeypatch で差し替え、どこをどの環境で起動したかだけを記録する。レビュアーは
conftest の偽の CLI、PR は bare remote と偽の gh で動かす。
"""

from __future__ import annotations

import json
import os
import shlex
import shutil
import signal
import subprocess
import time
from collections.abc import Callable, Mapping, Sequence
from contextlib import suppress
from pathlib import Path
from typing import Any

import pytest

from tools.test_support.pi import install_pi_superagents

pytest_plugins = ("tools.test_support.plugin",)
pytestmark = pytest.mark.usefixtures("outside_runner")

TIER_FAILURE = {
    "stdout": "",
    "stderr": "[fake-alpha] tier 設定を読めないか、tier のモデルを確かめる拡張を読み込みません\n",
    "exit": 1,
}
EXTENSION_FAILURE = {
    "stdout": "",
    "stderr": "[fake-alpha] 子 Pi 用の拡張を読み込めません: pi-opendesign-go-reasoning\n",
    "exit": 1,
}
CREDENTIAL_FAILURE = {
    "stdout": "",
    "stderr": "[fake-alpha] DUMMY_API_KEY を設定してください。\n",
    "exit": 1,
}
CATALOG_FAILURE = {
    "stdout": "",
    "stderr": "[fake-alpha] ERROR: pi-superagents の子 Pi が tier のモデルを使えません。\n"
    '    provider "openai-codex" にモデル "gpt-6.9-nope" がありません（Pi の同梱のカタログにも、'
    "保存済みのカタログ（models-store.json）にも、models.json にもありません）。\n",
    "exit": 1,
}
SETUP_PROVIDER_FAILURE = {
    "stdout": "",
    "stderr": "[fake-alpha] ERROR: pi-superagents の子 Pi が tier のモデルを使えません。\n"
    "    setup スクリプト: zsh scripts/setup_pi_opendesign_go.zsh\n",
    "exit": 1,
}


def read(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def started_cycle(loop: Any, env: Any) -> Path:
    run_dir = Path(env.start()["run_dir"])
    loop.cycle_begin(run_dir, github=env.github)
    return run_dir


@pytest.mark.skipif(
    not all(shutil.which(command) for command in ("zsh", "node", "bwrap", "pi")),
    reason="piodg needs zsh/node/bwrap/pi",
)
def test_old_piodg_tier_config_is_repaired_and_the_reviewer_is_rerun(
    loop: Any, env: Any, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    repo_root = Path(__file__).resolve().parents[4]
    piodg = repo_root / ".devcontainer/piodg"
    home = tmp_path / "home"
    agent = home / ".pi/agent"
    tier_config = agent / "extensions/subagent.d/piodg/config.json"
    tier_config.parent.mkdir(parents=True)
    provider = json.loads((repo_root / ".devcontainer/pi-models.json").read_text(encoding="utf-8"))["providers"][
        "opendesign-go"
    ]
    (agent / "models.json").write_text(
        json.dumps({"providers": {"opendesign-go": provider}}, ensure_ascii=False), encoding="utf-8"
    )
    tier_config.write_text(
        json.dumps(
            {"superagents": {"extensions": ["~/.pi/agent/extensions/subagent.d/pi-superagents-tier-guard.ts"]}}
        ),
        encoding="utf-8",
    )
    install_pi_superagents(agent)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("OPENDESIGN_GO_API_KEY", "dummy")
    actual = subprocess.run(
        ["zsh", str(piodg), "-p", "ok"],
        env={**os.environ, "HOME": str(home), "OPENDESIGN_GO_API_KEY": "dummy"},
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )

    env.template.write_text(
        env.template.read_text(encoding="utf-8").replace(
            'command = ["fake-alpha"]',
            f'command = [{json.dumps(str(piodg))}]\nenv = ["HOME", "PATH", "OPENDESIGN_GO_API_KEY"]',
        ),
        encoding="utf-8",
    )
    run_dir = Path(env.start()["run_dir"])
    run = loop.load_run(run_dir)
    run.tool_root = str(repo_root)
    run.tool_commit = loop.git_output(repo_root, "rev-parse", "HEAD")
    loop.save_run(run_dir, run)
    loop.cycle_begin(run_dir, github=env.github)

    adapter = env.reviewers(
        {
            "alpha": [
                {"stdout": actual.stdout, "stderr": actual.stderr, "exit": actual.returncode},
                "success",
            ],
            "beta": "success",
        }
    )
    first = loop.review(run_dir, github=env.github, adapter_loader=adapter, tmp_root=env.tmp_root)
    assert first["next"][-3:] == ["repair", "--run", str(run_dir)]

    result = loop.repair(run_dir)
    saved = read(run_dir / "run.json")
    assert [record["repair"] for record in saved["repairs"]] == [
        "setup_pi_superagents",
        "install_opendesign_go_reasoning",
    ]
    assert saved["repairs"][0]["rewrote_all_tiers"] is True
    assert result["next"][-3:] == ["review", "--run", str(run_dir)]

    second = loop.review(run_dir, github=env.github, adapter_loader=adapter, tmp_root=env.tmp_root)
    assert "alpha" in [item["agent"] for item in second["accepted"]]
    assert second["next"][-3:] == ["cycle-end", "--run", str(run_dir)]


def test_failed_repair_command_skips_probe_and_rerun(loop: Any, env: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    run_dir = started_cycle(loop, env)
    adapter = env.reviewers({"alpha": TIER_FAILURE, "beta": "success"})
    first = loop.review(run_dir, github=env.github, adapter_loader=adapter, tmp_root=env.tmp_root)
    assert first["next"][-3:] == ["repair", "--run", str(run_dir)]

    commands: list[list[str]] = []
    probes: list[list[str]] = []

    def failed_command(
        argv: Sequence[str], *, cwd: Path, env: Mapping[str, str], timeout: float, on_start: Callable[[int], None]
    ) -> tuple[int | None, str]:
        commands.append(list(argv))
        return 1, ""

    def unexpected_probe(
        argv: Sequence[str], *, env: Mapping[str, str], timeout: float, on_start: Callable[[int], None]
    ) -> tuple[int | None, str, str]:
        probes.append(list(argv))
        return 0, "", ""

    monkeypatch.setattr(loop, "run_repair_command", failed_command)
    monkeypatch.setattr(loop, "probe_launcher", unexpected_probe)

    result = loop.repair(run_dir, github=env.github)

    assert commands
    assert probes == []
    assert sorted(adapter.launched) == ["alpha", "beta"]
    assert result["next"][-3:] == ["cycle-end", "--run", str(run_dir)]
    cycle = loop.load_cycles(run_dir)[-1]
    assert [(entry.actual_agent, entry.verdict) for entry in cycle.review.reviewers] == [
        ("alpha", "rejected"),
        ("beta", "accepted"),
    ]
    assert cycle.review.repair is not None and cycle.review.repair.state == "done"


def test_repair_does_not_plan_when_the_pr_head_moved_during_the_repair(
    loop: Any, env: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    run_dir = started_cycle(loop, env)
    adapter = env.reviewers({"alpha": TIER_FAILURE, "beta": "success"})
    first = loop.review(run_dir, github=env.github, adapter_loader=adapter, tmp_root=env.tmp_root)
    assert first["next"][-3:] == ["repair", "--run", str(run_dir)]
    loop_env = env

    def failed_command_while_the_head_moves(
        argv: Sequence[str], *, cwd: Path, env: Mapping[str, str], timeout: float, on_start: Callable[[int], None]
    ) -> tuple[int | None, str]:
        # 修復のコマンドの実行中に、別の作業が PR の HEAD を進める
        loop_env.push("修復の間に HEAD が動いた")
        return 1, ""

    monkeypatch.setattr(loop, "run_repair_command", failed_command_while_the_head_moves)

    with pytest.raises(loop.LoopError) as stopped:
        loop.repair(run_dir, github=env.github)

    assert (stopped.value.code, stopped.value.stage) == (4, "head_moved")
    cycle = read(run_dir / "cycle-1.json")
    assert cycle["state"] == "reviewing"
    assert cycle["review"]["repair"]["state"] == "pending"


def test_probe_uses_the_agent_environment_like_the_runner(
    loop: Any, env: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("ALLOWED_PROVIDER_KEY", raising=False)
    home = env.root / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    (home / ".zshrc").write_text("export ALLOWED_PROVIDER_KEY=dummy-allowed\n", encoding="utf-8")
    monkeypatch.setenv("UNRELATED_PROVIDER_TOKEN", "dummy-unrelated")
    env.template.write_text(
        env.template.read_text(encoding="utf-8").replace(
            '[agents.alpha]\nruntime = "pi"',
            '[agents.alpha]\nruntime = "pi"\nenv = ["ALLOWED_PROVIDER_KEY"]',
        ),
        encoding="utf-8",
    )
    run_dir = started_cycle(loop, env)
    adapter = env.reviewers({"alpha": TIER_FAILURE, "beta": "success"})
    first = loop.review(run_dir, github=env.github, adapter_loader=adapter, tmp_root=env.tmp_root)
    assert first["next"][-3:] == ["repair", "--run", str(run_dir)]

    commands: list[list[str]] = []
    probes: list[dict[str, str]] = []

    def repaired(
        argv: Sequence[str], *, cwd: Path, env: Mapping[str, str], timeout: float, on_start: Callable[[int], None]
    ) -> tuple[int | None, str]:
        commands.append(list(argv))
        return 0, ""

    def probe(
        argv: Sequence[str], *, env: Mapping[str, str], timeout: float, on_start: Callable[[int], None]
    ) -> tuple[int | None, str, str]:
        probes.append(dict(env))
        return 0, "", ""

    monkeypatch.setattr(loop, "run_repair_command", repaired)
    monkeypatch.setattr(loop, "probe_launcher", probe)

    loop.repair(run_dir)

    assert commands
    assert probes
    forwarded = probes[0]
    assert forwarded.get("ALLOWED_PROVIDER_KEY") == "dummy-allowed"
    assert "UNRELATED_PROVIDER_TOKEN" not in forwarded


def test_catalog_refresh_does_not_inherit_the_controllers_agent_dir(
    loop: Any, env: Any, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    home = tmp_path / "home"
    env.template.write_text(
        env.template.read_text(encoding="utf-8").replace(
            '[agents.alpha]\nruntime = "pi"',
            '[agents.alpha]\nruntime = "pi"\nenv = ["HOME", "PATH"]',
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("PI_CODING_AGENT_DIR", str(tmp_path / "controller-agent"))
    run_dir = started_cycle(loop, env)
    adapter = env.reviewers({"alpha": CATALOG_FAILURE, "beta": "success"})
    first = loop.review(run_dir, github=env.github, adapter_loader=adapter, tmp_root=env.tmp_root)
    assert first["next"][-3:] == ["repair", "--run", str(run_dir)]

    commands: list[dict[str, str]] = []

    def repaired(
        argv: Sequence[str], *, cwd: Path, env: Mapping[str, str], timeout: float, on_start: Callable[[int], None]
    ) -> tuple[int | None, str]:
        commands.append(dict(env))
        return 0, ""

    def probe(
        argv: Sequence[str], *, env: Mapping[str, str], timeout: float, on_start: Callable[[int], None]
    ) -> tuple[int | None, str, str]:
        return 0, "", ""

    monkeypatch.setattr(loop, "run_repair_command", repaired)
    monkeypatch.setattr(loop, "probe_launcher", probe)

    loop.repair(run_dir)

    assert len(commands) == 1
    assert "PI_CODING_AGENT_DIR" not in commands[0]
    assert commands[0].get("HOME") == str(home)


def test_setup_provider_writes_the_checked_agent_dir_even_with_a_tilde_value(
    loop: Any, env: Any, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    home = tmp_path / "home"
    tool_root = env.parent
    setup = tool_root / "scripts" / "setup_pi_opendesign_go.zsh"
    setup.parent.mkdir(parents=True, exist_ok=True)
    setup.write_text("", encoding="utf-8")
    env.template.write_text(
        env.template.read_text(encoding="utf-8").replace(
            '[agents.alpha]\nruntime = "pi"',
            '[agents.alpha]\nruntime = "pi"\nenv = ["HOME", "PATH", "PI_CODING_AGENT_DIR"]',
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("PI_CODING_AGENT_DIR", "~/.pi/agent")
    run_dir = started_cycle(loop, env)
    adapter = env.reviewers({"alpha": SETUP_PROVIDER_FAILURE, "beta": "success"})
    first = loop.review(run_dir, github=env.github, adapter_loader=adapter, tmp_root=env.tmp_root)
    assert first["next"][-3:] == ["repair", "--run", str(run_dir)]

    def repaired(
        argv: Sequence[str], *, cwd: Path, env: Mapping[str, str], timeout: float, on_start: Callable[[int], None]
    ) -> tuple[int | None, str]:
        # Command Code の setup を模す: PI_CODING_AGENT_DIR を展開せず cwd から解決したディレクトリに書く
        directory = cwd / env["PI_CODING_AGENT_DIR"]
        directory.mkdir(parents=True, exist_ok=True)
        (directory / "models.json").write_text("{}\n", encoding="utf-8")
        return 0, ""

    def probe(
        argv: Sequence[str], *, env: Mapping[str, str], timeout: float, on_start: Callable[[int], None]
    ) -> tuple[int | None, str, str]:
        return 0, "", ""

    monkeypatch.setattr(loop, "run_repair_command", repaired)
    monkeypatch.setattr(loop, "probe_launcher", probe)

    loop.repair(run_dir)

    assert (home / ".pi/agent/models.json").is_file()
    assert not (tool_root / "~").exists()


def test_repaired_reviewer_is_not_repaired_again_in_the_run(
    loop: Any, env: Any, kit: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    run_dir = started_cycle(loop, env)
    adapter = env.reviewers({"alpha": [TIER_FAILURE, "failed"], "beta": ["failed", "success"]})
    first = loop.review(run_dir, github=env.github, adapter_loader=adapter, tmp_root=env.tmp_root)
    assert first["next"][-3:] == ["repair", "--run", str(run_dir)]

    commands: list[list[str]] = []
    probes: list[list[str]] = []

    def repaired(
        argv: Sequence[str], *, cwd: Path, env: Mapping[str, str], timeout: float, on_start: Callable[[int], None]
    ) -> tuple[int | None, str]:
        commands.append(list(argv))
        return 0, ""

    def probe(
        argv: Sequence[str], *, env: Mapping[str, str], timeout: float, on_start: Callable[[int], None]
    ) -> tuple[int | None, str, str]:
        probes.append(list(argv))
        return 0, "", ""

    monkeypatch.setattr(loop, "run_repair_command", repaired)
    monkeypatch.setattr(loop, "probe_launcher", probe)

    after_repair = loop.repair(run_dir)
    assert commands and probes
    # payload で却下された beta の既存の再実行と、修復した alpha の再実行が同じ batch に入る
    assert sorted(after_repair["rerun"]["agents"]) == ["alpha", "beta"]

    reviewed = loop.review(run_dir, github=env.github, adapter_loader=adapter, tmp_root=env.tmp_root)
    assert reviewed["next"][-3:] == ["cycle-end", "--run", str(run_dir)]

    head1 = first["head"]
    head2 = env.push("cycle 2")
    env.gh.post_record(
        kit.round_record(
            1,
            head1,
            "fixes_pushed",
            [kit.decision(f"alpha-model#H-1@{head1[:12]}", "fix", "new")],
            commit=head2,
        )
    )
    assert loop.cycle_end(run_dir, github=env.github, pushed_sha=head2)["next"][-3:] == [
        "cycle-begin",
        "--run",
        str(run_dir),
    ]
    second_begin = loop.cycle_begin(run_dir, github=env.github)
    assert second_begin["head"] == head2

    adapter2 = env.reviewers({"alpha": EXTENSION_FAILURE, "beta": "success"})
    second_review = loop.review(run_dir, github=env.github, adapter_loader=adapter2, tmp_root=env.tmp_root)

    # 別の鍵の不足でも、この run で修復済みの alpha は再度修復しない
    assert second_review["next"][-3:] == ["cycle-end", "--run", str(run_dir)]
    assert read(run_dir / "run.json")["repaired_agents"] == ["alpha"]


def test_started_repair_without_result_is_not_run_again(loop: Any, env: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    run_dir = started_cycle(loop, env)
    adapter = env.reviewers({"alpha": TIER_FAILURE, "beta": "success"})
    first = loop.review(run_dir, github=env.github, adapter_loader=adapter, tmp_root=env.tmp_root)
    assert first["next"][-3:] == ["repair", "--run", str(run_dir)]

    run = loop.load_run(run_dir)
    run.repairs.append(
        loop.RepairRecord(
            cycle=1,
            repair="setup_pi_superagents",
            setup_script=None,
            missing_env=None,
            agent="alpha",
            state="started",
            exit_code=None,
            started_at=loop.now(),
            ended_at=None,
            seconds=None,
            tool_commit=run.tool_commit,
            rewrote_all_tiers=False,
            next_action=None,
        )
    )
    loop.save_run(run_dir, run)

    commands: list[list[str]] = []

    def command(
        argv: Sequence[str], *, cwd: Path, env: Mapping[str, str], timeout: float, on_start: Callable[[int], None]
    ) -> tuple[int | None, str]:
        commands.append(list(argv))
        return 0, ""

    monkeypatch.setattr(loop, "run_repair_command", command)

    with pytest.raises(loop.LoopError) as error:
        loop.repair(run_dir)

    assert (error.value.code, error.value.stage) == (3, "interrupted_repair")
    assert commands == []


def test_recover_requires_stop_confirmation_for_a_started_repair(loop: Any, env: Any) -> None:
    run_dir = started_cycle(loop, env)
    adapter = env.reviewers({"alpha": TIER_FAILURE, "beta": "success"})
    first = loop.review(run_dir, github=env.github, adapter_loader=adapter, tmp_root=env.tmp_root)
    assert first["next"][-3:] == ["repair", "--run", str(run_dir)]

    run = loop.load_run(run_dir)
    run.repairs.append(
        loop.RepairRecord(
            cycle=1,
            repair="setup_pi_superagents",
            setup_script=None,
            missing_env=None,
            agent="alpha",
            state="started",
            exit_code=None,
            started_at=loop.now(),
            ended_at=None,
            seconds=None,
            tool_commit=run.tool_commit,
            rewrote_all_tiers=False,
            next_action=None,
        )
    )
    loop.save_run(run_dir, run)

    with pytest.raises(loop.LoopError) as error:
        loop.recover(run_dir)

    assert (error.value.code, error.value.stage) == (3, "interrupted_repair")
    assert error.value.next_command[-3:] == ["recover", "--run", str(run_dir)]
    assert error.value.requires_input
    assert (env.review_dir / "loop/lock.json").exists()
    assert read(run_dir / "run.json")["state"] != "abandoned"

    recovered = loop.recover(run_dir, operator_confirmed_stopped="修復のプロセスが無いことを ps で確かめた")

    assert recovered["lock_released"] is True
    saved = read(run_dir / "run.json")
    assert saved["state"] == "abandoned"
    assert any("修復のプロセスが無いことを ps で確かめた" in note for note in saved["notes"])


def test_interrupted_probe_reports_its_process_group_from_every_entry(
    loop: Any, env: Any, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    env.template.write_text(
        env.template.read_text(encoding="utf-8").replace(
            '[agents.beta]\nruntime = "claude-code"', '[agents.beta]\nruntime = "pi"'
        ),
        encoding="utf-8",
    )
    run_dir = started_cycle(loop, env)
    beta_failure = {**TIER_FAILURE, "stderr": str(TIER_FAILURE["stderr"]).replace("fake-alpha", "fake-beta")}
    adapter = env.reviewers({"alpha": TIER_FAILURE, "beta": beta_failure})
    loop.review(run_dir, github=env.github, adapter_loader=adapter, tmp_root=env.tmp_root)

    marker = tmp_path / "probe-pid"
    child_pid: int | None = None
    real_probe = loop.probe_launcher

    def repaired(
        argv: Sequence[str],
        *,
        cwd: Path,
        env: Mapping[str, str],
        timeout: float,
        on_start: Callable[[int], None] | None = None,
    ) -> tuple[int | None, str]:
        return 0, ""

    def probe(
        argv: Sequence[str], *, env: Mapping[str, str], timeout: float, on_start: Callable[[int], None] | None = None
    ) -> tuple[int | None, str, str]:
        if argv[0] != "fake-beta":
            return 0, "", ""
        assert on_start is not None

        def interrupt_after_start(pid: int) -> None:
            nonlocal child_pid
            child_pid = pid
            on_start(pid)
            deadline = time.monotonic() + 5
            while not (marker.exists() and marker.stat().st_size):
                assert time.monotonic() < deadline, "probe did not write its PID"
                time.sleep(0.01)
            raise SystemExit(143)

        return real_probe(
            ["bash", "-c", 'echo "$$" > "$1"; exec sleep 30', "probe", str(marker)],
            env=env,
            timeout=timeout,
            on_start=interrupt_after_start,
        )

    monkeypatch.setattr(loop, "run_repair_command", repaired)
    monkeypatch.setattr(loop, "probe_launcher", probe)

    try:
        with pytest.raises(SystemExit):
            loop.repair(run_dir, github=env.github)

        expected_group = int(marker.read_text(encoding="utf-8"))
        capsys.readouterr()
        diagnostic = None
        for entry in ("recover", "review", "repair", "finish"):
            args = [entry, "--run", str(run_dir)]
            if entry == "finish":
                args.extend(["--abort", "environment: 修復中に probe が中断された"])
            assert loop.main(args) == 3, entry
            result = json.loads(capsys.readouterr().out.splitlines()[-1])
            assert result["stage"] == "interrupted_repair", entry
            (item,) = [err for err in result["rejection"]["errors"] if err.get("process") == "probe"]
            if diagnostic is None:
                assert (item["agent"], item.get("process_group")) == ("beta", expected_group)
                diagnostic = item
            else:
                assert item == diagnostic, entry
            assert (env.review_dir / "loop/lock.json").exists(), entry
        (repair,) = read(run_dir / "run.json")["repairs"]
        assert (repair["state"], repair["exit_code"]) == ("succeeded", 0)
    finally:
        if child_pid is not None:
            # bash は sleep に置き換わるので、自分の子が未回収の間だけグループを止めればよい。
            with suppress(ChildProcessError):
                if os.waitid(os.P_PID, child_pid, os.WEXITED | os.WNOHANG | os.WNOWAIT) is None:
                    with suppress(ProcessLookupError):
                        os.killpg(child_pid, signal.SIGKILL)
                os.waitpid(child_pid, 0)


def test_forwarded_env_reaches_the_reviewer_in_the_next_cycle(
    loop: Any, env: Any, kit: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("DUMMY_API_KEY", raising=False)
    monkeypatch.delenv("RETIRED_KEYS_ENV_ONLY", raising=False)
    monkeypatch.delenv("AGENT_RUNNER_CONFIG", raising=False)
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    home = env.root / "home"
    (home / ".config/agent-runner").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))
    (home / ".zshrc").write_text("export DUMMY_API_KEY=dummy-value\n", encoding="utf-8")
    (home / ".config/agent-runner/keys.env").write_text(
        "export RETIRED_KEYS_ENV_ONLY=dummy-retired\n", encoding="utf-8"
    )
    env.template.write_text(
        env.template.read_text(encoding="utf-8").replace(
            '[agents.alpha]\nruntime = "pi"',
            '[agents.alpha]\nruntime = "pi"\nenv = ["RETIRED_KEYS_ENV_ONLY"]',
        ),
        encoding="utf-8",
    )
    run_dir = started_cycle(loop, env)
    adapter = env.reviewers({"alpha": [CREDENTIAL_FAILURE, "success"], "beta": "success"})
    first = loop.review(run_dir, github=env.github, adapter_loader=adapter, tmp_root=env.tmp_root)
    assert first["next"][-3:] == ["repair", "--run", str(run_dir)]

    commands: list[list[str]] = []
    probes: list[list[str]] = []

    def command(
        argv: Sequence[str], *, cwd: Path, env: Mapping[str, str], timeout: float, on_start: Callable[[int], None]
    ) -> tuple[int | None, str]:
        commands.append(list(argv))
        return 0, ""

    def probe(
        argv: Sequence[str], *, env: Mapping[str, str], timeout: float, on_start: Callable[[int], None]
    ) -> tuple[int | None, str, str]:
        probes.append(list(argv))
        return 0, "", ""

    monkeypatch.setattr(loop, "run_repair_command", command)
    monkeypatch.setattr(loop, "probe_launcher", probe)

    repaired = loop.repair(run_dir)
    assert commands == [] and probes == []
    assert repaired["next"][-3:] == ["review", "--run", str(run_dir)]
    assert "DUMMY_API_KEY" in loop.load_run(run_dir).env_overrides["alpha"]

    reviewed = loop.review(run_dir, github=env.github, adapter_loader=adapter, tmp_root=env.tmp_root)
    assert reviewed["next"][-3:] == ["cycle-end", "--run", str(run_dir)]
    # 修復後の再実行（alpha の 2 回目の起動）に、読み元から補った値が渡り、keys.env の値は渡らない
    assert adapter.environments[("alpha", 2)]["DUMMY_API_KEY"] == "dummy-value"
    assert "RETIRED_KEYS_ENV_ONLY" not in adapter.environments[("alpha", 2)]

    head1 = first["head"]
    head2 = env.push("cycle 2")
    env.gh.post_record(
        kit.round_record(
            1,
            head1,
            "fixes_pushed",
            [kit.decision(f"alpha-model#H-1@{head1[:12]}", "fix", "new")],
            commit=head2,
        )
    )
    loop.cycle_end(run_dir, github=env.github, pushed_sha=head2)
    loop.cycle_begin(run_dir, github=env.github)
    adapter2 = env.reviewers({"alpha": "success", "beta": "success"})
    loop.review(run_dir, github=env.github, adapter_loader=adapter2, tmp_root=env.tmp_root)
    # 転送の上書きは run 全体に効き、次のサイクルの初回 batch にも渡る
    assert adapter2.environments[("alpha", 1)]["DUMMY_API_KEY"] == "dummy-value"


def test_resumed_repair_reruns_the_reviewer_whose_forwarded_env_was_saved_before_the_stop(
    loop: Any, env: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("DUMMY_API_KEY", raising=False)
    home = env.root / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    (home / ".zshrc").write_text("export DUMMY_API_KEY=dummy-value\n", encoding="utf-8")
    run_dir = started_cycle(loop, env)
    adapter = env.reviewers({"alpha": [CREDENTIAL_FAILURE, "success"], "beta": "success"})
    first = loop.review(run_dir, github=env.github, adapter_loader=adapter, tmp_root=env.tmp_root)
    assert first["next"][-3:] == ["repair", "--run", str(run_dir)]

    class Stopped(Exception):
        pass

    def stop(*_: object) -> None:
        raise Stopped

    # forward_env の結果（repairs・env_overrides）を run.json に保存した後、対象の状態を cycle に保存する前に止める
    save_cycle = loop.save_cycle
    monkeypatch.setattr(loop, "save_cycle", stop)
    with pytest.raises(Stopped):
        loop.repair(run_dir)
    monkeypatch.setattr(loop, "save_cycle", save_cycle)
    assert [record.state for record in loop.load_run(run_dir).repairs] == ["succeeded"]

    resumed = loop.repair(run_dir)

    assert resumed["next"][-3:] == ["review", "--run", str(run_dir)]
    reviewed = loop.review(run_dir, github=env.github, adapter_loader=adapter, tmp_root=env.tmp_root)
    assert "alpha" in [item["agent"] for item in reviewed["accepted"]]


def test_timed_out_repair_command_stops_grandchildren_before_returning(loop: Any, tmp_path: Path) -> None:
    marker = tmp_path / "marker"
    started = time.monotonic()

    result = loop.run_repair_command(
        ["bash", "-c", f"(sleep 3; touch {shlex.quote(str(marker))}) & wait"],
        cwd=tmp_path,
        env=os.environ,
        timeout=1,
    )

    assert result == (None, "")
    time.sleep(max(0.0, started + 4.5 - time.monotonic()))
    assert not marker.exists()
