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

from tools.test_support.pi import install_pi_superagents, write_pi_sdk_package

DEVCONTAINER = Path(__file__).resolve().parents[3] / ".devcontainer"
HELPER = DEVCONTAINER / "pi-superagents-exec.zsh"
CONFIG_DIR = DEVCONTAINER / "pi-superagents"
PI_MODELS = DEVCONTAINER / "pi-models.json"
TIER_GUARD = DEVCONTAINER / "pi-superagents-tier-guard.ts"
LAUNCHERS = sorted(path.stem for path in CONFIG_DIR.glob("*.json"))
# ヘルパの Vertex ランチャーの一覧に無い、テスト用のランチャーの名前
PROBE = "tier-probe"

OAUTH = {
    "type": "oauth",
    "access": "synthetic-secret-access",
    "refresh": "synthetic-secret-refresh",
    "expires": 9999999999999,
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
    # 同梱の tier は空。確認は pi-superagents が見つからなければ止まり、同梱の tier も確かめる（#764）。
    install_pi_superagents(box.agent_dir)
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
    sandbox: Sandbox, launcher: str, *, env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    """ランチャーと同じく、ヘルパを source して pi_superagents_exec を呼ぶ。"""
    environment = _env(sandbox) if env is None else env
    script = f"source {shlex.quote(str(HELPER))}; pi_superagents_exec {shlex.quote(launcher)}"
    return _zsh(sandbox, ["zsh", "-c", script], environment)


def _tier_guard_entry() -> str:
    """リポジトリの全 tier 設定が `superagents.extensions` に挙げる tier guard（~/ で始まる 1 つだけ）。"""
    entries: set[str] = set()
    for config in CONFIG_DIR.glob("*.json"):
        extensions = json.loads(config.read_text(encoding="utf-8"))["superagents"].get("extensions", [])
        guards = {entry for entry in extensions if Path(entry).name == TIER_GUARD.name}
        assert len(guards) == 1, (config, guards)
        entries.update(guards)
    assert len(entries) == 1, entries
    (entry,) = entries
    assert entry.startswith("~/"), entry
    return entry


def _place_tier_guard(sandbox: Sandbox) -> Path:
    """setup と同じ場所（HOME の下）へ tier guard を写し、そのパスを返す。"""
    guard = sandbox.home / _tier_guard_entry().removeprefix("~/")
    guard.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(TIER_GUARD, guard)
    return guard


def _write_tiers(
    sandbox: Sandbox, launcher: str, tiers: Mapping[str, object], extensions: list[str] | None = None
) -> Path:
    config = sandbox.agent_dir / "extensions/subagent.d" / launcher / "config.json"
    config.parent.mkdir(parents=True, exist_ok=True)
    superagents: dict[str, object] = {"modelTiers": tiers}
    if extensions is not None:
        superagents["extensions"] = extensions
    config.write_text(json.dumps({"superagents": superagents}), encoding="utf-8")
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


def _write_synthetic_provider(directory: Path, model_id: str) -> str:
    """directory の models.json に tier-test-provider を定義する（既定の models.json には無い provider）。

    models.json のほかの provider は保つ。定義の形はリポジトリの独自の provider を写す。資格情報は
    apiKey の環境変数（未設定）では得られず、auth.json に保存したものだけになる。provider の名前を返す。
    """
    name, _, _ = _env_key_provider()
    definition = json.loads(PI_MODELS.read_text(encoding="utf-8"))["providers"][name]
    model = {**definition["models"][0], "id": model_id, "name": model_id}
    provider = {**definition, "apiKey": "$TIER_TEST_UNSET", "models": [model]}
    models = directory / "models.json"
    providers: dict[str, object] = {}
    if models.exists():
        providers = json.loads(models.read_text(encoding="utf-8"))["providers"]
    models.write_text(json.dumps({"providers": {**providers, "tier-test-provider": provider}}), encoding="utf-8")
    return "tier-test-provider"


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


def _write_fake_pi_package(sandbox: Sandbox, index_js: str) -> None:
    """SDK のうち index_js の export だけを差し替えた Pi のパッケージ（Pi の更新で SDK が変わった場合を作る）。

    ほかの export は実物の SDK のまま（pi-superagents の探索は実物で通り、差し替えた部分で止まる）。
    """
    package = write_pi_sdk_package(sandbox.cwd.parent / "pi-package", overrides=index_js)
    (package / "dist").mkdir()
    cli = package / "dist/cli.js"
    cli.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    cli.chmod(0o755)
    (sandbox.bin_dir / "pi").symlink_to(cli)


# Break caught: launching Pi when a tier's provider and model exist but the tier has no
# credentials, so that child Pi silently switches to another provider's model (#758).
# The launch with the credential is the control that the stop comes from the credential.
def test_tier_without_credentials_stops_before_pi(sandbox: Sandbox) -> None:
    provider, model_id, variable = _env_key_provider()
    _write_tiers(sandbox, PROBE, {"cheap": {"model": f"{provider}/{model_id}", "thinking": "high"}})
    launched = _run_helper(sandbox, PROBE, env=_env(sandbox, **{variable: "synthetic-secret-variable"}))
    assert launched.returncode == 0, launched.stderr
    sandbox.log.unlink()
    result = _run_helper(sandbox, PROBE)
    assert result.returncode != 0, result.stderr
    assert _recorded(sandbox) is None
    assert not result.stdout


# Break caught: launching when a tier missing from the deployed config is filled in by pi-superagents
# from its bundled defaults and child Pi cannot use that model, so that the child silently switches to
# another provider (#764). The launch with the variable is the control that the deployed tier overrides
# the bundled one of the same name and that the stop comes from the filled-in tier.
def test_tiers_filled_in_from_bundled_defaults_are_checked(sandbox: Sandbox) -> None:
    provider, model_id, variable = _env_key_provider()
    deployed = _write_synthetic_provider(sandbox.agent_dir, "tier-test-model")
    _write_auth(sandbox.agent_dir, {deployed: {"type": "api_key", "key": "synthetic-secret-key"}})
    install_pi_superagents(
        sandbox.agent_dir,
        model_tiers={
            # 使えない ID。配置済みの cheap が置き換えるので確かめない。
            "cheap": {"model": f"{provider}/{model_id[:-1]}", "thinking": "high"},
            # 変数が無いと資格情報が無い。配置済みの設定に無いので、pi-superagents がこれで補う。
            "balanced": {"model": f"{provider}/{model_id}", "thinking": "high"},
        },
    )
    _write_tiers(sandbox, PROBE, {"cheap": {"model": f"{deployed}/tier-test-model", "thinking": "high"}})
    launched = _run_helper(sandbox, PROBE, env=_env(sandbox, **{variable: "synthetic-secret-variable"}))
    assert launched.returncode == 0, launched.stderr
    sandbox.log.unlink()
    result = _run_helper(sandbox, PROBE)
    assert result.returncode != 0, result.stderr
    assert _recorded(sandbox) is None


# Break caught: launching when the thinking (the model's suffix or the thinking field) is not
# one of Pi's levels, so that child Pi silently drops it (or the suffix) and uses the default.
@pytest.mark.parametrize("form", ["suffix", "field"])
def test_thinking_outside_pis_levels_stops(sandbox: Sandbox, form: str) -> None:
    provider = _write_synthetic_provider(sandbox.agent_dir, "tier-test-model:8b")
    _write_auth(sandbox.agent_dir, {provider: {"type": "api_key", "key": "synthetic-secret-key"}})
    tier = {"model": f"{provider}/tier-test-model:8b:HIGH"}
    if form == "field":
        # model に接尾辞があると pi-superagents は thinking を付けないので、接尾辞の無い ID にする。
        _write_synthetic_provider(sandbox.agent_dir, "tier-test-model")
        tier = {"model": f"{provider}/tier-test-model", "thinking": "HIGH"}
    _write_tiers(sandbox, PROBE, {"cheap": tier})
    result = _run_helper(sandbox, PROBE)
    assert result.returncode != 0, result.stderr
    assert _recorded(sandbox) is None


# Break caught: accepting an ID that Pi would only fuzzy-match to a different model.
def test_partial_model_id_stops_although_pi_would_fuzzy_match(sandbox: Sandbox) -> None:
    provider, model_id, variable = _env_key_provider()
    _write_tiers(sandbox, PROBE, {"cheap": {"model": f"{provider}/{model_id[:-1]}", "thinking": "high"}})
    result = _run_helper(sandbox, PROBE, env=_env(sandbox, **{variable: "synthetic-secret-variable"}))
    assert result.returncode != 0, result.stderr
    assert _recorded(sandbox) is None


# Break caught: executing a stored !command key, treating a $VAR key with an empty
# variable as a credential, writing locks or catalogs, running npm to look up a package (it writes
# ~/.npm/_logs), or printing a secret.
@pytest.mark.parametrize("key", ["!touch {marker}", "$SYNTHETIC_TIER_KEY"], ids=["command", "unset-variable"])
def test_stored_keys_are_judged_without_running_commands_or_writing_files(sandbox: Sandbox, key: str) -> None:
    provider, model_id, _ = _env_key_provider()
    marker = sandbox.cwd / "command ran"
    # 保存済みの !command の key は、tier 設定が tier guard を読み込めば通る。空の $VAR の key は資格情報にならない。
    command = key.startswith("!")
    extensions = [_tier_guard_entry()] if command else None
    if command:
        _place_tier_guard(sandbox)
    _write_tiers(sandbox, PROBE, {"cheap": {"model": f"{provider}/{model_id}", "thinking": "high"}}, extensions)
    stored = {"type": "api_key", "key": key.replace("{marker}", shlex.quote(str(marker)))}
    _write_auth(sandbox.agent_dir, {provider: stored, "xai": OAUTH})
    (sandbox.agent_dir / "models-store.json").write_text("{}", encoding="utf-8")
    # 導入していない npm の package。Pi は pi-superagents を探すとき、旧 global の配置を npm root -g で探す。
    settings = sandbox.agent_dir / "settings.json"
    packages = json.loads(settings.read_text(encoding="utf-8"))["packages"]
    settings.write_text(json.dumps({"packages": [*packages, "npm:tier-test-missing-package"]}), encoding="utf-8")
    before = _tree(sandbox.home)
    result = _run_helper(sandbox, PROBE)
    assert (result.returncode == 0) is command, result.stderr
    assert (_recorded(sandbox) is not None) is command
    assert not marker.exists()
    assert _tree(sandbox.home) == before
    assert "synthetic-secret" not in result.stdout + result.stderr


# Break caught: launching when a tier's provider uses a stored !command key but the tier config does not
# load the tier guard (the file is missing, or the entry is relative and the child resolves it against its
# own cwd), because the pre-launch check never runs the command and the child would silently switch models
# when it fails.
@pytest.mark.parametrize("case", ["file-missing", "relative-entry"])
def test_command_key_tiers_require_the_tier_guard(sandbox: Sandbox, case: str) -> None:
    marker = sandbox.cwd / "command ran"
    guard = _place_tier_guard(sandbox)
    provider = _write_synthetic_provider(sandbox.agent_dir, "tier-test-model")
    _write_auth(sandbox.agent_dir, {provider: {"type": "api_key", "key": f"!touch {shlex.quote(str(marker))}"}})
    if case == "file-missing":
        extensions = [_tier_guard_entry()]
        guard.unlink()
    else:
        extensions = [os.path.relpath(guard, sandbox.cwd)]
    _write_tiers(sandbox, PROBE, {"cheap": {"model": f"{provider}/tier-test-model", "thinking": "high"}}, extensions)
    result = _run_helper(sandbox, PROBE)
    assert result.returncode != 0, result.stderr
    assert _recorded(sandbox) is None
    assert not marker.exists()


# Break caught: checking HOME's agent dir (its models.json or auth.json) while Pi reads
# PI_CODING_AGENT_DIR.
def test_check_reads_the_agent_dir_pi_uses(sandbox: Sandbox) -> None:
    directory = sandbox.home / "custom agent"
    directory.mkdir(parents=True)
    # 指した先の models.json と auth.json にだけある provider と資格情報（既定の ~/.pi/agent には無い）。
    provider = _write_synthetic_provider(directory, "tier-test-model")
    auth = _write_auth(directory, {provider: {"type": "api_key", "key": "synthetic-secret-key"}})
    install_pi_superagents(directory)
    _write_tiers(sandbox, PROBE, {"cheap": {"model": f"{provider}/tier-test-model", "thinking": "high"}})
    env = _env(sandbox, PI_CODING_AGENT_DIR="~/custom agent")
    launched = _run_helper(sandbox, PROBE, env=env)
    assert launched.returncode == 0, launched.stderr
    sandbox.log.unlink()
    auth.unlink()
    stopped = _run_helper(sandbox, PROBE, env=env)
    assert stopped.returncode != 0, stopped.stderr
    assert _recorded(sandbox) is None


# Break caught: Vertex launchers judging tiers with the saved auth.json, although the child Pi
# reads the overlay that drops OAuth entries. A launcher outside the Vertex list launching with
# the same tier and saved OAuth is the control that the stop comes from the overlay.
def test_vertex_launchers_judge_tiers_with_the_overlay(sandbox: Sandbox) -> None:
    vertex = _vertex_launchers()
    assert vertex, "the helper lists no Vertex launcher"
    # openai-codex は OAuth だけで認証する provider（piga・pigs・pigl が /login openai-codex を求める）。
    tiers = {"cheap": {"model": _repository_tier_model("openai-codex"), "thinking": "high"}}
    _write_auth(sandbox.agent_dir, {"openai-codex": OAUTH})
    for launcher in (vertex[0], PROBE):
        _write_tiers(sandbox, launcher, tiers)
    launched = _run_helper(sandbox, PROBE)
    assert launched.returncode == 0, launched.stderr
    sandbox.log.unlink()
    stopped = _run_helper(sandbox, vertex[0])
    assert stopped.returncode != 0, stopped.stderr
    assert _recorded(sandbox) is None


# Break caught: launching when the check cannot use the stores it passes (a Pi update renames
# ModelRuntime.create's credentials option, so that Pi silently reads the default auth.json, which
# for Vertex launchers is the real file rather than the overlay), when it cannot find the bundled
# defaults that pi-superagents fills missing tiers from and treats them as having no tiers (#764), or
# printing parser messages that quote auth.json.
@pytest.mark.parametrize("case", ["sdk-ignores-credentials", "no-superagents", "auth-json"])
def test_unverifiable_environment_stops_before_pi(sandbox: Sandbox, case: str) -> None:
    provider, model_id, variable = _env_key_provider()
    _write_tiers(sandbox, PROBE, {"cheap": {"model": f"{provider}/{model_id}", "thinking": "high"}})
    if case == "sdk-ignores-credentials":
        # 渡したカタログは使い、資格情報は使わない SDK。一覧には tier のモデルを返すので、資格情報が
        # 使われたことを確かめないと通ってしまう。
        available = json.dumps([{"provider": provider, "id": model_id}])
        _write_fake_pi_package(
            sandbox,
            "export class ModelRuntime {\n"
            "    constructor(options) { this.options = options; }\n"
            "    static async create(options) { return new ModelRuntime(options); }\n"
            "    async getAvailable() {\n"
            f"        await this.options?.modelsStore?.read({json.dumps(provider)});\n"
            f"        return {available};\n"
            "    }\n"
            "    getProviders() { return []; }\n"
            "    getModels() { return []; }\n"
            "    async checkAuth() { return undefined; }\n"
            "    getError() { return undefined; }\n"
            "}\n",
        )
    elif case == "no-superagents":
        shutil.rmtree(sandbox.agent_dir / "npm")
    else:
        (sandbox.agent_dir / "auth.json").write_text("synthetic-secret", encoding="utf-8")
    result = _run_helper(sandbox, PROBE, env=_env(sandbox, **{variable: "synthetic-secret-variable"}))
    assert result.returncode != 0, result.stderr
    assert _recorded(sandbox) is None
    assert "synthetic-secret" not in result.stdout + result.stderr
