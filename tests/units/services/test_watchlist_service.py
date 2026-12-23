"""Unit tests for ``WatchlistService``."""

from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest

from app.config.watchlist_config import watchlist_list_cursor_scope
from app.repository.watchlist_repository_protocol import WatchlistPage, WatchlistUserUnavailableError
from app.schemas.watchlist_schemas import WatchlistListRequest
from app.services.watchlist_service import WatchlistService
from app.types import TimestampUUIDCursor
from app.utils.cursor_pagination_utils import decode_timestamp_uuid_cursor, encode_timestamp_uuid_cursor
from app.utils.error_codes_utils import ErrorCodes
from app.utils.exceptions_utils import AppException


@pytest.fixture
def mock_repository():
    repository = Mock()
    repository.add_item = AsyncMock(return_value=True)
    repository.remove_active_item = AsyncMock(return_value=None)
    repository.find_active_item = AsyncMock(return_value=None)
    repository.list_active_items = AsyncMock(return_value=WatchlistPage(items=[], has_more=False))
    return repository


@pytest.fixture
def mock_movie_service():
    movie_service = Mock()
    movie_service.get_active_movie = AsyncMock()
    return movie_service


@pytest.fixture
def service(mock_repository, mock_movie_service) -> WatchlistService:
    return WatchlistService(watchlist_repository=mock_repository, movie_service=mock_movie_service)


def _movie(**overrides):
    values = {
        "id": uuid4(),
        "title": "Alien",
        "poster_path": "/alien.jpg",
        "release_date": datetime(1979, 5, 25),
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def _item(movie_id, created_at=None):
    return SimpleNamespace(id=uuid4(), movie_id=movie_id, created_at=created_at or datetime(2026, 12, 1, tzinfo=UTC))


class TestAddMovie:
    @pytest.mark.asyncio
    async def test_adds_active_movie(self, service, mock_repository, mock_movie_service):
        user_id = uuid4()
        movie = _movie()
        mock_movie_service.get_active_movie.return_value = movie

        await service.add_movie(user_id, movie.id)

        mock_movie_service.get_active_movie.assert_awaited_once_with(movie.id)
        mock_repository.add_item.assert_awaited_once_with(user_id, movie.id)

    @pytest.mark.asyncio
    async def test_unknown_movie_writes_nothing(self, service, mock_repository, mock_movie_service):
        mock_movie_service.get_active_movie.side_effect = AppException(ErrorCodes.MOVIE_NOT_FOUND)

        with pytest.raises(AppException) as exc_info:
            await service.add_movie(uuid4(), uuid4())

        assert exc_info.value.error == ErrorCodes.MOVIE_NOT_FOUND
        mock_repository.add_item.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_deleted_user_is_not_found(self, service, mock_repository, mock_movie_service):
        movie = _movie()
        mock_movie_service.get_active_movie.return_value = movie
        mock_repository.add_item.side_effect = WatchlistUserUnavailableError

        with pytest.raises(AppException) as exc_info:
            await service.add_movie(uuid4(), movie.id)

        assert exc_info.value.error == ErrorCodes.USER_NOT_FOUND


class TestRemoveMovie:
    @pytest.mark.asyncio
    async def test_removes_without_movie_lookup(self, service, mock_repository, mock_movie_service):
        user_id, movie_id = uuid4(), uuid4()

        await service.remove_movie(user_id, movie_id)

        mock_repository.remove_active_item.assert_awaited_once_with(user_id, movie_id)
        mock_movie_service.get_active_movie.assert_not_awaited()


class TestGetMovieStatus:
    @pytest.mark.asyncio
    async def test_reports_active_entry(self, service, mock_repository, mock_movie_service):
        user_id = uuid4()
        movie = _movie()
        item = _item(movie.id)
        mock_movie_service.get_active_movie.return_value = movie
        mock_repository.find_active_item.return_value = item

        status = await service.get_movie_status(user_id, movie.id)

        assert status.movie_id == movie.id
        assert status.in_watchlist is True
        assert status.added_at == item.created_at
        mock_repository.find_active_item.assert_awaited_once_with(user_id, movie.id)

    @pytest.mark.asyncio
    async def test_reports_missing_entry(self, service, mock_movie_service):
        movie = _movie()
        mock_movie_service.get_active_movie.return_value = movie

        status = await service.get_movie_status(uuid4(), movie.id)

        assert status.in_watchlist is False
        assert status.added_at is None

    @pytest.mark.asyncio
    async def test_unknown_movie_raises_not_found(self, service, mock_repository, mock_movie_service):
        mock_movie_service.get_active_movie.side_effect = AppException(ErrorCodes.MOVIE_NOT_FOUND)

        with pytest.raises(AppException) as exc_info:
            await service.get_movie_status(uuid4(), uuid4())

        assert exc_info.value.error == ErrorCodes.MOVIE_NOT_FOUND
        mock_repository.find_active_item.assert_not_awaited()


class TestListWatchlist:
    @pytest.mark.asyncio
    async def test_maps_items_and_omits_cursor_on_last_page(self, service, mock_repository):
        user_id = uuid4()
        movie = _movie()
        item = _item(movie.id)
        mock_repository.list_active_items.return_value = WatchlistPage(items=[(item, movie)], has_more=False)

        response = await service.list_watchlist(user_id, WatchlistListRequest(limit=5))

        assert response.next_cursor is None
        assert len(response.items) == 1
        entry = response.items[0]
        assert entry.movie_id == movie.id
        assert entry.title == "Alien"
        assert entry.poster_path == "/alien.jpg"
        assert entry.release_date.isoformat() == "1979-05-25"
        assert entry.added_at == item.created_at
        mock_repository.list_active_items.assert_awaited_once_with(user_id, limit=5, cursor=None)

    @pytest.mark.asyncio
    async def test_maps_missing_release_date(self, service, mock_repository):
        movie = _movie(release_date=None, poster_path=None)
        mock_repository.list_active_items.return_value = WatchlistPage(items=[(_item(movie.id), movie)], has_more=False)

        response = await service.list_watchlist(uuid4(), WatchlistListRequest())

        assert response.items[0].release_date is None
        assert response.items[0].poster_path is None

    @pytest.mark.asyncio
    async def test_issues_owner_scoped_cursor_from_last_item(self, service, mock_repository):
        user_id = uuid4()
        first_movie, last_movie = _movie(), _movie(title="Aliens")
        first = _item(first_movie.id, datetime(2026, 12, 2, tzinfo=UTC))
        last = _item(last_movie.id, datetime(2026, 12, 1, tzinfo=UTC))
        mock_repository.list_active_items.return_value = WatchlistPage(
            items=[(first, first_movie), (last, last_movie)], has_more=True
        )

        response = await service.list_watchlist(user_id, WatchlistListRequest(limit=2))

        assert response.next_cursor is not None
        decoded = decode_timestamp_uuid_cursor(
            response.next_cursor, expected_scope=watchlist_list_cursor_scope(user_id)
        )
        assert decoded == TimestampUUIDCursor(timestamp=last.created_at, id=last.id)
        with pytest.raises(ValueError):
            decode_timestamp_uuid_cursor(response.next_cursor, expected_scope=watchlist_list_cursor_scope(uuid4()))

    @pytest.mark.asyncio
    async def test_has_more_without_items_returns_no_cursor(self, service, mock_repository):
        mock_repository.list_active_items.return_value = WatchlistPage(items=[], has_more=True)

        response = await service.list_watchlist(uuid4(), WatchlistListRequest())

        assert response.next_cursor is None

    @pytest.mark.asyncio
    async def test_passes_decoded_cursor_to_repository(self, service, mock_repository):
        user_id = uuid4()
        cursor = TimestampUUIDCursor(timestamp=datetime(2026, 12, 1, tzinfo=UTC), id=uuid4())
        encoded = encode_timestamp_uuid_cursor(cursor, scope=watchlist_list_cursor_scope(user_id))

        await service.list_watchlist(user_id, WatchlistListRequest(cursor=encoded))

        mock_repository.list_active_items.assert_awaited_once_with(user_id, limit=20, cursor=cursor)

    @pytest.mark.asyncio
    async def test_rejects_cursor_from_another_user(self, service, mock_repository):
        cursor = TimestampUUIDCursor(timestamp=datetime(2026, 12, 1, tzinfo=UTC), id=uuid4())
        foreign = encode_timestamp_uuid_cursor(cursor, scope=watchlist_list_cursor_scope(uuid4()))

        with pytest.raises(AppException) as exc_info:
            await service.list_watchlist(uuid4(), WatchlistListRequest(cursor=foreign))

        assert exc_info.value.error == ErrorCodes.INVALID_PAGINATION_CURSOR
        mock_repository.list_active_items.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_rejects_malformed_cursor(self, service):
        with pytest.raises(AppException) as exc_info:
            await service.list_watchlist(uuid4(), WatchlistListRequest(cursor="not-a-cursor"))

        assert exc_info.value.error == ErrorCodes.INVALID_PAGINATION_CURSOR


def test_cursor_scope_is_owner_bound():
    user_id = uuid4()

    assert watchlist_list_cursor_scope(user_id) == f"watchlist.list:{user_id}"
    assert watchlist_list_cursor_scope(user_id) != watchlist_list_cursor_scope(uuid4())
