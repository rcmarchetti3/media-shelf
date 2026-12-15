"""How long a record runs, for the Tuneshine timer.

Cached on the item -> Discogs tracklist (when linked and fully timed) ->
MusicBrainz by artist + title -> 45 minute default. Found lengths are cached.
"""

import asyncio
import logging

import httpx

from app.models.collection_item import CollectionItem
from app.services.taste import creator

log = logging.getLogger(__name__)

DEFAULT_SECONDS = 2700
MIN_SECONDS = 600
MAX_SECONDS = 9000
MB_URL = "https://musicbrainz.org/ws/2"
MB_USER_AGENT = "MediaShelf/1.0 (self-hosted)"
MB_BUDGET_SECONDS = 10
MB_MIN_SCORE = 90


def parse_duration(text: str | None) -> int | None:
    """'4:32' -> 272, '1:02:03' -> 3723; anything else -> None."""
    if not text or not isinstance(text, str):
        return None
    parts = text.strip().split(":")
    if not 2 <= len(parts) <= 3 or not all(p.isdigit() for p in parts):
        return None
    total = 0
    for part in parts:
        total = total * 60 + int(part)
    return total


def artist_and_album(item: CollectionItem) -> tuple[str, str]:
    artist = creator(item)
    title = item.title or ""
    if artist:
        return artist, title
    if " - " in title:
        left, right = title.split(" - ", 1)
        return left.strip(), right.strip()
    return "", title


def _in_bounds(seconds: int | None) -> bool:
    return seconds is not None and MIN_SECONDS <= seconds <= MAX_SECONDS


async def _discogs_seconds(item: CollectionItem, discogs) -> int | None:
    if discogs is None or not item.external_id or not getattr(discogs, "is_configured", False):
        return None
    try:
        release = await discogs.get_release(item.external_id)
    except Exception:  # noqa: BLE001 - an unknown length just falls through
        log.info("Discogs length lookup failed for %s", item.external_id, exc_info=True)
        return None
    tracks = (release.get("metadata") or {}).get("tracklist") or []
    durations = [parse_duration(t.get("duration")) for t in tracks]
    if not durations or any(d is None for d in durations):
        return None
    return sum(durations)


def _quote(value: str) -> str:
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _pick_release(releases: list) -> str | None:
    good = [r for r in releases if isinstance(r, dict) and (r.get("score") or 0) >= MB_MIN_SCORE and r.get("id")]
    for release in good:
        if any("Vinyl" in (m.get("format") or "") for m in release.get("media") or []):
            return release["id"]
    return good[0]["id"] if good else None


async def _musicbrainz(artist: str, album: str, transport) -> int | None:
    headers = {"User-Agent": MB_USER_AGENT, "Accept": "application/json"}
    async with httpx.AsyncClient(base_url=MB_URL, headers=headers, timeout=MB_BUDGET_SECONDS, transport=transport) as client:
        query = f"release:{_quote(album)} AND artist:{_quote(artist)}"
        search = await client.get("/release", params={"query": query, "fmt": "json", "limit": 10})
        search.raise_for_status()
        release_id = _pick_release(search.json().get("releases") or [])
        if release_id is None:
            return None
        await asyncio.sleep(0 if transport else 1)  # MusicBrainz asks for 1 request a second
        release = await client.get(f"/release/{release_id}", params={"inc": "recordings", "fmt": "json"})
        release.raise_for_status()
    lengths = [t.get("length") for m in release.json().get("media") or [] for t in m.get("tracks") or []]
    if not lengths or any(not isinstance(n, int) or n <= 0 for n in lengths):
        return None
    return round(sum(lengths) / 1000)


async def musicbrainz_seconds(artist: str, album: str, transport: httpx.AsyncBaseTransport | None = None) -> int | None:
    try:
        return await asyncio.wait_for(_musicbrainz(artist, album, transport), MB_BUDGET_SECONDS)
    except Exception:  # noqa: BLE001 - network, timeout or odd JSON: length unknown
        log.info("MusicBrainz length lookup failed for %s / %s", artist, album, exc_info=True)
        return None


async def album_seconds(item: CollectionItem, discogs=None, mb_lookup=musicbrainz_seconds) -> tuple[int, str]:
    """(seconds, source). Writes a found length onto item.metadata_; caller commits."""
    meta = dict(item.metadata_ or {})
    cached = meta.get("album_seconds")
    if isinstance(cached, int) and _in_bounds(cached):
        return cached, "cached"

    found, source = await _discogs_seconds(item, discogs), "discogs"
    if not _in_bounds(found):
        artist, album = artist_and_album(item)
        found, source = (await mb_lookup(artist, album) if artist and album else None), "musicbrainz"
    if not _in_bounds(found):
        return DEFAULT_SECONDS, "default"

    item.metadata_ = {**meta, "album_seconds": found, "album_seconds_source": source}
    return found, source
