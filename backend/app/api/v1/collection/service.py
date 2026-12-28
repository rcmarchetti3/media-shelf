import uuid
from datetime import UTC, datetime

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.collection_item import CollectionItem
from app.schemas.collection import CollectionItemCreate, CollectionItemUpdate
from app.services.plays import WANT_STATUSES, apply_shelved_transition, owned_clause
from app.services.title_match import matching_ids
from app.services.tmdb_genres import fetch_genres, needs_genres
from app.services.vinyl_year import apply_original_year, fetch_original_year, needs_original_year
from app.services.year import apply_finish_transition


def mark_watched(item: CollectionItem) -> None:
    """Seeing it in theaters is watching it, so it leaves Up Next. A status past that stays."""
    if item.status is None or item.status in WANT_STATUSES:
        item.status = "watched"


async def find_duplicate(
    db: AsyncSession, user_id: uuid.UUID, data: CollectionItemCreate
) -> CollectionItem | None:
    """The item this add would repeat (only knowable when external_id is provided)."""
    if not data.external_id:
        return None
    existing = await db.execute(
        select(CollectionItem).where(
            CollectionItem.user_id == user_id,
            CollectionItem.media_type == data.media_type,
            CollectionItem.external_id == data.external_id,
        )
    )
    return existing.scalar_one_or_none()


async def create_item(
    db: AsyncSession, user_id: uuid.UUID, data: CollectionItemCreate
) -> CollectionItem:
    """Add an item. Callers check find_duplicate first."""

    metadata = dict(data.metadata or {})
    # Search results carry only genre ids; fetch the names (best effort)
    if needs_genres(data.media_type, metadata):
        genres = await fetch_genres(data.media_type, metadata["tmdb_id"])
        if genres:
            metadata["genres"] = genres
    # Discogs search gives the pressing's year; use the album's original year (best effort)
    if needs_original_year(data.media_type, metadata):
        updated = apply_original_year(metadata, await fetch_original_year(metadata["master_id"]))
        if updated:
            metadata = updated

    item = CollectionItem(
        user_id=user_id,
        media_type=data.media_type,
        external_id=data.external_id,
        title=data.title,
        image_url=data.image_url,
        metadata_=metadata,
        rating=data.rating,
        status=data.status,
        notes=data.notes,
        tags=data.tags,
        is_favorite=data.is_favorite,
        seen_in_theaters=data.seen_in_theaters,
        theater=data.theater,
        finished_at=data.finished_at,
    )
    if data.seen_in_theaters and data.status is None:
        mark_watched(item)
    apply_finish_transition(
        item, None, explicit="finished_at" in data.model_fields_set, now=datetime.now(UTC)
    )
    db.add(item)
    await db.commit()
    await db.refresh(item)
    return item


async def get_items(
    db: AsyncSession,
    user_id: uuid.UUID,
    media_type: str | None = None,
    status: list[str] | None = None,
    exclude_status: list[str] | None = None,
    is_favorite: bool | None = None,
    seen_in_theaters: bool | None = None,
    tags: list[str] | None = None,
    q: str | None = None,
    sort_by: str = "added_at",
    sort_order: str = "desc",
    page: int = 1,
    page_size: int = 20,
) -> tuple[list[CollectionItem], int]:
    query = select(CollectionItem).where(CollectionItem.user_id == user_id)
    count_query = select(func.count(CollectionItem.id)).where(
        CollectionItem.user_id == user_id
    )

    if media_type:
        query = query.where(CollectionItem.media_type == media_type)
        count_query = count_query.where(CollectionItem.media_type == media_type)

    if status:
        query = query.where(CollectionItem.status.in_(status))
        count_query = count_query.where(CollectionItem.status.in_(status))

    if exclude_status:
        # NULL status counts as "not excluded"; a bare NOT IN would drop those rows
        kept = or_(CollectionItem.status.is_(None), CollectionItem.status.not_in(exclude_status))
        query = query.where(kept)
        count_query = count_query.where(kept)

    if is_favorite is not None:
        query = query.where(CollectionItem.is_favorite == is_favorite)
        count_query = count_query.where(CollectionItem.is_favorite == is_favorite)

    if seen_in_theaters is not None:
        query = query.where(CollectionItem.seen_in_theaters == seen_in_theaters)
        count_query = count_query.where(CollectionItem.seen_in_theaters == seen_in_theaters)

    if tags:
        query = query.where(CollectionItem.tags.overlap(tags))
        count_query = count_query.where(CollectionItem.tags.overlap(tags))

    if q:
        # Matched here, not in SQL, so a slightly wrong title still finds its item
        titles = await db.execute(query.with_only_columns(CollectionItem.id, CollectionItem.title))
        matches = CollectionItem.id.in_(matching_ids(q, titles.tuples()))
        query = query.where(matches)
        count_query = count_query.where(matches)

    # Sorting
    if sort_by == "added_at":
        # Newest on this shelf: the day it left Up Next, if it was ever there
        sort_column = func.coalesce(CollectionItem.shelved_at, CollectionItem.added_at)
    else:
        sort_column = getattr(CollectionItem, sort_by, CollectionItem.added_at)
    direction = sort_column.asc() if sort_order == "asc" else sort_column.desc()
    # Unrated and undated ones go last either way. The id keeps ties, like two
    # movies seen the same day, from repeating or going missing between pages.
    query = query.order_by(direction.nulls_last(), CollectionItem.id)

    # Pagination
    offset = (page - 1) * page_size
    query = query.offset(offset).limit(page_size)

    result = await db.execute(query)
    items = list(result.scalars().all())

    total_result = await db.execute(count_query)
    total = total_result.scalar()

    return items, total


async def get_item(
    db: AsyncSession, user_id: uuid.UUID, item_id: uuid.UUID
) -> CollectionItem | None:
    result = await db.execute(
        select(CollectionItem).where(
            CollectionItem.id == item_id, CollectionItem.user_id == user_id
        )
    )
    return result.scalar_one_or_none()


async def update_item(
    db: AsyncSession,
    user_id: uuid.UUID,
    item_id: uuid.UUID,
    data: CollectionItemUpdate,
) -> CollectionItem | None:
    item = await get_item(db, user_id, item_id)
    if not item:
        return None

    old_status = item.status
    update_data = data.model_dump(exclude_unset=True)
    for key, value in update_data.items():
        attr = "metadata_" if key == "metadata" else key
        setattr(item, attr, value)
    if update_data.get("seen_in_theaters") and "status" not in update_data:
        mark_watched(item)
    apply_finish_transition(
        item, old_status, explicit="finished_at" in update_data, now=datetime.now(UTC)
    )
    apply_shelved_transition(item, old_status)

    await db.commit()
    await db.refresh(item)
    return item


async def delete_item(
    db: AsyncSession, user_id: uuid.UUID, item_id: uuid.UUID
) -> bool:
    item = await get_item(db, user_id, item_id)
    if not item:
        return False

    await db.delete(item)
    await db.commit()
    return True


async def get_stats(
    db: AsyncSession, user_id: uuid.UUID
) -> dict:
    # Counts are of what's owned: want-list items are left out, as on the
    # collection pages the dashboard plaques link to
    # Total count
    total_result = await db.execute(
        select(func.count(CollectionItem.id)).where(
            CollectionItem.user_id == user_id, owned_clause()
        )
    )
    total = total_result.scalar()

    # Count by type
    type_counts = await db.execute(
        select(CollectionItem.media_type, func.count(CollectionItem.id))
        .where(CollectionItem.user_id == user_id, owned_clause())
        .group_by(CollectionItem.media_type)
    )
    counts = {row[0]: row[1] for row in type_counts.all()}

    return {
        "total": total,
        "vinyl": counts.get("vinyl", 0),
        "book": counts.get("book", 0),
        "movie": counts.get("movie", 0),
        "show": counts.get("show", 0),
        "documentary": counts.get("documentary", 0),
        "audiobook": counts.get("audiobook", 0),
        "game": counts.get("game", 0),
    }
