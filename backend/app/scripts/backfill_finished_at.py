"""One-off: fill finished_at for finished/dropped items from a DB backup taken before the
2026-12-11 genre backfill reset updated_at. Dry run unless --apply.

    docker compose exec api python -m app.scripts.backfill_finished_at --backup /tmp/items.tsv [--apply]

The TSV is the `COPY public.collection_items ... FROM stdin;` block of a pg_dump (header line optional).
"""

import argparse
import asyncio
from collections import Counter
from datetime import UTC, datetime

from sqlalchemy import select, update

from app.config import settings
from app.database import async_session
from app.models.collection_item import CollectionItem
from app.services.year import IMPORT_DAY, TERMINAL, _local

# 1-based columns in the COPY block (id, user_id, media_type, external_id, title, image_url,
# metadata, rating, status, notes, tags, is_favorite, added_at, updated_at)
COL_ID, COL_STATUS, COL_UPDATED = 1, 9, 14


def _ts(value: str) -> datetime:
    dt = datetime.fromisoformat(value)
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def read_backup(path: str) -> dict[str, tuple[str | None, datetime]]:
    rows = {}
    with open(path, encoding="utf-8") as f:
        for line in f:
            if line.startswith("COPY ") or line.startswith("\\."):
                continue
            cols = line.rstrip("\n").split("\t")
            status = cols[COL_STATUS - 1]
            rows[cols[COL_ID - 1]] = (None if status == "\\N" else status, _ts(cols[COL_UPDATED - 1]))
    return rows


def plan_backfill(
    backup: dict[str, tuple[str | None, datetime]],
    live: list[tuple[str, str, str | None, datetime, datetime | None]],
    tz: str,
) -> list[tuple[str, datetime]]:
    plan = []
    for item_id, media_type, status, updated_at, finished_at in live:
        if media_type == "vinyl" or finished_at is not None or status not in TERMINAL:
            continue
        old = backup.get(item_id)
        # Already finished in the backup: its date predates the genre backfill's reset
        when = old[1] if old and old[0] in TERMINAL else updated_at
        if _local(when, tz).date() == IMPORT_DAY:
            continue
        plan.append((item_id, when))
    return plan


async def main(backup_path: str, apply: bool) -> None:
    backup = read_backup(backup_path)
    tz = settings.YEAR_TZ
    async with async_session() as db:
        rows = (
            await db.execute(
                select(
                    CollectionItem.id, CollectionItem.media_type, CollectionItem.status,
                    CollectionItem.updated_at, CollectionItem.finished_at,
                )
            )
        ).all()
        live = [(str(r[0]), r[1], r[2], _local(r[3], "UTC"), r[4]) for r in rows]
        plan = plan_backfill(backup, live, tz)
        types = {str(r[0]): r[1] for r in rows}
        counts = Counter((types[i], _local(w, tz).strftime("%Y-%m")) for i, w in plan)
        for (t, month), n in sorted(counts.items()):
            print(f"{t:12} {month}  {n}")
        print(f"{len(plan)} items to date")
        if not apply:
            print("dry run: nothing written (use --apply)")
            return
        for item_id, when in plan:
            # Keep updated_at as is (the ORM's onupdate would reset it)
            await db.execute(
                update(CollectionItem)
                .where(CollectionItem.id == item_id)
                .values(finished_at=when, updated_at=CollectionItem.updated_at)
            )
        await db.commit()
        print(f"wrote {len(plan)}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--backup", required=True)
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args()
    asyncio.run(main(a.backup, a.apply))
