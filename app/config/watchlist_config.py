"""Watchlist-domain configuration.

Owns the watchlist cursor scope so the reusable pagination configuration in
``app/config/cursor_pagination_config.py`` stays free of per-domain constants.

The raw prefix is deliberately private: a scope is only ever obtained through
``watchlist_list_cursor_scope()``, so a watchlist cursor cannot be signed
without its owner binding.
"""

from uuid import UUID

_WATCHLIST_LIST_CURSOR_PREFIX = "watchlist.list"


def watchlist_list_cursor_scope(user_id: UUID) -> str:
    """Return the owner-bound signing scope for watchlist pagination cursors.

    A cursor issued to one user is rejected for every other user rather than
    silently seeking into their watchlist.
    """

    return f"{_WATCHLIST_LIST_CURSOR_PREFIX}:{user_id}"
