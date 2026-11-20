"""One side of the game: the Game object plus the messages on the socket.

Messages (one text line each):
    HELLO TCPGAME/1 <limit>                    server -> client
    HELLO TCPGAME/1                            client -> server
    PKT <n> <hash> <seq> <ack> <rwnd> <len>    a packet
    ERROR <n> <hash>
    TIMEOUT <n> <hash>                         did not send in time
    LIMIT <n> <hash> <seconds>                 new time limit
    REJECT <n> <hash>                          message n was not accepted
    BYE

n is the number of the event and hash is a CRC32 of all earlier events.
A message is applied only if both match our own game.
"""
from __future__ import annotations

import queue
import time

from .game import DEFAULT_LIMIT, Game
from .tcp_rules import other

MAGIC = "TCPGAME/1"
EVENT_KINDS = ("PKT", "ERROR", "TIMEOUT", "LIMIT")


class Peer:
    def __init__(self, side: str, conn, limit: int = DEFAULT_LIMIT,
                 clock=time.monotonic) -> None:
        self.side = side                # "A" = server, "B" = client
        self.conn = conn
        self.clock = clock
        self.game = Game(limit)
        self.ready = False              # handshake finished
        self.closed = False
        self.notices: list[str] = []    # local remarks for this player only
        self.version = 0                # grows whenever something changed
        self.turn_started = clock()
        if side == "A":
            conn.send(f"HELLO {MAGIC} {limit}")

    # player moves
    def send_packet(self, seq: int, ack: int, rwnd: int, length: int) -> bool:
        return self._local(f"PKT {seq} {ack} {rwnd} {length}")

    def send_error(self) -> bool:
        return self._local("ERROR")

    def set_limit(self, seconds: int) -> bool:
        return self._local(f"LIMIT {seconds}")

    def my_turn(self) -> bool:
        return (self.ready and not self.closed
                and self.side in self.game.may_send())

    def clock_running(self) -> bool:
        """The response clock starts with the first packet of the game."""
        return self.ready and not self.closed and self.game.started

    def remaining(self) -> float:
        """Seconds left before the side that must send loses a point."""
        return self.game.limit - (self.clock() - self.turn_started)

    def close(self) -> None:
        if not self.closed:
            self.conn.send("BYE")
            self.closed = True
            self._changed()
        self.conn.close()

    # driving
    def pump(self, wait: float = 0.0) -> None:
        """Process received messages and the time limit. Call regularly."""
        try:
            line = self.conn.inbox.get(timeout=wait) if wait else \
                self.conn.inbox.get_nowait()
            while True:
                self._remote(line)
                line = self.conn.inbox.get_nowait()
        except queue.Empty:
            pass
        if (self.clock_running() and self.game.must_send() == self.side
                and self.remaining() <= 0):
            self._local("TIMEOUT")

    # internal
    def _changed(self) -> None:
        self.version += 1

    def _event_applied(self) -> None:
        self.turn_started = self.clock()
        self._changed()

    def _local(self, body: str) -> bool:
        if not self.ready or self.closed:
            return False
        game = self.game
        n, h = len(game.events), game.hash
        if not game.apply_event(f"{self.side} {body}"):
            return False
        kind, _, rest = body.partition(" ")
        self.conn.send(f"{kind} {n} {h:08x}" + (f" {rest}" if rest else ""))
        self._event_applied()
        return True

    def _rewind(self, n: int) -> None:
        self.game = Game.replay(self.game.events[:n], self.game.initial_limit)

    def _notice(self, text: str) -> None:
        self.notices.append(text)
        self._changed()

    def _remote(self, line) -> None:
        if line is None:                       # connection lost
            if not self.closed:
                self.closed = True
                self._notice("The connection to the other player was lost.")
            return
        parts = line.split()
        kind = parts[0]

        if kind == "HELLO":
            if len(parts) < 2 or parts[1] != MAGIC:
                self._notice("The other program speaks a different protocol "
                             "version.")
                return
            if self.ready:
                return                         # a second HELLO changes nothing
            if self.side == "B":
                try:
                    limit = int(parts[2])
                except (IndexError, ValueError):
                    limit = DEFAULT_LIMIT
                self.game = Game(limit)
                self.conn.send(f"HELLO {MAGIC}")
            self.ready = True
            self._event_applied()
            return
        if kind == "BYE":
            self.closed = True
            self._notice("The other player ended the game.")
            return
        if kind not in EVENT_KINDS and kind != "REJECT":
            return
        try:
            n, h = int(parts[1]), int(parts[2], 16)
        except (IndexError, ValueError):
            return
        game = self.game

        if kind == "REJECT":
            # Undo my event n, unless it has been replaced already.
            if (n < len(game.events) and game.hashes[n] == h
                    and game.events[n].startswith(self.side + " ")):
                self._rewind(n)
                self._event_applied()
                self._notice("The other program did not accept your last "
                             "move, so it was undone.")
            return

        event = " ".join([other(self.side), kind] + parts[3:])
        if n == len(game.events) and h == game.hash:
            if game.apply_event(event):
                self._event_applied()
            else:
                self.conn.send(f"REJECT {n} {h:08x}")
                self._notice("A message that breaks the turn order arrived "
                             "and was refused.")
        elif self.side == "B" and n < len(game.events) and game.hashes[n] == h:
            # Both sides sent at the same moment: the server's event counts.
            self._rewind(n)
            if not self.game.apply_event(event):
                self.conn.send(f"REJECT {n} {h:08x}")
            self._event_applied()
            self._notice("Both sides sent at the same moment. The server's "
                         "move counts; your move was discarded.")
        else:
            # The message does not fit our history.
            self.conn.send(f"REJECT {n} {h:08x}")
            if self.side == "A":
                self._notice("Both sides sent at the same moment. Your move "
                             "counts; the other player's was discarded.")
            else:
                self._notice("Received a message that does not fit the game "
                             "history; it was refused.")
