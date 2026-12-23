"""PostgreSQL watchlist repository implementation."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import and_, delete, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.movie_model import Movie
from app.models.user_model import User
from app.models.watchlist_item_model import WatchlistItem
from app.repository.repository_base import RepositoryBase
from app.repository.watchlist_repository_protocol import WatchlistPage, WatchlistUserUnavailableError
from app.types import TimestampUUIDCursor, WatchlistRemovalReason


async def execute_watchlist_mark_watched(
    session: AsyncSession,
    *,
    user_id: UUID,
    movie_id: UUID,
    log_id: UUID,
) -> bool:
    """Retain the active entry as watched history in an existing transaction.

    Returns whether an active entry was resolved. The caller owns the transaction.
    """

    statement = (
        update(WatchlistItem)
        .where(
            WatchlistItem.user_id == user_id,
            WatchlistItem.movie_id == movie_id,
            WatchlistItem.removed_at.is_(None),
        )
        .values(
            removed_at=func.now(),
            removal_reason=WatchlistRemovalReason.WATCHED.value,
            log_id=log_id,
        )
        .returning(WatchlistItem.id)
        .execution_options(synchronize_session=False)
    )
    result = await session.execute(statement)
    return result.scalar_one_or_none() is not None


async def execute_watchlist_purge(session: AsyncSession, *, user_id: UUID) -> None:
    """Hard-delete every watchlist row of a user, history included, in an existing transaction."""

    await session.execute(delete(WatchlistItem).where(WatchlistItem.user_id == user_id))


class WatchlistRepository(RepositoryBase):
    """Persist a user's active watchlist and its retained watched history."""

    async def add_item(self, user_id: UUID, movie_id: UUID) -> bool:
        """Insert an active entry unless one exists; the original add time is kept."""

        async with self._session_provider() as session:
            # The shared lock conflicts with account deletion's row lock, so an add either commits
            # before the watchlist purge (and is purged) or sees the user as deleted.
            active_user_id = await session.scalar(
                select(User.id).where(User.id == user_id, User.active()).with_for_update(read=True)
            )
            if active_user_id is None:
                raise WatchlistUserUnavailableError

            # created_at comes from PostgreSQL so seek pagination stays ordered across API instances.
            statement = (
                insert(WatchlistItem)
                .values(user_id=user_id, movie_id=movie_id, created_at=func.now())
                .on_conflict_do_nothing(
                    index_elements=[WatchlistItem.user_id, WatchlistItem.movie_id],
                    index_where=WatchlistItem.removed_at.is_(None),
                )
                .returning(WatchlistItem.id)
            )
            result = await session.execute(statement)
            created = result.scalar_one_or_none() is not None
            await session.commit()
            return created

    async def remove_active_item(self, user_id: UUID, movie_id: UUID) -> None:
        """Hard-delete only the active entry; watched history is never manually removed."""

        async with self._session_provider() as session:
            await session.execute(
                delete(WatchlistItem).where(
                    WatchlistItem.user_id == user_id,
                    WatchlistItem.movie_id == movie_id,
                    WatchlistItem.removed_at.is_(None),
                )
            )
            await session.commit()

    async def find_active_item(self, user_id: UUID, movie_id: UUID) -> WatchlistItem | None:
        """Return the active entry for a user and movie."""

        async with self._session_provider() as session:
            result = await session.execute(
                select(WatchlistItem).where(
                    WatchlistItem.user_id == user_id,
                    WatchlistItem.movie_id == movie_id,
                    WatchlistItem.removed_at.is_(None),
                )
            )
            return result.scalar_one_or_none()

    async def list_active_items(
        self,
        user_id: UUID,
        *,
        limit: int,
        cursor: TimestampUUIDCursor | None,
    ) -> WatchlistPage:
        """List active entries joined to active movies in one query, newest first."""

        async with self._session_provider() as session:
            statement = (
                select(WatchlistItem, Movie)
                .join(Movie, Movie.id == WatchlistItem.movie_id)
                .where(
                    WatchlistItem.user_id == user_id,
                    WatchlistItem.removed_at.is_(None),
                    Movie.active(),
                )
            )
            if cursor is not None:
                statement = statement.where(
                    or_(
                        WatchlistItem.created_at < cursor.timestamp,
                        and_(
                            WatchlistItem.created_at == cursor.timestamp,
                            WatchlistItem.id < cursor.id,
                        ),
                    )
                )

            result = await session.execute(
                statement.order_by(WatchlistItem.created_at.desc(), WatchlistItem.id.desc()).limit(limit + 1)
            )
            rows = [(item, movie) for item, movie in result.tuples().all()]
            return WatchlistPage(items=rows[:limit], has_more=len(rows) > limit)
