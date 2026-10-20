"""#758: ランチャーは、子 Pi が解決できない tier のモデルがあれば Pi を起動しない。

pi-superagents は tier のモデルを `--models` で子 Pi に渡す。子 Pi は資格情報のあるモデルの中から
しか探さず、見つからないと警告だけを出して別の provider のモデルで動き、成功として終わる。
共通ヘルパは起動の前に、子と同じ models.json・保存済みのカタログ・資格情報で各 tier を確かめる。

判定は実際の Pi（npm で入れた Pi）の SDK に任せる。資格情報とモデル定義は合成の値を一時 HOME に
置き、環境変数は許可したものだけを渡す（開発者の API キーで結果が変わらないようにする）。
bwrap は fake で、渡された argv を記録して終わる（Pi は起動しない）。
"""

from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import subprocess
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

import pytest

DEVCONTAINER = Path(__file__).resolve().parents[3] / ".devcontainer"
HELPER = DEVCONTAINER / "pi-superagents-exec.zsh"
CONFIG_DIR = DEVCONTAINER / "pi-superagents"
PI_MODELS = DEVCONTAINER / "pi-models.json"
LAUNCHERS = sorted(path.stem for path in CONFIG_DIR.glob("*.json"))
# ヘルパの Vertex ランチャーの一覧に無い、テスト用のランチャーの名前
PROBE = "tier-probe"

OAUTH = {
    "type": "oauth",
    "access": "synthetic-secret-access",
    "refresh": "synthetic-secret-refresh",
    "expires": 9999999999999,
}
# bash スイートの run_launcher・write_oauth_auth と同じ形の資格情報。リポジトリのランチャーが使う
# provider（OAuth は openai-codex と xai、API キーは OpenCode Go・Command Code・DeepInfra）をそろえる。
# ランチャーに新しい provider を足したら、ここにも足す。
REPOSITORY_AUTH = {"openai-codex": OAUTH, "xai": OAUTH}
REPOSITORY_KEYS = {
    "OPENCODE_API_KEY": "synthetic-secret-key",
    "COMMANDCODE_API_KEY": "synthetic-secret-key",
    "DEEPINFRA_TOKEN": "synthetic-secret-key",
}

FAKE_BWRAP = f"""#!{sys.executable}
import os, sys
args = sys.argv[1:]
if "--ro-bind-data" in args:
    with os.fdopen(int(args[args.index("--ro-bind-data") + 1])) as stream:
        stream.read()
with open(os.environ["BWRAP_LOG"], "wb") as log:
    log.write(b"\\0".join(arg.encode() for arg in ["bwrap", *args]))
"""


@dataclass(frozen=True)
class Sandbox:
    home: Path
    bin_dir: Path
    cwd: Path
    log: Path

    @property
    def agent_dir(self) -> Path:
        return self.home / ".pi/agent"


@pytest.fixture
def sandbox(tmp_path: Path) -> Sandbox:
    box = Sandbox(
        home=tmp_path / "home with spaces",
        bin_dir=tmp_path / "bin",
        cwd=tmp_path / "working directory",
        log=tmp_path / "bwrap.argv",
    )
    # ヘルパが exec の直前に作る bind 先を先に作り、副作用の比較から外す。
    (box.agent_dir / "extensions/subagent").mkdir(parents=True)
    box.bin_dir.mkdir()
    box.cwd.mkdir()
    shutil.copyfile(PI_MODELS, box.agent_dir / "models.json")
    bwrap = box.bin_dir / "bwrap"
    bwrap.write_text(FAKE_BWRAP, encoding="utf-8")
    bwrap.chmod(0o755)
    return box


def _env(sandbox: Sandbox, **extra: str) -> dict[str, str]:
    return {
        "HOME": str(sandbox.home),
        "PATH": f"{sandbox.bin_dir}:{os.environ['PATH']}",
        "BWRAP_LOG": str(sandbox.log),
        **extra,
    }


def _zsh(sandbox: Sandbox, argv: list[str], env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        argv,
        cwd=sandbox.cwd,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
        check=False,
    )


def _run_helper(
    sandbox: Sandbox, launcher: str, *args: str, env: dict[str, str] | None = None, dry_run: bool = False
) -> subprocess.CompletedProcess[str]:
    """ランチャーと同じく、ヘルパを source して pi_superagents_exec を呼ぶ。"""
    environment = _env(sandbox) if env is None else env
    if dry_run:
        environment = {**environment, "PI_SUPERAGENTS_LAUNCHER_DRY_RUN": "1"}
    script = f'source {shlex.quote(str(HELPER))}; pi_superagents_exec {shlex.quote(launcher)} "$@"'
    return _zsh(sandbox, ["zsh", "-c", script, "_", *args], environment)


def _write_tiers(sandbox: Sandbox, launcher: str, tiers: Mapping[str, object]) -> Path:
    config = sandbox.agent_dir / "extensions/subagent.d" / launcher / "config.json"
    config.parent.mkdir(parents=True, exist_ok=True)
    config.write_text(json.dumps({"superagents": {"modelTiers": tiers}}), encoding="utf-8")
    return config


def _write_auth(directory: Path, auth: Mapping[str, object]) -> Path:
    path = directory / "auth.json"
    path.write_text(json.dumps(auth), encoding="utf-8")
    return path


def _recorded(sandbox: Sandbox) -> list[str] | None:
    """fake の bwrap が受け取った argv。bwrap が起動されていなければ None。"""
    if not sandbox.log.exists():
        return None
    return sandbox.log.read_bytes().decode().split("\0")


def _env_key_provider() -> tuple[str, str, str]:
    """pi-models.json の独自の provider のうち、apiKey が環境変数を 1 つだけ参照するもの。

    (provider, 最初のモデルの ID, 環境変数名) を返す。値はリポジトリのモデル定義から導き、テストに写さない。
    """
    providers = json.loads(PI_MODELS.read_text(encoding="utf-8"))["providers"]
    for name, provider in providers.items():
        match = re.fullmatch(r"\$([A-Za-z_][A-Za-z0-9_]*)", str(provider.get("apiKey", "")))
        if "baseUrl" in provider and match and provider.get("models"):
            return name, provider["models"][0]["id"], match.group(1)
    raise AssertionError("pi-models.json has no custom provider whose apiKey is one environment variable")


def _repository_tier_model(provider: str) -> str:
    """リポジトリの tier 設定から、指定した provider のモデルを 1 つ選ぶ（モデル名はテストに写さない）。"""
    for config in sorted(CONFIG_DIR.glob("*.json")):
        for tier in json.loads(config.read_text(encoding="utf-8"))["superagents"]["modelTiers"].values():
            if tier["model"].partition("/")[0] == provider:
                return tier["model"]
    raise AssertionError(f"no repository tier uses {provider}")


def _vertex_launchers() -> list[str]:
    """ヘルパの pi_google_vertex_models が Vertex と判定するランチャー（一覧はヘルパから導く）。"""
    script = (
        f"source {shlex.quote(str(HELPER))}; typeset -a reply; "
        'for launcher in "$@"; do pi_google_vertex_models "$launcher" && print -r -- "$launcher"; done; true'
    )
    result = subprocess.run(
        ["zsh", "-c", script, "_", *LAUNCHERS], capture_output=True, text=True, check=True, timeout=30
    )
    return result.stdout.split()


def _tree(root: Path) -> dict[str, tuple[int, int]]:
    """root の下の全エントリのサイズと mtime（ファイルの作成・書き換えを見つける）。"""
    return {str(path.relative_to(root)): (path.lstat().st_size, path.lstat().st_mtime_ns) for path in root.rglob("*")}


def _write_fake_pi_outside_package(sandbox: Sandbox) -> None:
    fake = sandbox.bin_dir / "pi"
    fake.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    fake.chmod(0o755)


# Break caught: launching Pi when a tier needs missing credentials, an unknown model ID,
# an unknown provider, or a malformed entry; reporting only the first failing tier.
def test_unresolvable_tiers_stop_before_pi_with_causes(sandbox: Sandbox) -> None:
    provider, model_id, variable = _env_key_provider()
    tiers: dict[str, object] = {
        "cheap": {"model": f"{provider}/{model_id}", "thinking": "high"},
        "balanced": {"model": f"{provider}/{model_id}-missing-for-test", "thinking": "high"},
        "max": {"model": "missing-provider-for-test/model", "thinking": "high"},
        "bare": "no-provider-model",
        "empty": {"thinking": "high"},
    }
    config = _write_tiers(sandbox, PROBE, tiers)
    result = _run_helper(sandbox, PROBE)
    assert result.returncode == 1, result.stderr
    assert _recorded(sandbox) is None
    assert not result.stdout
    lines = result.stderr.splitlines()
    for line in (
        f"  cheap: {provider}/{model_id}",
        f"  balanced: {provider}/{model_id}-missing-for-test",
        "  max: missing-provider-for-test/model",
        "  bare: no-provider-model",
    ):
        assert line in lines, result.stderr
    assert any(line.startswith("  empty: ") for line in lines), result.stderr
    assert str(config) in result.stderr
    # 資格情報が無い tier は、models.json の apiKey が参照する環境変数を案内する。
    assert variable in result.stderr
    # モデル ID が無い tier は、ID の確かめ方を案内する。
    assert f"pi --list-models {provider}" in result.stderr


# Break caught: rejecting a tier the child would resolve because the entry is a plain
# string, carries a thinking suffix, or differs only in case; changing the launched argv.
@pytest.mark.parametrize("form", ["object", "string", "suffix", "case"])
def test_resolvable_tier_forms_launch_with_dry_run_argv(sandbox: Sandbox, form: str) -> None:
    provider, model_id, variable = _env_key_provider()
    model = f"{provider}/{model_id}"
    tier = {
        "object": {"model": model, "thinking": "high"},
        "string": model,
        "suffix": {"model": f"{model}:high"},
        "case": {"model": model.upper(), "thinking": "high"},
    }[form]
    _write_tiers(sandbox, PROBE, {"cheap": tier})
    env = _env(sandbox, **{variable: "synthetic-secret-variable"})
    args = ("--session", "session with spaces.jsonl")
    expected = _run_helper(sandbox, PROBE, *args, env=env, dry_run=True)
    assert expected.returncode == 0, expected.stderr
    result = _run_helper(sandbox, PROBE, *args, env=env)
    assert result.returncode == 0, result.stderr
    assert _recorded(sandbox) == expected.stdout.splitlines()


# Break caught: accepting an ID that Pi would only fuzzy-match to a different model.
def test_partial_model_id_stops_although_pi_would_fuzzy_match(sandbox: Sandbox) -> None:
    provider, model_id, variable = _env_key_provider()
    partial = f"{provider}/{model_id[:-1]}"
    _write_tiers(sandbox, PROBE, {"cheap": {"model": partial, "thinking": "high"}})
    result = _run_helper(sandbox, PROBE, env=_env(sandbox, **{variable: "synthetic-secret-variable"}))
    assert result.returncode == 1, result.stderr
    assert _recorded(sandbox) is None
    assert f"  cheap: {partial}" in result.stderr.splitlines()


# Break caught: the check rejecting a repository launcher whose tier providers all have
# credentials (including the Vertex overlay and the launchers' own pre-launch checks).
@pytest.mark.parametrize("launcher", LAUNCHERS)
def test_repository_launchers_start_when_tier_providers_have_credentials(sandbox: Sandbox, launcher: str) -> None:
    config = sandbox.agent_dir / "extensions/subagent.d" / launcher / "config.json"
    config.parent.mkdir(parents=True)
    shutil.copyfile(CONFIG_DIR / f"{launcher}.json", config)
    _write_auth(sandbox.agent_dir, REPOSITORY_AUTH)
    result = _zsh(sandbox, ["zsh", str(DEVCONTAINER / launcher)], _env(sandbox, **REPOSITORY_KEYS))
    assert result.returncode == 0, result.stderr
    assert _recorded(sandbox) is not None


# Break caught: executing a stored !command key, treating a $VAR key with an empty
# variable as a credential, writing locks or catalogs, or printing a secret.
@pytest.mark.parametrize(
    ("key", "variable", "launches"),
    [("!touch {marker}", None, True), ("$SYNTHETIC_TIER_KEY", None, False), ("$SYNTHETIC_TIER_KEY", "set", True)],
    ids=["command", "unset-variable", "set-variable"],
)
def test_stored_keys_are_judged_without_running_commands_or_writing_files(
    sandbox: Sandbox, key: str, variable: str | None, launches: bool
) -> None:
    provider, model_id, _ = _env_key_provider()
    marker = sandbox.cwd / "command ran"
    _write_tiers(sandbox, PROBE, {"cheap": {"model": f"{provider}/{model_id}", "thinking": "high"}})
    stored = {"type": "api_key", "key": key.replace("{marker}", shlex.quote(str(marker)))}
    _write_auth(sandbox.agent_dir, {provider: stored, "xai": OAUTH})
    (sandbox.agent_dir / "models-store.json").write_text("{}", encoding="utf-8")
    env = _env(sandbox) if variable is None else _env(sandbox, SYNTHETIC_TIER_KEY="synthetic-secret-variable")
    before = _tree(sandbox.home)
    result = _run_helper(sandbox, PROBE, env=env)
    assert result.returncode == (0 if launches else 1), result.stderr
    assert (_recorded(sandbox) is not None) is launches
    assert not marker.exists()
    assert _tree(sandbox.home) == before
    assert "synthetic-secret" not in result.stdout + result.stderr
    if not launches:
        # 保存済みの key が参照する環境変数を案内する（models.json の apiKey ではない）。
        assert "SYNTHETIC_TIER_KEY" in result.stderr


# Break caught: checking HOME's agent dir while Pi reads PI_CODING_AGENT_DIR
# (with ~ expansion and relative paths resolved from the launcher's cwd).
@pytest.mark.parametrize("agent_dir", ["~/custom agent", "relative agent", "absolute"])
def test_check_reads_the_agent_dir_pi_uses(sandbox: Sandbox, agent_dir: str) -> None:
    provider, model_id, _ = _env_key_provider()
    if agent_dir == "absolute":
        value = str(sandbox.cwd / "absolute agent")
        directory = Path(value)
    elif agent_dir.startswith("~/"):
        value = agent_dir
        directory = sandbox.home / agent_dir.removeprefix("~/")
    else:
        value = agent_dir
        directory = sandbox.cwd / agent_dir
    directory.mkdir(parents=True)
    shutil.copyfile(PI_MODELS, directory / "models.json")
    auth = _write_auth(directory, {provider: {"type": "api_key", "key": "synthetic-secret-key"}})
    _write_tiers(sandbox, PROBE, {"cheap": {"model": f"{provider}/{model_id}", "thinking": "high"}})
    env = _env(sandbox, PI_CODING_AGENT_DIR=value)
    launched = _run_helper(sandbox, PROBE, env=env)
    assert launched.returncode == 0, launched.stderr
    sandbox.log.unlink()
    auth.unlink()
    stopped = _run_helper(sandbox, PROBE, env=env)
    assert stopped.returncode == 1, stopped.stderr
    assert _recorded(sandbox) is None


# Break caught: Vertex launchers judging tiers with the saved auth.json, although the
# child Pi reads the overlay that drops OAuth entries.
def test_vertex_launchers_judge_tiers_with_the_overlay(sandbox: Sandbox) -> None:
    vertex = _vertex_launchers()
    assert vertex, "the helper lists no Vertex launcher"
    # openai-codex は OAuth だけで認証する provider（piga・pigs・pigl が /login openai-codex を求める）。
    model = _repository_tier_model("openai-codex")
    _write_auth(sandbox.agent_dir, {"openai-codex": OAUTH})
    for launcher in (vertex[0], PROBE):
        _write_tiers(sandbox, launcher, {"cheap": {"model": model, "thinking": "high"}})
    stopped = _run_helper(sandbox, vertex[0])
    assert stopped.returncode == 1, stopped.stderr
    assert _recorded(sandbox) is None
    assert f"  cheap: {model}" in stopped.stderr.splitlines()
    assert "OAuth" in stopped.stderr
    launched = _run_helper(sandbox, PROBE)
    assert launched.returncode == 0, launched.stderr
    assert _recorded(sandbox) is not None


# Break caught: launching when the check itself cannot run (Pi outside its package,
# an SDK without ModelRuntime, an unreadable tier config or auth.json), or printing
# parser messages that can quote auth.json.
@pytest.mark.parametrize("case", ["pi-outside-package", "no-model-runtime", "tier-config", "auth-json"])
def test_unverifiable_environment_stops_before_pi(sandbox: Sandbox, case: str) -> None:
    provider, model_id, variable = _env_key_provider()
    config = _write_tiers(sandbox, PROBE, {"cheap": {"model": f"{provider}/{model_id}", "thinking": "high"}})
    if case == "pi-outside-package":
        _write_fake_pi_outside_package(sandbox)
        token = "@earendil-works/pi-coding-agent"
    elif case == "no-model-runtime":
        package = sandbox.cwd.parent / "pi-package"
        (package / "dist").mkdir(parents=True)
        manifest = {
            "name": "@earendil-works/pi-coding-agent",
            "type": "module",
            "exports": {".": {"import": "./dist/index.js"}},
        }
        (package / "package.json").write_text(json.dumps(manifest), encoding="utf-8")
        (package / "dist/index.js").write_text('export const VERSION = "0.0.0";\n', encoding="utf-8")
        cli = package / "dist/cli.js"
        cli.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        cli.chmod(0o755)
        (sandbox.bin_dir / "pi").symlink_to(cli)
        token = "ModelRuntime"
    elif case == "tier-config":
        config.write_text("synthetic-secret", encoding="utf-8")
        token = str(config)
    else:
        auth = sandbox.agent_dir / "auth.json"
        auth.write_text("synthetic-secret", encoding="utf-8")
        token = str(auth)
    result = _run_helper(sandbox, PROBE, env=_env(sandbox, **{variable: "synthetic-secret-variable"}))
    assert result.returncode == 1, result.stderr
    assert _recorded(sandbox) is None
    assert result.stderr.startswith(f"[{PROBE}] ERROR: "), result.stderr
    assert token in result.stderr
    assert "synthetic-secret" not in result.stdout + result.stderr


# Break caught: loading the Pi SDK (and failing without it) when there is nothing to check.
def test_empty_tiers_launch_without_loading_pi(sandbox: Sandbox) -> None:
    _write_fake_pi_outside_package(sandbox)
    _write_tiers(sandbox, PROBE, {})
    result = _run_helper(sandbox, PROBE)
    assert result.returncode == 0, result.stderr
    assert _recorded(sandbox) is not None
