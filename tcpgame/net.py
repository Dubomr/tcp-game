"""Socket layer: one TCP connection that carries text lines."""
from __future__ import annotations

import os
import queue
import socket
import threading

DEFAULT_PORT = 5000


class Conn:
    """Connected socket. A thread reads lines into inbox (None = closed)."""

    def __init__(self, sock: socket.socket) -> None:
        self.sock = sock
        self.inbox: queue.Queue = queue.Queue()
        self.alive = True
        try:
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        except OSError:
            pass
        sock.settimeout(None)
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self) -> None:
        buf = b""
        try:
            while True:
                data = self.sock.recv(4096)
                if not data:
                    break
                buf += data
                while b"\n" in buf:
                    line, buf = buf.split(b"\n", 1)
                    text = line.decode("utf-8", "replace").strip()
                    if text:
                        self.inbox.put(text)
        except OSError:
            pass
        self.alive = False
        self.inbox.put(None)

    def send(self, line: str) -> None:
        try:
            self.sock.sendall((line + "\n").encode("utf-8"))
        except OSError:
            self.alive = False

    def close(self) -> None:
        self.alive = False
        try:
            self.sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        try:
            self.sock.close()
        except OSError:
            pass


def listen(port: int = DEFAULT_PORT, host: str = "") -> socket.socket:
    """Open the server's listening socket (port 0 picks a free port)."""
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    if os.name != "nt":     # on Linux/macOS a closed port stays busy otherwise
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind((host, port))
    srv.listen(1)
    return srv


def accept(srv: socket.socket) -> Conn:
    """Wait for the client, then stop listening."""
    sock, _addr = srv.accept()
    srv.close()
    return Conn(sock)


def connect(host: str, port: int = DEFAULT_PORT, timeout: float = 8.0) -> Conn:
    return Conn(socket.create_connection((host, port), timeout=timeout))


def local_addresses() -> list[str]:
    """IPv4 addresses of this computer, shown on the server screen."""
    found = []
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None,
                                       socket.AF_INET):
            ip = info[4][0]
            if ip not in found and not ip.startswith("127."):
                found.append(ip)
    except OSError:
        pass
    return found
