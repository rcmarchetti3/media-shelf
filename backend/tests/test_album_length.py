import asyncio

import httpx
import pytest

from app.models import CollectionItem
from app.services.album_length import (
    DEFAULT_SECONDS,
    album_seconds,
    artist_and_album,
    musicbrainz_seconds,
    parse_duration,
)


@pytest.mark.parametrize(
    "text,expected",
    [("4:32", 272), ("1:02:03", 3723), ("0:45", 45), ("", None), ("abc", None), ("4:", None), (None, None)],
)
def test_parse_duration(text, expected):
    assert parse_duration(text) == expected


def _item(title="Kind of Blue", metadata=None, external_id=None):
    return CollectionItem(media_type="vinyl", title=title, metadata_=metadata or {}, external_id=external_id)


def test_artist_and_album_splits_title():
    assert artist_and_album(_item("Prince And The Revolution - Purple Rain")) == (
        "Prince And The Revolution",
        "Purple Rain",
    )
    assert artist_and_album(_item("Stranger in Town", {"artist": "Bob Seger"})) == ("Bob Seger", "Stranger in Town")
    assert artist_and_album(_item("Just An Album")) == ("", "Just An Album")


class FakeDiscogs:
    is_configured = True

    def __init__(self, durations):
        self.durations = durations
        self.calls = []

    async def get_release(self, release_id):
        self.calls.append(release_id)
        return {"metadata": {"tracklist": [{"duration": d} for d in self.durations]}}


def _no_mb():
    async def lookup(artist, album):
        raise AssertionError("MusicBrainz should not be called")

    return lookup


def _mb(value):
    calls = []

    async def lookup(artist, album):
        calls.append((artist, album))
        return value

    lookup.calls = calls
    return lookup


def test_cached_length_used():
    item = _item(metadata={"album_seconds": 2400, "artist": "Miles Davis"}, external_id="1")
    discogs = FakeDiscogs(["1:00"])
    assert asyncio.run(album_seconds(item, discogs=discogs, mb_lookup=_no_mb())) == (2400, "cached")
    assert discogs.calls == []


def test_discogs_sum_when_all_tracks_timed():
    item = _item(metadata={"artist": "Miles Davis"}, external_id="1")
    result = asyncio.run(album_seconds(item, discogs=FakeDiscogs(["20:00", "21:00"]), mb_lookup=_no_mb()))
    assert result == (2460, "discogs")
    assert item.metadata_["album_seconds"] == 2460
    assert item.metadata_["album_seconds_source"] == "discogs"
    assert item.metadata_["artist"] == "Miles Davis"


def test_discogs_with_blank_duration_falls_through():
    item = _item(metadata={"artist": "Miles Davis"}, external_id="1")
    mb = _mb(2500)
    assert asyncio.run(album_seconds(item, discogs=FakeDiscogs(["20:00", ""]), mb_lookup=mb)) == (2500, "musicbrainz")
    assert mb.calls == [("Miles Davis", "Kind of Blue")]


def test_no_external_id_skips_discogs():
    item = _item(metadata={"artist": "Miles Davis"})
    discogs = FakeDiscogs(["20:00", "21:00"])
    assert asyncio.run(album_seconds(item, discogs=discogs, mb_lookup=_mb(2500))) == (2500, "musicbrainz")
    assert discogs.calls == []


def test_out_of_bounds_ignored():
    item = _item(metadata={"artist": "Miles Davis"})
    assert asyncio.run(album_seconds(item, discogs=None, mb_lookup=_mb(120))) == (DEFAULT_SECONDS, "default")
    assert "album_seconds" not in item.metadata_
    assert DEFAULT_SECONDS == 2700


def test_nothing_found_defaults_without_caching():
    item = _item(metadata={"artist": "Miles Davis"})
    assert asyncio.run(album_seconds(item, discogs=None, mb_lookup=_mb(None))) == (2700, "default")
    assert "album_seconds" not in item.metadata_


def test_no_artist_skips_musicbrainz():
    item = _item("Just An Album")
    assert asyncio.run(album_seconds(item, discogs=None, mb_lookup=_no_mb())) == (2700, "default")


# --- MusicBrainz HTTP -------------------------------------------------------

CD_ID = "cd-release"
VINYL_ID = "vinyl-release"


def _mb_transport(search, release):
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.path == "/ws/2/release":
            return httpx.Response(200, json=search)
        return httpx.Response(200, json=release)

    return httpx.MockTransport(handler), seen


def _release(lengths):
    return {"media": [{"tracks": [{"length": n} for n in lengths]}]}


def test_musicbrainz_prefers_vinyl_and_sums_lengths():
    search = {
        "releases": [
            {"id": CD_ID, "score": 100, "media": [{"format": "CD"}]},
            {"id": VINYL_ID, "score": 100, "media": [{"format": '12" Vinyl'}]},
        ]
    }
    transport, seen = _mb_transport(search, _release([1_200_000, 1_300_000]))
    assert asyncio.run(musicbrainz_seconds("Marvin Gaye", "What's Going On", transport=transport)) == 2500
    assert all(r.headers["User-Agent"] == "MediaShelf/1.0 (self-hosted)" for r in seen)
    assert seen[1].url.path == f"/ws/2/release/{VINYL_ID}"
    assert seen[1].url.params["inc"] == "recordings"
    assert 'artist:"Marvin Gaye"' in seen[0].url.params["query"]


def test_musicbrainz_escapes_quotes():
    transport, seen = _mb_transport({"releases": []}, {})
    asyncio.run(musicbrainz_seconds('The "Band"', "Album", transport=transport))
    assert 'artist:"The \\"Band\\""' in seen[0].url.params["query"]


def test_musicbrainz_missing_track_length_is_unknown():
    search = {"releases": [{"id": VINYL_ID, "score": 100, "media": [{"format": "Vinyl"}]}]}
    transport, _ = _mb_transport(search, _release([1_200_000, None]))
    assert asyncio.run(musicbrainz_seconds("A", "B", transport=transport)) is None


def test_musicbrainz_low_score_is_none():
    search = {"releases": [{"id": VINYL_ID, "score": 70, "media": [{"format": "Vinyl"}]}]}
    transport, seen = _mb_transport(search, _release([1_200_000]))
    assert asyncio.run(musicbrainz_seconds("A", "B", transport=transport)) is None
    assert len(seen) == 1


def test_musicbrainz_error_is_none():
    def handler(request):
        raise httpx.ConnectError("down")

    assert asyncio.run(musicbrainz_seconds("A", "B", transport=httpx.MockTransport(handler))) is None
    bad = httpx.MockTransport(lambda r: httpx.Response(503, text="busy"))
    assert asyncio.run(musicbrainz_seconds("A", "B", transport=bad)) is None


def test_musicbrainz_prefers_earliest_vinyl_release():
    search = {
        "releases": [
            {"id": "deluxe", "score": 100, "date": "2014-10-27", "media": [{"format": '12" Vinyl'}]},
            {"id": "original", "score": 100, "date": "1973-03-28", "media": [{"format": '12" Vinyl'}]},
            {"id": "undated", "score": 100, "media": [{"format": '12" Vinyl'}]},
        ]
    }
    transport, seen = _mb_transport(search, _release([2_460_000]))
    assert asyncio.run(musicbrainz_seconds("Led Zeppelin", "Houses of the Holy", transport=transport)) == 2460
    assert seen[1].url.path == "/ws/2/release/original"


def test_musicbrainz_retries_once_when_busy():
    calls = {"search": 0}

    def handler(request):
        if request.url.path == "/ws/2/release":
            calls["search"] += 1
            if calls["search"] == 1:
                return httpx.Response(503, text="slow down")
            return httpx.Response(200, json={"releases": [{"id": VINYL_ID, "score": 100, "media": [{"format": "Vinyl"}]}]})
        return httpx.Response(200, json=_release([2_400_000]))

    assert asyncio.run(musicbrainz_seconds("A", "B", transport=httpx.MockTransport(handler))) == 2400
    assert calls["search"] == 2


def test_slow_discogs_is_bounded(monkeypatch):
    import app.services.album_length as al

    monkeypatch.setattr(al, "DISCOGS_BUDGET_SECONDS", 0.01)

    class Slow(FakeDiscogs):
        async def get_release(self, release_id):
            await asyncio.sleep(1)

    item = _item(metadata={"artist": "Miles Davis"}, external_id="1")
    assert asyncio.run(album_seconds(item, discogs=Slow([]), mb_lookup=_mb(2500))) == (2500, "musicbrainz")
