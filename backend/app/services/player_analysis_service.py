from collections import Counter, defaultdict
from datetime import datetime, timezone

import chess
from sqlalchemy.orm import Session

from app.models import Game, MoveAnalysis, TacticalFinding


CLASSIFICATIONS = [
    "book",
    "brilliant",
    "great",
    "best",
    "excellent",
    "good",
    "inaccuracy",
    "mistake",
    "blunder",
    "miss",
    "missed_mate",
    "forced_loss",
    "unclassified",
]

ERROR_CLASSIFICATIONS = {
    "inaccuracy",
    "mistake",
    "blunder",
    "miss",
    "missed_mate",
}



PHASE_LABELS = {
    "opening": "Eröffnung",
    "middlegame": "Mittelspiel",
    "endgame": "Endspiel",
}


def classify_game_phase(fen: str) -> str:
    """
    Ordnet eine Stellung anhand einer nachvollziehbaren Heuristik ein:
    Eröffnung bis einschließlich Zug 12, sofern nicht bereits stark
    vereinfacht; Endspiel bei sehr wenig Figurenmaterial bzw. nach
    Damentausch und deutlicher Materialreduktion; sonst Mittelspiel.
    """
    try:
        board = chess.Board(fen)
        if not board.is_valid():
            return "middlegame"

        phase_weight = (
            4 * len(board.pieces(chess.QUEEN, chess.WHITE) | board.pieces(chess.QUEEN, chess.BLACK))
            + 2 * len(board.pieces(chess.ROOK, chess.WHITE) | board.pieces(chess.ROOK, chess.BLACK))
            + len(board.pieces(chess.BISHOP, chess.WHITE) | board.pieces(chess.BISHOP, chess.BLACK))
            + len(board.pieces(chess.KNIGHT, chess.WHITE) | board.pieces(chess.KNIGHT, chess.BLACK))
        )
        queens_remaining = bool(
            board.pieces(chess.QUEEN, chess.WHITE)
            or board.pieces(chess.QUEEN, chess.BLACK)
        )

        if phase_weight <= 6 or (not queens_remaining and phase_weight <= 10):
            return "endgame"

        if board.fullmove_number <= 12:
            return "opening"

        return "middlegame"
    except (ValueError, TypeError):
        return "middlegame"


def _game_chronology_timestamp(game: Game) -> float:
    """Bevorzugt den Partie-Endzeitpunkt; ersatzweise PGN-Datum und Importzeit."""
    try:
        end_time = int(game.external_end_time or 0)
        if end_time > 0:
            return float(end_time)
    except (TypeError, ValueError):
        pass

    raw_date = (game.game_date or "").strip()
    if raw_date and "?" not in raw_date:
        normalized = raw_date.replace(".", "-").replace("/", "-")
        try:
            parsed = datetime.fromisoformat(normalized.replace("Z", "+00:00"))
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=timezone.utc)
            return parsed.timestamp()
        except ValueError:
            pass

    if game.created_at:
        created = game.created_at
        if created.tzinfo is None:
            created = created.replace(tzinfo=timezone.utc)
        return created.timestamp()

    return 0.0


def build_player_intelligence(
    db: Session,
    player_name: str,
) -> dict | None:
    requested_name = player_name.strip()

    if not requested_name:
        return None

    normalized_name = requested_name.casefold()

    # Alle Partien des Spielers finden, unabhängig von Groß- und
    # Kleinschreibung.
    all_games = db.query(Game).all()

    player_games = [
        game
        for game in all_games
        if normalized_name in {
            (game.white or "").strip().casefold(),
            (game.black or "").strip().casefold(),
        }
    ]

    if not player_games:
        return None

    completed_games = [
        game for game in player_games
        if game.status == "completed"
    ]

    completed_ids = [game.id for game in completed_games]

    # Festhalten, mit welcher Farbe der gesuchte Spieler angetreten ist.
    game_sides = {}

    for game in completed_games:
        sides = []

        if (game.white or "").strip().casefold() == normalized_name:
            sides.append("white")

        if (game.black or "").strip().casefold() == normalized_name:
            sides.append("black")

        game_sides[game.id] = sides

    # Nur Züge abgeschlossener Partien berücksichtigen.
    if completed_ids:
        all_moves = (
            db.query(MoveAnalysis)
            .filter(MoveAnalysis.game_id.in_(completed_ids))
            .order_by(
                MoveAnalysis.game_id.asc(),
                MoveAnalysis.ply.asc(),
            )
            .all()
        )
    else:
        all_moves = []

    # Nur die Züge des gesuchten Spielers auswerten.
    player_moves = [
        move
        for move in all_moves
        if move.color in game_sides.get(move.game_id, [])
    ]

    moves_by_game = defaultdict(list)
    games_by_id = {game.id: game for game in completed_games}
    phase_by_move_id = {}

    for move in player_moves:
        moves_by_game[move.game_id].append(move)
        phase_by_move_id[move.id] = classify_game_phase(move.fen_before)

    # Phasenkennzahlen werden aus den tatsächlichen Stellungen vor den
    # Spielerzügen berechnet, nicht allein aus einer festen Zugnummer.
    phase_breakdown = []
    for phase in ("opening", "middlegame", "endgame"):
        phase_moves = [
            move for move in player_moves
            if phase_by_move_id.get(move.id) == phase
        ]
        phase_classified = [
            move for move in phase_moves
            if (move.classification or "unclassified") != "unclassified"
        ]
        phase_quality = [
            move for move in phase_classified
            if move.classification != "book"
        ]
        phase_errors = sum(
            1 for move in phase_quality
            if move.classification in ERROR_CLASSIFICATIONS
        )
        phase_cp_samples = [
            move.evaluation_loss_cp
            for move in phase_moves
            if move.evaluation_before_cp is not None
            and move.evaluation_after_cp is not None
            and move.evaluation_loss_cp is not None
        ]
        phase_positive = sum(
            1 for move in phase_quality
            if move.classification in {
                "brilliant", "great", "best", "excellent", "good"
            }
        )

        phase_breakdown.append({
            "phase": phase,
            "label": PHASE_LABELS[phase],
            "player_moves": len(phase_moves),
            "games_count": len({move.game_id for move in phase_moves}),
            "classified_moves": len(phase_classified),
            "quality_moves": len(phase_quality),
            "error_moves": phase_errors,
            "error_rate_percent": (
                round(phase_errors / len(phase_quality) * 100, 1)
                if phase_quality else None
            ),
            "best_or_good_rate_percent": (
                round(phase_positive / len(phase_quality) * 100, 1)
                if phase_quality else None
            ),
            "average_centipawn_loss_pawns": (
                round(sum(phase_cp_samples) / len(phase_cp_samples) / 100, 2)
                if phase_cp_samples else None
            ),
        })

    # Zugklassifizierungen
    raw_counts = Counter(
        move.classification or "unclassified"
        for move in player_moves
    )

    classification_counts = {
        category: raw_counts.get(category, 0)
        for category in CLASSIFICATIONS
    }

    for category in sorted(raw_counts):
        if category not in classification_counts:
            classification_counts[category] = raw_counts[category]

    analyzed_moves = len(player_moves)

    classified_moves = sum(
        count
        for category, count in classification_counts.items()
        if category != "unclassified"
    )
    quality_moves = max(
        0, classified_moves - classification_counts.get('book', 0)
    )


    error_moves = sum(
        classification_counts.get(category, 0)
        for category in ERROR_CLASSIFICATIONS
    )

    best_or_good_moves = (
        sum(
        classification_counts.get(category, 0)
        for category in (
            "brilliant",
            "great",
            "best",
            "excellent",
            "good",
        )
    )
    )

    error_rate = (
        round(error_moves / quality_moves * 100, 1) if quality_moves else None
    )

    best_or_good_rate = (
        round(best_or_good_moves / quality_moves * 100, 1) if quality_moves else None
    )

    classification_percentages = {
        category: (
            round(count / classified_moves * 100, 1)
            if classified_moves else None
        )
        for category, count in classification_counts.items()
    }

    # Centipawn-Verlust nur auswerten, wenn beide Bewertungen
    # tatsächlich Centipawn-Werte sind. Mattstellungen bleiben außen vor.
    cp_samples = [
        move.evaluation_loss_cp
        for move in player_moves
        if move.evaluation_before_cp is not None
        and move.evaluation_after_cp is not None
        and move.evaluation_loss_cp is not None
    ]

    average_loss_pawns = (
        round(sum(cp_samples) / len(cp_samples) / 100, 2)
        if cp_samples else None
    )

    # Spielbilanz aus Sicht des gesuchten Spielers.
    results = {
        "wins": 0,
        "draws": 0,
        "losses": 0,
        "unknown_result": 0,
    }

    for game in completed_games:
        sides = game_sides.get(game.id, [])

        if not sides:
            continue

        player_side = sides[0]
        result = game.result

        if result == "1/2-1/2":
            results["draws"] += 1
        elif result == "1-0":
            if player_side == "white":
                results["wins"] += 1
            else:
                results["losses"] += 1
        elif result == "0-1":
            if player_side == "black":
                results["wins"] += 1
            else:
                results["losses"] += 1
        else:
            results["unknown_result"] += 1

    rated_games = (
        results["wins"]
        + results["draws"]
        + results["losses"]
    )

    score_percentage = (
        round(
            (
                results["wins"]
                + results["draws"] * 0.5
            ) / rated_games * 100,
            1,
        )
        if rated_games else None
    )

    # Taktische Hinweise zu den Zügen des Spielers.
    player_move_ids = [move.id for move in player_moves]
    move_by_id = {move.id: move for move in player_moves}

    if player_move_ids:
        findings = (
            db.query(TacticalFinding)
            .filter(
                TacticalFinding.move_analysis_id.in_(player_move_ids)
            )
            .order_by(TacticalFinding.id.asc())
            .all()
        )
    else:
        findings = []

    motif_counter = Counter(
        finding.motif for finding in findings
    )

    confidence_counter = Counter(
        finding.confidence for finding in findings
    )

    tactical_examples = []

    for finding in findings[:10]:
        move = move_by_id.get(finding.move_analysis_id)

        if move is None:
            continue

        tactical_examples.append({
            "game_id": move.game_id,
            "player_move": move.san,
            "motif": finding.motif,
            "confidence": finding.confidence,
            "opponent_reply": finding.reply_move_san,
            "description": finding.description,
        })

    # Entwicklung nach echtem Partiedatum; Importzeit dient nur als Ersatz.
    ordered_games = sorted(
        completed_games,
        key=_game_chronology_timestamp,
    )

    game_trend = []

    for game in ordered_games[-20:]:
        game_player_moves = moves_by_game.get(game.id, [])

        counts = Counter(
            move.classification or "unclassified"
            for move in game_player_moves
        )

        game_classified = sum(
            count
            for category, count in counts.items()
            if category != "unclassified"
        )
        game_quality_moves = max(
            0, game_classified - counts.get('book', 0)
        )


        game_errors = sum(
            counts.get(category, 0)
            for category in ERROR_CLASSIFICATIONS
        )

        game_error_rate = (
            round(game_errors / game_quality_moves * 100, 1) if game_quality_moves else None
        )

        sides = game_sides.get(game.id, [])
        player_side = sides[0] if sides else None

        opponent = (
            game.black if player_side == "white"
            else game.white if player_side == "black"
            else None
        )

        game_trend.append({
            "game_id": game.id,
            "date": game.game_date,
            "created_at": (
                game.created_at.isoformat()
                if game.created_at else None
            ),
            "event": game.event,
            "opponent": opponent,
            "color": player_side,
            "result": game.result,
            "analyzed_moves": len(game_player_moves),
            "classified_moves": game_classified,
            "quality_moves": game_quality_moves,
            "error_moves": game_errors,
            "error_rate_percent": game_error_rate,
            "best_moves": counts.get("best", 0),
            "good_moves": counts.get("good", 0),
            "inaccuracies": counts.get("inaccuracy", 0),
            "mistakes": counts.get("mistake", 0),
            "blunders": counts.get("blunder", 0),
            "missed_mates": counts.get("missed_mate", 0),
            "book_moves": counts.get("book", 0),
            "brilliant_moves": counts.get("brilliant", 0),
            "great_moves": counts.get("great", 0),
            "excellent_moves": counts.get("excellent", 0),
            "miss_moves": counts.get("miss", 0),
        })

    # Gewichteter gleitender Schnitt über höchstens fünf Partien.
    # Er verhindert, dass eine sehr kurze Partie denselben Einfluss wie
    # eine lange Partie erhält.
    for index, trend_game in enumerate(game_trend):
        window = game_trend[max(0, index - 4):index + 1]
        window_errors = sum(item["error_moves"] for item in window)
        window_quality_moves = sum(item["quality_moves"] for item in window)
        trend_game["rolling_error_rate_percent"] = (
            round(window_errors / window_quality_moves * 100, 1)
            if window_quality_moves else None
        )

    # Die wichtigsten eigenen Fehler als konkrete Lernbeispiele.
    # Schwere Fehler werden bevorzugt; bei gleicher Schwere zählt der
    # größere Bewertungsverlust.
    example_priority = {
        "blunder": 0,
        "missed_mate": 1,
        "miss": 2,
        "mistake": 3,
        "inaccuracy": 4,
    }
    candidate_examples = [
        move for move in player_moves
        if (
            move.classification in example_priority
            and (move.best_move_san or move.explanation)
        )
    ]
    candidate_examples.sort(
        key=lambda move: (
            example_priority.get(move.classification, 99),
            -(move.evaluation_loss_cp or 0),
            -_game_chronology_timestamp(games_by_id[move.game_id])
            if move.game_id in games_by_id else 0,
        )
    )

    learning_examples = []
    for move in candidate_examples[:6]:
        game = games_by_id.get(move.game_id)
        if game is None:
            continue

        player_side = move.color
        opponent = (
            game.black if player_side == "white" else game.white
        )
        learning_examples.append({
            "game_id": move.game_id,
            "date": game.game_date,
            "opponent": opponent,
            "move_number": move.move_number,
            "ply": move.ply,
            "color": move.color,
            "classification": move.classification,
            "played_move_san": move.san,
            "best_move_san": move.best_move_san,
            "explanation": move.explanation,
            "best_line_san": move.pv_san,
            "opponent_line_san": move.opponent_pv_san,
            "phase": phase_by_move_id.get(move.id, "middlegame"),
            "evaluation_loss_cp": move.evaluation_loss_cp,
        })

    status_counts = Counter(
        game.status or "unknown"
        for game in player_games
    )

    return {
        "player": requested_name,
        "scope": {
            "games_found": len(player_games),
            "completed_games": len(completed_games),
            "queued_games": status_counts.get("queued", 0),
            "running_games": status_counts.get("running", 0),
            "failed_games": status_counts.get("failed", 0),
        },
        "results": {
            **results,
            "rated_games": rated_games,
            "score_percentage": score_percentage,
        },
        "move_quality": {
            "analyzed_moves": analyzed_moves,
            "classified_moves": classified_moves,
            "classification_counts": classification_counts,
            "classification_percentages": classification_percentages,
            "error_moves": error_moves,
            "error_rate_percent": error_rate,
            "best_or_good_rate_percent": best_or_good_rate,
            "forced_loss_positions": classification_counts.get(
                "forced_loss", 0
            ),
            "average_centipawn_loss_pawns": average_loss_pawns,
            "centipawn_sample_size": len(cp_samples),
        },
        "tactical_patterns": {
            "total_findings": len(findings),
            "motif_counts": dict(sorted(motif_counter.items())),
            "confidence_counts": dict(
                sorted(confidence_counter.items())
            ),
            "examples": tactical_examples,
        },
        "phase_breakdown": phase_breakdown,
        "learning_examples": learning_examples,
        "game_trend": game_trend,
        "notes": [
            "Die Leistungsstatistik berücksichtigt nur abgeschlossene Partien.",
            "Die Fehlerquote zählt Ungenauigkeiten, Fehler, Patzer, Misses und verpasste Mattmöglichkeiten.",
            "Buchzüge werden separat ausgewiesen und nicht in die Fehlerquote eingerechnet.",
            "Brilliant und Great sind AuditChess-eigene Engine-Heuristiken.",
            "Forced-loss-Züge werden nicht als neu verursachte Fehler gezählt, da die Stellung bereits zuvor verloren war.",
            "Der durchschnittliche Centipawn-Verlust berücksichtigt nur Züge mit zwei verfügbaren Centipawn-Bewertungen.",
            "Taktische Hinweise untersuchen die beste Engine-Antwort nach einem Spielerzug. Kandidaten sind kein Beweis für einen Materialgewinn.",
            "Die Spielphasen werden aus Zugnummer und Figurenmaterial heuristisch bestimmt: Eröffnung bis Zug 12, Endspiel bei stark reduziertem Material, dazwischen Mittelspiel.",
            "Ein früher Damentausch allein macht eine Stellung noch nicht zum Endspiel; maßgeblich ist zusätzlich das verbleibende Figurenmaterial.",
            "Die Fehlerquote je Phase und Partie zählt Ungenauigkeiten, Fehler, Patzer, Misses und verpasste Mattmöglichkeiten; Buchzüge sind nicht im Nenner.",
            "Der Partieverlauf verwendet das PGN-Partiedatum, ersatzweise den Importzeitpunkt; der gleitende Wert fasst bis zu fünf Partien gewichtet nach Spielerzügen zusammen.",
            "Die Lernbeispiele zeigen höchstens sechs eigene kritische Züge, nach Schwere und Bewertungsverlust geordnet.",
        ],
    }
