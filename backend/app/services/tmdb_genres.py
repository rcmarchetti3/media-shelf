"""Genre names from TMDB for movies, shows and documentaries.

Search results only carry numeric genre ids, so genre names are fetched from
the details endpoint: when an item is added, and once for older items by
app.scripts.backfill_tmdb_genres. A failed lookup never blocks anything.
"""

import logging

import httpx

from app.services.external.tmdb import tmdb_client

log = logging.getLogger(__name__)

# Documentaries are searched and saved as TMDB movies
TMDB_TYPES = {"movie": "movie", "documentary": "movie", "show": "show"}


def needs_genres(media_type: str, metadata: dict) -> bool:
    return media_type in TMDB_TYPES and bool(metadata.get("tmdb_id")) and not metadata.get("genres")


async def fetch_genres(media_type: str, tmdb_id, client=tmdb_client) -> list[str] | None:
    if not client.is_configured:
        return None
    try:
        if TMDB_TYPES[media_type] == "movie":
            details = await client.get_movie(str(tmdb_id))
        else:
            details = await client.get_show(str(tmdb_id))
        return [g for g in details["metadata"]["genres"] if g]
    except (httpx.HTTPError, KeyError, TypeError, ValueError) as e:
        log.warning("TMDB genre lookup failed for %s %s: %s", media_type, tmdb_id, e)
        return None
