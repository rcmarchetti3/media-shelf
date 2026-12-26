"""Download progress from the Sonarr/Radarr queues (which relay SABnzbd's numbers).

Queue records carry the series/movie TMDB ID, so they map straight onto MediaShelf
items. A season pack is one download job listed once per episode, so jobs are
counted once by `downloadId`.
"""

import json
from dataclasses import dataclass
from typing import Literal

import httpx

from app.config import settings

STUCK_STATES = {"importBlocked", "importFailed", "failedPending", "failed"}


class ArrError(Exception):
    """Sonarr/Radarr could not be reached or refused the request."""


@dataclass(frozen=True)
class Progress:
    percent: int
    stuck: bool
    timeleft: str | None


@dataclass(frozen=True)
class LibraryEntry:
    """A series or movie Sonarr/Radarr already manages."""

    path: str
    has_files: bool


def _seconds(timeleft: str | None) -> float:
    """'1.02:03:04' (days.hh:mm:ss) or '02:03:04' → seconds; unknown sorts first."""
    if not timeleft:
        return -1
    days = 0
    if "." in timeleft.split(":")[0]:
        day_part, timeleft = timeleft.split(".", 1)
        days = int(day_part) if day_part.isdigit() else 0
    try:
        h, m, s = (float(x) for x in timeleft.split(":"))
    except ValueError:
        return -1
    return days * 86400 + h * 3600 + m * 60 + s


def _is_stuck(record: dict) -> bool:
    if record.get("trackedDownloadState") in STUCK_STATES:
        return True
    if record.get("trackedDownloadStatus") == "error":
        return True
    # Finished downloading but Sonarr/Radarr won't import it ("No files found are eligible…")
    finished = record.get("status") == "completed" or record.get("sizeleft") == 0
    return finished and record.get("trackedDownloadStatus") == "warning"


def summarize_queue(records: list[dict], tmdb_key: str) -> dict[str, Progress]:
    jobs: dict[str, dict[str, dict]] = {}
    for record in records:
        tmdb_id = (record.get(tmdb_key) or {}).get("tmdbId")
        if not tmdb_id:
            continue
        job_id = record.get("downloadId") or str(record.get("id"))
        jobs.setdefault(str(tmdb_id), {})[job_id] = record

    result = {}
    for tmdb_id, by_job in jobs.items():
        size = sum(r.get("size") or 0 for r in by_job.values())
        left = sum(r.get("sizeleft") or 0 for r in by_job.values())
        percent = int(round(100 * (1 - left / size))) if size else 0
        stuck = any(_is_stuck(r) for r in by_job.values())
        timeleft = max((r.get("timeleft") for r in by_job.values()), key=_seconds, default=None)
        result[tmdb_id] = Progress(percent=percent, stuck=stuck, timeleft=timeleft)
    return result


class ArrClient:
    def __init__(
        self,
        url: str | None = None,
        api_key: str | None = None,
        kind: Literal["sonarr", "radarr"] = "sonarr",
        transport: httpx.AsyncBaseTransport | None = None,
        timeout: float = 10.0,
    ):
        default_url = settings.SONARR_URL if kind == "sonarr" else settings.RADARR_URL
        default_key = settings.SONARR_API_KEY if kind == "sonarr" else settings.RADARR_API_KEY
        self.url = (default_url if url is None else url).rstrip("/")
        self.api_key = default_key if api_key is None else api_key
        self.kind = kind
        self.transport = transport
        self.timeout = timeout

    @property
    def is_configured(self) -> bool:
        return bool(self.url and self.api_key)

    async def queue_progress(self) -> dict[str, Progress]:
        include = "includeSeries" if self.kind == "sonarr" else "includeMovie"
        params = {"pageSize": "1000", include: "true"}
        try:
            async with httpx.AsyncClient(timeout=self.timeout, transport=self.transport) as client:
                response = await client.get(
                    f"{self.url}/api/v3/queue", params=params, headers={"X-Api-Key": self.api_key}
                )
        except httpx.HTTPError as exc:
            raise ArrError(str(exc)) from exc
        if response.status_code != 200:
            raise ArrError(f"{self.kind} queue failed ({response.status_code})")
        key = "series" if self.kind == "sonarr" else "movie"
        try:
            return summarize_queue(response.json().get("records", []), key)
        except (ValueError, TypeError, AttributeError) as exc:
            # e.g. a login page or SPA fallback returned instead of the API
            raise ArrError(f"{self.kind} queue was not understood: {exc}") from exc

    async def library(self) -> dict[str, LibraryEntry]:
        """Everything in Sonarr/Radarr by TMDB ID, with the folder each title lives in."""
        records = await self.get_json("/api/v3/series" if self.kind == "sonarr" else "/api/v3/movie")
        if not isinstance(records, list):
            raise ArrError(f"{self.kind} library was not understood")
        result = {}
        for record in records:
            if not record.get("tmdbId"):
                continue
            files = (record.get("statistics") or {}).get("episodeFileCount") or 0
            has_files = files > 0 if self.kind == "sonarr" else bool(record.get("hasFile"))
            result[str(record["tmdbId"])] = LibraryEntry(record.get("path") or "", has_files)
        return result

    # --- Generic access for the stuck-download fixer (paths are vetted by stuck_fix.policy) ---

    async def _request(self, method: str, path: str, query: dict | None, body) -> httpx.Response:
        headers = {"X-Api-Key": self.api_key}
        content = None
        if body is not None:
            headers["Content-Type"] = "application/json"
            content = json.dumps(body)
        try:
            async with httpx.AsyncClient(timeout=self.timeout, transport=self.transport) as client:
                return await client.request(
                    method, f"{self.url}{path}", params=query or None, headers=headers, content=content
                )
        except httpx.HTTPError as exc:
            raise ArrError(str(exc)) from exc

    async def get_json(self, path: str, query: dict | None = None):
        response = await self._request("GET", path, query, None)
        if response.status_code != 200:
            raise ArrError(f"{self.kind} returned {response.status_code}: {response.text[:300]}")
        try:
            return response.json()
        except ValueError as exc:
            raise ArrError(f"{self.kind} reply was not JSON") from exc

    async def send(self, method: str, path: str, query: dict | None, body) -> tuple[int, object]:
        response = await self._request(method, path, query, body)
        if response.status_code >= 400:
            raise ArrError(f"{self.kind} refused ({response.status_code}): {response.text[:300]}")
        try:
            payload = response.json() if response.content else None
        except ValueError:
            payload = None
        return response.status_code, payload
