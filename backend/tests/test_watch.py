import asyncio
import random
import uuid
from datetime import UTC, datetime

import httpx

from app.models import CollectionItem
from app.models.recommendation_feedback import RecommendationFeedback
from app.services.external.ollama import OllamaUnavailable
from app.services.watch import (
    NEW_ASKED,
    build_pool,
    build_prompt,
    fit_to_budget,
    match_result,
    pick_schema,
    suggestions,
    title_from_item,
    title_line,
)
from app.services.watch_jobs import MESSAGES, NO_NEW_FOUND, NOTHING_LINED_UP, avoid_sets, choose, taste_text
from app.services.watch_picks import pack, pick_out, unpack

NOW = datetime(2026, 12, 19, tzinfo=UTC)


def item(title, media_type="movie", status="want_to_watch", rating=None, fav=False, ext=None, meta=None, added=None):
    return CollectionItem(
        id=uuid.uuid4(), media_type=media_type, title=title, status=status, rating=rating,
        is_favorite=fav, external_id=ext, metadata_=meta or {}, tags=[],
        added_at=added or datetime(2026, 10, 1),
    )


def tmdb(title, ext, media_type="movie", year="2020"):
    return {"external_id": ext, "title": title, "media_type": media_type, "year": year,
            "image_url": f"https://img/{ext}.jpg", "metadata": {"tmdb_id": int(ext), "overview": f"About {title}"}}


# --- pool and prompt ---------------------------------------------------------


def test_pool_is_lined_up_then_loved_rewatches_of_the_kind_asked():
    items = [
        item("Want"), item("Seen meh", status="watched", rating=3), item("Seen loved", status="watched", rating=5),
        item("Fav", status="watched", fav=True), item("Show on", "show", status="watching"),
        item("Doc", "documentary"), item("Dropped", "show", status="dropped"), item("LP", "vinyl", status="owned"),
    ]
    movies = [t.title for t in build_pool(items, "movie", random.Random(1))]
    assert sorted(movies[:2]) == ["Doc", "Want"]
    assert sorted(movies[2:]) == ["Fav", "Seen loved"]
    assert [t.title for t in build_pool(items, "show", random.Random(1))] == ["Show on"]
    assert len(build_pool(items, "any", random.Random(1))) == 5


def test_title_lines_say_where_each_one_stands():
    want = title_from_item(item("Heat", ext="1", meta={"release_date": "1995-12-15", "runtime": 170,
                                                        "genres": ["Crime"], "director": "Michael Mann"}))
    assert title_line(0, want, NOW) == "0. [movie] Heat (1995) · Crime · dir. Michael Mann · 2h 50m · on their list 2 months"
    show = title_from_item(item("Severance", "show", status="watching", meta={"current_season": 2, "total_seasons": 3}))
    assert title_line(1, show, NOW).endswith("watching, on season 2 of 3")
    loved = title_from_item(item("Up", status="watched", rating=5, fav=True))
    assert title_line(2, loved, NOW).endswith("seen it ★5 fav (rewatch)")


def test_fit_to_budget_drops_rewatches_first():
    pool = build_pool([item(f"Want {i}") for i in range(3)] + [item(f"Loved {i}", status="watched", rating=5) for i in range(3)],
                      "movie", random.Random(1))
    one = len(title_line(0, pool[0], NOW)) + 1
    kept = fit_to_budget(pool, NOW, budget=one * 4)
    assert [t.rewatch for t in kept].count(False) == 3
    assert len(kept) == 4


def test_schema_and_prompt_follow_the_source():
    assert set(pick_schema("mine", 4, "any")["properties"]) == {"picks"}
    assert set(pick_schema("new", 0, "any")["properties"]) == {"new"}
    both = pick_schema("both", 10, "show")
    assert set(both["properties"]) == {"picks", "new"}
    assert both["properties"]["new"]["items"]["properties"]["type"]["enum"] == ["show"]
    assert both["properties"]["new"]["minItems"] == NEW_ASKED["both"]
    pool = build_pool([item("Heat")], "movie", random.Random(1))
    system, user = build_prompt("short and funny", "movie", "both", pool, "Movies: 3 owned", NOW)
    assert "Also:" in system
    assert user.startswith("Request: short and funny\nThey want a movie")
    assert "Lined up:\n0. [movie] Heat" in user
    _, user = build_prompt("", "any", "new", [], "", NOW)
    assert "surprise them" in user and "Lined up" not in user


# --- new titles ----------------------------------------------------------------


def test_suggestions_keep_only_kinds_asked_and_dedupe():
    raw = {"new": [
        {"title": "Arrival", "year": 2016, "type": "movie", "reason": "*Smart* sci-fi."},
        {"title": "arrival", "year": 2016, "type": "movie", "reason": "dup"},
        {"title": "Dark", "year": 2017, "type": "show", "reason": "x"},
        {"title": "", "year": 2000, "type": "movie", "reason": "x"},
    ]}
    assert [s["title"] for s in suggestions(raw, "movie")] == ["Arrival"]
    assert suggestions(raw, "movie")[0]["reason"] == "Smart sci-fi."
    assert [s["title"] for s in suggestions(raw, "any")] == ["Arrival", "Dark"]


def test_match_result_wants_the_same_title_near_the_year():
    wanted = {"title": "Dune", "year": 2021}
    results = [tmdb("Dune", "841", year="1984"), tmdb("Dune", "438631", year="2021")]
    assert match_result(wanted, results)["external_id"] == "438631"
    assert match_result({"title": "Dune", "year": None}, results)["external_id"] == "841"
    assert match_result({"title": "Made Up Film", "year": 2020}, results) is None
    assert match_result({"title": "Dune", "year": 1999}, results) is None


# --- choose --------------------------------------------------------------------


class FakeClient:
    def __init__(self, answer=None, error=None, configured=True):
        self.answer, self.error, self.is_configured = answer, error, configured
        self.calls, self.system, self.user, self.schema = 0, None, None, None

    async def chat_json(self, system, user, schema):
        self.calls += 1
        self.system, self.user, self.schema = system, user, schema
        if self.error:
            raise self.error
        return self.answer(user) if callable(self.answer) else self.answer, {}


def fake_search(catalog):
    async def search(media_type, title):
        return [r for r in catalog if r["media_type"] == media_type and r["title"].lower() == title.lower()]
    return search


def run(prompt, kind, source, pool, client, **kw):
    async def go():
        return await choose(prompt, kind, source, pool, client=client, lock=kw.pop("lock", asyncio.Lock()),
                            now=NOW, rng=random.Random(1), **kw)
    return asyncio.run(go())


def by_line(user, title):
    """The list number the prompt gave a title."""
    for line in user.splitlines():
        if line.split(". [", 1)[-1].split("] ", 1)[-1].startswith(title + " ") or line.endswith("] " + title):
            return int(line.split(".", 1)[0])
    raise AssertionError(title)


def test_mine_uses_list_numbers_only():
    pool = build_pool([item("Heat"), item("Ronin"), item("Thief")], "movie", random.Random(1))
    client = FakeClient(lambda user: {"picks": [
        {"title": by_line(user, "Thief"), "reason": "Mann at his coolest."},
        {"title": 99, "reason": "invented"},
    ]})
    result = run("a heist", "movie", "mine", pool, client)
    assert [(p["source"], p["title"].title, p["reason"]) for p in result["picks"]] == [("list", "Thief", "Mann at his coolest.")]
    assert result["fallback"] is False
    assert set(client.schema["properties"]) == {"picks"}


def test_new_titles_must_be_real_and_not_already_known():
    catalog = [tmdb("Arrival", "329865", year="2016"), tmdb("Heat", "949", year="1995"),
               tmdb("Dark", "70523", "show", "2017")]
    client = FakeClient({"new": [
        {"title": "Arrival", "year": 2016, "type": "movie", "reason": "Quiet, clever sci-fi."},
        {"title": "Heat", "year": 1995, "type": "movie", "reason": "already seen"},
        {"title": "Not A Real Movie", "year": 2020, "type": "movie", "reason": "made up"},
        {"title": "Dark", "year": 2017, "type": "show", "reason": "passed on"},
    ]})
    items = [item("Heat", status="watched", ext="949")]
    feedback = [RecommendationFeedback(media_type="show", external_id="70523", title="Dark", kind="not_interested")]
    keys, titles = avoid_sets(items, feedback)
    result = run("", "any", "new", [], client, search=fake_search(catalog), avoid_keys=keys, avoid_titles=titles)
    assert [(p["source"], p["result"]["title"]) for p in result["picks"]] == [("new", "Arrival")]
    assert result["picks"][0]["reason"] == "Quiet, clever sci-fi."


def test_both_mixes_and_says_when_nothing_new_turned_up():
    pool = build_pool([item("Heat")], "movie", random.Random(1))
    catalog = [tmdb("Arrival", "1", year="2016")]
    answer = {"picks": [{"title": 0, "reason": "lined up"}],
              "new": [{"title": "Arrival", "year": 2016, "type": "movie", "reason": "new"}]}
    result = run("x", "movie", "both", pool, FakeClient(answer), search=fake_search(catalog))
    assert [p["source"] for p in result["picks"]] == ["list", "new"]
    assert result["message"] is None
    result = run("x", "movie", "both", pool, FakeClient(answer), search=fake_search([]))
    assert [p["source"] for p in result["picks"]] == ["list"]
    assert result["message"] == NO_NEW_FOUND


def test_both_with_an_empty_list_only_asks_for_new():
    client = FakeClient({"new": []})
    run("x", "any", "both", [], client, search=fake_search([]))
    assert set(client.schema["properties"]) == {"new"}


def test_without_tmdb_new_falls_back_and_both_sticks_to_the_list():
    pool = build_pool([item("Heat")], "movie", random.Random(1))
    result = run("x", "movie", "new", pool, FakeClient({}))
    assert result["fallback"] and result["message"].startswith(MESSAGES["no_tmdb"])
    client = FakeClient({"picks": [{"title": 0, "reason": "ok"}]})
    result = run("x", "movie", "both", pool, client)
    assert set(client.schema["properties"]) == {"picks"}
    assert [p["title"].title for p in result["picks"]] == ["Heat"]


def test_offline_falls_back_to_up_next_never_rewatches():
    pool = build_pool([item("Heat"), item("Up", status="watched", rating=5)], "movie", random.Random(1))
    result = run("x", "movie", "mine", pool, FakeClient(error=OllamaUnavailable("x")))
    assert result["fallback"] is True
    assert result["message"] == MESSAGES["offline"] + ", so here are a few from your Up Next."
    assert [p["title"].title for p in result["picks"]] == ["Heat"]


def test_busy_falls_back_without_calling():
    async def go():
        lock = asyncio.Lock()
        await lock.acquire()
        client = FakeClient({})
        result = await choose("x", "any", "mine", build_pool([item("Heat")], "any", random.Random(1)),
                              client=client, lock=lock, now=NOW, rng=random.Random(1))
        return result, client.calls
    result, calls = asyncio.run(go())
    assert result["message"].startswith(MESSAGES["busy"]) and calls == 0


def test_nothing_lined_up_for_mine():
    result = run("x", "any", "mine", [], FakeClient({}))
    assert result == {"picks": [], "fallback": False, "message": NOTHING_LINED_UP}


def test_tmdb_errors_skip_that_title():
    async def flaky(media_type, title):
        if title == "Boom":
            raise httpx.ConnectError("down")
        return [tmdb(title, "5")]
    answer = {"new": [{"title": "Boom", "year": 2020, "type": "movie", "reason": "a"},
                      {"title": "Fine", "year": 2020, "type": "movie", "reason": "b"}]}
    result = run("x", "movie", "new", [], FakeClient(answer), search=flaky)
    assert [p["result"]["title"] for p in result["picks"]] == ["Fine"]


def test_taste_text_has_only_watch_types_and_passes():
    items = [item("Heat", status="watched", rating=5), item("LP", "vinyl", status="owned")]
    feedback = [RecommendationFeedback(media_type="movie", external_id="1", title="Cats", kind="not_interested"),
                RecommendationFeedback(media_type="vinyl", external_id="2", title="Noise", kind="not_interested")]
    text = taste_text(items, feedback, "any", random.Random(1))
    assert "Heat" in text and "LP" not in text
    assert text.endswith("Passed on: Cats")


# --- saved picks -----------------------------------------------------------------


def test_pack_and_unpack_round_trip():
    heat, up = item("Heat"), item("Up", status="watched", rating=5)
    result = {"picks": [
        {"source": "list", "title": title_from_item(heat), "reason": "r1"},
        {"source": "list", "title": title_from_item(up), "reason": "r2"},
        {"source": "new", "result": tmdb("Arrival", "1"), "reason": "r3"},
    ], "fallback": False, "message": None}
    saved = pack(result, "cozy", "any", "both", NOW)
    assert saved["picks"][1]["rewatch"] is True
    out = unpack(saved, [heat, up], set())
    assert [(p["source"], (p["title"].title if p["title"] else p["result"]["title"])) for p in out["picks"]] == [
        ("list", "Heat"), ("list", "Up"), ("new", "Arrival")]
    assert out["prompt"] == "cozy"


def test_unpack_drops_watched_removed_and_waved_off_and_links_added():
    heat = item("Heat")
    gone = item("Gone")
    result = {"picks": [
        {"source": "list", "title": title_from_item(heat), "reason": None},
        {"source": "list", "title": title_from_item(gone), "reason": None},
        {"source": "new", "result": tmdb("Arrival", "1"), "reason": None},
        {"source": "new", "result": tmdb("Cats", "2"), "reason": None},
    ], "fallback": False, "message": None}
    saved = pack(result, "", "any", "both", NOW)
    heat.status = "watched"
    added = item("Arrival", ext="1")
    out = unpack(saved, [heat, added], {("movie", "2")})
    assert len(out["picks"]) == 1
    only = pick_out(out["picks"][0])
    assert only["source"] == "new" and only["item_id"] == added.id and only["status"] == "want_to_watch"
    assert unpack(saved, [heat], {("movie", "1"), ("movie", "2")}) is None
    assert unpack(None, [], set()) is None


def test_pick_out_for_a_new_title_carries_what_adding_needs():
    out = pick_out({"source": "new", "result": tmdb("Arrival", "329865", year="2016"), "reason": "why"})
    assert out["item_id"] is None and out["external_id"] == "329865" and out["year"] == "2016"
    assert out["metadata"]["tmdb_id"] == 329865 and out["overview"] == "About Arrival"
