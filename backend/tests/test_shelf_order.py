"""Items leaving Up Next go to the front of the shelf, not to the day they were wishlisted."""

import asyncio
import uuid

import pytest
from sqlalchemy.dialects import postgresql

from app.api.v1.collection.service import get_items
from app.models.collection_item import CollectionItem
from app.services.plays import WANT_STATUSES, apply_shelved_transition

EARLIER = object()


def moved(old, new):
    item = CollectionItem(title="x", media_type="movie", status=new)
    # Not a real date: only whether it was kept, cleared or replaced matters
    item.__dict__["shelved_at"] = EARLIER
    apply_shelved_transition(item, old)
    return item.shelved_at


@pytest.mark.parametrize("old", WANT_STATUSES)
@pytest.mark.parametrize("new", ["watched", "watching", "owned", "dropped", None])
def test_leaving_up_next_stamps_it(old, new):
    assert str(moved(old, new)) == "now()"


@pytest.mark.parametrize("old,new", [("watching", "completed"), ("watched", "watched"), (None, "owned")])
def test_changes_within_the_collection_keep_its_place(old, new):
    assert moved(old, new) is EARLIER


@pytest.mark.parametrize("old", ["watched", "wishlist", None])
def test_going_back_to_up_next_clears_it(old):
    assert moved(old, "want_to_watch") is None


class _Result:
    def scalars(self):
        return self

    def all(self):
        return []

    def scalar(self):
        return 0


class CapturingDB:
    def __init__(self):
        self.sql = []

    async def execute(self, query):
        self.sql.append(str(query.compile(dialect=postgresql.dialect())))
        return _Result()


@pytest.mark.parametrize("sort_by,order,expected", [
    ("added_at", "desc", "coalesce(collection_items.shelved_at, collection_items.added_at) DESC"),
    ("added_at", "asc", "coalesce(collection_items.shelved_at, collection_items.added_at) ASC"),
    ("title", "asc", "collection_items.title ASC"),
    ("finished_at", "desc", "collection_items.finished_at DESC"),
    ("finished_at", "asc", "collection_items.finished_at ASC"),
])
def test_sort(sort_by, order, expected):
    db = CapturingDB()
    asyncio.run(get_items(db, uuid.uuid4(), sort_by=sort_by, sort_order=order))
    assert f"ORDER BY {expected} NULLS LAST, collection_items.id" in db.sql[0]


def test_seen_in_theaters_narrows_the_page_and_the_count():
    db = CapturingDB()
    asyncio.run(get_items(db, uuid.uuid4(), seen_in_theaters=True))
    assert len(db.sql) == 2
    assert all("collection_items.seen_in_theaters =" in sql or "seen_in_theaters IS true" in sql for sql in db.sql)
