# Logs API

The viewing log endpoints let authenticated users record, update, list, and delete their own movie-watching history.

All endpoints are under `/v1/logs` and require a valid session:

- `__Host-access_token` cookie (JWT)
- `X-CSRF-Token` header matching the `__Host-csrf_token` cookie — required on `POST`, `PUT`, and `DELETE`

## Endpoints

| Method | Path | Purpose | Rate Limit |
|--------|------|---------|------------|
| `POST` | `/v1/logs/` | Create a new viewing log | 20 / minute |
| `PUT` | `/v1/logs/{log_id}` | Update an existing log the caller owns | 10 / minute |
| `DELETE` | `/v1/logs/{log_id}` | Delete an existing log the caller owns | 20 / minute |
| `GET` | `/v1/logs/{handle}` | List logs for a user by handle (respects profile visibility) | — |

## GET `/v1/logs/{handle}`

Returns the requested user's viewing logs and three top-level counts. Authenticated users can read their own logs and logs belonging to public profiles.

| Field | Meaning |
|-------|---------|
| `logs` | Matching viewing entries, in the requested sort order |
| `totalWatches` | Number of matching viewing entries |
| `uniqueTitles` | Number of distinct movie IDs in those entries |
| `totalRewatches` | `totalWatches - uniqueTitles` |

Counts follow the same `dateWatchedFrom`, `dateWatchedTo`, and `watchedWhere` filters as the returned logs. Date boundaries are inclusive. `sortBy` and `sortOrder` affect the entry order, not the counts.

Each entry includes movie details when the movie is active and the user's current movie rating when one exists. Rewatches of the same movie show the same current rating. Missing or deleted related data appears as `null` without removing the viewing log. Successful log or rating changes refresh the next list response. Other movie-detail changes may take up to five minutes by default (`REDIS_DEFAULT_TTL`) to appear.

Logging Alien three times and Arrival once produces `totalWatches: 4`, `uniqueTitles: 2`, and `totalRewatches: 2`. Each log counts as one viewing, including separate viewings of the same movie on the same day. Different movies with the same title remain distinct.

Only matching entries contribute: if Alien was watched once last year and once this year, filtering to this year produces `totalWatches: 1`, `uniqueTitles: 1`, and `totalRewatches: 0`. Creating, editing, or deleting a log is reflected on the next list request.

An empty list returns:

```json
{
  "logs": [],
  "totalWatches": 0,
  "uniqueTitles": 0,
  "totalRewatches": 0
}
```

## Creating or updating a log with a rating

`POST /v1/logs/` and `PUT /v1/logs/{log_id}` accept an optional top-level `rating` from `1` to `10`. Ratings belong to the user and movie, not to an individual viewing: changing the rating through any log changes the current rating displayed on all of that user's logs for the same movie.

- An integer from `1` to `10` creates or updates the movie rating.
- Omitting `rating`, or sending `"rating": null`, leaves the current rating unchanged.
- Values outside the allowed range return `422 Unprocessable Entity` without changing the log or rating.
- Rating comments and reviews cannot be changed through log endpoints.

The log and rating changes are atomic. If either database write fails, neither change is saved.

## Watchlist removal

Creating a log for a movie in the caller's [watchlist](watchlist.md) removes it from the watchlist in the same transaction, whatever the log's `dateWatched`. The response includes `removedFromWatchlist`: `true` when this log removed a watchlist entry, otherwise `false`. Update responses don't include the field, and deleting a log never puts the movie back in the watchlist.

### Create example

`movieId` is the Cinelog movie UUID. A search result that only has a `movieRef` must be resolved with `POST /v1/movies/resolve` first; creating a log never imports a movie.

```json
{
  "movieId": "6f1c2a9e-4b7d-4c1e-9a55-0d2b8f3e7a10",
  "dateWatched": "2024-01-15",
  "watchedWhere": "cinema",
  "viewingNotes": "Great rewatch",
  "rating": 9
}
```

### Update example

```json
{
  "watchedWhere": "streaming",
  "rating": 10
}
```

`posterPath` in log responses is always the movie's poster. Create requests reject unknown fields with `422`, including `posterPath` and `tmdbId` (even alongside a valid `movieId`). A malformed `movieId` returns `422`; an unknown `movieId`, or one whose movie was removed from the catalog, returns `404 Not Found` with `MOVIE_NOT_FOUND`.

Both endpoints return the log response with `movieRating`. It contains the score applied by that request, or `null` when the request omitted the rating or supplied `null`.

## DELETE `/v1/logs/{log_id}`

Permanently removes a viewing log owned by the authenticated user. Deletion is a **hard delete** — the document is removed from the database and cannot be recovered. After success, the user's cached statistics are invalidated so the next stats read reflects the deletion.

### Request

```
DELETE /v1/logs/{log_id}
Cookie: __Host-access_token=<jwt>; __Host-csrf_token=<csrf>
X-CSRF-Token: <csrf>
```

No request body.

### Responses

| Status | When |
|--------|------|
| `204 No Content` | Log was deleted successfully. Response body is empty. |
| `401 Unauthorized` | No valid `__Host-access_token` cookie. |
| `403 Forbidden` | CSRF validation failed (missing or mismatched `X-CSRF-Token`). |
| `404 Not Found` | No log with `log_id` exists, or the log belongs to a different user. Both cases return the same `LOG_NOT_FOUND` error to avoid leaking existence. |
| `429 Too Many Requests` | Rate limit (20/min) exceeded. See [Rate Limiting](rate-limiting.md). |

### Example — 404 error body

```json
{
  "error_code_name": "LOG_NOT_FOUND",
  "error_code": 404,
  "error_message": "Log not found",
  "error_description": "The requested log entry was not found."
}
```

Log responses identify the movie only by `movieId` (and `movie.id` in the nested movie); `tmdbId` was removed in #225. Saved entries for a removed film keep `movieId` and `posterPath`, while the nested `movie` is `null`.

## See Also

- [Movie Search, Resolution and Details](tmdb-service.md) — resolving search results to `movieId`
- [Movie Ratings API](movie-ratings-api.md)
- [Canonical Movie Identity (technical)](../technical/movie-identity.md)
- [Movie Provider Mappings and Deployment](../technical/movie-provider-mappings.md)
- [Authentication](authentication.md) — cookie and CSRF setup
- [Rate Limiting](rate-limiting.md) — per-endpoint limits and 429 behavior
- [User Statistics API](stats-api.md) — viewing statistics and year filters
- [Watchlist](watchlist.md) — logging a movie removes it from the watchlist
- [Atomic Log and Rating Writes (technical)](../technical/log-rating-writes.md) — transaction and text-preservation behavior
- [Log List Query (technical)](../technical/log-list-query.md) — PostgreSQL joins and response caching
- [Stats Caching (technical)](../technical/stats-caching.md) — how log writes invalidate cached stats
