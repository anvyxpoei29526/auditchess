import tempfile
import unittest
from pathlib import Path

import chess

from app.services.move_classification import (
    _has_delayed_material_gain,
    classify_move,
    is_book_move,
)


class FakeScore:
    def __init__(self, value):
        self.value = value

    def pov(self, color):
        return self

    def score(self, mate_score=None):
        return self.value


class FakeEngine:
    def __init__(self, lines=None):
        self.lines = lines or [
            {
                "pv": [chess.Move.from_uci("h1h2")],
                "score": FakeScore(200),
            },
            {
                "pv": [chess.Move.from_uci("e1d1")],
                "score": FakeScore(-100),
            },
        ]

    def analyse(self, board, limit, multipv=None):
        return self.lines


class MoveClassificationTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.book_dir = Path(self.temp_dir.name)

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_book_move_from_tsv_is_detected(self):
        (self.book_dir / "a.tsv").write_text(
            "eco\tname\tpgn\n"
            "C20\tTest Opening\t1. e4 e5 2. Nf3\n",
            encoding="utf-8",
        )

        self.assertTrue(
            is_book_move(
                chess.STARTING_FEN,
                "e2e4",
                self.book_dir,
            )
        )

        result = classify_move(
            loss_cp=250,
            played_move="e2e4",
            best_move="d2d4",
            before_fen=chess.STARTING_FEN,
            book_dir=self.book_dir,
        )

        self.assertEqual(result, "book")

    def test_book_classification_stops_after_four_full_moves(self):
        pgn = (
            "1. e4 e5 2. Nf3 Nc6 3. Bc4 Nf6 "
            "4. d3 d6 5. Nc3"
        )
        (self.book_dir / "a.tsv").write_text(
            "eco\tname\tpgn\n"
            f"C00\tTest Opening\t{pgn}\n",
            encoding="utf-8",
        )

        moves = [
            "e2e4", "e7e5", "g1f3", "b8c6",
            "f1c4", "g8f6", "d2d3", "d7d6",
            "b1c3",
        ]

        # Schwarz darf den vierten Zug noch als Buchzug spielen.
        before_black_move_four = chess.Board()
        for uci in moves[:7]:
            before_black_move_four.push_uci(uci)
        self.assertEqual(before_black_move_four.fullmove_number, 4)
        self.assertTrue(
            is_book_move(
                before_black_move_four.fen(),
                "d7d6",
                self.book_dir,
            )
        )

        # Nach vier vollständigen Zugpaaren endet die Buchbewertung.
        before_move_five = chess.Board()
        for uci in moves[:8]:
            before_move_five.push_uci(uci)
        self.assertEqual(before_move_five.fullmove_number, 5)
        self.assertFalse(
            is_book_move(
                before_move_five.fen(),
                "b1c3",
                self.book_dir,
            )
        )

        result = classify_move(
            loss_cp=0,
            played_move="b1c3",
            best_move="c1e3",
            before_cp=0,
            after_cp=0,
            before_fen=before_move_five.fen(),
            book_dir=self.book_dir,
        )
        self.assertEqual(result, "excellent")

    def test_checkmating_move_is_never_classified_as_a_missed_chance(self):
        # Qe8# in einer einfachen Mattstellung. Auch wenn der übergebene
        # Engine-Bestzug abweicht und keine Nachbewertung vorliegt, ist Matt
        # eine erfolgreiche Ausführung und keine verpasste Materialchance.
        fen = "rnbqkbnr/pppp1ppp/8/4p3/6P1/5P2/PPPPP2P/RNBQKBNR b KQkq g3 0 2"
        result = classify_move(
            loss_cp=300,
            played_move="d8h4",
            best_move="d8e7",
            before_cp=0,
            after_cp=None,
            before_fen=fen,
            before_info={"pv": [chess.Move.from_uci("g1f1")]},
            after_info={"pv": []},
            book_dir=self.book_dir,
        )
        self.assertEqual(result, "best")

    def test_best_move_is_preserved(self):
        result = classify_move(
            loss_cp=0,
            played_move="a2a3",
            best_move="a2a3",
            book_dir=self.book_dir,
        )

        self.assertEqual(result, "best")

    def test_probability_based_categories(self):
        cases = [
            (-10, "excellent"),
            (-40, "good"),
            (-70, "inaccuracy"),
            (-150, "mistake"),
            (-300, "mistake"),
        ]

        for after_cp, expected in cases:
            with self.subTest(after_cp=after_cp):
                result = classify_move(
                    loss_cp=abs(after_cp),
                    played_move="a2a3",
                    best_move="b2b3",
                    before_cp=0,
                    after_cp=after_cp,
                    book_dir=self.book_dir,
                )

                self.assertEqual(result, expected)

    def test_black_move_from_white_plus_080_to_plus_171_is_an_inaccuracy(self):
        # Scores are stored from White's perspective. If Black moves and
        # White's score rises from +0.80 to +1.71, Black has worsened by 0.91.
        result = classify_move(
            loss_cp=91,
            played_move="e7e5",
            best_move="b8c6",
            before_cp=80,
            after_cp=171,
            before_fen=chess.STARTING_FEN,
            mover_is_white=False,
            book_dir=self.book_dir,
        )

        self.assertEqual(result, "inaccuracy")

    def test_large_fallback_loss_without_position_proof_is_not_blunder(self):
        result = classify_move(
            loss_cp=300,
            played_move="a2a3",
            best_move="b2b3",
            book_dir=self.book_dir,
        )

        self.assertEqual(result, "mistake")

    def test_evaluation_drop_without_material_opportunity_is_not_miss(self):
        result = classify_move(
            loss_cp=300,
            played_move="a2a3",
            best_move="b2b3",
            before_cp=300,
            after_cp=0,
            book_dir=self.book_dir,
        )

        self.assertEqual(result, "mistake")

    def test_missed_material_gain_is_detected_for_both_sides(self):
        initial_fen = "q6k/8/8/8/8/8/8/R3K3 w - - 0 1"
        best_line_uci = ["a1a8", "h8g7", "e1f2", "g7f6"]
        played_move_uci = "e1f2"
        played_line_uci = ["a8a1", "f2g3", "h8g7", "g3f4"]

        def mirror_uci(uci):
            move = chess.Move.from_uci(uci)
            return chess.Move(
                chess.square_mirror(move.from_square),
                chess.square_mirror(move.to_square),
                promotion=move.promotion,
            ).uci()

        for mirror in (False, True):
            with self.subTest(mirror=mirror):
                if mirror:
                    fen = chess.Board(initial_fen).mirror().fen()
                    best_line = [mirror_uci(move) for move in best_line_uci]
                    played_move = mirror_uci(played_move_uci)
                    played_line = [mirror_uci(move) for move in played_line_uci]
                else:
                    fen = initial_fen
                    best_line = best_line_uci
                    played_move = played_move_uci
                    played_line = played_line_uci

                result = classify_move(
                    loss_cp=0,
                    played_move=played_move,
                    best_move=best_line[0],
                    before_cp=0,
                    after_cp=0,
                    before_fen=fen,
                    mover_is_white=not mirror,
                    before_info={
                        "pv": [chess.Move.from_uci(move) for move in best_line]
                    },
                    after_info={
                        "pv": [chess.Move.from_uci(move) for move in played_line]
                    },
                    book_dir=self.book_dir,
                )

                self.assertEqual(result, "miss")


    def test_miss_is_not_good_when_played_move_wins_a_pawn_but_misses_queen(self):
        fen = "q6k/8/8/3p4/2B5/8/8/R3K3 w - - 0 1"
        best_line = [
            "a1a8",
            "h8g7",
            "c4d5",
            "g7h6",
        ]
        actual_line_after_play = [
            "a8a1",
            "e1f2",
            "h8g7",
            "f2e3",
        ]

        result = classify_move(
            loss_cp=0,
            played_move="c4d5",
            best_move="a1a8",
            before_cp=0,
            after_cp=100,
            before_fen=fen,
            before_info={
                "pv": [chess.Move.from_uci(move) for move in best_line]
            },
            after_info={
                "pv": [
                    chess.Move.from_uci(move)
                    for move in actual_line_after_play
                ]
            },
            book_dir=self.book_dir,
        )

        self.assertEqual(result, "miss")

    def test_single_pawn_loss_is_not_enough_for_blunder(self):
        fen = "r6k/8/8/8/8/8/P7/4K2R w - - 0 1"

        result = classify_move(
            loss_cp=300,
            played_move="a2a3",
            best_move="h1h2",
            before_cp=0,
            after_cp=-300,
            before_fen=fen,
            after_info={
                "pv": [
                    chess.Move.from_uci("a8a3"),
                    chess.Move.from_uci("e1f2"),
                    chess.Move.from_uci("h8g7"),
                    chess.Move.from_uci("f2e1"),
                ]
            },
            book_dir=self.book_dir,
        )

        self.assertEqual(result, "mistake")

    def test_material_loss_in_engine_line_confirms_blunder(self):
        fen = "7r/4k3/8/8/8/8/P7/4K2R w - - 0 1"

        result = classify_move(
            loss_cp=300,
            played_move="a2a3",
            best_move="h1h2",
            before_cp=0,
            after_cp=-300,
            before_fen=fen,
            after_info={
                "pv": [
                    chess.Move.from_uci("h8h1"),
                    chess.Move.from_uci("e1f2"),
                    chess.Move.from_uci("e7f6"),
                    chess.Move.from_uci("f2g3"),
                ]
            },
            book_dir=self.book_dir,
        )

        self.assertEqual(result, "blunder")

    def test_queen_recapture_is_not_brilliant_even_when_queen_is_taken_back(self):
        # Die Dame nimmt auf c3 den zuletzt schlagenden Turm zurück.
        # Der Springer kann die Dame danach schlagen; das macht die
        # gewöhnliche Rücknahme trotzdem nicht zu einem brillanten Opfer.
        fen = "k7/8/8/8/4n3/2r5/3Q4/7K w - - 0 1"
        move = "d2c3"
        reply_line = ["e4c3", "h1g2", "a8a7"]

        result = classify_move(
            loss_cp=0,
            played_move=move,
            best_move=move,
            before_cp=0,
            after_cp=0,
            before_fen=fen,
            before_info={
                "pv": [
                    chess.Move.from_uci(uci)
                    for uci in [move, *reply_line]
                ]
            },
            after_info={
                "pv": [
                    chess.Move.from_uci(uci)
                    for uci in reply_line
                ]
            },
            engine=FakeEngine([
                {
                    "pv": [chess.Move.from_uci(move)],
                    "score": FakeScore(500),
                },
                {
                    "pv": [chess.Move.from_uci("h1g2")],
                    "score": FakeScore(0),
                },
            ]),
            previous_capture_context={"capturer_square": chess.C3},
            book_dir=self.book_dir,
        )

        self.assertEqual(result, "best")

    def test_capture_then_even_exchange_is_not_a_brilliant_sacrifice(self):
        # Bxf6 nimmt einen Springer. Nach ...Qxf6 wird der Läufer
        # geschlagen, die Damen tauschen sich danach auf f6.
        # Das ist ein Abtausch, kein Netto-Figurenopfer.
        fen = "3q2k1/6b1/5n2/4B3/8/5Q2/5P2/4K3 w - - 0 1"
        move = "e5f6"
        reply_line = ["d8f6", "f3f6", "g7f6"]

        result = classify_move(
            loss_cp=3,
            played_move=move,
            best_move=move,
            before_cp=76,
            after_cp=73,
            before_fen=fen,
            before_info={
                "pv": [
                    chess.Move.from_uci(uci)
                    for uci in [move, *reply_line]
                ]
            },
            after_info={
                "pv": [
                    chess.Move.from_uci(uci)
                    for uci in reply_line
                ]
            },
            engine=FakeEngine([
                {
                    "pv": [chess.Move.from_uci(move)],
                    "score": FakeScore(500),
                },
                {
                    "pv": [chess.Move.from_uci("f3f4")],
                    "score": FakeScore(200),
                },
            ]),
            book_dir=self.book_dir,
        )

        self.assertEqual(result, "best")

    def test_brilliant_sacrifice_uses_engine_confirmed_compensation(self):
        fen = "3r3k/q7/8/8/8/p1N5/1P6/R6K w - - 0 1"
        move = "c3d5"
        after_line = ["d8d5", "h1g2", "h8g7"]

        engine = FakeEngine([
            {
                "pv": [chess.Move.from_uci(move)],
                "score": FakeScore(500),
            },
            {
                "pv": [chess.Move.from_uci("h1g2")],
                "score": FakeScore(200),
            },
        ])

        result = classify_move(
            loss_cp=0,
            played_move=move,
            best_move=move,
            before_cp=0,
            after_cp=0,
            before_fen=fen,
            before_info={
                "pv": [chess.Move.from_uci(uci) for uci in [move, *after_line]]
            },
            after_info={
                "pv": [chess.Move.from_uci(uci) for uci in after_line]
            },
            engine=engine,
            book_dir=self.book_dir,
        )

        self.assertEqual(result, "brilliant")

    def test_brilliant_sacrifice_with_delayed_gain_is_still_accepted(self):
        fen = "3r3k/q7/8/8/8/p1N5/1P6/R6K w - - 0 1"
        best_line = [
            "c3d5",
            "d8d5",
            "h1g2",
            "h8h7",
            "g2f3",
            "a3b2",
            "f3f4",
            "h7g6",
            "f4g4",
            "g6h6",
            "a1a7",
        ]
        opponent_line = best_line[1:]

        result = classify_move(
            loss_cp=0,
            played_move="c3d5",
            best_move="c3d5",
            before_cp=0,
            after_cp=0,
            before_fen=fen,
            before_info={
                "pv": [chess.Move.from_uci(move) for move in best_line]
            },
            after_info={
                "pv": [chess.Move.from_uci(move) for move in opponent_line]
            },
            engine=FakeEngine([
                {
                    "pv": [chess.Move.from_uci(move) for move in best_line],
                    "score": FakeScore(500),
                },
                {
                    "pv": [chess.Move.from_uci("a1a2")],
                    "score": FakeScore(0),
                },
            ]),
            book_dir=self.book_dir,
        )

        self.assertEqual(result, "brilliant")

    def test_material_gain_must_first_appear_after_five_full_moves(self):
        early_gain_line = [
            "e2e4",
            "d7d5",
            "e4d5",
            "g8f6",
            "d2d4",
            "f6d5",
            "c2c4",
            "e7e6",
            "b1c3",
            "f8b4",
        ]

        self.assertFalse(
            _has_delayed_material_gain(
                chess.STARTING_FEN,
                [chess.Move.from_uci(move) for move in early_gain_line],
                minimum_plies=10,
            )
        )

    def test_brilliant_requires_a_confirmed_unique_best_move(self):
        fen = "3rk3/8/8/8/8/2N5/8/4K3 w - - 0 1"

        result = classify_move(
            loss_cp=0,
            played_move="c3d5",
            best_move="c3d5",
            before_cp=0,
            after_cp=0,
            before_fen=fen,
            after_info={
                "pv": [
                    chess.Move.from_uci("d8d5"),
                    chess.Move.from_uci("e1f2"),
                    chess.Move.from_uci("e8f7"),
                    chess.Move.from_uci("f2g3"),
                ]
            },
            book_dir=self.book_dir,
        )

        self.assertEqual(result, "best")

    def test_unique_best_move_is_great(self):
        fen = "4k3/8/8/8/8/8/8/4K2R w - - 0 1"

        result = classify_move(
            loss_cp=0,
            played_move="h1h2",
            best_move="h1h2",
            before_cp=0,
            before_fen=fen,
            engine=FakeEngine(),
            book_dir=self.book_dir,
        )

        self.assertEqual(result, "great")

    def test_great_requires_a_gap_of_at_least_150_cp(self):
        fen = "4k3/8/8/8/8/8/8/4K2R w - - 0 1"
        engine = FakeEngine([
            {
                "pv": [chess.Move.from_uci("h1h2")],
                "score": FakeScore(149),
            },
            {
                "pv": [chess.Move.from_uci("e1d1")],
                "score": FakeScore(0),
            },
        ])

        result = classify_move(
            loss_cp=0,
            played_move="h1h2",
            best_move="h1h2",
            before_cp=0,
            before_fen=fen,
            engine=engine,
            book_dir=self.book_dir,
        )

        self.assertEqual(result, "best")

    def test_recapture_is_not_great_even_with_a_large_engine_gap(self):
        fen = "7k/8/8/8/8/2r5/1B6/4K3 w - - 0 1"

        result = classify_move(
            loss_cp=0,
            played_move="b2c3",
            best_move="b2c3",
            before_cp=0,
            after_cp=0,
            before_fen=fen,
            previous_capture_context={"capturer_square": chess.C3},
            engine=FakeEngine([
                {
                    "pv": [chess.Move.from_uci("b2c3")],
                    "score": FakeScore(600),
                },
                {
                    "pv": [chess.Move.from_uci("e1d1")],
                    "score": FakeScore(0),
                },
            ]),
            book_dir=self.book_dir,
        )

        self.assertEqual(result, "best")

    def test_move_immediately_recaptured_is_not_great(self):
        fen = "2r4k/8/2n5/1B6/8/8/8/4K3 w - - 0 1"

        result = classify_move(
            loss_cp=0,
            played_move="b5c6",
            best_move="b5c6",
            before_cp=0,
            after_cp=0,
            before_fen=fen,
            after_info={
                "pv": [chess.Move.from_uci("c8c6")]
            },
            engine=FakeEngine([
                {
                    "pv": [chess.Move.from_uci("b5c6")],
                    "score": FakeScore(600),
                },
                {
                    "pv": [chess.Move.from_uci("e1d1")],
                    "score": FakeScore(0),
                },
            ]),
            book_dir=self.book_dir,
        )

        self.assertEqual(result, "best")

    def test_missed_mate_is_preserved(self):
        result = classify_move(
            loss_cp=100,
            played_move="a2a3",
            best_move="b2b3",
            before_mate=3,
            after_mate=None,
            book_dir=self.book_dir,
        )

        self.assertEqual(result, "missed_mate")

    def test_missed_mate_penalty_scales_with_forced_mate_distance(self):
        cases = [
            (3, "missed_mate"),
            (5, "missed_mate"),
            (6, "mistake"),
            (10, "mistake"),
            (11, "inaccuracy"),
            (18, "inaccuracy"),
        ]

        for mate_distance, expected in cases:
            with self.subTest(mate_distance=mate_distance):
                result = classify_move(
                    loss_cp=100,
                    played_move="a2a3",
                    best_move="b2b3",
                    before_mate=mate_distance,
                    after_mate=None,
                    book_dir=self.book_dir,
                )
                self.assertEqual(result, expected)

    def test_opponents_forced_mate_still_counts_as_missed_mate(self):
        result = classify_move(
            loss_cp=100,
            played_move="a2a3",
            best_move="b2b3",
            before_mate=3,
            after_mate=-2,
            book_dir=self.book_dir,
        )

        self.assertEqual(result, "missed_mate")

    def test_longer_forced_mate_is_not_classified_as_missed_mate(self):
        # A player overlooks mate in 8 but chooses a promotion line that
        # still forces mate, albeit in more moves.
        result = classify_move(
            loss_cp=0,
            played_move="a7a8q",
            best_move="b6c7",
            before_mate=8,
            after_mate=20,
            book_dir=self.book_dir,
        )

        self.assertEqual(result, "good")

    def test_forced_loss_is_preserved(self):
        result = classify_move(
            loss_cp=100,
            played_move="a2a3",
            best_move="b2b3",
            before_mate=-2,
            book_dir=self.book_dir,
        )

        self.assertEqual(result, "forced_loss")


if __name__ == "__main__":
    unittest.main()
