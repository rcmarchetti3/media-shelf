import asyncio
import json

import httpx
import pytest

from app.services.external.lidarr import (
    AlbumNotFound,
    AlbumStatus,
    LidarrClient,
    LidarrError,
    library_state,
    summarize_queue,
)

MBID = "b5b4bb4b-8ba5-3acf-88cb-4cae2699d8da"


class FakeLidarr:
    """Answers like Lidarr's v1 API and records every call."""

    def __init__(self, library=None, lookup=None, queue=None, roots=None, fail=None):
        self.library = library or []
        self.lookup = lookup if lookup is not None else []
        self.queue = queue or []
        self.roots = roots if roots is not None else [
            {"path": "/data/media/music", "defaultQualityProfileId": 2, "defaultMetadataProfileId": 1}
        ]
        self.fail = fail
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
            return httpx.Response(201, json={**body, "id": 77})
        if path in ("/command", "/album/monitor"):
            return httpx.Response(201, json={})
        return httpx.Response(404)

    def client(self, **kwargs) -> LidarrClient:
        return LidarrClient(
            url="http://lidarr:8686/", api_key="key", root_folder=kwargs.get("root_folder", ""),
            quality_profile=kwargs.get("quality_profile", ""), metadata_profile="",
            transport=httpx.MockTransport(self.handler),
        )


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
    assert asyncio.run(fake.client().request(MBID)) == "requested"
    post = next(c for c in fake.calls if c[0] == "POST" and c[1] == "/album")
    body = post[3]
    assert body["monitored"] is True
    assert body["artist"]["rootFolderPath"] == "/data/media/music"
    assert body["artist"]["qualityProfileId"] == 2  # the root folder's default
    assert body["artist"]["metadataProfileId"] == 1
    assert body["artist"]["addOptions"] == {"monitor": "none", "searchForMissingAlbums": False}
    assert ("POST", "/command", {}, {"name": "AlbumSearch", "albumIds": [77]}) in fake.calls


def test_request_uses_named_quality_profile():
    fake = FakeLidarr(lookup=[_lookup_album()])
    asyncio.run(fake.client(quality_profile="Lossless").request(MBID))
    body = next(c for c in fake.calls if c[0] == "POST" and c[1] == "/album")[3]
    assert body["artist"]["qualityProfileId"] == 4


def test_request_rejects_unknown_root_folder():
    fake = FakeLidarr(lookup=[_lookup_album()])
    with pytest.raises(LidarrError, match="root folder"):
        asyncio.run(fake.client(root_folder="/nope").request(MBID))
    assert not any(c[0] == "POST" for c in fake.calls)


def test_request_keeps_existing_artist_settings():
    fake = FakeLidarr(lookup=[_lookup_album(artist_id=5)])
    asyncio.run(fake.client().request(MBID))
    body = next(c for c in fake.calls if c[0] == "POST" and c[1] == "/album")[3]
    assert body["artist"] == {"artistName": "Linkin Park", "foreignArtistId": "f59c", "id": 5}
    assert not any(c[1] == "/rootfolder" for c in fake.calls)


def test_request_monitors_and_searches_existing_album():
    fake = FakeLidarr(library=[{"id": 9, "foreignAlbumId": MBID, "monitored": False, "statistics": {}}])
    assert asyncio.run(fake.client().request(MBID)) == "requested"
    assert ("PUT", "/album/monitor", {}, {"albumIds": [9], "monitored": True}) in fake.calls
    assert ("POST", "/command", {}, {"name": "AlbumSearch", "albumIds": [9]}) in fake.calls
    assert not any(c[1] == "/album/lookup" for c in fake.calls)


def test_request_leaves_finished_album_alone():
    album = {"id": 9, "foreignAlbumId": MBID, "monitored": True,
             "statistics": {"trackFileCount": 12, "percentOfTracks": 100}}
    fake = FakeLidarr(library=[album])
    assert asyncio.run(fake.client().request(MBID)) == "available"
    assert [c[0] for c in fake.calls] == ["GET"]


def test_request_reports_missing_metadata():
    fake = FakeLidarr(lookup=[])
    with pytest.raises(AlbumNotFound):
        asyncio.run(fake.client().request(MBID))


def test_errors_become_lidarr_error():
    with pytest.raises(LidarrError, match="401"):
        asyncio.run(FakeLidarr(fail=401).client().request(MBID))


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
