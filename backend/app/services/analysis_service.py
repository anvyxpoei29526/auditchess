import io
import os
from datetime import datetime, timezone

import chess
import chess.engine
import chess.pgn
from rq import get_current_job

from app.database import SessionLocal
from app.models import Game, MoveAnalysis, TacticalFinding
from app.services.move_classification import classify_move as classify_move_with_context
from app.services.tactical_analyzer import detect_tactical_motifs
from app.services.move_explanations import build_move_explanation
from app.services.tactical_verifier import verify_tactical_findings
from app.services.tactical_advanced import (
    build_previous_capture_context,
    detect_forced_mate_finding,
    detect_intermezzo_candidate,
)





def is_analysis_job_owner(
    stored_job_id: str | None,
    current_job_id: str | None,
) -> bool:
    """Verhindert, dass ein abgelöster RQ-Auftrag neuere Ergebnisse überschreibt."""
    return current_job_id is None or stored_job_id in (None, current_job_id)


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
    before_info: dict | None = None,
    after_info: dict | None = None,
    engine=None,
    special_search_limit: chess.engine.Limit | None = None,
    special_multipv: int = 3,
    previous_capture_context: dict | None = None,
) -> str:
    return classify_move_with_context(
        loss_cp=loss_cp,
        played_move=played_move,
        best_move=best_move,
        before_mate=before_mate,
        after_mate=after_mate,
        before_cp=before_cp,
        after_cp=after_cp,
        before_fen=before_fen,
        mover_is_white=mover_is_white,
        before_info=before_info,
        after_info=after_info,
        engine=engine,
        special_search_limit=special_search_limit,
        special_multipv=special_multipv,
        previous_capture_context=previous_capture_context,
        after_mate_for_mover=after_mate,
    )




def score_in_white_cp(info: dict) -> int | None:
    """
    Gibt nur normale Centipawn-Bewertungen zurück.
    Mattbewertungen werden getrennt gespeichert.
    """
    score = info["score"].pov(chess.WHITE)
    value = score.score()

    return int(value) if value is not None else None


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


def build_analysis_limit(
    limit_mode: str,
    *,
    seconds: float,
    depth: int,
    nodes: int,
) -> chess.engine.Limit:
    """Erzeugt die Stockfish-Suchgrenze aus den gewählten Bedienfeldeinstellungen."""
    if limit_mode == "time":
        return chess.engine.Limit(time=seconds)
    if limit_mode == "depth":
        return chess.engine.Limit(depth=depth)
    if limit_mode == "nodes":
        return chess.engine.Limit(nodes=nodes)
    raise ValueError(f"Unbekannte Stockfish-Suchbegrenzung: {limit_mode}")


def analyse_primary_line(
    engine,
    board: chess.Board,
    limit: chess.engine.Limit,
    multipv: int,
) -> dict:
    """Liefert die beste Variante; Mehrvariantenresultate bleiben geordnet."""
    infos = engine.analyse(
        board,
        limit,
        multipv=multipv,
    )
    if isinstance(infos, list):
        if not infos:
            raise RuntimeError("Stockfish lieferte keine Analysevariante.")
        primary = dict(infos[0])
        primary["_multipv_lines"] = infos
        return primary
    if not infos:
        raise RuntimeError("Stockfish lieferte keine Analysevariante.")
    return infos


def analyze_game(
    game_id: int,
    limit_mode: str = "time",
    seconds: float | None = None,
    depth: int = 24,
    nodes: int = 1000000,
    multipv: int = 1,
) -> None:
    """
    RQ-Hintergrundjob:
    Analysiert eine vollständige Partie mit den übermittelten Stockfish-Werten.
    """

    db = SessionLocal()
    rq_job = get_current_job()
    current_job_id = rq_job.id if rq_job is not None else None

    try:
        game = (
            db.query(Game)
            .filter(Game.id == game_id)
            .with_for_update()
            .first()
        )

        if game is None:
            return

        if not is_analysis_job_owner(game.analysis_job_id, current_job_id):
            print(f"Analyseauftrag {current_job_id} für Partie {game_id} wurde abgelöst.")
            return

        if current_job_id is not None and game.analysis_job_id is None:
            game.analysis_job_id = current_job_id

        game.status = "running"
        game.analysis_error = None
        game.progress_plies = 0

        game_label = (
            f"{game.white or 'Weiß unbekannt'} – "
            f"{game.black or 'Schwarz unbekannt'} | "
            f"{game.game_date or 'Datum unbekannt'}"
        )
        if game.source:
            game_label += f" | Quelle: {game.source}"
        if game.source_username:
            game_label += f" | Konto: {game.source_username}"

        # Den Beginn sofort festschreiben, bevor PGN-Aufbereitung oder
        # Stockfish-Start Zeit beanspruchen. Sonst bleibt der gespeicherte
        # Status bis zum ersten Fortschritts-Commit irreführend auf "queued".
        db.commit()
        print(
            f"Analyseauftrag für Partie {game_id} ({game_label}) gestartet "
            f"(RQ-Auftrag {current_job_id or 'ohne ID'})."
        )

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

        analysis_seconds = (
            float(seconds)
            if seconds is not None
            else float(os.getenv("STOCKFISH_ANALYSIS_SECONDS", "0.15"))
        )
        depth = max(1, min(60, int(depth)))
        nodes = max(10000, min(100000000, int(nodes)))
        multipv = max(1, min(3, int(multipv)))

        limit = build_analysis_limit(
            limit_mode,
            seconds=analysis_seconds,
            depth=depth,
            nodes=nodes,
        )

        print(
            f"Starte Stockfish für Partie {game_id} ({game_label}): "
            f"{len(moves)} Halbzüge, Modus {limit_mode}, "
            f"MultiPV {multipv}."
        )
        board = pgn_game.board()

        result_rows = []
        tactical_by_ply = {}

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

            # Ausgangsstellung mit derselben Suchbegrenzung und
            # Variantenanzahl wie im Bedienfeld analysieren.
            before_info = analyse_primary_line(
                engine,
                board,
                limit,
                multipv,
            )

            for index, move in enumerate(moves):

                mover = board.turn

                fen_before = board.fen()
                board_before_move = board.copy(stack=False)

                played_san = board.san(move)
                played_uci = move.uci()

                before_cp = score_in_white_cp(
                    before_info
                )

                before_mate_for_mover = (
                    before_info["score"].pov(mover).mate()
                )

                mate_before_white = (
                    before_info["score"].pov(chess.WHITE).mate()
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

                # Informationen zum letzten gegnerischen Schlag sichern,
                # bevor der aktuell untersuchte Zug ausgeführt wird.
                previous_capture_context = (
                    build_previous_capture_context(board)
                )

                board.push(move)

                fen_after = board.fen()

                # Eine Mattstellung ist bereits vollständig entschieden.
                # Stockfish soll nicht nochmals auf einem Brett ohne legale
                # Antwortzüge befragt werden.
                if board.is_checkmate():
                    after_info = {"pv": []}
                    after_cp = None
                    after_mate_for_mover = None
                    mate_after_white = None
                else:
                    # Stellung nach dem tatsächlich gespielten Zug.
                    after_info = analyse_primary_line(
                        engine,
                        board,
                        limit,
                        multipv,
                    )

                    after_cp = score_in_white_cp(
                        after_info
                    )

                    after_mate_for_mover = (
                        after_info["score"].pov(mover).mate()
                    )

                    mate_after_white = (
                        after_info["score"].pov(chess.WHITE).mate()
                    )

                # Beste gegnerische Antwort nach dem tatsächlich
                # gespielten Zug aus der Stockfish-Analyse ermitteln.
                opponent_pv = after_info.get("pv", [])

                if opponent_pv and opponent_pv[0] in board.legal_moves:
                    opponent_best_san = board.san(opponent_pv[0])
                    opponent_best_uci = opponent_pv[0].uci()
                else:
                    opponent_best_san = None
                    opponent_best_uci = None

                opponent_pv_san = pv_to_san(
                    board,
                    opponent_pv,
                )

                # Bewertungsverlust aus Sicht des ziehenden Spielers.
                color = "white" if mover == chess.WHITE else "black"

                if before_cp is not None and after_cp is not None:
                    if mover == chess.WHITE:
                        loss_cp = before_cp - after_cp
                    else:
                        loss_cp = after_cp - before_cp

                    loss_cp = max(0, int(loss_cp))
                else:
                    loss_cp = 0

                classification = classify_move(
                    loss_cp,
                    played_uci,
                    best_uci,
                    before_mate_for_mover,
                    after_mate_for_mover,
                    before_cp=before_cp,
                    after_cp=after_cp,
                    before_fen=fen_before,
                    mover_is_white=(mover == chess.WHITE),
                    before_info=before_info,
                    after_info=after_info,
                    engine=engine,
                    special_search_limit=limit,
                    special_multipv=multipv,
                    previous_capture_context=previous_capture_context,
                )

                # Kritische Züge werden mit denselben gewählten
                # Suchgrenzen und derselben Variantenanzahl bestätigt.
                needs_critical_search = (
                    classification in {
                        "mistake",
                        "blunder",
                        "miss",
                        "great",
                        "brilliant",
                    }
                    or (
                        not board.is_checkmate()
                        and before_mate_for_mover is not None
                        and before_mate_for_mover > 0
                        and (
                            after_mate_for_mover is None
                            or after_mate_for_mover <= 0
                            or after_mate_for_mover > before_mate_for_mover
                        )
                    )
                )

                # Im Tiefen- und Knotenzahlmodus wurden beide Stellungen
                # bereits mit genau derselben Grenze untersucht. Ein zweiter
                # Aufruf erreicht keine höhere Grenze und verdoppelt nur die
                # Arbeit. Im Zeitmodus bleibt die Zusatzsuche als bewusst
                # zusätzliche Denkzeit für kritische Züge erhalten.
                if needs_critical_search and limit_mode == "time":
                    try:
                        deeper_before_info = analyse_primary_line(
                            engine,
                            board_before_move,
                            limit,
                            multipv,
                        )
                        deeper_after_info = analyse_primary_line(
                            engine,
                            board,
                            limit,
                            multipv,
                        )

                        before_info = deeper_before_info
                        after_info = deeper_after_info

                        before_cp = score_in_white_cp(before_info)
                        after_cp = score_in_white_cp(after_info)
                        before_mate_for_mover = (
                            before_info["score"].pov(mover).mate()
                        )
                        after_mate_for_mover = (
                            after_info["score"].pov(mover).mate()
                        )
                        mate_before_white = (
                            before_info["score"].pov(chess.WHITE).mate()
                        )
                        mate_after_white = (
                            after_info["score"].pov(chess.WHITE).mate()
                        )

                        pv = before_info.get("pv", [])
                        best_move = pv[0] if pv else None
                        if best_move and best_move in board_before_move.legal_moves:
                            best_san = board_before_move.san(best_move)
                            best_uci = best_move.uci()
                        else:
                            best_san = None
                            best_uci = None
                        pv_san = pv_to_san(board_before_move, pv)

                        opponent_pv = after_info.get("pv", [])
                        if opponent_pv and opponent_pv[0] in board.legal_moves:
                            opponent_best_san = board.san(opponent_pv[0])
                            opponent_best_uci = opponent_pv[0].uci()
                        else:
                            opponent_best_san = None
                            opponent_best_uci = None
                        opponent_pv_san = pv_to_san(board, opponent_pv)

                        if before_cp is not None and after_cp is not None:
                            loss_cp = max(
                                0,
                                int(
                                    before_cp - after_cp
                                    if mover == chess.WHITE
                                    else after_cp - before_cp
                                ),
                            )

                        classification = classify_move(
                            loss_cp,
                            played_uci,
                            best_uci,
                            before_mate_for_mover,
                            after_mate_for_mover,
                            before_cp=before_cp,
                            after_cp=after_cp,
                            before_fen=fen_before,
                            mover_is_white=(mover == chess.WHITE),
                            before_info=before_info,
                            after_info=after_info,
                            engine=engine,
                            special_search_limit=limit,
                            special_multipv=multipv,
                            previous_capture_context=previous_capture_context,
                        )
                    except Exception as exc:
                        # Die Grundanalyse bleibt gültig, wenn eine
                        # optionale Nachsuche ausnahmsweise scheitert.
                        print(
                            f"Vertiefte Analyse für Halbzug {index + 1} "
                            f"fehlgeschlagen: {exc}"
                        )

                explanation = build_move_explanation(
                    classification=classification,
                    before_fen=fen_before,
                    after_fen=fen_after,
                    move_number=(index // 2) + 1,
                    mover_is_white=(mover == chess.WHITE),
                    played_move_uci=played_uci,
                    played_move_san=played_san,
                    best_move_san=best_san,
                    opponent_best_move_san=opponent_best_san,
                    opponent_pv=opponent_pv,
                    opponent_pv_san=opponent_pv_san,
                    before_cp_for_mover=(
                        before_cp if mover == chess.WHITE
                        else (-before_cp if before_cp is not None else None)
                    ),
                    after_cp_for_mover=(
                        after_cp if mover == chess.WHITE
                        else (-after_cp if after_cp is not None else None)
                    ),
                    before_mate_for_mover=before_mate_for_mover,
                    after_mate_for_mover=after_mate_for_mover,
                    best_pv=pv,
                    best_pv_san=pv_san,
                )

                candidates = detect_tactical_motifs(
                    fen_after,
                    opponent_best_uci,
                    opponent_best_san,
                )

                if candidates:
                    candidates = verify_tactical_findings(
                        fen_after_player_move=fen_after,
                        principal_variation=opponent_pv,
                        findings=candidates,
                        player_mate=after_mate_for_mover,
                        fen_before_player_move=fen_before,
                        played_move_uci=played_uci,
                    )

                # Forcierte Mattfolgen separat aus dem Stockfish-Mattwert
                # und der tatsächlich nachgespielten Hauptvariante erfassen.
                mate_finding = detect_forced_mate_finding(
                    fen_after_player_move=fen_after,
                    principal_variation=opponent_pv,
                    mate_for_player=after_mate_for_mover,
                    first_reply_san=opponent_best_san,
                )

                if mate_finding:
                    candidates.append(mate_finding)

                # Zwischenzug: Schach nach einem gegnerischen Schlag,
                # gefolgt von der Rücknahme des schlagenden Steins.
                intermezzo = detect_intermezzo_candidate(
                    fen_after_player_move=fen_after,
                    played_move_san=played_san,
                    played_move_uci=played_uci,
                    previous_capture_context=previous_capture_context,
                    principal_variation=opponent_pv,
                )

                if intermezzo:
                    candidates.append(intermezzo)

                if candidates:
                    tactical_by_ply[index + 1] = candidates

                row = MoveAnalysis(
                    game_id=game_id,
                    ply=index + 1,
                    move_number=(index // 2) + 1,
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
                    mate_before_white=mate_before_white,
                    mate_after_white=mate_after_white,
		    classification=classification,
                    explanation=explanation,
                    depth=before_info.get("depth"),
                    nodes=before_info.get("nodes"),
                    pv_san=pv_san,
                    opponent_best_move_san=opponent_best_san,
                    opponent_best_move_uci=opponent_best_uci,
                    opponent_pv_san=opponent_pv_san,
                )

                result_rows.append(row)

                # Fortschritt regelmäßig speichern.
                current_progress = index + 1

                # Nach jedem Halbzug speichern, damit auch lange Partien
                # sichtbar und zeitnah Fortschritt melden.
                if current_progress >= 1:
                    if current_job_id is not None:
                        current_game = (
                            db.query(Game)
                            .filter(Game.id == game_id)
                            .with_for_update()
                            .first()
                        )
                        if (
                            current_game is None
                            or not is_analysis_job_owner(
                                current_game.analysis_job_id,
                                current_job_id,
                            )
                        ):
                            db.rollback()
                            print(
                                f"Analyseauftrag {current_job_id} für Partie "
                                f"{game_id} wurde während der Berechnung abgelöst."
                            )
                            return
                        game = current_game

                    game.progress_plies = current_progress
                    db.commit()
                    print(
                        f"Partie {game_id} ({game_label}): "
                        f"{current_progress}/{len(moves)} Halbzüge analysiert."
                    )

                # Die bereits analysierte Stellung wird
                # als Ausgangsbasis für den nächsten Zug verwendet.
                before_info = after_info

        # Vor dem Ersetzen der gespeicherten Züge wird der Partie-Datensatz
        # gesperrt. Ein inzwischen abgelöster Auftrag darf keine neueren
        # Analyseergebnisse überschreiben.
        if current_job_id is not None:
            current_game = (
                db.query(Game)
                .filter(Game.id == game_id)
                .with_for_update()
                .first()
            )
            if (
                current_game is None
                or not is_analysis_job_owner(
                    current_game.analysis_job_id,
                    current_job_id,
                )
            ):
                db.rollback()
                print(
                    f"Analyseauftrag {current_job_id} für Partie "
                    f"{game_id} wurde vor dem Speichern abgelöst."
                )
                return
            game = current_game

        # Erst nach erfolgreicher Analyse alte Ergebnisse ersetzen.
        # Taktische Funde ausdrücklich zuerst löschen, damit dies auch
        # mit älteren Datenbankschemata ohne FK-CASCADE sicher gelingt.
        old_move_ids = [
            row[0]
            for row in db.query(MoveAnalysis.id)
            .filter(MoveAnalysis.game_id == game_id)
            .all()
        ]

        if old_move_ids:
            db.query(TacticalFinding).filter(
                TacticalFinding.move_analysis_id.in_(old_move_ids)
            ).delete(
                synchronize_session=False
            )

        db.query(MoveAnalysis).filter(
            MoveAnalysis.game_id == game_id
        ).delete(
            synchronize_session=False
        )

        db.add_all(result_rows)
        db.flush()

        move_ids_by_ply = {
            row.ply: row.id for row in result_rows
        }

        for ply, candidates in tactical_by_ply.items():
            for candidate in candidates:
                db.add(TacticalFinding(
                    move_analysis_id=move_ids_by_ply[ply],
                    **candidate,
                ))

        game.status = "completed"
        game.progress_plies = len(moves)
        game.total_plies = len(moves)
        game.analyzed_at = datetime.now(timezone.utc)

        db.commit()

        print(
            f"Partie {game_id} ({game_label}) erfolgreich analysiert. "
            f"{len(result_rows)} Halbzüge."
        )

    except Exception as exc:
        db.rollback()

        failed_game = (
            db.query(Game)
            .filter(Game.id == game_id)
            .with_for_update()
            .first()
        )

        if (
            failed_game is not None
            and is_analysis_job_owner(
                failed_game.analysis_job_id,
                current_job_id,
            )
        ):
            failed_game.status = "failed"
            failed_game.analysis_error = str(exc)[:2000]
            db.commit()
        elif failed_game is not None:
            db.rollback()

        print(
            f"Analyse von Partie {game_id} fehlgeschlagen: {exc}"
        )

        raise

    finally:
        db.close()
