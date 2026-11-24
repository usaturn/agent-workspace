"""CONNECT-only proxy on a Unix socket that relays only allow-listed hosts (#1327 harness)."""

from __future__ import annotations

import os
import socket
import sys
import threading
from pathlib import Path

ALLOW = frozenset({("api.anthropic.com", 443)})


def _pipe(source: socket.socket, target: socket.socket) -> None:
    try:
        while data := source.recv(65536):
            target.sendall(data)
    except OSError:
        pass
    finally:
        for sock in (source, target):
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass


def _handle(client: socket.socket, log: Path, lock: threading.Lock) -> None:
    buffer = b""
    try:
        while b"\r\n\r\n" not in buffer:
            data = client.recv(4096)
            if not data:
                client.close()
                return
            buffer += data
        words = buffer.split(b"\r\n", 1)[0].decode("latin-1").split()
        method = words[0] if words else "?"
        host, _, port = words[1].rpartition(":") if method == "CONNECT" and len(words) >= 2 else ("", "", "0")
        target = (host, int(port) if port.isdigit() else 0)
        allowed = method == "CONNECT" and target in ALLOW
        with lock, log.open("a", encoding="utf-8") as handle:
            handle.write(f"{method} {host}:{port} {'allow' if allowed else 'deny'}\n")
        if not allowed:
            client.sendall(b"HTTP/1.1 403 Forbidden\r\n\r\n")
            client.close()
            return
        upstream = socket.create_connection(target, timeout=30)
        upstream.settimeout(None)
        client.sendall(b"HTTP/1.1 200 Connection established\r\n\r\n")
        rest = buffer.split(b"\r\n\r\n", 1)[1]
        if rest:
            upstream.sendall(rest)
        threading.Thread(target=_pipe, args=(client, upstream), daemon=True).start()
        _pipe(upstream, client)
    except OSError:
        client.close()


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("usage: allow_proxy.py SOCKET LOG", file=sys.stderr)
        return 2
    path, log = argv[0], Path(argv[1])
    if os.path.exists(path):
        os.unlink(path)
    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    server.bind(path)
    server.listen(64)
    lock = threading.Lock()
    while True:
        client, _ = server.accept()
        threading.Thread(target=_handle, args=(client, log, lock), daemon=True).start()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
