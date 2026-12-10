import unittest
from unittest.mock import patch

from fastapi import HTTPException

from app.main import (
    chesscom_player_name_variants,
    fetch_chesscom_archives,
    normalize_chesscom_username,
)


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
