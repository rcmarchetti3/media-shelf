import asyncio
import json

import httpx
import pytest

from app.services.external.seerr import SeerrClient, SeerrError, state_from_media_info


def test_state_mapping():
    assert state_from_media_info(None) == "none"
    assert state_from_media_info({"status": 1}) == "none"
    assert state_from_media_info({"status": 2}) == "requested"
    assert state_from_media_info({"status": 3}) == "requested"
    assert state_from_media_info({"status": 4}) == "available"
    assert state_from_media_info({"status": 5}) == "available"
    assert state_from_media_info({"status": 6}) == "none"
    assert state_from_media_info({"status": 7}) == "none"
    assert state_from_media_info({"status": 99}) == "none"


def _client(handler, url="http://seerr:5055", key="k"):
    seen = []

    def wrapped(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return handler(request)

    client = SeerrClient(url=url, api_key=key, transport=httpx.MockTransport(wrapped))
    return client, seen


def test_get_state_show_uses_tv_path():
    client, seen = _client(lambda r: httpx.Response(200, json={"mediaInfo": {"status": 5}}))
    assert asyncio.run(client.get_state("show", "1399")) == "available"
    assert seen[0].method == "GET"
    assert seen[0].url.path == "/api/v1/tv/1399"
    assert seen[0].headers["X-Api-Key"] == "k"


def test_get_state_movie_without_media_info_is_none():
    client, seen = _client(lambda r: httpx.Response(200, json={"id": 603}))
    assert asyncio.run(client.get_state("movie", "603")) == "none"
    assert seen[0].url.path == "/api/v1/movie/603"


def test_get_state_404_is_none():
    client, _ = _client(lambda r: httpx.Response(404, json={}))
    assert asyncio.run(client.get_state("movie", "603")) == "none"


def test_get_state_server_error_raises():
    client, _ = _client(lambda r: httpx.Response(500, json={}))
    with pytest.raises(SeerrError):
        asyncio.run(client.get_state("movie", "603"))


def test_request_movie_body():
    client, seen = _client(lambda r: httpx.Response(201, json={"id": 1}))
    assert asyncio.run(client.request("movie", "603")) == "requested"
    assert seen[0].method == "POST"
    assert seen[0].url.path == "/api/v1/request"
    assert json.loads(seen[0].content) == {"mediaType": "movie", "mediaId": 603}


def test_request_show_all_seasons():
    client, seen = _client(lambda r: httpx.Response(201, json={"id": 1}))
    asyncio.run(client.request("show", "1399"))
    assert json.loads(seen[0].content) == {"mediaType": "tv", "mediaId": 1399, "seasons": "all"}


def test_request_conflict_counts_as_requested():
    client, _ = _client(lambda r: httpx.Response(409, json={"message": "dup"}))
    assert asyncio.run(client.request("movie", "603")) == "requested"


def test_request_no_seasons_left_counts_as_requested():
    client, _ = _client(lambda r: httpx.Response(202, json={"message": "none left"}))
    assert asyncio.run(client.request("show", "1399")) == "requested"


def test_request_server_error_raises():
    client, _ = _client(lambda r: httpx.Response(500, json={}))
    with pytest.raises(SeerrError):
        asyncio.run(client.request("movie", "603"))


def test_request_connect_error_raises():
    def boom(request):
        raise httpx.ConnectError("refused", request=request)

    client, _ = _client(boom)
    with pytest.raises(SeerrError):
        asyncio.run(client.request("movie", "603"))


def test_not_configured():
    assert SeerrClient(url="", api_key="k").is_configured is False
    assert SeerrClient(url="http://x", api_key="").is_configured is False
    assert SeerrClient(url="http://x", api_key="k").is_configured is True


def test_trailing_slash_in_url():
    client, seen = _client(lambda r: httpx.Response(200, json={}), url="http://seerr:5055/")
    asyncio.run(client.get_state("movie", "603"))
    assert seen[0].url.path == "/api/v1/movie/603"
