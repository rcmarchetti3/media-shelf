"""The child's section: a shelf whose movies and shows download by themselves."""

import asyncio
import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.downloads.router import (
    get_fix_ready,
    get_radarr_client,
    get_seerr_client,
    get_sonarr_client,
)
from app.database import get_db
from app.dependencies import get_current_user, require_admin
from app.models.kids_item import KidsItem
from app.models.user import User
from app.services import kids
from app.services.external.arr import ArrClient, ArrError, LibraryEntry, Progress
from app.services.external.seerr import SeerrClient

router = APIRouter()


class KidsItemCreate(BaseModel):
    media_type: str = Field(pattern="^(movie|show|book)$")
    external_id: str = Field(min_length=1, max_length=255)
    title: str = Field(max_length=500)
    image_url: str | None = Field(None, max_length=1000)
    metadata: dict = Field(default_factory=dict)


class KidsItemResponse(BaseModel):
    id: uuid.UUID
    media_type: str
    external_id: str
    title: str
    image_url: str | None
    metadata: dict = Field(validation_alias="metadata_")
    added_at: datetime

    model_config = {"from_attributes": True, "populate_by_name": True}


class KidsShelfResponse(BaseModel):
    enabled: bool
    name: str = ""


class KidsName(BaseModel):
    # Blank goes back to the default
    name: str = Field(max_length=30)


class KidsAddResponse(BaseModel):
    item: KidsItemResponse
    # Null for books, which have nothing to download
    state: str | None = None
    # Why the download didn't start; the title is on the shelf either way
    error: str | None = None


def require_kids_shelf(current_user: User = Depends(require_admin)) -> User:
    if not kids.shelf_enabled():
        raise HTTPException(status_code=404, detail="This section isn't set up")
    return current_user


async def _item(db: AsyncSession, item_id: uuid.UUID) -> KidsItem:
    item = await db.get(KidsItem, item_id)
    if item is None:
        raise HTTPException(status_code=404, detail="Item not found")
    return item


@router.get("/", response_model=KidsShelfResponse)
async def kids_shelf(current_user: User = Depends(get_current_user)):
    """Whether to show the section, and what to call it. Anyone may ask; admins get it."""
    if current_user.role != "admin" or not kids.shelf_enabled():
        return KidsShelfResponse(enabled=False)
    return KidsShelfResponse(enabled=True, name=kids.shelf_name(current_user.preferences))


@router.put("/name", response_model=KidsShelfResponse)
async def rename_shelf(
    data: KidsName, db: AsyncSession = Depends(get_db), current_user: User = Depends(require_kids_shelf)
):
    # A new dict, not an in-place edit: SQLAlchemy only notices JSONB reassignment
    current_user.preferences = {**(current_user.preferences or {}), kids.PREF_KEY: data.name.strip()}
    await db.commit()
    return KidsShelfResponse(enabled=True, name=kids.shelf_name(current_user.preferences))


@router.get("/items", response_model=list[KidsItemResponse])
async def list_items(db: AsyncSession = Depends(get_db), _: User = Depends(require_kids_shelf)):
    result = await db.execute(select(KidsItem).order_by(KidsItem.added_at.desc()))
    return list(result.scalars().all())


@router.post("/items", response_model=KidsAddResponse, status_code=201)
async def add_item(
    data: KidsItemCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_kids_shelf),
    seerr: SeerrClient = Depends(get_seerr_client),
    sonarr: ArrClient = Depends(get_sonarr_client),
    radarr: ArrClient = Depends(get_radarr_client),
):
    item = KidsItem(
        added_by=current_user.id,
        media_type=data.media_type,
        external_id=data.external_id,
        title=data.title,
        image_url=data.image_url,
        metadata_=data.metadata,
    )
    db.add(item)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status_code=409, detail="Already on this shelf")
    await db.refresh(item)

    response = KidsAddResponse(item=KidsItemResponse.model_validate(item))
    if item.media_type in kids.DOWNLOADABLE_TYPES:
        try:
            response.state = await kids.request_download(
                item.media_type, item.external_id, seerr, sonarr if item.media_type == "show" else radarr
            )
        except kids.KidsDownloadError as exc:
            response.state, response.error = "none", str(exc)
    return response


@router.delete("/items/{item_id}", status_code=204)
async def remove_item(
    item_id: uuid.UUID, db: AsyncSession = Depends(get_db), _: User = Depends(require_kids_shelf)
):
    """Takes it off the shelf only: the download and its files in Plex stay."""
    await db.delete(await _item(db, item_id))
    await db.commit()


@router.post("/items/{item_id}/download")
async def retry_download(
    item_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_kids_shelf),
    seerr: SeerrClient = Depends(get_seerr_client),
    sonarr: ArrClient = Depends(get_sonarr_client),
    radarr: ArrClient = Depends(get_radarr_client),
) -> dict:
    """Try again after a request that didn't go through."""
    item = await _item(db, item_id)
    if item.media_type not in kids.DOWNLOADABLE_TYPES:
        raise HTTPException(status_code=422, detail="Only movies and shows can be downloaded.")
    try:
        state = await kids.request_download(
            item.media_type, item.external_id, seerr, sonarr if item.media_type == "show" else radarr
        )
    except kids.KidsDownloadError as exc:
        raise HTTPException(status_code=502, detail=str(exc))
    return {"state": state}


async def _snapshot(
    arr: ArrClient, needed: bool
) -> tuple[dict[str, LibraryEntry], dict[str, Progress]] | None:
    """Library and queue together; None when they can't be read."""
    if not needed or not arr.is_configured:
        return None
    try:
        library, queue = await asyncio.gather(arr.library(), arr.queue_progress())
    except ArrError:
        return None
    return library, queue


@router.get("/status")
async def download_status(
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_kids_shelf),
    seerr: SeerrClient = Depends(get_seerr_client),
    sonarr: ArrClient = Depends(get_sonarr_client),
    radarr: ArrClient = Depends(get_radarr_client),
    fix_ready: tuple[bool, str | None] = Depends(get_fix_ready),
) -> dict:
    """Where every movie and show stands, in the shape /downloads/status uses, plus
    "elsewhere" for titles that already live in the main library."""
    result = await db.execute(select(KidsItem).where(KidsItem.media_type.in_(kids.DOWNLOADABLE_TYPES)))
    items = list(result.scalars().all())
    shows, movies = await asyncio.gather(
        _snapshot(sonarr, any(i.media_type == "show" for i in items)),
        _snapshot(radarr, any(i.media_type == "movie" for i in items)),
    )
    states: dict[str, str] = {}
    progress: dict[str, dict] = {}
    for item in items:
        snapshot = shows if item.media_type == "show" else movies
        if snapshot is None:
            states[str(item.id)] = "unknown"
            continue
        library, queue = snapshot
        entry = queue.get(item.external_id)
        state = kids.state_of(item.media_type, library.get(item.external_id), entry) or "none"
        states[str(item.id)] = state
        if entry is not None and state in ("downloading", "stuck"):
            progress[str(item.id)] = {"percent": entry.percent, "timeleft": entry.timeleft}
    return {
        "enabled": seerr.is_configured,
        "states": states,
        "progress": progress,
        "fix_enabled": fix_ready[0] and (sonarr.is_configured or radarr.is_configured),
    }
