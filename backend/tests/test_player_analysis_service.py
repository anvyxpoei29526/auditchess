import unittest

import chess

from app.services.player_analysis_service import classify_game_phase


class PlayerAnalysisPhaseTests(unittest.TestCase):
    def test_initial_position_is_opening(self):
        self.assertEqual(
            classify_game_phase(chess.STARTING_FEN),
            "opening",
        )

    def test_full_material_after_move_twelve_is_middlegame(self):
        fen = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 18"
        self.assertEqual(
            classify_game_phase(fen),
            "middlegame",
        )

    def test_low_material_queenless_position_is_endgame(self):
        fen = "8/8/8/8/8/2k5/5K2/6R1 w - - 0 42"
        self.assertEqual(
            classify_game_phase(fen),
            "endgame",
        )

    def test_queenless_but_material_rich_position_is_not_automatically_endgame(self):
        fen = "r3k2r/ppp2ppp/2n2n2/3pp3/3PP3/2N2N2/PPP2PPP/R3K2R w KQkq - 0 14"
        self.assertEqual(
            classify_game_phase(fen),
            "middlegame",
        )

    def test_invalid_fen_falls_back_to_middlegame(self):
        self.assertEqual(
            classify_game_phase("not a FEN"),
            "middlegame",
        )


if __name__ == "__main__":
    unittest.main()
