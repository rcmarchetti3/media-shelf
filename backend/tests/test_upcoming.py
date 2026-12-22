import asyncio
import uuid
from datetime import date, timedelta

import httpx
import pytest

from app.models import CollectionItem
from app.services import upcoming
from app.services.external.tmdb import TMDBClient, _movie_details, _show_details
from app.services.recommendations import _candidate_line
from app.services.upcoming import (
    BY_KEY,
    PREF_KEY,
    as_candidate,
    best_matches,
    build_service,
    chosen,
    coming_soon,
    merge,
    movie_date,
    personalize,
    show_date,
)

TODAY = date(2026, 12, 22)
NETFLIX = BY_KEY["netflix"]


def day(n):
    return (TODAY + timedelta(days=n)).isoformat()


def movie(ext="1", title="Film", released="", genres=()):
    return _movie_details(
        {"id": int(ext), "title": title, "release_date": released, "genres": [{"name": g} for g in genres]}
    )


def show(ext="1", title="Show", first="", genres=()):
    return _show_details(
        {"id": int(ext), "name": title, "first_air_date": first, "genres": [{"name": g} for g in genres]}
    )


def us(*releases):
    return [{"iso_3166_1": "GB", "release_dates": [{"type": 4, "release_date": day(1)}]},
            {"iso_3166_1": "US", "release_dates": [
                {"type": t, "release_date": f"{d}T00:00:00.000Z", "note": note} for t, d, note in releases]}]


def item(ext, media_type="movie", status="want_to_watch", rating=None, genres=()):
    return CollectionItem(
        id=uuid.uuid4(), media_type=media_type, title=ext, status=status, rating=rating,
        is_favorite=False, external_id=ext, metadata_={"genres": list(genres)}, tags=[],
    )


# --- dates -------------------------------------------------------------------


def test_movie_uses_this_countrys_digital_date():
    assert movie_date(movie(), us((4, day(20), "Netflix")), NETFLIX, False, TODAY) == (
        date.fromisoformat(day(20)), "streaming")


def test_movie_note_naming_the_service_beats_an_earlier_rental():
    got = movie_date(movie(), us((3, day(-60), ""), (4, day(5), ""), (4, day(40), "Netflix")), NETFLIX, False, TODAY)
    assert got == (date.fromisoformat(day(40)), "streaming")


def test_theatrical_film_with_an_unnamed_home_release_is_only_digital():
    got = movie_date(movie(), us((3, day(-60), ""), (4, day(5), "")), NETFLIX, False, TODAY)
    assert got == (date.fromisoformat(day(5)), "digital")


def test_movie_with_only_a_theater_date_says_so_until_it_opens():
    assert movie_date(movie(), us((3, day(30), "")), NETFLIX, False, TODAY)[1] == "theaters"
    assert movie_date(movie(), us((3, day(-3), "")), NETFLIX, False, TODAY) is None


def test_movie_without_country_dates_falls_back_to_its_release_date():
    assert movie_date(movie(released=day(9)), [], NETFLIX, False, TODAY) == (
        date.fromisoformat(day(9)), "streaming")
    assert movie_date(movie(released=""), [], NETFLIX, False, TODAY) is None
    assert movie_date(movie(released=day(400)), [], NETFLIX, False, TODAY) is None


def test_show_takes_the_next_premiere_then_one_just_out():
    seasons = [{"season_number": 0, "air_date": day(1)}, {"season_number": 1, "air_date": day(-400)},
               {"season_number": 2, "air_date": day(-5)}, {"season_number": 3, "air_date": day(50)},
               {"season_number": 4, "air_date": None}]
    assert show_date(show(), seasons, TODAY) == (date.fromisoformat(day(50)), 3)
    assert show_date(show(), seasons[:3], TODAY) == (date.fromisoformat(day(-5)), 2)
    # Mid-season: nothing premieres, so it isn't news
    assert show_date(show(first=day(-400)), seasons[:2], TODAY) is None
    assert show_date(show(first=day(7)), [], TODAY) == (date.fromisoformat(day(7)), 1)


# --- building from TMDB ------------------------------------------------------


class FakeTMDB(TMDBClient):
    """Answers paths like TMDB does, and records what was asked."""

    def __init__(self, answers):
        super().__init__(rate_limit=0)
        self.answers, self.calls = answers, []

    async def get(self, path, params=None):
        self.calls.append((path, params))
        answer = self.answers(path, params)
        if isinstance(answer, Exception):
            raise answer
        return answer


def netflix_answers(path, params):
    if path == "/search/company":
        return {"results": [{"id": 178464, "name": "Netflix"}, {"id": 5, "name": "Netflix Fan Club"}]}
    if path == "/discover/movie":
        return {"results": [{"id": 1}, {"id": 2}, {"id": 3}] if "with_companies" in params else []}
    if path == "/discover/tv":
        return {"results": [{"id": 9}]}
    if path == "/movie/1":
        return {"id": 1, "title": "Heist", "release_date": day(10), "genres": [{"name": "Crime"}]}
    if path == "/movie/2":
        return {"id": 2, "title": "Whales", "release_date": day(12), "genres": [{"name": "Documentary"}]}
    if path == "/tv/9":
        return {"id": 9, "name": "Saga", "first_air_date": day(-500), "seasons": [],
                "next_episode_to_air": {"season_number": 2, "episode_number": 1, "air_date": day(15)}}
    return httpx.ConnectError("down")


def test_build_service_finds_movies_documentaries_and_new_seasons():
    tmdb = FakeTMDB(netflix_answers)
    got = asyncio.run(build_service(NETFLIX, tmdb, TODAY))
    assert [(e["media_type"], e["title"], e["date"], e["season"]) for e in got] == [
        ("movie", "Heist", day(10), None),
        ("documentary", "Whales", day(12), None),  # movie 3's lookup failed, so it's just left out
        ("show", "Saga", day(15), 2),
    ]
    by_company = [p["with_companies"] for path, p in tmdb.calls if path == "/discover/movie" and "with_companies" in p]
    assert set(by_company) == {"178464"}
    assert all(p["with_networks"] == "213" for path, p in tmdb.calls if path == "/discover/tv")
    # Each title is looked up once, though several lists name it
    assert len([1 for path, _ in tmdb.calls if path == "/movie/1"]) == 1


@pytest.fixture
def cache(monkeypatch):
    monkeypatch.setattr(upcoming, "_cache", {})
    monkeypatch.setattr(upcoming, "today_local", lambda: TODAY)


def test_coming_soon_caches_and_names_what_it_could_not_reach(cache, monkeypatch):
    built = []

    async def build(service, _client, _today):
        built.append(service.key)
        if service.key == "hulu":
            raise httpx.ConnectError("down")
        return [{**movie("1"), "date": day(3), "date_kind": "streaming", "season": None}]

    monkeypatch.setattr(upcoming, "build_service", build)

    async def twice():
        await coming_soon(["netflix", "hulu"])
        return await coming_soon(["netflix", "hulu"])

    entries, unavailable = asyncio.run(twice())
    assert [e["services"] for e in entries] == [["Netflix"]]
    assert unavailable == ["Hulu"]
    assert sorted(built) == ["hulu", "netflix"]


def test_merge_orders_soonest_first_then_just_out():
    def e(ext, n):
        return {**movie(ext), "date": day(n), "date_kind": "streaming", "season": None}

    got = merge({"netflix": [e("1", 30), e("2", -9), e("3", 2)], "hulu": [e("1", 30), e("4", -1), e("5", -40)]}, TODAY)
    assert [x["external_id"] for x in got] == ["3", "1", "4", "2"]
    assert got[1]["services"] == ["Netflix", "Hulu"]


# --- per person --------------------------------------------------------------


def test_chosen_ignores_unknown_services():
    assert chosen(None) == []
    assert chosen({PREF_KEY: ["hulu", "blockbuster", "netflix"]}) == ["netflix", "hulu"]


def entry(details, media_type=None):
    e = {**details, "date": day(3), "date_kind": "streaming", "season": 2, "services": ["Netflix"], "year": "2027"}
    return {**e, "media_type": media_type or e["media_type"]}


def test_personalize_keeps_new_seasons_but_not_seen_or_dropped():
    entries = [entry(movie("1")), entry(movie("2")), entry(movie("3")), entry(movie("4"), "documentary"),
               entry(show("5")), entry(show("6")), entry(movie("7"))]
    items = [item("1"), item("2", status="watched"), item("5", "show", "watching"), item("6", "show", "dropped")]
    got = personalize(entries, items, passed={("movie", "3"), ("movie", "4")})
    assert [(e["external_id"], e["status"]) for e in got] == [("1", "want_to_watch"), ("5", "watching"), ("7", None)]
    assert got[0]["item_id"] == items[0].id and got[2]["item_id"] is None


def test_best_matches_follow_liked_genres_and_skip_what_they_have():
    entries = personalize(
        [entry(movie("1", genres=["Romance"])), entry(movie("2", genres=["Crime"])), entry(movie("3", genres=["Crime"])),
         entry(movie("4", genres=["Western"]))],
        [item("3", genres=["Crime"])], set())
    library = [item("8", status="watched", rating=5, genres=["Crime"]), item("9", status="watched", genres=["Romance"])]
    assert [e["external_id"] for e in best_matches(entries, library, 6)] == ["2", "1"]


def test_candidate_line_tells_the_model_when_and_where(cache):
    c = as_candidate(entry(show("5", "Saga", genres=["Drama"])))
    assert _candidate_line(0, c) == f"0. [show] Saga (2027) — season 2 coming to Netflix on {day(3)}; Drama"
