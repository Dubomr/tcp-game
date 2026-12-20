"""Tests for score agreement between the two programs and for the machine."""
import os
import queue
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tcpgame.bot import Bot  # noqa: E402
from tcpgame.game import Game  # noqa: E402
from tcpgame.peer import Peer  # noqa: E402
from tcpgame.tcp_rules import Packet  # noqa: E402


class FakeConn:
    """An in-memory connection whose messages travel only on deliver()."""

    def __init__(self):
        self.inbox = queue.Queue()
        self.sent = []
        self.other = None

    def send(self, line):
        self.sent.append(line)

    def deliver(self):
        for line in self.sent:
            self.other.inbox.put(line)
        self.sent = []

    def close(self):
        pass


class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


def make_pair(limit=60):
    ca, cb = FakeConn(), FakeConn()
    ca.other, cb.other = cb, ca
    clock = Clock()
    a = Peer("A", ca, limit, clock)
    b = Peer("B", cb, 999, clock)
    settle(a, b)
    return a, b, clock


def settle(a, b):
    for _ in range(6):
        a.conn.deliver()
        b.pump()
        b.conn.deliver()
        a.pump()


class Agreement(unittest.TestCase):
    def assert_same(self, a, b):
        self.assertEqual(a.game.events, b.game.events)
        self.assertEqual(a.game.hash, b.game.hash)
        self.assertEqual(a.game.score, b.game.score)

    def test_handshake_passes_the_limit_to_the_client(self):
        a, b, _ = make_pair(limit=45)
        self.assertTrue(a.ready and b.ready)
        self.assertEqual(b.game.limit, 45)

    def test_alternating_moves_stay_in_sync(self):
        a, b, _ = make_pair()
        self.assertTrue(a.send_packet(0, 0, 100, 10))
        self.assertFalse(a.send_packet(10, 0, 100, 10))   # not A's turn
        settle(a, b)
        self.assertTrue(b.send_packet(0, 10, 100, 20))
        settle(a, b)
        self.assertTrue(a.send_packet(10, 20, 50, 10))    # impossible
        settle(a, b)
        self.assertTrue(b.send_error())
        settle(a, b)
        self.assert_same(a, b)
        self.assertEqual(a.game.score, {"A": 0, "B": 1})

    def test_time_limit_is_reported_by_the_side_that_must_send(self):
        a, b, clock = make_pair(limit=30)
        a.send_packet(0, 0, 100, 10)
        settle(a, b)
        clock.now = 29.0
        settle(a, b)
        self.assertEqual(a.game.score, {"A": 0, "B": 0})
        clock.now = 31.0
        settle(a, b)
        self.assert_same(a, b)
        self.assertEqual(a.game.score, {"A": 0, "B": -1})
        clock.now = 62.0          # still silent: the clock restarted
        settle(a, b)
        self.assertEqual(b.game.score, {"A": 0, "B": -2})
        self.assert_same(a, b)

    def test_crossing_moves_server_wins(self):
        a, b, _ = make_pair()
        a.send_packet(0, 0, 100, 100)
        settle(a, b)
        b.send_packet(0, 100, 0, 10)          # rwnd = 0: both may speak now
        settle(a, b)
        self.assertTrue(a.my_turn() and b.my_turn())
        # both send before either message arrives
        self.assertTrue(b.send_packet(10, 100, 50, 10))
        self.assertTrue(a.send_error())
        settle(a, b)
        self.assert_same(a, b)
        self.assertEqual(a.game.events[-1], "A ERROR")
        self.assertEqual(a.game.score, {"A": -1, "B": 0})
        self.assertTrue(b.notices)
        # B simply sends its window update again
        self.assertTrue(b.send_packet(10, 100, 50, 10))
        settle(a, b)
        self.assert_same(a, b)

    def test_limit_change_reaches_both(self):
        a, b, _ = make_pair()
        self.assertTrue(b.set_limit(20))
        settle(a, b)
        self.assertEqual(a.game.limit, 20)
        self.assert_same(a, b)


def self_play(bot_a, bot_b, steps):
    """Let two machines play each other on one referee."""
    game = Game()
    bots = {"A": bot_a, "B": bot_b}
    for _ in range(steps):
        first = game.must_send()
        order = [first] + [s for s in sorted(game.may_send()) if s != first]
        for side in order:
            move = bots[side].decide(game)
            if move is None:
                continue
            if move == "ERROR":
                event = f"{side} ERROR"
            else:
                assert isinstance(move, Packet)
                event = f"{side} PKT {move.fields()}"
            assert game.apply_event(event), event
            break
        else:
            raise AssertionError("deadlock: nobody can move\n"
                                 + "\n".join(game.events[-12:]))
    return game


class MachinePlayer(unittest.TestCase):
    def test_all_switches_off_always_valid(self):
        for seed in range(5):
            g = self_play(Bot("A", False, False, False, seed),
                          Bot("B", False, False, False, seed + 100), 400)
            self.assertEqual(g.score, {"A": 0, "B": 0})
            self.assertFalse(any(r.cancelled for r in g.records))
            self.assertTrue(all(r.pkt.rwnd == 100 and r.pkt.length == 10
                                for r in g.records))

    def test_loss_and_flow_control_never_break_the_rules(self):
        for seed in range(30):
            g = self_play(Bot("A", False, True, True, seed),
                          Bot("B", False, True, True, seed + 100), 600)
            self.assertEqual(g.score, {"A": 0, "B": 0}, g.debug[-6:])
            self.assertFalse(any(r.cancelled for r in g.records))

    def test_pretended_losses_lead_to_retransmissions(self):
        g = self_play(Bot("A", False, True, False, 1),
                      Bot("B", False, True, False, 2), 600)
        notes = " ".join(r.note for r in g.records)
        self.assertIn("3rd duplicate", notes)
        self.assertIn("again", notes)

    def test_max_len_setting(self):
        # all switches off: the smaller of max_len and the free window, nothing at 0
        game = Game()
        bot = Bot("B", False, False, False, max_len=30)
        steps = [("0 0 100 10", ["0 10 100 30"]),
                 ("10 30 70 10", ["30 20 100 30"]),
                 ("20 60 40 10", ["60 30 100 30"]),
                 ("30 90 15 10", ["90 40 100 15"]),
                 ("40 105 0 10", []),
                 ("50 105 100 10", ["105 60 100 30"])]
        for human, expected in steps:
            self.assertTrue(game.apply_event(f"A PKT {human}"), human)
            got = []
            while (move := bot.decide(game)) is not None:
                self.assertIsInstance(move, Packet)
                game.apply_event(f"B PKT {move.fields()}")
                got.append(move.fields())
            self.assertEqual(got, expected, human)
        self.assertEqual(game.score, {"A": 0, "B": 0})

    def test_max_len_is_never_exceeded(self):
        for seed in range(10):
            g = self_play(Bot("A", False, True, True, seed, max_len=7),
                          Bot("B", False, True, True, seed + 100, max_len=7),
                          300)
            self.assertTrue(all(r.pkt.length <= 7 for r in g.records))
            self.assertEqual(g.score, {"A": 0, "B": 0})

    def test_every_trap_is_caught(self):
        for seed in range(30):
            g = self_play(Bot("A", True, True, True, seed),
                          Bot("B", True, True, True, seed + 100), 600)
            traps = sum(1 for r in g.records if r.impossible)
            self.assertGreater(traps, 0)
            self.assertEqual(g.score["A"] + g.score["B"], traps)
            self.assertGreaterEqual(min(g.score.values()), 0)
            self.assertNotIn("wrong", " ".join(g.debug))


if __name__ == "__main__":
    unittest.main()
