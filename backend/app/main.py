import io
import json
import os
import threading
import time
from collections import OrderedDict
import re
import uuid
from datetime import datetime, timedelta, timezone
from typing import Literal
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen
from contextlib import asynccontextmanager

import chess
import chess.engine
import chess.pgn
import psycopg

from fastapi import (
    FastAPI,
    UploadFile,
    File,
    HTTPException,
    Depends,
)

from pydantic import BaseModel, Field

from fastapi.middleware.cors import CORSMiddleware

from redis import Redis
from rq import Queue
from rq.command import send_stop_job_command

from sqlalchemy.orm import Session

from app.database import Base, engine, SessionLocal
from app.models import Game, MoveAnalysis, TacticalFinding, PuzzleProgress

from sqlalchemy import text, func, or_


# Kurzlebiger Prozessspeicher für bereits berechnete Sandbox-Stellungen.
_SEQUENCE_ANALYSIS_CACHE: OrderedDict[tuple, dict] = OrderedDict()
_SEQUENCE_ANALYSIS_CACHE_LOCK = threading.Lock()
_SEQUENCE_ANALYSIS_CACHE_MAX = 2048

# Chess.com empfiehlt serielle PubAPI-Anfragen. Die Sperre verhindert,
# daß parallele Refresh-/Import-Aufrufe den externen Dienst gleichzeitig anfragen.
_CHESSCOM_API_LOCK = threading.Lock()


class PositionAnalysisRequest(BaseModel):
    fen: str
    history_start_fen: str | None = None
    history_moves_uci: list[str] = Field(default_factory=list, max_length=160)
    limit_mode: Literal["time", "depth", "nodes"] = "time"
    seconds: float = Field(default=1.0, ge=0.1, le=30.0)
    depth: int = Field(default=24, ge=1, le=60)
    nodes: int = Field(default=1000000, ge=10000, le=100000000)
    multipv: int = Field(default=3, ge=1, le=3)


class GameReanalysisRequest(BaseModel):
    limit_mode: Literal["time", "depth", "nodes"] = "time"
    seconds: float = Field(default=0.8, ge=0.1, le=30.0)
    depth: int = Field(default=24, ge=1, le=60)
    nodes: int = Field(default=1000000, ge=10000, le=100000000)
    multipv: int = Field(default=3, ge=1, le=3)


class ChessComImportRequest(BaseModel):
    username: str = Field(min_length=1, max_length=50)
    count: int = Field(default=25, ge=1, le=100)


class PuzzleAttemptRequest(BaseModel):
    player_name: str = Field(min_length=1, max_length=120)
    move_uci: str | None = Field(default=None, min_length=4, max_length=5)
    reveal: bool = False


class PuzzleReplyRequest(BaseModel):
    player_name: str = Field(min_length=1, max_length=120)
    fen: str = Field(min_length=20, max_length=120)


class PositionSequenceAnalysisRequest(BaseModel):
    fens: list[str] = Field(min_length=2, max_length=161)
    moves_uci: list[str] | None = Field(default=None, max_length=160)
    limit_mode: Literal["time", "depth", "nodes"] = "time"
    seconds: float = Field(default=0.25, ge=0.1, le=30.0)
    depth: int = Field(default=18, ge=1, le=60)
    nodes: int = Field(default=250000, ge=10000, le=100000000)
    multipv: int = Field(default=1, ge=1, le=3)


class SandboxGameSaveRequest(BaseModel):
    white: str = Field(min_length=1, max_length=120)
    black: str = Field(min_length=1, max_length=120)
    pgn_text: str = Field(min_length=1, max_length=120000)


def normalize_termination(value: str | None) -> str | None:
    if not value or not str(value).strip():
        return None

    raw = str(value).strip()
    normalized = raw.casefold().replace("_", " ").replace("-", " ")

    if "timeout" in normalized or "time forfeit" in normalized or "timevsinsufficient" in normalized:
        return "timeout"
    if "resign" in normalized:
        return "resignation"
    if "abandon" in normalized or "leave" in normalized:
        return "abandoned"
    if "checkmat" in normalized:
        return "checkmate"
    if "stalemat" in normalized:
        return "stalemate"
    if "agreed" in normalized:
        return "agreed_draw"
    if "repetition" in normalized:
        return "repetition"
    if "insufficient" in normalized:
        return "insufficient_material"
    if "50move" in normalized or "50 move" in normalized:
        return "fifty_move_rule"
    if "rules infraction" in normalized:
        return "rules_infraction"
    if "unterminated" in normalized:
        return "unterminated"
    if normalized == "normal":
        return "normal"
    return raw[:80]


def parse_pgn_clock_seconds(value: str) -> float | None:
    try:
        parts = [float(part) for part in value.strip().split(":")]
        if len(parts) == 3:
            hours, minutes, seconds = parts
            if minutes >= 60 or seconds >= 60:
                return None
            return hours * 3600 + minutes * 60 + seconds
        if len(parts) == 2:
            minutes, seconds = parts
            if seconds >= 60:
                return None
            return minutes * 60 + seconds
    except (TypeError, ValueError):
        return None
    return None


def extract_pgn_clock_snapshots(pgn_text: str | None) -> dict[int, dict[str, float | None]]:
    """Liefert den zuletzt bekannten Reststand beider Uhren nach jedem Halbzug."""
    if not pgn_text or not pgn_text.strip():
        return {}

    try:
        parsed_game = chess.pgn.read_game(io.StringIO(pgn_text))
    except Exception:
        return {}
    if parsed_game is None or parsed_game.errors:
        return {}

    snapshots: dict[int, dict[str, float | None]] = {}
    white_seconds = None
    black_seconds = None
    clock_pattern = re.compile(r"\[%clk\s+([0-9]+(?::[0-5]?\d){1,2}(?:\.\d+)?)\]")

    for ply, node in enumerate(parsed_game.mainline(), start=1):
        match = clock_pattern.search(node.comment or "")
        if match and node.parent is not None:
            seconds = parse_pgn_clock_seconds(match.group(1))
            if seconds is not None:
                if node.parent.board().turn == chess.WHITE:
                    white_seconds = seconds
                else:
                    black_seconds = seconds

        snapshots[ply] = {
            "clock_white_seconds": white_seconds,
            "clock_black_seconds": black_seconds,
        }

    return snapshots


def termination_from_pgn(parsed_game: chess.pgn.Game) -> str | None:
    termination = normalize_termination(parsed_game.headers.get("Termination"))
    if termination and termination not in {"normal", "unterminated"}:
        return termination

    try:
        final_board = parsed_game.end().board()
        if final_board.is_checkmate():
            return "checkmate"
        if final_board.is_stalemate():
            return "stalemate"
        if final_board.is_repetition(3):
            return "repetition"
    except Exception:
        pass

    return termination


def chesscom_game_termination(remote: dict) -> str | None:
    result_to_termination = {
        "resigned": "resignation",
        "timeout": "timeout",
        "abandoned": "abandoned",
        "checkmated": "checkmate",
        "stalemate": "stalemate",
        "agreed": "agreed_draw",
        "repetition": "repetition",
        "insufficient": "insufficient_material",
        "50move": "fifty_move_rule",
        "timevsinsufficient": "timeout",
    }

    for color in ("white", "black"):
        player = remote.get(color)
        if isinstance(player, dict):
            player_result = str(player.get("result") or "").casefold()
            if player_result in result_to_termination:
                return result_to_termination[player_result]

    pgn_text = remote.get("pgn")
    if isinstance(pgn_text, str) and pgn_text.strip():
        try:
            parsed_game = chess.pgn.read_game(io.StringIO(pgn_text))
            if parsed_game is not None and not parsed_game.errors:
                return termination_from_pgn(parsed_game)
        except Exception:
            pass

    return None



@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(bind=engine)

    with engine.begin() as connection:
        connection.execute(
            text("""
                ALTER TABLE move_analyses
                ADD COLUMN IF NOT EXISTS classification
                VARCHAR(20) NOT NULL DEFAULT 'unclassified'
            """)
        )

        connection.execute(
            text("""
                UPDATE move_analyses
                SET classification = CASE
                    WHEN uci = best_move_uci THEN 'best'
                    WHEN evaluation_loss_cp < 50 THEN 'good'
                    WHEN evaluation_loss_cp < 100 THEN 'inaccuracy'
                    WHEN evaluation_loss_cp < 200 THEN 'mistake'
                    ELSE 'blunder'
                END
                WHERE classification = 'unclassified'
            """)
        )

    with engine.begin() as connection:
        connection.execute(text("""
            ALTER TABLE move_analyses
            ADD COLUMN IF NOT EXISTS opponent_best_move_san VARCHAR(20)
        """))

        connection.execute(text("""
            ALTER TABLE move_analyses
            ADD COLUMN IF NOT EXISTS opponent_best_move_uci VARCHAR(20)
        """))

        connection.execute(text("""
            ALTER TABLE move_analyses
            ADD COLUMN IF NOT EXISTS opponent_pv_san TEXT
        """))

    with engine.begin() as connection:
        connection.execute(text("""
            ALTER TABLE move_analyses
            ADD COLUMN IF NOT EXISTS explanation TEXT
        """))

    # Felder für die Chess.com-Synchronisation älterer Datenbanken.
    with engine.begin() as connection:
        connection.execute(text("""
            ALTER TABLE games
            ADD COLUMN IF NOT EXISTS source VARCHAR(30)
        """))
        connection.execute(text("""
            ALTER TABLE games
            ADD COLUMN IF NOT EXISTS source_username VARCHAR(80)
        """))
        connection.execute(text("""
            ALTER TABLE games
            ADD COLUMN IF NOT EXISTS external_id VARCHAR(120)
        """))
        connection.execute(text("""
            ALTER TABLE games
            ADD COLUMN IF NOT EXISTS external_end_time INTEGER
        """))
        connection.execute(text("""
            ALTER TABLE games
            ADD COLUMN IF NOT EXISTS termination VARCHAR(80)
        """))
        connection.execute(text("""
            CREATE INDEX IF NOT EXISTS ix_games_source_username
            ON games (source_username)
        """))
        connection.execute(text("""
            CREATE INDEX IF NOT EXISTS ix_games_external_end_time
            ON games (external_end_time)
        """))
        connection.execute(text("""
            CREATE UNIQUE INDEX IF NOT EXISTS uq_games_external_id
            ON games (external_id)
            WHERE external_id IS NOT NULL
        """))

    # Neue Wiederholungsfelder für bereits bestehende Rätsel-Fortschrittstabellen.
    # create_all() legt Tabellen an, ergänzt jedoch keine Spalten vorhandener Tabellen.
    with engine.begin() as connection:
        connection.execute(text("""
            ALTER TABLE puzzle_progress
            ADD COLUMN IF NOT EXISTS last_attempt_at TIMESTAMP WITH TIME ZONE
        """))
        connection.execute(text("""
            ALTER TABLE puzzle_progress
            ADD COLUMN IF NOT EXISTS solved_at TIMESTAMP WITH TIME ZONE
        """))

    yield


app = FastAPI(
    title="AuditChess API",
    description="Lokale Schachanalyse mit Stockfish",
    version="0.2.0",
    lifespan=lifespan,
)


app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:3000",
        "http://127.0.0.1:3000",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def get_db():
    db = SessionLocal()

    try:
        yield db
    finally:
        db.close()


def get_queue():
    connection = Redis.from_url(
        os.getenv("REDIS_URL", "redis://redis:6379/0")
    )

    return Queue(
        "analysis",
        connection=connection,
    )


def game_summary(game: Game):
    termination = game.termination
    # Ältere Importe können nur "normal" oder "unterminated" gespeichert
    # haben. Den tatsächlichen Endgrund nachträglich aus der PGN ableiten.
    if game.pgn_text and termination in {None, "normal", "unterminated"}:
        try:
            parsed_game = chess.pgn.read_game(io.StringIO(game.pgn_text))
            if parsed_game is not None and not parsed_game.errors:
                inferred_termination = termination_from_pgn(parsed_game)
                if inferred_termination:
                    termination = inferred_termination
        except Exception:
            pass

    return {
        "id": game.id,
        "white": game.white,
        "black": game.black,
        "result": game.result,
        "termination": termination,
        "event": game.event,
        "game_date": game.game_date,
        "eco": game.eco,
        "opening": game.opening,
        "status": game.status,
        "progress_plies": game.progress_plies,
        "total_plies": game.total_plies,
        "analysis_error": game.analysis_error,
        "source": game.source,
        "source_username": game.source_username,
        "created_at": game.created_at.isoformat(),
    }


@app.get("/")
def root():
    return {
        "application": "AuditChess",
        "status": "running",
        "version": "0.2.0",
    }


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/health/dependencies")
def dependency_health():
    results = {}

    try:
        with psycopg.connect(
            os.environ["DATABASE_URL"],
            connect_timeout=3,
        ) as connection:
            connection.execute("SELECT 1")

        results["postgres"] = "ok"

    except Exception:
        results["postgres"] = "error"

    try:
        client = Redis.from_url(
            os.getenv("REDIS_URL", "redis://redis:6379/0"),
            socket_connect_timeout=3,
        )

        client.ping()
        client.close()

        results["redis"] = "ok"

    except Exception:
        results["redis"] = "error"

    if any(value != "ok" for value in results.values()):
        raise HTTPException(
            status_code=503,
            detail={
                "status": "degraded",
                "dependencies": results,
            },
        )

    return {
        "status": "ok",
        "dependencies": results,
    }


@app.post("/api/games/import")
async def import_game(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
):
    filename = (file.filename or "").lower()

    if not filename.endswith(".pgn"):
        raise HTTPException(
            status_code=400,
            detail="Bitte eine Datei mit der Endung .pgn hochladen.",
        )

    raw_data = await file.read(3_000_001)

    if len(raw_data) > 3_000_000:
        raise HTTPException(
            status_code=413,
            detail="Die PGN-Datei darf maximal 3 MB groß sein.",
        )

    try:
        pgn_text = raw_data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise HTTPException(
            status_code=400,
            detail="Die PGN-Datei muss UTF-8-kodiert sein.",
        )

    MAX_GAMES_PER_UPLOAD = 100

    pgn_stream = io.StringIO(pgn_text)
    parsed_games = []
    rejected_games = []
    game_number = 0

    # Alle Partien zunächst einlesen und prüfen.
    # Erst danach werden Datenbankeinträge angelegt.
    while True:
        try:
            parsed_game = chess.pgn.read_game(pgn_stream)
        except Exception as exc:
            rejected_games.append({
                "game_number": game_number + 1,
                "reason": f"PGN-Parserfehler: {str(exc)[:500]}",
            })
            break

        if parsed_game is None:
            break

        game_number += 1

        if game_number > MAX_GAMES_PER_UPLOAD:
            raise HTTPException(
                status_code=413,
                detail=(
                    f"Eine Datei darf höchstens "
                    f"{MAX_GAMES_PER_UPLOAD} Partien enthalten."
                ),
            )

        if parsed_game.errors:
            rejected_games.append({
                "game_number": game_number,
                "reason": "; ".join(
                    str(error) for error in parsed_game.errors
                )[:1000],
            })
            continue

        moves = list(parsed_game.mainline_moves())

        if not moves:
            rejected_games.append({
                "game_number": game_number,
                "reason": "Die Partie enthält keine Züge.",
            })
            continue

        headers = parsed_game.headers

        result = headers.get("Result", "*")
        if result not in ["1-0", "0-1", "1/2-1/2", "*"]:
            result = "*"

        exporter = chess.pgn.StringExporter(
            headers=True,
            variations=True,
            comments=True,
            columns=80,
        )

        game_pgn = parsed_game.accept(exporter)

        parsed_games.append({
            "game_number": game_number,
            "white": headers.get("White") or "Unknown",
            "black": headers.get("Black") or "Unknown",
            "result": result,
            "termination": termination_from_pgn(parsed_game),
            "event": headers.get("Event"),
            "game_date": headers.get("Date"),
            "eco": headers.get("ECO"),
            "opening": headers.get("Opening"),
            "pgn_text": game_pgn,
            "total_plies": len(moves),
        })

    if game_number == 0:
        raise HTTPException(
            status_code=400,
            detail="Keine gültige Schachpartie in der Datei gefunden.",
        )

    if not parsed_games:
        raise HTTPException(
            status_code=400,
            detail={
                "message": "Keine analysierbare Partie gefunden.",
                "rejected_games": rejected_games,
            },
        )

    # Redis-Verbindung vorbereiten.
    try:
        queue = get_queue()
        queue_error = None
    except Exception as exc:
        queue = None
        queue_error = str(exc)

    imported_games = []

    for item in parsed_games:
        game = Game(
            white=item["white"],
            black=item["black"],
            result=item["result"],
            termination=item["termination"],
            event=item["event"],
            game_date=item["game_date"],
            eco=item["eco"],
            opening=item["opening"],
            pgn_text=item["pgn_text"],
            status="queued",
            total_plies=item["total_plies"],
        )

        # Jede Partie einzeln speichern.
        try:
            db.add(game)
            db.commit()
            db.refresh(game)
        except Exception as exc:
            db.rollback()

            rejected_games.append({
                "game_number": item["game_number"],
                "reason": f"Datenbankfehler: {str(exc)[:500]}",
            })
            continue

        game_id = game.id
        job_id = None
        enqueue_error = queue_error

        # Für jede gespeicherte Partie einen eigenen Analyseauftrag anlegen.
        if queue is not None:
            try:
                job = queue.enqueue(
                    "app.services.analysis_service.analyze_game",
                    game_id,
                    job_timeout=3600,
                )

                job_id = job.id
                game.analysis_job_id = job_id

                db.commit()
                db.refresh(game)

            except Exception as exc:
                db.rollback()
                enqueue_error = str(exc)

        # Falls der Auftrag nicht gestartet werden konnte,
        # bleibt die Partie gespeichert und erhält den Status failed.
        if enqueue_error is not None:
            failure_message = (
                "Analysejob konnte nicht gestartet werden: "
                f"{enqueue_error}"
            )

            try:
                stored_game = db.get(Game, game_id)

                if stored_game is not None:
                    stored_game.status = "failed"
                    stored_game.analysis_error = failure_message
                    db.commit()
                    db.refresh(stored_game)
                    game = stored_game

            except Exception:
                db.rollback()
                game.status = "failed"
                game.analysis_error = failure_message

        imported_games.append({
            **game_summary(game),
            "job_id": job_id,
        })

    if not imported_games:
        raise HTTPException(
            status_code=500,
            detail={
                "message": "Keine Partie konnte gespeichert werden.",
                "rejected_games": rejected_games,
            },
        )

    started_count = sum(
        1 for item in imported_games
        if item["job_id"] is not None
    )

    failed_count = sum(
        1 for item in imported_games
        if item["status"] == "failed"
    )

    first_game = imported_games[0]

    return {
        **first_game,
        "imported_count": len(imported_games),
        "started_count": started_count,
        "failed_count": failed_count,
        "detected_count": game_number,
        "rejected_games": rejected_games,
        "message": (
            f"{len(imported_games)} Partie(n) gespeichert; "
            f"{started_count} Analyseauftrag/-aufträge gestartet."
        ),
        "games": imported_games,
    }






CHESSCOM_USERNAME_ALIASES = {
    # Häufige PGN-Schreibweise des Spielers Magnus Carlsen.
    "carlsen,m": "magnuscarlsen",
    "carlsen, m": "magnuscarlsen",
    "magnus carlsen": "magnuscarlsen",
}


def normalize_chesscom_username(value: str) -> str:
    raw_value = value.strip()
    alias_key = " ".join(raw_value.casefold().split())
    username = CHESSCOM_USERNAME_ALIASES.get(alias_key, raw_value).strip().lower()

    if not re.fullmatch(r"[a-z0-9_-]{1,25}", username):
        raise HTTPException(
            status_code=400,
            detail=(
                "Bitte gib einen gültigen Chess.com-Benutzernamen ein. "
                "Die PGN-Schreibweise „Carlsen,M“ wird als "
                "„magnuscarlsen“ erkannt."
            ),
        )

    return username


def chesscom_player_name_variants(username: str) -> list[str]:
    variants = {username.casefold()}

    variants.add(username.replace("_", " ").replace("-", " "))

    if username == "magnuscarlsen":
        variants.update({
            "magnus carlsen",
            "carlsen,m",
            "carlsen, m",
            "magnuscarlsen",
        })

    return sorted(variants)


def fetch_chesscom_json(url: str) -> dict:
    if not url.startswith("https://api.chess.com/"):
        raise HTTPException(
            status_code=502,
            detail="Chess.com lieferte eine ungültige Archivadresse.",
        )

    request = Request(
        url,
        headers={
            "User-Agent": (
                "AuditChess/0.4 "
                "(https://github.com/anvyxpoei29526/auditchess)"
            ),
            "Accept": "application/json",
        },
    )

    try:
        raw = None
        for attempt in range(2):
            try:
                # Die Sperre umfaßt Anfrage UND Lesen der Antwort. Damit können
                # auch zwei gleichzeitig gestartete Imports Chess.com nicht
                # parallel mit PubAPI-Anfragen belasten.
                with _CHESSCOM_API_LOCK:
                    with urlopen(request, timeout=25) as response:
                        raw = response.read(30_000_001)
                break
            except HTTPError as exc:
                if exc.code == 429 and attempt == 0:
                    retry_after = (exc.headers or {}).get("Retry-After")
                    try:
                        wait_seconds = int(float(retry_after))
                    except (TypeError, ValueError):
                        wait_seconds = 2

                    # Nicht unbegrenzt einen Web-Request blockieren. Bei
                    # längeren Vorgaben meldet der zweite Versuch den 429.
                    time.sleep(max(1, min(30, wait_seconds)))
                    continue
                raise

        if raw is None:
            raise HTTPException(
                status_code=502,
                detail="Chess.com lieferte keine Antwort auf die Archivabfrage.",
            )

        if len(raw) > 30_000_000:
            raise HTTPException(
                status_code=502,
                detail="Die Chess.com-Antwort überschreitet die Größenbegrenzung.",
            )

        return json.loads(raw.decode("utf-8"))

    except HTTPError as exc:
        if exc.code == 404:
            raise HTTPException(
                status_code=404,
                detail="Chess.com-Benutzer oder Spielarchiv nicht gefunden.",
            ) from exc

        if exc.code == 429:
            retry_after = (exc.headers or {}).get("Retry-After")
            suffix = (
                f" Chess.com empfiehlt eine Wartezeit von {retry_after} Sekunden."
                if retry_after and str(retry_after).isdigit()
                else ""
            )
            raise HTTPException(
                status_code=429,
                detail=(
                    "Chess.com hat die Anfragen vorübergehend begrenzt. "
                    "Der Abruf wurde bereits einmal wiederholt."
                    f"{suffix} Bitte später erneut versuchen."
                ),
            ) from exc

        raise HTTPException(
            status_code=502,
            detail=f"Chess.com meldet HTTP {exc.code}.",
        ) from exc

    except (URLError, TimeoutError, OSError) as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Chess.com ist derzeit nicht erreichbar: {exc}",
        ) from exc

    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise HTTPException(
            status_code=502,
            detail="Chess.com lieferte keine gültige JSON-Antwort.",
        ) from exc


def fetch_chesscom_archives(username: str) -> list[str]:
    # Chess.com erwartet den Benutzernamen in API-Pfaden kleingeschrieben.
    encoded = quote(username.lower(), safe="")
    url = f"https://api.chess.com/pub/player/{encoded}/games/archives"
    data = fetch_chesscom_json(url)

    archives = data.get("archives", [])

    if not isinstance(archives, list):
        raise HTTPException(
            status_code=502,
            detail="Chess.com lieferte eine ungültige Archivliste.",
        )

    return archives


def archive_month(archive_url: str) -> str | None:
    match = re.search(r"/(\d{4})/(\d{2})$", archive_url)

    if not match:
        return None

    return f"{match.group(1)}/{match.group(2)}"


def fetch_recent_chesscom_games(
    username: str,
    count: int,
    known_external_ids: set[str] | None = None,
) -> list[dict]:
    archives = fetch_chesscom_archives(username)
    found = []
    seen_ids = set()
    known_ids = known_external_ids or set()

    # Vom jüngsten Monat rückwärts so lange suchen, bis X bislang unbekannte
    # Partien gefunden sind. Bereits importierte Partien verbrauchen das Limit
    # nicht und blockieren dadurch keine älteren, noch fehlenden Partien.
    for archive_url in reversed(archives):
        try:
            archive_data = fetch_chesscom_json(archive_url)
        except HTTPException as exc:
            if exc.status_code == 404:
                continue
            raise

        games = archive_data.get("games", [])
        if not isinstance(games, list):
            continue

        for game in games:
            if not isinstance(game, dict) or not game.get("pgn"):
                continue

            external_id = str(game.get("uuid") or game.get("url") or "")
            if not external_id:
                continue

            if external_id in known_ids or external_id in seen_ids:
                continue

            seen_ids.add(external_id)
            found.append(game)

        if len(found) >= count:
            break

    found.sort(
        key=lambda item: int(item.get("end_time") or 0),
        reverse=True,
    )

    return found[:count]


def fetch_new_chesscom_games(
    username: str,
    last_end_time: int,
    known_external_ids: set[str],
) -> list[dict]:
    archives = fetch_chesscom_archives(username)
    last_month = datetime.fromtimestamp(
        last_end_time,
        timezone.utc,
    ).strftime("%Y/%m")

    found = []
    seen_ids = set()
    scanned_archives = 0

    # Nur den Monat der zuletzt importierten Partie und neuere Monate prüfen.
    # Innerhalb dieser begrenzten Auswahl entscheidet allein die externe
    # Chess.com-ID über Duplikate: Ein Archiv kann Partien verspätet oder in
    # anderer Reihenfolge sichtbar machen, so daß end_time nicht als harte
    # Importgrenze taugt.
    last_time_text = datetime.fromtimestamp(
        last_end_time,
        timezone.utc,
    ).isoformat()
    print(
        f"Chess.com-Aktualisierung für @{username}: letzter Import "
        f"{last_time_text}; prüfe Archive ab {last_month}.",
        flush=True,
    )

    for archive_url in reversed(archives):
        month = archive_month(archive_url)
        if month is not None and month < last_month:
            break

        try:
            archive_data = fetch_chesscom_json(archive_url)
        except HTTPException as exc:
            if exc.status_code == 404:
                continue
            raise

        scanned_archives += 1
        games = archive_data.get("games", [])
        if not isinstance(games, list):
            print(
                f"Chess.com-Archiv {month or archive_url}: ungültige Partienliste.",
                flush=True,
            )
            continue

        archive_new_count = 0
        for game in games:
            if not isinstance(game, dict) or not game.get("pgn"):
                continue

            external_id = str(game.get("uuid") or game.get("url") or "")
            if not external_id:
                continue

            if external_id in known_external_ids or external_id in seen_ids:
                continue

            seen_ids.add(external_id)
            found.append(game)
            archive_new_count += 1

        print(
            f"Chess.com-Archiv {month or archive_url}: "
            f"{len(games)} Einträge, {archive_new_count} unbekannte PGN-Partien.",
            flush=True,
        )

    found.sort(
        key=lambda item: int(item.get("end_time") or 0),
        reverse=True,
    )
    print(
        f"Chess.com-Aktualisierung für @{username}: "
        f"{scanned_archives} Archive geprüft, {len(found)} neue Kandidaten.",
        flush=True,
    )
    return found

def store_chesscom_games(
    username: str,
    remote_games: list[dict],
    db: Session,
) -> tuple[list[dict], list[dict], int, int]:
    imported_games = []
    rejected_games = []
    started_count = 0
    duplicate_count = 0

    try:
        queue = get_queue()
        queue_error = None
    except Exception as exc:
        queue = None
        queue_error = str(exc)

    for index, remote in enumerate(remote_games, start=1):
        remote_termination = chesscom_game_termination(remote)
        external_id = str(
            remote.get("uuid") or remote.get("url") or ""
        )

        if not external_id:
            rejected_games.append({
                "game_number": index,
                "reason": "Chess.com lieferte keine eindeutige Spielkennung.",
            })
            continue

        already_imported = (
            db.query(Game)
            .filter(Game.external_id == external_id)
            .first()
        )

        if already_imported:
            # Ältere Imports können die Endursache noch nicht enthalten.
            # Beim nächsten Chess.com-Abgleich wird sie nachgetragen.
            if remote_termination and already_imported.termination != remote_termination:
                already_imported.termination = remote_termination
                try:
                    db.commit()
                except Exception:
                    db.rollback()
            duplicate_count += 1
            continue

        # Bei einem vorangegangenen PGN-Import kann dieselbe Partie bereits
        # vorhanden sein. Die Chess.com-Site-Adresse ist dann der sichere
        # Schlüssel, um den vorhandenen Datensatz mit der externen Kennung
        # zu versehen, statt die Partie ein zweites Mal anzulegen.
        remote_url = str(remote.get("url") or "").strip()
        if remote_url.startswith("https://www.chess.com/"):
            existing_pgn_game = (
                db.query(Game)
                .filter(Game.pgn_text.contains(remote_url, autoescape=True))
                .first()
            )

            if existing_pgn_game is not None:
                if existing_pgn_game.external_id is None:
                    try:
                        matched_end_time = int(remote.get("end_time") or 0)
                    except (TypeError, ValueError):
                        matched_end_time = 0

                    existing_pgn_game.source = "chess.com"
                    existing_pgn_game.source_username = username.lower()
                    existing_pgn_game.external_id = external_id
                    existing_pgn_game.external_end_time = matched_end_time
                    existing_pgn_game.termination = (
                        remote_termination or existing_pgn_game.termination
                    )

                    try:
                        db.commit()
                    except Exception:
                        db.rollback()
                        rejected_games.append({
                            "game_number": index,
                            "reason": "Vorhandene PGN-Partie konnte nicht mit Chess.com verknüpft werden.",
                        })
                        continue

                duplicate_count += 1
                continue

        pgn_text = remote.get("pgn")

        # Fallback für PGN-Importe ohne Chess.com-Site-Header:
        # Gleiche Spieler, gleiches Datum und identische legale Zugfolge
        # kennzeichnen dieselbe Partie, auch wenn die URL fehlt.
        fallback_handled = False
        if isinstance(pgn_text, str) and pgn_text.strip():
            try:
                remote_match_game = chess.pgn.read_game(io.StringIO(pgn_text))
                if remote_match_game is not None and not remote_match_game.errors:
                    remote_signature = tuple(
                        move.uci()
                        for move in remote_match_game.mainline_moves()
                    )
                    remote_initial_fen = remote_match_game.board().fen()
                    remote_headers = remote_match_game.headers
                    remote_white = (remote_headers.get("White") or "Unknown").casefold()
                    remote_black = (remote_headers.get("Black") or "Unknown").casefold()
                    candidates_query = (
                        db.query(Game)
                        .filter(
                            Game.external_id.is_(None),
                            func.lower(Game.white) == remote_white,
                            func.lower(Game.black) == remote_black,
                        )
                    )
                    remote_date = remote_headers.get("Date")
                    if remote_date and remote_date != "????.??.??":
                        candidates_query = candidates_query.filter(
                            Game.game_date == remote_date
                        )

                    for existing_pgn_game in candidates_query.all():
                        existing_parsed = chess.pgn.read_game(
                            io.StringIO(existing_pgn_game.pgn_text)
                        )
                        if existing_parsed is None or existing_parsed.errors:
                            continue

                        existing_signature = tuple(
                            move.uci()
                            for move in existing_parsed.mainline_moves()
                        )
                        if (
                            existing_parsed.board().fen() != remote_initial_fen
                            or existing_signature != remote_signature
                        ):
                            continue

                        fallback_handled = True
                        try:
                            matched_end_time = int(remote.get("end_time") or 0)
                        except (TypeError, ValueError):
                            matched_end_time = 0

                        existing_pgn_game.source = "chess.com"
                        existing_pgn_game.source_username = username.lower()
                        existing_pgn_game.external_id = external_id
                        existing_pgn_game.external_end_time = matched_end_time
                        existing_pgn_game.termination = (
                            remote_termination or existing_pgn_game.termination
                        )

                        try:
                            db.commit()
                        except Exception:
                            db.rollback()
                            rejected_games.append({
                                "game_number": index,
                                "reason": "Vergleichbare PGN-Partie konnte nicht mit Chess.com verknüpft werden.",
                            })
                        else:
                            duplicate_count += 1
                        break
            except Exception:
                # Die reguläre PGN-Prüfung weiter unten liefert die
                # maßgebliche Fehlermeldung für fehlerhafte Importdaten.
                pass

        if fallback_handled:
            continue

        if not isinstance(pgn_text, str) or not pgn_text.strip():
            rejected_games.append({
                "game_number": index,
                "reason": "Die Partie enthält keine PGN-Daten.",
            })
            continue

        try:
            parsed_game = chess.pgn.read_game(io.StringIO(pgn_text))
        except Exception as exc:
            rejected_games.append({
                "game_number": index,
                "reason": f"PGN-Parserfehler: {str(exc)[:300]}",
            })
            continue

        if parsed_game is None or parsed_game.errors:
            rejected_games.append({
                "game_number": index,
                "reason": "Die Chess.com-PGN konnte nicht gelesen werden.",
            })
            continue

        moves = list(parsed_game.mainline_moves())

        if not moves:
            rejected_games.append({
                "game_number": index,
                "reason": "Die Partie enthält keine Züge.",
            })
            continue

        headers = parsed_game.headers
        result = headers.get("Result", "*")

        if result not in ["1-0", "0-1", "1/2-1/2", "*"]:
            result = "*"

        exporter = chess.pgn.StringExporter(
            headers=True,
            variations=True,
            comments=True,
            columns=80,
        )

        normalized_pgn = parsed_game.accept(exporter)

        try:
            external_end_time = int(remote.get("end_time") or 0)
        except (TypeError, ValueError):
            external_end_time = 0

        game = Game(
            white=headers.get("White") or "Unknown",
            black=headers.get("Black") or "Unknown",
            result=result,
            termination=remote_termination or termination_from_pgn(parsed_game),
            event=headers.get("Event"),
            game_date=headers.get("Date"),
            eco=headers.get("ECO"),
            opening=headers.get("Opening"),
            pgn_text=normalized_pgn,
            status="queued",
            total_plies=len(moves),
            source="chess.com",
            source_username=username.lower(),
            external_id=external_id,
            external_end_time=external_end_time,
        )

        try:
            db.add(game)
            db.commit()
            db.refresh(game)

        except Exception as exc:
            db.rollback()
            rejected_games.append({
                "game_number": index,
                "reason": f"Datenbankfehler: {str(exc)[:300]}",
            })
            continue

        job_id = None
        enqueue_error = queue_error

        if queue is not None:
            try:
                job = queue.enqueue(
                    "app.services.analysis_service.analyze_game",
                    game.id,
                    job_timeout=3600,
                )

                job_id = job.id
                game.analysis_job_id = job_id
                db.commit()
                db.refresh(game)
                started_count += 1

            except Exception as exc:
                db.rollback()
                enqueue_error = str(exc)

        if enqueue_error is not None:
            try:
                stored_game = db.get(Game, game.id)

                if stored_game is not None:
                    stored_game.status = "failed"
                    stored_game.analysis_error = (
                        "Analysejob konnte nicht gestartet werden: "
                        f"{enqueue_error}"
                    )
                    db.commit()
                    db.refresh(stored_game)
                    game = stored_game

            except Exception:
                db.rollback()

        imported_games.append({
            **game_summary(game),
            "job_id": job_id,
        })

    return imported_games, rejected_games, started_count, duplicate_count


@app.get("/api/chesscom/players")
def get_chesscom_players(
    db: Session = Depends(get_db),
):
    rows = (
        db.query(Game.source_username)
        .filter(
            Game.source == "chess.com",
            Game.source_username.isnot(None),
        )
        .distinct()
        .all()
    )

    players = sorted(
        {row[0] for row in rows if row[0]},
        key=str.casefold,
    )

    return {"players": players}


@app.get("/api/chesscom/status/{username}")
def get_chesscom_status(
    username: str,
    db: Session = Depends(get_db),
):
    username = normalize_chesscom_username(username)

    last_end_time = (
        db.query(func.max(Game.external_end_time))
        .filter(
            Game.source == "chess.com",
            func.lower(Game.source_username) == username,
        )
        .scalar()
    )

    source_game_count = (
        db.query(func.count(Game.id))
        .filter(
            Game.source == "chess.com",
            func.lower(Game.source_username) == username,
        )
        .scalar()
        or 0
    )

    name_variants = chesscom_player_name_variants(username)
    existing_games_count = (
        db.query(func.count(Game.id))
        .filter(
            or_(
                func.lower(Game.source_username) == username,
                func.lower(Game.white).in_(name_variants),
                func.lower(Game.black).in_(name_variants),
            )
        )
        .scalar()
        or 0
    )

    return {
        "username": username,
        "initialized": last_end_time is not None,
        "last_game_end_time": last_end_time,
        "chesscom_games_count": int(source_game_count),
        "existing_games_count": int(existing_games_count),
    }


@app.post("/api/chesscom/import")
def import_chesscom_games(
    request: ChessComImportRequest,
    db: Session = Depends(get_db),
):
    username = normalize_chesscom_username(request.username)

    known_rows = (
        db.query(Game.external_id)
        .filter(
            Game.source == "chess.com",
            func.lower(Game.source_username) == username,
            Game.external_id.isnot(None),
        )
        .all()
    )
    known_external_ids = {row[0] for row in known_rows if row[0]}

    remote_games = fetch_recent_chesscom_games(
        username,
        request.count,
        known_external_ids,
    )

    if not remote_games:
        return {
            "username": username,
            "imported_count": 0,
            "started_count": 0,
            "duplicate_count": 0,
            "rejected_games": [],
            "games": [],
            "message": (
                "Im derzeit gelieferten Chess.com-Archiv sind keine "
                "bislang unbekannten Partien sichtbar. Die öffentliche "
                "Chess.com-API erneuert Archivdaten höchstens alle "
                "12 Stunden; neue Partien können daher noch fehlen. "
                "Bitte später erneut versuchen oder die Partie bis dahin "
                "als PGN importieren."
            ),
        }

    imported, rejected, started, duplicates = store_chesscom_games(
        username,
        remote_games,
        db,
    )

    if not imported and duplicates == 0:
        raise HTTPException(
            status_code=400,
            detail={
                "message": "Keine Partie konnte importiert werden.",
                "rejected_games": rejected,
            },
        )

    return {
        "username": username,
        "imported_count": len(imported),
        "started_count": started,
        "duplicate_count": duplicates,
        "rejected_games": rejected,
        "games": imported,
        "message": (
            f"{len(imported)} neue Partie(n) aus den neuesten "
            f"{request.count} bislang unbekannten Archivpartien importiert; "
            f"{duplicates} bereits vorhandene übersprungen; "
            f"{started} Analyseaufträge gestartet."
        ),
    }


@app.post("/api/chesscom/refresh")
def refresh_chesscom_games(
    request: ChessComImportRequest,
    db: Session = Depends(get_db),
):
    username = normalize_chesscom_username(request.username)

    last_end_time = (
        db.query(func.max(Game.external_end_time))
        .filter(
            Game.source == "chess.com",
            func.lower(Game.source_username) == username.lower(),
        )
        .scalar()
    )

    if last_end_time is None:
        name_variants = chesscom_player_name_variants(username)
        existing_player_game = (
            db.query(Game.id)
            .filter(
                or_(
                    func.lower(Game.source_username) == username,
                    func.lower(Game.white).in_(name_variants),
                    func.lower(Game.black).in_(name_variants),
                )
            )
            .first()
        )

        if existing_player_game is None:
            raise HTTPException(
                status_code=409,
                detail=(
                    "Für diesen Spieler gibt es noch keinen Erstimport "
                    "und keine lokal gespeicherten Partien. Lade zuerst "
                    "die letzten Partien herunter."
                ),
            )

        # Vorhandene lokale Partien erlauben den ersten Abgleich mit
        # Chess.com. Dabei werden PGNs mit passender Site-Adresse verknüpft.
        remote_games = fetch_recent_chesscom_games(username, request.count)
        if not remote_games:
            raise HTTPException(
                status_code=404,
                detail="Für diesen Spieler wurden keine PGN-Partien gefunden.",
            )

        imported, rejected, started, duplicates = store_chesscom_games(
            username,
            remote_games,
            db,
        )

        return {
            "username": username,
            "imported_count": len(imported),
            "started_count": started,
            "duplicate_count": duplicates,
            "rejected_games": rejected,
            "games": imported,
            "message": (
                f"Erstsynchronisierung abgeschlossen: "
                f"{len(imported)} neue Partie(n) importiert, "
                f"{duplicates} vorhandene Partie(n) abgeglichen; "
                f"{started} Analyseaufträge gestartet."
            ),
        }

    known_rows = (
        db.query(Game.external_id)
        .filter(
            Game.source == "chess.com",
            func.lower(Game.source_username) == username.lower(),
            Game.external_id.isnot(None),
        )
        .all()
    )

    known_external_ids = {
        row[0] for row in known_rows if row[0]
    }

    remote_games = fetch_new_chesscom_games(
        username,
        int(last_end_time),
        known_external_ids,
    )

    if not remote_games:
        return {
            "username": username,
            "imported_count": 0,
            "started_count": 0,
            "duplicate_count": 0,
            "rejected_games": [],
            "games": [],
            "message": (
                "Im derzeit gelieferten Chess.com-Archiv sind keine neuen "
                "Partien sichtbar. Die öffentliche Chess.com-API erneuert "
                "Archivdaten höchstens alle 12 Stunden; neue Partien können "
                "daher noch fehlen. Bitte später erneut aktualisieren oder "
                "die Partie bis dahin als PGN importieren."
            ),
        }

    imported, rejected, started, duplicates = store_chesscom_games(
        username,
        remote_games,
        db,
    )

    return {
        "username": username,
        "imported_count": len(imported),
        "started_count": started,
        "duplicate_count": duplicates,
        "rejected_games": rejected,
        "games": imported,
        "message": (
            f"{len(imported)} neue Partie(n) importiert; "
            f"{started} Analyseaufträge gestartet."
            if imported
            else "Keine neuen Partien importiert."
        ),
    }



def game_accuracy_fields(
    db: Session,
    game_ids: list[int],
) -> dict[int, dict[str, float | None]]:
    """Berechnet die klassengewichtete Accuracy für Weiß und Schwarz getrennt."""
    if not game_ids:
        return {}

    from app.services.move_accuracy import weighted_accuracy

    rows = (
        db.query(
            MoveAnalysis.game_id,
            MoveAnalysis.color,
            MoveAnalysis.classification,
        )
        .filter(MoveAnalysis.game_id.in_(game_ids))
        .all()
    )

    classifications: dict[tuple[int, str], list[str]] = {}
    for game_id, color, classification in rows:
        side = (color or "").strip().casefold()
        category = (classification or "unclassified").strip().casefold()
        if side not in {"white", "black"}:
            continue
        classifications.setdefault((game_id, side), []).append(category)

    result: dict[int, dict[str, float | None]] = {}
    for game_id in game_ids:
        result[game_id] = {
            f"{side}_accuracy": weighted_accuracy(
                classifications.get((game_id, side), [])
            )
            for side in ("white", "black")
        }

    return result


@app.get("/api/games/failed-count")
def get_failed_game_count(
    db: Session = Depends(get_db),
):
    return {
        "failed_count": (
            db.query(Game)
            .filter(Game.status == "failed")
            .count()
        )
    }


@app.get("/api/games")
def get_games(
    player: str | None = None,
    db: Session = Depends(get_db),
):
    from app.services.player_analysis_service import _game_chronology_timestamp

    games_query = db.query(Game)
    if player and player.strip():
        search_term = player.strip().casefold()
        games_query = games_query.filter(
            or_(
                func.lower(Game.white).contains(search_term, autoescape=True),
                func.lower(Game.black).contains(search_term, autoescape=True),
                func.lower(Game.source_username).contains(search_term, autoescape=True),
            )
        )

    games = games_query.all()
    # Keine feste Obergrenze: Die Oberfläche lädt weitere Einträge aus dieser
    # vollständigen Liste nach und muß auch ältere Partien auffinden können.
    games.sort(key=_game_chronology_timestamp, reverse=True)

    accuracy_by_game = game_accuracy_fields(
        db,
        [game.id for game in games],
    )

    return [
        {
            **game_summary(game),
            **accuracy_by_game.get(
                game.id,
                {"white_accuracy": None, "black_accuracy": None},
            ),
        }
        for game in games
    ]


def build_position_board(
    fen: str,
    history_start_fen: str | None = None,
    history_moves_uci: list[str] | None = None,
) -> chess.Board:
    """Baut eine Stellung mit vollständigem Zugstapel für Remisregeln auf."""
    try:
        target_board = chess.Board(fen)
    except (ValueError, TypeError) as exc:
        raise HTTPException(
            status_code=422,
            detail="Die übermittelte FEN-Stellung ist ungültig.",
        ) from exc

    if not target_board.is_valid():
        raise HTTPException(
            status_code=422,
            detail="Die FEN-Stellung ist keine gültige Schachstellung.",
        )

    history_moves = history_moves_uci or []
    if history_start_fen is None:
        if history_moves:
            raise HTTPException(
                status_code=422,
                detail="Für die Zuggeschichte fehlt die Ausgangsstellung.",
            )
        return target_board

    try:
        board = chess.Board(history_start_fen)
    except (ValueError, TypeError) as exc:
        raise HTTPException(
            status_code=422,
            detail="Die Ausgangsstellung der Zuggeschichte ist ungültig.",
        ) from exc

    if not board.is_valid():
        raise HTTPException(
            status_code=422,
            detail="Die Ausgangsstellung der Zuggeschichte ist keine gültige Schachstellung.",
        )

    for index, uci in enumerate(history_moves, start=1):
        try:
            move = chess.Move.from_uci(uci)
        except (ValueError, TypeError) as exc:
            raise HTTPException(
                status_code=422,
                detail=f"Der Zug {index} der Zuggeschichte hat keine gültige UCI-Notation.",
            ) from exc
        if move not in board.legal_moves:
            raise HTTPException(
                status_code=422,
                detail=f"Der Zug {index} der Zuggeschichte ist nicht legal.",
            )
        board.push(move)

    if (
        board.board_fen() != target_board.board_fen()
        or board.turn != target_board.turn
        or board.castling_rights != target_board.castling_rights
    ):
        raise HTTPException(
            status_code=422,
            detail="Die Zuggeschichte führt nicht zur übermittelten Stellung.",
        )

    return board


def position_terminal_status(board: chess.Board) -> str | None:
    if board.is_checkmate():
        return "checkmate"
    if board.is_stalemate():
        return "stalemate"
    if board.is_repetition(3):
        return "repetition"
    if board.is_insufficient_material():
        return "insufficient_material"
    if board.is_seventyfive_moves():
        return "seventyfive_moves"
    return None


@app.post("/api/analyze/position")
def analyze_position(request: PositionAnalysisRequest):
    """
    Analysiert eine beliebige legale Stellung mit Stockfish.
    Es werden keinerlei Partiedaten in der Datenbank verändert.
    """
    board = build_position_board(
        request.fen,
        request.history_start_fen,
        request.history_moves_uci,
    )
    terminal_status = position_terminal_status(board)
    if terminal_status is not None:
        terminal_messages = {
            "checkmate": "Schachmatt. Die Partie ist beendet.",
            "stalemate": "Patt. Remis – es gibt keinen legalen Zug.",
            "repetition": "Remis durch dreifache Stellungswiederholung.",
            "insufficient_material": "Remis wegen unzureichenden Materials.",
            "seventyfive_moves": "Remis nach der 75-Züge-Regel.",
        }
        return {
            "fen": board.fen(),
            "evaluation_cp_white": 0 if terminal_status != "checkmate" else None,
            "mate_white": (
                -1 if board.turn == chess.WHITE else 1
            ) if terminal_status == "checkmate" else None,
            "best_move_san": None,
            "best_move_uci": None,
            "pv_san": None,
            "depth": None,
            "nodes": None,
            "lines": [],
            "terminal_status": terminal_status,
            "terminal_message": terminal_messages[terminal_status],
        }

    engine_path = os.getenv(
        "STOCKFISH_PATH",
        "/usr/local/bin/stockfish",
    )
    engine_workdir = os.getenv(
        "STOCKFISH_WORKDIR",
        "/opt/stockfish",
    )
    threads = max(1, int(os.getenv("STOCKFISH_THREADS", "6")))
    hash_mb = max(16, int(os.getenv("STOCKFISH_HASH_MB", "512")))

    try:
        with chess.engine.SimpleEngine.popen_uci(
            engine_path,
            timeout=120,
            cwd=engine_workdir,
        ) as stockfish:
            stockfish.configure({
                "Threads": threads,
                "Hash": hash_mb,
            })

            if request.limit_mode == "depth":
                search_limit = chess.engine.Limit(
                    depth=request.depth
                )
            elif request.limit_mode == "nodes":
                search_limit = chess.engine.Limit(
                    nodes=request.nodes
                )
            else:
                search_limit = chess.engine.Limit(
                    time=request.seconds
                )

            infos = stockfish.analyse(
                board,
                search_limit,
                multipv=request.multipv,
            )

    except Exception as exc:
        raise HTTPException(
            status_code=503,
            detail=f"Stockfish konnte die Stellung nicht analysieren: {exc}",
        ) from exc

    if isinstance(infos, dict):
        infos = [infos]

    lines = []

    for rank, info in enumerate(infos, start=1):
        score = info.get("score")

        if score is None:
            continue

        score_white = score.pov(chess.WHITE)
        evaluation_cp_white = score_white.score()
        mate_white = score_white.mate()

        principal_variation = info.get("pv", [])
        pv_board = board.copy()
        pv_san = []

        for pv_move in principal_variation:
            try:
                pv_san.append(pv_board.san(pv_move))
                pv_board.push(pv_move)
            except (ValueError, AssertionError):
                break

        best_move = principal_variation[0] if principal_variation else None

        best_move_san = (
            board.san(best_move)
            if best_move is not None
            else None
        )
        best_move_uci = (
            best_move.uci()
            if best_move is not None
            else None
        )

        lines.append({
            "rank": rank,
            "evaluation_cp_white": evaluation_cp_white,
            "mate_white": mate_white,
            "best_move_san": best_move_san,
            "best_move_uci": best_move_uci,
            "pv_san": " ".join(pv_san) if pv_san else None,
            "depth": info.get("depth"),
            "nodes": info.get("nodes"),
        })

    primary = lines[0] if lines else {
        "evaluation_cp_white": None,
        "mate_white": None,
        "best_move_san": None,
        "best_move_uci": None,
        "pv_san": None,
        "depth": None,
        "nodes": None,
    }

    return {
        "fen": board.fen(),
        **primary,
        "lines": lines,
    }





@app.post("/api/analyze/sequence")
def analyze_position_sequence(request: PositionSequenceAnalysisRequest):
    """
    Bewertet legale Stellungen mit Stockfish und kann – bei mitgelieferten
    UCI-Zügen – dieselbe Zugklassifikation wie die gespeicherte Partieanalyse liefern.
    Die Route verändert keine gespeicherten Partien.
    """
    from app.services.analysis_service import (
        analyse_primary_line,
        classify_move,
        pv_to_san,
        score_in_white_cp,
    )
    from app.services.move_explanations import build_move_explanation
    from app.services.tactical_advanced import build_previous_capture_context

    boards = []
    for fen in request.fens:
        try:
            board = chess.Board(fen)
        except (ValueError, TypeError) as exc:
            raise HTTPException(
                status_code=422,
                detail="Eine Stellung der Zugfolge enthält eine ungültige FEN.",
            ) from exc

        if not board.is_valid():
            raise HTTPException(
                status_code=422,
                detail="Eine Stellung der Zugfolge ist keine gültige Schachstellung.",
            )
        boards.append(board)

    if request.moves_uci is not None:
        if len(request.moves_uci) != len(boards) - 1:
            raise HTTPException(
                status_code=422,
                detail="Die Anzahl der übermittelten Züge passt nicht zur Stellungsfolge.",
            )
        for index, uci in enumerate(request.moves_uci):
            try:
                move = chess.Move.from_uci(uci)
            except ValueError as exc:
                raise HTTPException(
                    status_code=422,
                    detail=f"Der Zug {index + 1} enthält keine gültige UCI-Notation.",
                ) from exc
            before_board = boards[index]
            if move not in before_board.legal_moves:
                raise HTTPException(
                    status_code=422,
                    detail=f"Der Zug {index + 1} ist in der übermittelten Stellung nicht legal.",
                )
            replay = before_board.copy(stack=True)
            replay.push(move)
            after_board = boards[index + 1]
            if (
                replay.board_fen() != after_board.board_fen()
                or replay.turn != after_board.turn
                or replay.castling_rights != after_board.castling_rights
            ):
                raise HTTPException(
                    status_code=422,
                    detail=f"Der Zug {index + 1} stimmt nicht mit der folgenden Stellung überein.",
                )
            # Die Folgeposition erhält den tatsächlichen Zugstapel. Nur so
            # kann eine spätere dreifache Wiederholung erkannt werden.
            boards[index + 1] = replay

    if request.limit_mode == "depth":
        search_limit = chess.engine.Limit(depth=request.depth)
    elif request.limit_mode == "nodes":
        search_limit = chess.engine.Limit(nodes=request.nodes)
    else:
        search_limit = chess.engine.Limit(time=request.seconds)

    engine_path = os.getenv("STOCKFISH_PATH", "/usr/local/bin/stockfish")
    engine_workdir = os.getenv("STOCKFISH_WORKDIR", "/opt/stockfish")
    threads = max(1, int(os.getenv("STOCKFISH_THREADS", "6")))
    hash_mb = max(16, int(os.getenv("STOCKFISH_HASH_MB", "512")))

    positions = []
    move_ratings = []
    position_infos = []
    try:
        with chess.engine.SimpleEngine.popen_uci(
            engine_path,
            timeout=120,
            cwd=engine_workdir,
        ) as stockfish:
            stockfish.configure({"Threads": threads, "Hash": hash_mb})

            for board in boards:
                if board.is_game_over() or board.is_repetition(3):
                    if board.is_checkmate():
                        evaluation = {
                            "fen": board.fen(),
                            "evaluation_cp_white": None,
                            "mate_white": -1 if board.turn == chess.WHITE else 1,
                            "best_move_uci": None,
                            "best_move_san": None,
                            "pv_san": None,
                            "depth": None,
                            "nodes": None,
                        }
                    else:
                        evaluation = {
                            "fen": board.fen(),
                            "evaluation_cp_white": 0,
                            "mate_white": None,
                            "best_move_uci": None,
                            "best_move_san": None,
                            "pv_san": None,
                            "depth": None,
                            "nodes": None,
                        }
                    positions.append(evaluation)
                    position_infos.append(None)
                    continue

                cache_key = (
                    board.fen(),
                    request.limit_mode,
                    request.seconds if request.limit_mode == "time" else None,
                    request.depth if request.limit_mode == "depth" else None,
                    request.nodes if request.limit_mode == "nodes" else None,
                    request.multipv,
                )
                with _SEQUENCE_ANALYSIS_CACHE_LOCK:
                    info = _SEQUENCE_ANALYSIS_CACHE.get(cache_key)
                    if info is not None:
                        _SEQUENCE_ANALYSIS_CACHE.move_to_end(cache_key)

                if info is None:
                    info = analyse_primary_line(
                        stockfish,
                        board,
                        search_limit,
                        request.multipv,
                    )
                    with _SEQUENCE_ANALYSIS_CACHE_LOCK:
                        _SEQUENCE_ANALYSIS_CACHE[cache_key] = info
                        _SEQUENCE_ANALYSIS_CACHE.move_to_end(cache_key)
                        while len(_SEQUENCE_ANALYSIS_CACHE) > _SEQUENCE_ANALYSIS_CACHE_MAX:
                            _SEQUENCE_ANALYSIS_CACHE.popitem(last=False)

                score = info.get("score")
                score_white = score.pov(chess.WHITE) if score is not None else None
                pv = info.get("pv") or []
                best_move = pv[0] if pv and pv[0] in board.legal_moves else None
                best_move_san = board.san(best_move) if best_move else None

                pv_board = board.copy(stack=False)
                pv_san = []
                for pv_move in pv[:10]:
                    if pv_move not in pv_board.legal_moves:
                        break
                    pv_san.append(pv_board.san(pv_move))
                    pv_board.push(pv_move)

                positions.append({
                    "fen": board.fen(),
                    "evaluation_cp_white": score_white.score() if score_white else None,
                    "mate_white": score_white.mate() if score_white else None,
                    "best_move_uci": best_move.uci() if best_move else None,
                    "best_move_san": best_move_san,
                    "pv_san": " ".join(pv_san) if pv_san else None,
                    "depth": info.get("depth"),
                    "nodes": info.get("nodes"),
                })
                position_infos.append(info)

            if request.moves_uci is not None:
                for index, uci in enumerate(request.moves_uci):
                    before_board = boards[index]
                    mover = before_board.turn
                    played = chess.Move.from_uci(uci)
                    before_info = position_infos[index]
                    after_info = position_infos[index + 1]

                    if before_info is None or after_info is None:
                        move_ratings.append({
                            "classification": "unclassified",
                            "evaluation_loss_cp": None,
                            "loss_cp": None,
                            "best_move_san": positions[index]["best_move_san"],
                            "opponent_best_move_san": positions[index + 1]["best_move_san"],
                            "evaluation_before_cp": positions[index]["evaluation_cp_white"],
                            "evaluation_after_cp": positions[index + 1]["evaluation_cp_white"],
                            "mate_before_white": positions[index]["mate_white"],
                            "mate_after_white": positions[index + 1]["mate_white"],
                            "explanation": None,
                        })
                        continue

                    before_cp = score_in_white_cp(before_info)
                    after_cp = score_in_white_cp(after_info)
                    before_mate_for_mover = before_info["score"].pov(mover).mate()
                    after_mate_for_mover = after_info["score"].pov(mover).mate()

                    if before_cp is not None and after_cp is not None:
                        loss_cp = max(
                            0,
                            int(
                                before_cp - after_cp
                                if mover == chess.WHITE
                                else after_cp - before_cp
                            ),
                        )
                    else:
                        loss_cp = 0

                    before_pv = before_info.get("pv") or []
                    best_move = before_pv[0] if before_pv else None
                    best_uci = best_move.uci() if best_move else None

                    classification = classify_move(
                        loss_cp,
                        uci,
                        best_uci,
                        before_mate_for_mover,
                        after_mate_for_mover,
                        before_cp=before_cp,
                        after_cp=after_cp,
                        before_fen=before_board.fen(),
                        mover_is_white=(mover == chess.WHITE),
                        before_info=before_info,
                        after_info=after_info,
                        engine=stockfish,
                        special_search_limit=search_limit,
                        special_multipv=request.multipv,
                        previous_capture_context=build_previous_capture_context(before_board),
                    )

                    opponent_pv = after_info.get("pv") or []
                    before_cp_for_mover = (
                        before_cp if mover == chess.WHITE
                        else (-before_cp if before_cp is not None else None)
                    )
                    after_cp_for_mover = (
                        after_cp if mover == chess.WHITE
                        else (-after_cp if after_cp is not None else None)
                    )
                    played_san = before_board.san(played)
                    explanation = build_move_explanation(
                        classification=classification,
                        before_fen=before_board.fen(),
                        after_fen=boards[index + 1].fen(),
                        move_number=before_board.fullmove_number,
                        mover_is_white=(mover == chess.WHITE),
                        played_move_uci=uci,
                        played_move_san=played_san,
                        best_move_san=positions[index]["best_move_san"],
                        opponent_best_move_san=positions[index + 1]["best_move_san"],
                        opponent_pv=opponent_pv,
                        opponent_pv_san=pv_to_san(boards[index + 1], opponent_pv),
                        before_cp_for_mover=before_cp_for_mover,
                        after_cp_for_mover=after_cp_for_mover,
                        before_mate_for_mover=before_mate_for_mover,
                        after_mate_for_mover=after_mate_for_mover,
                        best_pv=before_pv,
                        best_pv_san=pv_to_san(before_board, before_pv),
                    )

                    move_ratings.append({
                        "classification": classification,
                        "evaluation_loss_cp": loss_cp,
                        "loss_cp": loss_cp,
                        "best_move_san": positions[index]["best_move_san"],
                        "opponent_best_move_san": positions[index + 1]["best_move_san"],
                        "evaluation_before_cp": before_cp,
                        "evaluation_after_cp": after_cp,
                        "mate_before_white": positions[index]["mate_white"],
                        "mate_after_white": positions[index + 1]["mate_white"],
                        "explanation": explanation,
                    })

    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            status_code=503,
            detail=f"Stockfish konnte die Zugfolge nicht bewerten: {exc}",
        ) from exc

    result = {"positions": positions}
    if request.moves_uci is not None:
        result["move_ratings"] = move_ratings
    return result


@app.post("/api/games/sandbox")
def save_sandbox_game(
    request: SandboxGameSaveRequest,
    db: Session = Depends(get_db),
):
    try:
        parsed_game = chess.pgn.read_game(io.StringIO(request.pgn_text))
    except Exception as exc:
        raise HTTPException(
            status_code=422,
            detail=f"Die Sandbox-PGN ist ungültig: {exc}",
        ) from exc

    if parsed_game is None or parsed_game.errors:
        raise HTTPException(
            status_code=422,
            detail="Die Sandbox-Partie konnte nicht als gültige PGN gelesen werden.",
        )

    moves = list(parsed_game.mainline_moves())
    if not moves:
        raise HTTPException(
            status_code=422,
            detail="Eine Partie ohne Züge kann nicht gespeichert werden.",
        )

    white = request.white.strip()
    black = request.black.strip()
    if not white or not black:
        raise HTTPException(
            status_code=422,
            detail="Bitte gib beide Spielernamen an.",
        )

    headers = parsed_game.headers
    headers["White"] = white
    headers["Black"] = black
    result = headers.get("Result", "*")
    if result not in ["1-0", "0-1", "1/2-1/2", "*"]:
        result = "*"
        headers["Result"] = result

    normalized_pgn = parsed_game.accept(chess.pgn.StringExporter(
        headers=True,
        variations=True,
        comments=True,
        columns=80,
    ))

    game = Game(
        white=white,
        black=black,
        result=result,
        termination=termination_from_pgn(parsed_game),
        event=headers.get("Event") or "AuditChess Sandbox",
        game_date=headers.get("Date"),
        eco=headers.get("ECO"),
        opening=headers.get("Opening"),
        pgn_text=normalized_pgn,
        status="queued",
        total_plies=len(moves),
        source="sandbox",
    )

    try:
        db.add(game)
        db.commit()
        db.refresh(game)
    except Exception as exc:
        db.rollback()
        raise HTTPException(
            status_code=500,
            detail=f"Die Sandbox-Partie konnte nicht gespeichert werden: {exc}",
        ) from exc

    job_id = None
    try:
        queue = get_queue()
        job = queue.enqueue(
            "app.services.analysis_service.analyze_game",
            game.id,
            job_timeout=3600,
        )
        job_id = job.id
        game.analysis_job_id = job_id
        db.commit()
        db.refresh(game)
    except Exception as exc:
        db.rollback()
        stored_game = db.get(Game, game.id)
        if stored_game is not None:
            stored_game.status = "failed"
            stored_game.analysis_error = (
                f"Partie gespeichert, doch die Analyse konnte nicht gestartet werden: {exc}"
            )
            db.commit()
            db.refresh(stored_game)
            game = stored_game

    return {
        **game_summary(game),
        "job_id": job_id,
        "message": (
            "Die Partie wurde dauerhaft gespeichert und zur Analyse eingereiht."
            if job_id
            else "Die Partie wurde dauerhaft gespeichert; die Analyse konnte nicht gestartet werden."
        ),
    }


@app.post("/api/games/{game_id}/reanalyze")
def reanalyze_game(
    game_id: int,
    request: GameReanalysisRequest,
    db: Session = Depends(get_db),
):
    game = db.get(Game, game_id)

    if game is None:
        raise HTTPException(
            status_code=404,
            detail="Partie nicht gefunden.",
        )

    try:
        queue = get_queue()
    except Exception as exc:
        raise HTTPException(
            status_code=503,
            detail=f"Analysewarteschlange nicht erreichbar: {exc}",
        ) from exc

    # Den bisherigen Auftrag erst unter Zeilensperre lesen, damit ein
    # zweiter Neustart keine zwischenzeitlich erneuerte Job-Kennung übersieht.
    queued_game = (
        db.query(Game)
        .filter(Game.id == game_id)
        .with_for_update()
        .first()
    )
    if queued_game is None:
        raise HTTPException(
            status_code=404,
            detail="Partie nicht gefunden.",
        )

    old_job_id = queued_game.analysis_job_id
    new_job_id = uuid.uuid4().hex

    # Zuerst wird der neue Auftrag als maßgeblich markiert. Der bisherige
    # Worker erkennt diese Kennung und darf danach keine Ergebnisse mehr
    # für diese Partie schreiben.
    queued_game.status = "queued"
    queued_game.progress_plies = 0
    queued_game.analysis_error = None
    queued_game.analysis_job_id = new_job_id
    db.commit()

    # Einen alten wartenden Auftrag aus der Warteschlange nehmen oder einen
    # laufenden RQ-Auftrag ausdrücklich stoppen. Fehlt der alte Auftrag
    # bereits in Redis, wird der neue dennoch eingereiht.
    if old_job_id and old_job_id != new_job_id:
        try:
            old_job = queue.fetch_job(old_job_id)
            if old_job is not None:
                old_status = old_job.get_status(refresh=True)
                old_status = getattr(old_status, "value", old_status)

                if old_status == "queued":
                    old_job.cancel()
                elif old_status == "started":
                    send_stop_job_command(queue.connection, old_job_id)
        except Exception as exc:
            print(
                f"Alter Analyseauftrag {old_job_id} für Partie "
                f"{game_id} konnte nicht ausdrücklich beendet werden: {exc}"
            )

    try:
        job = queue.enqueue(
            "app.services.analysis_service.analyze_game",
            game_id,
            request.limit_mode,
            request.seconds,
            request.depth,
            request.nodes,
            request.multipv,
            job_id=new_job_id,
            job_timeout=3600,
        )
    except Exception as exc:
        failed_game = (
            db.query(Game)
            .filter(Game.id == game_id)
            .with_for_update()
            .first()
        )

        if failed_game is not None and failed_game.analysis_job_id == new_job_id:
            failed_game.status = "failed"
            failed_game.analysis_error = (
                f"Neu-Analyse konnte nicht gestartet werden: {exc}"
            )
            db.commit()

        raise HTTPException(
            status_code=503,
            detail=f"Die vollständige Neu-Analyse konnte nicht eingereiht werden: {exc}",
        ) from exc

    queued_game = (
        db.query(Game)
        .filter(Game.id == game_id)
        .with_for_update()
        .first()
    )
    if queued_game is None:
        raise HTTPException(
            status_code=404,
            detail="Partie wurde während des Einreihens entfernt.",
        )

    # Der Worker darf bereits gestartet sein und den Status auf running
    # gesetzt haben. Deshalb hier nur die Auftragskennung bestätigen.
    if queued_game.analysis_job_id == new_job_id:
        queued_game.analysis_job_id = job.id
        db.commit()

    db.refresh(queued_game)

    return {
        **game_summary(queued_game),
        "job_id": job.id,
        "analysis_settings": {
            "limit_mode": request.limit_mode,
            "seconds": request.seconds,
            "depth": request.depth,
            "nodes": request.nodes,
            "multipv": request.multipv,
        },
        "message": (
            "Die Partieanalyse wurde neu gestartet. Ein zuvor festhängender "
            "Auftrag wird abgelöst; nur der neue Auftrag darf Ergebnisse "
            "speichern. Die eingestellten Stockfish-Werte bleiben erhalten."
        ),
    }


def enqueue_failed_analysis_games(
    db: Session,
    queue: Queue,
    request: GameReanalysisRequest,
) -> dict:
    """Reiht ausschließlich fehlgeschlagene Partien erneut zur Analyse ein."""
    failed_games = (
        db.query(Game)
        .filter(Game.status == "failed")
        .order_by(Game.id.asc())
        .with_for_update(skip_locked=True)
        .all()
    )

    if not failed_games:
        return {
            "queued_count": 0,
            "failed_count": 0,
            "game_ids": [],
            "errors": [],
            "message": "Keine fehlgeschlagenen Analysen gefunden.",
        }

    pending = []
    for game in failed_games:
        old_job_id = game.analysis_job_id
        new_job_id = uuid.uuid4().hex
        game.status = "queued"
        game.progress_plies = 0
        game.analysis_error = None
        game.analysis_job_id = new_job_id
        pending.append((game.id, old_job_id, new_job_id))

    # Alle gefundenen Partien werden vor dem Einreihen als neu beansprucht
    # markiert. Gleichzeitige Aufrufe können dieselben Partien nicht doppelt
    # einreihen; der Worker erkennt ausschließlich die neue Job-Kennung an.
    db.commit()

    queued_ids: list[int] = []
    errors: list[dict[str, str | int]] = []

    for game_id, old_job_id, new_job_id in pending:
        if old_job_id and old_job_id != new_job_id:
            try:
                old_job = queue.fetch_job(old_job_id)
                if old_job is not None:
                    old_status = old_job.get_status(refresh=True)
                    old_status = getattr(old_status, "value", old_status)

                    if old_status == "queued":
                        old_job.cancel()
                    elif old_status == "started":
                        send_stop_job_command(queue.connection, old_job_id)
            except Exception as exc:
                print(
                    f"Alter Analyseauftrag {old_job_id} für Partie "
                    f"{game_id} konnte nicht ausdrücklich beendet werden: {exc}"
                )

        try:
            job = queue.enqueue(
                "app.services.analysis_service.analyze_game",
                game_id,
                request.limit_mode,
                request.seconds,
                request.depth,
                request.nodes,
                request.multipv,
                job_id=new_job_id,
                job_timeout=3600,
            )
            queued_ids.append(game_id)
            if job.id != new_job_id:
                queued_game = (
                    db.query(Game)
                    .filter(Game.id == game_id)
                    .with_for_update()
                    .first()
                )
                if queued_game is not None and queued_game.analysis_job_id == new_job_id:
                    queued_game.analysis_job_id = job.id
                    db.commit()
        except Exception as exc:
            db.rollback()
            failed_game = (
                db.query(Game)
                .filter(Game.id == game_id)
                .with_for_update()
                .first()
            )
            if failed_game is not None and failed_game.analysis_job_id == new_job_id:
                failed_game.status = "failed"
                failed_game.analysis_error = (
                    f"Erneutes Einreihen der Analyse fehlgeschlagen: {exc}"[:2000]
                )
                db.commit()
            errors.append({"game_id": game_id, "error": str(exc)[:500]})

    remaining_failed = (
        db.query(Game)
        .filter(Game.status == "failed")
        .count()
    )
    return {
        "queued_count": len(queued_ids),
        "failed_count": remaining_failed,
        "game_ids": queued_ids,
        "errors": errors,
        "message": (
            f"{len(queued_ids)} fehlgeschlagene Analyse(n) erneut eingereiht."
            if queued_ids
            else "Keine Analyse konnte erneut eingereiht werden."
        ),
    }


@app.post("/api/games/retry-failed")
def retry_failed_analyses(
    request: GameReanalysisRequest,
    db: Session = Depends(get_db),
):
    try:
        queue = get_queue()
    except Exception as exc:
        raise HTTPException(
            status_code=503,
            detail=f"Analysewarteschlange nicht erreichbar: {exc}",
        ) from exc

    return enqueue_failed_analysis_games(db, queue, request)


@app.get("/api/games/{game_id}")
def get_game(
    game_id: int,
    db: Session = Depends(get_db),
):
    game = db.get(Game, game_id)

    if game is None:
        raise HTTPException(
            status_code=404,
            detail="Partie nicht gefunden.",
        )

    accuracy_fields = game_accuracy_fields(
        db,
        [game.id],
    ).get(
        game.id,
        {"white_accuracy": None, "black_accuracy": None},
    )

    moves = (
        db.query(MoveAnalysis)
        .filter(MoveAnalysis.game_id == game_id)
        .order_by(MoveAnalysis.ply)
        .all()
    )

    # Ältere Analysen besitzen für ruhige, gute Züge noch keine Erklärung.
    # Diese wird beim Abruf aus den bereits gespeicherten Stellungen ergänzt,
    # ohne eine neue Stockfish-Suche oder eine Änderung der Datenbank auszulösen.
    from app.services.move_explanations import build_move_explanation

    explanations_by_move = {}
    explainable_classes = {
        "book", "best", "excellent", "good", "great", "brilliant",
        "inaccuracy", "mistake", "blunder", "miss", "missed_mate",
    }
    for move in moves:
        explanation = move.explanation
        if (
            move.classification in explainable_classes
            and move.fen_before
            and move.fen_after
            and move.uci
        ):
            try:
                mover_is_white = (move.color or "").strip().casefold() == "white"
                before_cp = move.evaluation_before_cp
                after_cp = move.evaluation_after_cp
                before_mate = move.mate_before_white
                after_mate = move.mate_after_white
                if not mover_is_white:
                    before_cp = -before_cp if before_cp is not None else None
                    after_cp = -after_cp if after_cp is not None else None
                    before_mate = -before_mate if before_mate is not None else None
                    after_mate = -after_mate if after_mate is not None else None
    
                opponent_pv = []
                if move.opponent_pv_san:
                    try:
                        pv_board = chess.Board(move.fen_after)
                        for token in move.opponent_pv_san.split():
                            try:
                                pv_move = pv_board.parse_san(token)
                            except (ValueError, TypeError):
                                break
                            opponent_pv.append(pv_move)
                            pv_board.push(pv_move)
                    except (ValueError, TypeError):
                        opponent_pv = []
    
                best_pv = []
                if move.pv_san:
                    try:
                        best_board = chess.Board(move.fen_before)
                        for token in move.pv_san.split():
                            try:
                                best_pv_move = best_board.parse_san(token)
                            except (ValueError, TypeError):
                                break
                            best_pv.append(best_pv_move)
                            best_board.push(best_pv_move)
                    except (ValueError, TypeError):
                        best_pv = []
    
                rebuilt_explanation = build_move_explanation(
                    classification=move.classification,
                    before_fen=move.fen_before,
                    after_fen=move.fen_after,
                    move_number=move.move_number,
                    mover_is_white=mover_is_white,
                    played_move_uci=move.uci,
                    played_move_san=move.san,
                    best_move_san=move.best_move_san,
                    opponent_best_move_san=move.opponent_best_move_san,
                    opponent_pv=opponent_pv,
                    opponent_pv_san=move.opponent_pv_san,
                    before_cp_for_mover=before_cp,
                    after_cp_for_mover=after_cp,
                    before_mate_for_mover=before_mate,
                    after_mate_for_mover=after_mate,
                    best_pv=best_pv,
                )
                explanation = rebuilt_explanation
            except Exception as exc:
                # Eine fehlerhafte Zugerklärung darf den Abruf der gesamten
                # Partie nicht verhindern. Die gespeicherte Erklärung bleibt
                # als Rückfallwert erhalten.
                print(
                    f"Zugerklärung für Partie {game_id}, Halbzug {move.ply} "
                    f"konnte nicht neu berechnet werden: {exc}"
                )
        explanations_by_move[move.id] = explanation

    findings_by_move = {}
    clock_snapshots = extract_pgn_clock_snapshots(game.pgn_text)

    if moves:
        findings = (
            db.query(TacticalFinding)
            .filter(
                TacticalFinding.move_analysis_id.in_(
                    [move.id for move in moves]
                )
            )
            .all()
        )

        for finding in findings:
            findings_by_move.setdefault(
                finding.move_analysis_id, []
            ).append({
                "id": finding.id,
                "motif": finding.motif,
                "reply_move_san": finding.reply_move_san,
                "attacker_square": finding.attacker_square,
                "target_squares": (
                    finding.target_squares.split(",")
                    if finding.target_squares else []
                ),
                "confidence": finding.confidence,
                "description": finding.description,
            })

    return {
        **game_summary(game),
        **accuracy_fields,
        "move_count": len(moves),
        "moves": [
            {
                "id": move.id,
                "ply": move.ply,
                "move_number": move.move_number,
                "color": move.color,
                "san": move.san,
                "uci": move.uci,
                "fen_before": move.fen_before,
                "fen_after": move.fen_after,
                "clock_white_seconds": clock_snapshots.get(move.ply, {}).get("clock_white_seconds"),
                "clock_black_seconds": clock_snapshots.get(move.ply, {}).get("clock_black_seconds"),
                "best_move_san": move.best_move_san,
                "best_move_uci": move.best_move_uci,
                "evaluation_before_cp": move.evaluation_before_cp,
                "evaluation_after_cp": move.evaluation_after_cp,
                "mate_before_white": move.mate_before_white,
                "mate_after_white": move.mate_after_white,
                "evaluation_loss_cp": move.evaluation_loss_cp,
		"classification": move.classification,
                "explanation": explanations_by_move.get(move.id),
                "depth": move.depth,
                "nodes": move.nodes,
                "pv_san": move.pv_san,
                "opponent_best_move_san": move.opponent_best_move_san,
                "opponent_best_move_uci": move.opponent_best_move_uci,
                "opponent_pv_san": move.opponent_pv_san,
                "tactical_findings": findings_by_move.get(move.id, []),
            }
            for move in moves
        ],
    }





@app.get("/api/players")
def get_player_suggestions(
    query: str | None = None,
    limit: int = 8,
    db: Session = Depends(get_db),
):
    """
    Liefert Spielernamen aus importierten Partien,
    zusammen mit der Anzahl ihrer Partien.
    """

    limit = max(1, min(limit, 50))
    search = (query or "").strip().casefold()

    games = (
        db.query(Game)
        .order_by(Game.created_at.desc())
        .all()
    )

    grouped = {}

    for game in games:
        # Eine Partie darf einen Spieler nicht doppelt zählen.
        names = {
            (game.white or "").strip(),
            (game.black or "").strip(),
        }

        for name in names:
            if not name or name.casefold() == "unknown":
                continue

            key = name.casefold()

            if key not in grouped:
                grouped[key] = {
                    "name": name,
                    "games_count": 0,
                    "completed_games": 0,
                    "last_imported": None,
                }

            entry = grouped[key]
            entry["games_count"] += 1

            if game.status == "completed":
                entry["completed_games"] += 1

            if game.created_at:
                timestamp = game.created_at.isoformat()
                current = entry["last_imported"]

                if current is None or timestamp > current:
                    entry["last_imported"] = timestamp

    players = list(grouped.values())

    if search:
        players = [
            player for player in players
            if search in player["name"].casefold()
        ]

    players.sort(
        key=lambda player: (
            -player["games_count"],
            player["name"].casefold(),
        )
    )

    total_matches = len(players)

    return {
        "players": players[:limit],
        "total_matches": total_matches,
        "query": query or "",
    }



@app.get("/api/players/intelligence")
def get_player_intelligence(
    name: str,
    db: Session = Depends(get_db),
):
    from app.services.player_analysis_service import (
        build_player_intelligence,
    )

    if not name.strip():
        raise HTTPException(
            status_code=400,
            detail="Bitte einen Spielernamen angeben.",
        )

    result = build_player_intelligence(db, name)

    if result is None:
        raise HTTPException(
            status_code=404,
            detail=f"Spieler '{name}' wurde in keiner Partie gefunden.",
        )

    return result



@app.get("/api/players/puzzles")
def get_player_puzzles(
    name: str,
    limit: int = 30,
    phase: str | None = None,
    db: Session = Depends(get_db),
):
    """
    Liefert aus eigenen analysierten Partien geeignete Fehlerstellungen.
    Der Lösungszug wird nicht mitgeliefert; geprüft wird serverseitig.
    """
    player_name = (name or "").strip()
    if not player_name:
        raise HTTPException(
            status_code=400,
            detail="Bitte einen Spielernamen angeben.",
        )

    player_key = player_name.casefold()
    limit = max(1, min(limit, 100))
    phase_filter = (phase or "").strip().lower() or None
    if phase_filter not in {None, "opening", "middlegame", "endgame"}:
        raise HTTPException(
            status_code=400,
            detail="Die Spielphase muß opening, middlegame oder endgame sein.",
        )
    from app.services.player_analysis_service import (
        classify_game_phase,
        puzzle_review_interval_days,
        puzzle_review_is_due,
    )

    error_types = ("blunder", "missed_mate", "miss", "mistake", "inaccuracy")
    candidates = (
        db.query(MoveAnalysis, Game)
        .join(Game, Game.id == MoveAnalysis.game_id)
        .filter(
            Game.status == "completed",
            MoveAnalysis.classification.in_(error_types),
            MoveAnalysis.best_move_uci.isnot(None),
        )
        .order_by(Game.created_at.desc(), MoveAnalysis.ply.desc())
        .all()
    )

    player_candidates = []
    move_ids = []
    priority = {
        "blunder": 0,
        "missed_mate": 1,
        "miss": 2,
        "mistake": 3,
        "inaccuracy": 4,
    }

    for move, game in candidates:
        white_matches = (game.white or "").strip().casefold() == player_key
        black_matches = (game.black or "").strip().casefold() == player_key
        if not white_matches and not black_matches:
            continue
        if move.color != ("white" if white_matches else "black"):
            continue

        try:
            board = chess.Board(move.fen_before)
            expected = chess.Move.from_uci(move.best_move_uci)
            played = chess.Move.from_uci(move.uci)
        except (ValueError, TypeError):
            continue

        if (
            not board.is_valid()
            or board.turn != (chess.WHITE if move.color == "white" else chess.BLACK)
            or expected not in board.legal_moves
            or played not in board.legal_moves
            or expected == played
            or expected.promotion not in (None, chess.QUEEN)
            or board.is_game_over()
        ):
            continue

        move_phase = classify_game_phase(move.fen_before)
        if phase_filter and move_phase != phase_filter:
            continue

        player_candidates.append((move, game, board, priority[move.classification], move_phase))
        move_ids.append(move.id)

    progress_rows = []
    if move_ids:
        progress_rows = (
            db.query(PuzzleProgress)
            .filter(
                PuzzleProgress.player_key == player_key,
                PuzzleProgress.move_analysis_id.in_(move_ids),
            )
            .all()
        )
    progress_by_move = {
        item.move_analysis_id: item for item in progress_rows
    }

    now = datetime.now(timezone.utc)
    review_candidates = []
    for move, game, board, move_priority, move_phase in player_candidates:
        progress = progress_by_move.get(move.id)
        is_solved = bool(progress and progress.solved)
        review_due = (
            not is_solved
            or puzzle_review_is_due(
                progress.solved_at if progress else None,
                progress.attempts if progress else 0,
                progress.failed_attempts if progress else 0,
                now=now,
            )
        )
        if review_due:
            review_candidates.append((
                move,
                game,
                board,
                move_priority,
                move_phase,
                progress,
                is_solved,
            ))

    # Erst ungelöste Aufgaben, danach fällige Wiederholungen.
    # Innerhalb derselben Gruppe haben schwerere Fehler Vorrang.
    review_candidates.sort(
        key=lambda item: (
            item[6],
            item[3],
            -(item[0].evaluation_loss_cp or 0),
            -(item[1].created_at.timestamp() if item[1].created_at else 0),
        )
    )

    solved_count = sum(1 for item in progress_rows if item.solved)
    total_count = len(player_candidates)
    puzzles = []

    for (
        move,
        game,
        board,
        _priority,
        move_phase,
        progress,
        is_solved,
    ) in review_candidates[:limit]:
        opponent = game.black if move.color == "white" else game.white
        attempts = progress.attempts if progress else 0
        failed_attempts = progress.failed_attempts if progress else 0
        puzzles.append({
            "id": move.id,
            "game_id": game.id,
            "ply": move.ply,
            "move_number": move.move_number,
            "fen": move.fen_before,
            "color": move.color,
            "played_move_san": move.san,
            "classification": move.classification,
            "phase": move_phase,
            "date": game.game_date,
            "opponent": opponent,
            "attempts": attempts,
            "failed_attempts": failed_attempts,
            "solved": is_solved,
            "review_due": True,
            "review_interval_days": (
                puzzle_review_interval_days(attempts, failed_attempts)
                if is_solved else 1
            ),
        })

    return {
        "player": player_name,
        "total": total_count,
        "solved": solved_count,
        "remaining": len(review_candidates),
        "puzzles": puzzles,
    }


@app.post("/api/players/puzzles/{move_analysis_id}/attempt")
def attempt_player_puzzle(
    move_analysis_id: int,
    request: PuzzleAttemptRequest,
    db: Session = Depends(get_db),
):
    """Prüft einen Rätselzug mit Stockfish und speichert den Lernfortschritt."""
    from app.services.player_analysis_service import puzzle_review_interval_days

    player_name = request.player_name.strip()
    if not player_name:
        raise HTTPException(
            status_code=400,
            detail="Bitte einen Spielernamen angeben.",
        )

    player_key = player_name.casefold()
    row = (
        db.query(MoveAnalysis, Game)
        .join(Game, Game.id == MoveAnalysis.game_id)
        .filter(MoveAnalysis.id == move_analysis_id)
        .first()
    )
    if row is None:
        raise HTTPException(status_code=404, detail="Rätsel nicht gefunden.")

    move, game = row
    if (
        player_key not in {
            (game.white or "").strip().casefold(),
            (game.black or "").strip().casefold(),
        }
        or move.color != (
            "white"
            if (game.white or "").strip().casefold() == player_key
            else "black"
        )
        or game.status != "completed"
    ):
        raise HTTPException(
            status_code=403,
            detail="Dieses Rätsel gehört nicht zu diesem Spieler.",
        )

    try:
        board = chess.Board(move.fen_before)
        expected_move = chess.Move.from_uci(move.best_move_uci or "")
    except (ValueError, TypeError):
        raise HTTPException(
            status_code=409,
            detail="Für diese Stellung liegt keine gültige Lösungsvariante vor.",
        )

    if (
        not board.is_valid()
        or expected_move not in board.legal_moves
        or board.turn != (chess.WHITE if move.color == "white" else chess.BLACK)
    ):
        raise HTTPException(
            status_code=409,
            detail="Die gespeicherte Rätselstellung ist nicht mehr gültig.",
        )

    expected_san = board.san(expected_move)
    player_key_for_query = player_name.casefold()
    progress = (
        db.query(PuzzleProgress)
        .filter(
            PuzzleProgress.player_key == player_key_for_query,
            PuzzleProgress.move_analysis_id == move_analysis_id,
        )
        .first()
    )

    if request.reveal:
        return {
            "correct": False,
            "revealed": True,
            "best_move_san": expected_san,
            "best_line_san": move.pv_san,
            "explanation": move.explanation,
            "attempts": progress.attempts if progress else 0,
            "failed_attempts": progress.failed_attempts if progress else 0,
            "solved": bool(progress and progress.solved),
        }

    if not request.move_uci:
        raise HTTPException(
            status_code=422,
            detail="Bitte einen Zug übermitteln.",
        )

    try:
        submitted_move = chess.Move.from_uci(request.move_uci)
    except ValueError:
        raise HTTPException(
            status_code=422,
            detail="Der übermittelte Zug ist keine gültige UCI-Notation.",
        )

    if submitted_move not in board.legal_moves:
        return {
            "correct": False,
            "message": "Dieser Zug ist in der Stellung nicht legal.",
            "attempts": progress.attempts if progress else 0,
            "failed_attempts": progress.failed_attempts if progress else 0,
            "solved": bool(progress and progress.solved),
        }

    correct = submitted_move == expected_move
    wrong_move_explanation = None
    opponent_reply_line_san = None
    evaluation_gap_pawns = None
    if not correct:
        engine_path = os.getenv("STOCKFISH_PATH", "/usr/local/bin/stockfish")
        engine_workdir = os.getenv("STOCKFISH_WORKDIR", "/opt/stockfish")
        threads = max(1, int(os.getenv("STOCKFISH_THREADS", "6")))
        hash_mb = max(16, int(os.getenv("STOCKFISH_HASH_MB", "256")))
        puzzle_seconds = float(os.getenv("STOCKFISH_PUZZLE_SECONDS", "0.35"))
        puzzle_seconds = max(0.1, min(1.5, puzzle_seconds))
        tolerance_cp = max(0, min(100, int(os.getenv("STOCKFISH_PUZZLE_TOLERANCE_CP", "35"))))

        try:
            with chess.engine.SimpleEngine.popen_uci(
                engine_path,
                timeout=15,
                cwd=engine_workdir,
            ) as puzzle_engine:
                configuration = {}
                if "Threads" in puzzle_engine.options:
                    configuration["Threads"] = threads
                if "Hash" in puzzle_engine.options:
                    configuration["Hash"] = hash_mb
                if configuration:
                    puzzle_engine.configure(configuration)

                limit = chess.engine.Limit(time=puzzle_seconds)
                best_info = puzzle_engine.analyse(board, limit)
                candidate_info = puzzle_engine.analyse(
                    board,
                    limit,
                    root_moves=[submitted_move],
                )
                best_score_object = best_info["score"].pov(board.turn)
                candidate_score_object = candidate_info["score"].pov(board.turn)
                best_score = best_score_object.score(mate_score=100000)
                candidate_score = candidate_score_object.score(mate_score=100000)
                correct = (
                    best_score is not None
                    and candidate_score is not None
                    and candidate_score >= best_score - tolerance_cp
                )

                # Die Antwortvariante zeigt, welche konkrete Gegenfortsetzung
                # den eingereichten Zug widerlegt, ohne den Lösungszug offenzulegen.
                candidate_pv = list(candidate_info.get("pv") or [])
                if candidate_pv and candidate_pv[0] == submitted_move:
                    candidate_pv = candidate_pv[1:]

                reply_board = board.copy()
                reply_board.push(submitted_move)
                reply_san_moves = []
                for reply_move in candidate_pv[:6]:
                    if reply_move not in reply_board.legal_moves:
                        break
                    reply_san_moves.append(reply_board.san(reply_move))
                    reply_board.push(reply_move)
                opponent_reply_line_san = " ".join(reply_san_moves) or None

                if opponent_reply_line_san:
                    first_reply = reply_san_moves[0]
                    wrong_move_explanation = (
                        f"Nach deinem Zug {board.san(submitted_move)} findet Stockfish "
                        f"die Gegenfortsetzung {first_reply}. "
                        "Die angezeigte Variante zeigt, wie der Gegner darauf weiterspielen kann."
                    )
                else:
                    wrong_move_explanation = (
                        "Stockfish bewertet deinen Zug deutlich schwächer als die beste "
                        "Fortsetzung. Suche nach einer Möglichkeit, die gegnerische Antwort "
                        "zu verhindern oder eine eigene Drohung aufzubauen."
                    )

                best_score_cp = best_score_object.score()
                candidate_score_cp = candidate_score_object.score()
                if best_score_cp is not None and candidate_score_cp is not None:
                    evaluation_gap_pawns = round(
                        max(0, best_score_cp - candidate_score_cp) / 100,
                        1,
                    )
                    if evaluation_gap_pawns >= 0.1:
                        wrong_move_explanation += (
                            f" Die Stellung ist laut Engine ungefähr "
                            f"{evaluation_gap_pawns:.1f} Bauern schlechter als nach "
                            "der stärksten Fortsetzung."
                        )
        except Exception as exc:
            print(f"Rätselprüfung für Halbzug {move.ply} fehlgeschlagen: {exc}")
            raise HTTPException(
                status_code=503,
                detail="Die Engine konnte den Zug gerade nicht prüfen. Bitte nochmals versuchen.",
            ) from exc

    now = datetime.now(timezone.utc)
    if progress is None:
        progress = PuzzleProgress(
            player_key=player_key_for_query,
            move_analysis_id=move_analysis_id,
            attempts=0,
            failed_attempts=0,
            solved=False,
        )
        db.add(progress)

    progress.attempts += 1
    progress.last_attempt_at = now
    if correct:
        progress.solved = True
        # Jeder richtige Wiederholungsversuch setzt den nächsten Termin neu.
        progress.solved_at = now
    else:
        # Eine verfehlte Wiederholung setzt die Aufgabe zurück auf ungelöst.
        progress.solved = False
        progress.solved_at = None
        progress.failed_attempts += 1

    db.commit()

    response = {
        "correct": correct,
        "message": (
            (
                "Richtig. Stockfish bestätigt den stärksten Zug."
                if submitted_move == expected_move
                else "Richtig. Deine Alternative liegt innerhalb der Toleranz zur stärksten Engine-Fortsetzung und wird als gleichwertig akzeptiert."
            )
            if correct
            else "Noch nicht. Suche nach einer stärkeren Fortsetzung und versuche es erneut."
        ),
        "attempts": progress.attempts,
        "failed_attempts": progress.failed_attempts,
        "solved": progress.solved,
        "review_interval_days": (
            puzzle_review_interval_days(progress.attempts, progress.failed_attempts)
            if correct else 1
        ),
    }
    if correct:
        response.update({
            "accepted_move_san": board.san(submitted_move),
            "best_move_san": expected_san,
            "best_line_san": move.pv_san,
            "explanation": (
                move.explanation
                if submitted_move == expected_move
                else None
            ),
        })
    else:
        response.update({
            "explanation": wrong_move_explanation,
            "opponent_reply_line_san": opponent_reply_line_san,
            "evaluation_gap_pawns": evaluation_gap_pawns,
        })
    return response



@app.post("/api/players/puzzles/{move_analysis_id}/best-reply")
def get_player_puzzle_best_reply(
    move_analysis_id: int,
    request: PuzzleReplyRequest,
    db: Session = Depends(get_db),
):
    """Ermittelt den besten gegnerischen Antwortzug für eine Fortsetzungsstellung."""
    player_name = request.player_name.strip()
    if not player_name:
        raise HTTPException(
            status_code=400,
            detail="Bitte einen Spielernamen angeben.",
        )

    player_key = player_name.casefold()
    row = (
        db.query(MoveAnalysis, Game)
        .join(Game, Game.id == MoveAnalysis.game_id)
        .filter(MoveAnalysis.id == move_analysis_id)
        .first()
    )
    if row is None:
        raise HTTPException(status_code=404, detail="Rätsel nicht gefunden.")

    move, game = row
    white_matches = (game.white or "").strip().casefold() == player_key
    black_matches = (game.black or "").strip().casefold() == player_key
    if (
        not (white_matches or black_matches)
        or move.color != ("white" if white_matches else "black")
        or game.status != "completed"
    ):
        raise HTTPException(
            status_code=403,
            detail="Dieses Rätsel gehört nicht zu diesem Spieler.",
        )

    try:
        board = chess.Board(request.fen)
    except ValueError as exc:
        raise HTTPException(
            status_code=422,
            detail="Die übermittelte Stellung ist keine gültige FEN.",
        ) from exc

    opponent_color = chess.BLACK if move.color == "white" else chess.WHITE
    if not board.is_valid() or board.turn != opponent_color:
        raise HTTPException(
            status_code=409,
            detail="Die Stellung ist ungültig oder der Gegner ist nicht am Zug.",
        )

    if board.is_game_over():
        return {
            "done": True,
            "message": "Die Partie ist beendet.",
            "fen": board.fen(),
            "move_uci": None,
            "move_san": None,
        }

    engine_path = os.getenv("STOCKFISH_PATH", "/usr/local/bin/stockfish")
    engine_workdir = os.getenv("STOCKFISH_WORKDIR", "/opt/stockfish")
    threads = max(1, int(os.getenv("STOCKFISH_THREADS", "6")))
    hash_mb = max(16, int(os.getenv("STOCKFISH_HASH_MB", "256")))
    puzzle_seconds = float(os.getenv("STOCKFISH_PUZZLE_SECONDS", "0.35"))
    puzzle_seconds = max(0.1, min(1.5, puzzle_seconds))

    try:
        with chess.engine.SimpleEngine.popen_uci(
            engine_path,
            timeout=15,
            cwd=engine_workdir,
        ) as puzzle_engine:
            configuration = {}
            if "Threads" in puzzle_engine.options:
                configuration["Threads"] = threads
            if "Hash" in puzzle_engine.options:
                configuration["Hash"] = hash_mb
            if configuration:
                puzzle_engine.configure(configuration)

            info = puzzle_engine.analyse(
                board,
                chess.engine.Limit(time=puzzle_seconds),
            )
            principal_variation = info.get("pv") or []
            if not principal_variation:
                raise RuntimeError("Stockfish lieferte keinen Antwortzug.")

            reply = principal_variation[0]
            if reply not in board.legal_moves:
                raise RuntimeError("Stockfish lieferte einen ungültigen Antwortzug.")

            san = board.san(reply)
            board.push(reply)
    except Exception as exc:
        print(f"Engine-Antwort für Rätsel {move_analysis_id} fehlgeschlagen: {exc}")
        raise HTTPException(
            status_code=503,
            detail="Stockfish konnte den gegnerischen Zug gerade nicht ermitteln. Bitte nochmals versuchen.",
        ) from exc

    return {
        "done": board.is_game_over(),
        "message": "Der Gegner hat seinen besten Engine-Zug gespielt.",
        "move_uci": reply.uci(),
        "move_san": san,
        "fen": board.fen(),
    }
