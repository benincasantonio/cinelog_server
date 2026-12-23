from datetime import date
from unittest.mock import AsyncMock, MagicMock, Mock
from uuid import uuid4

import pytest

from app.models.movie_model import Movie
from app.repository.log_repository_protocol import LogCreateResult
from app.schemas.log_schemas import (
    LogCreateRequest,
    LogListRequest,
    LogListResponse,
    LogResponse,
    LogUpdateRequest,
)
from app.services.log_service import LogService
from app.utils.error_codes_utils import ErrorCodes
from app.utils.exceptions_utils import AppException


@pytest.fixture
def mock_log_repository():
    return AsyncMock()


@pytest.fixture
def mock_movie_service():
    return AsyncMock()


@pytest.fixture
def mock_stats_cache_service():
    return AsyncMock()


@pytest.fixture
def mock_log_list_cache_service():
    cache = AsyncMock()
    cache.get.return_value = (None, 0)
    return cache


@pytest.fixture
def mock_user_repository():
    return AsyncMock()


@pytest.fixture
def log_service(
    mock_log_repository,
    mock_movie_service,
    mock_log_list_cache_service,
    mock_stats_cache_service,
    mock_user_repository,
):
    return LogService(
        log_repository=mock_log_repository,
        movie_service=mock_movie_service,
        log_list_cache_service=mock_log_list_cache_service,
        stats_cache_service=mock_stats_cache_service,
        user_repository=mock_user_repository,
    )


class TestLogService:
    """Tests for LogService."""

    @pytest.mark.asyncio
    async def test_create_log_success(self, log_service, mock_log_repository, mock_movie_service):
        """Test successful log creation."""
        # Setup mocks
        mock_movie = Mock()
        mock_movie.id = uuid4()
        mock_movie.title = "Test Movie"
        mock_movie.poster_path = "/poster.jpg"
        mock_movie.release_date = date(2020, 1, 1)
        mock_movie.overview = "A description"
        mock_movie.vote_average = 8.5
        mock_movie.runtime = 120
        mock_movie.original_language = "en"
        mock_movie.created_at = date(2020, 1, 1)
        mock_movie.updated_at = date(2020, 1, 1)

        mock_movie_service.get_active_movie.return_value = mock_movie

        mock_log = Mock()
        mock_log.id = "log123"
        mock_log.movie_id = "movie123"
        mock_log.date_watched = date(2024, 1, 15)
        mock_log.viewing_notes = "Great movie!"
        mock_log.watched_where = "cinema"

        mock_log_repository.create_log.return_value = LogCreateResult(log=mock_log, removed_from_watchlist=False)

        # Execute
        request = LogCreateRequest(
            movie_id=mock_movie.id,
            date_watched=date(2024, 1, 15),
            viewing_notes="Great movie!",
            watched_where="cinema",
            rating=9,
        )
        result = await log_service.create_log("user123", request)

        # Verify
        assert result.id == "log123"
        assert result.movie_id == "movie123"
        assert result.movie.title == "Test Movie"
        assert result.movie_rating == 9
        assert result.removed_from_watchlist is False
        mock_movie_service.get_active_movie.assert_awaited_once_with(mock_movie.id)
        mock_log_repository.create_log.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_create_log_unknown_movie_writes_nothing(
        self, log_service, mock_log_repository, mock_movie_service, mock_log_list_cache_service
    ):
        mock_movie_service.get_active_movie.side_effect = AppException(ErrorCodes.MOVIE_NOT_FOUND)
        request = LogCreateRequest(movie_id=uuid4(), date_watched=date(2024, 1, 15), rating=8)

        with pytest.raises(AppException) as exc_info:
            await log_service.create_log(uuid4(), request)

        assert exc_info.value.error == ErrorCodes.MOVIE_NOT_FOUND
        mock_log_repository.create_log.assert_not_awaited()
        mock_log_list_cache_service.invalidate_user.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_create_log_invalidates_stats_cache(
        self,
        log_service,
        mock_log_repository,
        mock_movie_service,
        mock_log_list_cache_service,
        mock_stats_cache_service,
    ):
        """Test that creating a log invalidates the stats cache."""
        user_id = uuid4()
        mock_movie = Mock()
        mock_movie.id = uuid4()
        mock_movie.title = "Test Movie"
        mock_movie.poster_path = "/poster.jpg"
        mock_movie.release_date = None
        mock_movie.overview = None
        mock_movie.vote_average = None
        mock_movie.runtime = None
        mock_movie.original_language = "en"
        mock_movie.created_at = None
        mock_movie.updated_at = None
        mock_movie_service.get_active_movie.return_value = mock_movie

        mock_log = Mock()
        mock_log.id = "log123"
        mock_log.movie_id = "movie123"
        mock_log.date_watched = date(2024, 1, 15)
        mock_log.viewing_notes = None
        mock_log.watched_where = "cinema"
        mock_log_repository.create_log.return_value = LogCreateResult(log=mock_log, removed_from_watchlist=False)

        request = LogCreateRequest(movie_id=mock_movie.id, date_watched=date(2024, 1, 15), watched_where="cinema")
        result = await log_service.create_log(user_id, request)

        assert result.movie_rating is None
        mock_log_list_cache_service.invalidate_user.assert_awaited_once_with(user_id)
        mock_stats_cache_service.invalidate_user_stats.assert_awaited_once_with(user_id)

    @pytest.mark.asyncio
    async def test_create_log_derives_poster_from_movie(self, log_service, mock_log_repository, mock_movie_service):
        """posterPath comes from the movie; the log does not store it."""
        mock_movie = Mock()
        mock_movie.id = uuid4()
        mock_movie.title = "Test Movie"
        mock_movie.poster_path = "/movie_poster.jpg"
        mock_movie.release_date = None
        mock_movie.overview = None
        mock_movie.vote_average = None
        mock_movie.runtime = None
        mock_movie.original_language = "en"
        mock_movie.created_at = None
        mock_movie.updated_at = None

        mock_movie_service.get_active_movie.return_value = mock_movie

        mock_log = Mock()
        mock_log.id = "log123"
        mock_log.movie_id = "movie123"
        mock_log.date_watched = date(2024, 1, 15)
        mock_log.viewing_notes = None
        mock_log.watched_where = "streaming"

        mock_log_repository.create_log.return_value = LogCreateResult(log=mock_log, removed_from_watchlist=False)

        request = LogCreateRequest.model_validate(
            {
                "movieId": str(mock_movie.id),
                "dateWatched": "2024-01-15",
                "watchedWhere": "streaming",
            }
        )
        result = await log_service.create_log("user123", request)

        assert result.poster_path == "/movie_poster.jpg"
        persisted_request = mock_log_repository.create_log.await_args.kwargs["create_log_request"]
        assert "poster_path" not in persisted_request.model_dump()
        assert persisted_request.movie_id == mock_movie.id

    @pytest.mark.asyncio
    async def test_update_log_success(self, log_service, mock_log_repository, mock_movie_service):
        """Test successful log update."""
        mock_log = Mock()
        mock_log.id = "log123"
        mock_log.movie_id = "movie123"
        mock_log.date_watched = date(2024, 1, 15)
        mock_log.viewing_notes = "Updated notes"
        mock_log.watched_where = "streaming"

        mock_log_repository.update_log.return_value = mock_log

        mock_movie = Mock()
        mock_movie.id = uuid4()
        mock_movie.title = "Test Movie"
        mock_movie.poster_path = "/poster.jpg"
        mock_movie.release_date = None
        mock_movie.overview = None
        mock_movie.vote_average = None
        mock_movie.runtime = None
        mock_movie.original_language = "en"
        mock_movie.created_at = None
        mock_movie.updated_at = None

        mock_movie_service.get_movie_by_id.return_value = mock_movie

        request = LogUpdateRequest(viewing_notes="Updated notes", rating=8)
        log_id = uuid4()
        result = await log_service.update_log("user123", log_id, request)

        assert result.viewing_notes == "Updated notes"
        assert result.movie_rating == 8
        assert type(result) is LogResponse
        assert "removed_from_watchlist" not in result.model_dump()
        mock_log_repository.update_log.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_update_log_invalidates_stats_cache(
        self,
        log_service,
        mock_log_repository,
        mock_movie_service,
        mock_log_list_cache_service,
        mock_stats_cache_service,
    ):
        """Test that updating a log invalidates the stats cache."""
        user_id = uuid4()
        mock_log = Mock()
        mock_log.id = "log123"
        mock_log.movie_id = "movie123"
        mock_log.date_watched = date(2024, 1, 15)
        mock_log.viewing_notes = "Updated notes"
        mock_log.watched_where = "streaming"
        mock_log_repository.update_log.return_value = mock_log

        mock_movie = Mock()
        mock_movie.id = uuid4()
        mock_movie.title = "Test Movie"
        mock_movie.poster_path = "/poster.jpg"
        mock_movie.release_date = None
        mock_movie.overview = None
        mock_movie.vote_average = None
        mock_movie.runtime = None
        mock_movie.original_language = "en"
        mock_movie.created_at = None
        mock_movie.updated_at = None
        mock_movie_service.get_movie_by_id.return_value = mock_movie

        request = LogUpdateRequest(viewing_notes="Updated notes")
        log_id = uuid4()
        result = await log_service.update_log(user_id, log_id, request)

        assert result.movie_rating is None
        mock_log_list_cache_service.invalidate_user.assert_awaited_once_with(user_id)
        mock_stats_cache_service.invalidate_user_stats.assert_awaited_once_with(user_id)

    @pytest.mark.asyncio
    async def test_update_log_failure_does_not_invalidate_stats(
        self,
        log_service,
        mock_log_repository,
        mock_log_list_cache_service,
        mock_stats_cache_service,
    ):
        mock_log_repository.update_log.side_effect = RuntimeError("database failure")

        with pytest.raises(RuntimeError):
            await log_service.update_log(uuid4(), uuid4(), LogUpdateRequest(rating=9))

        mock_log_list_cache_service.invalidate_user.assert_not_awaited()
        mock_stats_cache_service.invalidate_user_stats.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_update_log_not_found(self, log_service, mock_log_repository):
        """Test update log when log is not found."""
        mock_log_repository.update_log.return_value = None

        request = LogUpdateRequest(viewing_notes="Updated notes")

        with pytest.raises(AppException):
            await log_service.update_log("user123", uuid4(), request)

    @pytest.mark.asyncio
    async def test_delete_log_success(
        self, log_service, mock_log_repository, mock_log_list_cache_service, mock_stats_cache_service
    ):
        """Test successful log deletion invalidates the stats cache."""
        user_id = uuid4()
        log_id = uuid4()
        mock_log_repository.delete_log.return_value = MagicMock()

        await log_service.delete_log(user_id=user_id, log_id=log_id)

        mock_log_repository.delete_log.assert_awaited_once_with(log_id=log_id, user_id=user_id)
        mock_log_list_cache_service.invalidate_user.assert_awaited_once_with(user_id)
        mock_stats_cache_service.invalidate_user_stats.assert_awaited_once_with(user_id)

    @pytest.mark.asyncio
    async def test_delete_log_not_found_raises(
        self, log_service, mock_log_repository, mock_log_list_cache_service, mock_stats_cache_service
    ):
        """Test deleting a missing log raises LOG_NOT_FOUND and does not invalidate cache."""
        user_id = uuid4()
        mock_log_repository.delete_log.return_value = None

        with pytest.raises(AppException) as exc_info:
            await log_service.delete_log(user_id=user_id, log_id=uuid4())

        assert exc_info.value.error.error_code == ErrorCodes.LOG_NOT_FOUND.error_code
        mock_log_list_cache_service.invalidate_user.assert_not_awaited()
        mock_stats_cache_service.invalidate_user_stats.assert_not_called()

    @pytest.mark.asyncio
    async def test_get_user_logs(self, log_service, mock_log_repository, mock_log_list_cache_service):
        """Test getting user logs."""
        mock_movie = Mock()
        mock_movie.id = uuid4()
        mock_movie.title = "Test Movie"
        mock_movie.poster_path = "/poster.jpg"
        mock_movie.release_date = None
        mock_movie.overview = None
        mock_movie.vote_average = None
        mock_movie.runtime = None
        mock_movie.original_language = "en"
        mock_movie.created_at = None
        mock_movie.updated_at = None
        mock_movie.deleted = False

        mock_log = Mock()
        mock_log.id = uuid4()
        mock_log.movie_id = uuid4()
        mock_log.date_watched = date(2024, 1, 15)
        mock_log.viewing_notes = "Great!"
        mock_log.watched_where = "cinema"

        # Ensure the movie.id matches log.movie_id
        mock_movie.id = mock_log.movie_id

        mock_log_repository.find_logs_by_user_id.return_value = [(mock_log, mock_movie, 8)]

        request = LogListRequest(sort_by="dateWatched", sort_order="desc")
        result = await log_service.get_user_logs(uuid4(), request)

        assert len(result.logs) == 1
        assert result.logs[0].movie_rating == 8
        assert result.logs[0].movie_id == mock_log.movie_id
        assert result.logs[0].poster_path == "/poster.jpg"
        mock_log_list_cache_service.set.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_get_user_logs_cache_hit_skips_database(
        self, log_service, mock_log_repository, mock_log_list_cache_service
    ):
        user_id = uuid4()
        request = LogListRequest(watched_where="cinema")
        cached = LogListResponse(logs=[], total_watches=0, unique_titles=0, total_rewatches=0)
        mock_log_list_cache_service.get.return_value = (cached, 0)

        assert await log_service.get_user_logs(user_id, request) is cached
        mock_log_list_cache_service.get.assert_awaited_once_with(user_id, request)
        mock_log_repository.find_logs_by_user_id.assert_not_awaited()
        mock_log_list_cache_service.set.assert_not_awaited()

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("movie_indexes", "expected_counts"),
        [([], (0, 0, 0)), ([0], (1, 1, 0)), ([0, 1], (2, 2, 0)), ([0, 0, 0, 1], (4, 2, 2))],
    )
    @pytest.mark.parametrize("include_movie_details", [True, False])
    async def test_get_user_logs_counts(
        self, log_service, mock_log_repository, movie_indexes, expected_counts, include_movie_details
    ):
        """Count movie IDs in the returned logs, including same-day repeats and soft-deleted movies."""
        user_id = uuid4()
        movies = [
            Movie(
                id=uuid4(),
                title="Same title",
                poster_path=f"/poster-{index}.jpg",
                deleted=not include_movie_details,
            )
            for index in range(2)
        ]
        logs = [
            Mock(
                id=uuid4(),
                movie_id=movies[index].id,
                date_watched=date(2024, 1, 15),
                viewing_notes=None,
                watched_where="cinema",
            )
            for index in movie_indexes
        ]
        mock_log_repository.find_logs_by_user_id.return_value = [
            (log, movies[index], None) for log, index in zip(logs, movie_indexes, strict=True)
        ]
        request = LogListRequest(
            watched_where="cinema", date_watched_from=date(2024, 1, 1), date_watched_to=date(2024, 1, 31)
        )

        result = await log_service.get_user_logs(user_id, request)

        assert (result.total_watches, result.unique_titles, result.total_rewatches) == expected_counts
        assert [item.id for item in result.logs] == [log.id for log in logs]
        assert all((item.movie is not None) == include_movie_details for item in result.logs)
        # Identity and poster stay derivable from the movie even when it is soft-deleted.
        assert [(item.movie_id, item.poster_path) for item in result.logs] == [
            (movies[index].id, movies[index].poster_path) for index in movie_indexes
        ]
        mock_log_repository.find_logs_by_user_id.assert_awaited_once_with(
            user_id=user_id,
            watched_where="cinema",
            date_watched_from=date(2024, 1, 1),
            date_watched_to=date(2024, 1, 31),
            sort_by="dateWatched",
            sort_order="desc",
        )


class TestGetUserLogsByHandle:
    def _create_mock_user(
        self,
        user_id="user456",
        handle="johndoe",
        profile_visibility="public",
    ):
        mock_user = Mock()
        mock_user.id = user_id
        mock_user.handle = handle
        mock_user.profile_visibility = profile_visibility
        return mock_user

    @pytest.mark.asyncio
    async def test_public_profile_allows_access(self, log_service, mock_user_repository):
        mock_user = self._create_mock_user(user_id="user456", handle="johndoe", profile_visibility="public")
        mock_user_repository.find_user_by_handle.return_value = mock_user

        mock_log = Mock()
        mock_log.id = uuid4()
        mock_log.movie_id = uuid4()
        mock_log.date_watched = date(2024, 1, 15)
        mock_log.viewing_notes = "Great!"
        mock_log.watched_where = "cinema"

        movie = Movie(
            id=mock_log.movie_id,
            title="Test Movie",
            poster_path="/poster.jpg",
            deleted=False,
        )
        log_service.log_repository.find_logs_by_user_id = AsyncMock(return_value=[(mock_log, movie, None)])

        request = LogListRequest()
        result = await log_service.get_user_logs_by_handle(handle="johndoe", requester_id="other_user", request=request)

        assert len(result.logs) == 1
        mock_user_repository.find_user_by_handle.assert_awaited_once_with("johndoe")

    @pytest.mark.asyncio
    async def test_public_profile_allows_access_with_uuid_backed_logs(self, log_service, mock_user_repository):
        user_id = uuid4()
        movie_id = uuid4()
        log_id = uuid4()

        mock_user = self._create_mock_user(user_id=user_id, handle="johndoe", profile_visibility="public")
        mock_user_repository.find_user_by_handle.return_value = mock_user

        mock_movie = Mock()
        mock_movie.id = movie_id
        mock_movie.title = "Test Movie"
        mock_movie.poster_path = "/poster.jpg"
        mock_movie.release_date = None
        mock_movie.overview = None
        mock_movie.vote_average = None
        mock_movie.runtime = None
        mock_movie.original_language = "en"
        mock_movie.created_at = None
        mock_movie.updated_at = None
        mock_movie.deleted = False

        mock_log = Mock()
        mock_log.id = log_id
        mock_log.movie_id = movie_id
        mock_log.date_watched = date(2024, 1, 15)
        mock_log.viewing_notes = "Great!"
        mock_log.watched_where = "cinema"

        log_service.log_repository.find_logs_by_user_id = AsyncMock(return_value=[(mock_log, mock_movie, 8)])

        request = LogListRequest()
        result = await log_service.get_user_logs_by_handle(handle="johndoe", requester_id=uuid4(), request=request)

        assert len(result.logs) == 1
        assert result.logs[0].id == log_id
        assert result.logs[0].movie_id == movie_id
        assert result.logs[0].movie_rating == 8

    @pytest.mark.asyncio
    async def test_own_profile_allows_access(self, log_service, mock_user_repository):
        mock_user = self._create_mock_user(user_id="user123", handle="johndoe", profile_visibility="private")
        mock_user_repository.find_user_by_handle.return_value = mock_user

        log_service.log_repository.find_logs_by_user_id = AsyncMock(return_value=[])

        request = LogListRequest()
        result = await log_service.get_user_logs_by_handle(handle="johndoe", requester_id="user123", request=request)

        assert result.logs == []

    @pytest.mark.asyncio
    async def test_private_profile_blocks_access(self, log_service, mock_user_repository, mock_log_list_cache_service):
        mock_user = self._create_mock_user(user_id="user456", handle="johndoe", profile_visibility="private")
        mock_user_repository.find_user_by_handle.return_value = mock_user

        request = LogListRequest()
        with pytest.raises(AppException) as exc_info:
            await log_service.get_user_logs_by_handle(handle="johndoe", requester_id="other_user", request=request)

        mock_log_list_cache_service.get.assert_not_awaited()

        assert exc_info.value.error.error_code == ErrorCodes.PROFILE_NOT_PUBLIC.error_code

    @pytest.mark.asyncio
    async def test_followers_only_profile_blocks_access(self, log_service, mock_user_repository):
        mock_user = self._create_mock_user(user_id="user456", handle="johndoe", profile_visibility="followers_only")
        mock_user_repository.find_user_by_handle.return_value = mock_user

        request = LogListRequest()
        with pytest.raises(AppException) as exc_info:
            await log_service.get_user_logs_by_handle(handle="johndoe", requester_id="other_user", request=request)

        assert exc_info.value.error.error_code == ErrorCodes.PROFILE_NOT_PUBLIC.error_code

    @pytest.mark.asyncio
    async def test_user_not_found(self, log_service, mock_user_repository):
        mock_user_repository.find_user_by_handle.return_value = None

        request = LogListRequest()
        with pytest.raises(AppException) as exc_info:
            await log_service.get_user_logs_by_handle(handle="nonexistent", requester_id="user123", request=request)

        assert exc_info.value.error.error_code == ErrorCodes.USER_NOT_FOUND.error_code
