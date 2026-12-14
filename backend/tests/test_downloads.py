import asyncio
import uuid

import pytest
from fastapi import HTTPException

from app.api.v1.downloads.router import (
    StatusRequest,
    download_status,
    request_download,
    router,
)
from app.dependencies import require_admin
from app.models import CollectionItem
from app.services.external.seerr import SeerrError

USER = uuid.uuid4()


class FakeSeerr:
    def __init__(self, configured=True, states=None, error=None):
        self.is_configured = configured
        self.states = states or {}
        self.error = error
        self.lookups = []
        self.requests = []

    async def get_state(self, media_type, tmdb_id):
        self.lookups.append((media_type, tmdb_id))
        if self.error:
            raise self.error
        return self.states.get(tmdb_id, "none")

    async def request(self, media_type, tmdb_id):
        self.requests.append((media_type, tmdb_id))
        if self.error:
            raise self.error
        return "requested"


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
    """execute() returns the given items; get() looks one up by id."""

    def __init__(self, items):
        self.items = items

    async def execute(self, _query):
        return Result(self.items)

    async def get(self, _model, item_id):
        return next((i for i in self.items if i.id == item_id), None)


class Admin:
    id = USER
    role = "admin"


def _item(media_type="movie", status="want_to_watch", external_id="603", user_id=USER):
    return CollectionItem(
        id=uuid.uuid4(), user_id=user_id, media_type=media_type, status=status,
        external_id=external_id, title="Thing",
    )


def _status(items, seerr):
    data = StatusRequest(item_ids=[i.id for i in items])
    return asyncio.run(download_status(data, db=StubDB(items), current_user=Admin(), seerr=seerr))


def test_status_disabled_when_unconfigured():
    seerr = FakeSeerr(configured=False)
    result = _status([_item()], seerr)
    assert result == {"enabled": False, "states": {}}
    assert seerr.lookups == []


def test_status_maps_items():
    movie, show = _item("movie", external_id="603"), _item("show", external_id="1399")
    seerr = FakeSeerr(states={"603": "available", "1399": "none"})
    result = _status([movie, show], seerr)
    assert result["enabled"] is True
    assert result["states"] == {str(movie.id): "available", str(show.id): "none"}
    assert sorted(seerr.lookups) == [("movie", "603"), ("show", "1399")]


def test_status_unavailable_without_external_id():
    item = _item(external_id=None)
    seerr = FakeSeerr()
    assert _status([item], seerr)["states"] == {str(item.id): "unavailable"}
    assert seerr.lookups == []


def test_status_unknown_when_seerr_errors():
    item = _item()
    assert _status([item], FakeSeerr(error=SeerrError("down")))["states"] == {str(item.id): "unknown"}


def test_status_skips_non_eligible():
    vinyl, watched, others = _item("vinyl"), _item(status="watched"), _item(user_id=uuid.uuid4())
    seerr = FakeSeerr()
    assert _status([vinyl, watched, others], seerr)["states"] == {}
    assert seerr.lookups == []


def test_status_rejects_more_than_100_ids():
    with pytest.raises(ValueError):
        StatusRequest(item_ids=[uuid.uuid4() for _ in range(101)])


def _request(item, seerr, items=None):
    return asyncio.run(
        request_download(item.id, db=StubDB(items or [item]), current_user=Admin(), seerr=seerr)
    )


def test_request_happy_path():
    seerr = FakeSeerr()
    assert _request(_item(), seerr) == {"state": "requested"}
    assert seerr.requests == [("movie", "603")]


def _expect_status(code, item, seerr, items=None):
    with pytest.raises(HTTPException) as exc:
        _request(item, seerr, items)
    assert exc.value.status_code == code
    return exc.value


def test_request_missing_item_is_404():
    _expect_status(404, _item(), FakeSeerr(), items=[_item()])


def test_request_other_users_item_is_404():
    _expect_status(404, _item(user_id=uuid.uuid4()), FakeSeerr())


def test_request_rejects_watched_item():
    seerr = FakeSeerr()
    _expect_status(422, _item(status="watched"), seerr)
    assert seerr.requests == []


def test_request_rejects_missing_external_id():
    _expect_status(422, _item(external_id=None), FakeSeerr())


def test_request_unconfigured_is_503():
    _expect_status(503, _item(), FakeSeerr(configured=False))


def test_request_seerr_error_is_502():
    exc = _expect_status(502, _item(), FakeSeerr(error=SeerrError("down")))
    assert exc.detail == "Couldn't reach Seerr"


def test_member_forbidden():
    for route in router.routes:
        calls = [d.call for d in route.dependant.dependencies]
        assert require_admin in calls, route.path
    from app.models.user import User

    with pytest.raises(HTTPException) as exc:
        asyncio.run(require_admin(User(role="member")))
    assert exc.value.status_code == 403
