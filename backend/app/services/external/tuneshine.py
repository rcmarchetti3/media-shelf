"""Tuneshine (64x64 album-art display) on the LAN.

Only three device calls are ever made: GET /state, POST /image, DELETE /image.
The device API has no auth and also offers factory reset and wifi wipe, so
nothing else belongs here.
"""

import io
import json

import httpx
from PIL import Image, UnidentifiedImageError

from app.config import settings

DEVICE_TIMEOUT = 5.0
COVER_TIMEOUT = 10.0
SIZE = 64
MAX_IMAGE_BYTES = 768_000


class TuneshineError(Exception):
    pass


class TuneshineClient:
    def __init__(self, url: str | None = None, transport: httpx.AsyncBaseTransport | None = None):
        raw = settings.TUNESHINE_URL if url is None else url
        self.url = (raw or "").rstrip("/")
        self.transport = transport

    @property
    def is_configured(self) -> bool:
        return bool(self.url)

    async def _request(self, method: str, path: str, **kwargs) -> httpx.Response:
        try:
            async with httpx.AsyncClient(
                base_url=self.url, timeout=DEVICE_TIMEOUT, transport=self.transport
            ) as client:
                response = await client.request(method, path, **kwargs)
        except httpx.HTTPError as exc:
            raise TuneshineError("Couldn't reach the Tuneshine") from exc
        if response.status_code >= 300:
            raise TuneshineError(f"The Tuneshine said no ({response.status_code})")
        return response

    async def show(self, webp: bytes, metadata: dict) -> None:
        await self._request(
            "POST",
            "/image",
            files={"image": ("cover.webp", webp, "image/webp")},
            data={"metadata": json.dumps(metadata)},
        )

    async def clear_if_ours(self, token: str) -> bool:
        """Remove the API image, but only if it is the one we put there."""
        response = await self._request("GET", "/state")
        try:
            state = response.json()
        except ValueError as exc:
            raise TuneshineError("The Tuneshine sent an odd reply") from exc
        local = state.get("localMetadata") if isinstance(state, dict) else None
        if not isinstance(local, dict) or local.get("itemId") != token:
            return False
        await self._request("DELETE", "/image")
        return True


def cover_webp(image: bytes) -> bytes:
    """Center-crop to a square and shrink to the 64x64 WebP the device wants."""
    try:
        img = Image.open(io.BytesIO(image))
        img.load()
    except (UnidentifiedImageError, OSError) as exc:
        raise TuneshineError("Couldn't read the cover image") from exc
    img = img.convert("RGB")
    side = min(img.size)
    left = (img.width - side) // 2
    top = (img.height - side) // 2
    img = img.crop((left, top, left + side, top + side)).resize((SIZE, SIZE), Image.LANCZOS)
    out = io.BytesIO()
    img.save(out, "WEBP", quality=90)
    data = out.getvalue()
    if len(data) > MAX_IMAGE_BYTES:
        raise TuneshineError("Cover image too large")
    return data


async def fetch_cover(url: str, transport: httpx.AsyncBaseTransport | None = None) -> bytes:
    try:
        async with httpx.AsyncClient(
            timeout=COVER_TIMEOUT, follow_redirects=True, transport=transport
        ) as client:
            response = await client.get(url, headers={"User-Agent": "MediaShelf/1.0 (self-hosted)"})
    except httpx.HTTPError as exc:
        raise TuneshineError("Couldn't download the cover") from exc
    if response.status_code != 200:
        raise TuneshineError("Couldn't download the cover")
    return response.content
