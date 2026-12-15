"""What MediaShelf is showing on the Tuneshine, and taking it off on time.

One row per user. Row I/O goes through a small store so the logic is
testable without a database: DbStore in the app, MemoryStore in tests.
"""

import asyncio
import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import async_session
from app.models.collection_item import CollectionItem
from app.models.tuneshine_display import TuneshineDisplay
from app.services.album_length import album_seconds, artist_and_album
from app.services.external.discogs import DiscogsClient
from app.services.external.tuneshine import TuneshineClient, TuneshineError, cover_webp, fetch_cover

log = logging.getLogger(__name__)

CLEAR_INTERVAL_SECONDS = 30


@dataclass
class Showing:
    item_id: uuid.UUID
    title: str
    artist: str
    clears_at: datetime


class DbStore:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def get(self, user_id: uuid.UUID) -> TuneshineDisplay | None:
        result = await self.db.execute(select(TuneshineDisplay).where(TuneshineDisplay.user_id == user_id))
        return result.scalar_one_or_none()

    async def due(self, now: datetime) -> list[TuneshineDisplay]:
        result = await self.db.execute(select(TuneshineDisplay).where(TuneshineDisplay.clears_at <= now))
        return list(result.scalars().all())

    async def item(self, item_id: uuid.UUID) -> CollectionItem | None:
        return await self.db.get(CollectionItem, item_id)

    async def replace(self, row: TuneshineDisplay) -> None:
        """Swap in the user's new row and commit (also saves any cached album length)."""
        await self.db.execute(delete(TuneshineDisplay).where(TuneshineDisplay.user_id == row.user_id))
        self.db.add(row)
        await self.db.commit()

    async def remove(self, row: TuneshineDisplay) -> None:
        await self.db.execute(delete(TuneshineDisplay).where(TuneshineDisplay.id == row.id))
        await self.db.commit()


class MemoryStore:
    def __init__(self):
        self.rows: dict[uuid.UUID, TuneshineDisplay] = {}
        self.items: dict[uuid.UUID, CollectionItem] = {}
        self.commits = 0

    async def get(self, user_id):
        return self.rows.get(user_id)

    async def due(self, now):
        return [r for r in self.rows.values() if r.clears_at <= now]

    async def item(self, item_id):
        return self.items.get(item_id)

    async def replace(self, row):
        self.rows[row.user_id] = row
        self.commits += 1

    async def remove(self, row):
        if self.rows.get(row.user_id) is row:
            del self.rows[row.user_id]
        self.commits += 1


async def _default_lengths(item: CollectionItem) -> tuple[int, str]:
    return await album_seconds(item, discogs=DiscogsClient())


async def show_item(
    store,
    user_id: uuid.UUID,
    item: CollectionItem,
    client: TuneshineClient,
    now: datetime | None = None,
    lengths=_default_lengths,
    fetch=fetch_cover,
    convert=cover_webp,
) -> Showing:
    """Put the record on the Tuneshine and start its timer. Nothing is saved on failure."""
    if not item.image_url:
        raise TuneshineError("This record has no cover")
    webp = convert(await fetch(item.image_url))
    seconds, _source = await lengths(item)
    artist, album = artist_and_album(item)
    token = f"mediashelf-{uuid.uuid4().hex}"
    await client.show(
        webp,
        {"albumName": album, "artistName": artist, "serviceName": "MediaShelf", "itemId": token},
    )
    clears_at = (now or datetime.now(UTC)) + timedelta(seconds=seconds)
    await store.replace(
        TuneshineDisplay(id=uuid.uuid4(), user_id=user_id, item_id=item.id, token=token, clears_at=clears_at)
    )
    return Showing(item_id=item.id, title=item.title, artist=artist, clears_at=clears_at)


async def current(store, user_id: uuid.UUID) -> Showing | None:
    row = await store.get(user_id)
    if row is None:
        return None
    item = await store.item(row.item_id)
    if item is None:
        return None
    artist, _album = artist_and_album(item)
    return Showing(item_id=item.id, title=item.title, artist=artist, clears_at=row.clears_at)


async def _take_down(store, client, row: TuneshineDisplay) -> None:
    try:
        await client.clear_if_ours(row.token)
    except TuneshineError:
        log.info("Tuneshine unreachable while clearing %s; dropping the timer anyway", row.token)
    await store.remove(row)


async def stop(store, user_id: uuid.UUID, client, item_id: uuid.UUID | None = None) -> None:
    row = await store.get(user_id)
    if row is None or (item_id is not None and row.item_id != item_id):
        return
    await _take_down(store, client, row)


async def clear_due(store, client, now: datetime) -> int:
    rows = await store.due(now)
    for row in rows:
        await _take_down(store, client, row)
    return len(rows)


async def clear_loop(interval: float = CLEAR_INTERVAL_SECONDS) -> None:
    client = TuneshineClient()
    if not client.is_configured:
        return
    while True:
        try:
            async with async_session() as db:
                await clear_due(DbStore(db), client, datetime.now(UTC))
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - keep the timer alive
            log.exception("Tuneshine clear loop failed; trying again shortly")
        await asyncio.sleep(interval)
