"""A short summary of each media type in a collection, for recommendation prompts.

Built from the whole collection but bounded in size: counts, top genres,
decades and creators, the owner's best-rated titles, and a few other titles
chosen at random each run so the model isn't anchored on the same ones.
"""

import random
import re
from collections import Counter

from app.models.collection_item import CollectionItem
from app.services.plays import LETTING_GO, WANT_STATUSES

MAX_SUMMARY_CHARS = 1500
TOP_GENRES = 8
TOP_STYLES = 8
TOP_DECADES = 5
TOP_CREATORS = 8
MAX_LOVED = 10
EXAMPLES = 6
MAX_DROPPED = 5
MAX_WANTS = 5

LABELS = {
    "vinyl": "Vinyl",
    "book": "Books",
    "audiobook": "Audiobooks",
    "movie": "Movies",
    "show": "TV shows",
    "documentary": "Documentaries",
    "game": "Games",
}
CREATOR_NOUNS = {
    "vinyl": "artists",
    "book": "authors",
    "audiobook": "authors",
    "game": "developers",
    "movie": "directors",
    "documentary": "directors",
}


def creator(item: CollectionItem) -> str:
    meta = item.metadata_ or {}
    for key in ("artist", "author", "developer", "director"):
        if meta.get(key):
            return str(meta[key])
    for key in ("artists", "authors"):
        if isinstance(meta.get(key), list) and meta[key]:
            return ", ".join(meta[key][:2])
    return ""


def item_genres(item: CollectionItem) -> list[str]:
    meta = item.metadata_ or {}
    genres = meta.get("genres")
    if isinstance(genres, list) and genres:
        return [str(g).strip() for g in genres if str(g).strip()]
    legacy = meta.get("genre")
    if isinstance(legacy, str):
        return [g.strip() for g in legacy.split(",") if g.strip()]
    return []


def _styles(item: CollectionItem) -> list[str]:
    styles = (item.metadata_ or {}).get("styles")
    return [str(s).strip() for s in styles if str(s).strip()] if isinstance(styles, list) else []


def item_decade(item: CollectionItem) -> str | None:
    meta = item.metadata_ or {}
    for key in ("year", "release_date", "first_air_date"):
        match = re.match(r"\s*(\d{4})", str(meta.get(key) or ""))
        if match and int(match.group(1)) > 1800:
            return f"{int(match.group(1)) // 10 * 10}s"
    return None


def _counted(counter: Counter, top: int) -> str:
    return ", ".join(f"{name} ({n})" for name, n in counter.most_common(top))


def _not_kept(i: CollectionItem) -> bool:
    """Owned but not the user's taste: given up on, or on its way out."""
    return i.status in ("dropped", LETTING_GO)


def _build(media_type, owned, wanted, loved, examples, dropped, letting_go) -> str:
    out = [f"{LABELS.get(media_type, media_type.title())}: {len(owned)} owned, {len(wanted)} wanted."]
    liked = [i for i in owned if not _not_kept(i)]
    genres = Counter(g for i in liked for g in item_genres(i))
    if genres:
        out.append(f"Genres: {_counted(genres, TOP_GENRES)}")
    styles = Counter(s for i in liked for s in _styles(i))
    if styles:
        out.append(f"Styles: {_counted(styles, TOP_STYLES)}")
    decades = Counter(d for i in owned if (d := item_decade(i)))
    if decades:
        out.append(f"Decades: {_counted(decades, TOP_DECADES)}")
    creators = Counter(c for i in owned if (c := creator(i)))
    repeat = Counter({c: n for c, n in creators.items() if n >= 2})
    if repeat:
        out.append(f"Most-owned {CREATOR_NOUNS.get(media_type, 'creators')}: {_counted(repeat, TOP_CREATORS)}")
    if loved:
        out.append("Loved: " + "; ".join(f"{i.title} ★{i.rating}" for i in loved))
    if examples:
        out.append("Also in the collection: " + "; ".join(i.title for i in examples))
    if dropped:
        out.append("Didn't finish: " + "; ".join(i.title for i in dropped))
    if letting_go:
        out.append("Letting go: " + "; ".join(i.title for i in letting_go))
    if wanted:
        out.append("Wants: " + "; ".join(i.title for i in wanted[:MAX_WANTS]))
    return "\n".join(out)


def summarize_type(media_type: str, items: list[CollectionItem], rng: random.Random) -> str:
    owned = [i for i in items if i.status not in WANT_STATUSES]
    wanted = [i for i in items if i.status in WANT_STATUSES]
    dropped = [i for i in owned if i.status == "dropped"][:MAX_DROPPED]
    letting_go = [i for i in owned if i.status == LETTING_GO][:MAX_DROPPED]
    loved = sorted(
        (i for i in owned if (i.rating or 0) >= 4 and not _not_kept(i)),
        key=lambda i: i.rating,
        reverse=True,
    )[:MAX_LOVED]
    loved_ids = {i.id for i in loved}
    pool = [i for i in owned if i.id not in loved_ids and not _not_kept(i)]
    examples = rng.sample(pool, min(EXAMPLES, len(pool)))

    summary = _build(media_type, owned, wanted, loved, examples, dropped, letting_go)
    # Over the cap: give up examples first, then loved titles, then cut
    while len(summary) > MAX_SUMMARY_CHARS and (examples or loved):
        if examples:
            examples = examples[:-1]
        else:
            loved = loved[:-1]
        summary = _build(media_type, owned, wanted, loved, examples, dropped, letting_go)
    return summary[:MAX_SUMMARY_CHARS]


def taste_profile(items: list[CollectionItem], rng: random.Random) -> dict[str, str]:
    by_type: dict[str, list[CollectionItem]] = {}
    for i in items:
        by_type.setdefault(i.media_type, []).append(i)
    return {t: summarize_type(t, group, rng) for t, group in by_type.items()}
