"""Tests for watchlist request and response schemas."""

from datetime import UTC, date, datetime
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.schemas.watchlist_schemas import (
    MAX_WATCHLIST_CURSOR_LENGTH,
    WatchlistItemResponse,
    WatchlistListRequest,
    WatchlistListResponse,
    WatchlistStatusResponse,
)


class TestWatchlistListRequest:
    def test_defaults(self):
        request = WatchlistListRequest()

        assert request.limit == 20
        assert request.cursor is None

    @pytest.mark.parametrize("limit", [1, 100])
    def test_accepts_limit_bounds(self, limit: int):
        assert WatchlistListRequest(limit=limit).limit == limit

    @pytest.mark.parametrize("limit", [0, 101])
    def test_rejects_limit_outside_bounds(self, limit: int):
        with pytest.raises(ValidationError):
            WatchlistListRequest(limit=limit)

    def test_rejects_oversized_cursor(self):
        with pytest.raises(ValidationError):
            WatchlistListRequest(cursor="a" * (MAX_WATCHLIST_CURSOR_LENGTH + 1))

    def test_rejects_unknown_parameters(self):
        with pytest.raises(ValidationError):
            WatchlistListRequest.model_validate({"sortOrder": "asc"})


class TestWatchlistResponses:
    def test_item_and_list_serialize_camel_case(self):
        movie_id = uuid4()
        added_at = datetime(2026, 12, 1, tzinfo=UTC)
        response = WatchlistListResponse(
            items=[
                WatchlistItemResponse(
                    movie_id=movie_id,
                    title="Alien",
                    poster_path="/alien.jpg",
                    release_date=date(1979, 5, 25),
                    added_at=added_at,
                )
            ],
            next_cursor=None,
        )

        data = response.model_dump(mode="json", by_alias=True)

        assert data == {
            "items": [
                {
                    "movieId": str(movie_id),
                    "title": "Alien",
                    "posterPath": "/alien.jpg",
                    "releaseDate": "1979-05-25",
                    "addedAt": "2026-12-01T00:00:00Z",
                }
            ],
            "nextCursor": None,
        }

    def test_status_serializes_camel_case(self):
        movie_id = uuid4()

        data = WatchlistStatusResponse(movie_id=movie_id, in_watchlist=False).model_dump(mode="json", by_alias=True)

        assert data == {"movieId": str(movie_id), "inWatchlist": False, "addedAt": None}
