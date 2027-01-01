import io
import unittest
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import patch
from urllib.error import HTTPError

import chess
import chess.pgn
from fastapi import HTTPException

from app.main import (
    build_position_board,
    chesscom_player_name_variants,
    extract_pgn_clock_snapshots,
    fetch_chesscom_archives,
    fetch_chesscom_json,
    fetch_new_chesscom_games,
    fetch_recent_chesscom_games,
    game_summary,
    normalize_chesscom_username,
    position_terminal_status,
    termination_from_pgn,
)


class ChessDrawDetectionTests(unittest.TestCase):
    def test_pgn_clock_comments_are_assigned_to_the_moving_player(self):
        pgn_text = """[Event "Clock test"]
[Site "?"]
[Date "????.??.??"]
[Round "?"]
[White "White"]
[Black "Black"]
[Result "*"]

1. e4 {[%clk 0:04:55.5]} e5 {[%clk 0:04:54.2]} 2. Nf3 {[%clk 0:04:50.0]} *
"""
        clocks = extract_pgn_clock_snapshots(pgn_text)
        self.assertEqual(clocks[1]["clock_white_seconds"], 295.5)
        self.assertIsNone(clocks[1]["clock_black_seconds"])
        self.assertEqual(clocks[2]["clock_white_seconds"], 295.5)
        self.assertEqual(clocks[2]["clock_black_seconds"], 294.2)
        self.assertEqual(clocks[3]["clock_white_seconds"], 290.0)
        self.assertEqual(clocks[3]["clock_black_seconds"], 294.2)

    def test_pgn_termination_detects_threefold_repetition_without_header_reason(self):
        pgn_text = """[Event "Repetition test"]
[Site "?"]
[Date "????.??.??"]
[Round "?"]
[White "White"]
[Black "Black"]
[Result "1/2-1/2"]
[Termination "normal"]

1. Nf3 Nf6 2. Ng1 Ng8 3. Nf3 Nf6 4. Ng1 Ng8 1/2-1/2
"""
        parsed_game = chess.pgn.read_game(io.StringIO(pgn_text))
        self.assertIsNotNone(parsed_game)
        self.assertEqual(termination_from_pgn(parsed_game), "repetition")

    def test_game_summary_replaces_legacy_normal_termination_with_repetition(self):
        pgn_text = """[Event "Repetition test"]
[Site "?"]
[Date "????.??.??"]
[Round "?"]
[White "White"]
[Black "Black"]
[Result "1/2-1/2"]
[Termination "normal"]

1. Nf3 Nf6 2. Ng1 Ng8 3. Nf3 Nf6 4. Ng1 Ng8 1/2-1/2
"""
        game = SimpleNamespace(
            id=1,
            white="White",
            black="Black",
            result="1/2-1/2",
            termination="normal",
            pgn_text=pgn_text,
            event=None,
            game_date=None,
            eco=None,
            opening=None,
            status="completed",
            progress_plies=8,
            total_plies=8,
            analysis_error=None,
            source=None,
            source_username=None,
            created_at=datetime.now(timezone.utc),
        )
        self.assertEqual(game_summary(game)["termination"], "repetition")

    def test_position_analysis_replays_history_to_detect_threefold_repetition(self):
        moves_uci = [
            "g1f3", "g8f6", "f3g1", "f6g8",
            "g1f3", "g8f6", "f3g1", "f6g8",
        ]
        replay = chess.Board()
        for uci in moves_uci:
            replay.push_uci(uci)

        board = build_position_board(
            replay.fen(),
            chess.STARTING_FEN,
            moves_uci,
        )
        self.assertTrue(board.is_repetition(3))
        self.assertEqual(position_terminal_status(board), "repetition")

    def test_stalemate_is_reported_as_terminal(self):
        stalemate_fen = "7k/5Q2/6K1/8/8/8/8/8 b - - 0 1"
        board = build_position_board(stalemate_fen)
        self.assertTrue(board.is_stalemate())
        self.assertEqual(position_terminal_status(board), "stalemate")


class ChessComUsernameTests(unittest.TestCase):
    def test_username_is_normalized_to_lowercase(self):
        self.assertEqual(
            normalize_chesscom_username("MagnusCarlsen"),
            "magnuscarlsen",
        )

    def test_pgn_name_for_magnus_carlsen_is_recognized(self):
        self.assertEqual(
            normalize_chesscom_username("Carlsen,M"),
            "magnuscarlsen",
        )
        self.assertEqual(
            normalize_chesscom_username("Carlsen, M"),
            "magnuscarlsen",
        )
        self.assertEqual(
            normalize_chesscom_username("Magnus Carlsen"),
            "magnuscarlsen",
        )

    def test_unrecognized_comma_name_is_rejected(self):
        with self.assertRaises(HTTPException):
            normalize_chesscom_username("Carlsen,Other")

    def test_archive_endpoint_uses_lowercase_username(self):
        with patch(
            "app.main.fetch_chesscom_json",
            return_value={"archives": []},
        ) as fetch_json:
            self.assertEqual(fetch_chesscom_archives("MagnusCarlsen"), [])
        fetch_json.assert_called_once_with(
            "https://api.chess.com/pub/player/magnuscarlsen/games/archives"
        )

    def test_chesscom_429_retries_once_after_retry_after(self):
        rate_limited = HTTPError(
            "https://api.chess.com/pub/player/example/games/archives",
            429,
            "Too Many Requests",
            {"Retry-After": "0"},
            None,
        )
        successful_response = io.BytesIO(b'{"archives": []}')

        with (
            patch(
                "app.main.urlopen",
                side_effect=[rate_limited, successful_response],
            ) as urlopen_mock,
            patch("app.main.time.sleep") as sleep_mock,
        ):
            result = fetch_chesscom_json(
                "https://api.chess.com/pub/player/example/games/archives"
            )

        self.assertEqual(result, {"archives": []})
        self.assertEqual(urlopen_mock.call_count, 2)
        sleep_mock.assert_called_once_with(1)

    def test_recent_import_skips_known_games_until_it_finds_requested_new_count(self):
        archives = [
            "https://api.chess.com/pub/player/example/games/2026/10",
            "https://api.chess.com/pub/player/example/games/2026/11",
        ]
        archive_data = {
            archives[1]: {
                "games": [
                    {"uuid": "known-1", "end_time": 200, "pgn": "known"},
                    {"uuid": "known-2", "end_time": 190, "pgn": "known"},
                    {"uuid": "new-1", "end_time": 180, "pgn": "new"},
                ]
            },
            archives[0]: {
                "games": [
                    {"uuid": "new-2", "end_time": 170, "pgn": "new"},
                ]
            },
        }

        with (
            patch("app.main.fetch_chesscom_archives", return_value=archives),
            patch(
                "app.main.fetch_chesscom_json",
                side_effect=lambda url: archive_data[url],
            ),
        ):
            games = fetch_recent_chesscom_games(
                "example",
                2,
                {"known-1", "known-2"},
            )

        self.assertEqual(
            {game["uuid"] for game in games},
            {"new-1", "new-2"},
        )

    def test_refresh_does_not_scan_previous_month_for_late_published_games(self):
        archives = [
            "https://api.chess.com/pub/player/example/games/2026/10",
            "https://api.chess.com/pub/player/example/games/2026/11",
            "https://api.chess.com/pub/player/example/games/2026/12",
        ]
        archive_data = {
            archives[2]: {"games": []},
            archives[1]: {"games": []},
            archives[0]: {
                "games": [
                    {
                        "uuid": "late-game",
                        "end_time": int(
                            datetime(2026, 10, 28, tzinfo=timezone.utc).timestamp()
                        ),
                        "pgn": "late",
                    }
                ]
            },
        }

        with (
            patch("app.main.fetch_chesscom_archives", return_value=archives),
            patch(
                "app.main.fetch_chesscom_json",
                side_effect=lambda url: archive_data[url],
            ) as fetch_json,
        ):
            games = fetch_new_chesscom_games(
                "example",
                int(datetime(2026, 11, 15, tzinfo=timezone.utc).timestamp()),
                set(),
            )

        self.assertEqual(games, [])
        self.assertEqual(
            [call.args[0] for call in fetch_json.call_args_list],
            [archives[2], archives[1]],
        )


    def test_refresh_uses_ids_not_timestamp_within_last_scanned_month(self):
        archives = [
            "https://api.chess.com/pub/player/example/games/2025/03",
            "https://api.chess.com/pub/player/example/games/2026/10",
            "https://api.chess.com/pub/player/example/games/2026/11",
            "https://api.chess.com/pub/player/example/games/2026/12",
        ]
        watermark = int(
            datetime(2026, 11, 15, tzinfo=timezone.utc).timestamp()
        )
        archive_data = {
            archives[3]: {"games": [
                {
                    "uuid": "new-december",
                    "end_time": watermark + 86400,
                    "pgn": "new",
                },
                {
                    "uuid": "already-known",
                    "end_time": watermark + 90000,
                    "pgn": "known",
                },
            ]},
            archives[2]: {"games": [
                {
                    "uuid": "newly-visible-before-watermark",
                    "end_time": watermark - 86400,
                    "pgn": "newly published in the latest scanned month",
                },
                {
                    "uuid": "new-november",
                    "end_time": watermark + 3600,
                    "pgn": "new",
                },
            ]},
            archives[1]: {"games": [
                {
                    "uuid": "older-october",
                    "end_time": int(
                        datetime(2026, 10, 28, tzinfo=timezone.utc).timestamp()
                    ),
                    "pgn": "old",
                },
            ]},
            archives[0]: {"games": []},
        }

        with (
            patch("app.main.fetch_chesscom_archives", return_value=archives),
            patch(
                "app.main.fetch_chesscom_json",
                side_effect=lambda url: archive_data[url],
            ) as fetch_json,
        ):
            games = fetch_new_chesscom_games(
                "example",
                watermark,
                {"already-known"},
            )

        self.assertEqual(
            {game["uuid"] for game in games},
            {
                "new-december",
                "newly-visible-before-watermark",
                "new-november",
            },
        )
        # Es werden weiterhin nur der letzte Importmonat und neuere Monate
        # geprüft; ältere Archive bleiben vom normalen Refresh ausgeschlossen.
        self.assertEqual(
            [call.args[0] for call in fetch_json.call_args_list],
            [archives[3], archives[2]],
        )


    def test_player_name_variants_cover_magnus_carlsen_pgn_headers(self):
        self.assertEqual(
            chesscom_player_name_variants("magnuscarlsen"),
            [
                "carlsen, m",
                "carlsen,m",
                "magnus carlsen",
                "magnuscarlsen",
            ],
        )


if __name__ == "__main__":
    unittest.main()
