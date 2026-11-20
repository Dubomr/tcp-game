"""Game logic: turns, ERROR scenarios, cancelling, score and time limit.

Both programs give the same events to their own Game object, for example
"A PKT 0 0 100 10", "B ERROR", "A TIMEOUT" or "A LIMIT 30", so both of them
always calculate the same score.
"""
from __future__ import annotations

import zlib
from dataclasses import dataclass
from typing import Optional

from .tcp_rules import SIDES, Connection, Packet, other

DEFAULT_LIMIT = 60          # seconds to respond (Rule 3)
MIN_LIMIT, MAX_LIMIT = 5, 3600


@dataclass
class Record:
    """One row of the timeline."""
    kind: str                       # PKT, ERROR, TIMEOUT or INFO
    side: str                       # who sent it / who is concerned
    num: int = 0                    # running number of packets and ERRORs
    pkt: Optional[Packet] = None
    note: str = ""                  # neutral description, shown at once
    cancelled: bool = False         # revealed when the scenario is finished
    impossible: str = ""            # reason, revealed when it is finished
    result: str = ""                # outcome announced with this row


@dataclass
class Pending:
    """An impossible packet whose scenario is not finished yet."""
    offender: str                   # who sent the impossible packet
    snapshot: Connection            # the last valid state, to return to
    index: int                      # position of that packet in `records`
    reason: str
    stage: int = 1                  # 1: victim has to react, 2: victim missed


class Game:
    def __init__(self, limit: int = DEFAULT_LIMIT) -> None:
        self.initial_limit = limit
        self.limit = limit
        self.conn = Connection()        # includes any unresolved packets
        self.pending: Optional[Pending] = None
        self.score = {"A": 0, "B": 0}
        self.records: list[Record] = []
        self.log: list[tuple[str, str]] = []    # (tag, text) shown to players
        self.debug: list[str] = []              # verdicts, never shown
        self.events: list[str] = []
        self.hashes = [0]                       # hashes[i] = hash of events[:i]
        self._num = 0

    # replication
    @property
    def hash(self) -> int:
        return self.hashes[-1]

    @classmethod
    def replay(cls, events, limit: int = DEFAULT_LIMIT) -> "Game":
        game = cls(limit)
        for ev in events:
            game.apply_event(ev)
        return game

    def apply_event(self, event: str) -> bool:
        """Apply one event. Returns False (and changes nothing) if refused."""
        parts = event.split()
        try:
            side, kind = parts[0], parts[1]
            args = [int(x) for x in parts[2:]]
        except (IndexError, ValueError):
            return False
        if side not in SIDES:
            return False
        if kind == "PKT" and len(args) == 4:
            ok = self._packet(side, Packet(*args))
        elif kind == "ERROR" and not args:
            ok = self._error(side)
        elif kind == "TIMEOUT" and not args:
            ok = self._timeout(side)
        elif kind == "LIMIT" and len(args) == 1:
            ok = self._set_limit(side, args[0])
        else:
            ok = False
        if ok:
            canonical = " ".join([side, kind] + [str(a) for a in args])
            self.events.append(canonical)
            self.hashes.append(
                zlib.crc32(f"{self.hash:08x}|{canonical}".encode()))
        return ok

    # turns
    @property
    def started(self) -> bool:
        """True after the first packet or ERROR. The response clock starts then."""
        return self._num > 0

    def must_send(self) -> str:
        return self.conn.must_send()

    def may_send(self) -> set:
        return self.conn.may_send()

    def score_text(self) -> str:
        return f"A {self.score['A']} : {self.score['B']} B"

    def check_packet(self, side: str, pkt: Packet) -> Optional[str]:
        """The background validity check (None = possible)."""
        return self.conn.check(side, pkt)

    # events
    def _packet(self, side: str, pkt: Packet) -> bool:
        if side not in self.may_send():
            return False
        self._num += 1
        rec = Record("PKT", side, self._num, pkt,
                     note=self.conn.describe(side, pkt))
        self.records.append(rec)
        self.log.append(
            ("pkt", f"#{rec.num}  {side} → {other(side)}   {pkt}"))

        p = self.pending
        if p is None:
            reason = self.conn.check(side, pkt)
            self.debug.append(
                f"#{rec.num} {side} {pkt}: "
                + (f"IMPOSSIBLE - {reason}" if reason else "valid"))
            if reason:
                self.pending = Pending(side, self.conn.copy(),
                                       len(self.records) - 1, reason)
            self.conn.apply(side, pkt)
            return True

        # A packet sent while an impossible packet is unresolved. It will be
        # cancelled whatever it contains, so it is not judged.
        self.debug.append(
            f"#{rec.num} {side} {pkt}: follows unresolved impossible packet "
            f"#{self.records[p.index].num}, not judged")
        self.conn.apply(side, pkt)
        if p.stage == 1 and side != p.offender:
            p.stage = 2                               # the victim missed it
        elif p.stage == 2 and side == p.offender:
            self.score["A"] -= 1                      # scenario 3
            self.score["B"] -= 1
            self._resolve(3, rec)
        return True

    def _error(self, side: str) -> bool:
        if side not in self.may_send():
            return False
        self._num += 1
        rec = Record("ERROR", side, self._num)
        self.records.append(rec)
        self.log.append(("error", f"#{rec.num}  {side} → {other(side)}   ERROR"))

        p = self.pending
        if p and p.stage == 1 and side != p.offender:
            self.score[side] += 1                     # scenario 1
            self._resolve(1, rec)
        elif p and p.stage == 2 and side == p.offender:
            self.score[side] += 1                     # scenario 2
            self._resolve(2, rec)
        else:
            self.score[side] -= 1
            rec.result = (f"wrong ERROR: {side} loses 1 point; the ERROR is "
                          f"void and the game continues")
            self.log.append(
                ("result", f"Wrong ERROR: {side} loses 1 point. The ERROR is "
                           f"void and the game continues. "
                           f"Score: {self.score_text()}"))
            self.debug.append(f"#{rec.num} {side} ERROR: wrong")
        return True

    def _resolve(self, scenario: int, rec: Record) -> None:
        """End the scenario: announce the result, cancel packets, go back."""
        p = self.pending
        off, vic = p.offender, other(p.offender)
        first = self.records[p.index]
        first.impossible = p.reason
        cancelled = [r for r in self.records[p.index:] if r.kind == "PKT"]
        for r in cancelled:
            r.cancelled = True
        if len(cancelled) == 1:
            which = f"Packet #{first.num} is cancelled"
        else:
            which = (f"Packets #{first.num}–#{cancelled[-1].num} are "
                     f"cancelled")

        if scenario == 1:
            rec.result = f"{vic} catches it: {vic} gains 1 point"
            outcome = f"{vic} caught it with ERROR: {vic} gains 1 point"
        elif scenario == 2:
            rec.result = f"{vic} missed it, {off} reports it: {off} gains 1 point"
            outcome = (f"{vic} missed it and {off} reported it: "
                       f"{off} gains 1 point")
        else:
            rec.result = "nobody noticed: A and B both lose 1 point"
            outcome = "nobody noticed: A and B both lose 1 point"

        self.conn = p.snapshot
        self.pending = None
        # Normally the offender sends again; after a packet sent into a
        # closed window it is the side that closed the window.
        self.log.append(("result", (
            f"Scenario {scenario}: packet #{first.num} from {off} was "
            f"impossible ({p.reason}). {outcome}. {which}; {self.must_send()} "
            f"sends again from the last valid state. "
            f"Score: {self.score_text()}")))
        self.debug.append(f"scenario {scenario} resolved, back to valid state")

    def _timeout(self, side: str) -> bool:
        if not self.started or side != self.must_send():
            return False
        self.score[side] -= 1
        if self.conn.last_sender == side:
            why = (f"{other(side)} has no window to send into, so {side} had "
                   f"to send again but did not within {self.limit} s")
        else:
            why = f"{side} did not respond within {self.limit} s"
        rec = Record("TIMEOUT", side, result=f"{why}: {side} loses 1 point")
        self.records.append(rec)
        self.log.append(("time", f"Time limit: {why}. {side} loses 1 point. "
                                 f"Score: {self.score_text()}"))
        return True

    def _set_limit(self, side: str, seconds: int) -> bool:
        if not MIN_LIMIT <= seconds <= MAX_LIMIT:
            return False
        self.limit = seconds
        text = f"{side} set the response time limit to {seconds} s"
        self.records.append(Record("INFO", side, result=text))
        self.log.append(("info", text))
        return True
