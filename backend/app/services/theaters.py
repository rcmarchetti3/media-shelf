"""Movie theater suggestions: ones already on the shelf, then OpenStreetMap's via Photon.

photon.komoot.io is a free public server meant for light use, so answers are cached
and a slow or failed search only means fewer suggestions.
"""

import logging
import time

import httpx

from app.config import settings

log = logging.getLogger(__name__)

PHOTON_URL = "https://photon.komoot.io/api/"
TIMEOUT_SECONDS = 4.0
CACHE_SECONDS = 24 * 60 * 60
CACHE_SIZE = 500
MIN_QUERY = 3  # shorter ones only search the shelf
MAX_RESULTS = 8

BOROUGHS = {"Brooklyn", "Queens", "Manhattan", "The Bronx", "Bronx", "Staten Island"}
STATES = {
    "Alabama": "AL", "Alaska": "AK", "Arizona": "AZ", "Arkansas": "AR", "California": "CA",
    "Colorado": "CO", "Connecticut": "CT", "Delaware": "DE", "District of Columbia": "DC",
    "Florida": "FL", "Georgia": "GA", "Hawaii": "HI", "Idaho": "ID", "Illinois": "IL",
    "Indiana": "IN", "Iowa": "IA", "Kansas": "KS", "Kentucky": "KY", "Louisiana": "LA",
    "Maine": "ME", "Maryland": "MD", "Massachusetts": "MA", "Michigan": "MI", "Minnesota": "MN",
    "Mississippi": "MS", "Missouri": "MO", "Montana": "MT", "Nebraska": "NE", "Nevada": "NV",
    "New Hampshire": "NH", "New Jersey": "NJ", "New Mexico": "NM", "New York": "NY",
    "North Carolina": "NC", "North Dakota": "ND", "Ohio": "OH", "Oklahoma": "OK", "Oregon": "OR",
    "Pennsylvania": "PA", "Rhode Island": "RI", "South Carolina": "SC", "South Dakota": "SD",
    "Tennessee": "TN", "Texas": "TX", "Utah": "UT", "Vermont": "VT", "Virginia": "VA",
    "Washington": "WA", "West Virginia": "WV", "Wisconsin": "WI", "Wyoming": "WY",
}

_cache: dict[str, tuple[float, list[dict]]] = {}


def _suggestion(name: str, place: str = "", from_shelf: bool = False) -> dict:
    """``value`` is what gets saved; it names the town because chains repeat ("AMC")."""
    value = f"{name}, {place}" if place else name
    return {"value": value[:200], "name": name, "place": place or None, "from_shelf": from_shelf}


def _place(p: dict) -> str:
    town = p.get("city") or p.get("locality") or p.get("district") or p.get("county") or ""
    if town == "New York" and p.get("district") in BOROUGHS:
        town = p["district"]
    state = STATES.get(p.get("state", ""), p.get("state", ""))
    return " ".join(part for part in (town, state) if part)


def parse_photon(data: dict) -> list[dict]:
    found = []
    for feature in data.get("features") or []:
        p = feature.get("properties") or {}
        if p.get("name") and p.get("countrycode", "US") == "US":
            found.append(_suggestion(p["name"], _place(p)))
    return found


async def _ask_photon(client: httpx.AsyncClient, q: str) -> list[dict]:
    params = {
        "q": q, "osm_tag": "amenity:cinema", "countrycode": "US", "lang": "en", "limit": 10,
        "lat": settings.THEATERS_LAT, "lon": settings.THEATERS_LON,
    }
    response = await client.get(PHOTON_URL, params=params)
    response.raise_for_status()
    return parse_photon(response.json())


def _matches(q: str, suggestion: dict) -> bool:
    return all(word in suggestion["value"].lower() for word in q.split())


async def _find(client: httpx.AsyncClient, q: str) -> list[dict]:
    """Photon guesses loosely, and a town alone finds little: "southbury" gives a theater in
    Minnesota, "cinema southbury" the right one, and Bethesda's only comes up as "theatre"."""
    guesses = []
    for query in (q, f"cinema {q}", f"theatre {q}"):
        found = await _ask_photon(client, query)
        if any(_matches(q, s) for s in found):
            return sorted(found, key=lambda s: not _matches(q, s))
        guesses = guesses or found
    return guesses  # a misspelled name, most likely


async def search_photon(q: str, transport: httpx.AsyncBaseTransport | None = None) -> list[dict]:
    key = " ".join(q.lower().split())
    if len(key) < MIN_QUERY:
        return []
    hit = _cache.get(key)
    if hit and time.monotonic() - hit[0] < CACHE_SECONDS:
        return hit[1]
    try:
        async with httpx.AsyncClient(
            timeout=TIMEOUT_SECONDS,
            headers={"User-Agent": "MediaShelf/1.0 (self-hosted)"},
            transport=transport,
        ) as client:
            found = await _find(client, key)
    except (httpx.HTTPError, ValueError) as e:
        log.warning("Theater search failed: %s", type(e).__name__)
        return []
    if len(_cache) >= CACHE_SIZE:
        _cache.pop(next(iter(_cache)))
    _cache[key] = (time.monotonic(), found)
    return found


def merge(q: str, used: list[str], found: list[dict]) -> list[dict]:
    """Shelf theaters matching every word typed, then the rest, without repeats."""
    words = q.lower().split()
    shelf = [_suggestion(t, from_shelf=True) for t in used if all(w in t.lower() for w in words)]
    out, seen = [], set()
    for s in shelf + found:
        key = "".join(c for c in s["value"].lower() if c.isalnum())
        if key not in seen:
            seen.add(key)
            out.append(s)
    return out[:MAX_RESULTS]
