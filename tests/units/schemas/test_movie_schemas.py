"""Tests for persisted-movie response schemas."""

from uuid import uuid4

from app.schemas.movie_schemas import MovieResponse


def test_movie_response_accepts_any_stored_title_length():
    """Stored titles are uncapped, so a response cap would fail after the data was written."""
    title = "A" * 500

    assert MovieResponse(id=uuid4(), title=title).title == title
