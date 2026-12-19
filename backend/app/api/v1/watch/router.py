import uuid
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, field_validator
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.dependencies import get_current_user
from app.models.user import User
from app.services import watch_picks
from app.services.watch import MAX_PROMPT, normalize_prompt
from app.services.watch_jobs import get_job, start_job

router = APIRouter()

Kind = Literal["any", "movie", "show"]
Source = Literal["mine", "new", "both"]


class AskRequest(BaseModel):
    prompt: str | None = None
    kind: Kind = "any"
    source: Source = "both"

    @field_validator("prompt")
    @classmethod
    def _prompt(cls, v: str | None) -> str:
        v = normalize_prompt(v)
        if len(v) > MAX_PROMPT:
            raise ValueError(f"Keep it to {MAX_PROMPT} characters or fewer.")
        return v


class WatchPick(BaseModel):
    # "list": from Up Next, in progress, or a rewatch. "new": a TMDB title they don't have.
    source: Literal["list", "new"]
    reason: str | None
    # Set when it's in the collection (always for list picks; for new ones once added)
    item_id: uuid.UUID | None
    media_type: str
    title: str
    year: str | None
    image_url: str | None
    external_id: str | None
    status: str | None
    added_at: datetime | None
    rating: int | None
    current_season: int | None
    total_seasons: int | None
    overview: str | None
    # The TMDB metadata, for adding a new pick to Up Next
    metadata: dict | None


class AskJob(BaseModel):
    status: str
    picks: list[WatchPick] = []
    fallback: bool = False
    message: str | None = None


class SavedPicks(BaseModel):
    prompt: str
    kind: Kind
    source: Source
    created_at: datetime | None
    picks: list[WatchPick]
    fallback: bool = False
    message: str | None = None


@router.post("/ask", status_code=202)
async def ask(data: AskRequest, current_user: User = Depends(get_current_user)):
    """Start picking; poll GET /ask/{job_id} until status isn't "pending"."""
    return {"job_id": start_job(current_user.id, data.prompt or "", data.kind, data.source)}


@router.get("/ask/{job_id}", response_model=AskJob)
async def ask_status(job_id: str, current_user: User = Depends(get_current_user)):
    job = get_job(current_user.id, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="That request has expired. Ask again.")
    result = job["result"]
    if job["status"] != "done" or result is None:
        return AskJob(status=job["status"])
    return AskJob(
        status="done",
        picks=[WatchPick(**watch_picks.pick_out(p)) for p in result["picks"]],
        fallback=result["fallback"],
        message=result["message"],
    )


@router.get("/picks", response_model=SavedPicks | None)
async def saved_picks(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """The last finished ask, kept until the next one; null if there's none."""
    saved = await watch_picks.load(db, current_user.id)
    if saved is None:
        return None
    return SavedPicks(
        prompt=saved["prompt"],
        kind=saved["kind"],
        source=saved["source"],
        created_at=saved["created_at"],
        picks=[WatchPick(**watch_picks.pick_out(p)) for p in saved["picks"]],
        fallback=saved["fallback"],
        message=saved["message"],
    )
