# Watchlist

Authenticated users can keep a private watchlist of movies they want to watch. Each user has one watchlist. An entry holds only the movie and when it was added.

The watchlist is visible only to its owner. It doesn't appear on profiles, including public ones.

## Endpoints

All endpoints are under `/v1/watchlist` and require a valid session (`__Host-access_token` cookie). `PUT` and `DELETE` also require an `X-CSRF-Token` header matching the `__Host-csrf_token` cookie. Movies are identified by the Cinelog movie UUID. A search result that only has a `movieRef` must be resolved with `POST /v1/movies/resolve` first.

| Method | Path | Purpose | Rate Limit |
|--------|------|---------|------------|
| `GET` | `/v1/watchlist` | List the watchlist, newest added first | 60 / minute |
| `PUT` | `/v1/watchlist/{movieId}` | Add a movie | 60 / minute |
| `DELETE` | `/v1/watchlist/{movieId}` | Remove a movie | 60 / minute |
| `GET` | `/v1/watchlist/{movieId}` | Check whether a movie is in the watchlist | 60 / minute |

There is no size limit.

## Add a movie

```http
PUT /v1/watchlist/6f1c2a9e-4b7d-4c1e-9a55-0d2b8f3e7a10
X-CSRF-Token: <token>
```

Returns `204 No Content`. The operation is idempotent: adding a movie that is already in the watchlist also returns `204` and keeps its original `addedAt`.

| Status | Error code | When |
|--------|-----------|------|
| `404` | `MOVIE_NOT_FOUND` | The UUID is unknown, or the movie was removed from the catalog |
| `404` | `USER_NOT_FOUND` | The account has been deleted but the session is still valid |
| `422` | — | `movieId` is not a UUID |

## Remove a movie

```http
DELETE /v1/watchlist/6f1c2a9e-4b7d-4c1e-9a55-0d2b8f3e7a10
X-CSRF-Token: <token>
```

Returns `204 No Content`, including when the movie isn't in the watchlist. A removed movie leaves no trace, and you can add it again at any time.

## List the watchlist

```http
GET /v1/watchlist?limit=20&cursor=<nextCursor>
```

| Query parameter | Default | Rules |
|-----------------|---------|-------|
| `limit` | `20` | `1`–`100` |
| `cursor` | — | The `nextCursor` of the previous page |

```json
{
  "items": [
    {
      "movieId": "6f1c2a9e-4b7d-4c1e-9a55-0d2b8f3e7a10",
      "title": "Alien",
      "posterPath": "/alien.jpg",
      "releaseDate": "1979-05-25",
      "addedAt": "2026-12-01T18:30:00Z"
    }
  ],
  "nextCursor": null
}
```

Entries are ordered by `addedAt`, newest first. `nextCursor` is `null` on the last page. Treat it as an opaque string: it only works for the user it was issued to. A malformed, tampered or foreign cursor returns `422 INVALID_PAGINATION_CURSOR`.

Movies that were later removed from the catalog don't appear in the list.

## Check a movie

```http
GET /v1/watchlist/6f1c2a9e-4b7d-4c1e-9a55-0d2b8f3e7a10
```

```json
{
  "movieId": "6f1c2a9e-4b7d-4c1e-9a55-0d2b8f3e7a10",
  "inWatchlist": true,
  "addedAt": "2026-12-01T18:30:00Z"
}
```

`addedAt` is `null` when `inWatchlist` is `false`. Returns `404 MOVIE_NOT_FOUND` for unknown or removed movies.

## Logging a movie from the watchlist

Creating a viewing log (`POST /v1/logs/`) for a movie in your watchlist removes it from the watchlist, whatever the log's `dateWatched`. The log response reports this with `removedFromWatchlist: true`, so a client can update its watchlist without refetching. Updating an existing log never changes the watchlist.

Cinelog remembers that the movie was watched from your watchlist, for future account statistics. This history isn't exposed by the API yet. Deleting the log afterwards doesn't put the movie back, but you can add it again.

You can add a movie you have already watched again; it starts a new entry.

## Account deletion

Deleting your account permanently erases your watchlist, including the history of movies watched from it.

## See Also

- [Watchlist — Technical](../technical/watchlist.md)
- [Logs API](logs-api.md)
- [Movie Search, Resolution and Details](tmdb-service.md)
- [Rate Limiting](rate-limiting.md)
