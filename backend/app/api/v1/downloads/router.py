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
from app.models.kids_item import KidsItem
from app.models.user import User
from app.services.external.arr import ArrClient, ArrError, Progress
from app.services.external.seerr import SeerrClient, SeerrError
from app.services.stuck_fix import jobs as stuck_jobs

router = APIRouter()

ItemState = Literal[
    "none", "requested", "downloading", "stuck", "available", "unknown", "unavailable"
]
DOWNLOADABLE_TYPES = ("movie", "documentary", "show")


def get_seerr_client() -> SeerrClient:
    return SeerrClient()


def get_sonarr_client() -> ArrClient:
    return ArrClient(kind="sonarr")


def get_radarr_client() -> ArrClient:
    return ArrClient(kind="radarr")


def get_fix_ready() -> tuple[bool, str | None]:
    """Is Fix usable with FIX_PROVIDER (Claude Code helper or API key)?"""
    return stuck_jobs.fix_ready()


async def _queue(client: ArrClient) -> dict[str, Progress]:
    """Download progress by TMDB ID; empty when not set up or unreachable."""
    if not client.is_configured:
        return {}
    try:
        return await client.queue_progress()
    except ArrError:
        return {}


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
    sonarr: ArrClient = Depends(get_sonarr_client),
    radarr: ArrClient = Depends(get_radarr_client),
    fix_ready: tuple[bool, str | None] = Depends(get_fix_ready),
) -> dict:
    fix_enabled = fix_ready[0] and (sonarr.is_configured or radarr.is_configured)
    if not seerr.is_configured:
        return {"enabled": False, "states": {}, "progress": {}, "fix_enabled": False}
    result = await db.execute(
        select(CollectionItem).where(
            CollectionItem.id.in_(data.item_ids),
            CollectionItem.user_id == current_user.id,
        )
    )
    items = [i for i in result.scalars().all() if _eligible(i, current_user)]
    if not items:
        return {"enabled": True, "states": {}, "progress": {}, "fix_enabled": fix_enabled}
    has = {t: any(i.media_type == t for i in items) for t in DOWNLOADABLE_TYPES}
    no_queue: dict[str, Progress] = {}

    async def nothing() -> dict[str, Progress]:
        return no_queue

    seerr_states, show_queue, movie_queue = await asyncio.gather(
        asyncio.gather(*(_state(i, seerr) for i in items)),
        _queue(sonarr) if has["show"] else nothing(),
        _queue(radarr) if has["movie"] or has["documentary"] else nothing(),
    )
    queues = {"show": show_queue, "movie": movie_queue, "documentary": movie_queue}
    states: dict[str, ItemState] = {}
    progress: dict[str, dict] = {}
    for item, state in zip(items, seerr_states):
        entry = queues[item.media_type].get(item.external_id or "")
        if entry is not None:
            state = "stuck" if entry.stuck else "downloading"
            progress[str(item.id)] = {"percent": entry.percent, "timeleft": entry.timeleft}
        states[str(item.id)] = state
    return {"enabled": True, "states": states, "progress": progress, "fix_enabled": fix_enabled}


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


# --- Fix a stuck download with Claude: investigate → owner reviews → Apply ---


@router.post("/{item_id}/fix", status_code=202)
async def start_stuck_fix(
    item_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_admin),
    sonarr: ArrClient = Depends(get_sonarr_client),
    radarr: ArrClient = Depends(get_radarr_client),
    fix_ready: tuple[bool, str | None] = Depends(get_fix_ready),
) -> dict:
    item = await db.get(CollectionItem, item_id)
    if item is None:
        # The child's section uses the same Fix; its titles are shared between admins
        item = await db.get(KidsItem, item_id)
        fixable = item is not None and item.media_type in DOWNLOADABLE_TYPES
    elif item.user_id != current_user.id:
        item = None
    else:
        fixable = _eligible(item, current_user)
    if item is None:
        raise HTTPException(status_code=404, detail="Item not found")
    if not fixable or not item.external_id:
        raise HTTPException(status_code=422, detail="Only Up Next movies and shows can be fixed.")
    if not fix_ready[0]:
        raise HTTPException(status_code=503, detail=fix_ready[1])
    arr = sonarr if item.media_type == "show" else radarr
    if not arr.is_configured:
        raise HTTPException(status_code=503, detail=f"{arr.kind.capitalize()} isn't set up in MediaShelf.")
    try:
        queue = await arr.queue_progress()
    except ArrError:
        raise HTTPException(status_code=502, detail=f"Couldn't reach {arr.kind.capitalize()}.")
    entry = queue.get(item.external_id)
    if entry is None or not entry.stuck:
        raise HTTPException(status_code=409, detail="This download isn't stuck anymore.")
    arrs = {c.kind: c for c in (sonarr, radarr) if c.is_configured}
    return {"job_id": stuck_jobs.start_fix(current_user.id, item, arrs=arrs)}


@router.get("/fix/{job_id}")
async def get_stuck_fix(job_id: str, current_user: User = Depends(require_admin)) -> dict:
    job = stuck_jobs.get_job(job_id, current_user.id)
    if job is None:
        raise HTTPException(status_code=404, detail="That fix has expired. Start it again.")
    return job


@router.post("/fix/{job_id}/apply")
async def apply_stuck_fix(job_id: str, current_user: User = Depends(require_admin)) -> dict:
    try:
        return stuck_jobs.start_apply(job_id, current_user.id)
    except stuck_jobs.JobNotFound:
        raise HTTPException(status_code=404, detail="That fix has expired. Start it again.")
    except stuck_jobs.JobConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc))
