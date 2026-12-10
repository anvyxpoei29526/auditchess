import unittest

import chess

from app.services.analysis_service import (
    analyse_primary_line,
    build_analysis_limit,
    is_analysis_job_owner,
)
from app.services.move_classification import _best_move_gap_cp


class FakeScore:
    def __init__(self, value):
        self.value = value

    def pov(self, color):
        return self

    def score(self, mate_score=None):
        return self.value


class RecordingEngine:
    def __init__(self, result):
        self.result = result
        self.last_board = None
        self.last_limit = None
        self.last_multipv = None

    def analyse(self, board, limit, multipv=None):
        self.last_board = board
        self.last_limit = limit
        self.last_multipv = multipv
        return self.result


class AnalysisSettingsTests(unittest.TestCase):
    def test_time_limit_uses_selected_seconds(self):
        limit = build_analysis_limit(
            "time",
            seconds=1.7,
            depth=31,
            nodes=2500000,
        )
        self.assertEqual(limit.time, 1.7)
        self.assertIsNone(limit.depth)
        self.assertIsNone(limit.nodes)

    def test_depth_limit_uses_selected_depth(self):
        limit = build_analysis_limit(
            "depth",
            seconds=1.7,
            depth=37,
            nodes=2500000,
        )
        self.assertEqual(limit.depth, 37)

    def test_node_limit_uses_selected_node_count(self):
        limit = build_analysis_limit(
            "nodes",
            seconds=1.7,
            depth=37,
            nodes=2500000,
        )
        self.assertEqual(limit.nodes, 2500000)

    def test_unknown_limit_mode_is_rejected(self):
        with self.assertRaises(ValueError):
            build_analysis_limit(
                "unknown",
                seconds=1.0,
                depth=24,
                nodes=1000000,
            )

    def test_primary_line_passes_multipv_and_returns_first_line(self):
        first_line = {"score": FakeScore(125), "pv": []}
        second_line = {"score": FakeScore(50), "pv": []}
        engine = RecordingEngine([first_line, second_line])
        limit = chess.engine.Limit(depth=32)

        result = analyse_primary_line(
            engine,
            chess.Board(),
            limit,
            multipv=3,
        )

        self.assertEqual(result["score"].value, 125)
        self.assertEqual(result["_multipv_lines"], [first_line, second_line])
        self.assertIs(engine.last_limit, limit)
        self.assertEqual(engine.last_multipv, 3)

    def test_special_move_check_reuses_requested_multi_pv_lines(self):
        engine = RecordingEngine([])
        limit = chess.engine.Limit(depth=29)
        analysis_lines = [
            {
                "pv": [chess.Move.from_uci("h1h2")],
                "score": FakeScore(250),
            },
            {
                "pv": [chess.Move.from_uci("e1d1")],
                "score": FakeScore(-100),
            },
        ]

        gap = _best_move_gap_cp(
            before_fen="4k3/8/8/8/8/8/8/4K2R w - - 0 1",
            played_move="h1h2",
            engine=engine,
            search_limit=limit,
            multipv=2,
            analysis_lines=analysis_lines,
        )

        self.assertEqual(gap, 350)
        self.assertIsNone(engine.last_limit)

    def test_special_move_check_uses_selected_limit_and_two_candidates(self):
        engine = RecordingEngine([
            {
                "pv": [chess.Move.from_uci("h1h2")],
                "score": FakeScore(250),
            },
            {
                "pv": [chess.Move.from_uci("e1d1")],
                "score": FakeScore(-100),
            },
        ])
        limit = chess.engine.Limit(depth=29)

        gap = _best_move_gap_cp(
            before_fen="4k3/8/8/8/8/8/8/4K2R w - - 0 1",
            played_move="h1h2",
            engine=engine,
            search_limit=limit,
            multipv=1,
        )

        self.assertEqual(gap, 350)
        self.assertIs(engine.last_limit, limit)
        self.assertEqual(engine.last_multipv, 2)


class AnalysisJobOwnershipTests(unittest.TestCase):
    def test_current_job_owns_game_when_ids_match(self):
        self.assertTrue(is_analysis_job_owner("job-new", "job-new"))

    def test_superseded_job_loses_write_permission(self):
        self.assertFalse(is_analysis_job_owner("job-new", "job-old"))

    def test_job_without_rq_context_keeps_direct_call_compatibility(self):
        self.assertTrue(is_analysis_job_owner("job-current", None))

    def test_worker_can_claim_game_before_api_stores_job_id(self):
        self.assertTrue(is_analysis_job_owner(None, "job-current"))



if __name__ == "__main__":
    unittest.main()
