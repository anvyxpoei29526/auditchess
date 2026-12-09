import io
import os
from contextlib import asynccontextmanager

import chess.pgn
import psycopg

from fastapi import (
    FastAPI,
    UploadFile,
    File,
    HTTPException,
    Depends,
)

from fastapi.middleware.cors import CORSMiddleware

from redis import Redis
from rq import Queue

from sqlalchemy.orm import Session

from app.database import Base, engine, SessionLocal
from app.models import Game, MoveAnalysis


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Tabellen beim Start anlegen, sofern sie noch nicht existieren.
    Base.metadata.create_all(bind=engine)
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
    return {
        "id": game.id,
        "white": game.white,
        "black": game.black,
        "result": game.result,
        "event": game.event,
        "game_date": game.game_date,
        "eco": game.eco,
        "opening": game.opening,
        "status": game.status,
        "progress_plies": game.progress_plies,
        "total_plies": game.total_plies,
        "analysis_error": game.analysis_error,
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
    """
    Importiert genau eine PGN-Partie
    und legt einen Hintergrundjob an.
    """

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

    pgn_stream = io.StringIO(pgn_text)

    parsed_game = chess.pgn.read_game(pgn_stream)

    if parsed_game is None:
        raise HTTPException(
            status_code=400,
            detail="Keine gültige Schachpartie gefunden.",
        )

    if parsed_game.errors:
        raise HTTPException(
            status_code=400,
            detail=f"Fehler in der PGN-Datei: {parsed_game.errors}",
        )

    second_game = chess.pgn.read_game(pgn_stream)

    if second_game is not None:
        raise HTTPException(
            status_code=400,
            detail="Vorerst kann nur eine Partie pro Datei importiert werden.",
        )

    moves = list(parsed_game.mainline_moves())

    if not moves:
        raise HTTPException(
            status_code=400,
            detail="Die Partie enthält keine Züge.",
        )

    headers = parsed_game.headers

    result = headers.get("Result", "*")

    if result not in ["1-0", "0-1", "1/2-1/2", "*"]:
        result = "*"

    game = Game(
        white=headers.get("White", "Unknown"),
        black=headers.get("Black", "Unknown"),
        result=result,
        event=headers.get("Event"),
        game_date=headers.get("Date"),
        eco=headers.get("ECO"),
        opening=headers.get("Opening"),
        pgn_text=pgn_text,
        status="queued",
        total_plies=len(moves),
    )

    db.add(game)
    db.commit()
    db.refresh(game)

    try:
        job = get_queue().enqueue(
            "app.services.analysis_service.analyze_game",
            game.id,
            job_timeout=3600,
        )

        game.analysis_job_id = job.id
        db.commit()

    except Exception as exc:
        game.status = "failed"
        game.analysis_error = (
            f"Analysejob konnte nicht gestartet werden: {exc}"
        )
        db.commit()

        raise HTTPException(
            status_code=503,
            detail="Analysewarteschlange nicht erreichbar.",
        )

    return {
        **game_summary(game),
        "job_id": job.id,
        "message": "Partie importiert und Analyse gestartet.",
    }


@app.get("/api/games")
def get_games(
    db: Session = Depends(get_db),
):
    games = (
        db.query(Game)
        .order_by(Game.created_at.desc())
        .limit(100)
        .all()
    )

    return [
        game_summary(game)
        for game in games
    ]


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

    moves = (
        db.query(MoveAnalysis)
        .filter(MoveAnalysis.game_id == game_id)
        .order_by(MoveAnalysis.ply)
        .all()
    )

    return {
        **game_summary(game),
        "move_count": len(moves),
        "moves": [
            {
                "id": move.id,
                "ply": move.ply,
                "move_number": move.move_number,
                "color": move.color,
                "san": move.san,
                "uci": move.uci,
                "best_move_san": move.best_move_san,
                "best_move_uci": move.best_move_uci,
                "evaluation_before_cp": move.evaluation_before_cp,
                "evaluation_after_cp": move.evaluation_after_cp,
                "evaluation_loss_cp": move.evaluation_loss_cp,
                "depth": move.depth,
                "nodes": move.nodes,
                "pv_san": move.pv_san,
            }
            for move in moves
        ],
    }
