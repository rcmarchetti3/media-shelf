import logging
import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.dependencies import get_current_user
from app.models.collection_item import CollectionItem
from app.models.play_log import PlayLog
from app.models.user import User
from app.services.plays import is_owned_vinyl
from app.services.recommendations import _creator
from app.api.v1.tuneshine.router import get_tuneshine_client, get_tuneshine_store
from app.services.external.tuneshine import TuneshineClient
from app.services.tuneshine_display import stop as stop_tuneshine

log = logging.getLogger(__name__)

router = APIRouter()


class PlayCreate(BaseModel):
    item_id: uuid.UUID


class PlayResponse(BaseModel):
    id: uuid.UUID
    item_id: uuid.UUID
    played_at: datetime
    title: str
    artist: str
    image_url: str | None


def _response(play: PlayLog, item: CollectionItem) -> PlayResponse:
    return PlayResponse(
        id=play.id,
        item_id=item.id,
        played_at=play.played_at,
        title=item.title,
        artist=_creator(item),
        image_url=item.image_url,
    )


@router.post("", response_model=PlayResponse, status_code=201)
async def log_play(
    data: PlayCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    item = await db.get(CollectionItem, data.item_id)
    if item is None or item.user_id != current_user.id:
        raise HTTPException(status_code=404, detail="Item not found")
    if not is_owned_vinyl(item):
        raise HTTPException(status_code=422, detail="Only records on your shelf can be logged.")
    play = PlayLog(user_id=current_user.id, item_id=item.id)
    db.add(play)
    await db.commit()
    await db.refresh(play)
    return _response(play, item)


@router.delete("/{play_id}", status_code=204)
async def undo_play(
    play_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    store=Depends(get_tuneshine_store),
    tuneshine: TuneshineClient = Depends(get_tuneshine_client),
):
    play = await db.get(PlayLog, play_id)
    if play is None or play.user_id != current_user.id:
        raise HTTPException(status_code=404, detail="Play not found")
    item_id = play.item_id
    await db.delete(play)
    await db.commit()
    # An undone play shouldn't leave its record on the Tuneshine
    if tuneshine.is_configured:
        try:
            await stop_tuneshine(store, current_user.id, tuneshine, item_id=item_id)
        except Exception:  # noqa: BLE001 - the undo already succeeded
            log.warning("Couldn't clear the Tuneshine after undoing a play", exc_info=True)


@router.get("", response_model=list[PlayResponse])
async def recent_plays(
    limit: int = Query(20, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    rows = await db.execute(
        select(PlayLog, CollectionItem)
        .join(CollectionItem, CollectionItem.id == PlayLog.item_id)
        .where(PlayLog.user_id == current_user.id)
        .order_by(PlayLog.played_at.desc())
        .limit(limit)
    )
    return [_response(play, item) for play, item in rows.tuples()]
