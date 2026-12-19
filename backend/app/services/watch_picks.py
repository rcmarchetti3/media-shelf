"""The last "What should I watch?" picks, kept until the user asks again.

Saved on the user under ``preferences["watch_picks"]``, like Turntable's. Picks
from the list keep only an id and are rebuilt from the collection when read,
so something watched or removed since drops out. New titles aren't in the
database, so their TMDB result is kept whole; one added to Up Next since is
shown as the collection item it became, and one waved off is dropped.
"""

import uuid
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.collection_item import CollectionItem
from app.models.recommendation_feedback import RecommendationFeedback
from app.models.user import User
from app.services.watch import KINDS, Title, catalog_type, is_lined_up, title_from_item

PREF_KEY = "watch_picks"


def pack(result: dict, prompt: str, kind: str, source: str, now: datetime) -> dict | None:
    """What to save for a finished ask; None when there's nothing worth keeping."""
    if not result.get("picks"):
        return None
    picks = []
    for p in result["picks"]:
        if p["source"] == "list":
            t: Title = p["title"]
            picks.append({"source": "list", "item_id": str(t.id), "rewatch": t.rewatch, "reason": p["reason"]})
        else:
            picks.append({"source": "new", "result": p["result"], "reason": p["reason"]})
    return {
        "prompt": prompt,
        "kind": kind,
        "source": source,
        "created_at": now.isoformat(),
        "fallback": bool(result.get("fallback")),
        "message": result.get("message"),
        "picks": picks,
    }


def unpack(
    saved: dict | None, items: list[CollectionItem], passed: set[tuple[str, str]]
) -> dict | None:
    """Saved picks rebuilt against the collection now; None if none are left.
    ``passed`` holds the (catalog type, external id) of waved-off titles."""
    if not saved or not saved.get("picks"):
        return None
    by_id = {str(i.id): i for i in items}
    by_key = {
        (catalog_type(i.media_type), i.external_id): i
        for i in items
        if i.media_type in KINDS["any"] and i.external_id
    }
    picks: list[dict] = []
    for entry in saved["picks"]:
        if entry.get("source") == "new":
            result = entry.get("result") or {}
            key = (catalog_type(result.get("media_type", "")), str(result.get("external_id", "")))
            if key in passed:
                continue
            item = by_key.get(key)
            picks.append(
                {
                    "source": "new",
                    "result": result,
                    "title": title_from_item(item) if item else None,
                    "reason": entry.get("reason"),
                }
            )
            continue
        item = by_id.get(entry.get("item_id", ""))
        if item is None or not (is_lined_up(item) or entry.get("rewatch")):
            continue
        picks.append({"source": "list", "title": title_from_item(item), "reason": entry.get("reason")})
    if not picks:
        return None
    return {
        "prompt": saved.get("prompt") or "",
        "kind": saved.get("kind") or "any",
        "source": saved.get("source") or "both",
        "created_at": saved.get("created_at"),
        "fallback": bool(saved.get("fallback")),
        "message": saved.get("message"),
        "picks": picks,
    }


def pick_out(p: dict) -> dict:
    """One pick as the API returns it. ``item_id`` is set once it's in the collection."""
    t: Title | None = p.get("title")
    r: dict = p.get("result") or {}
    meta = r.get("metadata") or {}
    out = {
        "source": p["source"],
        "reason": p.get("reason") or None,
        "item_id": t.id if t else None,
        "media_type": t.media_type if t else r.get("media_type", "movie"),
        "title": t.title if t else r.get("title", ""),
        "year": str(t.year) if t and t.year else (r.get("year") or None),
        "image_url": (t.image_url if t else r.get("image_url")) or None,
        "external_id": (t.external_id if t else r.get("external_id")) or None,
        "status": t.status if t else None,
        "added_at": t.added_at if t else None,
        "rating": t.rating if t else None,
        "current_season": t.current_season if t else None,
        "total_seasons": t.total_seasons if t else None,
        "overview": meta.get("overview") or None,
        "metadata": meta if p["source"] == "new" else None,
    }
    return out


async def save(
    db: AsyncSession, user_id: uuid.UUID, result: dict, prompt: str, kind: str, source: str, now: datetime
) -> None:
    packed = pack(result, prompt, kind, source, now)
    if packed is None:
        return
    user = await db.get(User, user_id)
    if user is None:
        return
    # A new dict, not an in-place edit: SQLAlchemy only notices JSONB reassignment
    user.preferences = {**(user.preferences or {}), PREF_KEY: packed}
    await db.commit()


async def load(db: AsyncSession, user_id: uuid.UUID) -> dict | None:
    user = await db.get(User, user_id)
    saved = (user.preferences or {}).get(PREF_KEY) if user else None
    if not saved:
        return None
    items = list(
        (
            await db.execute(
                select(CollectionItem).where(
                    CollectionItem.user_id == user_id, CollectionItem.media_type.in_(KINDS["any"])
                )
            )
        ).scalars()
    )
    passed = {
        (catalog_type(m), e)
        for m, e in (
            await db.execute(
                select(RecommendationFeedback.media_type, RecommendationFeedback.external_id).where(
                    RecommendationFeedback.user_id == user_id
                )
            )
        ).tuples()
    }
    return unpack(saved, items, passed)
