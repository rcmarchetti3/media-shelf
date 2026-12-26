import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.dependencies import get_current_user
from app.models.user import User
from app.services.plays import owned_vinyl_with_last_played, suggestable
from app.services.recommendations import _creator
from app.services.turntable import MAX_PICKS, Record, normalize_mood
from app.services import turntable_picks
from app.services.turntable_jobs import get_job, start_job

router = APIRouter()


class TurntableRecord(BaseModel):
    id: uuid.UUID
    title: str
    artist: str
    image_url: str | None
    last_played_at: datetime | None
    # False for Letting go records: still yours to log, but never suggested
    suggestable: bool = True


@router.get("/records", response_model=list[TurntableRecord])
async def list_records(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Every record on the shelf, slim, for the Now Playing search."""
    records = [
        TurntableRecord(
            id=item.id,
            title=item.title,
            artist=_creator(item),
            image_url=item.image_url,
            last_played_at=played,
            suggestable=suggestable(item),
        )
        for item, played in await owned_vinyl_with_last_played(db, current_user.id)
    ]
    return sorted(records, key=lambda r: (r.artist.lower(), r.title.lower()))


class AskRequest(BaseModel):
    mood: str | None = None

    @field_validator("mood")
    @classmethod
    def _mood(cls, v: str | None) -> str:
        v = normalize_mood(v)
        if len(v) > 200:
            raise ValueError("Keep the mood to 200 characters or fewer.")
        return v


class AskPick(BaseModel):
    item: TurntableRecord
    reason: str | None


class AskJob(BaseModel):
    status: str
    picks: list[AskPick] = []
    fallback: bool = False
    message: str | None = None


def _record_out(r: Record) -> TurntableRecord:
    return TurntableRecord(
        id=r.id, title=r.title, artist=r.artist, image_url=r.image_url, last_played_at=r.last_played_at
    )


@router.post("/ask", status_code=202)
async def ask(data: AskRequest, current_user: User = Depends(get_current_user)):
    """Start picking; poll GET /ask/{job_id} until status isn't "pending"."""
    return {"job_id": start_job(current_user.id, data.mood or "")}


@router.get("/ask/{job_id}", response_model=AskJob)
async def ask_status(
    job_id: str,
    current_user: User = Depends(get_current_user),
):
    job = get_job(current_user.id, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="That request has expired. Ask again.")
    result = job["result"]
    if job["status"] != "done" or result is None:
        return AskJob(status=job["status"])
    return AskJob(
        status="done",
        picks=[AskPick(item=_record_out(p["record"]), reason=p["reason"]) for p in result["picks"]],
        fallback=result["fallback"],
        message=result["message"],
    )


class SavedPicks(BaseModel):
    mood: str
    created_at: datetime | None
    picks: list[AskPick]
    fallback: bool = False
    message: str | None = None
    # Chosen by the iPhone app's own model instead of the server's
    on_phone: bool = False


@router.get("/picks", response_model=SavedPicks | None)
async def saved_picks(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """The last finished ask, kept until the next one; null if there's none."""
    saved = await turntable_picks.load(db, current_user.id)
    if saved is None:
        return None
    return SavedPicks(
        mood=saved["mood"],
        created_at=saved["created_at"],
        picks=[AskPick(item=_record_out(p["record"]), reason=p["reason"]) for p in saved["picks"]],
        fallback=saved["fallback"],
        message=saved["message"],
        on_phone=saved["on_phone"],
    )


class PhonePick(BaseModel):
    item_id: uuid.UUID
    reason: str | None = Field(default=None, max_length=500)


class PhonePicks(AskRequest):
    picks: list[PhonePick] = Field(min_length=1, max_length=MAX_PICKS)


@router.put("/picks", status_code=204)
async def save_phone_picks(
    data: PhonePicks,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Keep picks the iPhone app made itself, so the web app and widgets show them too."""
    result = turntable_picks.from_phone(
        [(p.item_id, p.reason) for p in data.picks], await owned_vinyl_with_last_played(db, current_user.id)
    )
    if not result["picks"]:
        raise HTTPException(status_code=422, detail="None of those records are on your shelf.")
    await turntable_picks.save(db, current_user.id, result, data.mood or "", datetime.now(UTC))
