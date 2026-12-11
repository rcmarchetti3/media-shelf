import uuid
from datetime import datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.dependencies import get_current_user
from app.models.user import User
from app.services.plays import owned_vinyl_with_last_played
from app.services.recommendations import _creator

router = APIRouter()


class TurntableRecord(BaseModel):
    id: uuid.UUID
    title: str
    artist: str
    image_url: str | None
    last_played_at: datetime | None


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
        )
        for item, played in await owned_vinyl_with_last_played(db, current_user.id)
    ]
    return sorted(records, key=lambda r: (r.artist.lower(), r.title.lower()))
