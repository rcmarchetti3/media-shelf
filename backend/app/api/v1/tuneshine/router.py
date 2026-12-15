"""Show the record that's playing on the Tuneshine, see it, or take it down."""

import uuid

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.dependencies import get_current_user
from app.models.user import User
from app.services.external.tuneshine import TuneshineClient, TuneshineError
from app.services.plays import is_owned_vinyl
from app.services.tuneshine_display import DbStore, Showing, current, show_item, stop

router = APIRouter()


def get_tuneshine_client() -> TuneshineClient:
    return TuneshineClient()


def get_tuneshine_store(db: AsyncSession = Depends(get_db)) -> DbStore:
    return DbStore(db)


def _showing(showing: Showing | None) -> dict | None:
    if showing is None:
        return None
    return {
        "item_id": showing.item_id,
        "title": showing.title,
        "artist": showing.artist,
        "clears_at": showing.clears_at,
    }


@router.get("")
async def tuneshine_status(
    current_user: User = Depends(get_current_user),
    store=Depends(get_tuneshine_store),
    client: TuneshineClient = Depends(get_tuneshine_client),
):
    if not client.is_configured:
        return {"enabled": False, "showing": None}
    return {"enabled": True, "showing": _showing(await current(store, current_user.id))}


@router.post("/{item_id}")
async def show_on_tuneshine(
    item_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    store=Depends(get_tuneshine_store),
    client: TuneshineClient = Depends(get_tuneshine_client),
):
    if not client.is_configured:
        raise HTTPException(status_code=404, detail="No Tuneshine is set up")
    item = await store.item(item_id)
    if item is None or item.user_id != current_user.id:
        raise HTTPException(status_code=404, detail="Item not found")
    if not is_owned_vinyl(item):
        raise HTTPException(status_code=422, detail="Only records on your shelf can go on the Tuneshine.")
    try:
        showing = await show_item(store, current_user.id, item, client)
    except TuneshineError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return _showing(showing)


@router.delete("", status_code=204)
async def stop_tuneshine(
    current_user: User = Depends(get_current_user),
    store=Depends(get_tuneshine_store),
    client: TuneshineClient = Depends(get_tuneshine_client),
):
    if client.is_configured:
        await stop(store, current_user.id, client)
    return Response(status_code=204)
