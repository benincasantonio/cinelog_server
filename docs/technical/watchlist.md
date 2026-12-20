# Watchlist — Technical

The watchlist stores a user's active "want to watch" entries and keeps entries resolved by a viewing log as history for future account statistics, such as a year-end wrap. Removing an entry manually leaves no history.

## Persistence

Alembic revision `012_create_watchlist_items_table` creates `watchlist_items` (`WatchlistItem` in `app/models/watchlist_item_model.py`):

| Column | Type | Purpose |
|---|---|---|
| `id` | `uuid` | Entry ID, `gen_random_uuid()` |
| `user_id` | `uuid` | FK `users.id` `ON DELETE CASCADE` |
| `movie_id` | `uuid` | FK `movies.id` `ON DELETE CASCADE` |
| `created_at` | `timestamptz` | Database-owned add time, exposed as `addedAt` |
| `removed_at` | `timestamptz \| null` | When a log marked the entry watched; `NULL` while active |
| `removal_reason` | `text \| null` | `WatchlistRemovalReason`; currently only `watched` |
| `log_id` | `uuid \| null` | FK `logs.id` `ON DELETE SET NULL`; the log that resolved the entry |

`WatchlistItem` inherits `Base`, not `BaseEntity`: its lifecycle is removal state plus hard delete, not `deleted`/`deleted_at` soft deletion.

Constraints and indexes:

| Name | Definition | Purpose |
|---|---|---|
| `ck_watchlist_items_removal_reason` | `removal_reason IN ('watched')` | Closed reason set; a new reason needs a migration |
| `ck_watchlist_items_removal_state` | Active rows have no removal fields; removed rows have `removed_at` and `removal_reason` | Consistent state |
| `uq_watchlist_items_user_movie_active` | Unique `(user_id, movie_id) WHERE removed_at IS NULL` | One active entry per movie; unlimited history rows |
| `ix_watchlist_items_user_active_chronology` | `(user_id, created_at DESC, id DESC) WHERE removed_at IS NULL` | Seek pagination |

## Lifecycle

| Event | Effect |
|---|---|
| `PUT /v1/watchlist/{movieId}` | `INSERT … ON CONFLICT DO NOTHING` against the partial unique index. Duplicate and concurrent adds keep one row and its original `created_at`. A missing or deleted user is rejected with `404 USER_NOT_FOUND`. |
| `DELETE /v1/watchlist/{movieId}` | Hard-deletes the active row only. History rows are never manually removed. |
| `POST /v1/logs/` | Updates the active row to `removed_at = now()`, `removal_reason = 'watched'`, `log_id = <new log>` |
| Log deleted | Log deletion is a hard delete; the FK sets `log_id` to `NULL`. The entry stays watched history and is not reopened. |
| Movie soft-deleted | Rows stay. The list joins `Movie.active()` and the status endpoint 404s, so they are hidden. |
| User soft-deleted (`delete_user`) | Rows stay, like logs. |
| Account oblivion (`delete_user_oblivion`) | `execute_watchlist_purge()` hard-deletes every row, history included, in the same transaction as the PII overwrite. |
| User or movie hard-deleted | Rows cascade. |

For statistics, an add-to-watch interval is `created_at → removed_at` on rows with `removal_reason = 'watched'`. `log_id` gives the viewing's `date_watched`; a `NULL` `log_id` on a watched row means the resolving log was deleted.

### Adds and account deletion

Access tokens outlive account deletion, so `add_item()` checks that the user is active in the same transaction as the insert, holding a `FOR SHARE` lock on the user row. `delete_user_oblivion()` takes `FOR UPDATE` on that row before purging. An add therefore either commits first and is purged, or waits and is rejected; it cannot leave a row behind the purge.

## Log integration

`LogRepository.create_log()` adds the log, runs the optional rating upsert, flushes to obtain the log ID, then calls `execute_watchlist_mark_watched()`. All of it commits once. The helper never commits, mirroring `execute_movie_rating_upsert()`, so a failed log write never marks an entry watched. `create_log()` returns `LogCreateResult(log, removed_from_watchlist)`, and `LogService` maps the flag to the additive `removedFromWatchlist` response field. Only `LogCreateResponse` carries the flag; it extends `LogResponse`, which log updates return unchanged. See [Atomic Log and Rating Writes](log-rating-writes.md).

Any new log resolves the active entry, including a backfilled `date_watched` earlier than the add time. Log updates can't change the movie, so they never touch the watchlist.

## Layers

| Layer | Component |
|---|---|
| Controller | `app/controllers/watchlist_controller.py`, mounted at `/v1/watchlist`; every route `60/minute` |
| Service | `WatchlistService` — active-movie guard via `MovieService.get_active_movie()`, response mapping, cursors |
| Repository | `WatchlistRepositoryProtocol` / `WatchlistRepository`; module-level `execute_watchlist_mark_watched()` and `execute_watchlist_purge()` take a caller-owned session |
| Schemas | `app/schemas/watchlist_schemas.py` — strict (`extra="forbid"`) request/response models |
| Config | `app/config/watchlist_config.py` — `watchlist_list_cursor_scope(user_id)` |
| DI | `get_watchlist_repository()`, `get_watchlist_service()`; the service is cleared by `clear_movie_related_service_dependencies()` because it holds `MovieService` |

`DELETE` doesn't look the movie up, so removal stays idempotent even for unknown or soft-deleted movies.

## Pagination

The list uses the shared timestamp-and-UUID seek cursor (`encode_timestamp_uuid_cursor()`): the last row's `(created_at, id)`, ordered `created_at DESC, id DESC`. The cursor is signed with `CURSOR_PAGINATION_HMAC_SECRET` under scope `watchlist.list:{user_id}`, so another user's cursor fails verification and returns `422 INVALID_PAGINATION_CURSOR`. The repository fetches `limit + 1` rows, joined to `movies` in one query (no N+1), to compute `has_more`. `created_at` is written by PostgreSQL (`now()`) so ordering is consistent across API instances.

## Testing

| Area | Tests |
|---|---|
| Migration | `tests/units/db/test_watchlist_items_migration.py` |
| Repository and log/oblivion integration (real PostgreSQL) | `tests/units/repository/test_watchlist_repository.py` |
| Service | `tests/units/services/test_watchlist_service.py` |
| Controller and rate limits | `tests/units/controllers/test_watchlist_controller.py` |
| Schemas | `tests/units/schemas/test_watchlist_schemas.py` |
| End to end | `tests/e2e/test_watchlist_e2e.py` |

## See Also

- [Watchlist](../functional/watchlist.md)
- [Atomic Log and Rating Writes](log-rating-writes.md)
- [Canonical Movie Identity](movie-identity.md)
- [Following — Technical](following.md) — the other user-owned edge-style table
