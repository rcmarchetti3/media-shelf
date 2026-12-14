"""What Claude may read from and propose to Sonarr/Radarr.

Reads (GET) run during the investigation; they must stay inside /api/v3/.
Writes are only ever *proposed*, run after the owner clicks Apply, and must match
this allowlist. Nothing here deletes series/movies or library files, or touches
settings — Claude is told so, and anything else is rejected.
"""

import re
from urllib.parse import unquote

SERVICES = {"sonarr", "radarr"}

ALLOWED_COMMANDS = {
    "ManualImport",
    "DownloadedEpisodesScan",
    "DownloadedMoviesScan",
    "EpisodeSearch",
    "SeasonSearch",
    "SeriesSearch",
    "MoviesSearch",
    "RefreshSeries",
    "RefreshMovie",
}
IMPORT_MODES = {"auto", "move", "copy"}
QUEUE_DELETE_PARAMS = {"removeFromClient", "blocklist", "skipRedownload", "changeCategory"}

_SAFE_PATH = re.compile(r"^/api/v3/[A-Za-z0-9/_\-]*$")
_QUEUE_ITEM = re.compile(r"^/api/v3/queue/\d+$")


class StepRejected(ValueError):
    """The read or proposed step is outside what's allowed; the message goes back to Claude."""


def normalize_get(path: str) -> str:
    decoded = unquote(path or "")
    if not _SAFE_PATH.match(decoded) or "//" in decoded or ".." in decoded:
        raise StepRejected("Reads must be a plain path under /api/v3/ (no host, query string or '..').")
    return decoded


def _mentions_delete_files(value) -> bool:
    if isinstance(value, dict):
        return any(
            str(k).lower() == "deletefiles" or _mentions_delete_files(v) for k, v in value.items()
        )
    if isinstance(value, list):
        return any(_mentions_delete_files(v) for v in value)
    return False


def validate_step(service: str, method: str, path: str, query: dict, body: dict | None) -> None:
    if service not in SERVICES:
        raise StepRejected("service must be 'sonarr' or 'radarr'.")
    method = (method or "").upper()
    path = normalize_get(path)
    query = query or {}
    if any(str(k).lower() == "deletefiles" for k in query) or _mentions_delete_files(body):
        raise StepRejected("Deleting files is never allowed.")

    if method == "POST" and path == "/api/v3/command":
        name = (body or {}).get("name")
        if name not in ALLOWED_COMMANDS:
            raise StepRejected(f"Command must be one of: {', '.join(sorted(ALLOWED_COMMANDS))}.")
        mode = (body or {}).get("importMode")
        if name == "ManualImport" and mode is not None and str(mode).lower() not in IMPORT_MODES:
            raise StepRejected("ManualImport importMode must be auto, move or copy.")
        return
    if method == "DELETE" and _QUEUE_ITEM.match(path):
        unknown = set(query) - QUEUE_DELETE_PARAMS
        if unknown:
            raise StepRejected(f"Removing a download only takes: {', '.join(sorted(QUEUE_DELETE_PARAMS))}.")
        return
    if method == "POST" and path == "/api/v3/release":
        return
    raise StepRejected(
        "Only these changes can be proposed: POST /api/v3/command (allowed commands), "
        "DELETE /api/v3/queue/{id}, POST /api/v3/release. Deleting or editing series, movies, "
        "files or settings is not allowed — explain it for the owner instead."
    )
