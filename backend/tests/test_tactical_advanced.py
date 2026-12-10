import unittest

import chess

from app.services.tactical_advanced import (
    build_previous_capture_context,
    detect_forced_mate_finding,
    detect_intermezzo_candidate,
)


class TacticalAdvancedTests(unittest.TestCase):

    PREVIOUS_CAPTURE_FEN = (
        "6k1/8/4b3/3B1R2/8/8/8/K7 b - - 0 1"
    )

    MATE_AFTER_KB1_FEN = (
        "7k/4Q3/8/8/1n1R4/8/8/1K6 b - - 1 1"
    )

    MATE_AFTER_NC6_FEN = (
        "7k/4Q3/2n5/8/3R4/8/8/1K6 w - - 2 2"
    )

    WHITE_MATE_PV = [
        chess.Move.from_uci(uci)
        for uci in (
            "b4c6",
            "e7f6",
            "h8g8",
            "d4g4",
            "g8h7",
            "f6h4",
        )
    ]

    BLACK_MATE_PV = [
        chess.Move.from_uci(uci)
        for uci in (
            "e7f6",
            "h8g8",
            "d4g4",
            "g8h7",
            "f6h4",
        )
    ]

    def build_intermezzo_position(self):
        board = chess.Board(self.PREVIOUS_CAPTURE_FEN)

        previous_capture = chess.Move.from_uci("e6d5")
        self.assertIn(previous_capture, board.legal_moves)

        board.push(previous_capture)

        context = build_previous_capture_context(board)

        self.assertIsNotNone(context)

        intermediate_move = chess.Move.from_uci("f5g5")
        self.assertIn(intermediate_move, board.legal_moves)

        board.push(intermediate_move)

        self.assertTrue(board.is_check())

        pv = [
            chess.Move.from_uci("g8f8"),
            chess.Move.from_uci("g5d5"),
        ]

        return board.fen(), context, pv

    def test_intermezzo_candidate_is_detected(self):
        fen, context, pv = self.build_intermezzo_position()

        finding = detect_intermezzo_candidate(
            fen_after_player_move=fen,
            played_move_san="Rg5+",
            played_move_uci="f5g5",
            previous_capture_context=context,
            principal_variation=pv,
        )

        self.assertIsNotNone(finding)
        self.assertEqual(
            finding["motif"],
            "zwischenzug_candidate",
        )
        self.assertEqual(finding["reply_move_san"], "Kf8")
        self.assertEqual(finding["target_squares"], "d5")
        self.assertEqual(finding["confidence"], "candidate")
        self.assertIn("Schach dazwischen", finding["description"])
        self.assertIn("Tempo", finding["description"])

    def test_intermezzo_requires_previous_capture(self):
        fen, _, pv = self.build_intermezzo_position()

        finding = detect_intermezzo_candidate(
            fen,
            "Rg5+",
            "f5g5",
            None,
            pv,
        )

        self.assertIsNone(finding)

    def test_intermezzo_requires_recapture_in_main_line(self):
        fen, context, pv = self.build_intermezzo_position()

        finding = detect_intermezzo_candidate(
            fen,
            "Rg5+",
            "f5g5",
            context,
            pv[:1],
        )

        self.assertIsNone(finding)

    def test_forced_mate_for_player_reaches_checkmate(self):
        finding = detect_forced_mate_finding(
            self.MATE_AFTER_KB1_FEN,
            self.WHITE_MATE_PV,
            mate_for_player=3,
            first_reply_san="Nc6",
        )

        self.assertIsNotNone(finding)
        self.assertEqual(finding["motif"], "forced_mate")
        self.assertEqual(finding["confidence"], "confirmed")
        self.assertIn("Mattfolge für Weiß", finding["description"])
        self.assertIn("Hauptvariante:", finding["description"])

    def test_forced_mate_against_player_reaches_checkmate(self):
        finding = detect_forced_mate_finding(
            self.MATE_AFTER_NC6_FEN,
            self.BLACK_MATE_PV,
            mate_for_player=-3,
            first_reply_san="Qf6+",
        )

        self.assertIsNotNone(finding)
        self.assertEqual(finding["confidence"], "confirmed")
        self.assertIn("Mattfolge für Weiß", finding["description"])
        self.assertIn("Hauptvariante:", finding["description"])

    def test_engine_mate_score_with_truncated_line_is_verified(self):
        finding = detect_forced_mate_finding(
            self.MATE_AFTER_KB1_FEN,
            [chess.Move.from_uci("b4c6")],
            mate_for_player=3,
            first_reply_san="Nc6",
        )

        self.assertIsNotNone(finding)
        self.assertEqual(finding["confidence"], "verified")
        self.assertIn(
            "endet vor dem tatsächlichen Matt",
            finding["description"],
        )

    def test_no_mate_score_returns_no_finding(self):
        finding = detect_forced_mate_finding(
            self.MATE_AFTER_KB1_FEN,
            self.WHITE_MATE_PV,
            mate_for_player=None,
        )

        self.assertIsNone(finding)


if __name__ == "__main__":
    unittest.main()
