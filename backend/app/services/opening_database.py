from __future__ import annotations

import csv
import io
from collections import defaultdict
from functools import lru_cache
from pathlib import Path
from typing import TypedDict

import chess
import chess.pgn


class OpeningLine(TypedDict):
    eco: str
    name: str
    moves: tuple[str, ...]


class OpeningIndex(TypedDict):
    by_first_move: dict[str, list[OpeningLine]]
    stats: dict[str, int]


OPENING_DATA_DIR = Path(__file__).resolve().parents[2] / "data" / "openings"


def _mainline_uci(pgn_text: str) -> tuple[str, ...] | None:
    try:
        game = chess.pgn.read_game(io.StringIO(pgn_text))
    except (ValueError, TypeError):
        return None

    if game is None or game.errors:
        return None

    return tuple(move.uci() for move in game.mainline_moves())


@lru_cache(maxsize=1)
def _load_opening_index() -> OpeningIndex:
    by_first_move: dict[str, list[OpeningLine]] = defaultdict(list)
    eco_codes: set[str] = set()
    names: set[str] = set()
    entry_count = 0

    for letter in "abcde":
        path = OPENING_DATA_DIR / f"{letter}.tsv"
        if not path.is_file():
            continue

        try:
            with path.open("r", encoding="utf-8-sig", newline="") as handle:
                reader = csv.DictReader(handle, delimiter="\t")
                for row in reader:
                    eco = (row.get("eco") or "").strip().upper()
                    name = (row.get("name") or "").strip()
                    pgn_text = (row.get("pgn") or "").strip()
                    if not eco or not name or not pgn_text:
                        continue

                    moves = _mainline_uci(pgn_text)
                    if not moves:
                        continue

                    entry: OpeningLine = {
                        "eco": eco,
                        "name": name,
                        "moves": moves,
                    }
                    by_first_move[moves[0]].append(entry)
                    eco_codes.add(eco)
                    names.add(name)
                    entry_count += 1
        except OSError:
            # Ein unvollständiger Referenzbestand soll die Spieleranalyse
            # nicht verhindern; PGN-Kopfzeilen bleiben als Rückfall erhalten.
            continue

    for entries in by_first_move.values():
        entries.sort(
            key=lambda item: (
                -len(item["moves"]),
                item["eco"],
                item["name"].casefold(),
            )
        )

    return {
        "by_first_move": dict(by_first_move),
        "stats": {
            "entries": entry_count,
            "eco_codes": len(eco_codes),
            "names": len(names),
        },
    }


def get_opening_database_stats() -> dict[str, int]:
    """Liefert den tatsächlich geladenen Umfang des mitgelieferten ECO-Bestands."""
    return dict(_load_opening_index()["stats"])


def resolve_opening(
    pgn_text: str | None,
    header_eco: str | None = None,
    header_name: str | None = None,
) -> dict[str, str | None]:
    """
    Ordnet eine Partie anhand ihrer tatsächlichen Zugfolge der längsten
    passenden Referenzvariante zu. PGN-Kopfzeilen dienen als Rückfall.
    """
    eco_fallback = (header_eco or "").strip().upper() or None
    name_fallback = (header_name or "").strip() or None

    if pgn_text:
        game = None
        try:
            game = chess.pgn.read_game(io.StringIO(pgn_text))
        except (ValueError, TypeError):
            game = None

        if (
            game is not None
            and not game.errors
            and game.board().fen() == chess.STARTING_FEN
        ):
            played_moves = tuple(move.uci() for move in game.mainline_moves())
            if played_moves:
                entries = _load_opening_index()["by_first_move"].get(
                    played_moves[0], []
                )
                matching = [
                    entry
                    for entry in entries
                    if len(entry["moves"]) <= len(played_moves)
                    and played_moves[: len(entry["moves"])] == entry["moves"]
                ]
                if matching:
                    # Längste passende Zugfolge ist die genaueste Bezeichnung.
                    # Bei gleicher Länge bevorzugen wir den ECO-Code aus dem PGN.
                    best = max(
                        matching,
                        key=lambda item: (
                            len(item["moves"]),
                            int(bool(eco_fallback and item["eco"] == eco_fallback)),
                            int(bool(name_fallback and item["name"].casefold() == name_fallback.casefold())),
                            item["name"].casefold(),
                        ),
                    )
                    return {
                        "eco": best["eco"],
                        "opening": best["name"],
                        "source": "reference",
                    }

    if name_fallback:
        return {
            "eco": eco_fallback,
            "opening": name_fallback,
            "source": "pgn",
        }

    return {
        "eco": eco_fallback,
        "opening": None,
        "source": "missing",
    }
