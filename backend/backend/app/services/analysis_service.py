import io
import os
from datetime import datetime, timezone

import chess
import chess.engine
import chess.pgn

from app.database import SessionLocal
from app.models import Game, MoveAnalysis


MATE_SCORE = 100000


def score_in_white_cp(info: dict) -> int:
    """
    Gibt die Engine-Bewertung in Centipawns
    aus Sicht von Weiß zurück.
    """

    score = info["score"].pov(chess.WHITE)

    value = score.score(mate_score=MATE_SCORE)

    return int(value or 0)


def pv_to_san(
    board: chess.Board,
    pv: list[chess.Move],
    max_moves: int = 10,
) -> str:
    """
    Wandelt die Engine-Hauptvariante
    in lesbare Schachnotation um.
    """

    position = board.copy(stack=False)
    notation = []

    for move in pv[:max_moves]:
        if move not in position.legal_moves:
            break

        notation.append(position.san(move))
        position.push(move)

    return " ".join(notation)


def analyze_game(game_id: int) -> None:
    """
    RQ-Hintergrundjob:
    Analysiert eine vollständige Partie mit Stockfish.
    """

    db = SessionLocal()

    try:
        game = db.get(Game, game_id)

        if game is None:
            return

        game.status = "running"
        game.analysis_error = None

        pgn_text = game.pgn_text

        pgn_game = chess.pgn.read_game(
            io.StringIO(pgn_text)
        )

        if pgn_game is None:
            raise ValueError("PGN konnte nicht gelesen werden.")

        if pgn_game.errors:
            raise ValueError(
                f"PGN enthält fehlerhafte Züge: {pgn_game.errors}"
            )

        moves = list(pgn_game.mainline_moves())

        if not moves:
            raise ValueError("Die Partie enthält keine Züge.")

        game.total_plies = len(moves)
        game.progress_plies = 0

        db.commit()

        engine_path = os.getenv(
            "STOCKFISH_PATH",
            "/usr/local/bin/stockfish",
        )

        engine_workdir = os.getenv(
            "STOCKFISH_WORKDIR",
            "/opt/stockfish",
        )

        threads = int(
            os.getenv("STOCKFISH_THREADS", "6")
        )

        hash_mb = int(
            os.getenv("STOCKFISH_HASH_MB", "512")
        )

        analysis_seconds = float(
            os.getenv("STOCKFISH_ANALYSIS_SECONDS", "0.15")
        )

        board = pgn_game.board()

        result_rows = []

        with chess.engine.SimpleEngine.popen_uci(
            engine_path,
            timeout=60,
            cwd=engine_workdir,
        ) as engine:

            configuration = {}

            if "Threads" in engine.options:
                configuration["Threads"] = threads

            if "Hash" in engine.options:
                configuration["Hash"] = hash_mb

            if configuration:
                engine.configure(configuration)

            limit = chess.engine.Limit(
                time=analysis_seconds
            )

            # Ausgangsstellung einmal analysieren.
            before_info = engine.analyse(
                board,
                limit,
            )

            for index, move in enumerate(moves):

                mover = board.turn

                fen_before = board.fen()
                current_move_number = board.fullmove_number

                played_san = board.san(move)
                played_uci = move.uci()

                before_cp = score_in_white_cp(
                    before_info
                )

                # Beste Engine-Variante vor dem gespielten Zug.
                pv = before_info.get("pv", [])

                best_move = pv[0] if pv else None

                if best_move and best_move in board.legal_moves:
                    best_san = board.san(best_move)
                    best_uci = best_move.uci()
                else:
                    best_san = None
                    best_uci = None

                pv_san = pv_to_san(board, pv)

                board.push(move)

                fen_after = board.fen()

                # Stellung nach dem tatsächlich gespielten Zug.
                after_info = engine.analyse(
                    board,
                    limit,
                )

                after_cp = score_in_white_cp(
                    after_info
                )

                # Bewertungsverlust aus Sicht des ziehenden Spielers.
                if mover == chess.WHITE:
                    loss_cp = before_cp - after_cp
                    color = "white"
                else:
                    loss_cp = after_cp - before_cp
                    color = "black"

                loss_cp = max(0, int(loss_cp))

                row = MoveAnalysis(
                    game_id=game_id,
                    ply=index + 1,
                    move_number=current_move_number,
                    color=color,
                    san=played_san,
                    uci=played_uci,
                    fen_before=fen_before,
                    fen_after=fen_after,
                    best_move_san=best_san,
                    best_move_uci=best_uci,
                    evaluation_before_cp=before_cp,
                    evaluation_after_cp=after_cp,
                    evaluation_loss_cp=loss_cp,
                    depth=before_info.get("depth"),
                    nodes=before_info.get("nodes"),
                    pv_san=pv_san,
                )

                result_rows.append(row)

                # Fortschritt regelmäßig speichern.
                current_progress = index + 1

                if (
                    current_progress % 5 == 0
                    or current_progress == len(moves)
                ):
                    game.progress_plies = current_progress
                    db.commit()

                # Die bereits analysierte Stellung wird
                # als Ausgangsbasis für den nächsten Zug verwendet.
                before_info = after_info

        # Erst nach erfolgreicher Analyse alle Ergebnisse speichern.
        db.query(MoveAnalysis).filter(
            MoveAnalysis.game_id == game_id
        ).delete(
            synchronize_session=False
        )

        db.add_all(result_rows)

        game.status = "completed"
        game.progress_plies = len(moves)
        game.total_plies = len(moves)
        game.analyzed_at = datetime.now(timezone.utc)

        db.commit()

        print(
            f"Partie {game_id} erfolgreich analysiert. "
            f"{len(result_rows)} Halbzüge."
        )

    except Exception as exc:
        db.rollback()

        failed_game = db.get(Game, game_id)

        if failed_game is not None:
            failed_game.status = "failed"
            failed_game.analysis_error = str(exc)[:2000]
            db.commit()

        print(
            f"Analyse von Partie {game_id} fehlgeschlagen: {exc}"
        )

        raise

    finally:
        db.close()
