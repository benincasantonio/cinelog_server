"""Watchlist request and response schemas."""

from datetime import date, datetime
from uuid import UUID

from pydantic import ConfigDict, Field

from app.schemas.base_schemas import BaseSchema

MAX_WATCHLIST_CURSOR_LENGTH = 512


class StrictWatchlistSchema(BaseSchema):
    """Base schema for closed watchlist contracts."""

    model_config = ConfigDict(extra="forbid")


class WatchlistListRequest(StrictWatchlistSchema):
    """Validated watchlist list query parameters."""

    limit: int = Field(default=20, ge=1, le=100, description="Maximum number of entries to return")
    cursor: str | None = Field(
        default=None,
        max_length=MAX_WATCHLIST_CURSOR_LENGTH,
        description="Opaque cursor from a previous page's nextCursor",
    )


class WatchlistItemResponse(StrictWatchlistSchema):
    """One active watchlist entry with the movie fields needed to render it."""

    movie_id: UUID = Field(..., description="Cinelog movie UUID")
    title: str = Field(..., description="Title of the movie")
    poster_path: str | None = Field(None, description="Path to the movie poster image")
    release_date: date | None = Field(None, description="Release date of the movie")
    added_at: datetime = Field(..., description="When the movie was added to the watchlist")


class WatchlistListResponse(StrictWatchlistSchema):
    """Cursor-paginated active watchlist, newest added first."""

    items: list[WatchlistItemResponse]
    next_cursor: str | None = Field(..., description="Cursor for the next page, or null on the last page")


class WatchlistStatusResponse(StrictWatchlistSchema):
    """Whether a movie is in the caller's active watchlist."""

    movie_id: UUID = Field(..., description="Cinelog movie UUID")
    in_watchlist: bool = Field(..., description="Whether the movie has an active watchlist entry")
    added_at: datetime | None = Field(None, description="When the active entry was added, if any")
