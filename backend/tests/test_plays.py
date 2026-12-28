from app.models import CollectionItem
from app.services.plays import is_owned_vinyl


def _vinyl(status):
    return CollectionItem(media_type="vinyl", title="Kind of Blue", status=status)


def test_owned_when_status_none():
    assert is_owned_vinyl(_vinyl(None)) is True


def test_owned_when_status_owned():
    assert is_owned_vinyl(_vinyl("owned")) is True


def test_wishlist_not_owned():
    assert is_owned_vinyl(_vinyl("wishlist")) is False


def test_book_not_owned_vinyl():
    assert is_owned_vinyl(CollectionItem(media_type="book", title="Dune", status="owned")) is False


def test_item_response_adds_play_stats_for_vinyl():
    import asyncio
    import uuid
    from datetime import UTC, datetime

    from app.services.plays import item_response

    played = datetime(2026, 12, 1, tzinfo=UTC)

    class Row:
        def one(self):
            return played, 3

    class StubDB:
        async def execute(self, _query):
            return Row()

    now = datetime(2026, 12, 11, tzinfo=UTC)
    item = CollectionItem(
        id=uuid.uuid4(), user_id=uuid.uuid4(), media_type="vinyl", title="Kind of Blue",
        metadata_={}, tags=[], is_favorite=False, seen_in_theaters=False, added_at=now, updated_at=now,
    )
    response = asyncio.run(item_response(StubDB(), item))
    assert response.play_count == 3
    assert response.last_played_at == played


def test_letting_go_is_owned_vinyl():
    # Still on the shelf: can be logged as played and shown on the Tuneshine
    assert is_owned_vinyl(_vinyl("letting_go")) is True


def test_suggestable():
    from app.services.plays import suggestable

    assert suggestable(_vinyl(None)) is True
    assert suggestable(_vinyl("owned")) is True
    assert suggestable(_vinyl("letting_go")) is False
