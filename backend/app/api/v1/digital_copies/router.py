"""Get a digital copy of a record on the shelf: match it on MusicBrainz, send it to Lidarr."""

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
from app.services.external.lidarr import LidarrClient, LidarrError
from app.services.musicbrainz_album import MusicBrainz, MusicBrainzUnavailable, cached_album_id

router = APIRouter()

CopyState = Literal["none", "requested", "downloading", "stuck", "available", "unknown"]
# Want-list records aren't on the shelf yet, so there's nothing to copy
NOT_OWNED = {"wishlist", "want_to_watch", "want_to_play"}


def get_lidarr_client() -> LidarrClient:
    return LidarrClient()


def get_musicbrainz() -> MusicBrainz:
    return MusicBrainz()


def _eligible(item: CollectionItem, user: User) -> bool:
    return item.user_id == user.id and item.media_type == "vinyl" and item.status not in NOT_OWNED


class StatusRequest(BaseModel):
    item_ids: list[uuid.UUID] = Field(max_length=100)


@router.post("/status")
async def copy_status(
    data: StatusRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_admin),
    lidarr: LidarrClient = Depends(get_lidarr_client),
) -> dict:
    """Matched records report Lidarr's state; unmatched ones are "none" until requested,
    so this never waits on MusicBrainz."""
    if not lidarr.is_configured:
        return {"enabled": False, "states": {}, "progress": {}}
    result = await db.execute(
        select(CollectionItem).where(
            CollectionItem.id.in_(data.item_ids), CollectionItem.user_id == current_user.id
        )
    )
    items = [i for i in result.scalars().all() if _eligible(i, current_user)]
    mbids = {str(i.id): cached_album_id(i) for i in items}
    try:
        found = await lidarr.status(sorted({m for m in mbids.values() if m}))
    except LidarrError:
        return {"enabled": True, "states": {k: "unknown" for k in mbids}, "progress": {}}
    states: dict[str, CopyState] = {}
    progress: dict[str, dict] = {}
    for item_id, mbid in mbids.items():
        status = found.get(mbid) if mbid else None
        states[item_id] = status.state if status else "none"
        if status and status.percent is not None:
            progress[item_id] = {"percent": status.percent, "timeleft": status.timeleft}
    return {"enabled": True, "states": states, "progress": progress}


@router.post("/{item_id}")
async def request_copy(
    item_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_admin),
    lidarr: LidarrClient = Depends(get_lidarr_client),
    musicbrainz: MusicBrainz = Depends(get_musicbrainz),
) -> dict:
    item = await db.get(CollectionItem, item_id)
    if item is None or item.user_id != current_user.id:
        raise HTTPException(status_code=404, detail="Item not found")
    if not _eligible(item, current_user):
        raise HTTPException(status_code=422, detail="Only records on your shelf can get a digital copy.")
    if not lidarr.is_configured:
        raise HTTPException(status_code=503, detail="Lidarr isn't set up in MediaShelf.")
    had_match = cached_album_id(item) is not None
    try:
        mbid = await musicbrainz.album_id(item)
    except MusicBrainzUnavailable:
        raise HTTPException(status_code=503, detail="MusicBrainz is busy right now. Try again in a minute.")
    if mbid is None:
        raise HTTPException(
            status_code=422,
            detail="Couldn't match this record on MusicBrainz. Add its MusicBrainz album ID under Edit.",
        )
    if not had_match:
        await db.commit()  # keep the match even if Lidarr fails below
    try:
        state = await lidarr.request(mbid)
    except LidarrError as exc:  # includes AlbumNotFound; messages are written for people
        raise HTTPException(status_code=502, detail=str(exc)[:300])
    return {"state": state, "musicbrainz_album_id": mbid}
