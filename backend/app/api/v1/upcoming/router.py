"""Coming soon: what's landing on the streaming services someone picked."""

import uuid
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.downloads.router import get_seerr_client
from app.database import get_db
from app.dependencies import get_current_user
from app.models.collection_item import CollectionItem
from app.models.recommendation_feedback import RecommendationFeedback
from app.models.user import User
from app.services import upcoming, upcoming_taste
from app.services.external.seerr import SeerrClient
from app.services.watch import KINDS, catalog_type

router = APIRouter()


class ServiceOut(BaseModel):
    key: str
    name: str
    selected: bool


class ServicesIn(BaseModel):
    services: list[str]


class Match(BaseModel):
    score: float
    reason: str


class UpcomingItem(BaseModel):
    external_id: str
    media_type: str
    title: str
    year: str | None
    image_url: str | None
    metadata: dict
    services: list[str]
    date: str
    # "digital": a theatrical film's home release; "theaters": no home date announced yet
    date_kind: Literal["streaming", "digital", "theaters"]
    season: int | None
    # Set when it's already in the collection
    item_id: uuid.UUID | None
    status: str | None
    # How well it fits what they rate and watch; null when it doesn't stand out
    match: Match | None


class UpcomingOut(BaseModel):
    configured: bool
    services: list[ServiceOut]
    items: list[UpcomingItem] = []
    # Services TMDB couldn't be reached for
    unavailable: list[str] = []
    can_download: bool = False


def _services(user: User) -> list[ServiceOut]:
    picked = upcoming.chosen(user.preferences)
    return [ServiceOut(key=s.key, name=s.name, selected=s.key in picked) for s in upcoming.SERVICES]


@router.put("/services", response_model=list[ServiceOut])
async def choose_services(
    data: ServicesIn,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if any(k not in upcoming.BY_KEY for k in data.services):
        raise HTTPException(status_code=422, detail="Unknown streaming service")
    # A new dict, not an in-place edit: SQLAlchemy only notices JSONB reassignment
    current_user.preferences = {
        **(current_user.preferences or {}),
        upcoming.PREF_KEY: list(dict.fromkeys(data.services)),
    }
    await db.commit()
    return _services(current_user)


@router.get("/", response_model=UpcomingOut)
async def list_upcoming(
    media_type: Literal["movie", "show", "documentary"],
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    seerr: SeerrClient = Depends(get_seerr_client),
):
    services = _services(current_user)
    if not upcoming.client.is_configured:
        return UpcomingOut(configured=False, services=services)
    keys = [s.key for s in services if s.selected]
    if not keys:
        return UpcomingOut(configured=True, services=services)
    items = list(
        (
            await db.execute(
                select(CollectionItem).where(
                    CollectionItem.user_id == current_user.id,
                    CollectionItem.media_type.in_(KINDS["any"]),
                )
            )
        ).scalars()
    )
    feedback = (
        await db.execute(
            select(RecommendationFeedback).where(RecommendationFeedback.user_id == current_user.id)
        )
    ).scalars()
    passed = {(catalog_type(f.media_type), f.external_id) for f in feedback}
    entries, unavailable = await upcoming.coming_soon(keys)
    mine = upcoming.personalize([e for e in entries if e["media_type"] == media_type], items, passed)
    mine = await upcoming_taste.tailor(mine, items)
    return UpcomingOut(
        configured=True,
        services=services,
        items=[UpcomingItem(**e) for e in mine],
        unavailable=unavailable,
        can_download=seerr.is_configured and current_user.role == "admin",
    )
