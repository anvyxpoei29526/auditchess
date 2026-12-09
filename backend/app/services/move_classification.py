from __future__ import annotations

import csv
import io
import math
import os
from functools import lru_cache
from pathlib import Path

import chess
import chess.engine
import chess.pgn
import chess.polyglot


DEFAULT_OPENING_DIR = (
    Path(__file__).resolve().parents[2] / "data" / "openings"
)


@lru_cache(maxsize=8)
def _opening_positions(directory: str) -> frozenset[int]:
    """
    Liest die fünf Lichess-Eröffnungsdateien ein.

    Gespeichert werden die Stellungen nach jedem Zug einer
    bekannten Eröffnung. Dadurch werden auch Transpositionen
    erkannt, sofern sie dieselbe vollständige Schachstellung
    erreichen.
    """
    folder = Path(directory)
    positions: set[int] = set()

    for letter in "abcde":
        path = folder / f"{letter}.tsv"

        if not path.is_file():
            continue

        try:
            with path.open(
                "r",
                encoding="utf-8-sig",
                newline="",
            ) as handle:
                reader = csv.DictReader(handle, delimiter="\t")

                if not reader.fieldnames or "pgn" not in reader.fieldnames:
                    continue

                for row in reader:
                    pgn_text = (row.get("pgn") or "").strip()

                    if not pgn_text:
                        continue

                    try:
                        game = chess.pgn.read_game(
                            io.StringIO(pgn_text)
                        )

                        if game is None or game.errors:
                            continue

                        board = game.board()

                        for move in game.mainline_moves():
                            if move not in board.legal_moves:
                                break

                            board.push(move)
                            positions.add(
                                chess.polyglot.zobrist_hash(board)
                            )

                    except Exception:
                        continue

        except OSError:
            continue

    return frozenset(positions)


def is_book_move(
    before_fen: str,
    move_uci: str,
    book_dir: str | Path | None = None,
) -> bool:
    """Prüft, ob der Zug in einer bekannten Eröffnungsstellung endet."""
    folder = Path(book_dir) if book_dir is not None else DEFAULT_OPENING_DIR

    try:
        board = chess.Board(before_fen)
        move = chess.Move.from_uci(move_uci)

        if move not in board.legal_moves:
            return False

        board.push(move)

        known_positions = _opening_positions(
            str(folder.resolve())
        )

        return (
            chess.polyglot.zobrist_hash(board)
            in known_positions
        )

    except Exception:
        return False


def _win_percent(cp: int | float) -> float:
    """
    Lichess-artige Umrechnung von Centipawns in Gewinnwahrscheinlichkeit.
    Die Skala ist eine AuditChess-eigene Bewertungsgrundlage.
    """
    bounded = max(-3000.0, min(3000.0, float(cp)))
    return 100.0 / (1.0 + math.exp(-0.00368208 * bounded))


def _signed_cp(
    cp: int | None,
    mover_is_white: bool,
) -> int | None:
    if cp is None:
        return None

    return int(cp) if mover_is_white else -int(cp)


def _is_brilliant_sacrifice(
    *,
    loss_cp: int,
    played_move: str,
    best_move: str | None,
    before_fen: str | None,
    before_cp_for_mover: int | None,
    after_cp_for_mover: int | None,
    after_info: dict | None,
) -> bool:
    """
    Konservative Brilliant-Heuristik:

    - Bestzug oder höchstens 25 CP vom Bestzug entfernt.
    - Eine wertvolle eigene Figur wird tatsächlich geopfert.
    - Die beste gegnerische Variante nimmt diese Figur.
    - Die Engine sieht dennoch ausreichende Kompensation.
    """
    if not before_fen or not after_info:
        return False

    if not best_move:
        return False

    if played_move != best_move and loss_cp > 25:
        return False

    if before_cp_for_mover is None or after_cp_for_mover is None:
        return False

    if abs(before_cp_for_mover) > 400:
        return False

    if after_cp_for_mover < -50:
        return False

    try:
        board = chess.Board(before_fen)
        move = chess.Move.from_uci(played_move)

        if move not in board.legal_moves:
            return False

        sacrificed_piece = board.piece_at(move.from_square)

        if sacrificed_piece is None:
            return False

        if sacrificed_piece.piece_type not in {
            chess.KNIGHT,
            chess.BISHOP,
            chess.ROOK,
            chess.QUEEN,
        }:
            return False

        board.push(move)
        target_square = move.to_square

        pv = after_info.get("pv") or []

        if not pv:
            return False

        captured_in_best_line = False

        for ply_index, reply in enumerate(pv):
            if reply not in board.legal_moves:
                break

            # Nur die gegnerischen Züge können das Opfer schlagen.
            if (
                ply_index % 2 == 0
                and board.is_capture(reply)
                and reply.to_square == target_square
                and board.piece_at(target_square) is not None
            ):
                captured_in_best_line = True
                break

            board.push(reply)

        return captured_in_best_line

    except Exception:
        return False


def _is_great_move(
    *,
    played_move: str,
    best_move: str | None,
    before_fen: str | None,
    before_cp_for_mover: int | None,
    engine,
) -> bool:
    """
    Great wird nur vergeben, wenn der gespielte Bestzug gegenüber
    der zweitbesten Engine-Fortsetzung deutlich herausragt.
    """
    if not engine or not before_fen or not best_move:
        return False

    if played_move != best_move:
        return False

    if before_cp_for_mover is None:
        return False

    # Bereits völlig entschiedene Stellungen ausschließen.
    if abs(before_cp_for_mover) > 400:
        return False

    try:
        seconds = float(
            os.getenv("STOCKFISH_GREAT_SECONDS", "0.08")
        )
        seconds = max(0.03, min(0.5, seconds))

        board = chess.Board(before_fen)

        lines = engine.analyse(
            board,
            chess.engine.Limit(time=seconds),
            multipv=2,
        )

        if not isinstance(lines, list) or len(lines) < 2:
            return False

        first_pv = lines[0].get("pv") or []

        if not first_pv or first_pv[0].uci() != played_move:
            return False

        first_score = lines[0].get("score")
        second_score = lines[1].get("score")

        if first_score is None or second_score is None:
            return False

        first_cp = first_score.pov(board.turn).score(
            mate_score=100000
        )
        second_cp = second_score.pov(board.turn).score(
            mate_score=100000
        )

        if first_cp is None or second_cp is None:
            return False

        # Eine klare Trennung zwischen bestem und zweitbestem Zug.
        return first_cp - second_cp >= 120

    except Exception:
        return False


def classify_move(
    loss_cp: int,
    played_move: str,
    best_move: str | None,
    before_mate: int | None = None,
    after_mate: int | None = None,
    *,
    before_cp: int | None = None,
    after_cp: int | None = None,
    before_fen: str | None = None,
    mover_is_white: bool = True,
    after_info: dict | None = None,
    engine=None,
    book_dir: str | Path | None = None,
) -> str:
    """
    AuditChess-Klassifikation.

    Book, Brilliant, Great, Best, Excellent, Good,
    Inaccuracy, Mistake, Blunder, Miss sowie die bestehenden
    Matt-Sonderfälle.
    """

    # 1. Eröffnungstheorie hat Vorrang.
    if before_fen and is_book_move(
        before_fen,
        played_move,
        book_dir,
    ):
        return "book"

    is_best = bool(best_move and played_move == best_move)

    before_pov = _signed_cp(before_cp, mover_is_white)
    after_pov = _signed_cp(after_cp, mover_is_white)

    # 2. Besondere Auszeichnungen vor der normalen Bestzug-Einstufung.
    if _is_brilliant_sacrifice(
        loss_cp=loss_cp,
        played_move=played_move,
        best_move=best_move,
        before_fen=before_fen,
        before_cp_for_mover=before_pov,
        after_cp_for_mover=after_pov,
        after_info=after_info,
    ):
        return "brilliant"

    if _is_great_move(
        played_move=played_move,
        best_move=best_move,
        before_fen=before_fen,
        before_cp_for_mover=before_pov,
        engine=engine,
    ):
        return "great"

    if is_best:
        return "best"

    # 3. Bestehende Matt-Sonderfälle beibehalten.
    if before_mate is not None and before_mate > 0:
        if after_mate is None or after_mate <= 0:
            return "missed_mate"

        if after_mate > before_mate:
            return "missed_mate"

        return "good"

    if before_mate is not None and before_mate < 0:
        return "forced_loss"

    if after_mate is not None and after_mate < 0:
        return "blunder"

    if after_mate is not None and after_mate > 0:
        return "good"

    # 4. Miss: eine vorher gewonnene Stellung wird verspielt.
    if (
        before_pov is not None
        and after_pov is not None
        and before_pov >= 200
        and after_pov <= 100
        and loss_cp >= 100
    ):
        return "miss"

    # 5. Verlust an Gewinnwahrscheinlichkeit.
    if before_pov is not None and after_pov is not None:
        probability_loss = max(
            0.0,
            _win_percent(before_pov) - _win_percent(after_pov),
        )

        if probability_loss <= 1.0:
            return "excellent"

        if probability_loss <= 5.0:
            return "good"

        if probability_loss <= 10.0:
            return "inaccuracy"

        if probability_loss <= 20.0:
            return "mistake"

        return "blunder"

    # 6. Rückfallregel, falls eine CP-Bewertung fehlt.
    if loss_cp < 15:
        return "excellent"

    if loss_cp < 50:
        return "good"

    if loss_cp < 100:
        return "inaccuracy"

    if loss_cp < 200:
        return "mistake"

    return "blunder"
