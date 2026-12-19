"""What should I watch next? Picks for a free-form request, like Turntable's moods.

Two sources, asked for in one model call:

- "mine": the model picks from a numbered list of what's already lined up
  (Up Next movies and shows, shows in progress) plus loved titles it may offer
  as a rewatch. It may only answer with list numbers.
- "new": the model names titles they haven't seen. Each one must match a real
  TMDB search result, and anything already in the collection or waved off on
  For You is dropped, so a small local model can't invent or repeat titles.

"both" asks for a couple of each. Nothing here touches the database or the
network: watch_jobs.py feeds it and runs the model.
"""

import random
import re
import uuid
from dataclasses import dataclass
from datetime import datetime

from app.models.collection_item import CollectionItem
from app.services.recommendations import clean_reason
from app.services.taste import creator, item_genres

KINDS: dict[str, tuple[str, ...]] = {
    "any": ("movie", "documentary", "show"),
    "movie": ("movie", "documentary"),
    "show": ("show",),
}
KIND_TEXT = {
    "any": "a movie or a TV show",
    "movie": "a movie (documentaries count)",
    "show": "a TV show",
}
SOURCES = ("mine", "new", "both")

# On the list: not seen yet, or partway through
LIST_STATUSES = ("want_to_watch", "watching")
SEEN_STATUSES = ("watched", "completed")
MAX_REWATCH = 25

# ~4k tokens of list lines; the taste summaries and instructions take the rest
# of Ollama's 8192 context
PROMPT_CHAR_BUDGET = 16000
MIN_LIST, MAX_LIST = 3, 5
BOTH_LIST = (2, 3)
# Asked for more than are kept: some won't match TMDB or turn out already seen
NEW_ASKED = {"new": 7, "both": 5}
NEW_KEPT = {"new": 5, "both": 3}
FALLBACK_COUNT = 5
MAX_PROMPT = 200


@dataclass(frozen=True)
class Title:
    id: uuid.UUID
    media_type: str
    title: str
    year: int | None
    genres: list[str]
    status: str | None
    added_at: datetime | None
    rating: int | None
    is_favorite: bool
    director: str
    runtime: int | None
    current_season: int | None
    total_seasons: int | None
    image_url: str | None = None
    external_id: str | None = None

    @property
    def rewatch(self) -> bool:
        return self.status not in LIST_STATUSES


def _int(value) -> int | None:
    try:
        return int(value) or None
    except (TypeError, ValueError):
        return None


def _year(meta: dict) -> int | None:
    for key in ("year", "release_date", "first_air_date"):
        match = re.match(r"\s*(\d{4})", str(meta.get(key) or ""))
        if match:
            return int(match.group(1))
    return None


def title_from_item(item: CollectionItem) -> Title:
    meta = item.metadata_ or {}
    return Title(
        id=item.id,
        media_type=item.media_type,
        title=item.title,
        year=_year(meta),
        genres=item_genres(item),
        status=item.status,
        added_at=item.added_at,
        rating=item.rating,
        is_favorite=bool(item.is_favorite),
        director=creator(item),
        runtime=_int(meta.get("runtime")),
        current_season=_int(meta.get("current_season")),
        total_seasons=_int(meta.get("total_seasons") or meta.get("seasons_count")),
        image_url=item.image_url,
        external_id=item.external_id,
    )


def is_lined_up(item: CollectionItem) -> bool:
    return item.status in LIST_STATUSES


def is_loved_seen(item: CollectionItem) -> bool:
    return item.status in SEEN_STATUSES and ((item.rating or 0) >= 4 or bool(item.is_favorite))


def normalize_prompt(prompt: str | None) -> str:
    """Collapsed whitespace; "" means no request (surprise me)."""
    return " ".join((prompt or "").split())


def build_pool(items: list[CollectionItem], kind: str, rng: random.Random) -> list[Title]:
    """What's lined up, then a few loved titles as rewatches; shuffled within each,
    because small models favour the top of a list."""
    types = KINDS[kind]
    lined_up = [title_from_item(i) for i in items if i.media_type in types and is_lined_up(i)]
    loved = [title_from_item(i) for i in items if i.media_type in types and is_loved_seen(i)]
    rng.shuffle(lined_up)
    rng.shuffle(loved)
    return lined_up + loved[:MAX_REWATCH]


def _since(added: datetime | None, now: datetime) -> str | None:
    if added is None:
        return None
    if added.tzinfo is None and now.tzinfo is not None:
        now = now.replace(tzinfo=None)
    days = (now - added).days
    if days < 1:
        return "added today"
    if days < 60:
        return f"on their list {days} day{'s' if days != 1 else ''}"
    return f"on their list {days // 30} months"


def title_line(n: int, t: Title, now: datetime) -> str:
    head = f"{n}. [{t.media_type}] {t.title}"
    if t.year:
        head += f" ({t.year})"
    parts = [head]
    if t.genres:
        parts.append("; ".join(t.genres[:4]))
    if t.director:
        parts.append(f"dir. {t.director}")
    if t.runtime:
        parts.append(f"{t.runtime // 60}h {t.runtime % 60:02d}m" if t.runtime >= 60 else f"{t.runtime}m")
    if t.status == "watching":
        season = "watching"
        if t.current_season:
            season += f", on season {t.current_season}"
            if t.total_seasons:
                season += f" of {t.total_seasons}"
        parts.append(season)
    elif t.rewatch:
        seen = "seen it"
        if t.rating:
            seen += f" ★{t.rating}"
        if t.is_favorite:
            seen += " fav"
        parts.append(seen + " (rewatch)")
    else:
        since = _since(t.added_at, now)
        if since:
            parts.append(since)
    return " · ".join(parts)


def fit_to_budget(pool: list[Title], now: datetime, budget: int = PROMPT_CHAR_BUDGET) -> list[Title]:
    """Rewatches go first, then the end of the (shuffled) list, until it fits."""
    cost = {t.id: len(title_line(0, t, now)) + 1 for t in pool}
    total = sum(cost.values())
    if total <= budget:
        return pool
    drop_order = [t for t in reversed(pool) if t.rewatch] + [t for t in reversed(pool) if not t.rewatch]
    dropped: set[uuid.UUID] = set()
    for t in drop_order:
        if total <= budget:
            break
        dropped.add(t.id)
        total -= cost[t.id]
    return [t for t in pool if t.id not in dropped]


def list_bounds(source: str, pool_size: int) -> tuple[int, int]:
    low, high = BOTH_LIST if source == "both" else (MIN_LIST, MAX_LIST)
    return min(low, pool_size), min(high, pool_size)


def pick_schema(source: str, pool_size: int, kind: str) -> dict:
    props, required = {}, []
    if source != "new" and pool_size:
        low, high = list_bounds(source, pool_size)
        props["picks"] = {
            "type": "array",
            "minItems": low,
            "maxItems": high,
            "items": {
                "type": "object",
                "properties": {
                    "title": {"type": "integer", "minimum": 0, "maximum": pool_size - 1},
                    "reason": {"type": "string"},
                },
                "required": ["title", "reason"],
            },
        }
        required.append("picks")
    if source != "mine":
        types = ["movie", "show"] if kind == "any" else ["movie" if kind == "movie" else "show"]
        props["new"] = {
            "type": "array",
            "minItems": NEW_ASKED[source],
            "maxItems": NEW_ASKED[source],
            "items": {
                "type": "object",
                "properties": {
                    "title": {"type": "string"},
                    "year": {"type": "integer"},
                    "type": {"type": "string", "enum": types},
                    "reason": {"type": "string"},
                },
                "required": ["title", "year", "type", "reason"],
            },
        }
        required.append("new")
    return {"type": "object", "properties": props, "required": required}


_RULES = (
    "Fit the request first. Give each pick one short sentence on why it fits, in your own words, "
    "naming a title they loved when that helps. Plain text, no markdown."
)
_MINE = (
    "From the numbered list of what they already have lined up, pick {low} to {high}, answering "
    "only with list numbers. Prefer things they haven't seen; only pick a \"seen it (rewatch)\" "
    "title when the request asks for a rewatch or comfort viewing, or nothing else fits."
)
_NEW = (
    "Name {n} real, well-known titles they haven't seen, using exact official titles and the "
    "release year. Never name anything in their collection, on their list, or that they passed on."
)


def build_prompt(
    prompt: str, kind: str, source: str, pool: list[Title], taste: str, now: datetime
) -> tuple[str, str]:
    tasks = []
    if source != "new" and pool:
        low, high = list_bounds(source, len(pool))
        tasks.append(_MINE.format(low=low, high=high))
    if source != "mine":
        tasks.append(_NEW.format(n=NEW_ASKED[source]))
    system = (
        "You help someone choose what to watch next. "
        + (" Also: ".join(tasks) if len(tasks) > 1 else tasks[0])
        + " "
        + _RULES
    )
    ask = f"Request: {prompt}" if prompt else "No particular request: surprise them."
    user = f"{ask}\nThey want {KIND_TEXT[kind]}.\n\nTheir taste:\n{taste or 'Not much to go on yet.'}"
    if source != "new" and pool:
        user += "\n\nLined up:\n" + "\n".join(title_line(n, t, now) for n, t in enumerate(pool))
    return system, user


def validate_list_picks(raw: dict, pool: list[Title], limit: int) -> list[tuple[Title, str]]:
    picks, used = [], set()
    for p in raw.get("picks") or []:
        n = p.get("title") if isinstance(p, dict) else None
        if not isinstance(n, int) or not 0 <= n < len(pool) or n in used:
            continue
        used.add(n)
        picks.append((pool[n], clean_reason(str(p.get("reason") or ""))))
        if len(picks) == limit:
            break
    return picks


def norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (text or "").lower()).strip()


def catalog_type(media_type: str) -> str:
    """TMDB has movies and tv; documentaries are movies there."""
    return "show" if media_type == "show" else "movie"


def suggestions(raw: dict, kind: str) -> list[dict]:
    """The model's new titles, cleaned, limited to the kinds asked for, deduplicated."""
    allowed = {catalog_type(t) for t in KINDS[kind]}
    out, seen = [], set()
    for s in raw.get("new") or []:
        if not isinstance(s, dict):
            continue
        title = str(s.get("title") or "").strip()
        media_type = s.get("type")
        if not title or media_type not in allowed or (media_type, norm(title)) in seen:
            continue
        seen.add((media_type, norm(title)))
        out.append(
            {
                "title": title,
                "year": _int(s.get("year")),
                "media_type": media_type,
                "reason": clean_reason(str(s.get("reason") or "")),
            }
        )
    return out


def match_result(wanted: dict, results: list[dict]) -> dict | None:
    """The search result that is the suggested title: same title (or containing it),
    and within a year of the suggested release when both are known."""
    target = norm(wanted["title"])
    if not target:
        return None

    def year_ok(r: dict) -> bool:
        got = _int(str(r.get("year") or "")[:4])
        return wanted["year"] is None or got is None or abs(got - wanted["year"]) <= 1

    top = results[:5]
    for test in (
        lambda r: norm(r.get("title", "")) == target and year_ok(r),
        lambda r: norm(r.get("title", "")) == target and wanted["year"] is None,
        lambda r: target in norm(r.get("title", "")) and year_ok(r) and wanted["year"] is not None,
    ):
        for r in top:
            if test(r):
                return r
    return None


def fallback_titles(pool: list[Title], rng: random.Random) -> list[Title]:
    """A few of what's lined up, varied per ask; never a rewatch."""
    lined_up = [t for t in pool if not t.rewatch]
    return rng.sample(lined_up, min(FALLBACK_COUNT, len(lined_up)))
