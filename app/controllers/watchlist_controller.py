"""Authenticated, owner-only watchlist endpoints."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response, status

from app.config.rate_limiter import limiter
from app.dependencies.auth_dependency import auth_dependency
from app.dependencies.service_dependency import get_watchlist_service
from app.schemas.watchlist_schemas import (
    WatchlistListRequest,
    WatchlistListResponse,
    WatchlistStatusResponse,
)
from app.services.watchlist_service import WatchlistService

router = APIRouter()


@router.get("", response_model=WatchlistListResponse)
@limiter.limit("60/minute")
async def list_watchlist(
    request: Request,
    response: Response,
    list_request: Annotated[WatchlistListRequest, Query()],
    user_id: UUID = Depends(auth_dependency),
    watchlist_service: WatchlistService = Depends(get_watchlist_service),
) -> WatchlistListResponse:
    """List the caller's active watchlist, newest added first."""

    return await watchlist_service.list_watchlist(user_id, list_request)


@router.get("/{movie_id}", response_model=WatchlistStatusResponse)
@limiter.limit("60/minute")
async def get_watchlist_status(
    movie_id: UUID,
    request: Request,
    response: Response,
    user_id: UUID = Depends(auth_dependency),
    watchlist_service: WatchlistService = Depends(get_watchlist_service),
) -> WatchlistStatusResponse:
    """Report whether a Cinelog movie UUID is in the caller's active watchlist."""

    return await watchlist_service.get_movie_status(user_id, movie_id)


@router.put(
    "/{movie_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
)
@limiter.limit("60/minute")
async def add_to_watchlist(
    movie_id: UUID,
    request: Request,
    response: Response,
    user_id: UUID = Depends(auth_dependency),
    watchlist_service: WatchlistService = Depends(get_watchlist_service),
) -> None:
    """Idempotently add an active catalog movie to the caller's watchlist."""

    await watchlist_service.add_movie(user_id, movie_id)


@router.delete(
    "/{movie_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
)
@limiter.limit("60/minute")
async def remove_from_watchlist(
    movie_id: UUID,
    request: Request,
    response: Response,
    user_id: UUID = Depends(auth_dependency),
    watchlist_service: WatchlistService = Depends(get_watchlist_service),
) -> None:
    """Idempotently remove a movie's active entry from the caller's watchlist."""

    await watchlist_service.remove_movie(user_id, movie_id)
