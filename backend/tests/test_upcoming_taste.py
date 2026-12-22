import asyncio
import uuid

import httpx

from app.models import CollectionItem
from app.services import upcoming, upcoming_taste
from app.services.external.tmdb import _signals
from app.services.upcoming_taste import build_taste, genre_rarity, match, tailor, weight


def item(ext, status="watched", rating=None, genres=("Crime",), media_type="movie", fav=False):
    return CollectionItem(
        id=uuid.uuid4(), media_type=media_type, title=f"Title {ext}", status=status, rating=rating,
        is_favorite=fav, external_id=ext, metadata_={"genres": list(genres)}, tags=[],
    )


def signals(makers=(), cast=(), keywords=(), language="en"):
    return {"makers": list(makers), "cast": list(cast), "keywords": list(keywords), "language": language}


def entry(ext="99", genres=("Romance",), item_id=None, status=None, media_type="movie", **sig):
    return {"external_id": ext, "media_type": media_type, "metadata": {"genres": list(genres)},
            "item_id": item_id, "status": status, "signals": signals(**sig)}


def test_weight_favors_loved_titles_and_counts_dislikes_against():
    assert weight(item("1", rating=5)) == weight(item("1", fav=True)) == 3
    assert weight(item("1", rating=4)) == 2
    assert weight(item("1")) == 1
    assert weight(item("1", status="want_to_watch")) == 0.5
    assert weight(item("1", rating=2)) == weight(item("1", status="dropped")) == -1


def test_signals_read_movies_and_shows():
    movie = _signals({"original_language": "en", "keywords": {"keywords": [{"name": "heist"}]},
                      "credits": {"crew": [{"job": "Director", "name": "Ann"}, {"job": "Editor", "name": "Bo"}],
                                  "cast": [{"name": "Cy"}]}})
    assert movie == {"makers": ["Ann"], "cast": ["Cy"], "keywords": ["heist"], "language": "en"}
    show = _signals({"created_by": [{"name": "Di"}], "keywords": {"results": [{"name": "space"}]}})
    assert show == {"makers": ["Di"], "cast": [], "keywords": ["space"], "language": ""}


def test_strongest_reason_wins_and_scores_add_up():
    taste = build_taste([item("1", rating=5), item("2", rating=4)], {
        ("movie", "1"): signals(makers=["Ann"], keywords=["heist", "bank robbery", "sequel"]),
        ("movie", "2"): signals(cast=["Cy"]),
    })
    assert match(entry(makers=["Ann"]), taste) == {"score": 3.0, "reason": "From Ann, who made Title 1."}
    assert match(entry(cast=["Cy"]), taste) == {"score": 1.0, "reason": "With Cy from Title 2."}
    assert match(entry(keywords=["heist", "bank robbery"]), taste)["reason"] == "Similar themes to Title 1."
    assert match(entry(makers=["Ann"], cast=["Cy"]), taste)["score"] == 4.0
    # One theme in common, or a dull one, says nothing
    assert match(entry(keywords=["heist", "sequel"]), taste) is None


def test_genres_alone_match_when_they_are_the_ones_they_watch_most():
    taste = build_taste([item("1"), item("2"), item("3", genres=["Romance"]), item("4", status="dropped", genres=["Horror"])], {})
    assert match(entry(genres=["Crime"]), taste) == {"score": 1.0, "reason": "You watch a lot of Crime."}
    assert match(entry(genres=["Romance"]), taste) is None
    assert match(entry(genres=["Crime", "Horror"]), taste) is None


def test_genres_everything_has_count_for_less():
    pool = [entry(str(n), genres=["Drama"]) for n in range(8)] + [entry("8", genres=["Western"]), entry("9", genres=["Drama", "Western"])]
    rarity = genre_rarity(pool)
    assert rarity["Drama"] < 0.1 < rarity["Western"]
    taste = build_taste([item("1", genres=["Drama", "Western"])], {})
    assert match(pool[0], taste, rarity) is None


def test_unfamiliar_language_ranks_lower():
    taste = build_taste([item("1", rating=5)], {("movie", "1"): signals(makers=["Ann"])})
    assert match(entry(makers=["Ann"], language="pl"), taste)["score"] == 1.2
    assert match(entry(genres=["Crime"], language="pl"), taste) is None


def test_what_they_already_have_comes_first():
    taste = build_taste([], {})
    mine = uuid.uuid4()
    assert match(entry(item_id=mine, status="watching", media_type="show"), taste)["score"] > \
        match(entry(item_id=mine, status="want_to_watch"), taste)["score"] > 3


class FakeClient:
    def __init__(self):
        self.calls = []

    async def movie_with_releases(self, tmdb_id):
        self.calls.append(tmdb_id)
        if tmdb_id == "2":
            raise httpx.ConnectError("down")
        return {"signals": signals(makers=["Ann"])}, []


def test_tailor_looks_titles_up_once_and_survives_failures(monkeypatch):
    client = FakeClient()
    monkeypatch.setattr(upcoming, "client", client)
    monkeypatch.setattr(upcoming_taste, "_known", {})
    items = [item("1", rating=5), item("2", rating=5), item("3", status="dropped"), item("4", media_type="vinyl")]

    async def twice():
        await tailor([entry(makers=["Ann"])], items)
        return await tailor([entry("5"), entry("6", makers=["Ann"])], items)

    got = asyncio.run(twice())
    assert [e["external_id"] for e in got] == ["5", "6"]  # order is left alone
    assert got[0]["match"] is None and got[1]["match"]["reason"] == "From Ann, who made Title 1."
    assert client.calls == ["1", "2", "2"]  # only the failed one is tried again
