"""One-off: add TMDB genre names to movies, shows and documentaries saved
before genres were fetched on add. Safe to re-run; skips items that have them.

    docker compose exec api python -m app.scripts.backfill_tmdb_genres
"""

import asyncio

from sqlalchemy import select

from app.database import async_session
from app.models.collection_item import CollectionItem
from app.services.tmdb_genres import TMDB_TYPES, fetch_genres, needs_genres


async def main() -> None:
    updated = skipped = failed = none_on_tmdb = 0
    async with async_session() as db:
        items = (
            await db.execute(select(CollectionItem).where(CollectionItem.media_type.in_(list(TMDB_TYPES))))
        ).scalars()
        for item in items:
            meta = item.metadata_ or {}
            if not needs_genres(item.media_type, meta):
                skipped += 1
                continue
            genres = await fetch_genres(item.media_type, meta["tmdb_id"])
            if genres is None:
                failed += 1
                continue
            if not genres:
                none_on_tmdb += 1
                continue
            # A new dict, so SQLAlchemy sees the JSONB change
            item.metadata_ = {**meta, "genres": genres}
            updated += 1
        await db.commit()
    print(f"updated {updated}, skipped {skipped}, no genres on TMDB {none_on_tmdb}, failed {failed}")


if __name__ == "__main__":
    asyncio.run(main())
