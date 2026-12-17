import asyncio
import uuid

import httpx

from app.models import CollectionItem
from app.services.musicbrainz_album import ALBUM_KEY, MusicBrainz, cached_album_id, pick_release_group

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


def test_errors_mean_no_match():
    def boom(_request):
        raise httpx.ConnectError("down")

    mb = MusicBrainz(transport=httpx.MockTransport(boom))
    assert asyncio.run(mb.album_id(_item())) is None
