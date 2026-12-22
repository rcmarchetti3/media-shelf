"""Seerr (Overseerr's successor) client: look up and request movies/shows by TMDB ID.

Checked against Seerr 3.5.2 (seerr-api.yml and dist/constants/media.js):
- GET /api/v1/movie/{tmdbId}, GET /api/v1/tv/{tmdbId} → `mediaInfo.status` (absent if never seen)
  1 UNKNOWN, 2 PENDING, 3 PROCESSING, 4 PARTIALLY_AVAILABLE, 5 AVAILABLE, 6 BLOCKLISTED, 7 DELETED
- POST /api/v1/request {mediaType: movie|tv, mediaId, seasons: "all"} → 201;
  409 duplicate request; 202 no seasons left to request.
"""

import json
from typing import Literal

import httpx

from app.config import settings

DownloadState = Literal["none", "requested", "available"]

# Documentaries are searched and saved as TMDB movies
_SEERR_TYPES = {"movie": "movie", "documentary": "movie", "show": "tv"}


class SeerrError(Exception):
    """Seerr could not be reached or answered with an unexpected error."""


def state_from_media_info(media_info: dict | None) -> DownloadState:
    status = (media_info or {}).get("status")
    if status in (2, 3):
        return "requested"
    if status in (4, 5):
        return "available"
    return "none"


class SeerrClient:
    def __init__(
        self,
        url: str | None = None,
        api_key: str | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        timeout: float = 10.0,
    ):
        self.url = (settings.SEERR_URL if url is None else url).rstrip("/")
        self.api_key = settings.SEERR_API_KEY if api_key is None else api_key
        self.transport = transport
        self.timeout = timeout

    @property
    def is_configured(self) -> bool:
        return bool(self.url and self.api_key)

    async def _send(self, method: str, path: str, body: dict | None = None) -> httpx.Response:
        headers = {"X-Api-Key": self.api_key, "Accept": "application/json"}
        content = None
        if body is not None:
            headers["Content-Type"] = "application/json"
            content = json.dumps(body)
        try:
            async with httpx.AsyncClient(timeout=self.timeout, transport=self.transport) as client:
                return await client.request(
                    method, f"{self.url}/api/v1{path}", headers=headers, content=content
                )
        except httpx.HTTPError as exc:
            raise SeerrError(str(exc)) from exc

    async def get_state(self, media_type: str, tmdb_id: str) -> DownloadState:
        response = await self._send("GET", f"/{_SEERR_TYPES[media_type]}/{int(tmdb_id)}")
        if response.status_code == 404:
            return "none"
        if response.status_code != 200:
            raise SeerrError(f"Seerr lookup failed ({response.status_code})")
        return state_from_media_info(response.json().get("mediaInfo"))

    async def request(self, media_type: str, tmdb_id: str) -> DownloadState:
        seerr_type = _SEERR_TYPES[media_type]
        body: dict = {"mediaType": seerr_type, "mediaId": int(tmdb_id)}
        if seerr_type == "tv":
            body["seasons"] = "all"
        response = await self._send("POST", "/request", body)
        if response.status_code in (200, 201, 202, 409):
            return "requested"
        raise SeerrError(f"Seerr request failed ({response.status_code})")
