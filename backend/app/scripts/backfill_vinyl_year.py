"""One-off: give every vinyl record the album's original release year (Discogs master),
keeping the pressing's year as pressed_year. Records added from search had no year at
all; imported ones had the pressing's year. Dry run unless --apply.

    docker compose exec api python -m app.scripts.backfill_vinyl_year [--apply]

Discogs allows about one request a second, so this takes a few minutes.
"""

import argparse
import asyncio
from collections import Counter

from sqlalchemy import select, update

from app.database import async_session
from app.models.collection_item import CollectionItem
from app.services.external.discogs import DiscogsClient
from app.services.vinyl_year import apply_original_year


def discogs_id(external_id: str | None, meta: dict) -> str | None:
    """Records from the March import keep their Discogs release id in metadata."""
    return external_id or (str(meta["external_id"]) if meta.get("external_id") else None)


def plan_item(meta: dict, release_meta: dict | None, master_year: int | None) -> tuple[str, dict | None]:
    """What to write for one record: (outcome, new metadata or None)."""
    meta = dict(meta)
    if release_meta and release_meta.get("master_id"):
        meta.setdefault("master_id", release_meta["master_id"])
    pressed = (release_meta or {}).get("year")
    filled = not meta.get("year") and pressed and int(pressed) > 0
    if filled:
        meta["year"] = int(pressed)
    if master_year:
        new = apply_original_year(meta, master_year)
        if new is not None:
            return "original", new
        return ("pressing", meta) if filled else ("skipped", None)
    # No master on Discogs: the pressing's year is the best there is
    return ("pressing", meta) if filled else ("unchanged", None)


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
        todo = [r for r in rows if (r[3] or {}).get("year_source") != "master"]
        updates, outcomes, problems = [], Counter(), []
        for item_id, title, ext_id, meta in todo:
            meta = meta or {}
            release_meta, master_year = None, None
            try:
                master_id = meta.get("master_id")
                if not master_id or not meta.get("year"):
                    release_id = discogs_id(ext_id, meta)
                    if not release_id:
                        raise ValueError("no Discogs id")
                    release_meta = (await client.get_release(release_id))["metadata"]
                    master_id = master_id or release_meta.get("master_id")
                if master_id:
                    master_year = await client.get_master_year(master_id)
            except Exception as e:  # noqa: BLE001 - report and carry on
                problems.append(f"{title}: {e}".splitlines()[0])
            outcome, new = plan_item(meta, release_meta, master_year)
            outcomes[outcome] += 1
            if new is not None and new != meta:
                updates.append((item_id, new))
                old = meta.get("year") or "-"
                print(f"{str(old):>5} -> {new['year']}  {title}")
        print(f"{len(updates)} of {len(todo)} records change "
              f"(original year {outcomes['original']}, pressing year only {outcomes['pressing']}, "
              f"unchanged {outcomes['unchanged']}, skipped as later than the pressing {outcomes['skipped']})")
        for p in problems:
            print(f"  lookup failed: {p}")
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
