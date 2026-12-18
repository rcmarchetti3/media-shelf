"""Lidarr: add a record's album to the music library and report where it stands.

Albums are keyed by MusicBrainz release-group ID (Lidarr's `foreignAlbumId`).
Adding one album never monitors the rest of the artist's catalogue: the artist is
added with monitor "none", and an explicit AlbumSearch grabs just this album.

That search ignores monitoring, but Lidarr only keeps looking later (RSS, missing
searches) for an album that is monitored AND whose artist is monitored. Lidarr's
monitor "none" add option unmonitors every album of a new artist, the requested one
included, and leaves the artist unmonitored, so after adding we monitor both again.

The search itself waits (in the background) until Lidarr has loaded the album's
tracks: searched too early, every release is rejected for a zero album duration.
"""

import asyncio
import json
import logging
from dataclasses import dataclass
from typing import Literal

import httpx

from app.config import settings
from app.services.external.arr import ArrError, _is_stuck, _seconds

log = logging.getLogger(__name__)

# A new album has no tracks (duration 0) until Lidarr's own refresh fills them in,
# a few seconds after the add. Searching before that rejects every release
# ("Album duration is 0, unable to validate size"), so wait for it first.
READY_ATTEMPTS = 30
READY_INTERVAL_SECONDS = 2.0
# Background searches, kept referenced so they aren't garbage-collected mid-wait
_searches: set[asyncio.Task] = set()


async def drain_searches() -> None:
    """Wait for background searches to finish (tests, shutdown)."""
    while _searches:
        await asyncio.gather(*list(_searches), return_exceptions=True)


AlbumState = Literal["none", "requested", "downloading", "stuck", "available"]


class LidarrError(ArrError):
    """Lidarr could not be reached or refused the request."""


class AlbumNotFound(LidarrError):
    """Lidarr's metadata service has no album for that MusicBrainz ID (or is down)."""


@dataclass(frozen=True)
class AlbumStatus:
    state: AlbumState
    percent: int | None = None
    timeleft: str | None = None


def summarize_queue(records: list[dict]) -> dict[str, AlbumStatus]:
    """Queue records → status by release-group ID; one album can span several records."""
    by_album: dict[str, list[dict]] = {}
    for record in records:
        mbid = (record.get("album") or {}).get("foreignAlbumId")
        if mbid:
            by_album.setdefault(mbid, []).append(record)
    result = {}
    for mbid, recs in by_album.items():
        size = sum(r.get("size") or 0 for r in recs)
        left = sum(r.get("sizeleft") or 0 for r in recs)
        percent = int(round(100 * (1 - left / size))) if size else 0
        stuck = any(_is_stuck(r) for r in recs)
        timeleft = max((r.get("timeleft") for r in recs), key=_seconds, default=None)
        result[mbid] = AlbumStatus("stuck" if stuck else "downloading", percent, timeleft)
    return result


def library_state(album: dict) -> AlbumState:
    stats = album.get("statistics") or {}
    if (stats.get("trackFileCount") or 0) > 0 and (stats.get("percentOfTracks") or 0) >= 100:
        return "available"
    return "requested" if album.get("monitored") else "none"


def _pick(entries: list, wanted: str, label: str, name_key: str = "name") -> dict:
    """The entry named `wanted`, or the first one when nothing is configured."""
    if not entries:
        raise LidarrError(f"Lidarr has no {label} set up yet.")
    if not wanted:
        return entries[0]
    for entry in entries:
        if str(entry.get(name_key, "")).rstrip("/") == wanted.rstrip("/"):
            return entry
    raise LidarrError(f'Lidarr has no {label} called "{wanted}".')


class LidarrClient:
    def __init__(
        self,
        url: str | None = None,
        api_key: str | None = None,
        root_folder: str | None = None,
        quality_profile: str | None = None,
        metadata_profile: str | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        timeout: float = 20.0,
    ):
        self.url = (settings.LIDARR_URL if url is None else url).rstrip("/")
        self.api_key = settings.LIDARR_API_KEY if api_key is None else api_key
        self.root_folder = settings.LIDARR_ROOT_FOLDER if root_folder is None else root_folder
        self.quality_profile = settings.LIDARR_QUALITY_PROFILE if quality_profile is None else quality_profile
        self.metadata_profile = settings.LIDARR_METADATA_PROFILE if metadata_profile is None else metadata_profile
        self.transport = transport
        self.timeout = timeout
        self.ready_attempts = READY_ATTEMPTS
        self.ready_interval = READY_INTERVAL_SECONDS

    @property
    def is_configured(self) -> bool:
        return bool(self.url and self.api_key)

    async def _call(self, method: str, path: str, params: dict | None = None, body=None):
        headers = {"X-Api-Key": self.api_key}
        content = None
        if body is not None:
            headers["Content-Type"] = "application/json"
            content = json.dumps(body)
        try:
            async with httpx.AsyncClient(timeout=self.timeout, transport=self.transport) as client:
                response = await client.request(
                    method, f"{self.url}/api/v1{path}", params=params, headers=headers, content=content
                )
        except httpx.HTTPError as exc:
            raise LidarrError(f"Couldn't reach Lidarr: {exc}") from exc
        if response.status_code >= 400:
            raise LidarrError(f"Lidarr refused ({response.status_code}): {response.text[:300]}")
        try:
            return response.json() if response.content else None
        except ValueError as exc:
            # e.g. a login page returned instead of the API
            raise LidarrError("Lidarr's reply was not understood") from exc

    async def library_album(self, mbid: str) -> dict | None:
        found = await self._call("GET", "/album", {"foreignAlbumId": mbid})
        return found[0] if isinstance(found, list) and found else None

    async def queue(self) -> dict[str, AlbumStatus]:
        data = await self._call("GET", "/queue", {"pageSize": "1000", "includeAlbum": "true"})
        records = data.get("records", []) if isinstance(data, dict) else []
        return summarize_queue(records)

    async def status(self, mbids: list[str]) -> dict[str, AlbumStatus]:
        """Where each album stands: in the queue, in the library, or not there."""
        if not mbids:
            return {}
        queued = await self.queue()
        result = {}
        for mbid in mbids:
            if mbid in queued:
                result[mbid] = queued[mbid]
                continue
            album = await self.library_album(mbid)
            result[mbid] = AlbumStatus(library_state(album) if album else "none")
        return result

    async def _search(self, album_id: int) -> None:
        await self._call("POST", "/command", body={"name": "AlbumSearch", "albumIds": [album_id]})

    @staticmethod
    def _ready(album) -> bool:
        return isinstance(album, dict) and (album.get("duration") or 0) > 0

    async def _search_when_ready(self, album_id: int) -> None:
        """Search once Lidarr knows the album's tracks; search anyway if that never happens."""
        try:
            for attempt in range(self.ready_attempts):
                if self._ready(await self._call("GET", f"/album/{album_id}")):
                    break
                if attempt < self.ready_attempts - 1:
                    await asyncio.sleep(self.ready_interval)
            else:
                log.warning("Lidarr album %s still has no tracks; searching anyway", album_id)
            await self._search(album_id)
        except LidarrError:
            log.warning("Lidarr search for album %s failed", album_id, exc_info=True)

    def _search_soon(self, album: dict) -> None:
        """Search now if the album is ready, else in the background once it is."""
        task = asyncio.get_running_loop().create_task(self._search_when_ready(album["id"]))
        _searches.add(task)
        task.add_done_callback(_searches.discard)

    async def _artist_settings(self) -> dict:
        roots = await self._call("GET", "/rootfolder") or []
        root = _pick(roots, self.root_folder, "root folder", name_key="path")
        quality_id = root.get("defaultQualityProfileId")
        metadata_id = root.get("defaultMetadataProfileId")
        if self.quality_profile or not quality_id:
            quality_id = _pick(await self._call("GET", "/qualityprofile") or [], self.quality_profile, "quality profile")["id"]
        if self.metadata_profile or not metadata_id:
            metadata_id = _pick(await self._call("GET", "/metadataprofile") or [], self.metadata_profile, "metadata profile")["id"]
        return {"rootFolderPath": root["path"], "qualityProfileId": quality_id, "metadataProfileId": metadata_id}

    async def _monitor(self, album: dict) -> None:
        """Monitor this album and its artist; leave the artist's other albums alone."""
        if not album.get("monitored"):
            await self._call("PUT", "/album/monitor", body={"albumIds": [album["id"]], "monitored": True})
        artist_id = album.get("artistId") or (album.get("artist") or {}).get("id")
        if not artist_id:
            return
        artist = await self._call("GET", f"/artist/{artist_id}")
        if isinstance(artist, dict) and not artist.get("monitored"):
            # monitorNewItems stays as it is ("none" for artists added here)
            await self._call("PUT", f"/artist/{artist_id}", body={**artist, "monitored": True})

    async def request(self, mbid: str) -> AlbumState:
        """Make sure Lidarr has the album monitored and is searching for it."""
        existing = await self.library_album(mbid)
        if existing:
            state = library_state(existing)
            if state == "available":
                return state
            await self._monitor(existing)
            if self._ready(existing):
                await self._search(existing["id"])
            else:
                self._search_soon(existing)
            return "requested"

        found = await self._call("GET", "/album/lookup", {"term": f"lidarr:{mbid}"}) or []
        album = next((a for a in found if a.get("foreignAlbumId") == mbid), None)
        if album is None:
            raise AlbumNotFound("Lidarr couldn't look up this album. Its metadata service may be down.")
        artist = album.get("artist") or {}
        if not artist.get("id"):
            # New artist: add it alongside, monitoring nothing else of theirs
            artist = {
                **artist,
                **(await self._artist_settings()),
                "monitored": True,
                "monitorNewItems": "none",
                "addOptions": {"monitor": "none", "searchForMissingAlbums": False},
            }
        body = {**album, "artist": artist, "monitored": True, "addOptions": {"searchForNewAlbum": False}}
        added = await self._call("POST", "/album", body=body)
        if not isinstance(added, dict) or not added.get("id"):
            raise LidarrError("Lidarr didn't add the album")
        # Read it back: the add reply can still say monitored when the artist's
        # monitor "none" option has already unmonitored it
        stored = await self._call("GET", f"/album/{added['id']}")
        await self._monitor(stored if isinstance(stored, dict) and stored.get("id") else {**added, "monitored": False})
        self._search_soon(added)
        return "requested"
