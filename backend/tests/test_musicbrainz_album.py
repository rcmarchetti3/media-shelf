import asyncio
import uuid

import httpx

from app.models import CollectionItem
import pytest

from app.services.musicbrainz_album import (
    ALBUM_KEY,
    MusicBrainz,
    MusicBrainzUnavailable,
    cached_album_id,
    pick_release_group,
)

GROUP = "0228aef5-0a09-369a-b848-349567572fa5"


def _item(title="Red Hot Chili Peppers - One Hot Minute", metadata=None, external_id="123"):
    return CollectionItem(id=uuid.uuid4(), media_type="vinyl", title=title,
                          metadata_=metadata or {}, external_id=external_id)


def _mb(routes):
    """routes: path -> json (None = 404). Records requested paths and params."""
    seen = []

    def handler(request: httpx.Request):
        path = request.url.path.removeprefix("/ws/2")
        seen.append((path, dict(request.url.params)))
        if path not in routes or routes[path] is None:
            return httpx.Response(404)
        return httpx.Response(200, json=routes[path])

    return MusicBrainz(transport=httpx.MockTransport(handler)), seen


def test_cached_id_only_accepts_uuids():
    assert cached_album_id(_item(metadata={ALBUM_KEY: GROUP.upper()})) == GROUP
    assert cached_album_id(_item(metadata={ALBUM_KEY: "not an id"})) is None


def test_pick_release_group_needs_high_score():
    assert pick_release_group([{"id": "a", "score": 80}]) is None
    groups = [{"id": "single", "score": 100, "primary-type": "Single"},
              {"id": "album", "score": 100, "primary-type": "Album"}]
    assert pick_release_group(groups) == "album"


def test_matches_through_discogs_master_first():
    mb, seen = _mb({"/url": {"relations": [{"release_group": {"id": GROUP}}]}})
    item = _item(metadata={"master_id": 4321})
    assert asyncio.run(mb.album_id(item)) == GROUP
    assert seen[0][1]["resource"] == "https://www.discogs.com/master/4321"
    assert item.metadata_[ALBUM_KEY] == GROUP
    assert item.metadata_["musicbrainz_album_source"] == "discogs_master"
    assert item.metadata_["master_id"] == 4321


def test_falls_back_to_discogs_release():
    routes = {"/url": {"relations": [{"release": {"id": "rel-1"}}]},
              "/release/rel-1": {"release-group": {"id": GROUP}}}
    mb, seen = _mb(routes)
    assert asyncio.run(mb.album_id(_item())) == GROUP
    assert seen[0][1]["resource"] == "https://www.discogs.com/release/123"


def test_falls_back_to_search_without_discogs_suffix():
    routes = {"/url": None, "/release-group": {"release-groups": [{"id": GROUP, "score": 100}]}}
    mb, seen = _mb(routes)
    item = _item(title="Nevermind", metadata={"artists": ["Nirvana (2)"]})
    assert asyncio.run(mb.album_id(item)) == GROUP
    query = seen[-1][1]["query"]
    assert query == 'releasegroup:"Nevermind" AND artist:"Nirvana"'
    assert item.metadata_["musicbrainz_album_source"] == "search"


def test_no_match_leaves_item_untouched():
    mb, _ = _mb({"/url": None, "/release-group": {"release-groups": [{"id": GROUP, "score": 60}]}})
    item = _item()
    assert asyncio.run(mb.album_id(item)) is None
    assert ALBUM_KEY not in item.metadata_


def test_cached_match_skips_network():
    mb, seen = _mb({})
    assert asyncio.run(mb.album_id(_item(metadata={ALBUM_KEY: GROUP}))) == GROUP
    assert seen == []


def test_network_error_is_unavailable_not_no_match():
    def boom(_request):
        raise httpx.ConnectError("down")

    item = _item()
    mb = MusicBrainz(transport=httpx.MockTransport(boom))
    with pytest.raises(MusicBrainzUnavailable):
        asyncio.run(mb.album_id(item))
    assert ALBUM_KEY not in (item.metadata_ or {})


def test_busy_is_retried_then_unavailable():
    calls = []

    def busy(request):
        calls.append(request.url.path)
        return httpx.Response(503)

    mb = MusicBrainz(transport=httpx.MockTransport(busy))
    with pytest.raises(MusicBrainzUnavailable):
        asyncio.run(mb.album_id(_item()))
    assert len(calls) == 4  # first try plus three retries


def test_busy_then_answer_matches():
    answers = iter([httpx.Response(503), httpx.Response(503)])

    def flaky(request):
        response = next(answers, None)
        if response is not None:
            return response
        if request.url.path.endswith("/release-group"):
            return httpx.Response(200, json={"release-groups": [{"id": "g1", "score": 100}]})
        return httpx.Response(404)

    item = _item()
    mb = MusicBrainz(transport=httpx.MockTransport(flaky))
    assert asyncio.run(mb.album_id(item)) == "g1"
