"""Original release year for vinyl.

Discogs gives the year of the specific pressing; the album's original year lives on
its master release. Looked up when a record is added, and once for older records by
app.scripts.backfill_vinyl_year. A failed lookup never blocks anything.
"""

import asyncio
import logging

from app.services.external.discogs import DiscogsClient

log = logging.getLogger(__name__)

# Adding a record waits on this, so don't let a slow Discogs hold it up
LOOKUP_TIMEOUT_SECONDS = 3.0


def needs_original_year(media_type: str, metadata: dict) -> bool:
    return media_type == "vinyl" and bool(metadata.get("master_id")) and metadata.get("year_source") != "master"


def apply_original_year(metadata: dict, year) -> dict | None:
    if not year or int(year) <= 0:
        return None
    year = int(year)
    out = dict(metadata)
    pressed = out.get("year")
    if pressed and str(pressed).isdigit() and int(pressed) < year:
        return None  # an album can't come out after a pressing of it: wrong Discogs entry
    if pressed and str(pressed).isdigit() and int(pressed) != year:
        out["pressed_year"] = int(pressed)
    out["year"] = year
    if "decade" in out:
        out["decade"] = f"{year // 10 * 10}s"
    out["year_source"] = "master"
    return out


async def fetch_original_year(master_id, client=None, timeout: float = LOOKUP_TIMEOUT_SECONDS) -> int | None:
    client = client or DiscogsClient()
    if not client.is_configured:
        return None
    try:
        return await asyncio.wait_for(client.get_master_year(master_id), timeout)
    except Exception as e:  # best effort: never let this block an add
        log.warning("Discogs master year lookup failed for %s: %s", master_id, e)
        return None
