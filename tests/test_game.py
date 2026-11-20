"""Tests for the game logic: ERROR scenarios, scoring, cancelling, time limit."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tcpgame.game import Game  # noqa: E402


def run(game, events):
    for ev in events:
        assert game.apply_event(ev), f"event refused: {ev}"


START = ["A PKT 0 0 100 10", "B PKT 0 10 100 20"]
BAD = "A PKT 10 20 50 10"  # rwnd 100 -> 50 after receiving 20 bytes: impossible
GOOD = "A PKT 10 20 80 10"


class Scenarios(unittest.TestCase):
    def test_normal_exchange_keeps_score(self):
        g = Game()
        run(g, START + [GOOD])
        self.assertEqual(g.score, {"A": 0, "B": 0})
        self.assertIsNone(g.pending)

    def test_scenario_1_receiver_catches(self):
        g = Game()
        run(g, START + [BAD, "B ERROR"])
        self.assertEqual(g.score, {"A": 0, "B": 1})
        self.assertIsNone(g.pending)
        self.assertTrue(g.records[2].cancelled)
        self.assertTrue(g.records[2].impossible)
        # A sends again from the last valid state
        self.assertEqual(g.must_send(), "A")
        run(g, [GOOD])
        self.assertEqual(g.score, {"A": 0, "B": 1})
        self.assertIsNone(g.pending)

    def test_scenario_2_sender_reports(self):
        g = Game()
        run(g, START + [BAD, "B PKT 20 20 100 5", "A ERROR"])
        self.assertEqual(g.score, {"A": 1, "B": 0})
        self.assertTrue(g.records[2].cancelled)
        self.assertTrue(g.records[3].cancelled)
        self.assertEqual(g.must_send(), "A")
        run(g, [GOOD, "B PKT 20 20 100 5"])
        self.assertIsNone(g.pending)

    def test_scenario_3_nobody_notices(self):
        g = Game()
        run(g, START + [BAD, "B PKT 20 20 100 5", "A PKT 20 25 100 10"])
        self.assertEqual(g.score, {"A": -1, "B": -1})
        self.assertTrue(all(r.cancelled for r in g.records[2:5]))
        self.assertEqual(g.must_send(), "A")
        run(g, [GOOD])
        self.assertIsNone(g.pending)

    def test_roles_swapped(self):
        g = Game()
        run(g, ["A PKT 0 0 100 10", "B PKT 0 10 100 0", "A ERROR"])
        self.assertEqual(g.score, {"A": 1, "B": 0})
        self.assertEqual(g.must_send(), "B")

    def test_wrong_error(self):
        g = Game()
        run(g, START + [GOOD, "B ERROR"])
        self.assertEqual(g.score, {"A": 0, "B": -1})
        # void: B must now send a proper packet, nothing is cancelled
        self.assertEqual(g.must_send(), "B")
        self.assertFalse(any(r.cancelled for r in g.records))
        run(g, ["B PKT 20 20 100 5"])
        self.assertIsNone(g.pending)

    def test_nothing_is_revealed_before_the_scenario_ends(self):
        g = Game()
        run(g, START + [BAD])
        self.assertFalse(g.records[2].impossible)
        self.assertFalse(g.records[2].cancelled)
        shown = " ".join(text for _, text in g.log).lower()
        self.assertNotIn("impossible", shown)

    def test_turn_order_is_enforced(self):
        g = Game()
        self.assertFalse(g.apply_event("B PKT 0 0 100 10"))
        run(g, ["A PKT 0 0 100 10"])
        self.assertFalse(g.apply_event("A PKT 10 0 100 10"))
        self.assertFalse(g.apply_event("A ERROR"))


class TimeLimit(unittest.TestCase):
    def test_side_that_must_send_is_penalised(self):
        g = Game()
        run(g, START)
        self.assertFalse(g.apply_event("B TIMEOUT"))
        run(g, ["A TIMEOUT"])
        self.assertEqual(g.score, {"A": -1, "B": 0})
        self.assertEqual(g.must_send(), "A")

    def test_zero_window_advertiser_is_penalised(self):
        g = Game()
        run(g, ["A PKT 0 0 100 100", "B PKT 0 100 0 10"])
        self.assertEqual(g.must_send(), "B")
        self.assertFalse(g.apply_event("A TIMEOUT"))
        run(g, ["B TIMEOUT"])
        self.assertEqual(g.score, {"A": 0, "B": -1})

    def test_sending_into_zero_window_is_a_catchable_error(self):
        g = Game()
        run(g, ["A PKT 0 0 100 100", "B PKT 0 100 0 10",
                "A PKT 100 10 100 10", "B ERROR"])
        self.assertEqual(g.score, {"A": 0, "B": 1})
        # back to the zero-window state: B still owes the window update
        self.assertEqual(g.must_send(), "B")
        run(g, ["B PKT 10 100 60 10", "A PKT 100 20 100 10"])
        self.assertIsNone(g.pending)

    def test_wrong_error_against_valid_zero_window(self):
        g = Game()
        run(g, ["A PKT 0 0 100 100", "B PKT 0 100 0 10", "A ERROR"])
        self.assertEqual(g.score, {"A": -1, "B": 0})
        self.assertEqual(g.must_send(), "B")

    def test_limit_is_adjustable(self):
        g = Game(limit=60)
        run(g, ["A LIMIT 15"])
        self.assertEqual(g.limit, 15)
        self.assertFalse(g.apply_event("A LIMIT 0"))


class Replication(unittest.TestCase):
    def test_same_events_same_hash_and_score(self):
        events = START + [BAD, "B PKT 20 20 100 5", "A ERROR", GOOD, "B ERROR"]
        g1, g2 = Game(), Game()
        run(g1, events)
        run(g2, events)
        self.assertEqual(g1.hash, g2.hash)
        self.assertEqual(g1.score, g2.score)
        self.assertEqual(g1.score, {"A": 1, "B": -1})

    def test_refused_event_changes_nothing(self):
        g = Game()
        before = g.hash
        self.assertFalse(g.apply_event("B ERROR"))
        self.assertEqual(g.hash, before)
        self.assertEqual(g.events, [])

    def test_replay_prefix(self):
        events = START + [GOOD]
        g = Game.replay(events[:2])
        full = Game.replay(events)
        self.assertEqual(g.hashes[2], full.hashes[2])
        self.assertEqual(len(g.events), 2)


if __name__ == "__main__":
    unittest.main()
