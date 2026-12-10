import unittest

import chess

from app.services.move_explanations import build_move_explanation


class MoveExplanationTests(unittest.TestCase):
    def test_blunder_explanation_names_the_piece_and_capture_square(self):
        before_fen = "7r/4k3/8/8/8/8/P7/4K2R w - - 0 1"
        opponent_pv = [
            chess.Move.from_uci("h8h1"),
            chess.Move.from_uci("e1f2"),
            chess.Move.from_uci("e7f6"),
            chess.Move.from_uci("f2g3"),
        ]

        explanation = build_move_explanation(
            classification="blunder",
            before_fen=before_fen,
            move_number=18,
            mover_is_white=True,
            played_move_uci="a2a3",
            played_move_san="a3",
            best_move_san="Rh2",
            opponent_best_move_san="Rxh1+",
            opponent_pv=opponent_pv,
            opponent_pv_san="Rxh1+ Kf2 Kf6 Kg3",
            before_cp_for_mover=0,
            after_cp_for_mover=-300,
            before_mate_for_mover=None,
            after_mate_for_mover=None,
        )

        self.assertIsNotNone(explanation)
        self.assertIn("Turm", explanation)
        self.assertIn("h1", explanation)
        self.assertIn("Rxh1", explanation)
        self.assertIn("Bessere Möglichkeit", explanation)
        self.assertIn("von etwa +0,0 auf -3,0 Bauern", explanation)

    def test_ordinary_move_does_not_get_a_blunder_explanation(self):
        explanation = build_move_explanation(
            classification="good",
            before_fen=chess.STARTING_FEN,
            move_number=1,
            mover_is_white=True,
            played_move_uci="e2e4",
            played_move_san="e4",
            best_move_san="d4",
            opponent_best_move_san="e5",
            opponent_pv=[chess.Move.from_uci("e7e5")],
            opponent_pv_san="e5",
            before_cp_for_mover=0,
            after_cp_for_mover=0,
            before_mate_for_mover=None,
            after_mate_for_mover=None,
        )

        self.assertIsNone(explanation)


if __name__ == "__main__":
    unittest.main()
