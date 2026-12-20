"""Service dependencies for FastAPI ``Depends(...)``.

Each ``get_*_service`` is wrapped with ``@lru_cache`` so it returns the
same process-wide instance. Endpoints declare ``Depends(get_*_service)``.
Tests can swap a whole service through
``app.dependency_overrides[get_*_service] = ...``.
"""

from functools import lru_cache

from app.dependencies import provider_dependency
from app.dependencies.repository_dependency import (
    get_follow_repository,
    get_log_repository,
    get_movie_rating_repository,
    get_movie_repository,
    get_notification_repository,
    get_stats_repository,
    get_user_repository,
    get_watchlist_repository,
)
from app.services.auth_rate_limit_service import AuthRateLimitService
from app.services.auth_service import AuthService
from app.services.follow_service import FollowService
from app.services.log_service import LogService
from app.services.movie_rating_service import MovieRatingService
from app.services.movie_service import MovieService
from app.services.notification_service import NotificationService
from app.services.stats_service import StatsService
from app.services.user_service import UserService
from app.services.watchlist_service import WatchlistService


@lru_cache
def get_auth_service() -> AuthService:
    return AuthService(get_user_repository())


@lru_cache
def get_auth_rate_limit_service() -> AuthRateLimitService:
    return AuthRateLimitService()


@lru_cache
def get_user_service() -> UserService:
    return UserService(
        user_repository=get_user_repository(),
        follow_repository=get_follow_repository(),
    )


@lru_cache
def get_follow_service() -> FollowService:
    return FollowService(
        user_repository=get_user_repository(),
        follow_repository=get_follow_repository(),
        notification_repository=get_notification_repository(),
    )


@lru_cache
def get_movie_service() -> MovieService:
    return MovieService(get_movie_repository(), provider_dependency.get_movie_provider())


def clear_movie_related_service_dependencies() -> None:
    """Release movie, log, rating and watchlist services holding the closed movie provider."""
    get_log_service.cache_clear()
    get_movie_rating_service.cache_clear()
    get_watchlist_service.cache_clear()
    get_movie_service.cache_clear()


@lru_cache
def get_movie_rating_service() -> MovieRatingService:
    return MovieRatingService(
        movie_rating_repository=get_movie_rating_repository(),
        movie_service=get_movie_service(),
    )


@lru_cache
def get_log_service() -> LogService:
    return LogService(
        log_repository=get_log_repository(),
        movie_service=get_movie_service(),
        user_repository=get_user_repository(),
    )


@lru_cache
def get_notification_service() -> NotificationService:
    return NotificationService(repository=get_notification_repository())


@lru_cache
def get_stats_service() -> StatsService:
    return StatsService(
        stats_repository=get_stats_repository(),
    )


@lru_cache
def get_watchlist_service() -> WatchlistService:
    return WatchlistService(
        watchlist_repository=get_watchlist_repository(),
        movie_service=get_movie_service(),
    )
