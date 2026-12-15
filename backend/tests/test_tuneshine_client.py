import asyncio
import io

import httpx
import pytest
from PIL import Image

from app.services.external.tuneshine import (
    TuneshineClient,
    TuneshineError,
    cover_webp,
    fetch_cover,
)


def _client(handler):
    seen = []

    def wrapped(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return handler(request)

    return TuneshineClient(url="http://tuneshine/", transport=httpx.MockTransport(wrapped)), seen


def test_show_posts_multipart_webp_and_metadata():
    client, seen = _client(lambda r: httpx.Response(200, json={}))
    asyncio.run(client.show(b"WEBPDATA", {"albumName": "Kind of Blue", "serviceName": "MediaShelf"}))
    req = seen[0]
    assert req.method == "POST"
    assert str(req.url) == "http://tuneshine/image"
    body = req.read().decode("latin-1")
    assert 'name="image"' in body
    assert "image/webp" in body
    assert 'name="metadata"' in body
    assert '"serviceName": "MediaShelf"' in body


def test_show_non_2xx_raises():
    client, _ = _client(lambda r: httpx.Response(400, json={"error": "bad"}))
    with pytest.raises(TuneshineError):
        asyncio.run(client.show(b"x", {}))


def test_clear_if_ours_deletes_matching_token():
    def handler(r):
        if r.method == "GET":
            return httpx.Response(
                200, json={"imageSource": "local", "localMetadata": {"itemId": "mediashelf-abc"}}
            )
        return httpx.Response(200, json={})

    client, seen = _client(handler)
    assert asyncio.run(client.clear_if_ours("mediashelf-abc")) is True
    assert [(r.method, r.url.path) for r in seen] == [("GET", "/state"), ("DELETE", "/image")]


@pytest.mark.parametrize(
    "state",
    [
        {"imageSource": "remote", "localMetadata": None},
        {"imageSource": "local", "localMetadata": {"itemId": "someone-else"}},
        {"imageSource": "local"},
    ],
)
def test_clear_if_ours_leaves_other_image(state):
    client, seen = _client(lambda r: httpx.Response(200, json=state))
    assert asyncio.run(client.clear_if_ours("mediashelf-abc")) is False
    assert [r.method for r in seen] == ["GET"]


def test_network_error_raises_tuneshine_error():
    def handler(r):
        raise httpx.ConnectError("down")

    client, _ = _client(handler)
    with pytest.raises(TuneshineError):
        asyncio.run(client.clear_if_ours("t"))
    with pytest.raises(TuneshineError):
        asyncio.run(client.show(b"x", {}))


def test_unconfigured_client():
    assert TuneshineClient(url="").is_configured is False
    assert TuneshineClient(url="http://x").is_configured is True


def _png(w, h):
    buf = io.BytesIO()
    Image.new("RGB", (w, h), (200, 30, 30)).save(buf, "PNG")
    return buf.getvalue()


def test_cover_webp_is_64_square():
    out = cover_webp(_png(300, 200))
    img = Image.open(io.BytesIO(out))
    assert img.format == "WEBP"
    assert img.size == (64, 64)
    assert len(out) < 768_000


def test_cover_webp_rejects_garbage():
    with pytest.raises(TuneshineError):
        cover_webp(b"not an image")


def test_fetch_cover_non_200_raises():
    transport = httpx.MockTransport(lambda r: httpx.Response(404))
    with pytest.raises(TuneshineError):
        asyncio.run(fetch_cover("https://i.discogs.com/x.jpg", transport=transport))


def test_fetch_cover_returns_bytes():
    transport = httpx.MockTransport(lambda r: httpx.Response(200, content=b"IMG"))
    assert asyncio.run(fetch_cover("https://i.discogs.com/x.jpg", transport=transport)) == b"IMG"
