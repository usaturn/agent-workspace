"""#1088: --repair-opendesign-go-reasoning は推論拡張の不足を起動前に直し、直らなければ子 Pi を起動しない。

このオプションを使うランチャーはなくなったため（#1591）、piodg の設定を修復元にした
試験用ランチャーで確かめる。実際の piodg は自前の事前確認で起動を止める。
"""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from tools.test_support.pi import install_pi_superagents, serve_fake_openai_providers

ROOT = Path(__file__).resolve().parents[3]
DEVCONTAINER = ROOT / ".devcontainer"
HELPER = DEVCONTAINER / "pi-superagents-exec.zsh"
EXTENSION = DEVCONTAINER / "pi-opendesign-go-reasoning.ts"
SETUP_EXTENSION = "setup_pi_opendesign_go.zsh"
SETUP_TIERS = "setup_pi_superagents.zsh"
PROVIDER = "opendesign-go"
PROMPT = "日本語の依頼です。\n2 行目も渡してください。\n"
THOUGHT = "合成の思考\n続き"


def _read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _write_json(path: Path, data: dict[str, Any]) -> None:
    path.write_text(json.dumps(data), encoding="utf-8")


@dataclass(frozen=True)
class Sandbox:
    home: Path
    cwd: Path
    bin_dir: Path

    @property
    def local_bin(self) -> Path:
        return self.home / ".local/bin"

    @property
    def agent_dir(self) -> Path:
        return self.home / ".pi/agent"

    @property
    def probe(self) -> Path:
        return self.local_bin / "reasoning-repair-probe"

    def config(self, launcher: str = "piodg") -> Path:
        return self.agent_dir / "extensions/subagent.d" / launcher / "config.json"

    @property
    def models(self) -> Path:
        return self.agent_dir / "models.json"

    @property
    def bwrap_calls(self) -> list[dict[str, Any]]:
        log = self.bin_dir / "bwrap.jsonl"
        return [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()] if log.exists() else []

    @property
    def stub_log(self) -> Path:
        return self.bin_dir / "setup.calls"

    @property
    def stub_calls(self) -> list[str]:
        return self.stub_log.read_text(encoding="utf-8").splitlines() if self.stub_log.exists() else []

    def run(self, args: list[str], *, stdin: str = "", stub_setup: bool = False) -> subprocess.CompletedProcess[str]:
        env = {
            "HOME": str(self.home),
            "PATH": f"{self.bin_dir}:{os.environ['PATH']}",
            "PI_OFFLINE": "1",
            "PI_SKIP_VERSION_CHECK": "1",
            "PI_TELEMETRY": "0",
            "OPENDESIGN_GO_API_KEY": "synthetic-secret",
        }
        if stub_setup:
            env.update(STUB_CALLS=str(self.stub_log), TMPDIR=str(self.bin_dir.parent))
        return subprocess.run(
            args,
            cwd=self.cwd,
            env=env,
            input=stdin,
            capture_output=True,
            encoding="utf-8",
            timeout=120,
            check=False,
        )

    def run_probe(self, *, stdin: str = "", stub_setup: bool = False) -> subprocess.CompletedProcess[str]:
        return self.run(
            [str(self.probe), "--print", "--mode", "json", "--no-session"],
            stdin=stdin,
            stub_setup=stub_setup,
        )


@pytest.fixture
def sandbox(tmp_path: Path) -> Sandbox:
    box = Sandbox(tmp_path / "home with spaces", tmp_path / "working directory", tmp_path / "bin")
    box.cwd.mkdir()
    box.bin_dir.mkdir()
    bwrap = box.bin_dir / "bwrap"
    bwrap.write_text(
        f"""#!{sys.executable}
import json, sys
from pathlib import Path
with Path(__file__).with_suffix(".jsonl").open("a", encoding="utf-8") as log:
    log.write(json.dumps(dict(argv=sys.argv[1:], stdin=sys.stdin.buffer.read().decode("utf-8"))) + "\\n")
""",
        encoding="utf-8",
    )
    bwrap.chmod(0o755)
    for script in (SETUP_TIERS, SETUP_EXTENSION):
        setup = box.run(["zsh", str(ROOT / "scripts" / script)])
        assert setup.returncode == 0, setup.stderr
    install_pi_superagents(box.agent_dir)
    _write_json(
        box.agent_dir / "auth.json",
        {
            "openai-codex": {
                "type": "oauth",
                "access": "synthetic-secret-access",
                "refresh": "synthetic-secret-refresh",
                "expires": 9999999999999,
            }
        },
    )
    box.probe.write_text(
        """#!/usr/bin/env zsh
set -euo pipefail
source "${0:A:h}/pi-superagents-exec.zsh"
pi_superagents_exec --repair-opendesign-go-reasoning piodg "$@"
""",
        encoding="utf-8",
    )
    box.probe.chmod(0o755)
    return box


def _old_config(*, include_opendesign_go: bool = True) -> dict[str, Any]:
    config = _read_json(DEVCONTAINER / "pi-superagents/piodg.json")
    settings = config["superagents"]
    settings["extensions"] = [entry for entry in settings["extensions"] if Path(entry).name != EXTENSION.name]
    # cheap を外しても、修復の対象ではない tier は残す。
    pigl_tiers = _read_json(DEVCONTAINER / "pi-superagents/pigl.json")["superagents"]["modelTiers"]
    tiers = {name: pigl_tiers[name] for name in ("balanced", "max")}
    if include_opendesign_go:
        cheap = settings["modelTiers"]["cheap"]
        provider, model = cheap["model"].split("/", 1)
        tiers["cheap"] = f"{provider.upper()}/{model}:{cheap['thinking']}"
    settings["modelTiers"] = tiers
    return config


def _break_extension(sandbox: Sandbox) -> Path:
    installed = sandbox.local_bin / EXTENSION.name
    installed.write_text("export default function () {}\n", encoding="utf-8")
    return installed


def _record_stub_repository(sandbox: Sandbox, root: Path) -> None:
    materials = root / ".devcontainer"
    shutil.copytree(DEVCONTAINER / "pi-superagents", materials / "pi-superagents")
    for path in (HELPER, EXTENSION, DEVCONTAINER / "pi-superagents-tier-guard.ts"):
        shutil.copyfile(path, materials / path.name)
    scripts = root / "scripts"
    scripts.mkdir()
    for name in (SETUP_EXTENSION, SETUP_TIERS):
        (scripts / name).write_text('print -r -- "${0:t}${*:+ $*}" >> "$STUB_CALLS"\n', encoding="utf-8")
    result = sandbox.run(
        [
            "zsh",
            "-c",
            'source "$1" && pi_superagents_write_source_record "$2"',
            "write-source-record",
            str(sandbox.local_bin / HELPER.name),
            str(root),
        ]
    )
    assert result.returncode == 0, result.stderr


# Break caught: starting child Pi without the reasoning extension, or repair consuming its prompt.
def test_old_tier_config_is_repaired_and_the_launch_continues(sandbox: Sandbox) -> None:
    _write_json(sandbox.config(), _old_config())
    result = sandbox.run_probe(stdin=PROMPT)
    assert result.returncode == 0, result.stderr
    assert len(sandbox.bwrap_calls) == 1
    assert sandbox.bwrap_calls[0]["stdin"] == PROMPT
    assert result.stdout == ""

    settings = _read_json(sandbox.config())["superagents"]
    installed = [
        sandbox.home / entry[2:] if entry.startswith("~/") else Path(entry) for entry in settings["extensions"]
    ]
    assert sandbox.local_bin / EXTENSION.name in installed
    tier = next(tier for tier in settings["modelTiers"].values() if tier["model"].startswith(f"{PROVIDER}/"))
    with serve_fake_openai_providers(THOUGHT) as fake:
        models = _read_json(sandbox.models)
        models["providers"][PROVIDER]["baseUrl"] = fake.url(PROVIDER)
        _write_json(sandbox.models, models)
        extensions = [arg for path in installed for arg in ("--extension", str(path))]
        child = sandbox.run(
            [
                "pi",
                "--no-extensions",
                *extensions,
                "--mode",
                "json",
                "-p",
                "--no-session",
                "--models",
                f"{tier['model']}:{tier['thinking']}",
                "Task: reply with ok",
            ]
        )
        assert child.returncode == 0, child.stderr
        assert len(fake.requests) >= 2
        assistants = [message for message in fake.messages[0] if message.get("role") == "assistant"]
        assert [message.get("reasoning_content") for message in assistants] == [THOUGHT]
        assert all("reasoning" not in message for message in assistants)


# Break caught: loading a broken extension silently, or resetting custom models.json settings while repairing it.
def test_broken_extension_is_replaced_without_touching_models_json(sandbox: Sandbox) -> None:
    installed = _break_extension(sandbox)
    models = _read_json(sandbox.models)
    models["providers"][PROVIDER]["baseUrl"] = "https://example.invalid/v1"
    _write_json(sandbox.models, models)
    before = sandbox.models.read_bytes()

    result = sandbox.run_probe()

    assert result.returncode == 0, result.stderr
    assert len(sandbox.bwrap_calls) == 1
    assert installed.read_bytes() == EXTENSION.read_bytes()
    assert sandbox.models.read_bytes() == before


# Break caught: starting child Pi despite missing registered repair materials (or executing setup from cwd).
def test_launch_stops_when_no_repository_can_repair(sandbox: Sandbox) -> None:
    _record_stub_repository(sandbox, sandbox.cwd)
    sandbox.run(["git", "init", "--quiet"]).check_returncode()
    (sandbox.local_bin / "pi-superagents-source.json").unlink()
    config = sandbox.config()
    _write_json(config, _old_config())
    before = config.read_bytes()

    result = sandbox.run_probe(stub_setup=True)

    assert result.returncode != 0
    assert not sandbox.bwrap_calls
    assert not sandbox.stub_calls
    assert config.read_bytes() == before


# Break caught: executing a setup script whose contents changed since the source record was written.
def test_changed_repository_is_not_run_automatically(sandbox: Sandbox, tmp_path: Path) -> None:
    source = tmp_path / "recorded source"
    _record_stub_repository(sandbox, source)
    with (source / "scripts" / SETUP_TIERS).open("a", encoding="utf-8") as script:
        script.write("# Changed after installation\n")
    _write_json(sandbox.config(), _old_config())

    result = sandbox.run_probe(stub_setup=True)

    assert result.returncode != 0
    assert not sandbox.stub_calls
    assert not sandbox.bwrap_calls


# Break caught: repeating setup indefinitely or starting child Pi even when both repairs leave the problems in place.
def test_repair_runs_at_most_once_when_it_does_not_fix(sandbox: Sandbox, tmp_path: Path) -> None:
    _record_stub_repository(sandbox, tmp_path / "recorded source")
    _write_json(sandbox.config(), _old_config())
    _break_extension(sandbox)

    result = sandbox.run_probe(stub_setup=True)

    assert result.returncode != 0
    assert sandbox.stub_calls == [f"{SETUP_EXTENSION} --extension-only", SETUP_TIERS]
    assert not sandbox.bwrap_calls


# Break caught: silently running setup and resetting tier configs when a launch does not need this repair.
@pytest.mark.parametrize("case", ["healthy", "no-opendesign-go-tier", "other-launcher"])
def test_no_setup_runs_when_nothing_needs_repair(case: str, sandbox: Sandbox, tmp_path: Path) -> None:
    _record_stub_repository(sandbox, tmp_path / "recorded source")
    if case == "other-launcher":
        launcher = "tier-probe"
        config = sandbox.config(launcher)
        config.parent.mkdir()
        _write_json(config, _old_config())
        result = sandbox.run(
            [
                "zsh",
                "-c",
                'source "$1" && pi_superagents_exec "$2"',
                "launch-probe",
                str(sandbox.local_bin / HELPER.name),
                launcher,
            ],
            stub_setup=True,
        )
    else:
        if case == "no-opendesign-go-tier":
            _write_json(sandbox.config(), _old_config(include_opendesign_go=False))
        result = sandbox.run_probe(stub_setup=True)

    assert result.returncode == 0, result.stderr
    assert not sandbox.stub_calls
    assert len(sandbox.bwrap_calls) == 1


# Break caught: a repair summary makes the PR loop run another setup or misclassify a tier preflight failure.
def test_repair_notes_do_not_change_the_loop_classification(sandbox: Sandbox, monkeypatch: pytest.MonkeyPatch) -> None:
    spec = importlib.util.spec_from_file_location(
        "reasoning_repair_loop_diagnostics", ROOT / ".agents/skills/pr-review-fix-loop/scripts/diagnostics.py"
    )
    assert spec is not None and spec.loader is not None
    diagnostics = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, diagnostics)
    spec.loader.exec_module(diagnostics)

    # 登録とファイルを両方直しても、同梱の tier は残る。provider の無い tier なら
    # モデルの確認は止まるが、修復用の setup は案内されない。
    install_pi_superagents(sandbox.agent_dir, model_tiers={"bundled-without-provider": "model-id"})
    _write_json(sandbox.config(), _old_config())
    old_config = sandbox.config().read_bytes()
    extension = _break_extension(sandbox)
    broken_extension = extension.read_bytes()

    first = sandbox.run_probe()
    assert sandbox.config().read_bytes() != old_config
    assert extension.read_bytes() != broken_extension
    second = sandbox.run_probe()

    assert first.returncode != 0 and second.returncode != 0
    assert not sandbox.bwrap_calls
    assert first.stderr != second.stderr

    def preflight(result: subprocess.CompletedProcess[str]) -> diagnostics.LauncherPreflight | None:
        return diagnostics.launcher_preflight(
            result.stdout, result.stderr, launcher="piodg", tool_root=ROOT, agent_env=["OPENDESIGN_GO_API_KEY"]
        )

    classification = preflight(second)
    assert classification is not None
    assert classification.repair is None
    assert preflight(first) == classification
