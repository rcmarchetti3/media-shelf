"""Collection search forgives a title that is remembered slightly wrong."""

import pytest

from app.services.title_match import matching_ids

PICKPOCKET = "The Only Living Pickpocket in New York"
TITLES = [
    PICKPOCKET,
    "The Last Samurai",
    "Last Night in Soho",
    "Living",
    "Synecdoche, New York",
    "Johnny English",
    "Amélie",
    "Schindler's List",
    "Fast & Furious",
    "Star Wars: The Force Awakens",
    "WALL·E",
    "100% Wolf",
]


def search(q):
    return matching_ids(q, [(t, t) for t in TITLES])


@pytest.mark.parametrize("q", [
    "last living pickpocket in ny",
    "the last living pickpocket in ny",
    "only living pickpocket in ny",
    "pickpocket new york",
    "pickpoket",
    "pickpocket",
    "PICKPOCKET ",
])
def test_the_pickpocket_movie_is_found(q):
    assert search(q) == [PICKPOCKET]


@pytest.mark.parametrize("q,expected", [
    ("amelie", ["Amélie"]),
    ("schindlers list", ["Schindler's List"]),
    ("fast and furious", ["Fast & Furious"]),
    ("force awakens star wars", ["Star Wars: The Force Awakens"]),
    ("lost samurai", ["The Last Samurai"]),
    ("wall·e", ["WALL·E"]),
    ("%", ["100% Wolf"]),
])
def test_spelling_and_order(q, expected):
    assert search(q) == expected


def test_a_short_form_adds_to_what_the_letters_match():
    assert search("ny") == [PICKPOCKET, "Synecdoche, New York", "Johnny English"]


def test_part_of_a_word_still_matches_while_typing():
    assert search("pocket") == [PICKPOCKET]
    assert search("last") == ["The Last Samurai", "Last Night in Soho"]


@pytest.mark.parametrize("q", ["blade runner", "the of in", "???", "last airbender"])
def test_an_unrelated_search_finds_nothing(q):
    assert search(q) == []


def test_an_empty_collection():
    assert matching_ids("anything", []) == []
