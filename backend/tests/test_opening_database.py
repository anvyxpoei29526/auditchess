import unittest

from app.services.opening_database import (
    get_opening_database_stats,
    resolve_opening,
)


class OpeningDatabaseTests(unittest.TestCase):
    def test_reference_contains_complete_eco_code_range_and_many_variations(self):
        stats = get_opening_database_stats()
        self.assertGreaterEqual(stats["entries"], 3800)
        self.assertEqual(stats["eco_codes"], 500)
        self.assertGreaterEqual(stats["names"], 3000)

    def test_missing_pgn_name_is_resolved_from_the_actual_move_sequence(self):
        pgn = """[White "Alice"]
[Black "Bob"]
[Result "*"]

1. e4 e6 2. d4 d5 *
"""
        resolved = resolve_opening(pgn, header_eco="C00", header_name=None)
        self.assertEqual(resolved["eco"], "C00")
        self.assertEqual(resolved["opening"], "French Defense")
        self.assertEqual(resolved["source"], "reference")

    def test_existing_pgn_name_is_kept_when_no_reference_match_exists(self):
        resolved = resolve_opening(
            None,
            header_eco="B20",
            header_name="Sizilianische Verteidigung",
        )
        self.assertEqual(resolved["eco"], "B20")
        self.assertEqual(resolved["opening"], "Sizilianische Verteidigung")
        self.assertEqual(resolved["source"], "pgn")


if __name__ == "__main__":
    unittest.main()
