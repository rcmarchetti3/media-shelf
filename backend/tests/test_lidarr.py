import asyncio
import json

import httpx
import pytest

from app.services.external import lidarr

from app.services.external.lidarr import (
    AlbumNotFound,
    AlbumStatus,
    LidarrClient,
    LidarrError,
    drain_searches,
    library_state,
    summarize_queue,
)

MBID = "b5b4bb4b-8ba5-3acf-88cb-4cae2699d8da"


class FakeLidarr:
    """Answers like Lidarr's v1 API and records every call."""

    def __init__(self, library=None, lookup=None, queue=None, roots=None, fail=None, artists=None, ready_after=2):
        self.library = library or []
        self.lookup = lookup if lookup is not None else []
        self.queue = queue or []
        self.roots = roots if roots is not None else [
            {"path": "/data/media/music", "defaultQualityProfileId": 2, "defaultMetadataProfileId": 1}
        ]
        self.fail = fail
        self.artists = artists or {}  # id -> artist
        self.stored = {}  # albums added through POST /album, as Lidarr keeps them
        # A new album has no tracks (duration 0) until Lidarr's refresh has run;
        # here that takes `ready_after` reads of GET /album/{id}
        self.ready_after = ready_after
        self.reads = 0
        self.calls = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path.removeprefix("/api/v1")
        body = json.loads(request.content) if request.content else None
        self.calls.append((request.method, path, dict(request.url.params), body))
        assert request.headers["X-Api-Key"] == "key"
        if self.fail:
            return httpx.Response(self.fail)
        if request.method == "GET" and path == "/album":
            wanted = request.url.params.get("foreignAlbumId")
            return httpx.Response(200, json=[a for a in self.library if a["foreignAlbumId"] == wanted])
        if path == "/album/lookup":
            return httpx.Response(200, json=self.lookup)
        if path == "/queue":
            return httpx.Response(200, json={"records": self.queue})
        if path == "/rootfolder":
            return httpx.Response(200, json=self.roots)
        if path == "/qualityprofile":
            return httpx.Response(200, json=[{"id": 1, "name": "Any"}, {"id": 4, "name": "Lossless"}])
        if path == "/metadataprofile":
            return httpx.Response(200, json=[{"id": 1, "name": "Standard"}])
        if request.method == "POST" and path == "/album":
            artist = body["artist"]
            if not artist.get("id"):
                # Like Lidarr: a new artist added with monitor "none" ends up unmonitored,
                # and so do all its albums, the posted one included
                artist = {**artist, "id": 50, "monitored": False}
                self.artists[50] = artist
                self.stored[77] = {**body, "id": 77, "artistId": 50, "monitored": False}
            else:
                self.stored[77] = {**body, "id": 77, "artistId": artist["id"]}
            return httpx.Response(201, json={**body, "id": 77})
        if request.method == "GET" and path.startswith("/album/") and path[7:].isdigit():
            album_id = int(path[7:])
            album = self.stored.get(album_id) or next((a for a in self.library if a["id"] == album_id), None)
            if album is None:
                return httpx.Response(404)
            if album_id in self.stored:
                self.reads += 1
                album = {**album, "duration": 2270000 if self.reads >= self.ready_after else 0}
            return httpx.Response(200, json=album)
        if path.startswith("/artist/"):
            artist_id = int(path[8:])
            if artist_id not in self.artists:
                return httpx.Response(404)
            if request.method == "PUT":
                self.artists[artist_id] = body
            return httpx.Response(200 if request.method == "GET" else 202, json=self.artists[artist_id])
        if path in ("/command", "/album/monitor"):
            return httpx.Response(201, json={})
        return httpx.Response(404)

    def client(self, **kwargs) -> LidarrClient:
        client = LidarrClient(
            url="http://lidarr:8686/", api_key="key", root_folder=kwargs.get("root_folder", ""),
            quality_profile=kwargs.get("quality_profile", ""), metadata_profile="",
            transport=httpx.MockTransport(self.handler),
        )
        client.ready_interval = 0
        return client


def _run(coro):
    """Run a request and the background search it may start."""
    async def go():
        result = await coro
        await drain_searches()
        return result

    return asyncio.run(go())


def _lookup_album(artist_id=None):
    artist = {"artistName": "Linkin Park", "foreignArtistId": "f59c"}
    if artist_id:
        artist["id"] = artist_id
    return {"title": "Hybrid Theory", "foreignAlbumId": MBID, "monitored": False, "artist": artist}


def test_summarize_queue_groups_by_album():
    records = [
        {"album": {"foreignAlbumId": MBID}, "downloadId": "a", "size": 100, "sizeleft": 50, "timeleft": "00:10:00"},
        {"album": {"foreignAlbumId": MBID}, "downloadId": "b", "size": 100, "sizeleft": 0, "timeleft": "00:01:00"},
        {"album": {"foreignAlbumId": "other"}, "trackedDownloadState": "importBlocked", "size": 10, "sizeleft": 0},
        {"album": None},
    ]
    result = summarize_queue(records)
    assert result[MBID] == AlbumStatus("downloading", 75, "00:10:00")
    assert result["other"].state == "stuck"


def test_library_state():
    assert library_state({"monitored": True, "statistics": {"trackFileCount": 12, "percentOfTracks": 100}}) == "available"
    assert library_state({"monitored": True, "statistics": {"trackFileCount": 3, "percentOfTracks": 25}}) == "requested"
    assert library_state({"monitored": False, "statistics": {}}) == "none"


def test_request_adds_new_artist_monitoring_only_this_album():
    fake = FakeLidarr(lookup=[_lookup_album()])
    assert _run(fake.client().request(MBID)) == "requested"
    post = next(c for c in fake.calls if c[0] == "POST" and c[1] == "/album")
    body = post[3]
    assert body["monitored"] is True
    assert body["artist"]["rootFolderPath"] == "/data/media/music"
    assert body["artist"]["qualityProfileId"] == 2  # the root folder's default
    assert body["artist"]["metadataProfileId"] == 1
    assert body["artist"]["addOptions"] == {"monitor": "none", "searchForMissingAlbums": False}
    assert ("POST", "/command", {}, {"name": "AlbumSearch", "albumIds": [77]}) in fake.calls


def test_request_new_artist_remonitors_album_and_artist():
    """Lidarr's monitor "none" unmonitors the requested album too; we must undo that
    so Lidarr keeps looking if nothing turns up on the first search."""
    fake = FakeLidarr(lookup=[_lookup_album()])
    _run(fake.client().request(MBID))
    assert ("PUT", "/album/monitor", {}, {"albumIds": [77], "monitored": True}) in fake.calls
    assert fake.artists[50]["monitored"] is True
    # only this album: never the artist's whole catalogue
    assert fake.artists[50]["addOptions"] == {"monitor": "none", "searchForMissingAlbums": False}
    assert fake.artists[50]["monitorNewItems"] == "none"
    monitor = [i for i, c in enumerate(fake.calls) if c[1] in ("/album/monitor", "/artist/50") and c[0] == "PUT"]
    search = next(i for i, c in enumerate(fake.calls) if c[1] == "/command")
    assert monitor and max(monitor) < search


def test_request_existing_artist_monitored_album_needs_no_changes():
    fake = FakeLidarr(lookup=[_lookup_album(artist_id=5)], artists={5: {"id": 5, "monitored": True}})
    _run(fake.client().request(MBID))
    assert not any(c[0] == "PUT" for c in fake.calls)


def test_request_existing_album_monitors_unmonitored_artist():
    fake = FakeLidarr(
        library=[{"id": 9, "artistId": 5, "foreignAlbumId": MBID, "monitored": True, "statistics": {}}],
        artists={5: {"id": 5, "monitored": False, "monitorNewItems": "none"}},
    )
    _run(fake.client().request(MBID))
    assert ("PUT", "/artist/5", {}, {"id": 5, "monitored": True, "monitorNewItems": "none"}) in fake.calls
    assert not any(c[1] == "/album/monitor" for c in fake.calls)


def test_request_uses_named_quality_profile():
    fake = FakeLidarr(lookup=[_lookup_album()])
    _run(fake.client(quality_profile="Lossless").request(MBID))
    body = next(c for c in fake.calls if c[0] == "POST" and c[1] == "/album")[3]
    assert body["artist"]["qualityProfileId"] == 4


def test_request_rejects_unknown_root_folder():
    fake = FakeLidarr(lookup=[_lookup_album()])
    with pytest.raises(LidarrError, match="root folder"):
        _run(fake.client(root_folder="/nope").request(MBID))
    assert not any(c[0] == "POST" for c in fake.calls)


def test_request_keeps_existing_artist_settings():
    fake = FakeLidarr(lookup=[_lookup_album(artist_id=5)], artists={5: {"id": 5, "monitored": True}})
    _run(fake.client().request(MBID))
    body = next(c for c in fake.calls if c[0] == "POST" and c[1] == "/album")[3]
    assert body["artist"] == {"artistName": "Linkin Park", "foreignArtistId": "f59c", "id": 5}
    assert not any(c[1] == "/rootfolder" for c in fake.calls)


def test_request_monitors_and_searches_existing_album():
    fake = FakeLidarr(library=[{"id": 9, "foreignAlbumId": MBID, "monitored": False, "duration": 1, "statistics": {}}])
    assert _run(fake.client().request(MBID)) == "requested"
    assert ("PUT", "/album/monitor", {}, {"albumIds": [9], "monitored": True}) in fake.calls
    assert ("POST", "/command", {}, {"name": "AlbumSearch", "albumIds": [9]}) in fake.calls
    assert not any(c[1] == "/album/lookup" for c in fake.calls)


def test_request_leaves_finished_album_alone():
    album = {"id": 9, "foreignAlbumId": MBID, "monitored": True,
             "statistics": {"trackFileCount": 12, "percentOfTracks": 100}}
    fake = FakeLidarr(library=[album])
    assert _run(fake.client().request(MBID)) == "available"
    assert [c[0] for c in fake.calls] == ["GET"]


def test_request_reports_missing_metadata():
    fake = FakeLidarr(lookup=[])
    with pytest.raises(AlbumNotFound):
        _run(fake.client().request(MBID))


def test_errors_become_lidarr_error():
    with pytest.raises(LidarrError, match="401"):
        _run(FakeLidarr(fail=401).client().request(MBID))


def test_status_prefers_queue_then_library():
    other = "11111111-2222-3333-4444-555555555555"
    fake = FakeLidarr(
        queue=[{"album": {"foreignAlbumId": MBID}, "size": 10, "sizeleft": 5}],
        library=[{"id": 2, "foreignAlbumId": other, "monitored": True,
                  "statistics": {"trackFileCount": 8, "percentOfTracks": 100}}],
    )
    result = asyncio.run(fake.client().status([MBID, other, "missing"]))
    assert result[MBID].state == "downloading" and result[MBID].percent == 50
    assert result[other].state == "available"
    assert result["missing"].state == "none"


def test_not_configured_without_key():
    assert not LidarrClient(url="http://x", api_key="").is_configured


def _command_index(fake):
    return next(i for i, c in enumerate(fake.calls) if c[1] == "/command")


def test_new_album_search_waits_for_tracks():
    """Searching before Lidarr has the track list rejects every release
    ("Album duration is 0"), so the search waits until the album has a duration."""
    fake = FakeLidarr(lookup=[_lookup_album()], ready_after=3)
    _run(fake.client().request(MBID))
    reads = [i for i, c in enumerate(fake.calls) if c == ("GET", "/album/77", {}, None)]
    assert fake.reads == 3
    assert reads[-1] < _command_index(fake)
    assert sum(1 for c in fake.calls if c[1] == "/command") == 1


def test_request_returns_before_the_search():
    fake = FakeLidarr(lookup=[_lookup_album()], ready_after=1000)

    async def go():
        client = fake.client()
        client.ready_interval = 60  # would block the request if it waited inline
        state = await asyncio.wait_for(client.request(MBID), 5)
        for task in list(lidarr._searches):
            task.cancel()
        await drain_searches()
        return state

    assert asyncio.run(go()) == "requested"
    assert not any(c[1] == "/command" for c in fake.calls)


def test_search_runs_anyway_when_tracks_never_arrive():
    fake = FakeLidarr(lookup=[_lookup_album()], ready_after=1000)
    client = fake.client()
    client.ready_attempts = 4
    _run(client.request(MBID))
    assert fake.reads == 1 + 4  # the read-back after adding, then 4 checks
    assert ("POST", "/command", {}, {"name": "AlbumSearch", "albumIds": [77]}) in fake.calls


def test_existing_album_without_tracks_waits_too():
    album = {"id": 9, "foreignAlbumId": MBID, "monitored": True, "duration": 0, "statistics": {}}
    fake = FakeLidarr(library=[album])
    client = fake.client()
    client.ready_attempts = 3
    _run(client.request(MBID))
    gets = [c for c in fake.calls if c == ("GET", "/album/9", {}, None)]
    assert len(gets) == 3
    assert ("POST", "/command", {}, {"name": "AlbumSearch", "albumIds": [9]}) in fake.calls
