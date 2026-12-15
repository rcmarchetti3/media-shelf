import asyncio
import uuid
from datetime import UTC, datetime

import pytest
from fastapi import HTTPException

from app.api.v1.plays import router as plays_router
from app.api.v1.tuneshine import router as ts_router
from app.models import CollectionItem, PlayLog, TuneshineDisplay
from app.services.external.tuneshine import TuneshineError
from app.services.tuneshine_display import MemoryStore, Showing

USER = uuid.uuid4()
WHEN = datetime(2026, 12, 15, 21, 0, tzinfo=UTC)


class Me:
    id = USER


class Client:
    def __init__(self, configured=True):
        self.is_configured = configured
        self.cleared = []

    async def clear_if_ours(self, token):
        self.cleared.append(token)
        return True


def _vinyl(status=None, user_id=USER):
    return CollectionItem(
        id=uuid.uuid4(), user_id=user_id, media_type="vinyl", status=status,
        title="Kind of Blue", image_url="https://x/c.jpg", metadata_={"artist": "Miles Davis"},
    )


def _store_with(*items):
    store = MemoryStore()
    for i in items:
        store.items[i.id] = i
    return store


def test_status_off_when_unconfigured():
    result = asyncio.run(ts_router.tuneshine_status(current_user=Me(), store=MemoryStore(), client=Client(False)))
    assert result == {"enabled": False, "showing": None}


def test_status_reports_showing():
    item = _vinyl()
    store = _store_with(item)
    store.rows[USER] = TuneshineDisplay(id=uuid.uuid4(), user_id=USER, item_id=item.id, token="t", clears_at=WHEN)
    result = asyncio.run(ts_router.tuneshine_status(current_user=Me(), store=store, client=Client()))
    assert result["enabled"] is True
    assert result["showing"] == {"item_id": item.id, "title": "Kind of Blue", "artist": "Miles Davis", "clears_at": WHEN}


def _show(item_id, store, client=None):
    return asyncio.run(ts_router.show_on_tuneshine(item_id, current_user=Me(), store=store, client=client or Client()))


def test_show_404_when_off():
    item = _vinyl()
    with pytest.raises(HTTPException) as e:
        _show(item.id, _store_with(item), Client(False))
    assert e.value.status_code == 404


def test_show_404_for_other_users_item():
    item = _vinyl(user_id=uuid.uuid4())
    with pytest.raises(HTTPException) as e:
        _show(item.id, _store_with(item))
    assert e.value.status_code == 404


def test_show_422_for_wishlist_vinyl():
    item = _vinyl(status="wishlist")
    with pytest.raises(HTTPException) as e:
        _show(item.id, _store_with(item))
    assert e.value.status_code == 422


def test_show_maps_device_error_to_502(monkeypatch):
    async def boom(*a, **k):
        raise TuneshineError("Couldn't reach the Tuneshine")

    monkeypatch.setattr(ts_router, "show_item", boom)
    item = _vinyl()
    with pytest.raises(HTTPException) as e:
        _show(item.id, _store_with(item))
    assert e.value.status_code == 502
    assert e.value.detail == "Couldn't reach the Tuneshine"


def test_show_returns_showing(monkeypatch):
    async def fake(store, user_id, item, client):
        return Showing(item_id=item.id, title=item.title, artist="Miles Davis", clears_at=WHEN)

    monkeypatch.setattr(ts_router, "show_item", fake)
    item = _vinyl()
    assert _show(item.id, _store_with(item))["clears_at"] == WHEN


def test_delete_stops():
    item = _vinyl()
    store = _store_with(item)
    store.rows[USER] = TuneshineDisplay(id=uuid.uuid4(), user_id=USER, item_id=item.id, token="t", clears_at=WHEN)
    client = Client()
    asyncio.run(ts_router.stop_tuneshine(current_user=Me(), store=store, client=client))
    assert client.cleared == ["t"] and store.rows == {}


class PlayDB:
    def __init__(self, play):
        self.play, self.deleted = play, []

    async def get(self, _model, _id):
        return self.play

    async def delete(self, obj):
        self.deleted.append(obj)

    async def commit(self):
        pass


def test_undo_play_clears_that_record():
    item = _vinyl()
    play = PlayLog(id=uuid.uuid4(), user_id=USER, item_id=item.id)
    store = _store_with(item)
    store.rows[USER] = TuneshineDisplay(id=uuid.uuid4(), user_id=USER, item_id=item.id, token="t", clears_at=WHEN)
    client = Client()
    asyncio.run(plays_router.undo_play(play.id, db=PlayDB(play), current_user=Me(), store=store, tuneshine=client))
    assert client.cleared == ["t"] and store.rows == {}


def test_undo_play_survives_tuneshine_failure():
    item = _vinyl()
    play = PlayLog(id=uuid.uuid4(), user_id=USER, item_id=item.id)
    db = PlayDB(play)

    class Broken:
        async def get(self, _user):
            raise RuntimeError("db hiccup")

    asyncio.run(plays_router.undo_play(play.id, db=db, current_user=Me(), store=Broken(), tuneshine=Client()))
    assert db.deleted == [play]


def test_remove_play_deletes_it():
    play = PlayLog(id=uuid.uuid4(), user_id=USER, item_id=uuid.uuid4())
    db = PlayDB(play)
    asyncio.run(plays_router.undo_play(play.id, db=db, current_user=Me(), store=MemoryStore(), tuneshine=Client(False)))
    assert db.deleted == [play]


def test_remove_someone_elses_play_is_404():
    play = PlayLog(id=uuid.uuid4(), user_id=uuid.uuid4(), item_id=uuid.uuid4())
    db = PlayDB(play)
    with pytest.raises(HTTPException) as e:
        asyncio.run(plays_router.undo_play(play.id, db=db, current_user=Me(), store=MemoryStore(), tuneshine=Client(False)))
    assert e.value.status_code == 404 and db.deleted == []
