import asyncio

import httpx

from app.services.tmdb_genres import fetch_genres, needs_genres


def test_needs_genres():
    assert needs_genres("movie", {"tmdb_id": 5}) is True
    assert needs_genres("documentary", {"tmdb_id": 5, "genres": []}) is True
    assert needs_genres("show", {"tmdb_id": 5, "genres": ["Drama"]}) is False
    assert needs_genres("movie", {}) is False
    assert needs_genres("vinyl", {"tmdb_id": 5}) is False


class FakeTMDB:
    def __init__(self, configured=True, error=None):
        self.is_configured, self.error, self.calls = configured, error, []

    async def get_movie(self, movie_id):
        return self._answer("movie", movie_id)

    async def get_show(self, show_id):
        return self._answer("show", show_id)

    def _answer(self, kind, ident):
        self.calls.append((kind, ident))
        if self.error:
            raise self.error
        return {"metadata": {"genres": [f"{kind}-genre"]}}


def test_documentary_uses_movie_lookup():
    client = FakeTMDB()
    assert asyncio.run(fetch_genres("documentary", 5, client=client)) == ["movie-genre"]
    assert client.calls == [("movie", "5")]


def test_show_uses_show_lookup():
    client = FakeTMDB()
    assert asyncio.run(fetch_genres("show", 9, client=client)) == ["show-genre"]
    assert client.calls == [("show", "9")]


def test_tmdb_error_gives_none():
    client = FakeTMDB(error=httpx.ConnectError("down"))
    assert asyncio.run(fetch_genres("movie", 5, client=client)) is None


def test_unconfigured_skips_call():
    client = FakeTMDB(configured=False)
    assert asyncio.run(fetch_genres("movie", 5, client=client)) is None
    assert client.calls == []


def test_unexpected_error_gives_none():
    # e.g. TMDB returns a non-dict body (AttributeError) or an odd id makes a bad URL
    client = FakeTMDB(error=AttributeError("'list' object has no attribute 'get'"))
    assert asyncio.run(fetch_genres("movie", 5, client=client)) is None


def test_slow_tmdb_gives_none():
    class Slow(FakeTMDB):
        async def get_movie(self, movie_id):
            await asyncio.sleep(5)

    assert asyncio.run(fetch_genres("movie", 5, client=Slow(), timeout=0.05)) is None
