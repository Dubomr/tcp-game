"""Machine player for auto mode.

Switches:
    traps  sometimes sends an impossible packet on purpose
    loss   sometimes pretends that a packet was lost
    vary   random packet length and rwnd
max_len is the largest packet the machine sends (default 10). With all three
switches off it always sends valid packets with rwnd 100 and length max_len,
or less if the free window is smaller, and nothing when the window is 0.
"""
from __future__ import annotations

import random
from dataclasses import replace

from .tcp_rules import MAX_RWND, Packet, other

P_TRAP = 0.2        # chance to send an impossible packet on a turn
P_LOSS = 0.2        # chance to pretend an in-order packet was lost
FIXED_LENGTH = 10   # default for max_len
MAX_LEN_LIMIT = MAX_RWND
LENGTHS = (5, 10, 15, 20)


class Bot:
    def __init__(self, side: str, traps: bool = True, loss: bool = True,
                 vary: bool = True, seed=None,
                 max_len: int = FIXED_LENGTH) -> None:
        self.side = side
        self.max_len = max_len
        self.traps = traps
        self.loss = loss
        self.vary = vary
        self.rng = random.Random(seed)
        self.since_trap = 99        # own packets since the last trap
        self.dropped = set()        # seqs it already pretended to lose

    def decide(self, game):
        """Return "ERROR", a Packet, or None when there is nothing to send."""
        me = self.side
        if me not in game.may_send():
            return None
        p = game.pending
        if p is not None:
            if p.stage == 1 and p.offender != me:
                return "ERROR"          # the human sent an impossible packet
            if p.stage == 2 and p.offender == me:
                return "ERROR"          # the human missed our trap
            return None
        if game.must_send() != me:
            return None                 # the human has to send
        good = self._valid_packet(game.conn)
        if good is None:
            return None
        if self.traps and self.since_trap >= 2 and self.rng.random() < P_TRAP:
            trap = self._trap(game.conn, good)
            if trap is not None:
                self.since_trap = 0
                return trap
        self.since_trap += 1
        return good

    # valid moves
    def _valid_packet(self, conn):
        side, rng = self.side, self.rng
        me, peer = conn.ends[side], conn.ends[other(side)]

        # Receiver: Go-Back-N accepts only the byte it is waiting for.
        ack = me.rcv_ack
        for seq, length in me.inbox:
            if seq != ack or length < 1:
                continue                            # out of order: discard
            if (self.loss and seq not in self.dropped
                    and rng.random() < P_LOSS):
                self.dropped.add(seq)               # pretend it was lost
                break
            ack += length
        accepted = ack - me.rcv_ack

        # Receive window: 100 minus what the application has not read yet.
        if self.vary:
            unread = min(MAX_RWND, MAX_RWND - me.rwnd + accepted)
            roll = rng.random()
            if roll < 0.35:
                read = unread
            elif roll < 0.85:
                read = rng.randint(0, unread)
            else:
                read = 0
            rwnd = MAX_RWND - (unread - read)
        else:
            rwnd = MAX_RWND
        if conn.last_sender == side:
            rwnd = MAX_RWND         # window update
        rwnd = min(MAX_RWND, max(rwnd, conn.min_rwnd(side)))

        # Sender: next in-order bytes, at most what the human's window allows.
        seq = me.snd_nxt
        room = conn.usable_window(side)
        if room < 1:
            if conn.last_sender == side and conn.blocked(other(side)):
                length = 1          # both windows closed: one-byte probe
            else:
                return None
        else:
            if seq < me.snd_max:    # going back: keep the old packet sizes
                length = min(b for b in me.bounds if b > seq) - seq
            elif self.vary:
                length = rng.choice([n for n in LENGTHS if n <= self.max_len]
                                    or [self.max_len])
            else:
                length = self.max_len
            length = min(length, self.max_len, room)
        return Packet(seq, ack, rwnd, length)

    # traps
    def _trap(self, conn, good: Packet):
        """Break one rule of the valid packet. Returns None if none fits."""
        side, rng = self.side, self.rng
        me, peer = conn.ends[side], conn.ends[other(side)]
        low = conn.min_rwnd(side)
        room = conn.usable_window(side)

        ideas = [
            replace(good, seq=good.seq + rng.choice((5, 10, 20))),
            replace(good, ack=good.ack + rng.choice((5, 10, 20))),
            replace(good, rwnd=MAX_RWND + rng.choice((10, 50, 100))),
            replace(good, length=0),
        ]
        if low >= 1:                                    # shrink too far
            cut = replace(good, rwnd=low - rng.randint(1, min(low, 30)))
            ideas += [cut, cut]
        if 1 <= room <= 60:                             # ignore the window
            ideas.append(replace(good, length=room + rng.choice((1, 5, 10))))
        earlier = [b for b in me.bounds if b < good.seq]
        if earlier:                                     # early retransmission
            back = replace(good, seq=rng.choice(earlier))
            ideas += [back, back]
        lower = [b for b in peer.bounds if b < me.rcv_ack]
        if lower:                                       # ack goes backwards
            ideas.append(replace(good, ack=rng.choice(lower)))

        rng.shuffle(ideas)
        for pkt in ideas:
            if conn.check(side, pkt) is None:
                continue                                # not impossible
            after = conn.copy()
            after.apply(side, pkt)
            if after.blocked(other(side)):
                continue                # would leave the human unable to move
            return pkt
        return None
