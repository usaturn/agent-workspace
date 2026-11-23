"""Pi と pi-superagents の実配置の形をした補助。

ランチャーの起動前の tier の確認（`.devcontainer/pi-superagents-exec.zsh`）は、Pi の SDK で
親 Pi が読み込む pi-superagents を探し、同梱の `default-config.json` の tier も確かめる（#764）。
一時 HOME でその確認を通すテストのために、次の補助を用意する。外部へは通信しない。
実物の SDK の入口は、ヘルパと同じく PATH の Pi の実体から上へ辿って求める。

- `install_pi_superagents`: `pi install npm:@teelicht/pi-superagents` と同じ配置
  （agent dir の `settings.json` の `packages` と `npm/node_modules/@teelicht/pi-superagents/`）
- `write_pi_sdk_package`: CLI は偽で、SDK は PATH の実物の Pi を再 export するパッケージ
- `serve_fake_openai_providers`: localhost の OpenAI 互換サーバ。Pi が過去の思考を再送する内容を記録する
"""

from __future__ import annotations

import json
import shutil
import threading
from collections.abc import Generator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, cast

from tools.test_support.repos import TestSupportError

PI_SUPERAGENTS_SOURCE = "npm:@teelicht/pi-superagents"
_PI_SUPERAGENTS_NAME = "@teelicht/pi-superagents"
_PI_PACKAGE_NAME = "@earendil-works/pi-coding-agent"


def install_pi_superagents(agent_dir: Path, *, model_tiers: Mapping[str, object] | None = None) -> Path:
    """agent_dir に pi-superagents を置き、同梱の `default-config.json` のパスを返す。

    `settings.json` の既存の設定は保ち、`packages` に source が無ければ足す。同梱の tier は
    `model_tiers`（省略すると空。今の判定に tier を足さない）。呼び直すと同梱の設定を置き換える。
    """
    settings_path = agent_dir / "settings.json"
    settings: dict[str, object] = (
        json.loads(settings_path.read_text(encoding="utf-8")) if settings_path.exists() else {}
    )
    packages = cast(list[object], settings.setdefault("packages", []))
    if PI_SUPERAGENTS_SOURCE not in packages:
        packages.append(PI_SUPERAGENTS_SOURCE)
    agent_dir.mkdir(parents=True, exist_ok=True)
    settings_path.write_text(json.dumps(settings), encoding="utf-8")

    package = agent_dir / "npm/node_modules" / _PI_SUPERAGENTS_NAME
    package.mkdir(parents=True, exist_ok=True)
    # Pi は version の無い導入済みの npm package を、設定の版と合わないものとして読み込まない。
    manifest = {
        "name": _PI_SUPERAGENTS_NAME,
        "version": "1.0.0",
        "type": "module",
        "pi": {"extensions": ["./index.ts"]},
    }
    (package / "package.json").write_text(json.dumps(manifest), encoding="utf-8")
    (package / "index.ts").write_text("export default function () {}\n", encoding="utf-8")
    defaults = package / "default-config.json"
    defaults.write_text(json.dumps({"superagents": {"modelTiers": dict(model_tiers or {})}}), encoding="utf-8")
    return defaults


def _real_sdk_entry() -> Path:
    """PATH の Pi の実体から上へ辿った Pi のパッケージの、SDK の入口。"""
    pi = shutil.which("pi")
    if pi is None:
        raise TestSupportError("pi is not on PATH")
    for directory in Path(pi).resolve().parents:
        manifest_path = directory / "package.json"
        if not manifest_path.is_file():
            continue
        manifest = cast(dict[str, object], json.loads(manifest_path.read_text(encoding="utf-8")))
        if manifest.get("name") != _PI_PACKAGE_NAME:
            continue
        # ヘルパと同じく exports["."]（文字列か import）、無ければ main。
        exports = manifest.get("exports")
        exported = cast(dict[str, object], exports).get(".") if isinstance(exports, dict) else exports
        entry = cast(dict[str, object], exported).get("import") if isinstance(exported, dict) else exported
        entry = entry if isinstance(entry, str) else manifest.get("main")
        if isinstance(entry, str):
            return directory / entry
    raise TestSupportError(f"no {_PI_PACKAGE_NAME} package above {pi}")


def write_pi_sdk_package(package_dir: Path, *, overrides: str = "") -> Path:
    """package_dir を、SDK が実物の Pi の再 export になる Pi のパッケージにする。

    `package.json`（name と main）と `sdk.mjs` を書く。`overrides` の JS は `sdk.mjs` の末尾に足し、
    同じ名前の export は再 export より優先される（Pi の更新で SDK が変わった場合を作る）。
    CLI と、Pi の実体から辿るほかのファイルは呼び出し側が置く。`package_dir` を返す。
    """
    package_dir.mkdir(parents=True, exist_ok=True)
    manifest = {"name": _PI_PACKAGE_NAME, "type": "module", "main": "sdk.mjs"}
    (package_dir / "package.json").write_text(json.dumps(manifest), encoding="utf-8")
    reexport = f"export * from {json.dumps(_real_sdk_entry().as_uri())};\n"
    (package_dir / "sdk.mjs").write_text(reexport + overrides, encoding="utf-8")
    return package_dir


@dataclass
class FakeOpenAIProviders:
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


@contextmanager
def serve_fake_openai_providers(thought: str) -> Generator[FakeOpenAIProviders]:
    fake = FakeOpenAIProviders()

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            fake.requests.append(body)
            if len(fake.requests) == 1:
                # 思考と、存在しない関数の tool call を返す。Pi はこれを assistant メッセージにする。
                data = _sse(
                    [
                        _chunk({"role": "assistant", "reasoning": thought}),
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
