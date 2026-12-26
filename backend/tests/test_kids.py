import asyncio
import json
import uuid
from datetime import UTC, datetime

import httpx
import pytest
from fastapi import HTTPException
from sqlalchemy.exc import IntegrityError

from app.api.v1.downloads.router import start_stuck_fix
from app.api.v1.kids import router as kids_api
from app.config import settings
from app.models import CollectionItem, KidsItem
from app.services import kids
from app.services.external.arr import ArrClient, ArrError, LibraryEntry, Progress
from app.services.external.seerr import RootFolder, SeerrClient, SeerrDuplicate, SeerrError
from app.services.stuck_fix import jobs as stuck_jobs


class Admin:
    id = uuid.uuid4()
    role = "admin"
    preferences = None


@pytest.fixture(autouse=True)
def shelf(monkeypatch):
    monkeypatch.setattr(settings, "KIDS_SHELF_NAME", "Sam")
    monkeypatch.setattr(settings, "KIDS_TV_FOLDER", "sam-tv")
    monkeypatch.setattr(settings, "KIDS_MOVIE_FOLDER", "/media2/sam-movies")


class FakeSeerr:
    def __init__(self, folder=RootFolder(0, "/data/sam-tv"), error=None, configured=True):
        self.folder, self.error, self.is_configured = folder, error, configured
        self.requests = []

    async def find_folder(self, _media_type, _wanted):
        return self.folder

    async def request_into(self, media_type, tmdb_id, folder):
        if self.error:
            raise self.error
        self.requests.append((media_type, tmdb_id, folder.path))


class FakeArr:
    def __init__(self, library=None, queue=None, error=None, kind="sonarr", configured=True):
        self._library, self._queue, self.error = library or {}, queue or {}, error
        self.kind, self.is_configured = kind, configured

    async def library(self):
        if self.error:
            raise self.error
        return self._library

    async def queue_progress(self):
        return self._queue


def _ask(seerr, arr, media_type="show"):
    return asyncio.run(kids.request_download(media_type, "82728", seerr, arr))


# --- Which folder ---


@pytest.mark.parametrize("path,wanted,expected", [
    ("/data/sam-tv/Bluey", "sam-tv", True),
    ("/data/sam-tv/Bluey/", "/data/sam-tv/", True),
    ("/media2/sam-tv/Bluey", "/data/sam-tv", False),
    ("/data/tv/Bluey", "sam-tv", False),
    ("/data/not-sam-tv/Bluey", "sam-tv", False),
    ("/data/tv/sam-tv", "sam-tv", False),  # A show that happens to have that name
    ("/data/tv/Bluey", "", False),
])
def test_in_folder(path, wanted, expected):
    assert kids.in_folder(path, wanted) is expected


def test_new_title_goes_to_the_childs_folder():
    seerr = FakeSeerr()
    assert _ask(seerr, FakeArr()) == "requested"
    assert seerr.requests == [("show", "82728", "/data/sam-tv")]


def test_title_in_the_main_library_is_not_requested_again():
    seerr = FakeSeerr()
    assert _ask(seerr, FakeArr({"82728": LibraryEntry("/data/tv/Bluey", True)})) == "elsewhere"
    assert seerr.requests == []


def test_title_already_downloaded_for_the_child():
    seerr = FakeSeerr()
    assert _ask(seerr, FakeArr({"82728": LibraryEntry("/data/sam-tv/Bluey", True)})) == "available"
    assert seerr.requests == []


@pytest.mark.parametrize("seerr,arr,message", [
    (FakeSeerr(folder=None), FakeArr(), "no folder called"),
    (FakeSeerr(error=SeerrDuplicate("dup")), FakeArr(), "already has a request"),
    (FakeSeerr(error=SeerrError("down")), FakeArr(), "Couldn't reach Seerr"),
    (FakeSeerr(), FakeArr(error=ArrError("down")), "Couldn't reach Sonarr"),
    (FakeSeerr(configured=False), FakeArr(), "need Seerr"),
    (FakeSeerr(), FakeArr(configured=False), "need Seerr"),
])
def test_never_requests_without_the_childs_folder(seerr, arr, message):
    with pytest.raises(kids.KidsDownloadError, match=message):
        _ask(seerr, arr)
    assert seerr.requests == []


def test_no_folder_setting_means_no_request(monkeypatch):
    monkeypatch.setattr(settings, "KIDS_TV_FOLDER", "")
    seerr = FakeSeerr()
    with pytest.raises(kids.KidsDownloadError):
        _ask(seerr, FakeArr())
    assert seerr.requests == []


def test_duplicate_is_fine_when_its_already_headed_to_the_right_folder():
    arr = FakeArr({"82728": LibraryEntry("/data/sam-tv/Bluey", False)})
    assert _ask(FakeSeerr(error=SeerrDuplicate("dup")), arr) == "requested"


# --- Clients ---


def _seerr(replies):
    seen = []

    def handler(request):
        seen.append(request)
        status, body = replies[(request.method, request.url.path)]
        return httpx.Response(status, json=body)

    return SeerrClient(url="http://seerr", api_key="k", transport=httpx.MockTransport(handler)), seen


def test_find_folder_uses_the_default_server_and_the_roomiest_match():
    client, _ = _seerr({
        ("GET", "/api/v1/service/sonarr"): (200, [
            {"id": 0, "is4k": True, "isDefault": True}, {"id": 1, "is4k": False, "isDefault": False},
            {"id": 2, "is4k": False, "isDefault": True},
        ]),
        ("GET", "/api/v1/service/sonarr/2"): (200, {"rootFolders": [
            {"path": "/data/tv", "freeSpace": 900}, {"path": "/data/sam-tv", "freeSpace": 10},
            {"path": "/media2/sam-tv", "freeSpace": 20},
        ]}),
    })
    assert asyncio.run(client.find_folder("show", "sam-tv")) == RootFolder(2, "/media2/sam-tv")
    assert asyncio.run(client.find_folder("show", "/data/sam-tv")) == RootFolder(2, "/data/sam-tv")
    assert asyncio.run(client.find_folder("show", "nope")) is None


def test_request_into_sends_the_folder_and_server():
    client, seen = _seerr({("POST", "/api/v1/request"): (201, {"id": 1})})
    asyncio.run(client.request_into("show", "82728", RootFolder(0, "/data/sam-tv")))
    assert json.loads(seen[0].content) == {
        "mediaType": "tv", "mediaId": 82728, "serverId": 0, "rootFolder": "/data/sam-tv", "seasons": "all",
    }


@pytest.mark.parametrize("status,error", [(409, SeerrDuplicate), (202, SeerrDuplicate), (500, SeerrError)])
def test_request_into_only_counts_a_new_request(status, error):
    client, _ = _seerr({("POST", "/api/v1/request"): (status, {})})
    with pytest.raises(error):
        asyncio.run(client.request_into("movie", "1", RootFolder(0, "/x")))


def test_library_reads_series_and_movies():
    def handler(request):
        if request.url.path == "/api/v3/series":
            return httpx.Response(200, json=[
                {"tmdbId": 1, "path": "/data/tv/A", "statistics": {"episodeFileCount": 3}},
                {"tmdbId": 2, "path": "/data/tv/B", "statistics": {"episodeFileCount": 0}},
                {"tmdbId": 0, "path": "/data/tv/C"},
            ])
        return httpx.Response(200, json=[{"tmdbId": 9, "path": "/m/D", "hasFile": True}])

    def client(kind):
        return ArrClient(url="http://arr", api_key="k", kind=kind, transport=httpx.MockTransport(handler))

    assert asyncio.run(client("sonarr").library()) == {
        "1": LibraryEntry("/data/tv/A", True), "2": LibraryEntry("/data/tv/B", False),
    }
    assert asyncio.run(client("radarr").library()) == {"9": LibraryEntry("/m/D", True)}


# --- Routes ---


class StubDB:
    def __init__(self, items=(), duplicate=False):
        self.items, self.duplicate = list(items), duplicate

    def add(self, item):
        item.id, item.added_at = uuid.uuid4(), datetime.now(UTC)
        self.items.append(item)

    async def commit(self):
        if self.duplicate:
            raise IntegrityError("insert", {}, Exception("duplicate"))

    async def rollback(self):
        self.items.pop()

    async def refresh(self, _item):
        pass

    async def get(self, model, item_id):
        return next((i for i in self.items if isinstance(i, model) and i.id == item_id), None)

    async def execute(self, _query):
        items = [i for i in self.items if i.media_type in kids.DOWNLOADABLE_TYPES]

        class Result:
            def scalars(self):
                return self

            def all(self):
                return items

        return Result()


def _kid(media_type="show", external_id="82728"):
    return KidsItem(id=uuid.uuid4(), media_type=media_type, external_id=external_id, title="Bluey")


def _add(db, seerr, media_type="show"):
    data = kids_api.KidsItemCreate(media_type=media_type, external_id="82728", title="Bluey")
    return asyncio.run(kids_api.add_item(
        data, db=db, current_user=Admin(), seerr=seerr, sonarr=FakeArr(), radarr=FakeArr(kind="radarr"),
    ))


def test_add_downloads_by_itself():
    db, seerr = StubDB(), FakeSeerr()
    reply = _add(db, seerr)
    assert (reply.state, reply.error) == ("requested", None)
    assert len(db.items) == len(seerr.requests) == 1


def test_a_failed_download_still_keeps_the_title():
    db = StubDB()
    reply = _add(db, FakeSeerr(error=SeerrError("down")))
    assert (reply.state, reply.error) == ("none", "Couldn't reach Seerr")
    assert len(db.items) == 1


def test_books_go_on_the_shelf_without_a_download():
    db, seerr = StubDB(), FakeSeerr()
    assert _add(db, seerr, "book").state is None
    assert len(db.items) == 1 and seerr.requests == []


def test_adding_twice_is_refused_and_downloads_nothing():
    seerr = FakeSeerr()
    with pytest.raises(HTTPException) as caught:
        _add(StubDB(duplicate=True), seerr)
    assert caught.value.status_code == 409 and seerr.requests == []


def _status(items, sonarr, radarr=None):
    return asyncio.run(kids_api.download_status(
        db=StubDB(items), _=Admin(), seerr=FakeSeerr(), sonarr=sonarr,
        radarr=radarr or FakeArr(kind="radarr"), fix_ready=(True, None),
    ))


def test_status_covers_every_state():
    ids = ["1", "2", "3", "4", "5", "6"]
    items = [_kid(external_id=i) for i in ids]
    inside, outside = "/data/sam-tv/X", "/data/tv/X"
    sonarr = FakeArr(
        {"1": LibraryEntry(inside, True), "2": LibraryEntry(inside, False), "3": LibraryEntry(inside, False),
         "4": LibraryEntry(inside, False), "5": LibraryEntry(outside, True)},
        {"3": Progress(40, False, "01:00:00"), "4": Progress(100, True, None), "5": Progress(10, False, None)},
    )
    reply = _status(items, sonarr)
    assert [reply["states"][str(i.id)] for i in items] == [
        "available", "requested", "downloading", "stuck", "elsewhere", "none",
    ]
    assert set(reply["progress"]) == {str(items[2].id), str(items[3].id)}


def test_status_is_unknown_when_only_that_service_is_down():
    show, movie = _kid(), _kid("movie", "9")
    radarr = FakeArr({"9": LibraryEntry("/media2/sam-movies/Up (2009)", True)}, kind="radarr")
    reply = _status([show, movie], FakeArr(error=ArrError("down")), radarr)
    assert reply["states"] == {str(show.id): "unknown", str(movie.id): "available"}


def test_section_is_hidden_without_folders_and_from_members(monkeypatch):
    class Member:
        role = "member"

    assert asyncio.run(kids_api.kids_shelf(current_user=Admin())).name == "Sam"
    assert asyncio.run(kids_api.kids_shelf(current_user=Member())).enabled is False
    monkeypatch.setattr(settings, "KIDS_SHELF_NAME", "")
    assert asyncio.run(kids_api.kids_shelf(current_user=Admin())).name == "Kids"
    monkeypatch.setattr(settings, "KIDS_TV_FOLDER", "")
    monkeypatch.setattr(settings, "KIDS_MOVIE_FOLDER", "")
    assert asyncio.run(kids_api.kids_shelf(current_user=Admin())).enabled is False
    with pytest.raises(HTTPException):
        kids_api.require_kids_shelf(current_user=Admin())


def test_naming_the_shelf_keeps_other_preferences_and_blank_resets():
    admin = Admin()
    admin.preferences = {"watch_picks": 1}

    def rename(name):
        data = kids_api.KidsName(name=name)
        return asyncio.run(kids_api.rename_shelf(data, db=StubDB(), current_user=admin)).name

    assert rename("  Ana & Leo ") == "Ana & Leo"
    assert admin.preferences == {"watch_picks": 1, "kids_shelf_name": "Ana & Leo"}
    assert rename(" ") == "Sam"  # The server's starting name


def test_fix_works_on_the_childs_titles(monkeypatch):
    item = _kid()
    monkeypatch.setattr(stuck_jobs, "start_fix", lambda _user, fixed, arrs: fixed.title)
    sonarr = FakeArr(queue={"82728": Progress(100, True, None)})
    reply = asyncio.run(start_stuck_fix(
        item.id, db=StubDB([item]), current_user=Admin(), sonarr=sonarr,
        radarr=FakeArr(kind="radarr"), fix_ready=(True, None),
    ))
    assert reply == {"job_id": "Bluey"}


def test_fix_still_refuses_someone_elses_item():
    item = CollectionItem(id=uuid.uuid4(), user_id=uuid.uuid4(), media_type="show", external_id="1",
                          title="X", status="want_to_watch")
    with pytest.raises(HTTPException) as caught:
        asyncio.run(start_stuck_fix(
            item.id, db=StubDB([item]), current_user=Admin(), sonarr=FakeArr(),
            radarr=FakeArr(), fix_ready=(True, None),
        ))
    assert caught.value.status_code == 404
