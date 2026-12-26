"""Play log queries shared by the plays and turntable endpoints.

Only records actually on the shelf count: vinyl whose status isn't a
"want" status. No status means owned, as on the Collection page.
"""

import uuid
from datetime import datetime

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.collection_item import CollectionItem
from app.models.play_log import PlayLog
from app.schemas.collection import CollectionItemResponse

# Same list as frontend/src/lib/statuses.ts WANT_STATUSES
WANT_STATUSES: tuple[str, ...] = ("want_to_watch", "want_to_play", "wishlist")
# Owned, but on its way out: never suggested on Turntable, not counted as taste
LETTING_GO = "letting_go"


def is_owned_vinyl(item: CollectionItem) -> bool:
    return item.media_type == "vinyl" and item.status not in WANT_STATUSES


def suggestable(item: CollectionItem) -> bool:
    """Whether Turntable may suggest this owned record."""
    return item.status != LETTING_GO


def apply_shelved_transition(item: CollectionItem, old_status: str | None) -> None:
    """Stamp the item when it leaves Up Next, so it lands at the front of the shelf."""
    if item.status in WANT_STATUSES:
        item.shelved_at = None
    elif old_status in WANT_STATUSES:
        # The database clock, like added_at, so the two sort together
        item.shelved_at = func.now()


def owned_clause():
    """Items the user has, not ones they want: no status, or any non-want status."""
    return or_(CollectionItem.status.is_(None), CollectionItem.status.not_in(WANT_STATUSES))


def _owned_vinyl_filter(user_id: uuid.UUID):
    return (
        CollectionItem.user_id == user_id,
        CollectionItem.media_type == "vinyl",
        owned_clause(),
    )


async def owned_vinyl_with_last_played(
    db: AsyncSession, user_id: uuid.UUID
) -> list[tuple[CollectionItem, datetime | None]]:
    last = (
        select(PlayLog.item_id, func.max(PlayLog.played_at).label("last_played_at"))
        .where(PlayLog.user_id == user_id)
        .group_by(PlayLog.item_id)
        .subquery()
    )
    rows = await db.execute(
        select(CollectionItem, last.c.last_played_at)
        .outerjoin(last, last.c.item_id == CollectionItem.id)
        .where(*_owned_vinyl_filter(user_id))
    )
    return [(item, played) for item, played in rows.tuples()]


async def play_stats(db: AsyncSession, item_id: uuid.UUID) -> tuple[datetime | None, int]:
    row = await db.execute(
        select(func.max(PlayLog.played_at), func.count(PlayLog.id)).where(PlayLog.item_id == item_id)
    )
    last, count = row.one()
    return last, count


async def item_response(db: AsyncSession, item: CollectionItem) -> CollectionItemResponse:
    """The item as the API returns it, with play stats for vinyl."""
    response = CollectionItemResponse.model_validate(item)
    if item.media_type != "vinyl":
        return response
    last_played_at, play_count = await play_stats(db, item.id)
    return response.model_copy(update={"last_played_at": last_played_at, "play_count": play_count})
