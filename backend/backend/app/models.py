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

    event: Mapped[str | None] = mapped_column(String(255), nullable=True)
    game_date: Mapped[str | None] = mapped_column(String(30), nullable=True)

    eco: Mapped[str | None] = mapped_column(String(10), nullable=True)
    opening: Mapped[str | None] = mapped_column(String(255), nullable=True)

    pgn_text: Mapped[str] = mapped_column(Text)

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

    # Bewertungen werden immer aus Sicht von Weiß gespeichert.
    evaluation_before_cp: Mapped[int] = mapped_column(Integer)
    evaluation_after_cp: Mapped[int] = mapped_column(Integer)

    # Bewertungsverlust aus Sicht des Spielers, der gezogen hat.
    evaluation_loss_cp: Mapped[int] = mapped_column(Integer)

    depth: Mapped[int | None] = mapped_column(Integer, nullable=True)
    nodes: Mapped[int | None] = mapped_column(Integer, nullable=True)

    pv_san: Mapped[str | None] = mapped_column(Text, nullable=True)

    game: Mapped["Game"] = relationship(
        back_populates="moves",
    )
