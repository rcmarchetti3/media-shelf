import asyncio
import uuid

import pytest
from fastapi import HTTPException

from app.api.v1.digital_copies.router import StatusRequest, copy_status, request_copy
from app.models import CollectionItem
from app.services.external.lidarr import AlbumNotFound, AlbumStatus, LidarrError
from app.services.musicbrainz_album import ALBUM_KEY, MusicBrainzUnavailable

USER = uuid.uuid4()
GROUP = "0228aef5-0a09-369a-b848-349567572fa5"


class Admin:
    id = USER
    role = "admin"


class Scalars:
    def __init__(self, items):
        self.items = items

    def all(self):
        return self.items


class Result:
    def __init__(self, items):
        self.items = items

    def scalars(self):
        return Scalars(self.items)


class StubDB:
    def __init__(self, items):
        self.items, self.commits = items, 0

    async def execute(self, _query):
        return Result(self.items)

    async def get(self, _model, item_id):
        return next((i for i in self.items if i.id == item_id), None)

    async def commit(self):
        self.commits += 1


class FakeLidarr:
    def __init__(self, configured=True, statuses=None, error=None):
        self.is_configured, self.statuses, self.error = configured, statuses or {}, error
        self.requested, self.status_calls = [], []

    async def status(self, mbids):
        self.status_calls.append(mbids)
        if self.error:
            raise self.error
        return {m: self.statuses[m] for m in mbids if m in self.statuses}

    async def request(self, mbid):
        self.requested.append(mbid)
        if self.error:
            raise self.error
        return "requested"


class FakeMB:
    def __init__(self, found=GROUP, busy=False):
        self.found, self.calls, self.busy = found, 0, busy

    async def album_id(self, item):
        self.calls += 1
        if self.busy:
            raise MusicBrainzUnavailable("503")
        if self.found:
            item.metadata_ = {**(item.metadata_ or {}), ALBUM_KEY: self.found}
        return self.found


def _vinyl(status="owned", metadata=None, user_id=USER, media_type="vinyl"):
    return CollectionItem(id=uuid.uuid4(), user_id=user_id, media_type=media_type, status=status,
                          title="Thing", metadata_=metadata or {}, external_id="1")


def _status(items, lidarr):
    return asyncio.run(copy_status(StatusRequest(item_ids=[i.id for i in items]), db=StubDB(items),
                                   current_user=Admin(), lidarr=lidarr))


def test_status_disabled_without_lidarr():
    assert _status([_vinyl()], FakeLidarr(configured=False)) == {"enabled": False, "states": {}, "progress": {}}


def test_status_maps_matched_and_unmatched_records():
    matched, unmatched = _vinyl(metadata={ALBUM_KEY: GROUP}), _vinyl()
    lidarr = FakeLidarr(statuses={GROUP: AlbumStatus("downloading", 40, "00:05:00")})
    result = _status([matched, unmatched], lidarr)
    assert result["states"] == {str(matched.id): "downloading", str(unmatched.id): "none"}
    assert result["progress"] == {str(matched.id): {"percent": 40, "timeleft": "00:05:00"}}
    assert lidarr.status_calls == [[GROUP]]


def test_status_skips_wishlist_other_types_and_other_users():
    items = [_vinyl(status="wishlist"), _vinyl(media_type="movie"), _vinyl(user_id=uuid.uuid4())]
    assert _status(items, FakeLidarr())["states"] == {}


def test_status_unknown_when_lidarr_down():
    item = _vinyl(metadata={ALBUM_KEY: GROUP})
    assert _status([item], FakeLidarr(error=LidarrError("down")))["states"] == {str(item.id): "unknown"}


def _request(item, lidarr, mb=None, db=None):
    db = db or StubDB([item])
    return asyncio.run(request_copy(item.id, db=db, current_user=Admin(), lidarr=lidarr, musicbrainz=mb or FakeMB()))


def test_request_matches_saves_and_sends_to_lidarr():
    item, lidarr, db = _vinyl(), FakeLidarr(), None
    db = StubDB([item])
    assert _request(item, lidarr, db=db) == {"state": "requested", "musicbrainz_album_id": GROUP}
    assert lidarr.requested == [GROUP]
    assert db.commits == 1


def test_request_with_existing_match_does_not_commit():
    item = _vinyl(metadata={ALBUM_KEY: GROUP})
    db = StubDB([item])
    _request(item, FakeLidarr(), db=db)
    assert db.commits == 0


def test_request_when_musicbrainz_busy_is_503():
    with pytest.raises(HTTPException) as exc:
        _request(_vinyl(), FakeLidarr(), mb=FakeMB(busy=True))
    assert exc.value.status_code == 503
    assert "busy" in exc.value.detail


def test_request_unmatched_is_422():
    with pytest.raises(HTTPException) as exc:
        _request(_vinyl(), FakeLidarr(), mb=FakeMB(found=None))
    assert exc.value.status_code == 422
    assert "MusicBrainz" in exc.value.detail


def test_request_refuses_wishlist():
    with pytest.raises(HTTPException) as exc:
        _request(_vinyl(status="wishlist"), FakeLidarr())
    assert exc.value.status_code == 422


def test_request_needs_lidarr():
    mb = FakeMB()
    with pytest.raises(HTTPException) as exc:
        _request(_vinyl(), FakeLidarr(configured=False), mb=mb)
    assert exc.value.status_code == 503
    assert mb.calls == 0


def test_request_passes_lidarr_message_through():
    with pytest.raises(HTTPException) as exc:
        _request(_vinyl(), FakeLidarr(error=AlbumNotFound("metadata service may be down")))
    assert exc.value.status_code == 502
    assert "metadata service" in exc.value.detail
