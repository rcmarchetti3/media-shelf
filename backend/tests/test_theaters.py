"""Theater suggestions from the shelf and from Photon."""

import asyncio

import httpx
import pytest

from app.services import theaters


def feature(name, **props):
    return {"properties": {"name": name, "countrycode": "US", **props}}


NITEHAWK = feature("Nitehawk", city="New York", district="Brooklyn", state="New York")
RIVERVIEW = feature(
    "Riverview Cinemas", city="Southbury", district="South Britain", state="Connecticut"
)


@pytest.fixture(autouse=True)
def empty_cache():
    theaters._cache.clear()


def search(q, handler):
    asked = []

    def record(request):
        asked.append(request.url.params["q"])
        return handler(request)

    found = asyncio.run(theaters.search_photon(q, transport=httpx.MockTransport(record)))
    return found, asked


def test_names_the_town_and_borough():
    data = {"features": [NITEHAWK, RIVERVIEW, feature("AMC", state="Maryland")]}
    assert [s["value"] for s in theaters.parse_photon(data)] == [
        "Nitehawk, Brooklyn NY", "Riverview Cinemas, Southbury CT", "AMC, MD",
    ]


def test_skips_nameless_and_foreign_places():
    data = {"features": [{"properties": {"city": "Boston"}}, feature("Cineworld", countrycode="GB")]}
    assert theaters.parse_photon(data) == []


def test_a_town_alone_is_searched_again_with_cinema():
    def handler(request):
        elsewhere = feature("Southbridge Crossing", city="Shakopee", state="Minnesota")
        hits = [elsewhere, RIVERVIEW] if request.url.params["q"].startswith("cinema ") else [elsewhere]
        return httpx.Response(200, json={"features": hits})

    found, asked = search("Southbury", handler)
    assert asked == ["southbury", "cinema southbury"]
    assert found[0]["value"] == "Riverview Cinemas, Southbury CT"


def test_a_misspelled_name_keeps_the_first_guesses():
    found, asked = search("nitehwak", lambda r: httpx.Response(200, json={"features": [NITEHAWK]}))
    assert asked == ["nitehwak", "cinema nitehwak", "theatre nitehwak"]
    assert found[0]["value"] == "Nitehawk, Brooklyn NY"


def test_answers_are_cached_but_failures_are_not():
    assert search("nitehawk", lambda r: httpx.Response(503)) == ([], ["nitehawk"])
    ok = lambda r: httpx.Response(200, json={"features": [NITEHAWK]})  # noqa: E731
    found, asked = search("nitehawk", ok)
    assert (len(found), asked) == (1, ["nitehawk"])
    assert search(" Nitehawk ", ok) == (found, [])


def test_a_timeout_gives_no_suggestions():
    def handler(request):
        raise httpx.ReadTimeout("slow")

    assert search("nitehawk", handler)[0] == []


def test_short_queries_stay_on_the_server():
    assert search("ni", lambda r: httpx.Response(500)) == ([], [])


def test_shelf_theaters_come_first_without_repeats():
    found = theaters.parse_photon({"features": [RIVERVIEW, NITEHAWK]})
    out = theaters.merge("ni", ["Nitehawk, Brooklyn NY", "IFC Center"], found)
    assert [(s["value"], s["from_shelf"]) for s in out] == [
        ("Nitehawk, Brooklyn NY", True), ("Riverview Cinemas, Southbury CT", False),
    ]


def test_no_query_lists_every_shelf_theater():
    assert [s["name"] for s in theaters.merge("", ["IFC Center", "AMC"], [])] == ["IFC Center", "AMC"]
