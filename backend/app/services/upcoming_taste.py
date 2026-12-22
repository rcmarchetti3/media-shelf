"""Match upcoming titles to someone's library, without a model: quick and explainable.

Genres come from every movie, show and documentary they have. Who made it, who's
in it, themes and language come from TMDB for the titles that say most about
them (favorites and high ratings first), looked up once and remembered. Each
match carries the strongest reason in words.
"""

import asyncio
import math
from collections import Counter
from dataclasses import dataclass, field

import httpx

from app.models.collection_item import CollectionItem
from app.services import upcoming
from app.services.plays import WANT_STATUSES
from app.services.taste import item_genres
from app.services.tmdb_genres import catalog_type

WATCHABLE = ("movie", "documentary", "show")
# Titles looked up for people, themes and language
MAX_KNOWN = 120
# Genre alone has to be a strong fit; anyone or anything in common gets there easily
MIN_SCORE = 1.0
MIN_SHARED_THEMES = 2
# TMDB keywords too broad to mean two titles are alike, or only about how one was made
DULL_THEMES = {
    "based on novel or book", "based on true story", "based on comic", "based on video game", "sequel", "prequel",
    "miniseries", "remake", "live action remake", "reboot", "spin off", "woman director", "duringcreditsstinger",
    "aftercreditsstinger", "drama", "thriller", "comedy", "action", "romance", "horror", "murder", "revenge",
    "betrayal", "friendship", "love", "family", "criminal", "police", "school", "scientist", "workplace", "gore",
    "violent", "dark", "candid", "complex", "foreboding", "intense", "suspenseful", "dramatic", "tense", "serious",
    "hilarious", "1960s", "1970s", "1980s", "1990s", "los angeles, california", "new york city", "london, england",
}
# A movie and a show with the same themes are less alike than two shows
OTHER_KIND = 0.6

# (catalog type, TMDB id) -> signals; a title's credits hardly change
_known: dict[tuple[str, str], dict] = {}


def weight(item: CollectionItem) -> float:
    """How much an item says about what they like; negative for what they didn't."""
    if item.status == "dropped" or (item.rating and item.rating <= 2):
        return -1
    if item.is_favorite or item.rating == 5:
        return 3
    if item.rating == 4:
        return 2
    return 0.5 if item.status in WANT_STATUSES else 1


@dataclass
class Taste:
    genres: dict[str, Counter] = field(default_factory=dict)  # by catalog type
    makers: dict[str, tuple[float, str]] = field(default_factory=dict)  # name -> (weight, their title)
    cast: dict[str, tuple[float, str]] = field(default_factory=dict)
    # weight, title, catalog type, themes
    titles: list[tuple[float, str, str, set[str]]] = field(default_factory=list)
    languages: set[str] = field(default_factory=set)


def build_taste(items: list[CollectionItem], known: dict[tuple[str, str], dict]) -> Taste:
    taste = Taste()
    for i in items:
        w = weight(i)
        genres = taste.genres.setdefault(catalog_type(i.media_type), Counter())
        for g in item_genres(i):
            genres[g] += w
        signals = known.get((catalog_type(i.media_type), i.external_id or ""))
        if not signals or w <= 0:
            continue
        for people, names in ((taste.makers, signals["makers"]), (taste.cast, signals["cast"])):
            for name in names:
                if name not in people or w > people[name][0]:
                    people[name] = (w, i.title)
        taste.titles.append((w, i.title, catalog_type(i.media_type), set(signals["keywords"]) - DULL_THEMES))
        if signals["language"]:
            taste.languages.add(signals["language"])
    return taste


def genre_rarity(entries: list[dict]) -> dict[str, float]:
    """0 to 1: half of everything is a drama, so that says little; a Western says a lot."""
    counts = Counter(g for e in entries for g in set(e["metadata"].get("genres") or []))
    return {g: min(1.0, math.log10(len(entries) / n)) for g, n in counts.items()} if len(entries) >= 10 else {}


def match(entry: dict, taste: Taste, rarity: dict[str, float] | None = None) -> dict | None:
    """{"score", "reason"}, or None when nothing about it stands out for them."""
    if entry.get("item_id"):
        if entry["status"] in WANT_STATUSES:
            return {"score": 10, "reason": "It's on your Up Next."}
        return {"score": 12, "reason": "A new season of a show you have."}

    signals = entry.get("signals") or {}
    score, reasons = 0.0, []  # reasons: (points, text)

    liked = taste.genres.get(catalog_type(entry["media_type"]), Counter())
    top = max(liked.values(), default=0)
    genres = entry["metadata"].get("genres") or []
    if top > 0 and genres:
        fit = {g: liked[g] / top * (rarity or {}).get(g, 1) for g in genres}
        points = min(1.5, sum(fit.values()))
        score += points
        best = [g for g in sorted(fit, key=fit.get, reverse=True) if fit[g] >= 0.3][:2]
        if best:
            reasons.append((points / 2, f"You watch a lot of {' and '.join(best)}."))

    made = [taste.makers[n] + (n,) for n in signals.get("makers", []) if n in taste.makers]
    if made:
        w, title, name = max(made)
        score += w
        reasons.append((w, f"From {name}, who made {title}."))
    acted = [taste.cast[n] + (n,) for n in signals.get("cast", []) if n in taste.cast]
    if acted:
        w, title, name = max(acted)
        score += w / 2
        reasons.append((w / 2, f"With {name} from {title}."))

    themes = set(signals.get("keywords", []))
    kind = catalog_type(entry["media_type"])
    alike = [(w * min(len(shared), 4) / 4 * (1 if kind == theirs_kind else OTHER_KIND), title)
             for w, title, theirs_kind, theirs in taste.titles
             if len(shared := themes & theirs) >= MIN_SHARED_THEMES]
    if alike:
        points, title = max(alike)
        score += points
        reasons.append((points, f"Similar themes to {title}."))

    # Services list originals from everywhere; favor languages they already watch in
    if taste.languages and signals.get("language") and signals["language"] not in taste.languages:
        score *= 0.4
    if score < MIN_SCORE or not reasons:
        return None
    return {"score": round(score, 2), "reason": max(reasons)[1]}


async def _look_up(items: list[CollectionItem]) -> None:
    """Fill ``_known`` for the most telling titles; ones that fail wait for next time."""
    telling = sorted((i for i in items if i.external_id and weight(i) > 0), key=weight, reverse=True)
    keys = [(catalog_type(i.media_type), i.external_id) for i in telling[:MAX_KNOWN]]

    async def one(key: tuple[str, str]) -> None:
        kind, tmdb_id = key
        lookup = upcoming.client.movie_with_releases if kind == "movie" else upcoming.client.show_with_seasons
        try:
            details, _ = await lookup(tmdb_id)
        except httpx.HTTPError:
            return
        _known[key] = details["signals"]

    await asyncio.gather(*(one(k) for k in dict.fromkeys(keys) if k not in _known))


async def tailor(entries: list[dict], items: list[CollectionItem]) -> list[dict]:
    """The entries in the same order, each with its ``match`` (or None)."""
    watchable = [i for i in items if i.media_type in WATCHABLE]
    if entries and watchable:
        await _look_up(watchable)
    taste = build_taste(watchable, _known)
    rarity = genre_rarity(entries)
    return [{**e, "match": match(e, taste, rarity)} for e in entries]
