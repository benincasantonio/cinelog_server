"""Watchlist-domain closed enum types.

Types:
    WatchlistRemovalReason — why an entry left the active watchlist while being kept as history
"""

from enum import StrEnum


class WatchlistRemovalReason(StrEnum):
    """Recorded reasons for retaining a removed watchlist entry; additions also require a schema migration."""

    WATCHED = "watched"
