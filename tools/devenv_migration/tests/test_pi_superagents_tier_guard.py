"""#765: pi-superagents の子 Pi は、--models のモデルに解決できなければ、要求を送らずに終わる。

pi-superagents は tier のモデルを `--models <provider>/<id>:<thinking>` で子 Pi に渡し、子を
`--no-extensions` と、tier 設定の `superagents.extensions` に挙げた拡張だけで起動する。子 Pi は
`--models` を資格情報のあるモデルの中からしか解決せず、解決できないと別の provider のモデルに要求を
送って、終了コード 0 で終わる。auth.json の key の `!command` が子で失敗する・空を出すと、この
切り替えが起きる（ランチャーの起動前の確認はコマンドを実行しない）。リポジトリの tier guard
（`.devcontainer/pi-superagents-tier-guard.ts`）は、子の中で Pi の解決の結果を見て止める。

実際の Pi（npm で入れた Pi）を pi-superagents と同じ引数で動かす。provider は、このテストのスレッドで
動く偽の OpenAI 互換サーバに向け、届いた要求を記録する。資格情報とモデル定義は合成の値を一時 HOME に
置き、環境変数は許可したものだけを渡す。外部へは通信しない（PI_OFFLINE など）。
"""

from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
import threading
from collections.abc import Iterator
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

DEVCONTAINER = Path(__file__).resolve().parents[3] / ".devcontainer"
GUARD = DEVCONTAINER / "pi-superagents-tier-guard.ts"
PI_MODELS = DEVCONTAINER / "pi-models.json"

TARGET = "guard-target"
FALLBACK = "guard-fallback"
# ID に / を含む形（deepinfra の deepseek-ai/... と同じ）。
TARGET_MODEL = "vendor/target-model"
FALLBACK_MODEL = "fallback-model"
# pi-superagents が子に渡す形（<provider>/<id>:<thinking>）。
TIER = f"{TARGET}/{TARGET_MODEL}:high"
# 保存済みの key のコマンド。{counter} に実行のたびに 1 文字を足す。
COMMANDS = {
    "fails": "printf x >> {counter}; exit 1",
    "empty": "printf x >> {counter}",
    "succeeds": "printf x >> {counter}; printf synthetic-secret-target",
}


@dataclass
class FakeProviders:
    """偽の OpenAI 互換サーバ。path の先頭（/<provider>/）で送り先を分け、届いた要求を記録する。"""

    port: int = 0
    requests: list[dict[str, str | None]] = field(default_factory=list[dict[str, str | None]])

    def url(self, provider: str) -> str:
        return f"http://127.0.0.1:{self.port}/{provider}/v1"


def _stream(model: str) -> bytes:
    """Pi の openai-completions が読む、"ok" と答えるだけの SSE の応答。"""
    chunks: list[dict[str, object]] = [
        {
            "id": "r",
            "object": "chat.completion.chunk",
            "created": 0,
            "model": model,
            "choices": [{"index": 0, "delta": {"role": "assistant", "content": "ok"}, "finish_reason": None}],
        },
        {
            "id": "r",
            "object": "chat.completion.chunk",
            "created": 0,
            "model": model,
            "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
        },
    ]
    return b"".join(f"data: {json.dumps(chunk)}\n\n".encode() for chunk in chunks) + b"data: [DONE]\n\n"


@pytest.fixture
def providers() -> Iterator[FakeProviders]:
    fake = FakeProviders()

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            fake.requests.append(
                {
                    "provider": self.path.split("/")[1],
                    "model": body.get("model"),
                    "authorization": self.headers.get("Authorization"),
                }
            )
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            self.wfile.write(_stream(str(body.get("model"))))

        def log_message(self, format: str, *args: object) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    fake.port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield fake
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


@dataclass(frozen=True)
class Sandbox:
    home: Path
    cwd: Path
    counter: Path


def _provider(base_url: str, api_key: str, model_ids: list[str]) -> dict[str, object]:
    """リポジトリの独自の provider（pi-models.json の openai-completions のもの）の形を写す。

    送り先・資格情報・モデルだけを差し替える。
    """
    definitions = json.loads(PI_MODELS.read_text(encoding="utf-8"))["providers"]
    definition = next(
        provider
        for provider in definitions.values()
        if provider.get("api") == "openai-completions" and "baseUrl" in provider and provider.get("models")
    )
    template = definition["models"][0]
    models = [{**template, "id": model_id, "name": model_id} for model_id in model_ids]
    return {**definition, "baseUrl": base_url, "apiKey": api_key, "models": models}


@pytest.fixture
def sandbox(tmp_path: Path, providers: FakeProviders) -> Sandbox:
    box = Sandbox(
        home=tmp_path / "home with spaces", cwd=tmp_path / "working directory", counter=tmp_path / "command runs"
    )
    box.cwd.mkdir()
    _write_models(box, providers)
    return box


def _write_models(sandbox: Sandbox, providers: FakeProviders, *, fallback_ids: tuple[str, ...] = ()) -> None:
    """target の資格情報は auth.json の key だけ（apiKey の環境変数は渡さない）。fallback は値の key で常に使える。"""
    agent_dir = sandbox.home / ".pi/agent"
    agent_dir.mkdir(parents=True, exist_ok=True)
    models = {
        TARGET: _provider(providers.url(TARGET), "$GUARD_TEST_UNSET", [TARGET_MODEL]),
        FALLBACK: _provider(providers.url(FALLBACK), "synthetic-secret-fallback", [FALLBACK_MODEL, *fallback_ids]),
    }
    (agent_dir / "models.json").write_text(json.dumps({"providers": models}), encoding="utf-8")


def _write_target_key(sandbox: Sandbox, command: str) -> None:
    key = "!" + COMMANDS[command].replace("{counter}", shlex.quote(str(sandbox.counter)))
    auth = {TARGET: {"type": "api_key", "key": key}}
    (sandbox.home / ".pi/agent/auth.json").write_text(json.dumps(auth), encoding="utf-8")


def _command_runs(sandbox: Sandbox) -> int:
    return len(sandbox.counter.read_text(encoding="utf-8")) if sandbox.counter.exists() else 0


def _run_child(
    sandbox: Sandbox, *, guard: bool, models: str | None, before_guard: Path | None = None
) -> subprocess.CompletedProcess[str]:
    """pi-superagents の子と同じ引数で Pi を動かす（--session の代わりに --no-session）。

    before_guard の拡張は tier guard より先に読み込む（同じ session_start で、先にハンドラが動く）。
    """
    pi = shutil.which("pi")
    assert pi is not None
    args = [pi, "--mode", "json", "-p", "--no-session", "--no-extensions"]
    if before_guard is not None:
        args += ["--extension", str(before_guard)]
    if guard:
        args += ["--extension", str(GUARD)]
    if models is not None:
        args += ["--models", models]
    args.append("Task: reply with ok")
    env = {
        "HOME": str(sandbox.home),
        "PATH": os.environ["PATH"],
        "PI_OFFLINE": "1",
        "PI_SKIP_VERSION_CHECK": "1",
        "PI_TELEMETRY": "0",
    }
    return subprocess.run(
        args,
        cwd=sandbox.cwd,
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
        check=False,
    )


def _guard_report(result: subprocess.CompletedProcess[str]) -> str:
    """tier guard が stderr に書いた部分（Pi 自身の警告や、拡張の読み込みの失敗と区別する）。"""
    marker = "[pi-superagents-tier-guard] ERROR:"
    assert marker in result.stderr, result.stderr
    return result.stderr[result.stderr.index(marker) :]


# 合成の秘密。Pi の API の変化を模す拡張の fail が、投げる例外の本文に入れる。
API_SECRET = "synthetic-secret-in-exception"
# Pi の API の変化。tier guard より先に読み込む拡張が、session_start の ctx の値を差し替える。Pi は
# 1 回の発火で同じ ctx をすべてのハンドラに渡す。差し替えるのはこの ctx だけで、Pi の内部は変えない。
API_CHANGES = {
    "scoped-models-throws": 'Object.defineProperty(ctx, "scopedModels", { get: fail });',
    "get-all-throws": 'Object.defineProperty(ctx, "modelRegistry", { value: { getAll: fail } });',
    # getAll が非同期に変わった形（配列でない値）。
    "get-all-returns-a-promise": 'Object.defineProperty(ctx, "modelRegistry", { value: { getAll: async () => [] } });',
}


def _write_api_change(sandbox: Sandbox, change: str) -> Path:
    """API の変化を模す拡張を一時 HOME に書く（--no-extensions なので、--extension で渡したときだけ読み込まれる）。"""
    extension = sandbox.home / "api-change.ts"
    extension.write_text(
        f"const fail = () => {{ throw new Error({json.dumps(API_SECRET)}); }};\n"
        "export default function (pi: any) {\n"
        '    pi.on("session_start", async (_event: unknown, ctx: any) => {\n'
        f"        {API_CHANGES[change]}\n"
        "    });\n"
        "}\n",
        encoding="utf-8",
    )
    return extension


# Break caught: the scenario no longer making child Pi switch providers, so that the guard
# tests below would pass without the guard doing anything (the Issue's reproduction).
@pytest.mark.parametrize("command", ["fails", "empty"])
def test_without_the_guard_the_child_sends_the_tier_request_to_another_provider(
    sandbox: Sandbox, providers: FakeProviders, command: str
) -> None:
    _write_target_key(sandbox, command)
    result = _run_child(sandbox, guard=False, models=TIER)
    assert result.returncode == 0, result.stderr
    assert {request["provider"] for request in providers.requests} == {FALLBACK}
    assert _command_runs(sandbox) == 1


# Break caught: a stored !command key that fails or prints nothing letting the child send the
# tier's request to another provider; the guard running the command again or printing secrets.
@pytest.mark.parametrize("command", ["fails", "empty"])
def test_failing_command_key_stops_the_child_before_any_request(
    sandbox: Sandbox, providers: FakeProviders, command: str
) -> None:
    _write_target_key(sandbox, command)
    result = _run_child(sandbox, guard=True, models=TIER)
    assert result.returncode == 1, result.stderr
    assert providers.requests == []
    assert _command_runs(sandbox) == 1
    assert f"{TARGET}/{TARGET_MODEL}" in _guard_report(result)
    assert "synthetic-secret" not in result.stdout + result.stderr


# Break caught: the guard blocking a working !command key, or running the command a second time.
def test_successful_command_key_runs_the_requested_model(sandbox: Sandbox, providers: FakeProviders) -> None:
    _write_target_key(sandbox, "succeeds")
    result = _run_child(sandbox, guard=True, models=TIER)
    assert result.returncode == 0, result.stderr
    assert providers.requests
    assert all(
        request == {"provider": TARGET, "model": TARGET_MODEL, "authorization": "Bearer synthetic-secret-target"}
        for request in providers.requests
    ), providers.requests
    assert _command_runs(sandbox) == 1
    assert "synthetic-secret" not in result.stderr


# Break caught: accepting a named provider/id that Pi resolved to another provider's model with
# the same raw ID, to another pattern's model, or to a partial match within the provider.
@pytest.mark.parametrize("case", ["raw-id-on-another-provider", "another-pattern", "partial-id"])
def test_named_model_resolved_to_a_different_model_stops_the_child(
    sandbox: Sandbox, providers: FakeProviders, case: str
) -> None:
    models = TIER
    if case == "raw-id-on-another-provider":
        # target が使えないと、Pi は fallback の "guard-target/vendor/target-model" という ID に警告なしで解決する。
        _write_models(sandbox, providers, fallback_ids=(f"{TARGET}/{TARGET_MODEL}",))
        _write_target_key(sandbox, "fails")
    elif case == "another-pattern":
        _write_target_key(sandbox, "fails")
        models = f"{TIER},{FALLBACK_MODEL}"
    else:
        _write_target_key(sandbox, "succeeds")
        models = f"{TARGET}/{TARGET_MODEL[:-1]}:high"
    result = _run_child(sandbox, guard=True, models=models)
    assert result.returncode == 1, result.stderr
    assert providers.requests == []
    assert f"{TARGET}/{TARGET_MODEL}" in _guard_report(result)


# Break caught: the guard blocking what it does not target: a pattern without a provider (the
# parent's override that Pi resolves), a child without --models, or an ID that differs in case.
@pytest.mark.parametrize(
    ("command", "models", "provider"),
    [
        ("fails", FALLBACK_MODEL, FALLBACK),
        ("fails", None, FALLBACK),
        ("succeeds", f"{TARGET.upper()}/{TARGET_MODEL.upper()}:high", TARGET),
    ],
    ids=["provider-less-pattern", "no-models", "case-differs"],
)
def test_resolved_or_absent_patterns_pass_the_guard(
    sandbox: Sandbox, providers: FakeProviders, command: str, models: str | None, provider: str
) -> None:
    _write_target_key(sandbox, command)
    result = _run_child(sandbox, guard=True, models=models)
    assert result.returncode == 0, result.stderr
    assert providers.requests
    assert {request["provider"] for request in providers.requests} == {provider}


# Break caught: an exception from Pi's API (a getter, or getAll, after a Pi update) letting the
# child send its request unchecked, the guard or Pi printing the exception's text, or an API value
# of another shape passing. The key's command succeeds, so only the API change can stop the child.
@pytest.mark.parametrize("change", list(API_CHANGES))
def test_unreadable_pi_api_stops_the_child_before_any_request(
    sandbox: Sandbox, providers: FakeProviders, change: str
) -> None:
    _write_target_key(sandbox, "succeeds")
    result = _run_child(sandbox, guard=True, models=TIER, before_guard=_write_api_change(sandbox, change))
    assert result.returncode == 1, result.stderr
    assert providers.requests == []
    assert f"{TARGET}/{TARGET_MODEL}" in _guard_report(result)
    assert "synthetic-secret" not in result.stdout + result.stderr


# Break caught: the guard reading Pi's API before it knows the child has --models, so that a broken
# API (after a Pi update) also stops children the guard does not check.
def test_child_without_models_ignores_an_unreadable_pi_api(sandbox: Sandbox, providers: FakeProviders) -> None:
    _write_target_key(sandbox, "fails")
    result = _run_child(sandbox, guard=True, models=None, before_guard=_write_api_change(sandbox, "get-all-throws"))
    assert result.returncode == 0, result.stderr
    assert {request["provider"] for request in providers.requests} == {FALLBACK}
