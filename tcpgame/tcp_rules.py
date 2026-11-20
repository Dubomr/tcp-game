"""TCP part of the game: packets, connection state and the validity rules.

Rules checked for every packet (see Connection.check):
    L1  length >= 1
    W1  0 <= rwnd <= 100
    W2  rwnd >= last rwnd - bytes received since then
    S1  seq == snd_nxt (in order, goes back after three duplicate ACKs)
    A1  ack >= previous ack
    A2  ack <= highest byte the other side has sent
    A3  ack is on a packet boundary
    F1  seq + length <= last ack received + rwnd of the other side
"""
from __future__ import annotations

import copy
from dataclasses import dataclass
from typing import Optional

INITIAL_RWND = 100     # both sides start with rwnd = 100
MAX_RWND = 100         # the receive buffer never grows beyond its initial size
MIN_LENGTH = 1         # no empty packets in this game
DUP_ACK_LIMIT = 3      # fast retransmit after three duplicate ACKs

SIDES = ("A", "B")


def other(side: str) -> str:
    return "B" if side == "A" else "A"


@dataclass(frozen=True)
class Packet:
    seq: int
    ack: int
    rwnd: int
    length: int

    def __str__(self) -> str:
        return f"seq={self.seq} ack={self.ack} rwnd={self.rwnd} len={self.length}"

    def fields(self) -> str:
        return f"{self.seq} {self.ack} {self.rwnd} {self.length}"


class Endpoint:
    """State of one side of the connection."""

    def __init__(self) -> None:
        # sender
        self.snd_nxt = 0            # the seq this side has to use next
        self.snd_max = 0            # highest byte ever sent, plus one
        self.snd_una = 0            # highest ack number received from the peer
        self.dup_acks = 0           # duplicate ACKs received for snd_una
        self.bounds = {0}           # start/end byte of every packet sent
        # receiver
        self.rcv_ack = 0            # the ack number this side sent last
        self.rwnd = INITIAL_RWND    # the window this side advertised last
        self.rcvd_since_adv = 0     # bytes received since that advertisement
        self.inbox = []             # (seq, length) received since this side sent


class Connection:
    """State of both sides and who sent the last packet."""

    def __init__(self) -> None:
        self.ends = {"A": Endpoint(), "B": Endpoint()}
        self.last_sender = "B"      # so that A opens the game

    def copy(self) -> "Connection":
        return copy.deepcopy(self)

    # turns
    def usable_window(self, side: str) -> int:
        """Bytes `side` may still send: last ack + peer's rwnd - snd_nxt."""
        me, peer = self.ends[side], self.ends[other(side)]
        return me.snd_una + peer.rwnd - me.snd_nxt

    def blocked(self, side: str) -> bool:
        """True if flow control leaves `side` no room for even one byte."""
        return self.usable_window(side) < MIN_LENGTH

    def must_send(self) -> str:
        """Side that has to send now (and gets the time penalty).

        Normally the sides take turns. If the next side has no room in the window
        (for example after rwnd = 0), the last sender has to send again.
        """
        nxt = other(self.last_sender)
        return self.last_sender if self.blocked(nxt) else nxt

    def may_send(self) -> set:
        """Sides allowed to send now. A blocked side may still send ERROR."""
        nxt = other(self.last_sender)
        return {"A", "B"} if self.blocked(nxt) else {nxt}

    def min_rwnd(self, side: str) -> int:
        me = self.ends[side]
        return max(0, me.rwnd - me.rcvd_since_adv)

    # validation
    def check(self, side: str, pkt: Packet) -> Optional[str]:
        """Return None if the packet is possible, else the reason it is not."""
        me, peer = self.ends[side], self.ends[other(side)]
        reasons = []

        # L1 - length
        if pkt.length < MIN_LENGTH:
            reasons.append(
                f"length={pkt.length}: every packet must carry at least "
                f"{MIN_LENGTH} byte")

        # W1, W2 - receive window
        low = self.min_rwnd(side)
        if pkt.rwnd < 0 or pkt.rwnd > MAX_RWND:
            reasons.append(
                f"rwnd={pkt.rwnd}: the receive buffer is {MAX_RWND} bytes, so "
                f"rwnd must stay between 0 and {MAX_RWND}")
        elif pkt.rwnd < low:
            reasons.append(
                f"rwnd={pkt.rwnd}: {side}'s rwnd was {me.rwnd} and it received "
                f"{me.rcvd_since_adv} bytes since, so its next rwnd cannot be "
                f"smaller than {low}")

        # S1 - sequence number
        if pkt.seq != me.snd_nxt:
            if me.snd_nxt < me.snd_max and pkt.seq > me.snd_nxt:
                reasons.append(
                    f"seq={pkt.seq}: after three duplicate ACKs Go-Back-N has "
                    f"to send everything again from byte {me.snd_nxt}, one "
                    f"packet per turn; the next seq must be {me.snd_nxt}")
            elif pkt.seq > me.snd_nxt:
                reasons.append(
                    f"seq={pkt.seq}: sequence numbers cannot jump; bytes "
                    f"{me.snd_nxt}-{pkt.seq - 1} were never sent, the next seq "
                    f"must be {me.snd_nxt}")
            else:
                reasons.append(
                    f"seq={pkt.seq}: old data may only be sent again after "
                    f"{DUP_ACK_LIMIT} duplicate ACKs (so far {me.dup_acks} "
                    f"duplicate(s) of ack={me.snd_una}); the next seq must "
                    f"be {me.snd_nxt}")

        # A1, A2, A3 - acknowledgment number
        if pkt.ack < me.rcv_ack:
            reasons.append(
                f"ack={pkt.ack}: a cumulative ACK never goes backwards "
                f"({side} already acknowledged {me.rcv_ack})")
        elif pkt.ack > peer.snd_max:
            reasons.append(
                f"ack={pkt.ack}: this acknowledges data that was never sent "
                f"({other(side)} has only sent bytes below {peer.snd_max})")
        elif pkt.ack not in peer.bounds:
            reasons.append(
                f"ack={pkt.ack}: an ACK must fall on a packet boundary; no "
                f"packet of {other(side)} ends at byte {pkt.ack}")

        # F1 - flow control
        limit = me.snd_una + peer.rwnd
        if pkt.length >= MIN_LENGTH and pkt.seq + pkt.length > limit:
            # Both windows closed and this side owes the window update: the
            # game has no zero-length packets, so a one-byte probe is allowed.
            probe = (pkt.length == 1 and self.last_sender == side
                     and self.blocked(side) and self.blocked(other(side)))
            if not probe:
                if peer.rwnd == 0:
                    reasons.append(
                        f"{other(side)} advertised rwnd=0, so {side} may not "
                        f"send data until {other(side)} reopens the window")
                else:
                    reasons.append(
                        f"length={pkt.length}: flow control; {other(side)} "
                        f"acknowledged up to byte {me.snd_una} and advertised "
                        f"rwnd={peer.rwnd}, so {side} may not send beyond "
                        f"byte {limit} (this packet ends at byte "
                        f"{pkt.seq + pkt.length})")

        return "; ".join(reasons) if reasons else None

    # effects
    def describe(self, side: str, pkt: Packet) -> str:
        """Short text for the timeline. It must not show if the packet is valid."""
        me, peer = self.ends[side], self.ends[other(side)]
        if pkt.length >= 1:
            text = f"{side} sends bytes {pkt.seq}–{pkt.seq + pkt.length - 1}"
            if pkt.seq < me.snd_max:
                text += " again"
        else:
            text = f"{side} sends no data"
        if pkt.ack == peer.snd_una and peer.snd_max > peer.snd_una:
            nth = ("1st", "2nd", "3rd")[min(peer.dup_acks, 2)]
            text += f"; ack={pkt.ack} again ({nth} duplicate)"
        if pkt.rwnd == 0:
            text += "; window closed (rwnd=0)"
        return text

    def apply(self, side: str, pkt: Packet) -> None:
        """Update the state after `side` sent this packet (no checking here)."""
        me, peer = self.ends[side], self.ends[other(side)]
        end = pkt.seq + max(pkt.length, 0)

        # sender role of `side`
        me.snd_nxt = end
        me.snd_max = max(me.snd_max, end)
        me.bounds.update((pkt.seq, end))
        # receiver role of `side`: it advertises ack and rwnd
        me.rcv_ack = pkt.ack
        me.rwnd = pkt.rwnd
        me.rcvd_since_adv = 0
        me.inbox = []

        # the peer receives the data ...
        peer.rcvd_since_adv += max(pkt.length, 0)
        peer.inbox.append((pkt.seq, pkt.length))
        # ... and, as a sender, processes the ack number
        if pkt.ack > peer.snd_una:
            peer.snd_una = pkt.ack
            peer.dup_acks = 0
            if peer.snd_nxt < pkt.ack:          # never resend acked data
                peer.snd_nxt = pkt.ack
        elif pkt.ack == peer.snd_una and peer.snd_max > peer.snd_una:
            # same ack again although data is in flight: a duplicate ACK
            peer.dup_acks += 1
            if peer.dup_acks >= DUP_ACK_LIMIT:
                # third duplicate: go back to the missing byte. Three more
                # duplicates are needed before the next retransmission.
                peer.snd_nxt = pkt.ack
                peer.dup_acks = 0

        self.last_sender = side
