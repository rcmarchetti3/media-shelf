"""Year in Review: which collection items belong to a calendar year, and the public list shape."""

import re
from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

from app.models import CollectionItem

FINISHED = frozenset({"completed", "watched", "beat"})
DROPPED = frozenset({"dropped"})
IN_PROGRESS = frozenset({"watching", "in_progress", "reading", "playing"})
TERMINAL = FINISHED | DROPPED

# The 2026-03-10 bulk import: dates from that day say nothing about when things happened
IMPORT_DAY = date(2026, 3, 10)

TYPE_ORDER = ("show", "movie", "documentary", "book", "audiobook", "game", "vinyl")

STATUS_LABELS = {
    "finished": "finished",
    "dropped": "dropped",
    "still_going": "still going",
    "new_vinyl": "new to the shelf",
}


def _local(dt: datetime | None, tz: str) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.astimezone(ZoneInfo(tz))


def month_pick(year: int, month: int, tz: str) -> datetime:
    """Noon on the 15th in the year's zone: can't slip into another month or year."""
    return datetime(year, month, 15, 12, tzinfo=ZoneInfo(tz)).astimezone(UTC)


def _added_in_year(item: CollectionItem, year: int, tz: str) -> bool:
    added = _local(item.added_at, tz)
    return added is not None and added.year == year and added.date() != IMPORT_DAY


def _finished_in_year(item: CollectionItem, year: int, tz: str) -> bool:
    fin = _local(item.finished_at, tz)
    return fin is not None and fin.year == year


def year_bucket(item: CollectionItem, year: int, tz: str) -> str | None:
    if item.media_type == "vinyl":
        return "new_vinyl" if _added_in_year(item, year, tz) else None
    status = item.status
    if status in FINISHED:
        return "finished" if _finished_in_year(item, year, tz) else None
    if status in DROPPED:
        return "dropped" if _finished_in_year(item, year, tz) else None
    if status in IN_PROGRESS:
        if _finished_in_year(item, year, tz) or _added_in_year(item, year, tz):
            return "still_going"
    return None


def _release_year(meta: dict) -> int | None:
    for key in ("year", "release_date", "first_air_date", "publish_year", "publish_date"):
        m = re.match(r"\s*(\d{4})", str(meta.get(key) or ""))
        if m:
            return int(m.group(1))
    return None


def public_item(item: CollectionItem, bucket: str, tz: str) -> dict:
    fin = _local(item.finished_at, tz) if bucket in ("finished", "dropped") else None
    return {
        "title": item.title,
        "release_year": _release_year(item.metadata_ or {}),
        "image_url": item.image_url,
        "status_label": STATUS_LABELS[bucket],
        "finished_month": fin.month if fin else None,
        "rating": item.rating,
        "is_favorite": bool(item.is_favorite),
    }


def _sort_key(item: CollectionItem) -> datetime:
    return _local(item.finished_at or item.added_at, "UTC") or datetime.min.replace(tzinfo=UTC)


def build_year(items: list[CollectionItem], year: int, tz: str) -> dict:
    by_type: dict[str, list[tuple[CollectionItem, str]]] = {}
    for item in items:
        bucket = year_bucket(item, year, tz)
        if bucket:
            by_type.setdefault(item.media_type, []).append((item, bucket))
    groups = []
    for t in TYPE_ORDER:
        rows = sorted(by_type.get(t, []), key=lambda r: _sort_key(r[0]))
        if rows:
            groups.append({"type": t, "items": [public_item(i, b, tz) for i, b in rows]})
    return {
        "year": year,
        "groups": groups,
        "totals": {g["type"]: len(g["items"]) for g in groups},
    }


def apply_finish_transition(
    item: CollectionItem, old_status: str | None, explicit: bool, now: datetime
) -> None:
    """Keep finished_at in step with status. A date the caller set explicitly always wins."""
    if explicit:
        return
    new = item.status
    if new in TERMINAL:
        if old_status not in TERMINAL:
            item.finished_at = now
    elif new not in IN_PROGRESS:
        # Back to wishlist/owned/none: no longer finished. In-progress keeps any review-screen marker.
        item.finished_at = None
