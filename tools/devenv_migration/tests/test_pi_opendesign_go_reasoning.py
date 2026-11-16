"""#1047: OpenDesign Go には過去の思考が `reasoning_content` で届き、ほかの provider は変わらない。

Pi 1.5.2 は、assistant メッセージの思考を `reasoning` という項目名で保持し、provider へ送る
送信内容でもその名前のまま再送する。OpenDesign Go は `reasoning_content` しか受け付けないため、
`piodg` の対話では Pi が受け取った思考が黙って捨てられる。拡張
（`.devcontainer/pi-opendesign-go-reasoning.ts`）は `opendesign-go` への送信だけを付け替え、
`piodg` は Pi を起動する前にその拡張を読む。

このテストは実際の Pi・bwrap（`piodg` の起動）・偽の OpenAI 互換サーバを使う。偽サーバは、
1 回目の要求に思考と存在しない関数の tool call を返し、Pi に思考を持つ assistant メッセージを
作らせて、2 回目の要求にその思考がどの項目名で戻るかを記録する。モデル定義と資格情報は合成の
値を一時 HOME に置き、環境変数は許可したものだけを渡す。外部へは通信しない（PI_OFFLINE など）。
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import threading
from collections.abc import Iterator
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, cast

import pytest

from tools.test_support.pi import install_pi_superagents

DEVCONTAINER = Path(__file__).resolve().parents[3] / ".devcontainer"
PIODG = DEVCONTAINER / "piodg"
EXTENSION = DEVCONTAINER / "pi-opendesign-go-reasoning.ts"
PI_MODELS = DEVCONTAINER / "pi-models.json"

# 対象の provider。ほかの provider 名は pi-models.json から導く。
TARGET = "opendesign-go"
# 合成の思考。日本語と改行を含む。
THOUGHT = "合成の思考\n2 行目"
# テスト 2 で使う合成の provider（opendesign-go でも opencode-go でもない）。
OTHER = "reasoning-other"


@dataclass
class FakeProviders:
    """偽の OpenAI 互換サーバ。2 回目以降の要求を messages ごと記録する。"""

    port: int = 0
    requests: list[dict[str, Any]] = field(default_factory=list[dict[str, Any]])

    def url(self, provider: str) -> str:
        return f"http://127.0.0.1:{self.port}/{provider}/v1"

    @property
    def messages(self) -> list[list[dict[str, Any]]]:
        """2 回目以降の要求の messages（1 回目は会話の最初の user だけ）。"""
        return [request["messages"] for request in self.requests[1:]]


def _chunk(delta: dict[str, object], finish: str | None = None) -> dict[str, object]:
    chunk: dict[str, object] = {
        "id": "r",
        "object": "chat.completion.chunk",
        "created": 0,
        "model": "m",
        "choices": [{"index": 0, "delta": delta, "finish_reason": finish}],
    }
    if finish is not None:
        chunk["usage"] = {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}
    return chunk


def _sse(chunks: list[dict[str, object]]) -> bytes:
    return b"".join(f"data: {json.dumps(chunk)}\n\n".encode() for chunk in chunks) + b"data: [DONE]\n\n"


@pytest.fixture
def providers() -> Iterator[FakeProviders]:
    fake = FakeProviders()

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            fake.requests.append(body)
            if len(fake.requests) == 1:
                # 思考と、存在しない関数の tool call を返す。Pi はこれを assistant メッセージにする。
                data = _sse(
                    [
                        _chunk({"role": "assistant", "reasoning": THOUGHT}),
                        _chunk(
                            {
                                "tool_calls": [
                                    {
                                        "index": 0,
                                        "id": "call_1",
                                        "type": "function",
                                        "function": {"name": "nonexistent_tool", "arguments": "{}"},
                                    }
                                ]
                            }
                        ),
                        _chunk({}, "tool_calls"),
                    ]
                )
            else:
                data = _sse([_chunk({"role": "assistant", "content": "ok"}), _chunk({}, "stop")])
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            self.wfile.write(data)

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


def _definition(providers: FakeProviders, provider: str) -> dict[str, Any]:
    """pi-models.json の provider の定義を写し、送り先だけを偽サーバにする。"""
    definitions = json.loads(PI_MODELS.read_text(encoding="utf-8"))["providers"]
    return {**definitions[provider], "baseUrl": providers.url(provider)}


def _write_agent(sandbox: Sandbox, models: dict[str, Any]) -> None:
    """piodg が要る models.json・tier 設定と、親 Pi が読む pi-superagents の配置を作る。"""
    agent = sandbox.home / ".pi/agent"
    (agent / "extensions/subagent.d/piodg").mkdir(parents=True)
    config = json.loads((DEVCONTAINER / "pi-superagents/piodg.json").read_text(encoding="utf-8"))
    extensions = config["superagents"]["extensions"]
    (agent / "extensions/subagent.d/piodg/config.json").write_text(
        json.dumps({"superagents": {"modelTiers": {}, "extensions": extensions}}), encoding="utf-8"
    )
    installed = next(path for path in extensions if Path(path).name == EXTENSION.name)
    destination = sandbox.home / installed.removeprefix("~/")
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(EXTENSION, destination)
    (agent / "models.json").write_text(json.dumps({"providers": models}), encoding="utf-8")
    install_pi_superagents(agent)


@pytest.fixture
def sandbox(tmp_path: Path, providers: FakeProviders) -> Sandbox:
    box = Sandbox(home=tmp_path / "home with spaces", cwd=tmp_path / "working directory")
    box.cwd.mkdir()
    _write_agent(box, {TARGET: _definition(providers, TARGET)})
    return box


def _run(args: list[str], sandbox: Sandbox) -> subprocess.CompletedProcess[str]:
    env = {
        "HOME": str(sandbox.home),
        "PATH": os.environ["PATH"],
        "PI_OFFLINE": "1",
        "PI_SKIP_VERSION_CHECK": "1",
        "PI_TELEMETRY": "0",
        "OPENDESIGN_GO_API_KEY": "synthetic-secret",
    }
    return subprocess.run(
        args,
        cwd=sandbox.cwd,
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=120,
        check=False,
    )


def _assistants(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [message for message in messages if message.get("role") == "assistant"]


# Break caught: piodg not reading the extension (or the extension not renaming), so that OpenDesign
# Go silently drops the past reasoning Pi resends under the name `reasoning`.
def test_piodg_resends_past_reasoning_as_reasoning_content(sandbox: Sandbox, providers: FakeProviders) -> None:
    result = _run(["zsh", str(PIODG), "--print", "--mode", "json", "--no-session", "Task: reply with ok"], sandbox)
    assert result.returncode == 0, result.stderr
    assert len(providers.requests) >= 2
    assistants = _assistants(providers.messages[0])
    assert [message.get("reasoning_content") for message in assistants] == [THOUGHT]
    assert all("reasoning" not in message for message in assistants)


# Break caught: an old tier configuration silently starting children without the reasoning extension.
def test_piodg_refuses_tier_config_without_the_reasoning_extension(sandbox: Sandbox, providers: FakeProviders) -> None:
    config_file = sandbox.home / ".pi/agent/extensions/subagent.d/piodg/config.json"
    config = json.loads(config_file.read_text(encoding="utf-8"))
    extensions = config["superagents"].pop("extensions")
    config_file.write_text(json.dumps(config), encoding="utf-8")
    args = ["zsh", str(PIODG), "--print", "--mode", "json", "--no-session", "Task: reply with ok"]
    result = _run(args, sandbox)
    assert result.returncode != 0
    assert not providers.requests

    config["superagents"]["extensions"] = extensions
    config_file.write_text(json.dumps(config), encoding="utf-8")
    result = _run(args, sandbox)
    assert result.returncode == 0, result.stderr
    assert providers.requests


# Break caught: the installed tier configuration omitting the extension, so a child Pi silently
# sends past reasoning under the wrong field name.
def test_piodg_child_resends_past_reasoning_as_reasoning_content(tmp_path: Path, providers: FakeProviders) -> None:
    pi = shutil.which("pi")
    assert pi is not None
    child = Sandbox(home=tmp_path / "child home with spaces", cwd=tmp_path / "child working directory")
    child.cwd.mkdir()
    root = DEVCONTAINER.parent
    for script in ("setup_pi_superagents.zsh", "setup_pi_opendesign_go.zsh"):
        setup = _run(["zsh", str(root / "scripts" / script)], child)
        assert setup.returncode == 0, setup.stderr

    agent = child.home / ".pi/agent"
    models_file = agent / "models.json"
    models = json.loads(models_file.read_text(encoding="utf-8"))
    models["providers"][TARGET] = {**_definition(providers, TARGET), "apiKey": "synthetic-secret"}
    models_file.write_text(json.dumps(models), encoding="utf-8")

    config_file = agent / "extensions/subagent.d/piodg/config.json"
    config = json.loads(config_file.read_text(encoding="utf-8"))["superagents"]
    tier = next(iter(config["modelTiers"].values()))
    extensions: list[str] = []
    for path in config["extensions"]:
        expanded = str(child.home / path[2:]) if path.startswith("~/") else path
        extensions.extend(["--extension", expanded])
    result = _run(
        [
            pi,
            "--no-extensions",
            *extensions,
            "--mode",
            "json",
            "-p",
            "--no-session",
            "--models",
            f"{tier['model']}:{tier['thinking']}",
            "Task: reply with ok",
        ],
        child,
    )
    assert result.returncode == 0, result.stderr
    assert len(providers.requests) >= 2
    assistants = _assistants(providers.messages[0])
    assert [message.get("reasoning_content") for message in assistants] == [THOUGHT]
    assert all("reasoning" not in message for message in assistants)


# Break caught: the extension renaming the reasoning of every provider, silently changing what
# other providers receive.
def test_extension_leaves_other_providers_reasoning_unchanged(tmp_path: Path, providers: FakeProviders) -> None:
    pi = shutil.which("pi")
    assert pi is not None
    # provider 名もモデル ID も pi-models.json の定義から導く。対象の provider だけを合成の名前にする。
    other = Sandbox(home=tmp_path / "other home with spaces", cwd=tmp_path / "other working directory")
    other.cwd.mkdir()
    definition = _definition(providers, TARGET)
    _write_agent(other, {OTHER: definition})
    models = cast(list[dict[str, Any]], definition["models"])
    model_id = cast(str, models[0]["id"])
    result = _run(
        [
            pi,
            "--no-extensions",
            "--extension",
            str(EXTENSION),
            "--mode",
            "json",
            "-p",
            "--no-session",
            "--provider",
            OTHER,
            "--model",
            model_id,
            "Task: reply with ok",
        ],
        other,
    )
    assert result.returncode == 0, result.stderr
    assert len(providers.requests) >= 2
    assistants = _assistants(providers.messages[0])
    assert [message.get("reasoning") for message in assistants] == [THOUGHT]
    assert all("reasoning_content" not in message for message in assistants)
