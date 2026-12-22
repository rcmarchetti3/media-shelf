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
from app.services.external.arr import ArrError, Progress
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


class FakeArr:
    def __init__(self, progress=None, configured=True, error=None):
        self.is_configured, self.progress, self.error, self.calls = configured, progress or {}, error, 0

    async def queue_progress(self):
        self.calls += 1
        if self.error:
            raise self.error
        return self.progress


def _status(items, seerr, sonarr=None, radarr=None):
    data = StatusRequest(item_ids=[i.id for i in items])
    return asyncio.run(download_status(
        data, db=StubDB(items), current_user=Admin(), seerr=seerr,
        sonarr=sonarr or FakeArr(configured=False), radarr=radarr or FakeArr(configured=False),
        fix_ready=(False, "off"),
    ))


def test_status_disabled_when_unconfigured():
    seerr = FakeSeerr(configured=False)
    result = _status([_item()], seerr)
    assert result == {"enabled": False, "states": {}, "progress": {}, "fix_enabled": False}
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


def test_queue_entry_makes_requested_downloading():
    movie, show = _item("movie", external_id="474764"), _item("show", external_id="116799")
    seerr = FakeSeerr(states={"474764": "requested", "116799": "requested"})
    radarr = FakeArr({"474764": Progress(percent=42, stuck=False, timeleft="06:00:00")})
    sonarr = FakeArr({"116799": Progress(percent=10, stuck=False, timeleft=None)})
    result = _status([movie, show], seerr, sonarr=sonarr, radarr=radarr)
    assert result["states"] == {str(movie.id): "downloading", str(show.id): "downloading"}
    assert result["progress"] == {
        str(movie.id): {"percent": 42, "timeleft": "06:00:00"},
        str(show.id): {"percent": 10, "timeleft": None},
    }
    assert radarr.calls == 1 and sonarr.calls == 1


def test_queue_entry_wins_over_partial_available():
    show = _item("show", external_id="1")
    sonarr = FakeArr({"1": Progress(percent=5, stuck=False, timeleft=None)})
    assert _status([show], FakeSeerr(states={"1": "available"}), sonarr=sonarr)["states"] == {
        str(show.id): "downloading"
    }


def test_stuck_queue_entry():
    movie = _item("movie", external_id="10588")
    radarr = FakeArr({"10588": Progress(percent=100, stuck=True, timeleft=None)})
    result = _status([movie], FakeSeerr(states={"10588": "requested"}), radarr=radarr)
    assert result["states"] == {str(movie.id): "stuck"}


def test_movie_queue_does_not_match_show_with_same_tmdb_id():
    show = _item("show", external_id="603")
    radarr = FakeArr({"603": Progress(percent=50, stuck=False, timeleft=None)})
    result = _status([show], FakeSeerr(states={"603": "requested"}), radarr=radarr)
    assert result["states"] == {str(show.id): "requested"}
    assert result["progress"] == {}


def test_arr_failure_keeps_seerr_states():
    movie = _item("movie", external_id="603")
    result = _status([movie], FakeSeerr(states={"603": "requested"}), radarr=FakeArr(error=ArrError("down")))
    assert result["states"] == {str(movie.id): "requested"}
    assert result["progress"] == {}


def test_arr_unconfigured_is_not_called():
    radarr = FakeArr(configured=False)
    _status([_item()], FakeSeerr(), radarr=radarr)
    assert radarr.calls == 0


def test_arr_not_called_when_nothing_eligible():
    radarr = FakeArr()
    _status([_item("vinyl")], FakeSeerr(), radarr=radarr)
    assert radarr.calls == 0


# --- Fix (Claude) endpoints ---

from app.api.v1.downloads.router import apply_stuck_fix, get_stuck_fix, start_stuck_fix  # noqa: E402
from app.services.stuck_fix import jobs as stuck_jobs  # noqa: E402


def _start(item, sonarr=None, radarr=None, claude_ready=True, items=None):
    fix_ready = (True, None) if claude_ready else (False, "Add ANTHROPIC_API_KEY to MediaShelf's .env to use Fix.")
    sonarr = sonarr or FakeArr(configured=False)
    radarr = radarr or FakeArr(configured=False)
    sonarr.kind, radarr.kind = "sonarr", "radarr"
    return asyncio.run(start_stuck_fix(
        item.id, db=StubDB(items or [item]), current_user=Admin(),
        sonarr=sonarr, radarr=radarr, fix_ready=fix_ready,
    ))


def _expect(code, fn):
    with pytest.raises(HTTPException) as exc:
        fn()
    assert exc.value.status_code == code
    return exc.value


def test_status_reports_fix_enabled():
    movie = _item("movie", external_id="1")
    data = StatusRequest(item_ids=[movie.id])
    result = asyncio.run(download_status(
        data, db=StubDB([movie]), current_user=Admin(), seerr=FakeSeerr(),
        sonarr=FakeArr(configured=False), radarr=FakeArr(), fix_ready=(True, None),
    ))
    assert result["fix_enabled"] is True
    off = asyncio.run(download_status(
        data, db=StubDB([movie]), current_user=Admin(), seerr=FakeSeerr(),
        sonarr=FakeArr(configured=False), radarr=FakeArr(), fix_ready=(False, "off"),
    ))
    assert off["fix_enabled"] is False


def test_fix_needs_claude_key():
    movie = _item("movie", external_id="769")
    radarr = FakeArr({"769": Progress(percent=100, stuck=True, timeleft=None)})
    exc = _expect(503, lambda: _start(movie, radarr=radarr, claude_ready=False))
    assert "ANTHROPIC_API_KEY" in exc.detail


def test_fix_needs_the_items_arr():
    _expect(503, lambda: _start(_item("show", external_id="1"), radarr=FakeArr()))


def test_fix_only_for_stuck_items():
    movie = _item("movie", external_id="769")
    radarr = FakeArr({"769": Progress(percent=40, stuck=False, timeleft=None)})
    _expect(409, lambda: _start(movie, radarr=radarr))
    _expect(409, lambda: _start(movie, radarr=FakeArr({})))


def test_fix_rejects_ineligible_and_other_users_items():
    _expect(422, lambda: _start(_item("movie", status="watched", external_id="769"), radarr=FakeArr()))
    _expect(404, lambda: _start(_item(user_id=uuid.uuid4()), radarr=FakeArr()))


def test_fix_arr_unreachable_is_502():
    _expect(502, lambda: _start(_item("movie", external_id="769"), radarr=FakeArr(error=ArrError("down"))))


def test_fix_starts_a_job(monkeypatch):
    movie = _item("movie", external_id="769")
    radarr = FakeArr({"769": Progress(percent=100, stuck=True, timeleft=None)})
    started = {}

    def fake_start(user_id, item, arrs=None, **_):
        started.update(user_id=user_id, item=item, arrs=arrs)
        return "job-1"

    monkeypatch.setattr(stuck_jobs, "start_fix", fake_start)
    assert _start(movie, radarr=radarr) == {"job_id": "job-1"}
    assert started["item"] is movie and set(started["arrs"]) == {"radarr"}


def test_get_and_apply_unknown_job_is_404():
    _expect(404, lambda: asyncio.run(get_stuck_fix("nope", current_user=Admin())))
    _expect(404, lambda: asyncio.run(apply_stuck_fix("nope", current_user=Admin())))


def test_apply_conflict_is_409(monkeypatch):
    def conflict(job_id, user_id):
        raise stuck_jobs.JobConflict("This fix is applied.")

    monkeypatch.setattr(stuck_jobs, "start_apply", conflict)
    _expect(409, lambda: asyncio.run(apply_stuck_fix("j", current_user=Admin())))


def test_documentaries_are_requested_and_tracked_as_movies():
    doc = _item("documentary")
    seerr, radarr = FakeSeerr(), FakeArr({"603": Progress(percent=40, timeleft=None, stuck=False)})
    result = _status([doc], seerr, radarr=radarr)
    assert result["states"] == {str(doc.id): "downloading"}
    assert asyncio.run(request_download(doc.id, StubDB([doc]), Admin(), seerr)) == {"state": "requested"}
