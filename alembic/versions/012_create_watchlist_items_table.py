"""create watchlist_items table

Revision ID: 012_create_watchlist_items_table
Revises: 011_add_follow_cooldown_index
Create Date: 2026-12-20 00:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "012_create_watchlist_items_table"
down_revision: str | Sequence[str] | None = "011_add_follow_cooldown_index"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create watchlist entries with active state and retained watched history."""

    op.create_table(
        "watchlist_items",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "movie_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("movies.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("removed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("removal_reason", sa.Text(), nullable=True),
        sa.Column(
            "log_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("logs.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.CheckConstraint("removal_reason IN ('watched')", name="ck_watchlist_items_removal_reason"),
        sa.CheckConstraint(
            "(removed_at IS NULL AND removal_reason IS NULL AND log_id IS NULL)"
            " OR (removed_at IS NOT NULL AND removal_reason IS NOT NULL)",
            name="ck_watchlist_items_removal_state",
        ),
    )
    op.create_index(
        "uq_watchlist_items_user_movie_active",
        "watchlist_items",
        ["user_id", "movie_id"],
        unique=True,
        postgresql_where=sa.text("removed_at IS NULL"),
    )
    op.create_index(
        "ix_watchlist_items_user_active_chronology",
        "watchlist_items",
        ["user_id", sa.text("created_at DESC"), sa.text("id DESC")],
        postgresql_where=sa.text("removed_at IS NULL"),
    )


def downgrade() -> None:
    """Drop watchlist entries and their history."""

    op.drop_index("ix_watchlist_items_user_active_chronology", table_name="watchlist_items")
    op.drop_index("uq_watchlist_items_user_movie_active", table_name="watchlist_items")
    op.drop_table("watchlist_items")
