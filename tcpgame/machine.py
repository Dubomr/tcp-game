"""Runs the machine player over a real socket connection (auto mode)."""
from __future__ import annotations

import threading
import time

from . import net
from .bot import Bot
from .game import DEFAULT_LIMIT
from .peer import Peer
from .tcp_rules import Packet


def run_machine(conn, side: str, bot: Bot, limit: int = DEFAULT_LIMIT,
                stop: threading.Event | None = None, echo=None) -> None:
    """Play until the connection ends. Blocks; run it in a thread."""
    peer = Peer(side, conn, limit)
    seen, think_at, shown = -1, None, 0
    while not peer.closed and not (stop is not None and stop.is_set()):
        peer.pump(wait=0.05)
        if echo is not None:
            for _tag, text in peer.game.log[shown:]:
                echo(text)
            shown = len(peer.game.log)
        if peer.version != seen:
            # wait a moment before answering
            seen = peer.version
            think_at = time.monotonic() + min(1.2, peer.game.limit / 4)
        if think_at is not None and time.monotonic() >= think_at and peer.ready:
            think_at = None
            move = bot.decide(peer.game)
            if move == "ERROR":
                peer.send_error()
            elif isinstance(move, Packet):
                peer.send_packet(move.seq, move.ack, move.rwnd, move.length)
    peer.close()


def start_local_machine(human_side: str, bot: Bot, limit: int):
    """Start the machine in a thread and return our connection to it.

    A listens and B connects, like in a normal game.
    """
    srv = net.listen(0, "127.0.0.1")
    port = srv.getsockname()[1]
    stop = threading.Event()
    if human_side == "A":
        threading.Thread(
            target=lambda: run_machine(net.connect("127.0.0.1", port), "B",
                                       bot, limit, stop),
            daemon=True).start()
        return net.accept(srv), stop
    threading.Thread(
        target=lambda: run_machine(net.accept(srv), "A", bot, limit, stop),
        daemon=True).start()
    return net.connect("127.0.0.1", port), stop
