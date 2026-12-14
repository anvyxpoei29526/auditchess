from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
import io
import re
import statistics

import chess
import chess.pgn
from sqlalchemy.orm import Session

from app.models import Game, MoveAnalysis, TacticalFinding
from app.services.move_accuracy import (
    CLASSIFICATION_ACCURACY_WEIGHTS,
    weighted_accuracy,
    weighted_accuracy_from_counts,
)
from app.services.opening_database import (
    get_opening_database_stats,
    resolve_opening,
)


def puzzle_review_interval_days(attempts: int, failed_attempts: int = 0) -> int:
    """
    Legt den Wiederholungsabstand anhand erfolgreich gelöster Versuche fest:
    1, 2, 4, 8, 16, danach höchstens 30 Tage.
    """
    try:
        successful_attempts = max(
            1,
            int(attempts or 0) - int(failed_attempts or 0),
        )
    except (TypeError, ValueError):
        successful_attempts = 1
    return min(30, 2 ** min(successful_attempts - 1, 5))


def puzzle_review_is_due(
    solved_at: datetime | None,
    attempts: int,
    failed_attempts: int = 0,
    now: datetime | None = None,
) -> bool:
    """Prüft, ob eine gelöste Aufgabe nach ihrem letzten Erfolg wieder fällig ist."""
    if solved_at is None:
        return True
    reference_time = now or datetime.now(timezone.utc)
    if solved_at.tzinfo is None:
        solved_at = solved_at.replace(tzinfo=timezone.utc)
    if reference_time.tzinfo is None:
        reference_time = reference_time.replace(tzinfo=timezone.utc)
    interval = puzzle_review_interval_days(attempts, failed_attempts)
    return reference_time >= solved_at + timedelta(days=interval)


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





CLOCK_COMMENT_RE = re.compile(r"\[%clk\s+([0-9:.]+)\]", re.IGNORECASE)
SIMPLE_TIME_CONTROL_RE = re.compile(
    r"^(?P<base>\d+(?:\.\d+)?)(?:\+(?P<increment>\d+(?:\.\d+)?))?$"
)


def _clock_text_to_seconds(value: str) -> float | None:
    """Wandelt PGN-Uhrzeiten wie 0:09:58.3 oder 598.3 in Sekunden um."""
    try:
        parts = value.strip().split(":")
        if not parts or len(parts) > 3:
            return None
        numbers = [float(part) for part in parts]
        if any(number < 0 for number in numbers):
            return None
        if len(numbers) == 3:
            hours, minutes, seconds = numbers
            if minutes >= 60 or seconds >= 60:
                return None
            return hours * 3600 + minutes * 60 + seconds
        if len(numbers) == 2:
            minutes, seconds = numbers
            if seconds >= 60:
                return None
            return minutes * 60 + seconds
        return numbers[0]
    except (TypeError, ValueError):
        return None


def _simple_time_control(header_value: str | None) -> tuple[float, float] | None:
    """Liest einfache Fischer-Zeitkontrollen; gestaffelte Formate bleiben außen vor."""
    match = SIMPLE_TIME_CONTROL_RE.fullmatch((header_value or "").strip())
    if not match:
        return None
    try:
        base = float(match.group("base"))
        increment = float(match.group("increment") or 0)
    except (TypeError, ValueError):
        return None
    if base <= 0 or increment < 0:
        return None
    return base, increment


def extract_game_clock_samples(pgn_text: str | None) -> list[dict]:
    """
    Ermittelt Zugzeiten aus PGN-[%clk]-Kommentaren und einer einfachen
    TimeControl-Angabe. Ohne verlässliche Uhrdaten werden keine Schätzwerte erfunden.
    """
    if not pgn_text:
        return []

    try:
        game = chess.pgn.read_game(io.StringIO(pgn_text))
    except Exception:
        return []
    if game is None:
        return []

    control = _simple_time_control(game.headers.get("TimeControl"))
    if control is None:
        return []
    initial_seconds, increment_seconds = control
    previous_clock = {
        chess.WHITE: initial_seconds,
        chess.BLACK: initial_seconds,
    }
    previous_ply = {chess.WHITE: 0, chess.BLACK: 0}
    samples = []

    for node in game.mainline():
        match = CLOCK_COMMENT_RE.search(node.comment or "")
        if not match:
            continue

        current_seconds = _clock_text_to_seconds(match.group(1))
        if current_seconds is None:
            continue

        try:
            mover_color = node.parent.board().turn
        except (AttributeError, ValueError):
            continue

        ply = node.ply()
        first_expected_ply = 1 if mover_color == chess.WHITE else 2
        has_consecutive_clock = (
            ply == first_expected_ply
            if previous_ply[mover_color] == 0
            else ply - previous_ply[mover_color] == 2
        )
        elapsed = (
            previous_clock[mover_color]
            + increment_seconds
            - current_seconds
        )

        # Ein Rücksprung der Uhr oder eine fehlende Zwischenannotation darf
        # nicht als lange Bedenkzeit ausgegeben werden.
        if has_consecutive_clock and -0.75 <= elapsed <= 6 * 3600:
            samples.append({
                "ply": ply,
                "color": "white" if mover_color == chess.WHITE else "black",
                "seconds": round(max(0.0, elapsed), 1),
            })

        previous_clock[mover_color] = current_seconds
        previous_ply[mover_color] = ply

    return samples


def _build_opening_repertoire_details(
    completed_games: list[Game],
    moves_by_game: dict[int, list[MoveAnalysis]],
    game_sides: dict[int, list[str]],
) -> tuple[list[dict], dict]:
    """Ordnet Partien der ECO-Referenz zu und zeigt nur wiederholte Repertoireeinträge."""
    grouped: dict[tuple[str, str], dict] = {}
    games_total = 0
    games_from_reference = 0
    games_from_pgn = 0
    games_without_name = 0

    for game in completed_games:
        sides = game_sides.get(game.id, [])
        if not sides:
            continue

        games_total += 1
        resolved = resolve_opening(
            getattr(game, "pgn_text", None),
            getattr(game, "eco", None),
            getattr(game, "opening", None),
        )
        eco = (resolved.get("eco") or "").strip().upper() or None
        opening = (resolved.get("opening") or "").strip() or None

        if resolved.get("source") == "reference":
            games_from_reference += 1
        elif resolved.get("source") == "pgn":
            games_from_pgn += 1

        if not opening:
            games_without_name += 1
            continue

        # Varianten derselben Eröffnungsfamilie werden zusammengefaßt:
        # "Sizilianisch: Najdorf" und "Sizilianisch: Alapin" sind kein
        # getrenntes Hauptrepertoire, sondern Varianten derselben Familie.
        opening_family = opening.split(":", 1)[0].strip() or opening
        for side in sides:
            key = (opening_family.casefold(), side)
            entry = grouped.setdefault(key, {
                "opening": opening_family,
                "color": side,
                "eco_codes": set(),
                "variant_names": set(),
                "games": 0,
                "wins": 0,
                "draws": 0,
                "losses": 0,
                "score_points": 0.0,
                "player_moves": [],
                "error_moves": 0,
                "quality_moves": 0,
            })
            if eco:
                entry["eco_codes"].add(eco)
            entry["variant_names"].add(opening)
            entry["games"] += 1

            if game.result == "1/2-1/2":
                entry["draws"] += 1
                entry["score_points"] += 0.5
            elif (
                (game.result == "1-0" and side == "white")
                or (game.result == "0-1" and side == "black")
            ):
                entry["wins"] += 1
                entry["score_points"] += 1.0
            elif game.result in {"1-0", "0-1"}:
                entry["losses"] += 1

            side_moves = [
                move for move in moves_by_game.get(game.id, [])
                if move.color == side
            ]
            entry["player_moves"].extend(side_moves)
            for move in side_moves:
                if move.classification in ERROR_CLASSIFICATIONS:
                    entry["error_moves"] += 1
                if move.classification not in {"book", "unclassified", None}:
                    entry["quality_moves"] += 1

    report = []
    for entry in grouped.values():
        rated_games = entry["wins"] + entry["draws"] + entry["losses"]
        quality_moves = entry["quality_moves"]
        eco_codes = sorted(entry["eco_codes"])
        report.append({
            "eco": eco_codes[0] if len(eco_codes) == 1 else None,
            "eco_codes": eco_codes,
            "variants": len(entry["variant_names"]),
            "opening": entry["opening"],
            "color": entry["color"],
            "games": entry["games"],
            "wins": entry["wins"],
            "draws": entry["draws"],
            "losses": entry["losses"],
            "score_percentage": (
                round(entry["score_points"] / rated_games * 100, 1)
                if rated_games else None
            ),
            "accuracy_percent": weighted_accuracy(
                move.classification for move in entry["player_moves"]
            ),
            "error_rate_percent": (
                round(entry["error_moves"] / quality_moves * 100, 1)
                if quality_moves else None
            ),
        })

    report.sort(
        key=lambda item: (
            -item["games"],
            item["score_percentage"] if item["score_percentage"] is not None else -1,
            item["opening"].casefold(),
            item["color"],
        )
    )
    single_use_openings = sum(1 for item in report if item["games"] == 1)
    repeated_openings = [
        item for item in report if item["games"] >= 2
    ]

    summary = {
        "games_total": games_total,
        "games_named": games_total - games_without_name,
        "games_from_reference": games_from_reference,
        "games_from_pgn": games_from_pgn,
        "games_without_name": games_without_name,
        "unique_openings": len(report),
        "repeated_openings": len(repeated_openings),
        "single_use_openings": single_use_openings,
    }
    return repeated_openings[:12], summary


def build_opening_repertoire(
    completed_games: list[Game],
    moves_by_game: dict[int, list[MoveAnalysis]],
    game_sides: dict[int, list[str]],
) -> list[dict]:
    """Gibt nur mindestens zweimal gespielte Eröffnungen je Farbe zurück."""
    report, _summary = _build_opening_repertoire_details(
        completed_games,
        moves_by_game,
        game_sides,
    )
    return report


def build_clock_analysis(
    completed_games: list[Game],
    moves_by_game: dict[int, list[MoveAnalysis]],
    game_sides: dict[int, list[str]],
    games_by_id: dict[int, Game],
) -> dict:
    """Erstellt Zeitkennzahlen nur aus vorhandenen und auswertbaren PGN-Uhrdaten."""
    move_lookup = {
        (game_id, move.ply): move
        for game_id, moves in moves_by_game.items()
        for move in moves
    }
    samples = []
    annotated_game_ids = set()

    for game in completed_games:
        player_sides = set(game_sides.get(game.id, []))
        if not player_sides:
            continue
        game_samples = extract_game_clock_samples(game.pgn_text)
        for sample in game_samples:
            if sample["color"] not in player_sides:
                continue
            move = move_lookup.get((game.id, sample["ply"]))
            if move is None or move.color != sample["color"]:
                continue
            annotated_game_ids.add(game.id)
            recorded_game = games_by_id.get(game.id) or game
            samples.append({
                "game_id": game.id,
                "date": game.game_date,
                "opponent": (
                    recorded_game.black
                    if sample["color"] == "white"
                    else recorded_game.white
                ),
                "move_number": move.move_number,
                "color": move.color,
                "san": move.san,
                "seconds": sample["seconds"],
                "classification": move.classification,
                "phase": classify_game_phase(move.fen_before),
            })

    durations = [item["seconds"] for item in samples]
    longest = sorted(
        samples,
        key=lambda item: item["seconds"],
        reverse=True,
    )[:5]

    return {
        "available": bool(samples),
        "annotated_games": len(annotated_game_ids),
        "moves_with_clock": len(samples),
        "average_thinking_seconds": (
            round(statistics.mean(durations), 1) if durations else None
        ),
        "median_thinking_seconds": (
            round(statistics.median(durations), 1) if durations else None
        ),
        "longest_thinking_moves": longest,
        "note": (
            "Aus PGN-Uhrkommentaren und einfacher TimeControl berechnet."
            if samples else
            "Keine auswertbaren Zuguhren gefunden. Benötigt werden PGN-[%clk]-Kommentare "
            "und eine einfache TimeControl-Angabe wie 600+5."
        ),
    }


def build_weakness_report(
    classification_counts: dict,
    phase_breakdown: list[dict],
    quality_moves: int,
    completed_games: int,
) -> dict:
    """Leitet vorsichtige, belegte Lernschwerpunkte aus eigenen Zügen ab."""
    quality_sample = max(0, int(quality_moves or 0))
    game_sample = max(0, int(completed_games or 0))
    weaknesses = []

    def add_weakness(
        key: str,
        title: str,
        evidence_count: int,
        rate: float | None,
        summary: str,
        recommendation: str,
        severity_weight: float = 1.0,
    ) -> None:
        if evidence_count <= 0:
            return

        measured_rate = (
            float(rate)
            if rate is not None
            else (
                evidence_count / quality_sample * 100
                if quality_sample else 0.0
            )
        )
        level = (
            "hoch" if measured_rate >= 15
            else "mittel" if measured_rate >= 7
            else "beobachten"
        )
        weaknesses.append({
            "key": key,
            "title": title,
            "level": level,
            "evidence_count": int(evidence_count),
            "error_rate_percent": round(measured_rate, 1),
            "summary": summary,
            "recommendation": recommendation,
            "_priority": measured_rate * severity_weight,
        })

    missed_chances = (
        int(classification_counts.get("miss", 0) or 0)
        + int(classification_counts.get("missed_mate", 0) or 0)
    )
    add_weakness(
        "tactical_opportunities",
        "Taktische Chancen und Mattmöglichkeiten",
        missed_chances,
        None,
        (
            f"{missed_chances} verpasste taktische Chancen oder Mattmöglichkeiten "
            "wurden in den ausgewerteten eigenen Zügen erkannt."
        ),
        (
            "Vor jedem Zug zuerst Schachgebote, Schlagzüge und unmittelbare "
            "Drohungen beider Seiten prüfen. Danach mindestens zwei "
            "Kandidatenzüge samt gegnerischer Antwort berechnen."
        ),
        1.45,
    )

    severe_errors = (
        int(classification_counts.get("blunder", 0) or 0)
        + int(classification_counts.get("mistake", 0) or 0)
    )
    add_weakness(
        "calculation_accuracy",
        "Schwere Rechenfehler",
        severe_errors,
        None,
        (
            f"{severe_errors} eigene Züge wurden als Fehler oder Patzer "
            "eingestuft."
        ),
        (
            "Bei kritischen Stellungen die gegnerischen Schachgebote, "
            "Schlagzüge und direkten Angriffe zuerst durchrechnen; erst "
            "danach den eigenen Plan wählen."
        ),
        1.1,
    )

    inaccuracies = int(classification_counts.get("inaccuracy", 0) or 0)
    add_weakness(
        "move_precision",
        "Zuggenauigkeit",
        inaccuracies,
        None,
        f"{inaccuracies} eigene Züge wurden als Ungenauigkeit eingestuft.",
        (
            "Vor dem Ziehen kurz prüfen, welche Figur durch den Zug "
            "schlechter steht und welche gegnerische Antwort den eigenen "
            "Plan am stärksten stört."
        ),
        0.85,
    )

    for phase in phase_breakdown:
        phase_moves = int(phase.get("quality_moves", 0) or 0)
        phase_errors = int(phase.get("error_moves", 0) or 0)
        rate = phase.get("error_rate_percent")
        # Kleine Teilmengen werden nicht als verlässliche Phasenschwäche ausgegeben.
        if phase_moves < 8 or phase_errors <= 0 or rate is None:
            continue
        phase_key = str(phase.get("phase") or "phase")
        phase_label = str(phase.get("label") or PHASE_LABELS.get(phase_key, "Spielphase"))
        add_weakness(
            f"phase_{phase_key}",
            f"{phase_label}: Fehlerquote",
            phase_errors,
            float(rate),
            (
                f"In der {phase_label.lower()} traten {phase_errors} kritische "
                f"Züge bei {phase_moves} auswertbaren eigenen Zügen auf."
            ),
            (
                f"Die {phase_label.lower()} gezielt nachspielen. Vor allem "
                "Stellungen vor kritischen Zügen erneut aufbauen und die "
                "Kandidatenzüge ohne Engine-Hilfe vergleichen."
            ),
            1.0,
        )

    weaknesses.sort(
        key=lambda item: (
            item["_priority"],
            item["evidence_count"],
            item["title"],
        ),
        reverse=True,
    )
    for item in weaknesses:
        item.pop("_priority", None)

    if quality_sample >= 200 and game_sample >= 10:
        data_quality = "belastbar"
        data_quality_label = "Gute Datenbasis"
    elif quality_sample >= 50 and game_sample >= 3:
        data_quality = "vorläufig"
        data_quality_label = "Vorläufige Datenbasis"
    else:
        data_quality = "gering"
        data_quality_label = "Noch geringe Datenbasis"

    if weaknesses:
        summary = (
            f"Die stärksten Hinweise beruhen auf {quality_sample} "
            f"auswertbaren eigenen Zügen aus {game_sample} abgeschlossenen Partien."
        )
    else:
        summary = (
            "Aus den bisher klassifizierten Zügen lässt sich noch keine "
            "wiederkehrende Schwäche sicher ableiten."
        )

    return {
        "data_quality": data_quality,
        "data_quality_label": data_quality_label,
        "completed_games": game_sample,
        "quality_moves": quality_sample,
        "summary": summary,
        "weaknesses": weaknesses[:3],
    }


def build_training_plan(weakness_report: dict) -> dict:
    """Erstellt einen umsetzbaren Wochenplan aus dem wichtigsten Lernhinweis."""
    weaknesses = weakness_report.get("weaknesses", [])
    primary = weaknesses[0] if weaknesses else None

    if primary:
        focus = primary["title"]
        focus_detail = primary["recommendation"]
    else:
        focus = "Rechendisziplin und Zugkontrolle"
        focus_detail = (
            "Arbeite bei jeder kritischen Stellung die gegnerischen "
            "Schachgebote, Schlagzüge und Drohungen systematisch durch."
        )

    tasks = [
        {
            "id": "personal_puzzles",
            "title": "Eigene Fehlerstellungen lösen",
            "frequency": "3 Einheiten je Woche",
            "target": "5 Aufgaben je Einheit",
            "description": (
                "Nutze den persönlichen Taktiktrainer. Ziehe erst, wenn "
                "Du die gegnerische Antwort und den taktischen Grund geprüft hast."
            ),
            "minutes": 15,
        },
        {
            "id": "focus_training",
            "title": f"Schwerpunkt: {focus}",
            "frequency": "2 Einheiten je Woche",
            "target": "15 Minuten je Einheit",
            "description": focus_detail,
            "minutes": 15,
        },
        {
            "id": "game_review",
            "title": "Eine Partie nachbesprechen",
            "frequency": "1 Einheit je Woche",
            "target": "1 abgeschlossene Partie",
            "description": (
                "Öffne drei kritische Stellen Deiner jüngsten Partie und "
                "finde zunächst ohne Engine einen besseren Plan."
            ),
            "minutes": 20,
        },
        {
            "id": "weekly_review",
            "title": "Wochenrückblick",
            "frequency": "1 Einheit je Woche",
            "target": "Die Entwicklung prüfen",
            "description": (
                "Vergleiche Fehlerquote und gelöste eigene Aufgaben mit "
                "der Vorwoche. Behalte den Schwerpunkt nur bei, wenn die "
                "Fehler weiterhin gehäuft auftreten."
            ),
            "minutes": 10,
        },
    ]

    return {
        "period_days": 7,
        "weekly_puzzle_target": 15,
        "focus": focus,
        "focus_detail": focus_detail,
        "tasks": tasks,
    }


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
            "accuracy_percent": weighted_accuracy(
                move.classification for move in phase_quality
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
        0,
        classified_moves
        - classification_counts.get("book", 0)
    )

    accuracy_scored_moves = sum(
        classification_counts.get(category, 0)
        for category in CLASSIFICATION_ACCURACY_WEIGHTS
    )
    accuracy_percent = weighted_accuracy_from_counts(classification_counts)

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
            0, game_classified - counts.get("book", 0)
        )
        game_accuracy = weighted_accuracy(
            move.classification for move in game_player_moves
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
            "accuracy_percent": game_accuracy,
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
        window_moves = [
            move
            for window_game in window
            for move in moves_by_game.get(window_game["game_id"], [])
        ]
        trend_game["rolling_accuracy_percent"] = weighted_accuracy(
            move.classification for move in window_moves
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

    opening_repertoire, opening_repertoire_summary = _build_opening_repertoire_details(
        completed_games,
        moves_by_game,
        game_sides,
    )
    opening_database = get_opening_database_stats()
    clock_analysis = build_clock_analysis(
        completed_games,
        moves_by_game,
        game_sides,
        games_by_id,
    )

    weakness_report = build_weakness_report(
        classification_counts,
        phase_breakdown,
        quality_moves,
        len(completed_games),
    )
    training_plan = build_training_plan(weakness_report)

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
            "accuracy_percent": accuracy_percent,
            "accuracy_scored_moves": accuracy_scored_moves,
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
        "opening_repertoire": opening_repertoire,
        "opening_repertoire_summary": opening_repertoire_summary,
        "opening_database": opening_database,
        "clock_analysis": clock_analysis,
        "weakness_report": weakness_report,
        "training_plan": training_plan,
        "learning_examples": learning_examples,
        "game_trend": game_trend,
        "notes": [
            "Die Leistungsstatistik berücksichtigt nur abgeschlossene Partien.",
            "Die Fehlerquote zählt Ungenauigkeiten, Fehler, Patzer, Misses und verpasste Mattmöglichkeiten.",
            "Buchzüge werden separat ausgewiesen und nicht in die Fehlerquote eingerechnet.",
            "Brilliant und Great sind AuditChess-eigene Engine-Heuristiken.",
            "Forced-loss-Züge werden weder als neu verursachte Fehler noch für die Accuracy gezählt, da die Stellung bereits zuvor verloren war.",
            "Die Accuracy ist ein gewichteter Mittelwert der Zugklassen: Brilliant 100, Great 96, Best 92, Excellent 86, Good 78, Inaccuracy 45, Mistake 20, Miss 15, Missed Mate 5, Blunder 0. Buchzüge, nicht klassifizierte Züge und bereits verlorene Stellungen bleiben außen vor.",
            "Der durchschnittliche Centipawn-Verlust berücksichtigt nur Züge mit zwei verfügbaren Centipawn-Bewertungen.",
            "Taktische Hinweise untersuchen die beste Engine-Antwort nach einem Spielerzug. Kandidaten sind kein Beweis für einen Materialgewinn.",
            "Die Spielphasen werden aus Zugnummer und Figurenmaterial heuristisch bestimmt: Eröffnung bis Zug 12, Endspiel bei stark reduziertem Material, dazwischen Mittelspiel.",
            "Ein früher Damentausch allein macht eine Stellung noch nicht zum Endspiel; maßgeblich ist zusätzlich das verbleibende Figurenmaterial.",
            "Das Eröffnungsrepertoire gruppiert vorhandene ECO- und Eröffnungsnamen getrennt nach Weiß und Schwarz.",
            clock_analysis["note"],
            "Die Fehlerquote je Phase und Partie zählt Ungenauigkeiten, Fehler, Patzer, Misses und verpasste Mattmöglichkeiten; Buchzüge sind nicht im Nenner.",
            "Der Partieverlauf verwendet das PGN-Partiedatum, ersatzweise den Importzeitpunkt; der gleitende Wert fasst bis zu fünf Partien gewichtet nach Spielerzügen zusammen.",
            "Die Lernbeispiele zeigen höchstens sechs eigene kritische Züge, nach Schwere und Bewertungsverlust geordnet.",
        ],
    }
