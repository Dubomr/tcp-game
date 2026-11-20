"""The examples and the six graded cases of the project document, end to end."""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

from scenarios import AUTO, TWO_PLAYER  # noqa: E402

from tcpgame.bot import Bot  # noqa: E402
from tcpgame.game import Game  # noqa: E402
from tcpgame.tcp_rules import Packet  # noqa: E402


def machine_moves(game, bot):
    """Let the machine answer until it has nothing more to send."""
    answers = []
    while True:
        move = bot.decide(game)
        if move is None:
            return answers
        if move == "ERROR":
            assert game.apply_event(f"{bot.side} ERROR")
            answers.append("ERROR")
        else:
            assert game.apply_event(f"{bot.side} PKT {move.fields()}")
            answers.append(move.fields())


class TwoPlayerGame(unittest.TestCase):
    """Part 2 of the demo: every packet of both sides is dictated."""

    def test_all_six_cases_in_one_game(self):
        game = Game()
        for case, side, move, kind, sa, sb, _note in TWO_PLAYER:
            where = f"case {case}: {side} {move}"
            pending_before = game.pending is not None
            if move == "WAIT":
                self.assertEqual(game.must_send(), side, where)
                self.assertFalse(
                    game.apply_event(f"{'B' if side == 'A' else 'A'} TIMEOUT"),
                    where)
                self.assertTrue(game.apply_event(f"{side} TIMEOUT"), where)
            elif move == "ERROR":
                self.assertEqual(kind, "error")
                self.assertTrue(game.apply_event(f"{side} ERROR"), where)
            else:
                pkt = Packet(*map(int, move.split()))
                if kind == "reply":
                    self.assertTrue(pending_before, where)
                else:
                    self.assertFalse(pending_before, where)
                    reason = game.check_packet(side, pkt)
                    self.assertEqual(reason is None, kind == "valid",
                                     f"{where}: {reason}")
                self.assertTrue(game.apply_event(f"{side} PKT {move}"), where)
            self.assertEqual(game.score, {"A": sa, "B": sb}, where)
            # the referee stays silent while a scenario is unresolved
            if game.pending is not None:
                self.assertFalse(any(r.impossible or r.cancelled
                                     for r in game.records[game.pending.index:]))
        self.assertIsNone(game.pending)
        self.assertEqual(game.score, {"A": -1, "B": 0})
        cancelled = [r.num for r in game.records if r.cancelled]
        impossible = [r.num for r in game.records if r.impossible]
        self.assertEqual(len(impossible), 4)
        self.assertEqual(len(cancelled), 1 + 1 + 2 + 3)

    def test_wrong_turn_is_refused(self):
        game = Game()
        for _case, side, move, _kind, _sa, _sb, _note in TWO_PLAYER[:3]:
            game.apply_event(f"{side} PKT {move}")
        # after packet 3 it is B's turn: A cannot send two packets in a row
        self.assertFalse(game.apply_event("A PKT 20 20 100 10"))
        self.assertFalse(game.apply_event("A ERROR"))


class AutoModeDemo(unittest.TestCase):
    """Part 1 of the demo: human against the machine, switches off."""

    def test_cases_1_to_5_against_the_machine(self):
        game = Game()
        bot = Bot("B", traps=False, loss=False, vary=False)
        self.assertEqual(machine_moves(game, bot), [])   # the human opens
        for case, move, answer, sa, sb, _note in AUTO:
            where = f"case {case}: human {move}"
            if move == "WAIT":
                self.assertEqual(game.must_send(), "A", where)
                self.assertTrue(game.apply_event("A TIMEOUT"), where)
            elif move == "ERROR":
                self.assertTrue(game.apply_event("A ERROR"), where)
            else:
                self.assertTrue(game.apply_event(f"A PKT {move}"), where)
            got = machine_moves(game, bot)
            self.assertEqual(got, [] if answer == "-" else [answer], where)
            self.assertEqual(game.score, {"A": sa, "B": sb}, where)
            self.assertIsNone(game.pending, where)

    def test_machine_opens_when_the_human_is_the_client(self):
        game = Game()
        bot = Bot("A", traps=False, loss=False, vary=False)
        self.assertEqual(machine_moves(game, bot), ["0 0 100 10"])
        self.assertEqual(machine_moves(game, bot), [])

    def test_machine_reports_its_own_trap_when_the_human_misses_it(self):
        game = Game()
        bot = Bot("B", traps=True, loss=False, vary=False, seed=3)
        human = Bot("A", traps=False, loss=False, vary=False)
        reported = False
        for _ in range(400):
            if game.pending and game.pending.offender == "B":
                # the human "does not notice" and answers normally
                p = game.conn.ends["A"]
                self.assertTrue(game.apply_event(
                    f"A PKT {p.snd_nxt} {p.rcv_ack} 100 1"))
                self.assertEqual(machine_moves(game, bot)[0], "ERROR")
                reported = True
                continue
            move = human.decide(game)
            if move is not None:
                game.apply_event(f"A PKT {move.fields()}")
            machine_moves(game, bot)
        self.assertTrue(reported)
        self.assertGreater(game.score["B"], 0)
        self.assertEqual(game.score["A"], 0)


class DocumentExamples(unittest.TestCase):
    def test_rule_2_scenario_1_with_numbers(self):
        # slide "Rule 2: scenario 1 with numbers"
        game = Game()
        for ev in ("A PKT 0 0 100 10", "B PKT 0 10 100 20",
                   "A PKT 10 20 50 10", "B ERROR", "A PKT 10 20 80 10"):
            self.assertTrue(game.apply_event(ev))
        self.assertEqual(game.score, {"A": 0, "B": 1})
        self.assertIn("cannot be smaller than 80", game.records[2].impossible)
        self.assertTrue(game.records[2].cancelled)
        self.assertFalse(game.records[4].cancelled)
        self.assertIsNone(game.pending)

    def test_pretending_a_loss_changes_no_score(self):
        # slide "Pretending a loss is not ERROR"
        game = Game()
        for ev in ("A PKT 0 0 100 10", "B PKT 0 0 100 5"):
            self.assertTrue(game.apply_event(ev))
        self.assertEqual(game.score, {"A": 0, "B": 0})
        self.assertIsNone(game.pending)

    def test_no_time_penalty_before_the_first_packet(self):
        game = Game()
        self.assertFalse(game.started)
        self.assertFalse(game.apply_event("A TIMEOUT"))
        game.apply_event("A PKT 0 0 100 10")
        self.assertTrue(game.started)
        self.assertTrue(game.apply_event("B TIMEOUT"))


if __name__ == "__main__":
    unittest.main()
