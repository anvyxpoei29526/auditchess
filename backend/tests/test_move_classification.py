import tempfile
import unittest
from pathlib import Path

import chess

from app.services.move_classification import (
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
    def analyse(self, board, limit, multipv=None):
        return [
            {
                "pv": [chess.Move.from_uci("h1h2")],
                "score": FakeScore(200),
            },
            {
                "pv": [chess.Move.from_uci("e1d1")],
                "score": FakeScore(-100),
            },
        ]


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

    def test_large_fallback_loss_without_position_proof_is_not_blunder(self):
        result = classify_move(
            loss_cp=300,
            played_move="a2a3",
            best_move="b2b3",
            book_dir=self.book_dir,
        )

        self.assertEqual(result, "mistake")

    def test_missed_winning_chance_for_white(self):
        result = classify_move(
            loss_cp=300,
            played_move="a2a3",
            best_move="b2b3",
            before_cp=300,
            after_cp=0,
            book_dir=self.book_dir,
        )

        self.assertEqual(result, "miss")

    def test_missed_winning_chance_for_black(self):
        result = classify_move(
            loss_cp=300,
            played_move="a7a6",
            best_move="b7b6",
            before_cp=-300,
            after_cp=0,
            mover_is_white=False,
            book_dir=self.book_dir,
        )

        self.assertEqual(result, "miss")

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

    def test_brilliant_sacrifice(self):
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

        self.assertEqual(result, "brilliant")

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
