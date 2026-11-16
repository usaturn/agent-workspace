"""ローカル中継による思考の保持、認証、ストリーミングを検証する。"""

import json
import os
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, cast

import pytest

RELAY = Path(__file__).resolve().parents[3] / ".devcontainer/claude-opendesign-go-relay.py"

CHILD = r"""
import http.client
import json
import os
import sys
from urllib.parse import urlsplit

url = urlsplit(os.environ["ANTHROPIC_BASE_URL"])
token = os.environ["ANTHROPIC_AUTH_TOKEN"]
mode, output = sys.argv[1:3]

def request(method, path, body=None, token_value=None):
    conn = http.client.HTTPConnection(url.hostname, url.port, timeout=15)
    headers = {} if token_value is None else {"Authorization": "Bearer " + token_value}
    if body is not None:
        headers["Content-Type"] = "application/json"
        body = json.dumps(body, ensure_ascii=False).encode()
    conn.request(method, path, body, headers)
    return conn, conn.getresponse()

if mode == "rewrite":
    body = json.loads(sys.argv[3])
    conn, resp = request("POST", "/v1/messages?beta=true", body, token)
    resp.read()
    assert resp.status == 200
    conn.close()
elif mode == "auth":
    statuses = []
    for candidate in (None, "wrong-token"):
        conn, resp = request("POST", "/v1/messages", {}, candidate)
        statuses.append(resp.status)
        resp.read()
        conn.close()
    with open(output, "w") as f:
        json.dump(statuses, f)
else:
    conn, resp = request("POST", "/v1/messages", {}, token)
    assert resp.readline() == b"event: message_start\n"
    with open(output, "w") as f:
        f.write("received")
    resp.read()
    conn.close()
"""


class Upstream(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self) -> None:
        super().__init__(("127.0.0.1", 0), Handler)
        self.requests: list[tuple[str, dict[str, str], bytes]] = []
        self.streaming = False
        self.release = threading.Event()


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    @property
    def upstream(self) -> Upstream:
        return cast(Upstream, self.server)

    def do_POST(self) -> None:
        body = self.rfile.read(int(self.headers.get("Content-Length", "0")))
        self.upstream.requests.append((self.path, dict(self.headers.items()), body))
        self.send_response(200)
        if self.upstream.streaming:
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(b"event: message_start\ndata: {}\n\n")
            self.wfile.flush()
            self.upstream.release.wait(15)
            self.wfile.write(b"event: message_stop\ndata: {}\n\n")
            self.wfile.flush()
            self.close_connection = True
        else:
            self.send_header("Content-Length", "2")
            self.end_headers()
            self.wfile.write(b"{}")

    def log_message(self, format: str, *args: object) -> None:
        pass


@pytest.fixture
def upstream() -> Any:
    server = Upstream()
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server
    finally:
        server.release.set()
        server.shutdown()
        server.server_close()
        thread.join()


def relay_args(upstream: Upstream, tmp_path: Path, mode: str, *args: str) -> list[str]:
    child = tmp_path / "child.py"
    child.write_text(CHILD)
    return [
        sys.executable,
        "-I",
        str(RELAY),
        "--upstream",
        f"http://127.0.0.1:{upstream.server_port}",
        "--",
        sys.executable,
        "-I",
        str(child),
        mode,
        str(tmp_path / "result"),
        *args,
    ]


def relay_env() -> dict[str, str]:
    return {"PATH": os.environ.get("PATH", ""), "CLAUDE_ODG_RELAY_KEY": "synthetic-key"}


def test_relay_sends_tool_turn_thinking_as_text(upstream: Upstream, tmp_path: Path) -> None:
    """ツールのターンだけ思考を保持し、最終回答の思考は変えない。"""
    tool: dict[str, Any] = {"type": "tool_use", "id": "call", "name": "example", "input": {}}
    final = [{"type": "thinking", "thinking": "最終の思考", "signature": "sig"}, {"type": "text", "text": "回答"}]
    body: dict[str, Any] = {
        "messages": [
            {"role": "user", "content": "質問"},
            {
                "role": "assistant",
                "content": [{"type": "thinking", "thinking": "合成の思考\n2 行目", "signature": "sig"}, tool],
            },
            {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "call", "content": "結果"}]},
            {"role": "assistant", "content": final},
            {"role": "user", "content": "続けて"},
        ]
    }
    result = subprocess.run(
        relay_args(upstream, tmp_path, "rewrite", json.dumps(body, ensure_ascii=False)),
        env=relay_env(),
        timeout=60,
        check=False,
    )
    assert result.returncode == 0
    assert len(upstream.requests) == 1
    path, headers, raw = upstream.requests[0]
    assert path == "/v1/messages?beta=true"
    assert headers["Authorization"] == "Bearer synthetic-key"
    messages = json.loads(raw)["messages"]
    assert messages[1]["content"] == [{"type": "text", "text": "合成の思考\n2 行目"}, tool]
    assert messages[3]["content"] == final


def test_relay_rejects_requests_without_session_token(upstream: Upstream, tmp_path: Path) -> None:
    """使い捨てトークンを持たない要求は上流へ送らない。"""
    result = subprocess.run(relay_args(upstream, tmp_path, "auth"), env=relay_env(), timeout=60, check=False)
    assert result.returncode == 0
    assert json.loads((tmp_path / "result").read_text()) == [401, 401]
    assert not upstream.requests


def test_relay_streams_sse_without_buffering(upstream: Upstream, tmp_path: Path) -> None:
    """上流が接続を開いたままでも最初のイベントを子へ届ける。"""
    upstream.streaming = True
    proc = subprocess.Popen(relay_args(upstream, tmp_path, "stream"), env=relay_env())
    try:
        deadline = time.monotonic() + 10
        while not (tmp_path / "result").exists() and time.monotonic() < deadline and proc.poll() is None:
            time.sleep(0.02)
        assert (tmp_path / "result").exists()
    finally:
        upstream.release.set()
        try:
            code = proc.wait(timeout=20)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
            raise
    assert code == 0
