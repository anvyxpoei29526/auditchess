import unittest
from datetime import datetime, timezone
from types import SimpleNamespace

import chess

from app.services.player_analysis_service import (
    _game_chronology_timestamp,
    classify_game_phase,
    build_training_plan,
    build_weakness_report,
    build_clock_analysis,
    build_opening_repertoire,
    extract_game_clock_samples,
    _clock_text_to_seconds,
    _simple_time_control,
    puzzle_review_interval_days,
    puzzle_review_is_due,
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




class PuzzleSpacedRepetitionTests(unittest.TestCase):
    def test_review_intervals_grow_and_cap_at_thirty_days(self):
        self.assertEqual(puzzle_review_interval_days(1), 1)
        self.assertEqual(puzzle_review_interval_days(2), 2)
        self.assertEqual(puzzle_review_interval_days(3), 4)
        self.assertEqual(puzzle_review_interval_days(4), 8)
        self.assertEqual(puzzle_review_interval_days(5), 16)
        self.assertEqual(puzzle_review_interval_days(6), 30)
        self.assertEqual(puzzle_review_interval_days(20), 30)

    def test_failed_attempts_reduce_the_review_interval(self):
        self.assertEqual(puzzle_review_interval_days(4, 3), 1)
        self.assertEqual(puzzle_review_interval_days(5, 3), 2)
        self.assertEqual(puzzle_review_interval_days(5, 2), 4)

    def test_unscheduled_puzzle_is_due_immediately(self):
        self.assertTrue(puzzle_review_is_due(None, attempts=0, now=datetime(2026, 12, 14, tzinfo=timezone.utc)))

    def test_review_is_not_due_before_its_interval(self):
        solved_at = datetime(2026, 12, 10, 12, tzinfo=timezone.utc)
        now = datetime(2026, 12, 11, 11, 59, tzinfo=timezone.utc)
        self.assertFalse(puzzle_review_is_due(solved_at, attempts=2, now=now))

    def test_review_becomes_due_after_its_interval(self):
        solved_at = datetime(2026, 12, 10, 12, tzinfo=timezone.utc)
        now = datetime(2026, 12, 12, 12, tzinfo=timezone.utc)
        self.assertTrue(puzzle_review_is_due(solved_at, attempts=2, now=now))

    def test_naive_solved_timestamp_is_treated_as_utc(self):
        solved_at = datetime(2026, 12, 10, 12)
        now = datetime(2026, 12, 11, 12, tzinfo=timezone.utc)
        self.assertTrue(puzzle_review_is_due(solved_at, attempts=1, now=now))


class OpeningAndClockAnalysisTests(unittest.TestCase):
    def test_clock_text_formats_are_parsed(self):
        self.assertEqual(_clock_text_to_seconds("0:09:58.3"), 598.3)
        self.assertEqual(_clock_text_to_seconds("2:03"), 123.0)
        self.assertIsNone(_clock_text_to_seconds("0:75:00"))

    def test_only_simple_time_controls_are_supported(self):
        self.assertEqual(_simple_time_control("600+5"), (600.0, 5.0))
        self.assertEqual(_simple_time_control("300"), (300.0, 0.0))
        self.assertIsNone(_simple_time_control("40/7200:3600"))

    def test_pgn_clock_comments_produce_per_move_times(self):
        pgn = """[Event "Clock test"]
[TimeControl "600+5"]
[White "Alice"]
[Black "Bob"]
[Result "*"]

1. e4 {[%clk 0:10:02]} e5 {[%clk 0:10:03]} 2. Nf3 {[%clk 0:10:01]} Nc6 {[%clk 0:10:02]} *
"""
        samples = extract_game_clock_samples(pgn)
        self.assertEqual([item["seconds"] for item in samples], [3.0, 2.0, 6.0, 6.0])
        self.assertEqual([item["color"] for item in samples], ["white", "black", "white", "black"])

    def test_missing_first_clock_sample_is_not_counted_as_one_move(self):
        pgn = """[Event "Partial clocks"]
[TimeControl "600+5"]
[White "Alice"]
[Black "Bob"]
[Result "*"]

1. e4 e5 {[%clk 0:10:02]} 2. Nf3 {[%clk 0:09:50]} Nc6 {[%clk 0:09:55]} 3. Bb5 {[%clk 0:09:47]} *
"""
        samples = extract_game_clock_samples(pgn)
        # Weiß' erste fehlende Uhrannotation wird nicht mit Zug 2 verrechnet.
        # Die beiden späteren, lückenlosen Intervalle bleiben auswertbar.
        self.assertEqual(
            [(item["color"], item["ply"], item["seconds"]) for item in samples],
            [("black", 2, 3.0), ("black", 4, 12.0), ("white", 5, 8.0)],
        )

    def test_missing_clock_comments_return_no_estimates(self):
        pgn = """[Event "No clocks"]
[TimeControl "600+5"]
[Result "*"]

1. e4 e5 *
"""
        self.assertEqual(extract_game_clock_samples(pgn), [])

    def test_opening_repertoire_is_separated_by_side_and_hides_singletons(self):
        games = [
            SimpleNamespace(
                id=1,
                eco="B20",
                opening="Sizilianische Verteidigung: Alapin",
                result="1-0",
            ),
            SimpleNamespace(
                id=2,
                eco="B90",
                opening="Sizilianische Verteidigung: Najdorf",
                result="1-0",
            ),
        ]
        moves_by_game = {
            game.id: [
                SimpleNamespace(color="white", classification="best"),
                SimpleNamespace(color="black", classification="mistake"),
            ]
            for game in games
        }
        report = build_opening_repertoire(
            games,
            moves_by_game,
            {1: ["white"], 2: ["white"]},
        )
        self.assertEqual(len(report), 1)
        self.assertIsNone(report[0]["eco"])
        self.assertEqual(report[0]["eco_codes"], ["B20", "B90"])
        self.assertEqual(report[0]["variants"], 2)
        self.assertEqual(report[0]["color"], "white")
        self.assertEqual(report[0]["games"], 2)
        self.assertEqual(report[0]["score_percentage"], 100.0)
        self.assertEqual(report[0]["error_rate_percent"], 0.0)

    def test_opening_used_once_is_not_in_repertoire(self):
        game = SimpleNamespace(
            id=3,
            eco="B20",
            opening="Sizilianische Verteidigung",
            result="1-0",
        )
        report = build_opening_repertoire(
            [game],
            {3: [SimpleNamespace(color="white", classification="best")]},
            {3: ["white"]},
        )
        self.assertEqual(report, [])

    def test_clock_report_only_counts_the_selected_player_side(self):
        game = SimpleNamespace(
            id=2,
            pgn_text='[Event "Clock test"]\n[TimeControl "600+5"]\n[Result "*"]\n\n1. e4 {[%clk 0:10:02]} e5 {[%clk 0:10:03]} 2. Nf3 {[%clk 0:10:01]} *',
            game_date="2026.12.14",
            white="Alice",
            black="Bob",
        )
        moves = [
            SimpleNamespace(ply=1, color="white", move_number=1, san="e4", classification="good", fen_before=chess.STARTING_FEN),
            SimpleNamespace(ply=2, color="black", move_number=1, san="e5", classification="good", fen_before=chess.STARTING_FEN),
            SimpleNamespace(ply=3, color="white", move_number=2, san="Nf3", classification="best", fen_before=chess.STARTING_FEN),
        ]
        report = build_clock_analysis(
            [game],
            {2: moves},
            {2: ["white"]},
            {2: game},
        )
        self.assertTrue(report["available"])
        self.assertEqual(report["annotated_games"], 1)
        self.assertEqual(report["moves_with_clock"], 2)
        self.assertEqual(report["average_thinking_seconds"], 4.5)
        self.assertEqual(report["median_thinking_seconds"], 4.5)




if __name__ == "__main__":
    unittest.main()
