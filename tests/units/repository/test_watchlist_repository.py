"""PostgreSQL tests for ``WatchlistRepository`` and the watchlist transaction helpers."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from datetime import UTC, date, datetime, timedelta
from uuid import uuid4

import pytest
import pytest_asyncio
from pytest_postgresql.janitor import DatabaseJanitor
from sqlalchemy import func, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.models.base_model import Base
from app.models.log_model import Log
from app.models.movie_model import Movie
from app.models.movie_provider_mapping_model import MovieProviderMapping
from app.models.notification_model import Notification
from app.models.user_model import User
from app.models.watchlist_item_model import WatchlistItem
from app.repository.log_repository import LogRepository
from app.repository.user_repository import UserRepository
from app.repository.watchlist_repository import WatchlistRepository
from app.repository.watchlist_repository_protocol import WatchlistUserUnavailableError
from app.schemas.log_schemas import LogCreateRequest
from app.types import TimestampUUIDCursor


def _async_url(pg, dbname: str) -> str:
    return f"postgresql+asyncpg://{pg.user}:{pg.password}@{pg.host}:{pg.port}/{dbname}"


@pytest_asyncio.fixture
async def pg_engine(postgresql_proc):
    """Create a fresh database per test and return an async SQLAlchemy engine."""
    dbname = f"cinelog_watchlist_test_{uuid4().hex[:8]}"

    with DatabaseJanitor(
        user=postgresql_proc.user,
        host=postgresql_proc.host,
        port=postgresql_proc.port,
        dbname=dbname,
        version=postgresql_proc.version,
        password=postgresql_proc.password,
    ):
        engine = create_async_engine(_async_url(postgresql_proc, dbname))
        async with engine.begin() as connection:
            await connection.execute(text("CREATE EXTENSION IF NOT EXISTS pgcrypto"))
            await connection.run_sync(Base.metadata.create_all)

        try:
            yield engine
        finally:
            await engine.dispose()


@pytest_asyncio.fixture
async def session_factory(pg_engine):
    return async_sessionmaker(pg_engine, class_=AsyncSession, expire_on_commit=False)


@pytest.fixture
def session_provider(session_factory):
    @asynccontextmanager
    async def _provider():
        async with session_factory() as session:
            yield session

    return _provider


@pytest.fixture
def repository(session_provider) -> WatchlistRepository:
    return WatchlistRepository(session_provider=session_provider)


@pytest_asyncio.fixture
async def seed_session(session_factory):
    async with session_factory() as session:
        yield session


async def _add(seed_session: AsyncSession, *entities) -> None:
    seed_session.add_all(entities)
    await seed_session.commit()
    for entity in entities:
        await seed_session.refresh(entity)


def _user(handle: str) -> User:
    return User(
        email=f"{handle}@example.com",
        handle=handle,
        first_name="Watch",
        last_name="List",
        date_of_birth=date(1990, 1, 1),
    )


def _movie(external_id: str, title: str, **values) -> Movie:
    return Movie(
        providers=[MovieProviderMapping(provider="tmdb", external_id=external_id)],
        title=title,
        **values,
    )


async def _seed(seed_session: AsyncSession) -> tuple[User, User, Movie, Movie]:
    user = _user("watcher")
    other = _user("other")
    movie_a = _movie("550", "Fight Club", release_date=datetime(1999, 10, 15), poster_path="/fc.jpg")
    movie_b = _movie("551", "Alien")
    await _add(seed_session, user, other, movie_a, movie_b)
    return user, other, movie_a, movie_b


async def _rows(seed_session: AsyncSession, user_id) -> list[WatchlistItem]:
    result = await seed_session.execute(
        select(WatchlistItem)
        .where(WatchlistItem.user_id == user_id)
        .order_by(WatchlistItem.created_at)
        .execution_options(populate_existing=True)
    )
    return list(result.scalars().all())


async def _set_created_at(seed_session: AsyncSession, item_id, created_at: datetime) -> None:
    await seed_session.execute(update(WatchlistItem).where(WatchlistItem.id == item_id).values(created_at=created_at))
    await seed_session.commit()


@pytest.mark.asyncio
async def test_add_item_creates_active_entry(repository: WatchlistRepository, seed_session: AsyncSession):
    user, _, movie, _ = await _seed(seed_session)

    created = await repository.add_item(user.id, movie.id)

    assert created is True
    [row] = await _rows(seed_session, user.id)
    assert row.movie_id == movie.id
    assert row.created_at is not None
    assert row.removed_at is None
    assert row.removal_reason is None
    assert row.log_id is None


@pytest.mark.asyncio
async def test_add_item_is_idempotent_and_keeps_original_add_time(
    repository: WatchlistRepository, seed_session: AsyncSession
):
    user, _, movie, _ = await _seed(seed_session)
    await repository.add_item(user.id, movie.id)
    [first] = await _rows(seed_session, user.id)

    created_again = await repository.add_item(user.id, movie.id)

    assert created_again is False
    [row] = await _rows(seed_session, user.id)
    assert row.id == first.id
    assert row.created_at == first.created_at


@pytest.mark.asyncio
async def test_concurrent_adds_create_one_active_entry(repository: WatchlistRepository, seed_session: AsyncSession):
    user, _, movie, _ = await _seed(seed_session)

    results = await asyncio.gather(*(repository.add_item(user.id, movie.id) for _ in range(5)))

    assert sorted(results) == [False, False, False, False, True]
    assert len(await _rows(seed_session, user.id)) == 1


@pytest.mark.asyncio
async def test_remove_active_item_hard_deletes_only_active_entry(
    repository: WatchlistRepository, seed_session: AsyncSession
):
    user, other, movie, _ = await _seed(seed_session)
    seed_session.add(
        WatchlistItem(
            user_id=user.id,
            movie_id=movie.id,
            removed_at=datetime.now(UTC),
            removal_reason="watched",
        )
    )
    await seed_session.commit()
    await repository.add_item(user.id, movie.id)
    await repository.add_item(other.id, movie.id)

    await repository.remove_active_item(user.id, movie.id)
    await repository.remove_active_item(user.id, movie.id)

    [history] = await _rows(seed_session, user.id)
    assert history.removal_reason == "watched"
    assert len(await _rows(seed_session, other.id)) == 1


@pytest.mark.asyncio
async def test_find_active_item_ignores_history_and_other_users(
    repository: WatchlistRepository, seed_session: AsyncSession
):
    user, other, movie, _ = await _seed(seed_session)
    seed_session.add(
        WatchlistItem(user_id=user.id, movie_id=movie.id, removed_at=datetime.now(UTC), removal_reason="watched")
    )
    await seed_session.commit()
    await repository.add_item(other.id, movie.id)

    assert await repository.find_active_item(user.id, movie.id) is None

    await repository.add_item(user.id, movie.id)
    item = await repository.find_active_item(user.id, movie.id)
    assert item is not None
    assert item.removed_at is None


@pytest.mark.asyncio
async def test_list_active_items_pages_newest_first_and_hides_history_and_deleted_movies(
    repository: WatchlistRepository, seed_session: AsyncSession
):
    user, other, movie_a, movie_b = await _seed(seed_session)
    movie_c = _movie("552", "Heat")
    deleted_movie = _movie("553", "Removed", deleted=True)
    await _add(seed_session, movie_c, deleted_movie)
    base = datetime(2026, 12, 1, tzinfo=UTC)
    for offset, movie in enumerate([movie_a, movie_b, movie_c, deleted_movie]):
        await repository.add_item(user.id, movie.id)
        item = await repository.find_active_item(user.id, movie.id)
        assert item is not None
        await _set_created_at(seed_session, item.id, base + timedelta(days=offset))
    seed_session.add(
        WatchlistItem(user_id=user.id, movie_id=movie_a.id, removed_at=datetime.now(UTC), removal_reason="watched")
    )
    await seed_session.commit()
    await repository.add_item(other.id, movie_b.id)

    first_page = await repository.list_active_items(user.id, limit=2, cursor=None)

    assert first_page.has_more is True
    assert [movie.title for _, movie in first_page.items] == ["Heat", "Alien"]
    last_item, _ = first_page.items[-1]

    second_page = await repository.list_active_items(
        user.id,
        limit=2,
        cursor=TimestampUUIDCursor(timestamp=last_item.created_at, id=last_item.id),
    )

    assert second_page.has_more is False
    [(item, movie)] = second_page.items
    assert movie.title == "Fight Club"
    assert movie.poster_path == "/fc.jpg"
    assert item.removed_at is None


@pytest.mark.asyncio
async def test_list_active_items_breaks_timestamp_ties_by_id(
    repository: WatchlistRepository, seed_session: AsyncSession
):
    user, _, movie_a, movie_b = await _seed(seed_session)
    tie = datetime(2026, 12, 1, tzinfo=UTC)
    for movie in (movie_a, movie_b):
        await repository.add_item(user.id, movie.id)
        item = await repository.find_active_item(user.id, movie.id)
        assert item is not None
        await _set_created_at(seed_session, item.id, tie)

    first_page = await repository.list_active_items(user.id, limit=1, cursor=None)
    [(first, _)] = first_page.items
    second_page = await repository.list_active_items(
        user.id, limit=1, cursor=TimestampUUIDCursor(timestamp=first.created_at, id=first.id)
    )
    [(second, _)] = second_page.items

    assert first.id > second.id
    assert {first.movie_id, second.movie_id} == {movie_a.id, movie_b.id}
    assert second_page.has_more is False


@pytest.mark.asyncio
async def test_create_log_marks_active_entry_watched_and_allows_re_add(
    session_provider, repository: WatchlistRepository, seed_session: AsyncSession
):
    user, _, movie, _ = await _seed(seed_session)
    log_repository = LogRepository(session_provider=session_provider)
    await repository.add_item(user.id, movie.id)

    result = await log_repository.create_log(
        user.id, LogCreateRequest(movie_id=movie.id, date_watched=date(2001, 1, 1))
    )

    assert result.removed_from_watchlist is True
    [history] = await _rows(seed_session, user.id)
    assert history.removed_at is not None
    assert history.removal_reason == "watched"
    assert history.log_id == result.log.id
    assert await repository.find_active_item(user.id, movie.id) is None

    second_log = await log_repository.create_log(
        user.id, LogCreateRequest(movie_id=movie.id, date_watched=date(2026, 1, 1))
    )
    assert second_log.removed_from_watchlist is False

    assert await repository.add_item(user.id, movie.id) is True
    rows = await _rows(seed_session, user.id)
    assert len(rows) == 2
    assert sum(row.removed_at is None for row in rows) == 1


@pytest.mark.asyncio
async def test_create_log_leaves_other_movies_and_users_untouched(
    session_provider, repository: WatchlistRepository, seed_session: AsyncSession
):
    user, other, movie_a, movie_b = await _seed(seed_session)
    log_repository = LogRepository(session_provider=session_provider)
    await repository.add_item(user.id, movie_b.id)
    await repository.add_item(other.id, movie_a.id)

    result = await log_repository.create_log(
        user.id, LogCreateRequest(movie_id=movie_a.id, date_watched=date(2026, 1, 1))
    )

    assert result.removed_from_watchlist is False
    assert await repository.find_active_item(user.id, movie_b.id) is not None
    assert await repository.find_active_item(other.id, movie_a.id) is not None


@pytest.mark.asyncio
async def test_failed_log_create_does_not_mark_entry_watched(
    session_provider, repository: WatchlistRepository, seed_session: AsyncSession
):
    user, _, movie, _ = await _seed(seed_session)
    log_repository = LogRepository(session_provider=session_provider)
    await repository.add_item(user.id, movie.id)
    request = LogCreateRequest(movie_id=movie.id, date_watched=date(2026, 1, 1))
    request.rating = 11

    with pytest.raises(Exception):  # noqa: B017 - rating CHECK violation surfaces as IntegrityError
        await log_repository.create_log(user.id, request)

    assert await repository.find_active_item(user.id, movie.id) is not None
    assert await seed_session.scalar(select(func.count()).select_from(Log)) == 0


@pytest.mark.asyncio
async def test_deleting_resolving_log_keeps_entry_watched(
    session_provider, repository: WatchlistRepository, seed_session: AsyncSession
):
    user, _, movie, _ = await _seed(seed_session)
    log_repository = LogRepository(session_provider=session_provider)
    await repository.add_item(user.id, movie.id)
    result = await log_repository.create_log(
        user.id, LogCreateRequest(movie_id=movie.id, date_watched=date(2026, 1, 1))
    )

    await log_repository.delete_log(result.log.id, user.id)

    # Log deletion is a hard delete: the FK sets log_id to NULL and the entry stays watched history.
    [history] = await _rows(seed_session, user.id)
    assert history.removal_reason == "watched"
    assert history.removed_at is not None
    assert history.log_id is None
    assert await repository.find_active_item(user.id, movie.id) is None


@pytest.mark.asyncio
async def test_oblivion_deletion_purges_watchlist_rows(
    session_provider, repository: WatchlistRepository, seed_session: AsyncSession
):
    user, other, movie_a, movie_b = await _seed(seed_session)
    log_repository = LogRepository(session_provider=session_provider)
    await repository.add_item(user.id, movie_a.id)
    await log_repository.create_log(user.id, LogCreateRequest(movie_id=movie_a.id, date_watched=date(2026, 1, 1)))
    await repository.add_item(user.id, movie_b.id)
    await repository.add_item(other.id, movie_a.id)

    deleted = await UserRepository(session_provider=session_provider).delete_user_oblivion(user.id)

    assert deleted is True
    assert await _rows(seed_session, user.id) == []
    assert len(await _rows(seed_session, other.id)) == 1


@pytest.mark.asyncio
async def test_soft_delete_user_keeps_watchlist_rows(
    session_provider, repository: WatchlistRepository, seed_session: AsyncSession
):
    user, _, movie, _ = await _seed(seed_session)
    await repository.add_item(user.id, movie.id)

    assert await UserRepository(session_provider=session_provider).delete_user(user.id) is True

    assert len(await _rows(seed_session, user.id)) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("deletion", ["delete_user", "delete_user_oblivion"])
async def test_add_item_rejects_deleted_user(
    session_provider, repository: WatchlistRepository, seed_session: AsyncSession, deletion: str
):
    user, _, movie, _ = await _seed(seed_session)
    assert await getattr(UserRepository(session_provider=session_provider), deletion)(user.id) is True

    with pytest.raises(WatchlistUserUnavailableError):
        await repository.add_item(user.id, movie.id)

    assert await _rows(seed_session, user.id) == []


@pytest.mark.asyncio
async def test_add_item_rejects_unknown_user(repository: WatchlistRepository, seed_session: AsyncSession):
    _, _, movie, _ = await _seed(seed_session)

    with pytest.raises(WatchlistUserUnavailableError):
        await repository.add_item(uuid4(), movie.id)


def _gated_provider(session_factory, before_commit: asyncio.Event, may_commit: asyncio.Event):
    """Provide sessions that pause right before committing, keeping their locks held."""

    @asynccontextmanager
    async def _provider():
        async with session_factory() as session:
            commit = session.commit

            async def _gated_commit():
                before_commit.set()
                await may_commit.wait()
                await commit()

            session.commit = _gated_commit
            yield session

    return _provider


async def _assert_blocked(task: asyncio.Task) -> None:
    done, _ = await asyncio.wait({task}, timeout=0.3)
    assert not done, "expected the operation to wait for the user row lock"


@pytest.mark.asyncio
async def test_oblivion_purges_an_add_that_was_in_flight(session_factory, session_provider, seed_session: AsyncSession):
    user, _, movie, _ = await _seed(seed_session)
    before_commit, may_commit = asyncio.Event(), asyncio.Event()
    slow_repository = WatchlistRepository(_gated_provider(session_factory, before_commit, may_commit))

    add = asyncio.create_task(slow_repository.add_item(user.id, movie.id))
    await before_commit.wait()
    oblivion = asyncio.create_task(UserRepository(session_provider=session_provider).delete_user_oblivion(user.id))
    await _assert_blocked(oblivion)
    may_commit.set()

    assert await add is True
    assert await oblivion is True
    assert await _rows(seed_session, user.id) == []


@pytest.mark.asyncio
async def test_add_waiting_on_oblivion_is_rejected(
    session_factory, repository: WatchlistRepository, seed_session: AsyncSession
):
    user, _, movie, _ = await _seed(seed_session)
    before_commit, may_commit = asyncio.Event(), asyncio.Event()
    slow_users = UserRepository(_gated_provider(session_factory, before_commit, may_commit))

    oblivion = asyncio.create_task(slow_users.delete_user_oblivion(user.id))
    await before_commit.wait()
    add = asyncio.create_task(repository.add_item(user.id, movie.id))
    await _assert_blocked(add)
    may_commit.set()

    assert await oblivion is True
    with pytest.raises(WatchlistUserUnavailableError):
        await add
    assert await _rows(seed_session, user.id) == []


@pytest.mark.asyncio
async def test_oblivion_purges_notifications_the_user_caused(session_provider, seed_session: AsyncSession):
    user, other, _, _ = await _seed(seed_session)
    third = _user("third")
    await _add(seed_session, third)
    seed_session.add_all(
        Notification(
            recipient_id=other.id,
            actor_id=actor.id,
            type="follow.started",
            title="New follower",
            body=f"{actor.handle} started following you.",
            deleted=deleted,
        )
        for actor, deleted in [(user, False), (user, True), (third, False)]
    )
    await seed_session.commit()

    assert await UserRepository(session_provider=session_provider).delete_user_oblivion(user.id) is True

    bodies = await seed_session.scalars(select(Notification.body).where(Notification.recipient_id == other.id))
    assert list(bodies) == ["third started following you."]
