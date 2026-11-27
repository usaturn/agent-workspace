"""CONNECT-only proxy on a Unix socket that relays only allow-listed hosts (#1327 harness)."""

from __future__ import annotations

import os
import socket
import sys
import threading
from pathlib import Path

ALLOW = frozenset({("api.anthropic.com", 443)})


def _relay(client: socket.socket, upstream: socket.socket) -> None:
    """Pipe both directions; half-close on EOF, tear down on error, close both sockets at the end."""
    remaining = 2
    lock = threading.Lock()

    def pipe(source: socket.socket, target: socket.socket) -> None:
        nonlocal remaining
        try:
            while data := source.recv(65536):
                target.sendall(data)
        except OSError:
            for sock in (client, upstream):
                try:
                    sock.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
        else:
            try:
                target.shutdown(socket.SHUT_WR)
            except OSError:
                pass
        finally:
            with lock:
                remaining -= 1
                last = remaining == 0
            if last:
                client.close()
                upstream.close()

    threading.Thread(target=pipe, args=(client, upstream), daemon=True).start()
    pipe(upstream, client)


def _handle(client: socket.socket, log: Path, lock: threading.Lock) -> None:
    buffer = b""
    upstream: socket.socket | None = None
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
        _relay(client, upstream)
    except OSError:
        client.close()
        if upstream is not None:
            upstream.close()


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
