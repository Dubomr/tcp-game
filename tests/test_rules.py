"""Tests for the TCP-like validity rules (tcpgame/tcp_rules.py)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tcpgame.tcp_rules import Connection, Packet  # noqa: E402


def play(conn, moves):
    """Apply a list of (side, seq, ack, rwnd, length), asserting each is valid."""
    for side, seq, ack, rwnd, length in moves:
        pkt = Packet(seq, ack, rwnd, length)
        reason = conn.check(side, pkt)
        assert reason is None, f"{side} {pkt} unexpectedly impossible: {reason}"
        conn.apply(side, pkt)


# A classic duplicate-ACK and Go-Back-N exchange (packets 1-10).
EXAMPLE = [
    ("A", 0, 0, 100, 10),
    ("B", 0, 10, 100, 20),
    ("A", 10, 20, 100, 10),
    ("B", 20, 10, 100, 5),
    ("A", 20, 25, 100, 10),
    ("B", 25, 10, 100, 5),
    ("A", 30, 30, 100, 10),
    ("B", 30, 10, 100, 5),
    ("A", 10, 35, 100, 10),
    ("B", 35, 20, 100, 5),
]


class DupAckGoBackNExample(unittest.TestCase):
    def test_whole_example_is_valid(self):
        play(Connection(), EXAMPLE)

    def test_after_packet_10_go_back_n_continues_from_20(self):
        c = Connection()
        play(c, EXAMPLE)
        self.assertIsNone(c.check("A", Packet(20, 40, 100, 10)))
        # skipping the data of packets 5 and 7 is not Go-Back-N
        self.assertIsNotNone(c.check("A", Packet(40, 40, 100, 10)))

    def test_retransmission_before_third_duplicate_is_impossible(self):
        c = Connection()
        play(c, EXAMPLE[:6])  # only two duplicates so far
        self.assertIsNotNone(c.check("A", Packet(10, 30, 100, 10)))
        self.assertIsNone(c.check("A", Packet(30, 30, 100, 10)))

    def test_new_data_after_third_duplicate_is_impossible(self):
        c = Connection()
        play(c, EXAMPLE[:8])  # third duplicate received
        self.assertIsNotNone(c.check("A", Packet(40, 35, 100, 10)))
        self.assertIsNone(c.check("A", Packet(10, 35, 100, 10)))

    def test_three_more_duplicates_trigger_another_retransmission(self):
        c = Connection()
        play(c, EXAMPLE[:9])
        play(c, [
            ("B", 35, 10, 100, 5),   # retransmission "lost" again: dup 1
            ("A", 20, 40, 100, 10),  # Go-Back-N keeps resending in order
            ("B", 40, 10, 100, 5),   # dup 2
            ("A", 30, 45, 100, 10),
            ("B", 45, 10, 100, 5),   # dup 3
        ])
        self.assertIsNotNone(c.check("A", Packet(40, 50, 100, 10)))
        self.assertIsNone(c.check("A", Packet(10, 50, 100, 10)))


class DuplicateAcks(unittest.TestCase):
    def test_loss_of_the_very_first_packet(self):
        # both sides start with ack = 0, so repeating it is a duplicate
        c = Connection()
        play(c, [
            ("A", 0, 0, 100, 10),
            ("B", 0, 0, 100, 5),     # 1st duplicate
            ("A", 10, 5, 100, 10),
            ("B", 5, 0, 100, 5),     # 2nd duplicate
            ("A", 20, 10, 100, 10),
        ])
        self.assertIsNotNone(c.check("A", Packet(0, 10, 100, 10)))
        play(c, [("B", 10, 0, 100, 5)])   # 3rd duplicate
        self.assertIsNotNone(c.check("A", Packet(30, 15, 100, 10)))
        self.assertIsNone(c.check("A", Packet(0, 15, 100, 10)))

    def test_window_update_is_not_a_duplicate_ack(self):
        c = Connection()
        play(c, [
            ("A", 0, 0, 100, 100),
            ("B", 0, 100, 0, 10),    # rwnd = 0, everything acknowledged
            ("B", 10, 100, 50, 10),  # window update: same ack, nothing in flight
            ("A", 100, 20, 100, 10),
            ("B", 20, 100, 50, 10),  # loss: 1st duplicate
            ("A", 110, 30, 100, 10),
            ("B", 30, 100, 50, 10),  # 2nd duplicate
        ])
        self.assertIsNone(c.check("A", Packet(120, 40, 100, 10)))
        self.assertIsNotNone(c.check("A", Packet(100, 40, 100, 10)))
        play(c, [("A", 120, 40, 100, 10), ("B", 40, 100, 50, 10)])  # 3rd
        self.assertIsNone(c.check("A", Packet(100, 50, 100, 10)))
        self.assertIsNotNone(c.check("A", Packet(130, 50, 100, 10)))


class SequenceNumbers(unittest.TestCase):
    def test_first_packet(self):
        c = Connection()
        self.assertIsNone(c.check("A", Packet(0, 0, 100, 10)))
        self.assertIsNotNone(c.check("A", Packet(5, 0, 100, 10)))

    def test_gap_and_overlap(self):
        c = Connection()
        play(c, EXAMPLE[:2])
        self.assertIsNotNone(c.check("A", Packet(15, 20, 100, 10)))  # gap
        self.assertIsNotNone(c.check("A", Packet(0, 20, 100, 10)))   # old data
        self.assertIsNotNone(c.check("A", Packet(5, 20, 100, 10)))   # overlap

    def test_retransmission_may_use_another_length(self):
        c = Connection()
        play(c, EXAMPLE[:8])
        self.assertIsNone(c.check("A", Packet(10, 35, 100, 30)))


class AckNumbers(unittest.TestCase):
    def test_ack_beyond_sent_data(self):
        c = Connection()
        play(c, EXAMPLE[:1])
        self.assertIsNotNone(c.check("B", Packet(0, 20, 100, 20)))

    def test_ack_inside_a_packet(self):
        c = Connection()
        play(c, EXAMPLE[:1])
        self.assertIsNotNone(c.check("B", Packet(0, 5, 100, 20)))

    def test_ack_never_decreases(self):
        c = Connection()
        play(c, EXAMPLE[:3])
        self.assertIsNotNone(c.check("B", Packet(20, 0, 100, 5)))

    def test_pretending_loss_is_valid(self):
        c = Connection()
        play(c, EXAMPLE[:3])
        self.assertIsNone(c.check("B", Packet(20, 10, 100, 5)))

    def test_late_arrival_cumulative_jump_is_valid(self):
        c = Connection()
        play(c, EXAMPLE[:5])
        # the "lost" packet shows up late: B may now ack everything, or part
        self.assertIsNone(c.check("B", Packet(25, 30, 100, 5)))
        self.assertIsNone(c.check("B", Packet(25, 20, 100, 5)))

    def test_sender_never_resends_acked_data(self):
        c = Connection()
        play(c, EXAMPLE[:9])
        play(c, [("B", 35, 40, 100, 5)])  # everything arrived after all
        self.assertIsNotNone(c.check("A", Packet(20, 40, 100, 10)))
        self.assertIsNone(c.check("A", Packet(40, 40, 100, 10)))


class Length(unittest.TestCase):
    def test_length_must_be_at_least_one(self):
        c = Connection()
        self.assertIsNotNone(c.check("A", Packet(0, 0, 100, 0)))
        self.assertIsNotNone(c.check("A", Packet(0, 0, 100, -3)))
        self.assertIsNone(c.check("A", Packet(0, 0, 100, 1)))


class ReceiveWindow(unittest.TestCase):
    def test_scenario_1_numbers(self):
        c = Connection()
        play(c, EXAMPLE[:2])
        self.assertIsNotNone(c.check("A", Packet(10, 20, 50, 10)))
        self.assertIsNotNone(c.check("A", Packet(10, 20, 79, 10)))
        self.assertIsNone(c.check("A", Packet(10, 20, 80, 10)))
        self.assertIsNone(c.check("A", Packet(10, 20, 100, 10)))

    def test_rwnd_example_20_then_10(self):
        c = Connection()
        play(c, [
            ("A", 0, 0, 100, 40),
            ("B", 0, 40, 60, 40),
            ("A", 40, 40, 60, 40),
            ("B", 40, 80, 20, 10),   # B's last rwnd is 20
            ("A", 80, 50, 100, 10),  # B receives a 10-byte packet
        ])
        self.assertIsNotNone(c.check("B", Packet(50, 90, 5, 10)))
        for rwnd in (10, 20, 100):
            self.assertIsNone(c.check("B", Packet(50, 90, rwnd, 10)))

    def test_rwnd_range(self):
        c = Connection()
        self.assertIsNotNone(c.check("A", Packet(0, 0, 101, 10)))
        self.assertIsNotNone(c.check("A", Packet(0, 0, 200, 10)))
        self.assertIsNotNone(c.check("A", Packet(0, 0, -1, 10)))

    def test_first_packet_cannot_shrink_window(self):
        c = Connection()
        self.assertIsNotNone(c.check("A", Packet(0, 0, 90, 10)))


class FlowControl(unittest.TestCase):
    def small_window(self):
        c = Connection()
        play(c, [
            ("A", 0, 0, 100, 70),
            ("B", 0, 70, 30, 10),    # small rwnd advertised by B
        ])
        return c

    def test_sender_respects_small_window(self):
        c = self.small_window()
        self.assertIsNotNone(c.check("A", Packet(70, 10, 100, 31)))
        self.assertIsNone(c.check("A", Packet(70, 10, 100, 30)))

    def test_unacked_data_counts_against_the_window(self):
        c = self.small_window()
        play(c, [
            ("A", 70, 10, 100, 20),
            ("B", 10, 70, 30, 10),   # B pretends loss, window still 30
        ])
        # 20 bytes are outstanding, so only 10 more fit
        self.assertIsNotNone(c.check("A", Packet(90, 20, 100, 11)))
        self.assertIsNone(c.check("A", Packet(90, 20, 100, 10)))

    def zero_window(self):
        c = self.small_window()
        play(c, [
            ("A", 70, 10, 100, 30),
            ("B", 10, 100, 0, 10),   # rwnd = 0
        ])
        return c

    def test_zero_window_blocks_the_other_side(self):
        c = self.zero_window()
        self.assertTrue(c.blocked("A"))
        self.assertFalse(c.blocked("B"))
        self.assertIsNotNone(c.check("A", Packet(100, 20, 100, 1)))

    def test_advertiser_of_zero_window_must_send_again(self):
        c = self.zero_window()
        self.assertEqual(c.must_send(), "B")
        self.assertEqual(c.may_send(), {"A", "B"})
        # the window update: same ack, larger window
        self.assertIsNone(c.check("B", Packet(20, 100, 50, 10)))
        c.apply("B", Packet(20, 100, 50, 10))
        self.assertEqual(c.must_send(), "A")
        self.assertEqual(c.may_send(), {"A"})
        self.assertIsNone(c.check("A", Packet(100, 30, 100, 50)))

    def test_normal_turn_order(self):
        c = Connection()
        self.assertEqual(c.must_send(), "A")
        self.assertEqual(c.may_send(), {"A"})
        play(c, EXAMPLE[:1])
        self.assertEqual(c.must_send(), "B")
        self.assertEqual(c.may_send(), {"B"})

    def test_double_zero_window_allows_one_byte_probe(self):
        c = Connection()
        play(c, [
            ("A", 0, 0, 100, 100),   # fills B's window completely
            ("B", 0, 100, 0, 100),   # fills A's window and closes its own
        ])
        self.assertTrue(c.blocked("A"))
        self.assertTrue(c.blocked("B"))
        self.assertEqual(c.must_send(), "B")
        self.assertIsNotNone(c.check("B", Packet(100, 100, 50, 2)))
        self.assertIsNone(c.check("B", Packet(100, 100, 50, 1)))


if __name__ == "__main__":
    unittest.main()
