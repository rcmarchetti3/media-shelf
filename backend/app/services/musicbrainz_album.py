"""Find the MusicBrainz album (release group) for a record on the shelf.

Lidarr adds albums by release-group ID, so this is the bridge from a Discogs-sourced
vinyl item to a digital download. Tried in order, best evidence first:

1. MusicBrainz's link to the Discogs master (exact, when the item has a master_id)
2. MusicBrainz's link to the Discogs release (exact, via its release group)
3. A search by artist + title, accepted only on a near-certain score

A found ID is cached on the item under ALBUM_KEY; caller commits.
"""

import asyncio
import logging
import re

import httpx

from app.models.collection_item import CollectionItem
from app.services.album_length import MB_URL, MB_USER_AGENT, artist_and_album

log = logging.getLogger(__name__)

ALBUM_KEY = "musicbrainz_album_id"
MIN_SCORE = 95
BUDGET_SECONDS = 45
# MusicBrainz answers 503 when it's busy; back off a little longer each time
RETRIES_WHEN_BUSY = 3
UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
# Discogs tells same-named artists apart as "Nirvana (2)"; MusicBrainz doesn't
DISCOGS_SUFFIX = re.compile(r"\s*\(\d+\)$")


class MusicBrainzUnavailable(Exception):
    """MusicBrainz couldn't answer (busy, timeout, network): try again later, not "no match"."""


def cached_album_id(item: CollectionItem) -> str | None:
    value = str((item.metadata_ or {}).get(ALBUM_KEY) or "").strip().lower()
    return value if UUID_RE.match(value) else None


def _quote(value: str) -> str:
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def pick_release_group(groups: list) -> str | None:
    """Highest-scoring near-certain match, albums ahead of singles/EPs on a tie."""
    good = [g for g in groups if isinstance(g, dict) and g.get("id") and (g.get("score") or 0) >= MIN_SCORE]
    if not good:
        return None
    best = max(good, key=lambda g: (g.get("score") or 0, g.get("primary-type") == "Album"))
    return best["id"]


class MusicBrainz:
    def __init__(self, transport: httpx.AsyncBaseTransport | None = None):
        self.transport = transport
        # MusicBrainz asks for at most one request a second
        self.pause = 0 if transport else 1

    async def _get(self, client: httpx.AsyncClient, path: str, params: dict) -> dict | None:
        """JSON, or None when MusicBrainz has nothing at that path (404)."""
        response = await client.get(path, params={**params, "fmt": "json"})
        for attempt in range(RETRIES_WHEN_BUSY):
            if response.status_code != 503:
                break
            await asyncio.sleep(self.pause * (attempt + 2))
            response = await client.get(path, params={**params, "fmt": "json"})
        await asyncio.sleep(self.pause)
        if response.status_code == 404:
            return None
        response.raise_for_status()
        return response.json()

    async def _via_master(self, client, master_id) -> str | None:
        url = f"https://www.discogs.com/master/{master_id}"
        data = await self._get(client, "/url", {"resource": url, "inc": "release-group-rels"})
        for rel in (data or {}).get("relations") or []:
            group = rel.get("release_group") or rel.get("release-group") or {}
            if group.get("id"):
                return group["id"]
        return None

    async def _via_release(self, client, release_id) -> str | None:
        url = f"https://www.discogs.com/release/{release_id}"
        data = await self._get(client, "/url", {"resource": url, "inc": "release-rels"})
        release = next((r.get("release") for r in (data or {}).get("relations") or [] if r.get("release")), None)
        if not release or not release.get("id"):
            return None
        detail = await self._get(client, f"/release/{release['id']}", {"inc": "release-groups"})
        return ((detail or {}).get("release-group") or {}).get("id")

    async def _via_search(self, client, artist: str, album: str) -> str | None:
        query = f"releasegroup:{_quote(album)} AND artist:{_quote(artist)}"
        data = await self._get(client, "/release-group", {"query": query, "limit": 10})
        return pick_release_group((data or {}).get("release-groups") or [])

    async def _find(self, item: CollectionItem) -> tuple[str | None, str | None]:
        meta = item.metadata_ or {}
        headers = {"User-Agent": MB_USER_AGENT, "Accept": "application/json"}
        async with httpx.AsyncClient(base_url=MB_URL, headers=headers, timeout=10, transport=self.transport) as client:
            if meta.get("master_id"):
                found = await self._via_master(client, meta["master_id"])
                if found:
                    return found, "discogs_master"
            if item.external_id and str(item.external_id).isdigit():
                found = await self._via_release(client, item.external_id)
                if found:
                    return found, "discogs_release"
            artist, album = artist_and_album(item)
            artist = DISCOGS_SUFFIX.sub("", artist).strip()
            if artist and album:
                found = await self._via_search(client, artist, album)
                if found:
                    return found, "search"
        return None, None

    async def album_id(self, item: CollectionItem) -> str | None:
        """Cached, else looked up and cached on item.metadata_. None when no match.

        Raises MusicBrainzUnavailable when MusicBrainz couldn't be asked, so a busy
        moment isn't mistaken for a record MusicBrainz doesn't know.
        """
        cached = cached_album_id(item)
        if cached:
            return cached
        try:
            found, source = await asyncio.wait_for(self._find(item), BUDGET_SECONDS)
        except Exception as exc:  # noqa: BLE001 - network, timeout, 5xx or odd JSON
            log.info("MusicBrainz album lookup failed for %s", item.id, exc_info=True)
            raise MusicBrainzUnavailable(str(exc) or type(exc).__name__) from exc
        if found:
            item.metadata_ = {**(item.metadata_ or {}), ALBUM_KEY: found, "musicbrainz_album_source": source}
        return found
