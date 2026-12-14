from __future__ import annotations

from collections.abc import Iterable


# Zugklassen erhalten einen eigenen Beitrag zur Accuracy.
# Book-Züge, nicht klassifizierte Züge und bereits verlorene Stellungen
# gehen nicht in den Nenner ein.
CLASSIFICATION_ACCURACY_WEIGHTS: dict[str, float] = {
    "brilliant": 100.0,
    "great": 98.0,
    "best": 96.0,
    "excellent": 92.0,
    "good": 85.0,
    "inaccuracy": 65.0,
    "mistake": 40.0,
    "miss": 40.0,
    "missed_mate": 20.0,
    "blunder": 0.0,
}


def weighted_accuracy(classifications: Iterable[str | None]) -> float | None:
    """Berechnet den Mittelwert der gewichteten Zugklassen als Prozentwert."""
    scores = [
        CLASSIFICATION_ACCURACY_WEIGHTS[str(category).strip().casefold()]
        for category in classifications
        if category is not None
        and str(category).strip().casefold() in CLASSIFICATION_ACCURACY_WEIGHTS
    ]
    if not scores:
        return None
    return round(sum(scores) / len(scores), 1)


def weighted_accuracy_from_counts(
    counts: dict[str, int],
) -> float | None:
    """Berechnet dieselbe Accuracy effizient aus einer Klassenzählung."""
    total_score = 0.0
    total_moves = 0
    for category, weight in CLASSIFICATION_ACCURACY_WEIGHTS.items():
        count = max(0, int(counts.get(category, 0) or 0))
        total_score += weight * count
        total_moves += count
    if total_moves == 0:
        return None
    return round(total_score / total_moves, 1)
