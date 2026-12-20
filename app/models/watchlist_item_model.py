"""PostgreSQL watchlist entry ORM model."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Text, text
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base_model import Base
from app.types import WatchlistRemovalReason


class WatchlistItem(Base):
    """One add of a movie to a user's watchlist.

    An active entry has no removal fields. Manual removal hard-deletes the row; watching the
    movie keeps it as history with ``removed_at``, ``removal_reason`` and the resolving ``log_id``.
    It deliberately does not inherit ``BaseEntity``: its lifecycle is removal state plus hard delete.
    """

    __tablename__ = "watchlist_items"

    id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        primary_key=True,
        server_default=text("gen_random_uuid()"),
    )
    user_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    movie_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("movies.id", ondelete="CASCADE"),
        nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=text("now()"),
    )
    removed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    removal_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    log_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("logs.id", ondelete="SET NULL"),
        nullable=True,
    )

    _removal_reason_sql = ", ".join(f"'{reason.value}'" for reason in WatchlistRemovalReason)

    __table_args__ = (
        CheckConstraint(
            f"removal_reason IN ({_removal_reason_sql})",
            name="ck_watchlist_items_removal_reason",
        ),
        CheckConstraint(
            "(removed_at IS NULL AND removal_reason IS NULL AND log_id IS NULL)"
            " OR (removed_at IS NOT NULL AND removal_reason IS NOT NULL)",
            name="ck_watchlist_items_removal_state",
        ),
        Index(
            "uq_watchlist_items_user_movie_active",
            "user_id",
            "movie_id",
            unique=True,
            postgresql_where=text("removed_at IS NULL"),
        ),
        Index(
            "ix_watchlist_items_user_active_chronology",
            "user_id",
            text("created_at DESC"),
            text("id DESC"),
            postgresql_where=text("removed_at IS NULL"),
        ),
    )
