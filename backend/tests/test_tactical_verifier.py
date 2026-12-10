import unittest

import chess

from app.services.tactical_analyzer import detect_tactical_motifs
from app.services.tactical_verifier import verify_tactical_findings


FORK_FEN = "7k/4Q3/8/8/1n1R4/8/8/1K6 b - - 1 1"
CAPTURE_FEN = "4r1k1/8/8/8/4Q3/8/8/6K1 b - - 0 1"


class TacticalVerifierTests(unittest.TestCase):

    def test_fork_candidate_is_superseded_by_forced_mate_for_player(self):
        findings = detect_tactical_motifs(
            FORK_FEN,
            "b4c6",
        )

        pv = [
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

        verified = verify_tactical_findings(
            FORK_FEN,
            pv,
            findings,
            player_mate=3,
        )

        fork = next(
            finding for finding in verified
            if finding["motif"] == "fork_candidate"
        )

        self.assertEqual(fork["confidence"], "superseded")

    def test_material_capture_survives_best_defense(self):
        findings = detect_tactical_motifs(
            CAPTURE_FEN,
            "e8e4",
        )

        pv = [
            chess.Move.from_uci("e8e4"),
            chess.Move.from_uci("g1f1"),
        ]

        verified = verify_tactical_findings(
            CAPTURE_FEN,
            pv,
            findings,
        )

        capture = next(
            finding for finding in verified
            if finding["motif"] == "material_capture_candidate"
        )

        self.assertEqual(capture["confidence"], "verified")
        self.assertIn("rechnerisches Materialplus", capture["description"])
        self.assertIn("Hauptvariante", capture["description"])

    def test_truncated_line_remains_uncertain(self):
        findings = detect_tactical_motifs(
            FORK_FEN,
            "b4c6",
        )

        verified = verify_tactical_findings(
            FORK_FEN,
            [chess.Move.from_uci("b4c6")],
            findings,
        )

        fork = next(
            finding for finding in verified
            if finding["motif"] == "fork_candidate"
        )

        self.assertEqual(fork["confidence"], "uncertain")

    def test_confirmed_check_is_not_reclassified(self):
        fen = "6k1/8/8/8/4q3/8/8/6K1 b - - 0 1"

        findings = detect_tactical_motifs(
            fen,
            "e4g2",
        )

        verified = verify_tactical_findings(
            fen,
            [chess.Move.from_uci("e4g2")],
            findings,
        )

        check = next(
            finding for finding in verified
            if finding["motif"] == "check"
        )

        self.assertEqual(check["confidence"], "confirmed")


    def test_fork_candidate_is_superseded_when_player_is_forced_mated(self):
        fen = "7k/4Q3/2n5/8/3R4/8/8/1K6 w - - 2 2"

        findings = detect_tactical_motifs(
            fen,
            "e7f6",
            "Qf6+",
        )

        pv = [
            chess.Move.from_uci(uci)
            for uci in (
                "e7f6",
                "h8g8",
                "d4g4",
                "g8h7",
                "f6h4",
            )
        ]

        verified = verify_tactical_findings(
            fen,
            pv,
            findings,
            player_mate=-3,
        )

        fork = next(
            finding for finding in verified
            if finding["motif"] == "fork_candidate"
        )

        self.assertEqual(fork["confidence"], "superseded")
        self.assertIn("zugunsten des Gegners", fork["description"])
        self.assertIn("nicht widerlegt", fork["description"])


if __name__ == "__main__":
    unittest.main()
