import unittest
from datetime import datetime, timezone
from types import SimpleNamespace

import chess

from app.services.player_analysis_service import (
    _game_chronology_timestamp,
    classify_game_phase,
    build_training_plan,
    build_weakness_report,
)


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


class GameChronologyTests(unittest.TestCase):
    def test_chesscom_end_time_takes_precedence_over_pgn_date(self):
        game = SimpleNamespace(
            external_end_time=1704067200,
            game_date="2026.12.31",
            created_at=datetime(2026, 12, 31, tzinfo=timezone.utc),
        )
        self.assertEqual(_game_chronology_timestamp(game), 1704067200.0)

    def test_pgn_date_is_used_when_no_end_time_exists(self):
        game = SimpleNamespace(
            external_end_time=None,
            game_date="2026.01.02",
            created_at=datetime(2026, 1, 10, tzinfo=timezone.utc),
        )
        expected = datetime(2026, 1, 2, tzinfo=timezone.utc).timestamp()
        self.assertEqual(_game_chronology_timestamp(game), expected)

    def test_import_time_is_fallback_for_missing_pgn_date(self):
        created_at = datetime(2026, 1, 10, 12, 30)
        game = SimpleNamespace(
            external_end_time=None,
            game_date="????.??.??",
            created_at=created_at,
        )
        expected = created_at.replace(tzinfo=timezone.utc).timestamp()
        self.assertEqual(_game_chronology_timestamp(game), expected)


class PlayerWeaknessReportTests(unittest.TestCase):
    def test_report_ranks_evidence_and_explains_small_sample(self):
        report = build_weakness_report(
            classification_counts={
                "miss": 4,
                "missed_mate": 1,
                "blunder": 3,
                "mistake": 5,
                "inaccuracy": 8,
            },
            phase_breakdown=[
                {
                    "phase": "opening",
                    "label": "Eröffnung",
                    "quality_moves": 30,
                    "error_moves": 2,
                    "error_rate_percent": 6.7,
                },
                {
                    "phase": "middlegame",
                    "label": "Mittelspiel",
                    "quality_moves": 40,
                    "error_moves": 10,
                    "error_rate_percent": 25.0,
                },
            ],
            quality_moves=100,
            completed_games=5,
        )

        self.assertEqual(report["data_quality"], "vorläufig")
        self.assertEqual(report["data_quality_label"], "Vorläufige Datenbasis")
        self.assertEqual(report["weaknesses"][0]["key"], "phase_middlegame")
        self.assertEqual(report["weaknesses"][0]["level"], "hoch")
        self.assertTrue(any(
            item["key"] == "tactical_opportunities"
            for item in report["weaknesses"]
        ))
        self.assertLessEqual(len(report["weaknesses"]), 3)

    def test_phase_with_too_few_moves_is_not_called_a_weakness(self):
        report = build_weakness_report(
            classification_counts={},
            phase_breakdown=[
                {
                    "phase": "endgame",
                    "label": "Endspiel",
                    "quality_moves": 7,
                    "error_moves": 6,
                    "error_rate_percent": 85.7,
                },
            ],
            quality_moves=7,
            completed_games=1,
        )

        self.assertEqual(report["weaknesses"], [])
        self.assertEqual(report["data_quality"], "gering")

    def test_training_plan_uses_primary_weakness_and_sets_weekly_targets(self):
        report = {
            "weaknesses": [{
                "title": "Endspiel: Fehlerquote",
                "recommendation": "Endspiele gezielt nachspielen.",
            }],
        }

        plan = build_training_plan(report)

        self.assertEqual(plan["period_days"], 7)
        self.assertEqual(plan["weekly_puzzle_target"], 15)
        self.assertEqual(plan["focus"], "Endspiel: Fehlerquote")
        self.assertEqual(plan["tasks"][1]["description"], "Endspiele gezielt nachspielen.")
        self.assertEqual(len(plan["tasks"]), 4)

    def test_training_plan_has_general_focus_without_detected_weakness(self):
        plan = build_training_plan({"weaknesses": []})

        self.assertEqual(plan["focus"], "Rechendisziplin und Zugkontrolle")
        self.assertEqual(plan["weekly_puzzle_target"], 15)



if __name__ == "__main__":
    unittest.main()
