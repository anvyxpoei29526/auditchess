from datetime import datetime, timezone

from sqlalchemy import (
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


class Game(Base):
    __tablename__ = "games"

    id: Mapped[int] = mapped_column(
        Integer,
        primary_key=True,
        index=True,
    )

    white: Mapped[str] = mapped_column(String(120), default="Unknown")
    black: Mapped[str] = mapped_column(String(120), default="Unknown")
    result: Mapped[str] = mapped_column(String(20), default="*")
    termination: Mapped[str | None] = mapped_column(String(80), nullable=True)

    event: Mapped[str | None] = mapped_column(String(255), nullable=True)
    game_date: Mapped[str | None] = mapped_column(String(30), nullable=True)

    eco: Mapped[str | None] = mapped_column(String(10), nullable=True)
    opening: Mapped[str | None] = mapped_column(String(255), nullable=True)

    pgn_text: Mapped[str] = mapped_column(Text)

    # Herkunft und eindeutige Kennung importierter Chess.com-Partien.
    source: Mapped[str | None] = mapped_column(String(30), nullable=True)
    source_username: Mapped[str | None] = mapped_column(
        String(80), nullable=True, index=True
    )
    external_id: Mapped[str | None] = mapped_column(
        String(120), nullable=True
    )
    external_end_time: Mapped[int | None] = mapped_column(
        Integer, nullable=True, index=True
    )

    status: Mapped[str] = mapped_column(
        String(30),
        default="queued",
        index=True,
    )

    progress_plies: Mapped[int] = mapped_column(Integer, default=0)
    total_plies: Mapped[int] = mapped_column(Integer, default=0)

    analysis_job_id: Mapped[str | None] = mapped_column(
        String(100),
        nullable=True,
    )

    analysis_error: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
    )

    analyzed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    moves: Mapped[list["MoveAnalysis"]] = relationship(
        back_populates="game",
        cascade="all, delete-orphan",
        order_by="MoveAnalysis.ply",
    )


class MoveAnalysis(Base):
    __tablename__ = "move_analyses"

    __table_args__ = (
        UniqueConstraint(
            "game_id",
            "ply",
            name="uq_game_move_ply",
        ),
    )

    id: Mapped[int] = mapped_column(
        Integer,
        primary_key=True,
    )

    game_id: Mapped[int] = mapped_column(
        ForeignKey("games.id", ondelete="CASCADE"),
        index=True,
    )

    ply: Mapped[int] = mapped_column(Integer)
    move_number: Mapped[int] = mapped_column(Integer)

    color: Mapped[str] = mapped_column(String(10))

    san: Mapped[str] = mapped_column(String(20))
    uci: Mapped[str] = mapped_column(String(20))

    fen_before: Mapped[str] = mapped_column(Text)
    fen_after: Mapped[str] = mapped_column(Text)

    best_move_san: Mapped[str | None] = mapped_column(
        String(20),
        nullable=True,
    )

    best_move_uci: Mapped[str | None] = mapped_column(
        String(20),
        nullable=True,
    )

    evaluation_before_cp: Mapped[int | None] = mapped_column(
        Integer, nullable=True
    )
    evaluation_after_cp: Mapped[int | None] = mapped_column(
        Integer, nullable=True
    )

    evaluation_loss_cp: Mapped[int] = mapped_column(Integer)

    mate_before_white: Mapped[int | None] = mapped_column(
        Integer, nullable=True
    )
    mate_after_white: Mapped[int | None] = mapped_column(
        Integer, nullable=True
    )
    classification: Mapped[str] = mapped_column(
        String(20), default="unclassified"
    )

    explanation: Mapped[str | None] = mapped_column(
        Text, nullable=True
    )

    depth: Mapped[int | None] = mapped_column(Integer, nullable=True)
    nodes: Mapped[int | None] = mapped_column(Integer, nullable=True)

    pv_san: Mapped[str | None] = mapped_column(Text, nullable=True)

    opponent_best_move_san: Mapped[str | None] = mapped_column(
        String(20), nullable=True
    )

    opponent_best_move_uci: Mapped[str | None] = mapped_column(
        String(20), nullable=True
    )

    opponent_pv_san: Mapped[str | None] = mapped_column(
        Text, nullable=True
    )

    game: Mapped["Game"] = relationship(
        back_populates="moves",
    )


class TacticalFinding(Base):
    __tablename__ = "tactical_findings"

    id: Mapped[int] = mapped_column(
        Integer,
        primary_key=True,
    )

    move_analysis_id: Mapped[int] = mapped_column(
        ForeignKey("move_analyses.id", ondelete="CASCADE"),
        index=True,
    )

    motif: Mapped[str] = mapped_column(String(50))

    reply_move_san: Mapped[str] = mapped_column(String(20))

    attacker_square: Mapped[str | None] = mapped_column(
        String(2), nullable=True
    )

    target_squares: Mapped[str] = mapped_column(Text)

    confidence: Mapped[str] = mapped_column(String(20))

    description: Mapped[str] = mapped_column(Text)


class PuzzleProgress(Base):
    __tablename__ = "puzzle_progress"

    __table_args__ = (
        UniqueConstraint(
            "player_key",
            "move_analysis_id",
            name="uq_player_puzzle_progress",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    player_key: Mapped[str] = mapped_column(String(120), index=True)
    move_analysis_id: Mapped[int] = mapped_column(
        ForeignKey("move_analyses.id", ondelete="CASCADE"),
        index=True,
    )
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    failed_attempts: Mapped[int] = mapped_column(Integer, default=0)
    solved: Mapped[bool] = mapped_column(default=False)
    last_attempt_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    solved_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
