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

# Book-Erkennung endet nach dem vierten vollständigen Zugpaar.
# Ab Zug 5 werden auch bekannte Buchstellungen nicht mehr als "book" gewertet.
MAX_BOOK_FULLMOVE_NUMBER = 4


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
    """
    Prüft, ob der Zug früh in der Partie in einer bekannten
    Eröffnungsstellung endet. Nach vier vollständigen Zugpaaren
    gilt kein Zug mehr als Buchzug, auch wenn die Stellung in der
    Eröffnungsdatenbank vorkommt.
    """
    folder = Path(book_dir) if book_dir is not None else DEFAULT_OPENING_DIR

    try:
        board = chess.Board(before_fen)
        if board.fullmove_number > MAX_BOOK_FULLMOVE_NUMBER:
            return False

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


MATERIAL_VALUES = {
    chess.PAWN: 100,
    chess.KNIGHT: 320,
    chess.BISHOP: 330,
    chess.ROOK: 500,
    chess.QUEEN: 900,
}


def _material_balance(board: chess.Board, color: chess.Color) -> int:
    own_material = sum(
        len(board.pieces(piece_type, color)) * value
        for piece_type, value in MATERIAL_VALUES.items()
    )
    opponent_material = sum(
        len(board.pieces(piece_type, not color)) * value
        for piece_type, value in MATERIAL_VALUES.items()
    )
    return own_material - opponent_material


def _pv_material_delta_from_moves(
    before_fen: str | None,
    pv: list[chess.Move] | None,
    *,
    min_plies: int = 4,
    max_plies: int = 12,
) -> int | None:
    """
    Ermittelt den Materialsaldo nach einer vollständigen Hauptvariante,
    relativ zur Ausgangsstellung und aus Sicht des ziehenden Spielers.
    """
    if not before_fen or not pv:
        return None

    try:
        board = chess.Board(before_fen)
        mover = board.turn
        starting_balance = _material_balance(board, mover)
        applied_plies = 0

        for move in pv[:max_plies]:
            if move not in board.legal_moves:
                break
            board.push(move)
            applied_plies += 1

        if applied_plies < min_plies:
            return None

        return _material_balance(board, mover) - starting_balance

    except (ValueError, TypeError, IndexError):
        return None


def _pv_material_delta(
    before_fen: str | None,
    played_move: str,
    after_info: dict | None,
    *,
    min_plies: int = 4,
    max_plies: int = 12,
) -> int | None:
    """Materialsaldo des tatsächlich gespielten Zuges samt Engine-Antworten."""
    if not before_fen or not isinstance(after_info, dict):
        return None

    try:
        played = chess.Move.from_uci(played_move)
        pv = [played, *(after_info.get("pv") or [])]
    except (ValueError, TypeError):
        return None

    return _pv_material_delta_from_moves(
        before_fen,
        pv,
        min_plies=min_plies,
        max_plies=max_plies,
    )


def _is_missed_material_gain(
    *,
    before_fen: str | None,
    played_move: str,
    best_move: str | None,
    before_info: dict | None,
    after_info: dict | None,
    minimum_gain_cp: int = 100,
    minimum_gap_cp: int = 150,
) -> bool:
    """
    "Miss" gibt es nur, wenn die beste Engine-Variante mindestens einen
    Bauern Nettomaterial gewinnt und die tatsächlich gespielte Variante
    diesen Gewinn um mindestens 1,5 Bauern verpasst.
    """
    if (
        not before_fen
        or not best_move
        or not isinstance(before_info, dict)
        or not isinstance(after_info, dict)
        or played_move == best_move
    ):
        return False

    best_pv = list(before_info.get("pv") or [])
    actual_pv = list(after_info.get("pv") or [])

    if not best_pv or best_pv[0].uci() != best_move:
        return False

    try:
        played = chess.Move.from_uci(played_move)
    except (ValueError, TypeError):
        return False

    best_gain = _pv_material_delta_from_moves(
        before_fen,
        best_pv,
    )
    played_gain = _pv_material_delta_from_moves(
        before_fen,
        [played, *actual_pv],
    )

    if best_gain is None or played_gain is None:
        return False

    return (
        best_gain >= minimum_gain_cp
        and best_gain - played_gain >= minimum_gap_cp
    )


def _best_move_gap_cp(
    *,
    before_fen: str | None,
    played_move: str,
    engine,
    search_limit: chess.engine.Limit | None = None,
    multipv: int = 3,
    analysis_lines: list[dict] | None = None,
) -> int | None:
    """
    Prüft mit einer vertieften MultiPV-Suche, wie deutlich der Zug
    gegenüber der zweitbesten unterschiedlichen Fortsetzung herausragt.
    """
    if not before_fen or not engine:
        return None

    try:
        if search_limit is None:
            seconds = float(os.getenv("STOCKFISH_GREAT_SECONDS", "0.50"))
            seconds = max(0.30, min(1.5, seconds))
            search_limit = chess.engine.Limit(time=seconds)

        board = chess.Board(before_fen)
        lines = analysis_lines
        if not isinstance(lines, list) or len(lines) < 2:
            lines = engine.analyse(
                board,
                search_limit,
                # Die Auszeichnung braucht wenigstens zwei verschiedene
                # Kandidaten, selbst wenn die Hauptsuche nur einen anfordert.
                multipv=max(2, min(3, int(multipv))),
            )

        if not isinstance(lines, list) or len(lines) < 2:
            return None

        first_pv = lines[0].get("pv") or []
        second_pv = lines[1].get("pv") or []
        if (
            not first_pv
            or not second_pv
            or first_pv[0].uci() != played_move
            or first_pv[0] == second_pv[0]
        ):
            return None

        first_score = lines[0].get("score")
        second_score = lines[1].get("score")
        if first_score is None or second_score is None:
            return None

        first_cp = first_score.pov(board.turn).score(mate_score=100000)
        second_cp = second_score.pov(board.turn).score(mate_score=100000)
        if first_cp is None or second_cp is None or first_cp <= second_cp:
            return None

        return first_cp - second_cp

    except Exception:
        return None


def _is_recapture_move(
    *,
    before_fen: str | None,
    played_move: str,
    previous_capture_context: dict | None,
) -> bool:
    """Ein Zug ist eine Rücknahme, wenn er den zuletzt schlagenden Stein nimmt."""
    if not before_fen or not isinstance(previous_capture_context, dict):
        return False

    try:
        board = chess.Board(before_fen)
        move = chess.Move.from_uci(played_move)
        if move not in board.legal_moves or not board.is_capture(move):
            return False

        capturer_square = previous_capture_context.get("capturer_square")
        return capturer_square is not None and move.to_square == int(capturer_square)
    except (ValueError, TypeError):
        return False


def _is_immediately_recaptured(
    *,
    before_fen: str | None,
    played_move: str,
    after_info: dict | None,
) -> bool:
    """Erkennt einen Zug, dessen gezogener Stein direkt zurückgeschlagen wird."""
    if not before_fen or not isinstance(after_info, dict):
        return False

    try:
        board = chess.Board(before_fen)
        mover = board.turn
        move = chess.Move.from_uci(played_move)
        if move not in board.legal_moves:
            return False

        board.push(move)
        moved_piece = board.piece_at(move.to_square)
        pv = list(after_info.get("pv") or [])
        if (
            moved_piece is None
            or moved_piece.color != mover
            or not pv
        ):
            return False

        reply = pv[0]
        return (
            reply in board.legal_moves
            and board.is_capture(reply)
            and reply.to_square == move.to_square
        )
    except (ValueError, TypeError, IndexError):
        return False


def _has_delayed_material_gain(
    before_fen: str | None,
    pv: list[chess.Move] | None,
    *,
    minimum_plies: int = 10,
    minimum_gain_cp: int = 100,
    max_plies: int = 16,
) -> bool:
    """
    Prüft, ob die Hauptvariante erst nach mehreren Zügen einen
    nachweisbaren Materialgewinn aus Sicht des zuerst ziehenden Spielers zeigt.
    """
    if not before_fen or not pv or len(pv) < minimum_plies:
        return False

    try:
        board = chess.Board(before_fen)
        mover = board.turn
        starting_balance = _material_balance(board, mover)

        for index, move in enumerate(pv[:max_plies]):
            if move not in board.legal_moves:
                return False

            board.push(move)
            material_gain = _material_balance(board, mover) - starting_balance
            if material_gain >= minimum_gain_cp:
                # Der erste belegbare Materialgewinn muß selbst erst nach
                # der verlangten Anzahl Halbzüge auftreten.
                return index + 1 >= minimum_plies

        return False
    except (ValueError, TypeError, IndexError):
        return False


def _is_brilliant_sacrifice(
    *,
    loss_cp: int,
    played_move: str,
    best_move: str | None,
    before_fen: str | None,
    before_cp_for_mover: int | None,
    after_cp_for_mover: int | None,
    after_info: dict | None,
    before_info: dict | None,
    best_move_gap_cp: int | None,
    after_mate_for_mover: int | None,
    previous_capture_context: dict | None,
) -> bool:
    """
    Brilliant verlangt einen klaren Bestzug, bei dem eine wertvolle Figur
    in der Engine-Hauptvariante tatsächlich geopfert wird und die Bewertung
    nach der stärksten gegnerischen Antwort dennoch gehalten wird.
    Gewöhnliche Rücknahmen nach einem gegnerischen Schlag sind kein Opferzug.
    """
    if (
        not before_fen
        or not isinstance(after_info, dict)
        or not isinstance(before_info, dict)
        or not best_move
        or played_move != best_move
        or loss_cp > 25
        or best_move_gap_cp is None
        or best_move_gap_cp < 200
    ):
        return False

    # Eine normale Rücknahme ist unabhängig vom Figurenwert kein Opferzug.
    # Dies gilt ausdrücklich auch für Damen-Rücknahmen.
    if _is_recapture_move(
        before_fen=before_fen,
        played_move=played_move,
        previous_capture_context=previous_capture_context,
    ):
        return False

    if before_cp_for_mover is None:
        return False
    if after_cp_for_mover is None and not (
        after_mate_for_mover is not None and after_mate_for_mover > 0
    ):
        return False

    # Der Zug muß in einer ungefähr ausgeglichenen Stellung erfolgen
    # und die Engine-Bewertung trotz des Opfers bewahren.
    if (
        abs(before_cp_for_mover) > 250
        or (
            after_cp_for_mover is not None
            and after_cp_for_mover < -100
        )
    ):
        return False

    best_line = list(before_info.get("pv") or [])
    if (
        len(best_line) < 4
        or best_line[0].uci() != played_move
    ):
        return False

    try:
        board = chess.Board(before_fen)
        mover = board.turn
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

        # Entscheidend ist der Materialstand VOR dem gespielten Zug.
        # Sonst würde ein unmittelbar zuvor geschlagener gegnerischer Stein
        # nicht gegengerechnet und ein normaler Abtausch als Opfer erscheinen.
        starting_material = _material_balance(board, mover)
        target_square = move.to_square
        board.push(move)
        pv_after_move = list(after_info.get("pv") or [])
        if len(pv_after_move) < 2:
            return False

        captured_sacrifice = False
        material_sacrifice_confirmed = False

        for ply_index, reply in enumerate(pv_after_move[:16]):
            if reply not in board.legal_moves:
                break

            captured_this_ply = False
            if (
                ply_index % 2 == 0
                and board.is_capture(reply)
                and reply.to_square == target_square
            ):
                target_piece = board.piece_at(target_square)
                if target_piece is not None and target_piece.color == mover:
                    captured_sacrifice = True
                    captured_this_ply = True

            board.push(reply)

            # Ein Opfer liegt nur vor, wenn der Spieler beim Verlust der
            # gezogenen Figur gegenüber der Stellung VOR seinem Zug tatsächlich
            # Material eingebüßt hat. Ein zuvor geschlagener Springer, der
            # gegen den eigenen Läufer getauscht wird, ist kein Opfer.
            if (
                captured_this_ply
                and _material_balance(board, mover) - starting_material <= -100
            ):
                material_sacrifice_confirmed = True

        if not captured_sacrifice or not material_sacrifice_confirmed:
            return False

        # Der Materialnachteil des Opfers muß durch die Engine-Bewertung
        # bereits nach der besten gegnerischen Antwort ausgeglichen sein.
        # Ein nachgewiesenes Matt genügt ebenfalls als Kompensation.
        return (
            after_cp_for_mover is not None
            and after_cp_for_mover >= -100
        ) or (
            after_mate_for_mover is not None
            and after_mate_for_mover > 0
        )

    except (ValueError, TypeError):
        return False


def _is_great_move(
    *,
    played_move: str,
    best_move: str | None,
    before_cp_for_mover: int | None,
    best_move_gap_cp: int | None,
    before_fen: str | None,
    before_info: dict | None,
    after_info: dict | None,
    previous_capture_context: dict | None,
) -> bool:
    """
    Great ist ein schwer zu findender Bestzug, nicht bloß ein Zug mit
    großem Engine-Abstand. Einfache Rücknahmen und sofort zurückgeschlagene
    Figuren werden ausdrücklich nicht ausgezeichnet.
    """
    if (
        played_move != best_move
        or best_move_gap_cp is None
        or best_move_gap_cp < 150
        or before_cp_for_mover is None
        or not before_fen
    ):
        return False

    # Große Vorteile und verlorene Stellungen sollen keine Great-Auszeichnung
    # für einen bloß eindeutigen Zug erzeugen.
    if abs(before_cp_for_mover) > 200:
        return False

    if _is_recapture_move(
        before_fen=before_fen,
        played_move=played_move,
        previous_capture_context=previous_capture_context,
    ):
        return False

    if _is_immediately_recaptured(
        before_fen=before_fen,
        played_move=played_move,
        after_info=after_info,
    ):
        return False

    try:
        board = chess.Board(before_fen)
        move = chess.Move.from_uci(played_move)
        if move not in board.legal_moves:
            return False

        # Der deutliche Abstand zur zweitbesten Variante belegt die
        # Schwierigkeit. Eine ausreichende Zahl legaler Kandidaten verhindert,
        # daß erzwungene Einzelzüge unnötig ausgezeichnet werden.
        if (
            not board.is_capture(move)
            and not board.gives_check(move)
            and move.promotion is None
        ):
            return board.legal_moves.count() >= 8

        best_line = (
            list(before_info.get("pv") or [])
            if isinstance(before_info, dict)
            else []
        )
        return (
            len(best_line) >= 3
            and best_line[0].uci() == played_move
            and board.legal_moves.count() >= 5
        )
    except (ValueError, TypeError):
        return False


def _is_checkmating_move(before_fen: str | None, played_move: str) -> bool:
    """Prüft die tatsächliche Stellung nach dem gespielten Zug auf Schachmatt."""
    if not before_fen:
        return False
    try:
        board = chess.Board(before_fen)
        move = chess.Move.from_uci(played_move)
        if move not in board.legal_moves:
            return False
        board.push(move)
        return board.is_checkmate()
    except (ValueError, TypeError):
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
    before_info: dict | None = None,
    engine=None,
    book_dir: str | Path | None = None,
    special_search_limit: chess.engine.Limit | None = None,
    special_multipv: int = 3,
    previous_capture_context: dict | None = None,
    after_mate_for_mover: int | None = None,
) -> str:
    """
    AuditChess-Klassifikation.

    Book, Brilliant, Great, Best, Excellent, Good,
    Inaccuracy, Mistake, Blunder, Miss sowie die bestehenden
    Matt-Sonderfälle.
    """

    # Ein tatsächlich mattsetzender Zug ist niemals eine verpasste Chance.
    # Die Brettstellung ist hier zuverlässiger als ein Engine-Wert auf einer
    # bereits beendeten Stellung.
    if _is_checkmating_move(before_fen, played_move):
        return "best"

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
    best_move_gap_cp = (
        _best_move_gap_cp(
            before_fen=before_fen,
            played_move=played_move,
            engine=engine,
            search_limit=special_search_limit,
            multipv=special_multipv,
            analysis_lines=(
                before_info.get("_multipv_lines")
                if isinstance(before_info, dict)
                else None
            ),
        )
        if is_best
        else None
    )

    # 2. Besondere Auszeichnungen vor der normalen Bestzug-Einstufung.
    if _is_brilliant_sacrifice(
        loss_cp=loss_cp,
        played_move=played_move,
        best_move=best_move,
        before_fen=before_fen,
        before_cp_for_mover=before_pov,
        after_cp_for_mover=after_pov,
        after_info=after_info,
        before_info=before_info,
        best_move_gap_cp=best_move_gap_cp,
        after_mate_for_mover=after_mate_for_mover,
        previous_capture_context=previous_capture_context,
    ):
        return "brilliant"

    if _is_great_move(
        played_move=played_move,
        best_move=best_move,
        before_cp_for_mover=before_pov,
        best_move_gap_cp=best_move_gap_cp,
        before_fen=before_fen,
        before_info=before_info,
        after_info=after_info,
        previous_capture_context=previous_capture_context,
    ):
        return "great"

    if is_best:
        return "best"

    # 3. Matt-Sonderfälle nach menschlicher Erkennbarkeit abstufen:
    # kurze Mattfolgen sind ein schwerer Fehler, längere werden milder
    # bewertet. Bleibt das Matt nach dem Zug erzwungen, ist es kein Fehler,
    # selbst wenn die gewählte Gewinnfolge länger dauert.
    if before_mate is not None and before_mate > 0:
        if after_mate is None or after_mate <= 0:
            if before_mate <= 5:
                return "missed_mate"
            if before_mate <= 10:
                return "mistake"
            return "inaccuracy"

        return "good"

    if before_mate is not None and before_mate < 0:
        return "forced_loss"

    if after_mate is not None and after_mate < 0:
        return "blunder"

    if after_mate is not None and after_mate > 0:
        return "good"

    # 4. Miss: eine konkrete Materialgewinn-Variante wird ausgelassen.
    if _is_missed_material_gain(
        before_fen=before_fen,
        played_move=played_move,
        best_move=best_move,
        before_info=before_info,
        after_info=after_info,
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

        if probability_loss <= 25.0:
            return "mistake"

        # Ein Patzer erfordert neben einem erheblichen Verlust an
        # Gewinnwahrscheinlichkeit auch einen konkreten Verlust von
        # mindestens zwei Bauernwerten in der besten gegnerischen Folge.
        material_delta = _pv_material_delta(
            before_fen,
            played_move,
            after_info,
        )
        if material_delta is None or material_delta > -200:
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

    material_delta = _pv_material_delta(
        before_fen,
        played_move,
        after_info,
    )
    if material_delta is not None and material_delta <= -200:
        return "blunder"

    return "mistake"
