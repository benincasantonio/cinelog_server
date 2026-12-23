"""Controller tests for owner-only watchlist endpoints."""

from datetime import UTC, date, datetime
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import pytest
from fastapi import Request
from fastapi.testclient import TestClient

import app.config.rate_limiter as rate_limiter_module
from app import app
from app.dependencies.auth_dependency import auth_dependency
from app.dependencies.service_dependency import get_watchlist_service
from app.schemas.watchlist_schemas import WatchlistItemResponse, WatchlistListResponse, WatchlistStatusResponse
from app.utils.error_codes_utils import ErrorCodes
from app.utils.exceptions_utils import AppException


@pytest.fixture
def client():
    return TestClient(app)


@pytest.fixture
def user_id():
    return uuid4()


@pytest.fixture(autouse=True)
def override_auth(user_id):
    app.dependency_overrides[auth_dependency] = lambda: user_id
    yield
    app.dependency_overrides = {}


def _csrf_request_kwargs():
    return {
        "cookies": {
            "__Host-access_token": "token",
            "__Host-csrf_token": "csrf-token",
        },
        "headers": {"X-CSRF-Token": "csrf-token"},
    }


class TestListWatchlist:
    @patch.object(get_watchlist_service(), "list_watchlist", new_callable=AsyncMock)
    def test_returns_page(self, mock_list, client, user_id):
        movie_id = uuid4()
        mock_list.return_value = WatchlistListResponse(
            items=[
                WatchlistItemResponse(
                    movie_id=movie_id,
                    title="Alien",
                    poster_path=None,
                    release_date=date(1979, 5, 25),
                    added_at=datetime(2026, 12, 1, tzinfo=UTC),
                )
            ],
            next_cursor="next",
        )

        response = client.get("/v1/watchlist?limit=1&cursor=abc")

        assert response.status_code == 200
        assert response.json() == {
            "items": [
                {
                    "movieId": str(movie_id),
                    "title": "Alien",
                    "posterPath": None,
                    "releaseDate": "1979-05-25",
                    "addedAt": "2026-12-01T00:00:00Z",
                }
            ],
            "nextCursor": "next",
        }
        called_user_id, list_request = mock_list.await_args.args
        assert called_user_id == user_id
        assert list_request.limit == 1
        assert list_request.cursor == "abc"

    @patch.object(get_watchlist_service(), "list_watchlist", new_callable=AsyncMock)
    def test_rejects_invalid_limit(self, mock_list, client):
        response = client.get("/v1/watchlist?limit=0")

        assert response.status_code == 422
        mock_list.assert_not_awaited()

    @patch.object(get_watchlist_service(), "list_watchlist", new_callable=AsyncMock)
    def test_returns_structured_cursor_error(self, mock_list, client):
        mock_list.side_effect = AppException(ErrorCodes.INVALID_PAGINATION_CURSOR)

        response = client.get("/v1/watchlist?cursor=bad")

        assert response.status_code == 422
        assert response.json()["error_code_name"] == "INVALID_PAGINATION_CURSOR"


class TestWatchlistStatus:
    @patch.object(get_watchlist_service(), "get_movie_status", new_callable=AsyncMock)
    def test_returns_status(self, mock_status, client, user_id):
        movie_id = uuid4()
        mock_status.return_value = WatchlistStatusResponse(movie_id=movie_id, in_watchlist=False, added_at=None)

        response = client.get(f"/v1/watchlist/{movie_id}")

        assert response.status_code == 200
        assert response.json() == {"movieId": str(movie_id), "inWatchlist": False, "addedAt": None}
        mock_status.assert_awaited_once_with(user_id, movie_id)

    @patch.object(get_watchlist_service(), "get_movie_status", new_callable=AsyncMock)
    def test_rejects_non_uuid_movie_id(self, mock_status, client):
        response = client.get("/v1/watchlist/550")

        assert response.status_code == 422
        mock_status.assert_not_awaited()

    @patch.object(get_watchlist_service(), "get_movie_status", new_callable=AsyncMock)
    def test_returns_movie_not_found(self, mock_status, client):
        mock_status.side_effect = AppException(ErrorCodes.MOVIE_NOT_FOUND)

        response = client.get(f"/v1/watchlist/{uuid4()}")

        assert response.status_code == 404
        assert response.json()["error_code_name"] == "MOVIE_NOT_FOUND"


class TestWatchlistMutations:
    @patch.object(get_watchlist_service(), "add_movie", new_callable=AsyncMock)
    def test_put_returns_204(self, mock_add, client, user_id):
        movie_id = uuid4()

        response = client.put(f"/v1/watchlist/{movie_id}", **_csrf_request_kwargs())

        assert response.status_code == 204
        assert response.content == b""
        mock_add.assert_awaited_once_with(user_id, movie_id)

    @patch.object(get_watchlist_service(), "add_movie", new_callable=AsyncMock)
    def test_put_returns_movie_not_found(self, mock_add, client):
        mock_add.side_effect = AppException(ErrorCodes.MOVIE_NOT_FOUND)

        response = client.put(f"/v1/watchlist/{uuid4()}", **_csrf_request_kwargs())

        assert response.status_code == 404
        assert response.json()["error_code_name"] == "MOVIE_NOT_FOUND"

    @patch.object(get_watchlist_service(), "remove_movie", new_callable=AsyncMock)
    def test_delete_returns_204(self, mock_remove, client, user_id):
        movie_id = uuid4()

        response = client.delete(f"/v1/watchlist/{movie_id}", **_csrf_request_kwargs())

        assert response.status_code == 204
        assert response.content == b""
        mock_remove.assert_awaited_once_with(user_id, movie_id)

    @pytest.mark.parametrize("method", ["put", "delete"])
    @patch.object(get_watchlist_service(), "add_movie", new_callable=AsyncMock)
    @patch.object(get_watchlist_service(), "remove_movie", new_callable=AsyncMock)
    def test_mutations_require_csrf(self, mock_remove, mock_add, client, method):
        response = getattr(client, method)(
            f"/v1/watchlist/{uuid4()}",
            cookies={"__Host-access_token": "token"},
        )

        assert response.status_code == 403
        mock_add.assert_not_awaited()
        mock_remove.assert_not_awaited()


def test_requires_authentication(client):
    app.dependency_overrides = {}

    response = client.get("/v1/watchlist")

    assert response.status_code == 401


@pytest.mark.parametrize(
    "endpoint",
    ["list_watchlist", "get_watchlist_status", "add_to_watchlist", "remove_from_watchlist"],
)
def test_endpoints_have_rate_limits(endpoint: str):
    key = f"app.controllers.watchlist_controller.{endpoint}"
    route_limits = rate_limiter_module.limiter._route_limits[key]

    assert len(route_limits) == 1
    assert route_limits[0].limit.amount == 60
    assert route_limits[0].limit.get_expiry() == 60


@pytest.fixture
def client_as_user(user_id):
    """Authenticate like the real dependency, which also sets the user-scoped rate-limit key."""

    def _authenticate(request: Request):
        request.state.user_id = str(user_id)
        return user_id

    app.dependency_overrides[auth_dependency] = _authenticate
    return TestClient(app)


@patch.object(get_watchlist_service(), "remove_movie", new_callable=AsyncMock)
@patch.object(get_watchlist_service(), "add_movie", new_callable=AsyncMock)
def test_rate_limit_counts_all_movies_and_separates_methods(mock_add, mock_remove, client_as_user):
    for _ in range(60):
        assert client_as_user.put(f"/v1/watchlist/{uuid4()}", **_csrf_request_kwargs()).status_code == 204

    movie_id = uuid4()
    blocked = client_as_user.put(f"/v1/watchlist/{movie_id}", **_csrf_request_kwargs())
    other_method = client_as_user.delete(f"/v1/watchlist/{movie_id}", **_csrf_request_kwargs())

    assert blocked.status_code == 429
    assert blocked.json()["error_code_name"] == "RATE_LIMIT_EXCEEDED"
    assert mock_add.await_count == 60
    assert other_method.status_code == 204
    mock_remove.assert_awaited_once()
