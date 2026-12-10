import unittest

import chess

from app.services.tactical_analyzer import detect_tactical_motifs


class TacticalAnalyzerTests(unittest.TestCase):
    """Regressionstests für die taktische Grundanalyse."""

    FORK_FEN = (
        "7k/4Q3/8/8/1n1R4/8/8/1K6 b - - 1 1"
    )

    PIN_FEN = (
        "3r2k1/8/8/8/8/8/4R3/4K3 b - - 0 1"
    )

    CHECK_FEN = (
        "6k1/8/8/8/4q3/8/8/6K1 b - - 0 1"
    )

    DISCOVERED_CHECK_FEN = (
        "4r2k/8/8/8/4n3/8/8/4K3 b - - 0 1"
    )

    CAPTURE_FEN = (
        "4r1k1/8/8/8/4Q3/8/8/6K1 b - - 0 1"
    )

    SINGLE_TARGET_FEN = (
        "k7/8/7R/8/3n4/8/8/K7 b - - 0 1"
    )

    QUIET_FEN = (
        "7k/8/8/8/8/8/1n6/K7 b - - 0 1"
    )

    def detect_legal_move(self, fen: str, uci: str) -> list[dict]:
        board = chess.Board(fen)

        self.assertTrue(
            board.is_valid(),
            f"Ungültige Teststellung: {fen}, Status: {board.status()}",
        )

        move = chess.Move.from_uci(uci)

        self.assertIn(
            move,
            board.legal_moves,
            f"Testzug {uci} ist in der Stellung nicht legal.",
        )

        return detect_tactical_motifs(fen, uci)

    @staticmethod
    def motifs(findings: list[dict]) -> set[str]:
        return {finding["motif"] for finding in findings}

    def test_missing_reply_returns_empty_result(self):
        findings = detect_tactical_motifs(
            chess.Board().fen(),
            None,
        )
        self.assertEqual(findings, [])

    def test_malformed_fen_returns_empty_result(self):
        findings = detect_tactical_motifs(
            "this is not a FEN",
            "e2e4",
        )
        self.assertEqual(findings, [])

    def test_malformed_uci_returns_empty_result(self):
        findings = detect_tactical_motifs(
            self.QUIET_FEN,
            "not-a-move",
        )
        self.assertEqual(findings, [])

    def test_illegal_move_returns_empty_result(self):
        findings = detect_tactical_motifs(
            self.QUIET_FEN,
            "a1a8",
        )
        self.assertEqual(findings, [])

    def test_direct_check_is_confirmed(self):
        findings = self.detect_legal_move(
            self.CHECK_FEN,
            "e4g2",
        )

        checks = [
            finding for finding in findings
            if finding["motif"] == "check"
        ]

        self.assertEqual(len(checks), 1)
        self.assertEqual(checks[0]["attacker_square"], "g2")
        self.assertEqual(checks[0]["confidence"], "confirmed")

    def test_discovered_check_is_detected(self):
        findings = self.detect_legal_move(
            self.DISCOVERED_CHECK_FEN,
            "e4f6",
        )

        checks = [
            finding for finding in findings
            if finding["motif"] == "check"
        ]

        self.assertEqual(len(checks), 1)
        self.assertEqual(
            checks[0]["attacker_square"],
            "e8",
            "Das aufgedeckte Schach muss dem Turm auf e8 zugeordnet werden.",
        )

        self.assertIn("aufgedecktes Schach", checks[0]["description"])
        self.assertIn("muss zuerst", checks[0]["description"])

    def test_capture_is_reported_as_candidate(self):
        findings = self.detect_legal_move(
            self.CAPTURE_FEN,
            "e8e4",
        )

        captures = [
            finding for finding in findings
            if finding["motif"] == "material_capture_candidate"
        ]

        self.assertEqual(len(captures), 1)
        self.assertEqual(captures[0]["confidence"], "candidate")

    def test_fork_with_two_valuable_targets_is_detected(self):
        findings = self.detect_legal_move(
            self.FORK_FEN,
            "b4c6",
        )

        forks = [
            finding for finding in findings
            if finding["motif"] == "fork_candidate"
        ]

        self.assertEqual(len(forks), 1)

        targets = set(forks[0]["target_squares"].split(","))
        self.assertEqual(targets, {"e7", "d4"})

        # Eine geometrische Gabel bleibt ausdrücklich ein Kandidat.
        self.assertEqual(forks[0]["confidence"], "candidate")
        self.assertIn("Springer", forks[0]["description"])
        self.assertIn("Turm", forks[0]["description"])

    def test_single_attacked_piece_is_not_a_fork(self):
        findings = self.detect_legal_move(
            self.SINGLE_TARGET_FEN,
            "d4f5",
        )

        self.assertNotIn("fork_candidate", self.motifs(findings))

    def test_new_absolute_pin_is_detected(self):
        findings = self.detect_legal_move(
            self.PIN_FEN,
            "d8e8",
        )

        pins = [
            finding for finding in findings
            if finding["motif"] == "absolute_pin"
        ]

        self.assertEqual(len(pins), 1)
        self.assertEqual(pins[0]["attacker_square"], "e8")
        self.assertEqual(pins[0]["target_squares"], "e2")
        self.assertEqual(pins[0]["confidence"], "confirmed")
        self.assertIn("König auf e1", pins[0]["description"])
        self.assertIn("nicht frei wegziehen", pins[0]["description"])

    def test_quiet_move_does_not_create_false_finding(self):
        findings = self.detect_legal_move(
            self.QUIET_FEN,
            "b2c4",
        )

        self.assertEqual(findings, [])


    def test_skewer_candidate_with_queen_in_front_of_rook(self):
        fen = "k7/1b6/8/8/r1n2Q1R/8/8/1K6 b - - 0 1"

        findings = self.detect_legal_move(fen, "c4b6")

        skewers = [
            finding for finding in findings
            if finding["motif"] == "skewer_candidate"
        ]

        self.assertEqual(len(skewers), 1)
        self.assertEqual(
            set(skewers[0]["target_squares"].split(",")),
            {"f4", "h4"},
        )
        self.assertEqual(skewers[0]["confidence"], "candidate")
        self.assertIn("Dame", skewers[0]["description"])
        self.assertIn("Turm", skewers[0]["description"])

    def test_moving_slider_does_not_relabel_existing_skewer_as_new(self):
        fen = "k7/1b6/8/8/r4Q1R/8/8/1K6 b - - 0 1"

        findings = self.detect_legal_move(fen, "a4e4")

        self.assertNotIn(
            "skewer_candidate",
            self.motifs(findings),
        )

    def test_existing_slider_line_is_not_reported_as_new_skewer(self):
        fen = "k7/1b6/8/8/r4Q1R/8/8/1K6 b - - 0 1"

        findings = self.detect_legal_move(fen, "b7c8")

        self.assertNotIn(
            "skewer_candidate",
            self.motifs(findings),
        )

    def test_lower_value_piece_in_front_is_not_a_skewer(self):
        fen = "k7/1b6/8/8/r4R1Q/8/8/1K6 b - - 0 1"

        findings = self.detect_legal_move(fen, "a4e4")

        self.assertNotIn(
            "skewer_candidate",
            self.motifs(findings),
        )


    def test_undefended_queen_is_detected(self):
        fen = "4r2k/8/8/8/4Q3/8/8/K7 b - - 0 1"

        findings = self.detect_legal_move(fen, "h8g8")

        hanging = [
            finding for finding in findings
            if finding["motif"] == "hanging_piece_candidate"
        ]

        self.assertEqual(len(hanging), 1)
        self.assertEqual(hanging[0]["attacker_square"], "e8")
        self.assertEqual(hanging[0]["target_squares"], "e4")
        self.assertEqual(hanging[0]["confidence"], "candidate")

    def test_defended_queen_is_not_reported_as_undefended(self):
        fen = "4r2k/8/8/8/4Q3/8/8/4R2K b - - 0 1"

        findings = self.detect_legal_move(fen, "h8g8")

        self.assertNotIn(
            "hanging_piece_candidate",
            self.motifs(findings),
        )

    def test_piece_captured_by_best_reply_is_not_reported_twice(self):
        findings = self.detect_legal_move(
            self.CAPTURE_FEN,
            "e8e4",
        )

        self.assertIn(
            "material_capture_candidate",
            self.motifs(findings),
        )

        self.assertNotIn(
            "hanging_piece_candidate",
            self.motifs(findings),
        )


    def test_check_plus_one_piece_is_described_as_check_fork(self):
        fen = "7k/4Q3/2n5/8/3R4/8/8/1K6 w - - 2 2"

        findings = self.detect_legal_move(fen, "e7f6")

        forks = [
            finding for finding in findings
            if finding["motif"] == "fork_candidate"
        ]

        self.assertEqual(len(forks), 1)
        self.assertIn("Schachgabel", forks[0]["description"])
        self.assertIn("c6", forks[0]["description"])
        self.assertNotIn(
            "mehrere wertvolle Ziele",
            forks[0]["description"],
        )


if __name__ == "__main__":
    unittest.main()
