import asyncio

from app.services.external.discogs import DiscogsClient


def _search(results):
    client = DiscogsClient()

    async def fake_get(path, params=None):
        return {"results": results, "pagination": {}}

    client.get = fake_get
    return asyncio.run(client.search("x"))["results"]


def test_search_keeps_release_year_in_metadata():
    [r] = _search([{"id": 1, "title": "Prince - Purple Rain", "year": "1984"}])
    assert r["metadata"]["year"] == 1984


def test_search_without_year_leaves_it_out():
    [r] = _search([{"id": 2, "title": "Unknown - Thing"}])
    assert "year" not in r["metadata"]
    [r] = _search([{"id": 3, "title": "Unknown - Thing", "year": "0"}])
    assert "year" not in r["metadata"]
