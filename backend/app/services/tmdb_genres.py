"""Genre names from TMDB for movies, shows and documentaries.

Search results only carry numeric genre ids, so genre names are fetched from
the details endpoint: when an item is added, and once for older items by
app.scripts.backfill_tmdb_genres. A failed lookup never blocks anything.
"""

import asyncio
import logging

from app.services.external.tmdb import tmdb_client

log = logging.getLogger(__name__)

# Adding an item waits on this, so don't let a slow TMDB hold it up
LOOKUP_TIMEOUT_SECONDS = 3.0

# Documentaries are searched and saved as TMDB movies
TMDB_TYPES = {"movie": "movie", "documentary": "movie", "show": "show"}


def catalog_type(media_type: str) -> str:
    """TMDB has movies and tv; documentaries are movies there."""
    return "show" if media_type == "show" else "movie"


def needs_genres(media_type: str, metadata: dict) -> bool:
    return media_type in TMDB_TYPES and bool(metadata.get("tmdb_id")) and not metadata.get("genres")


async def fetch_genres(
    media_type: str, tmdb_id, client=tmdb_client, timeout: float = LOOKUP_TIMEOUT_SECONDS
) -> list[str] | None:
    if not client.is_configured:
        return None
    lookup = client.get_movie if TMDB_TYPES[media_type] == "movie" else client.get_show
    try:
        details = await asyncio.wait_for(lookup(str(tmdb_id)), timeout)
        return [g for g in details["metadata"]["genres"] if g]
    except Exception as e:  # best effort: never let this block an add

        log.warning("TMDB genre lookup failed for %s %s: %s", media_type, tmdb_id, e)
        return None
