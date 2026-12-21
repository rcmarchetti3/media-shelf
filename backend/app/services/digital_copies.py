"""Send every record on the shelf to Lidarr in the background, a few at a time.

The "Get digital copy" button does one record; this does the whole shelf, and
picks up records added later. Each record is handled once: the outcome is noted on
it (requested, or skipped with a reason and a retry date), so restarts don't
repeat work. MusicBrainz allows about one request a second, so batches stay small.
"""

import asyncio
import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.database import async_session
from app.models.collection_item import CollectionItem
from app.models.user import User
from app.services.external.lidarr import AlbumNotFound, LidarrClient, LidarrError
from app.services.musicbrainz_album import MusicBrainz, MusicBrainzUnavailable, cached_album_id

log = logging.getLogger(__name__)

REQUESTED_KEY = "digital_copy_requested_at"
SKIPPED_KEY = "digital_copy_skipped_at"
SKIP_REASON_KEY = "digital_copy_skip_reason"
# How long to wait before trying a skipped record again
RETRY_AFTER = {
    "no_match": timedelta(days=7),  # MusicBrainz grows; or you add the ID under Edit
    "lidarr_lookup": timedelta(days=1),  # Lidarr's metadata service was down
}
BATCH_SIZE = 10
STARTUP_DELAY_SECONDS = 120
CHECK_INTERVAL_SECONDS = 15 * 60
# Want-list records aren't owned yet
NOT_OWNED = {"wishlist", "want_to_watch", "want_to_play"}


def _parse(value) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def is_due(item: CollectionItem, now: datetime) -> bool:
    """Owned vinyl that hasn't been sent to Lidarr, and isn't waiting out a skip."""
    if item.media_type != "vinyl" or item.status in NOT_OWNED:
        return False
    meta = item.metadata_ or {}
    if meta.get(REQUESTED_KEY):
        return False
    skipped = _parse(meta.get(SKIPPED_KEY))
    if skipped is None:
        return True
    reason = meta.get(SKIP_REASON_KEY)
    # A match typed in under Edit since the skip: try now
    if reason == "no_match" and cached_album_id(item):
        return True
    return now - skipped >= RETRY_AFTER.get(reason, timedelta(days=1))


def _note(item: CollectionItem, **values) -> None:
    meta = {k: v for k, v in (item.metadata_ or {}).items() if k not in (SKIPPED_KEY, SKIP_REASON_KEY)}
    item.metadata_ = {**meta, **values}


async def due_items(db: AsyncSession, now: datetime, limit: int) -> list[CollectionItem]:
    """Admins' records (only admins can request downloads), oldest first."""
    result = await db.execute(
        select(CollectionItem)
        .join(User, User.id == CollectionItem.user_id)
        .where(CollectionItem.media_type == "vinyl", User.role == "admin")
        .order_by(CollectionItem.added_at)
    )
    return [i for i in result.scalars().all() if is_due(i, now)][:limit]


async def run_batch(db: AsyncSession, lidarr, musicbrainz, now: datetime | None = None,
                    limit: int = BATCH_SIZE) -> dict[str, int]:
    """Send up to `limit` due records to Lidarr. Stops early if Lidarr is unreachable."""
    now = now or datetime.now(timezone.utc)
    counts = {"requested": 0, "no_match": 0, "lidarr_lookup": 0}
    for item in await due_items(db, now, limit):
        try:
            mbid = await musicbrainz.album_id(item)
        except MusicBrainzUnavailable:
            log.info("MusicBrainz busy or unreachable; digital copies paused until the next run")
            break  # nothing noted: the record is tried again next run
        if mbid is None:
            _note(item, **{SKIPPED_KEY: now.isoformat(), SKIP_REASON_KEY: "no_match"})
            counts["no_match"] += 1
        else:
            try:
                await lidarr.request(mbid)
            except AlbumNotFound:
                _note(item, **{SKIPPED_KEY: now.isoformat(), SKIP_REASON_KEY: "lidarr_lookup"})
                counts["lidarr_lookup"] += 1
            except LidarrError:
                await db.commit()  # keep matches made so far
                log.warning("Lidarr unreachable; digital copies paused until the next run", exc_info=True)
                break
            else:
                _note(item, **{REQUESTED_KEY: now.isoformat()})
                counts["requested"] += 1
        await db.commit()
    return counts


async def auto_request_loop() -> None:
    """Started at app startup; runs for the life of the process."""
    await asyncio.sleep(STARTUP_DELAY_SECONDS)
    while True:
        lidarr = LidarrClient()
        if settings.LIDARR_AUTO_REQUEST and lidarr.is_configured:
            try:
                async with async_session() as db:
                    counts = await run_batch(db, lidarr, MusicBrainz())
                if any(counts.values()):
                    log.info("Digital copies: %s", counts)
            except Exception:
                log.exception("Digital copy loop error")
        await asyncio.sleep(CHECK_INTERVAL_SECONDS)
