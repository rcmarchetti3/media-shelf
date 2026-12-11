"""What should I play next? Picks from the records already on the shelf.

The model sees every owned record as one numbered line, with how long since it
was last played, and may only answer with line numbers. Anything else it says
is dropped. When the model can't help, fallback_picks() suggests records that
haven't been played in a while instead.
"""

import random
import re
import uuid
from dataclasses import dataclass
from datetime import datetime

from app.models.collection_item import CollectionItem
from app.services.recommendations import _creator

# ~5.5k tokens of record lines, leaving room in Ollama's 8192 for the
# instructions and the answer
PROMPT_CHAR_BUDGET = 22000
MIN_PICKS, MAX_PICKS = 3, 5
FALLBACK_COUNT = 5
# Fallback picks are drawn from this many least-recently-played records
FALLBACK_POOL = 20


@dataclass(frozen=True)
class Record:
    id: uuid.UUID
    title: str
    artist: str
    year: int | None
    genres: list[str]
    styles: list[str]
    tags: list[str]
    rating: int | None
    is_favorite: bool
    last_played_at: datetime | None
    image_url: str | None = None


def _str_list(value) -> list[str]:
    return [str(v) for v in value if v] if isinstance(value, list) else []


def record_from_item(item: CollectionItem, last_played_at: datetime | None) -> Record:
    meta = item.metadata_ or {}
    try:
        year = int(meta.get("year") or 0) or None
    except (TypeError, ValueError):
        year = None
    return Record(
        id=item.id,
        title=item.title,
        artist=_creator(item),
        year=year,
        genres=_str_list(meta.get("genres")),
        styles=_str_list(meta.get("styles")),
        tags=_str_list(item.tags),
        rating=item.rating,
        is_favorite=bool(item.is_favorite),
        last_played_at=last_played_at,
        image_url=item.image_url,
    )


def normalize_mood(mood: str | None) -> str:
    """Collapsed whitespace; "" means no mood given (surprise me)."""
    return " ".join((mood or "").split())


def _played_text(r: Record, now: datetime) -> str:
    if r.last_played_at is None:
        return "never played"
    days = (now - r.last_played_at).days
    if days <= 0:
        return "played today"
    return f"last played {days} day{'s' if days != 1 else ''} ago"


def record_line(n: int, r: Record, now: datetime) -> str:
    head = f"{n}. {r.artist or 'Unknown Artist'} – {r.title}"
    if r.year:
        head += f" ({r.year})"
    parts = [head]
    sound = list(dict.fromkeys(r.genres + r.styles))
    if sound:
        parts.append("; ".join(sound))
    if r.tags:
        parts.append("tags: " + ", ".join(r.tags))
    if r.rating:
        parts.append(f"★{r.rating}")
    if r.is_favorite:
        parts.append("fav")
    parts.append(_played_text(r, now))
    return " · ".join(parts)


def _line_cost(r: Record, now: datetime) -> int:
    return len(record_line(0, r, now)) + 1


def fit_to_budget(records: list[Record], now: datetime, budget: int = PROMPT_CHAR_BUDGET) -> list[Record]:
    """Drop the most recently played records until the list fits; order is kept."""
    total = sum(_line_cost(r, now) for r in records)
    if total <= budget:
        return records
    # Most recently played first; never-played last, so they're dropped last
    drop_order = sorted(
        (r for r in records if r.last_played_at is not None),
        key=lambda r: r.last_played_at,
        reverse=True,
    ) + [r for r in records if r.last_played_at is None]
    dropped: set[uuid.UUID] = set()
    for r in drop_order:
        if total <= budget:
            break
        dropped.add(r.id)
        total -= _line_cost(r, now)
    return [r for r in records if r.id not in dropped]


def pick_schema(pool_size: int) -> dict:
    return {
        "type": "object",
        "properties": {
            "picks": {
                "type": "array",
                "minItems": min(MIN_PICKS, pool_size),
                "maxItems": min(MAX_PICKS, pool_size),
                "items": {
                    "type": "object",
                    "properties": {
                        "record": {"type": "integer", "minimum": 0, "maximum": pool_size - 1},
                        "reason": {"type": "string"},
                    },
                    "required": ["record", "reason"],
                },
            }
        },
        "required": ["picks"],
    }


SYSTEM_PROMPT = (
    "You help a vinyl collector choose what to put on the turntable next, from their own "
    f"records. Pick {MIN_PICKS} to {MAX_PICKS} records from the numbered list, answering "
    "only with list numbers. Balance fitting the mood with rotation: prefer records that "
    "haven't been played in a while or ever, unless the mood clearly calls for a recent one. "
    "Give each pick one short sentence on why it fits. Plain text, no markdown."
)


def build_prompt(mood: str, records: list[Record], now: datetime) -> tuple[str, str]:
    listing = "\n".join(record_line(n, r, now) for n, r in enumerate(records))
    if mood:
        ask = f"Mood: {mood}"
    else:
        ask = "No particular mood: surprise me, favouring records that haven't been played in a while."
    return SYSTEM_PROMPT, f"{ask}\n\nTheir records:\n{listing}"


def validate_picks(raw: dict, pool: list[Record]) -> list[tuple[Record, str]]:
    picks, used = [], set()
    for p in raw.get("picks") or []:
        n = p.get("record") if isinstance(p, dict) else None
        if not isinstance(n, int) or not 0 <= n < len(pool) or n in used:
            continue
        used.add(n)
        # Small models like *italic* titles; the UI shows plain text
        reason = re.sub(r"\*+", "", str(p.get("reason") or "")).strip()
        picks.append((pool[n], reason))
        if len(picks) == MAX_PICKS:
            break
    return picks


def fallback_picks(records: list[Record], rng: random.Random) -> list[Record]:
    """A few of the least recently played records (never played first), varied per ask."""
    by_rotation = sorted(
        records,
        key=lambda r: (r.last_played_at is not None, r.last_played_at or datetime.min),
    )
    pool = by_rotation[: max(FALLBACK_POOL, FALLBACK_COUNT)]
    return rng.sample(pool, min(FALLBACK_COUNT, len(pool)))
