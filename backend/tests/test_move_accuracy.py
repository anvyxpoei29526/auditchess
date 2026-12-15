import unittest

from app.services.move_accuracy import (
    CLASSIFICATION_ACCURACY_WEIGHTS,
    weighted_accuracy,
    weighted_accuracy_from_counts,
)


class WeightedMoveAccuracyTests(unittest.TestCase):
    def test_every_move_class_has_a_distinct_accuracy_weight(self):
        self.assertEqual(len(set(CLASSIFICATION_ACCURACY_WEIGHTS.values())), len(CLASSIFICATION_ACCURACY_WEIGHTS))
        self.assertGreater(CLASSIFICATION_ACCURACY_WEIGHTS["brilliant"], CLASSIFICATION_ACCURACY_WEIGHTS["great"])
        self.assertGreater(CLASSIFICATION_ACCURACY_WEIGHTS["great"], CLASSIFICATION_ACCURACY_WEIGHTS["best"])
        self.assertGreater(CLASSIFICATION_ACCURACY_WEIGHTS["best"], CLASSIFICATION_ACCURACY_WEIGHTS["excellent"])
        self.assertGreater(CLASSIFICATION_ACCURACY_WEIGHTS["excellent"], CLASSIFICATION_ACCURACY_WEIGHTS["good"])
        self.assertGreater(CLASSIFICATION_ACCURACY_WEIGHTS["good"], CLASSIFICATION_ACCURACY_WEIGHTS["inaccuracy"])
        self.assertGreater(CLASSIFICATION_ACCURACY_WEIGHTS["inaccuracy"], CLASSIFICATION_ACCURACY_WEIGHTS["mistake"])
        self.assertGreater(CLASSIFICATION_ACCURACY_WEIGHTS["mistake"], CLASSIFICATION_ACCURACY_WEIGHTS["blunder"])

    def test_weighted_accuracy_uses_each_class_and_ignores_book_and_unrated(self):
        result = weighted_accuracy([
            "brilliant",
            "great",
            "best",
            "excellent",
            "good",
            "inaccuracy",
            "mistake",
            "blunder",
            "book",
            "unclassified",
            "forced_loss",
            None,
        ])
        self.assertEqual(result, 64.6)

    def test_count_based_accuracy_matches_list_based_accuracy(self):
        counts = {
            "brilliant": 2,
            "great": 1,
            "best": 3,
            "excellent": 4,
            "good": 5,
            "inaccuracy": 2,
            "mistake": 1,
            "blunder": 1,
            "book": 10,
            "forced_loss": 2,
        }
        expanded = [
            category
            for category, count in counts.items()
            for _ in range(count)
        ]
        self.assertEqual(
            weighted_accuracy_from_counts(counts),
            weighted_accuracy(expanded),
        )

    def test_miss_categories_have_separate_weights(self):
        self.assertEqual(weighted_accuracy(["miss", "mistake", "missed_mate"]), 13.3)
        self.assertEqual(CLASSIFICATION_ACCURACY_WEIGHTS["inaccuracy"], 45.0)
        self.assertEqual(CLASSIFICATION_ACCURACY_WEIGHTS["mistake"], 20.0)
        self.assertEqual(CLASSIFICATION_ACCURACY_WEIGHTS["miss"], 15.0)
        self.assertEqual(CLASSIFICATION_ACCURACY_WEIGHTS["missed_mate"], 5.0)
        self.assertEqual(weighted_accuracy(["good"]), 78.0)


    def test_accuracy_is_none_without_a_scorable_move(self):
        self.assertIsNone(weighted_accuracy(["book", "unclassified", "forced_loss"]))
        self.assertIsNone(weighted_accuracy_from_counts({"book": 2, "forced_loss": 1}))


if __name__ == "__main__":
    unittest.main()
