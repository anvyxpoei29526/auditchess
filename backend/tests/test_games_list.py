import unittest
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import Mock, patch

from app.main import get_games


class GamesListTests(unittest.TestCase):
    def _run_list(self, player=None):
        games = [
            SimpleNamespace(
                id=game_id,
                external_end_time=1_700_000_000 + game_id,
                game_date=None,
                created_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
            )
            for game_id in range(1, 151)
        ]
        query = Mock()
        query.filter.return_value = query
        query.all.return_value = games
        db = Mock()
        db.query.return_value = query

        with (
            patch("app.main.game_accuracy_fields", return_value={}),
            patch("app.main.game_summary", side_effect=lambda game: {"id": game.id}),
        ):
            result = get_games(player=player, db=db)

        return result, query

    def test_unfiltered_list_includes_more_than_one_hundred_games(self):
        result, _ = self._run_list()

        self.assertEqual(len(result), 150)
        self.assertEqual(result[0]["id"], 150)
        self.assertEqual(result[-1]["id"], 1)

    def test_player_filtered_list_also_includes_more_than_one_hundred_games(self):
        result, query = self._run_list(player="chessplayer")

        self.assertEqual(len(result), 150)
        query.filter.assert_called_once()


if __name__ == "__main__":
    unittest.main()
