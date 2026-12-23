"""Protocol and read result for watchlist persistence."""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol
from uuid import UUID

from app.models.movie_model import Movie
from app.models.watchlist_item_model import WatchlistItem
from app.types import TimestampUUIDCursor


class WatchlistUserUnavailableError(Exception):
    """Raised when an entry cannot be added because its user is missing or deleted."""


@dataclass(frozen=True)
class WatchlistPage:
    """One page of active entries with their active movies."""

    items: Sequence[tuple[WatchlistItem, Movie]]
    has_more: bool


class WatchlistRepositoryProtocol(Protocol):
    """Persistence operations for a user's watchlist."""

    async def add_item(self, user_id: UUID, movie_id: UUID) -> bool:
        """Idempotently create an active entry; return whether a new entry was inserted.

        Raises ``WatchlistUserUnavailableError`` when the user is missing or deleted.
        """

    async def remove_active_item(self, user_id: UUID, movie_id: UUID) -> None:
        """Idempotently hard-delete the active entry, leaving watched history untouched."""

    async def find_active_item(self, user_id: UUID, movie_id: UUID) -> WatchlistItem | None:
        """Return the active entry for a movie, if any."""

    async def list_active_items(
        self,
        user_id: UUID,
        *,
        limit: int,
        cursor: TimestampUUIDCursor | None,
    ) -> WatchlistPage:
        """List active entries with active movies, newest added first, using seek pagination."""
