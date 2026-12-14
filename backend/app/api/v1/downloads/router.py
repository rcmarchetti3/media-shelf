"""Send Up Next movies and shows to Seerr, and report where each one stands."""

import asyncio
import uuid
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.dependencies import require_admin
from app.models.collection_item import CollectionItem
from app.models.user import User
from app.services.external.seerr import SeerrClient, SeerrError

router = APIRouter()

ItemState = Literal["none", "requested", "available", "unknown", "unavailable"]
DOWNLOADABLE_TYPES = ("movie", "show")


def get_seerr_client() -> SeerrClient:
    return SeerrClient()


class StatusRequest(BaseModel):
    item_ids: list[uuid.UUID] = Field(max_length=100)


def _eligible(item: CollectionItem, user: User) -> bool:
    return (
        item.user_id == user.id
        and item.media_type in DOWNLOADABLE_TYPES
        and item.status == "want_to_watch"
    )


async def _state(item: CollectionItem, seerr: SeerrClient) -> ItemState:
    if not item.external_id:
        return "unavailable"
    try:
        return await seerr.get_state(item.media_type, item.external_id)
    except (SeerrError, ValueError):
        return "unknown"


@router.post("/status")
async def download_status(
    data: StatusRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_admin),
    seerr: SeerrClient = Depends(get_seerr_client),
) -> dict:
    if not seerr.is_configured:
        return {"enabled": False, "states": {}}
    result = await db.execute(
        select(CollectionItem).where(
            CollectionItem.id.in_(data.item_ids),
            CollectionItem.user_id == current_user.id,
        )
    )
    items = [i for i in result.scalars().all() if _eligible(i, current_user)]
    states = await asyncio.gather(*(_state(i, seerr) for i in items))
    return {"enabled": True, "states": {str(i.id): s for i, s in zip(items, states)}}


@router.post("/{item_id}")
async def request_download(
    item_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_admin),
    seerr: SeerrClient = Depends(get_seerr_client),
) -> dict:
    item = await db.get(CollectionItem, item_id)
    if item is None or item.user_id != current_user.id:
        raise HTTPException(status_code=404, detail="Item not found")
    if not _eligible(item, current_user) or not item.external_id:
        raise HTTPException(
            status_code=422, detail="Only Up Next movies and shows can be downloaded."
        )
    if not seerr.is_configured:
        raise HTTPException(status_code=503, detail="Seerr isn't set up")
    try:
        state = await seerr.request(item.media_type, item.external_id)
    except (SeerrError, ValueError):
        raise HTTPException(status_code=502, detail="Couldn't reach Seerr")
    return {"state": state}
