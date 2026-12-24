"""Now watching and the record shelf: the public, opt-in user's in-progress shows and movies,
and the vinyl they own, for the iOS widgets.

Uses the same opt-in as the public year list (PUBLIC_YEAR_USER). No notes, tags or ratings.
The id is only there so a tap can open the item page, which still needs a login.
"""

from datetime import UTC, datetime

import time

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.year.router import find_user
from app.config import settings
from app.database import get_db
from app.models.collection_item import CollectionItem
from app.models.play_log import PlayLog
from app.services import turntable_picks
from app.services.turntable_jobs import get_job, start_job
from app.services.plays import owned_vinyl_with_last_played, suggestable
from app.services.turntable import record_from_item
from app.services.year import _release_year

public_router = APIRouter()

WATCHING = ("watching",)
LIMIT = 40


async def load_watching(db: AsyncSession, user_id) -> list[CollectionItem]:
    result = await db.execute(
        select(CollectionItem)
        .where(CollectionItem.user_id == user_id, CollectionItem.status.in_(WATCHING))
        .order_by(CollectionItem.updated_at.desc())
        .limit(LIMIT)
    )
    return list(result.scalars().all())


def now_item(item: CollectionItem) -> dict:
    return {
        "id": str(item.id),
        "title": item.title,
        "media_type": item.media_type,
        "release_year": _release_year(item.metadata_ or {}),
        "image_url": item.image_url,
        "updated_at": item.updated_at.isoformat() if item.updated_at else None,
    }


@public_router.get("/watching")
async def public_watching(response: Response, db: AsyncSession = Depends(get_db)):
    if not settings.PUBLIC_YEAR_USER:
        raise HTTPException(status_code=404, detail="Not found")
    user = await find_user(db, settings.PUBLIC_YEAR_USER)
    if not user:
        raise HTTPException(status_code=404, detail="Not found")
    items = await load_watching(db, user.id)
    response.headers["Cache-Control"] = "public, max-age=300"
    return {
        "items": [now_item(i) for i in items],
        "generated_at": datetime.now(UTC).isoformat(),
    }


async def load_vinyl(db: AsyncSession, user_id) -> list[tuple[CollectionItem, datetime | None]]:
    return await owned_vinyl_with_last_played(db, user_id)


def vinyl_item(item: CollectionItem, last_played_at: datetime | None) -> dict:
    r = record_from_item(item, last_played_at)
    return {
        "id": str(r.id),
        "title": r.title,
        "artist": r.artist,
        "year": r.year,
        "genres": r.genres,
        "styles": r.styles,
        "image_url": r.image_url,
        "last_played_at": last_played_at.isoformat() if last_played_at else None,
    }


@public_router.get("/vinyl")
async def public_vinyl(response: Response, db: AsyncSession = Depends(get_db)):
    """Records on the shelf (not Letting go), for the vinyl picks widget. No notes, tags or ratings."""
    if not settings.PUBLIC_YEAR_USER:
        raise HTTPException(status_code=404, detail="Not found")
    user = await find_user(db, settings.PUBLIC_YEAR_USER)
    if not user:
        raise HTTPException(status_code=404, detail="Not found")
    rows = await load_vinyl(db, user.id)
    records = [vinyl_item(item, played) for item, played in rows if suggestable(item)]
    records.sort(key=lambda r: (r["artist"].lower(), r["title"].lower()))
    response.headers["Cache-Control"] = "public, max-age=300"
    return {"records": records, "generated_at": datetime.now(UTC).isoformat()}


# Turntable for the widget: the same saved picks the app shows, and a way to ask for new ones.
# Moods are limited to the Turntable page's buttons so nobody can send the model their own text,
# and public asks are spaced out so the URL can't keep the model busy.
MOODS = ("", "Mellow", "Upbeat", "Late night", "Sunday morning", "Something I haven't played in a while")
ASK_SPACING_SECONDS = 20
RECENT_PLAYS = 8
_last_public_ask = 0.0


async def _public_user(db: AsyncSession):
    if not settings.PUBLIC_YEAR_USER:
        raise HTTPException(status_code=404, detail="Not found")
    user = await find_user(db, settings.PUBLIC_YEAR_USER)
    if not user:
        raise HTTPException(status_code=404, detail="Not found")
    return user


def pick_out(record, reason) -> dict:
    return {
        "id": str(record.id),
        "title": record.title,
        "artist": record.artist,
        "year": record.year,
        "image_url": record.image_url,
        "last_played_at": record.last_played_at.isoformat() if record.last_played_at else None,
        "reason": reason,
    }


async def load_recent_plays(db: AsyncSession, user_id) -> list[tuple[PlayLog, CollectionItem]]:
    rows = await db.execute(
        select(PlayLog, CollectionItem)
        .join(CollectionItem, CollectionItem.id == PlayLog.item_id)
        .where(PlayLog.user_id == user_id)
        .order_by(PlayLog.played_at.desc())
        .limit(RECENT_PLAYS)
    )
    return list(rows.tuples())


def play_out(play: PlayLog, item: CollectionItem) -> dict:
    r = record_from_item(item, play.played_at)
    return {"id": str(item.id), "title": r.title, "artist": r.artist, "image_url": item.image_url, "played_at": play.played_at.isoformat()}


@public_router.get("/turntable")
async def public_turntable(response: Response, db: AsyncSession = Depends(get_db)):
    """The last Turntable picks (the ones the app shows) and the latest plays."""
    user = await _public_user(db)
    saved = await turntable_picks.load(db, user.id)
    plays = await load_recent_plays(db, user.id)
    response.headers["Cache-Control"] = "no-store"
    return {
        "mood": saved["mood"] if saved else "",
        "created_at": saved["created_at"] if saved else None,
        "fallback": saved["fallback"] if saved else False,
        "message": saved["message"] if saved else None,
        "picks": [pick_out(p["record"], p["reason"]) for p in saved["picks"]] if saved else [],
        "recent": [play_out(play, item) for play, item in plays],
    }


class PublicAsk(BaseModel):
    mood: str = ""


@public_router.post("/turntable/ask", status_code=202)
async def public_turntable_ask(data: PublicAsk, db: AsyncSession = Depends(get_db)):
    """Start a Turntable ask, as the app's Ask button does; poll GET /turntable/ask/{job_id}."""
    global _last_public_ask
    user = await _public_user(db)
    if data.mood not in MOODS:
        raise HTTPException(status_code=422, detail="Unknown mood")
    now = time.monotonic()
    if now - _last_public_ask < ASK_SPACING_SECONDS:
        raise HTTPException(status_code=429, detail="Asked a moment ago. Try again shortly.")
    _last_public_ask = now
    return {"job_id": start_job(user.id, data.mood)}


@public_router.get("/turntable/ask/{job_id}")
async def public_turntable_job(job_id: str, db: AsyncSession = Depends(get_db)):
    user = await _public_user(db)
    job = get_job(user.id, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="That request has expired. Ask again.")
    result = job["result"]
    if job["status"] != "done" or result is None:
        return {"status": job["status"], "picks": []}
    return {
        "status": "done",
        "picks": [pick_out(p["record"], p["reason"]) for p in result["picks"]],
        "fallback": result["fallback"],
        "message": result["message"],
    }
