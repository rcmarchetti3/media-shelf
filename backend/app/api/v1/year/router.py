"""Year in Review lists: the signed-in user's (with review data) and one public, opt-in user's."""

import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.database import get_db
from app.dependencies import get_current_user
from app.models.collection_item import CollectionItem
from app.models.user import User
from app.services.year import (
    IMPORT_DAY,
    IN_PROGRESS,
    TERMINAL,
    _local,
    build_year,
    year_bucket,
)

router = APIRouter()
public_router = APIRouter()

EXCLUDED = ("wishlist", "want_to_watch", "want_to_play", "want_to_read")


def _check_year(year: int) -> None:
    if not 2000 <= year <= 2100:
        raise HTTPException(status_code=404, detail="Not found")


async def find_user(db: AsyncSession, username: str) -> User | None:
    result = await db.execute(select(User).where(User.username == username))
    return result.scalar_one_or_none()


async def load_year_items(db: AsyncSession, user_id: uuid.UUID) -> list[CollectionItem]:
    kept = or_(CollectionItem.status.is_(None), CollectionItem.status.not_in(EXCLUDED))
    result = await db.execute(
        select(CollectionItem).where(CollectionItem.user_id == user_id, kept)
    )
    return list(result.scalars().all())


def _review_item(item: CollectionItem) -> dict:
    return {
        "id": str(item.id),
        "title": item.title,
        "media_type": item.media_type,
        "status": item.status,
        "image_url": item.image_url,
        "finished_at": item.finished_at.isoformat() if item.finished_at else None,
        # Only a set date can be cleared; an undated still-going item is in by its added date
        "removable": item.finished_at is not None,
    }


@router.get("/{year}")
async def my_year(
    year: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _check_year(year)
    tz = settings.YEAR_TZ
    items = await load_year_items(db, user.id)
    data = build_year(items, year, tz)
    dated = [i for i in items if i.media_type != "vinyl" and year_bucket(i, year, tz)]
    import_day = [
        i for i in items
        if i.media_type != "vinyl"
        and i.status in (TERMINAL | IN_PROGRESS)
        and i.finished_at is None
        and _local(i.added_at, tz).date() == IMPORT_DAY
    ]
    data["review"] = {
        "dated": [_review_item(i) for i in sorted(dated, key=lambda i: (i.media_type, i.title))],
        "import_day": [_review_item(i) for i in sorted(import_day, key=lambda i: (i.media_type, i.title))],
    }
    return data


@public_router.get("/{year}")
async def public_year(year: int, response: Response, db: AsyncSession = Depends(get_db)):
    _check_year(year)
    if not settings.PUBLIC_YEAR_USER:
        raise HTTPException(status_code=404, detail="Not found")
    user = await find_user(db, settings.PUBLIC_YEAR_USER)
    if not user:
        raise HTTPException(status_code=404, detail="Not found")
    data = build_year(await load_year_items(db, user.id), year, settings.YEAR_TZ)
    data["generated_at"] = datetime.now(UTC).isoformat()
    response.headers["Cache-Control"] = "public, max-age=300"
    return data
