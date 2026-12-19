"""Now watching: the public, opt-in user's in-progress shows and movies, for the iOS widget.

Uses the same opt-in as the public year list (PUBLIC_YEAR_USER). No notes, tags or ratings.
The id is only there so a tap can open the item page, which still needs a login.
"""

from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.year.router import find_user
from app.config import settings
from app.database import get_db
from app.models.collection_item import CollectionItem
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
