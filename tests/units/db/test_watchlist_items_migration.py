"""PostgreSQL integration tests for the watchlist-items migration."""

from uuid import UUID

import pytest
from psycopg.errors import CheckViolation, UniqueViolation

from tests.alembic_test_harness import AlembicTestHarness

PREVIOUS_REVISION = "011_add_follow_cooldown_index"
REVISION = "012_create_watchlist_items_table"


def _insert_user(harness: AlembicTestHarness, *, suffix: str) -> UUID:
    with harness.connect() as connection:
        row = connection.execute(
            """
            INSERT INTO users (email, handle, first_name, last_name)
            VALUES (%s, %s, 'Watchlist', 'User')
            RETURNING id
            """,
            (f"watchlist-{suffix}@example.com", f"watchlist-{suffix}"),
        ).fetchone()
    assert row is not None
    return row[0]


def _insert_movie(harness: AlembicTestHarness, *, title: str = "Alien") -> UUID:
    with harness.connect() as connection:
        row = connection.execute("INSERT INTO movies (title) VALUES (%s) RETURNING id", (title,)).fetchone()
    assert row is not None
    return row[0]


def _insert_log(harness: AlembicTestHarness, user_id: UUID, movie_id: UUID) -> UUID:
    with harness.connect() as connection:
        row = connection.execute(
            "INSERT INTO logs (user_id, movie_id, date_watched) VALUES (%s, %s, now()) RETURNING id",
            (user_id, movie_id),
        ).fetchone()
    assert row is not None
    return row[0]


def _insert_item(
    harness: AlembicTestHarness,
    user_id: UUID,
    movie_id: UUID,
    *,
    removed: bool = False,
    removal_reason: str | None = None,
    log_id: UUID | None = None,
) -> UUID:
    with harness.connect() as connection:
        row = connection.execute(
            """
            INSERT INTO watchlist_items (user_id, movie_id, removed_at, removal_reason, log_id)
            VALUES (%s, %s, CASE WHEN %s THEN now() END, %s, %s)
            RETURNING id
            """,
            (user_id, movie_id, removed, removal_reason, log_id),
        ).fetchone()
    assert row is not None
    return row[0]


def _mark_watched(harness: AlembicTestHarness, item_id: UUID, log_id: UUID | None) -> None:
    with harness.connect() as connection:
        connection.execute(
            """
            UPDATE watchlist_items
            SET removed_at = now(), removal_reason = 'watched', log_id = %s
            WHERE id = %s
            """,
            (log_id, item_id),
        )


def test_watchlist_migration_creates_table_columns_and_indexes(alembic_test_harness: AlembicTestHarness):
    alembic_test_harness.upgrade(PREVIOUS_REVISION)
    alembic_test_harness.upgrade(REVISION)

    with alembic_test_harness.connect() as connection:
        columns = {
            row[0]: (row[1], row[2])
            for row in connection.execute(
                """
                SELECT column_name, data_type, is_nullable
                FROM information_schema.columns
                WHERE table_name = 'watchlist_items'
                """
            ).fetchall()
        }
        indexes = {
            row[0]: row[1]
            for row in connection.execute(
                "SELECT indexname, indexdef FROM pg_indexes WHERE tablename = 'watchlist_items'"
            ).fetchall()
        }
        constraints = {
            row[0]
            for row in connection.execute(
                """
                SELECT conname FROM pg_constraint
                WHERE conrelid = 'watchlist_items'::regclass AND contype = 'c'
                """
            ).fetchall()
        }

    assert columns == {
        "id": ("uuid", "NO"),
        "user_id": ("uuid", "NO"),
        "movie_id": ("uuid", "NO"),
        "created_at": ("timestamp with time zone", "NO"),
        "removed_at": ("timestamp with time zone", "YES"),
        "removal_reason": ("text", "YES"),
        "log_id": ("uuid", "YES"),
    }
    assert set(indexes) == {
        "watchlist_items_pkey",
        "uq_watchlist_items_user_movie_active",
        "ix_watchlist_items_user_active_chronology",
    }
    assert "UNIQUE" in indexes["uq_watchlist_items_user_movie_active"]
    assert "WHERE (removed_at IS NULL)" in indexes["uq_watchlist_items_user_movie_active"]
    assert "created_at DESC, id DESC" in indexes["ix_watchlist_items_user_active_chronology"]
    assert "WHERE (removed_at IS NULL)" in indexes["ix_watchlist_items_user_active_chronology"]
    assert constraints == {"ck_watchlist_items_removal_reason", "ck_watchlist_items_removal_state"}


def test_watchlist_migration_enforces_removal_checks(alembic_test_harness: AlembicTestHarness):
    alembic_test_harness.upgrade(REVISION)
    user_id = _insert_user(alembic_test_harness, suffix="checks")
    movie_id = _insert_movie(alembic_test_harness)
    log_id = _insert_log(alembic_test_harness, user_id, movie_id)

    with pytest.raises(CheckViolation):
        _insert_item(alembic_test_harness, user_id, movie_id, removed=True, removal_reason="bored")
    with pytest.raises(CheckViolation):
        _insert_item(alembic_test_harness, user_id, movie_id, removed=True)
    with pytest.raises(CheckViolation):
        _insert_item(alembic_test_harness, user_id, movie_id, removal_reason="watched")
    with pytest.raises(CheckViolation):
        _insert_item(alembic_test_harness, user_id, movie_id, log_id=log_id)

    _insert_item(alembic_test_harness, user_id, movie_id, removed=True, removal_reason="watched", log_id=log_id)
    _insert_item(alembic_test_harness, user_id, movie_id, removed=True, removal_reason="watched")


def test_watchlist_migration_allows_one_active_entry_per_user_movie(alembic_test_harness: AlembicTestHarness):
    alembic_test_harness.upgrade(REVISION)
    user_id = _insert_user(alembic_test_harness, suffix="unique")
    other_user_id = _insert_user(alembic_test_harness, suffix="unique-other")
    movie_id = _insert_movie(alembic_test_harness)
    log_id = _insert_log(alembic_test_harness, user_id, movie_id)

    first_id = _insert_item(alembic_test_harness, user_id, movie_id)
    with pytest.raises(UniqueViolation):
        _insert_item(alembic_test_harness, user_id, movie_id)
    _insert_item(alembic_test_harness, other_user_id, movie_id)

    _mark_watched(alembic_test_harness, first_id, log_id)
    second_id = _insert_item(alembic_test_harness, user_id, movie_id)
    _mark_watched(alembic_test_harness, second_id, None)
    _insert_item(alembic_test_harness, user_id, movie_id)

    with alembic_test_harness.connect() as connection:
        counts = connection.execute(
            """
            SELECT count(*) FILTER (WHERE removed_at IS NULL), count(*) FILTER (WHERE removed_at IS NOT NULL)
            FROM watchlist_items WHERE user_id = %s
            """,
            (user_id,),
        ).fetchone()
    assert counts == (1, 2)


def test_watchlist_migration_foreign_key_actions(alembic_test_harness: AlembicTestHarness):
    alembic_test_harness.upgrade(REVISION)
    user_id = _insert_user(alembic_test_harness, suffix="fk")
    other_user_id = _insert_user(alembic_test_harness, suffix="fk-other")
    movie_id = _insert_movie(alembic_test_harness)
    log_id = _insert_log(alembic_test_harness, user_id, movie_id)
    watched_id = _insert_item(
        alembic_test_harness, user_id, movie_id, removed=True, removal_reason="watched", log_id=log_id
    )
    _insert_item(alembic_test_harness, other_user_id, movie_id)

    with alembic_test_harness.connect() as connection:
        connection.execute("DELETE FROM logs WHERE id = %s", (log_id,))
        row = connection.execute(
            "SELECT removed_at IS NOT NULL, removal_reason, log_id FROM watchlist_items WHERE id = %s",
            (watched_id,),
        ).fetchone()
    assert row == (True, "watched", None)

    with alembic_test_harness.connect() as connection:
        connection.execute("DELETE FROM users WHERE id = %s", (other_user_id,))
        remaining = connection.execute("SELECT user_id FROM watchlist_items").fetchall()
    assert remaining == [(user_id,)]

    with alembic_test_harness.connect() as connection:
        connection.execute("DELETE FROM movies WHERE id = %s", (movie_id,))
        count = connection.execute("SELECT count(*) FROM watchlist_items").fetchone()
    assert count == (0,)


def test_watchlist_migration_downgrades_cleanly(alembic_test_harness: AlembicTestHarness):
    alembic_test_harness.upgrade(REVISION)

    alembic_test_harness.downgrade(PREVIOUS_REVISION)

    with alembic_test_harness.connect() as connection:
        assert connection.execute("SELECT to_regclass('watchlist_items')").fetchone() == (None,)
        indexes = connection.execute(
            "SELECT indexname FROM pg_indexes WHERE indexname LIKE '%%watchlist_items%%'"
        ).fetchall()
    assert indexes == []

    alembic_test_harness.upgrade(REVISION)
