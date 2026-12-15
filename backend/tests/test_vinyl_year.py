import asyncio

from app.services.external.discogs import DiscogsClient
from app.services.vinyl_year import apply_original_year, fetch_original_year, needs_original_year


def test_needs_original_year():
    assert needs_original_year("vinyl", {"master_id": 9})
    assert not needs_original_year("vinyl", {"master_id": 9, "year_source": "master"})
    assert not needs_original_year("vinyl", {})
    assert not needs_original_year("movie", {"master_id": 9})


def test_apply_original_year_keeps_pressing_year():
    meta = {"label": "Capitol", "year": 2009, "decade": "2000s", "master_id": 9}
    out = apply_original_year(meta, 1989)
    assert out == {"label": "Capitol", "year": 1989, "pressed_year": 2009, "decade": "1980s",
                   "master_id": 9, "year_source": "master"}
    assert meta["year"] == 2009  # input untouched


def test_apply_original_year_same_year_and_no_decade_key():
    out = apply_original_year({"year": 1982, "master_id": 9}, 1982)
    assert out == {"year": 1982, "master_id": 9, "year_source": "master"}


def test_apply_original_year_ignores_missing_year():
    assert apply_original_year({"year": 2009}, 0) is None
    assert apply_original_year({"year": 2009}, None) is None


class FakeDiscogs:
    def __init__(self, year=1989, error=None, configured=True):
        self.year, self.error, self.is_configured, self.calls = year, error, configured, []

    async def get_master_year(self, master_id):
        self.calls.append(master_id)
        if self.error:
            raise self.error
        return self.year


def test_fetch_original_year():
    c = FakeDiscogs()
    assert asyncio.run(fetch_original_year(9, client=c)) == 1989
    assert c.calls == [9]


def test_fetch_original_year_never_raises():
    assert asyncio.run(fetch_original_year(9, client=FakeDiscogs(error=RuntimeError("down")))) is None
    assert asyncio.run(fetch_original_year(9, client=FakeDiscogs(configured=False))) is None


def _search(results):
    client = DiscogsClient()

    async def fake_get(path, params=None):
        return {"results": results, "pagination": {}}

    client.get = fake_get
    return asyncio.run(client.search("x"))["results"]


def test_search_carries_master_id():
    [r] = _search([{"id": 1, "title": "A - B", "year": "2009", "master_id": 9}])
    assert r["metadata"]["master_id"] == 9
    [r] = _search([{"id": 1, "title": "A - B", "master_id": 0}])
    assert "master_id" not in r["metadata"]


def test_get_master_year():
    client = DiscogsClient()
    seen = []

    async def fake_get(path, params=None):
        seen.append(path)
        return {"id": 9, "year": 1989}

    client.get = fake_get
    assert asyncio.run(client.get_master_year(9)) == 1989
    assert seen == ["/masters/9"]


def test_get_release_carries_master_id():
    client = DiscogsClient()

    async def fake_get(path, params=None):
        return {"id": 1, "title": "B", "year": 2009, "master_id": 9}

    client.get = fake_get
    assert asyncio.run(client.get_release("1"))["metadata"]["master_id"] == 9


def test_original_year_never_later_than_the_pressing():
    # A later "original" means the record points at the wrong Discogs entry: leave it alone
    assert apply_original_year({"year": 1968, "master_id": 9}, 2000) is None
