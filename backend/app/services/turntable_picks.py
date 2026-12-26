"""The last Turntable picks, kept until the user asks again.

Asks run as in-memory jobs that expire after ten minutes and vanish on a
restart, so the finished result is also saved on the user, under
``preferences["turntable_picks"]``. Only ids and reasons are stored: when the
picks are read back they're rebuilt from the shelf as it is now, so a record
that was sold, deleted or marked Letting go since simply drops out, and "last
played" stays current.
"""

import uuid
from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.collection_item import CollectionItem
from app.models.user import User
from app.services.plays import owned_vinyl_with_last_played, suggestable
from app.services.turntable import record_from_item

PREF_KEY = "turntable_picks"


def pack(result: dict, mood: str, now: datetime) -> dict | None:
    """What to save for a finished ask; None when there's nothing worth keeping."""
    if not result.get("picks"):
        return None
    return {
        "mood": mood,
        "created_at": now.isoformat(),
        "fallback": bool(result.get("fallback")),
        "message": result.get("message"),
        "on_phone": bool(result.get("on_phone")),
        "picks": [{"item_id": str(p["record"].id), "reason": p["reason"]} for p in result["picks"]],
    }


def unpack(
    saved: dict | None, rows: list[tuple[CollectionItem, datetime | None]]
) -> dict | None:
    """Saved picks rebuilt against the shelf now; None if none are left."""
    if not saved or not saved.get("picks"):
        return None
    shelf: dict[str, tuple[CollectionItem, datetime | None]] = {str(item.id): (item, played) for item, played in rows}
    picks: list[dict] = []
    for entry in saved["picks"]:
        found = shelf.get(entry.get("item_id", ""))
        if found is None or not suggestable(found[0]):
            continue
        picks.append({"record": record_from_item(*found), "reason": entry.get("reason")})
    if not picks:
        return None
    return {
        "mood": saved.get("mood") or "",
        "created_at": saved.get("created_at"),
        "fallback": bool(saved.get("fallback")),
        "message": saved.get("message"),
        "on_phone": bool(saved.get("on_phone")),
        "picks": picks,
    }


async def save(db: AsyncSession, user_id: uuid.UUID, result: dict, mood: str, now: datetime) -> None:
    packed = pack(result, mood, now)
    if packed is None:
        return
    user = await db.get(User, user_id)
    if user is None:
        return
    # A new dict, not an in-place edit: SQLAlchemy only notices JSONB reassignment
    user.preferences = {**(user.preferences or {}), PREF_KEY: packed}
    await db.commit()


def from_phone(
    chosen: list[tuple[uuid.UUID, str | None]], rows: list[tuple[CollectionItem, datetime | None]]
) -> dict:
    """Picks the iPhone app made itself, shaped like a finished ask. Records that
    aren't on the shelf, or are Letting go, are left out."""
    shelf = {item.id: (item, played) for item, played in rows if suggestable(item)}
    return {
        "picks": [
            {"record": record_from_item(*shelf[item_id]), "reason": reason}
            for item_id, reason in dict(chosen).items()
            if item_id in shelf
        ],
        "on_phone": True,
    }


async def load(db: AsyncSession, user_id: uuid.UUID) -> dict | None:
    user = await db.get(User, user_id)
    saved = (user.preferences or {}).get(PREF_KEY) if user else None
    if not saved:
        return None
    return unpack(saved, await owned_vinyl_with_last_played(db, user_id))
