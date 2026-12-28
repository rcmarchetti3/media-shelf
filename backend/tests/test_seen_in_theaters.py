"""Marking a movie as seen in theaters, and what that does to its status."""

import asyncio
import uuid
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from app.api.v1.collection.service import create_item, update_item
from app.models.collection_item import CollectionItem
from app.schemas.collection import CollectionItemCreate, CollectionItemUpdate

USER = uuid.uuid4()
WATCHED_ON = datetime(2025, 7, 4, 16, tzinfo=UTC)


class FakeDB:
    def __init__(self, item=None):
        self.item = item

    async def execute(self, query):
        return SimpleNamespace(scalar_one_or_none=lambda: self.item)

    def add(self, item):
        self.item = item

    async def commit(self):
        pass

    async def refresh(self, item):
        pass


def movie(status, **kwargs):
    return CollectionItem(
        id=uuid.uuid4(), user_id=USER, media_type="movie", title="Dune", status=status, **kwargs
    )


def patch(item, **fields):
    return asyncio.run(update_item(FakeDB(item), USER, item.id, CollectionItemUpdate(**fields)))


@pytest.mark.parametrize("status", ["want_to_watch", None])
def test_marking_an_unwatched_movie_also_marks_it_watched(status):
    item = patch(movie(status), seen_in_theaters=True)
    assert item.seen_in_theaters is True
    assert item.status == "watched"
    assert item.finished_at is not None


def test_marking_a_watched_movie_keeps_its_date():
    item = patch(movie("watched", finished_at=WATCHED_ON), seen_in_theaters=True)
    assert (item.status, item.finished_at) == ("watched", WATCHED_ON)


def test_a_status_sent_along_wins():
    item = patch(movie("watched"), seen_in_theaters=True, status="want_to_watch")
    assert item.status == "want_to_watch"


def test_unmarking_leaves_the_status():
    item = patch(movie("watched", seen_in_theaters=True), seen_in_theaters=False)
    assert (item.seen_in_theaters, item.status) == (False, "watched")


def test_other_edits_leave_the_mark():
    assert patch(movie("watched", seen_in_theaters=True), rating=5).seen_in_theaters is True


def test_null_is_refused():
    with pytest.raises(ValidationError):
        CollectionItemUpdate(seen_in_theaters=None)


@pytest.mark.parametrize("sent,expected", [(None, "watched"), ("want_to_watch", "want_to_watch")])
def test_adding_one_seen_in_theaters(sent, expected):
    data = CollectionItemCreate(media_type="movie", title="Dune", status=sent, seen_in_theaters=True)
    item = asyncio.run(create_item(FakeDB(), USER, data))
    assert (item.seen_in_theaters, item.status) == (True, expected)


def test_theater_and_date_are_kept_together():
    item = patch(movie("want_to_watch"), seen_in_theaters=True, theater="  AMC Lincoln Square ", finished_at=WATCHED_ON)
    assert (item.status, item.theater, item.finished_at) == ("watched", "AMC Lincoln Square", WATCHED_ON)


def test_a_blank_theater_clears_it():
    assert patch(movie("watched", theater="AMC"), theater="  ").theater is None


@pytest.mark.parametrize("sent", [WATCHED_ON, None])
def test_adding_one_uses_the_date_sent_even_when_unknown(sent):
    data = CollectionItemCreate(
        media_type="movie", title="Dune", status="watched", seen_in_theaters=True,
        theater="AMC", finished_at=sent,
    )
    item = asyncio.run(create_item(FakeDB(), USER, data))
    assert (item.theater, item.finished_at) == ("AMC", sent)


def test_adding_without_a_date_still_stamps_today():
    data = CollectionItemCreate(media_type="movie", title="Dune", status="watched")
    assert asyncio.run(create_item(FakeDB(), USER, data)).finished_at is not None
