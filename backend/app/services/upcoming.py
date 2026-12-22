"""What's coming to the streaming services someone picked, from TMDB.

TMDB's "where to watch" data mostly covers titles that are already out, so an
upcoming title is tied to a service by who makes it: a show by its network
(Netflix, HBO), a movie by its studio (Netflix, Apple Studios). Movies
"where to watch" does list are added to those. Studio films that reach a
service months after theaters have no announced date there, so they're not
guessed at.

Every title is then looked up for its date in WATCH_REGION: a movie's digital
release, a show's season premiere. Results are cached per service, shared by
everyone; what a person already has or waved off is applied when they ask.
"""

import asyncio
import logging
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import httpx

from app.config import settings
from app.models.collection_item import CollectionItem
from app.services.external.tmdb import TMDBClient
from app.services.plays import WANT_STATUSES
from app.services.taste import item_genres
from app.services.tmdb_genres import catalog_type

log = logging.getLogger(__name__)

PREF_KEY = "streaming_services"


@dataclass(frozen=True)
class Service:
    key: str
    name: str
    networks: tuple[int, ...]  # TMDB network ids, for shows
    providers: tuple[int, ...]  # TMDB watch-provider ids, for movies already listed
    # Company names, looked up on TMDB, for movies. Empty: TMDB has none for the
    # service, so its movies come from where-to-watch alone
    studios: tuple[str, ...]


SERVICES = (
    Service("netflix", "Netflix", (213,), (8, 1796), ("Netflix",)),
    Service("prime", "Prime Video", (1024,), (9, 2100), ("Amazon Studios", "Amazon MGM Studios")),
    Service("disney", "Disney+", (2739,), (337,), ("Disney Branded Television", "Disney Television Animation")),
    Service("hulu", "Hulu", (453,), (15,), ()),
    # HBO's own shows are filed under HBO, not the app
    Service("hbo", "HBO Max", (49, 3186, 6783, 8304), (1899,), ("HBO", "HBO Films", "HBO Max", "HBO Sports Documentaries")),
    Service("apple", "Apple TV", (2552,), (350,), ("Apple Studios",)),
    Service("paramount", "Paramount+", (4330, 6631), (2303, 2616), ("Paramount+",)),
    Service("peacock", "Peacock", (3353,), (386, 387), ()),
)
BY_KEY = {s.key: s for s in SERVICES}

HORIZON = timedelta(days=180)
# Something that landed in the last two weeks is still news
JUST_OUT = timedelta(days=14)
# A film can open in theaters this long before its streaming date
THEATER_WINDOW = timedelta(days=120)
PER_QUERY = 20
SKIP_SHOW_GENRES = "10763,10766,10767"  # news, soaps, talk
CACHE_TTL = timedelta(hours=12)
# After a failed refresh, serve what we have this long before trying again
RETRY_AFTER = timedelta(minutes=10)

THEATERS, DIGITAL, TV = (2, 3), 4, 6  # TMDB release types

# Its own client: a build makes dozens of lookups, and shouldn't queue up in
# front of someone's search. TMDB allows about 40 requests a second.
client = TMDBClient(rate_limit=0.03)


def _date(value) -> date | None:
    try:
        return date.fromisoformat(str(value or "")[:10])
    except ValueError:
        return None


def _in_window(d: date | None, today: date) -> bool:
    return d is not None and today - JUST_OUT <= d <= today + HORIZON


def movie_date(
    details: dict, releases: list[dict], service: Service, listed: bool, today: date
) -> tuple[date, str] | None:
    """(date, kind). None when there's no useful date. Kinds: "streaming"; "digital",
    a theatrical film's home release, often to rent first; "theaters", nothing else yet.
    ``listed``: where-to-watch already has it on the service."""
    ours = next((r for r in releases if r.get("iso_3166_1") == settings.WATCH_REGION), {})
    dated = [
        (d, r.get("type"), (r.get("note") or "").casefold())
        for r in ours.get("release_dates", [])
        if (d := _date(r.get("release_date")))
    ]
    streaming = [r for r in dated if r[1] in (DIGITAL, TV)]
    # "Netflix" in the note beats an earlier date for renting it
    named = [r for r in streaming if service.name.casefold() in r[2]]
    theaters = [r[0] for r in dated if r[1] in THEATERS]
    if named or streaming:
        when = min(named or streaming)[0]
        kind = "streaming" if named or not theaters else "digital"
    elif theaters:
        when, kind = min(theaters), "theaters"
        # Past its opening and with no streaming date, there's nothing to say
        if when < today and not listed:
            return None
    else:
        when, kind = _date(details["metadata"].get("release_date")), "streaming"
    if listed and when and when <= today:
        kind = "streaming"
    return (when, kind) if _in_window(when, today) else None


def show_date(details: dict, seasons: list[dict], today: date) -> tuple[date, int] | None:
    """(premiere date, season number): the next premiere, else one just out."""
    dated = [
        (d, s["season_number"])
        for s in seasons
        if s.get("season_number") and _in_window(d := _date(s.get("air_date")), today)
    ]
    if not dated:
        first = _date(details["metadata"].get("first_air_date"))
        return (first, 1) if _in_window(first, today) else None
    ahead = [s for s in dated if s[0] >= today]
    return min(ahead) if ahead else max(dated)


def _entry(details: dict, when: date, kind: str, season: int | None) -> dict:
    meta = details["metadata"]
    is_doc = details["media_type"] == "movie" and "Documentary" in (meta.get("genres") or [])
    released = str(meta.get("release_date") or meta.get("first_air_date") or "")
    return {
        **details,
        "media_type": "documentary" if is_doc else details["media_type"],
        "year": released[:4] or None,
        "date": when.isoformat(),
        "date_kind": kind,
        "season": season,
    }


async def _movies(service: Service, tmdb: TMDBClient, today: date) -> list[dict]:
    ahead = {
        "primary_release_date.gte": today.isoformat(),
        "primary_release_date.lte": (today + HORIZON).isoformat(),
    }
    behind = {
        "primary_release_date.gte": (today - THEATER_WINDOW).isoformat(),
        "primary_release_date.lte": (today - timedelta(days=1)).isoformat(),
    }
    on_service = {
        "with_watch_providers": "|".join(map(str, service.providers)),
        "with_watch_monetization_types": "flatrate",
        "watch_region": settings.WATCH_REGION,
    }
    found = await asyncio.gather(*(tmdb.company_ids(name) for name in service.studios))
    companies = [str(c) for ids in found for c in ids]
    queries = [tmdb.discover("movie", {**on_service, **span}) for span in (ahead, behind)]
    if companies:
        made_by = {"with_companies": "|".join(companies)}
        queries += [tmdb.discover("movie", {**made_by, **span}) for span in (ahead, behind)]
    results = [ids[:PER_QUERY] for ids in await asyncio.gather(*queries)]
    listed = {i for ids in results[:2] for i in ids}

    async def one(movie_id: str) -> dict | None:
        details, releases = await tmdb.movie_with_releases(movie_id)
        dated = movie_date(details, releases, service, movie_id in listed, today)
        return _entry(details, *dated, None) if dated else None

    return await _all(one, results)


async def _shows(service: Service, tmdb: TMDBClient, today: date) -> list[dict]:
    base = {
        "with_networks": "|".join(map(str, service.networks)),
        "without_genres": SKIP_SHOW_GENRES,
    }
    span = ((today - JUST_OUT).isoformat(), (today + HORIZON).isoformat())
    results = await asyncio.gather(
        # Brand new, then anything with episodes in the window (returning seasons)
        tmdb.discover("show", {**base, "first_air_date.gte": span[0], "first_air_date.lte": span[1]}),
        tmdb.discover("show", {**base, "air_date.gte": span[0], "air_date.lte": span[1]}),
    )

    async def one(show_id: str) -> dict | None:
        details, seasons = await tmdb.show_with_seasons(show_id)
        dated = show_date(details, seasons, today)
        return _entry(details, dated[0], "streaming", dated[1]) if dated else None

    return await _all(one, [ids[:PER_QUERY] for ids in results])


async def _all(one, results: list[list[str]]) -> list[dict]:
    """Look up each distinct id; one that fails is left out, unless they all do."""
    ids = list(dict.fromkeys(i for found in results for i in found))
    looked_up = await asyncio.gather(*(one(i) for i in ids), return_exceptions=True)
    failed = [r for r in looked_up if isinstance(r, BaseException)]
    for e in failed:
        if not isinstance(e, httpx.HTTPError):
            raise e
    if failed and len(failed) == len(ids):
        raise failed[0]
    return [r for r in looked_up if isinstance(r, dict)]


async def build_service(service: Service, tmdb: TMDBClient, today: date) -> list[dict]:
    movies, shows = await asyncio.gather(_movies(service, tmdb, today), _shows(service, tmdb, today))
    return movies + shows


# --- Cache: one entry per service, in memory ---------------------------------


@dataclass
class _Cached:
    entries: list[dict] | None = None
    expires: datetime | None = None
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)


_cache: dict[str, _Cached] = {}
_tasks: set[asyncio.Task] = set()


def today_local() -> date:
    """Release dates are calendar days where the owner lives, not UTC's."""
    return datetime.now(ZoneInfo(settings.YEAR_TZ)).date()


async def _refresh(key: str) -> list[dict] | None:
    """Rebuild one service unless someone else just did. None: failed, nothing saved."""
    slot = _cache.setdefault(key, _Cached())
    async with slot.lock:
        now = datetime.now(UTC)
        if slot.expires is None or slot.expires <= now:
            try:
                slot.entries = await build_service(BY_KEY[key], client, today_local())
                slot.expires = now + CACHE_TTL
            except httpx.HTTPError as e:
                # Not the error itself: its URL carries the API key
                log.warning("Coming soon lookup failed for %s: %s", key, type(e).__name__)
                slot.expires = now + RETRY_AFTER
        return slot.entries


async def _service_entries(key: str) -> list[dict] | None:
    slot = _cache.get(key)
    if slot and slot.entries is not None:
        if slot.expires is None or slot.expires <= datetime.now(UTC):
            # Yesterday's list now, a fresh one for next time
            task = asyncio.create_task(_refresh(key))
            _tasks.add(task)
            task.add_done_callback(_tasks.discard)
        return slot.entries
    return await _refresh(key)


def merge(by_service: dict[str, list[dict]], today: date) -> list[dict]:
    """One list, soonest first, a title on two services listed once."""
    merged: dict[tuple[str, str], dict] = {}
    for key, entries in by_service.items():
        for e in entries:
            if not _in_window(_date(e["date"]), today):  # cached a while ago
                continue
            known = merged.get((e["media_type"], e["external_id"]))
            if known:
                known["services"].append(BY_KEY[key].name)
            else:
                merged[(e["media_type"], e["external_id"])] = {**e, "services": [BY_KEY[key].name]}
    # What's ahead first, then what just landed, newest first
    ahead = sorted((e for e in merged.values() if e["date"] >= today.isoformat()), key=lambda e: e["date"])
    out = sorted((e for e in merged.values() if e["date"] < today.isoformat()), key=lambda e: e["date"], reverse=True)
    return ahead + out


async def coming_soon(keys: list[str]) -> tuple[list[dict], list[str]]:
    """Merged entries for these services, and the names of any that couldn't be reached."""
    keys = [k for k in keys if k in BY_KEY]
    found = await asyncio.gather(*(_service_entries(k) for k in keys))
    reached = {k: e for k, e in zip(keys, found) if e is not None}
    return merge(reached, today_local()), [BY_KEY[k].name for k in keys if k not in reached]


# --- Per person --------------------------------------------------------------


def chosen(preferences: dict | None) -> list[str]:
    saved = (preferences or {}).get(PREF_KEY) or []
    return [s.key for s in SERVICES if s.key in saved]


def personalize(
    entries: list[dict], items: list[CollectionItem], passed: set[tuple[str, str]]
) -> list[dict]:
    """Leave out what they've waved off, dropped or already watched. What's on
    their list, and new seasons of shows they have, stay with their status."""
    mine = {
        (catalog_type(i.media_type), i.external_id): i
        for i in items
        if i.external_id and i.media_type in ("movie", "documentary", "show")
    }
    out = []
    for e in entries:
        key = (catalog_type(e["media_type"]), e["external_id"])
        if key in passed:
            continue
        item = mine.get(key)
        if item and (
            item.status == "dropped" or (e["media_type"] != "show" and item.status not in WANT_STATUSES)
        ):
            continue
        out.append({**e, "item_id": item.id if item else None, "status": item.status if item else None})
    return out


def best_matches(entries: list[dict], items: list[CollectionItem], n: int) -> list[dict]:
    """The new-to-them entries whose genres they like most, for For You's candidates."""
    liked: dict[str, Counter] = {}
    for i in items:
        if i.status == "dropped" or i.media_type not in ("movie", "documentary", "show"):
            continue
        weight = 3 if (i.rating or 0) >= 4 or i.is_favorite else 1
        genres = liked.setdefault(catalog_type(i.media_type), Counter())
        for g in item_genres(i):
            genres[g] += weight

    def score(e: dict) -> float:
        genres = e["metadata"].get("genres") or []
        counts = liked.get(catalog_type(e["media_type"]), Counter())
        return sum(counts[g] for g in genres) / len(genres) if genres else 0.0

    fresh = [e for e in entries if e.get("item_id") is None and score(e) > 0]
    return sorted(fresh, key=score, reverse=True)[:n]


def as_candidate(e: dict) -> dict:
    """An entry shaped like For You's other candidates; ``upcoming`` rides along on the saved pick."""
    return {
        "external_id": e["external_id"],
        "title": e["title"],
        "subtitle": e["year"],
        "image_url": e["image_url"],
        "media_type": e["media_type"],
        "year": e["year"],
        "metadata": e["metadata"],
        "because": None,
        "upcoming": {k: e[k] for k in ("date", "date_kind", "services", "season")},
    }


def when_text(u: dict) -> str:
    """For the model: "coming to Netflix on 2027-01-09"."""
    where = {"theaters": "theaters", "digital": "digital"}.get(u["date_kind"]) or " and ".join(u["services"])
    season = f"season {u['season']} " if (u.get("season") or 0) > 1 else ""
    verb = "coming to" if u["date"] >= today_local().isoformat() else "just out on"
    return f"{season}{verb} {where} on {u['date']}"
