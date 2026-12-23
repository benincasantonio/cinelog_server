"""End-to-end coverage for the private per-user watchlist."""

from uuid import uuid4

import httpx

from app.utils.error_codes_utils import ErrorCodes
from tests.e2e.conftest import logged_in_client, register_and_login, resolve_movie


def _user_data(suffix: str) -> dict:
    return {
        "email": f"{suffix}@example.com",
        "password": "securepassword123",
        "firstName": suffix.title(),
        "lastName": "Watchlist",
        "handle": suffix,
        "dateOfBirth": "1990-01-01",
        "locale": "en-US",
    }


class TestWatchlistE2E:
    async def test_add_list_paginate_status_and_remove(self, async_client):
        login = await register_and_login(async_client, _user_data("watchlistowner"))
        headers = {"X-CSRF-Token": login["csrfToken"]}
        first_movie = await resolve_movie(async_client, headers["X-CSRF-Token"], 550)
        second_movie = await resolve_movie(async_client, headers["X-CSRF-Token"], 13)

        empty = await async_client.get("/v1/watchlist")
        assert empty.status_code == 200
        assert empty.json() == {"items": [], "nextCursor": None}

        assert (await async_client.put(f"/v1/watchlist/{first_movie}", headers=headers)).status_code == 204
        first_status = await async_client.get(f"/v1/watchlist/{first_movie}")
        assert first_status.status_code == 200
        assert first_status.json()["movieId"] == first_movie
        assert first_status.json()["inWatchlist"] is True
        added_at = first_status.json()["addedAt"]
        assert added_at is not None

        repeat = await async_client.put(f"/v1/watchlist/{first_movie}", headers=headers)
        assert repeat.status_code == 204
        assert (await async_client.get(f"/v1/watchlist/{first_movie}")).json()["addedAt"] == added_at

        assert (await async_client.put(f"/v1/watchlist/{second_movie}", headers=headers)).status_code == 204

        full = await async_client.get("/v1/watchlist")
        assert full.status_code == 200
        items = full.json()["items"]
        assert [item["movieId"] for item in items] == [second_movie, first_movie]
        assert set(items[0]) == {"movieId", "title", "posterPath", "releaseDate", "addedAt"}
        assert items[1]["title"] == "Movie 550"
        assert items[1]["addedAt"] == added_at
        assert full.json()["nextCursor"] is None

        page_one = await async_client.get("/v1/watchlist", params={"limit": 1})
        assert page_one.status_code == 200
        assert [item["movieId"] for item in page_one.json()["items"]] == [second_movie]
        cursor = page_one.json()["nextCursor"]
        assert cursor is not None

        page_two = await async_client.get("/v1/watchlist", params={"limit": 1, "cursor": cursor})
        assert page_two.status_code == 200
        assert [item["movieId"] for item in page_two.json()["items"]] == [first_movie]
        assert page_two.json()["nextCursor"] is None

        bad_cursor = await async_client.get("/v1/watchlist", params={"cursor": "not-a-cursor"})
        assert bad_cursor.status_code == 422
        assert bad_cursor.json()["error_code_name"] == ErrorCodes.INVALID_PAGINATION_CURSOR.error_code_name

        for _ in range(2):
            removed = await async_client.delete(f"/v1/watchlist/{first_movie}", headers=headers)
            assert removed.status_code == 204
        status_after = (await async_client.get(f"/v1/watchlist/{first_movie}")).json()
        assert status_after == {"movieId": first_movie, "inWatchlist": False, "addedAt": None}
        remaining = (await async_client.get("/v1/watchlist")).json()["items"]
        assert [item["movieId"] for item in remaining] == [second_movie]

        never_added = await async_client.delete(f"/v1/watchlist/{uuid4()}", headers=headers)
        assert never_added.status_code == 204

    async def test_unknown_movie_is_not_found(self, async_client):
        login = await register_and_login(async_client, _user_data("watchlistunknown"))
        headers = {"X-CSRF-Token": login["csrfToken"]}
        unknown_movie = uuid4()

        add = await async_client.put(f"/v1/watchlist/{unknown_movie}", headers=headers)
        status = await async_client.get(f"/v1/watchlist/{unknown_movie}")

        for response in (add, status):
            assert response.status_code == 404
            assert response.json()["error_code_name"] == ErrorCodes.MOVIE_NOT_FOUND.error_code_name

    async def test_watchlist_is_owner_scoped_including_cursors(self, async_client):
        owner_login = await register_and_login(async_client, _user_data("watchlistalice"))
        owner_headers = {"X-CSRF-Token": owner_login["csrfToken"]}
        movies = [await resolve_movie(async_client, owner_headers["X-CSRF-Token"], tmdb_id) for tmdb_id in (550, 13)]
        for movie_id in movies:
            assert (await async_client.put(f"/v1/watchlist/{movie_id}", headers=owner_headers)).status_code == 204
        owner_cursor = (await async_client.get("/v1/watchlist", params={"limit": 1})).json()["nextCursor"]
        assert owner_cursor is not None

        async with logged_in_client(async_client, _user_data("watchlistbob")) as (other_client, other_csrf):
            other_list = await other_client.get("/v1/watchlist")
            assert other_list.status_code == 200
            assert other_list.json() == {"items": [], "nextCursor": None}

            other_status = await other_client.get(f"/v1/watchlist/{movies[0]}")
            assert other_status.status_code == 200
            assert other_status.json()["inWatchlist"] is False

            foreign_cursor = await other_client.get("/v1/watchlist", params={"cursor": owner_cursor})
            assert foreign_cursor.status_code == 422
            assert foreign_cursor.json()["error_code_name"] == ErrorCodes.INVALID_PAGINATION_CURSOR.error_code_name

            other_delete = await other_client.delete(f"/v1/watchlist/{movies[0]}", headers={"X-CSRF-Token": other_csrf})
            assert other_delete.status_code == 204

        owner_items = (await async_client.get("/v1/watchlist")).json()["items"]
        assert [item["movieId"] for item in owner_items] == [movies[1], movies[0]]

    async def test_logging_marks_entry_watched_and_allows_re_adding(self, async_client):
        login = await register_and_login(async_client, _user_data("watchlistlogger"))
        headers = {"X-CSRF-Token": login["csrfToken"]}
        movie_id = await resolve_movie(async_client, headers["X-CSRF-Token"], 550)
        other_movie_id = await resolve_movie(async_client, headers["X-CSRF-Token"], 13)
        assert (await async_client.put(f"/v1/watchlist/{movie_id}", headers=headers)).status_code == 204
        assert (await async_client.put(f"/v1/watchlist/{other_movie_id}", headers=headers)).status_code == 204

        first_log = await async_client.post(
            "/v1/logs/",
            headers=headers,
            json={"movieId": movie_id, "dateWatched": "2020-05-01", "watchedWhere": "cinema"},
        )
        assert first_log.status_code == 201
        assert first_log.json()["removedFromWatchlist"] is True

        listed = (await async_client.get("/v1/watchlist")).json()["items"]
        assert [item["movieId"] for item in listed] == [other_movie_id]
        assert (await async_client.get(f"/v1/watchlist/{movie_id}")).json()["inWatchlist"] is False

        second_log = await async_client.post(
            "/v1/logs/",
            headers=headers,
            json={"movieId": movie_id, "dateWatched": "2024-01-10", "watchedWhere": "streaming"},
        )
        assert second_log.status_code == 201
        assert second_log.json()["removedFromWatchlist"] is False

        re_add = await async_client.put(f"/v1/watchlist/{movie_id}", headers=headers)
        assert re_add.status_code == 204
        assert (await async_client.get(f"/v1/watchlist/{movie_id}")).json()["inWatchlist"] is True

        deleted_log = await async_client.delete(f"/v1/logs/{first_log.json()['id']}", headers=headers)
        assert deleted_log.status_code == 204
        relisted = (await async_client.get("/v1/watchlist")).json()["items"]
        assert [item["movieId"] for item in relisted] == [movie_id, other_movie_id]

    async def test_watchlist_requires_authentication(self, async_client):
        async with httpx.AsyncClient(
            base_url=async_client.base_url,
            verify=False,  # noqa: S501 - temporary self-signed localhost certificate
            trust_env=False,
        ) as anonymous:
            list_response = await anonymous.get("/v1/watchlist")
            status_response = await anonymous.get(f"/v1/watchlist/{uuid4()}")

        assert list_response.status_code == 401
        assert status_response.status_code == 401
