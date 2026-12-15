import asyncio
import uuid
from datetime import UTC, datetime, timedelta

import pytest

from app.models import CollectionItem
from app.services.external.tuneshine import TuneshineError
from app.services.tuneshine_display import (
    MemoryStore,
    clear_due,
    current,
    show_item,
    stop,
)

USER = uuid.uuid4()
NOW = datetime(2026, 12, 15, 20, 0, tzinfo=UTC)


class FakeClient:
    is_configured = True

    def __init__(self, show_error=None, clear_error=None):
        self.shown = []
        self.cleared = []
        self.show_error = show_error
        self.clear_error = clear_error

    async def show(self, webp, metadata):
        if self.show_error:
            raise self.show_error
        self.shown.append((webp, metadata))

    async def clear_if_ours(self, token):
        self.cleared.append(token)
        if self.clear_error:
            raise self.clear_error
        return True


def _item(image_url="https://i.discogs.com/cover.jpg"):
    return CollectionItem(
        id=uuid.uuid4(), user_id=USER, media_type="vinyl", title="Kind of Blue",
        image_url=image_url, metadata_={"artist": "Miles Davis"},
    )


async def _lengths(item):
    return 2400, "musicbrainz"


async def _fetch(url):
    return b"JPEG"


def _convert(data):
    return b"WEBP:" + data


def _show(store, client, item=None, now=NOW):
    return asyncio.run(
        show_item(store, USER, item or _item(), client, now=now, lengths=_lengths, fetch=_fetch, convert=_convert)
    )


def test_show_item_uploads_and_saves_row():
    store, client, item = MemoryStore(), FakeClient(), _item()
    showing = _show(store, client, item)
    assert len(client.shown) == 1
    webp, meta = client.shown[0]
    assert webp == b"WEBP:JPEG"
    assert meta["albumName"] == "Kind of Blue"
    assert meta["artistName"] == "Miles Davis"
    assert meta["serviceName"] == "MediaShelf"
    assert meta["itemId"].startswith("mediashelf-")
    row = store.rows[USER]
    assert row.token == meta["itemId"]
    assert row.item_id == item.id
    assert row.clears_at == NOW + timedelta(minutes=40)
    assert showing.title == "Kind of Blue" and showing.artist == "Miles Davis"
    assert showing.clears_at == row.clears_at
    assert store.commits == 2  # row saved, then its timer set from the looked-up length


def test_show_item_without_cover_saves_nothing():
    store, client = MemoryStore(), FakeClient()
    with pytest.raises(TuneshineError, match="no cover"):
        _show(store, client, _item(image_url=None))
    assert client.shown == [] and store.rows == {}


def test_show_item_device_down_saves_nothing():
    store, client = MemoryStore(), FakeClient(show_error=TuneshineError("Couldn't reach the Tuneshine"))
    with pytest.raises(TuneshineError):
        _show(store, client)
    assert store.rows == {}


def test_second_show_replaces_row():
    store, client = MemoryStore(), FakeClient()
    _show(store, client)
    second = _item()
    _show(store, client, second)
    assert list(store.rows) == [USER]
    assert store.rows[USER].item_id == second.id
    assert store.rows[USER].token == client.shown[1][1]["itemId"]


def test_current_reports_showing():
    store, client = MemoryStore(), FakeClient()
    item = _item()
    store.items[item.id] = item
    _show(store, client, item)
    showing = asyncio.run(current(store, USER))
    assert showing.item_id == item.id and showing.artist == "Miles Davis"
    assert asyncio.run(current(store, uuid.uuid4())) is None


def test_clear_due_device_down_still_drops_row():
    store = MemoryStore()
    _show(store, FakeClient())
    client = FakeClient(clear_error=TuneshineError("down"))
    assert asyncio.run(clear_due(store, client, NOW + timedelta(hours=1))) == 1
    assert store.rows == {}
    assert len(client.cleared) == 1


def test_clear_due_skips_future_rows():
    store, client = MemoryStore(), FakeClient()
    _show(store, client)
    assert asyncio.run(clear_due(store, client, NOW + timedelta(minutes=39))) == 0
    assert USER in store.rows and client.cleared == []


def test_stop_clears_and_drops_row():
    store, client = MemoryStore(), FakeClient()
    _show(store, client)
    token = store.rows[USER].token
    asyncio.run(stop(store, USER, client))
    assert client.cleared == [token] and store.rows == {}


def test_stop_with_other_item_id_does_nothing():
    store, client = MemoryStore(), FakeClient()
    _show(store, client)
    asyncio.run(stop(store, USER, client, item_id=uuid.uuid4()))
    assert USER in store.rows and client.cleared == []


def test_stop_device_down_still_drops_row():
    store = MemoryStore()
    _show(store, FakeClient())
    asyncio.run(stop(store, USER, FakeClient(clear_error=TuneshineError("down"))))
    assert store.rows == {}


# --- review fixes ------------------------------------------------------------


def _slow_fetch(delay):
    async def fetch(url):
        await asyncio.sleep(delay)
        return b"JPEG"

    return fetch


def test_newer_press_wins_when_presses_overlap():
    store, client = MemoryStore(), FakeClient()
    first, second = _item(), _item()

    async def run():
        a = asyncio.create_task(show_item(store, USER, first, client, now=NOW, lengths=_lengths,
                                          fetch=_slow_fetch(0.05), convert=_convert))
        await asyncio.sleep(0.01)
        b = asyncio.create_task(show_item(store, USER, second, client, now=NOW, lengths=_lengths,
                                          fetch=_slow_fetch(0), convert=_convert))
        await asyncio.gather(a, b)

    asyncio.run(run())
    assert store.rows[USER].item_id == second.id
    assert client.shown[-1][1]["itemId"] == store.rows[USER].token


def test_stop_during_a_show_takes_it_down():
    store, client = MemoryStore(), FakeClient()

    async def run():
        a = asyncio.create_task(show_item(store, USER, _item(), client, now=NOW, lengths=_lengths,
                                          fetch=_slow_fetch(0.05), convert=_convert))
        await asyncio.sleep(0.01)
        await stop(store, USER, client)
        await a

    asyncio.run(run())
    assert store.rows == {}
    assert client.cleared == [client.shown[0][1]["itemId"]]


def test_cover_goes_up_before_the_length_lookup():
    store, client = MemoryStore(), FakeClient()
    seen_at_lookup = []

    async def lengths(item):
        seen_at_lookup.append((len(client.shown), USER in store.rows))
        return 2400, "musicbrainz"

    showing = asyncio.run(show_item(store, USER, _item(), client, now=NOW, lengths=lengths,
                                    fetch=_fetch, convert=_convert))
    assert seen_at_lookup == [(1, True)]
    assert store.rows[USER].clears_at == NOW + timedelta(minutes=40)
    assert showing.clears_at == NOW + timedelta(minutes=40)


def test_cached_length_needs_no_lookup():
    store, client = MemoryStore(), FakeClient()
    item = _item()
    item.metadata_ = {"artist": "Miles Davis", "album_seconds": 1800}

    async def lengths(item):
        raise AssertionError("no lookup for a cached length")

    asyncio.run(show_item(store, USER, item, client, now=NOW, lengths=lengths, fetch=_fetch, convert=_convert))
    assert store.rows[USER].clears_at == NOW + timedelta(minutes=30)


def test_late_length_does_not_touch_a_newer_row():
    store, client = MemoryStore(), FakeClient()
    newer = _item()

    async def lengths(item):
        # Someone pressed another (cached) record while this lookup ran
        newer.metadata_ = {"artist": "X", "album_seconds": 1200}
        await show_item(store, USER, newer, client, now=NOW, lengths=_lengths, fetch=_fetch, convert=_convert)
        return 2400, "musicbrainz"

    asyncio.run(show_item(store, USER, _item(), client, now=NOW, lengths=lengths, fetch=_fetch, convert=_convert))
    assert store.rows[USER].item_id == newer.id
    assert store.rows[USER].clears_at == NOW + timedelta(minutes=20)
