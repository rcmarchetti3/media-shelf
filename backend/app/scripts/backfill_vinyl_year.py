"""One-off: fill metadata.year for vinyl added from search, which dropped the Discogs year.
Looks each record up on Discogs by its release id. Dry run unless --apply.

    docker compose exec api python -m app.scripts.backfill_vinyl_year [--apply]
"""

import argparse
import asyncio

from sqlalchemy import select, update

from app.database import async_session
from app.models.collection_item import CollectionItem
from app.services.external.discogs import DiscogsClient


def needs_year(meta: dict) -> bool:
    return not meta.get("year")


def with_year(meta: dict, year) -> dict | None:
    if not year or int(year) <= 0:
        return None
    return {**meta, "year": int(year)}


async def main(apply: bool) -> None:
    client = DiscogsClient()
    if not client.is_configured:
        raise SystemExit("DISCOGS_TOKEN is not set")
    async with async_session() as db:
        rows = (
            await db.execute(
                select(CollectionItem.id, CollectionItem.title, CollectionItem.external_id,
                       CollectionItem.metadata_)
                .where(CollectionItem.media_type == "vinyl")
            )
        ).all()
        todo = [r for r in rows if needs_year(r[3] or {})]
        updates, missing = [], []
        for item_id, title, ext_id, meta in todo:
            try:
                release = await client.get_release(ext_id)
                new = with_year(meta or {}, release["metadata"].get("year"))
            except Exception as e:  # noqa: BLE001 - report and carry on
                print(f"  lookup failed: {title} ({ext_id}): {e}")
                new = None
            if new is None:
                missing.append(title)
            else:
                updates.append((item_id, new))
                print(f"{new['year']}  {title}")
        print(f"{len(updates)} of {len(todo)} records get a year")
        for t in missing:
            print(f"  no year on Discogs: {t}")
        if not apply:
            print("dry run: nothing written (use --apply)")
            return
        for item_id, new in updates:
            # Keep updated_at as is (the ORM's onupdate would reset it)
            await db.execute(
                update(CollectionItem)
                .where(CollectionItem.id == item_id)
                .values(metadata_=new, updated_at=CollectionItem.updated_at)
            )
        await db.commit()
        print(f"wrote {len(updates)}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    asyncio.run(main(ap.parse_args().apply))
