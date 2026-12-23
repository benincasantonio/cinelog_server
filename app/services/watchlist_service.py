"""Business logic for a user's private movie watchlist."""

from collections.abc import Sequence
from uuid import UUID

from app.config.watchlist_config import watchlist_list_cursor_scope
from app.models.movie_model import Movie
from app.models.watchlist_item_model import WatchlistItem
from app.repository.watchlist_repository_protocol import WatchlistRepositoryProtocol, WatchlistUserUnavailableError
from app.schemas.watchlist_schemas import (
    WatchlistItemResponse,
    WatchlistListRequest,
    WatchlistListResponse,
    WatchlistStatusResponse,
)
from app.services.movie_service import MovieService
from app.types import TimestampUUIDCursor
from app.utils.cursor_pagination_utils import (
    decode_timestamp_uuid_cursor,
    encode_timestamp_uuid_cursor,
)
from app.utils.error_codes_utils import ErrorCodes
from app.utils.exceptions_utils import AppException


class WatchlistService:
    """Orchestrate owner-scoped watchlist persistence and response assembly."""

    def __init__(
        self,
        watchlist_repository: WatchlistRepositoryProtocol,
        movie_service: MovieService,
    ) -> None:
        self.watchlist_repository = watchlist_repository
        self.movie_service = movie_service

    async def add_movie(self, user_id: UUID, movie_id: UUID) -> None:
        """Idempotently add an active catalog movie; re-adding keeps the original add time."""

        movie = await self.movie_service.get_active_movie(movie_id)
        try:
            await self.watchlist_repository.add_item(user_id, movie.id)
        except WatchlistUserUnavailableError as exc:
            raise AppException(ErrorCodes.USER_NOT_FOUND) from exc

    async def remove_movie(self, user_id: UUID, movie_id: UUID) -> None:
        """Idempotently remove the active entry; unknown movies are a no-op."""

        await self.watchlist_repository.remove_active_item(user_id, movie_id)

    async def get_movie_status(self, user_id: UUID, movie_id: UUID) -> WatchlistStatusResponse:
        """Report whether an active catalog movie is in the caller's watchlist."""

        movie = await self.movie_service.get_active_movie(movie_id)
        item = await self.watchlist_repository.find_active_item(user_id, movie.id)
        return WatchlistStatusResponse(
            movie_id=movie.id,
            in_watchlist=item is not None,
            added_at=item.created_at if item is not None else None,
        )

    async def list_watchlist(self, user_id: UUID, request: WatchlistListRequest) -> WatchlistListResponse:
        """Return one stable page of active entries, newest added first."""

        scope = watchlist_list_cursor_scope(user_id)
        cursor = self._decode_cursor(request.cursor, scope) if request.cursor is not None else None
        page = await self.watchlist_repository.list_active_items(user_id, limit=request.limit, cursor=cursor)
        return WatchlistListResponse(
            items=[self._to_item_response(item, movie) for item, movie in page.items],
            next_cursor=self._next_cursor(page.items, page.has_more, scope),
        )

    @staticmethod
    def _to_item_response(item: WatchlistItem, movie: Movie) -> WatchlistItemResponse:
        return WatchlistItemResponse(
            movie_id=movie.id,
            title=movie.title,
            poster_path=movie.poster_path,
            release_date=movie.release_date.date() if movie.release_date is not None else None,
            added_at=item.created_at,
        )

    @staticmethod
    def _decode_cursor(value: str, scope: str) -> TimestampUUIDCursor:
        """Decode a client cursor, converting rejection into the API error contract."""

        try:
            return decode_timestamp_uuid_cursor(value, expected_scope=scope)
        except ValueError as exc:
            raise AppException(ErrorCodes.INVALID_PAGINATION_CURSOR) from exc

    @staticmethod
    def _next_cursor(items: Sequence[tuple[WatchlistItem, Movie]], has_more: bool, scope: str) -> str | None:
        if not has_more or not items:
            return None
        last, _ = items[-1]
        return encode_timestamp_uuid_cursor(
            TimestampUUIDCursor(timestamp=last.created_at, id=last.id),
            scope=scope,
        )
