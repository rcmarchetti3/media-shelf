"""What Claude may read from and propose to Sonarr/Radarr.

Reads (GET) run during the investigation; they must stay inside /api/v3/.
Writes are only ever *proposed*, run after the owner clicks Apply, and must match
this allowlist. Nothing here deletes series/movies or library files, or touches
settings — Claude is told so, and anything else is rejected.
"""

import re
from urllib.parse import unquote

SERVICES = {"sonarr", "radarr"}

IMPORT_MODES = {"auto", "move", "copy"}
QUEUE_DELETE_PARAMS = {"removeFromClient", "blocklist", "skipRedownload", "changeCategory"}

_SAFE_PATH = re.compile(r"^/api/v3/[A-Za-z0-9/_\-]*$")

# Reads Claude may make. Settings, notifications, import lists, the filesystem,
# backups and logs are left out: they hold secrets or aren't needed.
READ_PREFIXES = (
    "queue", "manualimport", "history", "series", "movie", "episode", "episodefile",
    "moviefile", "release", "parse", "command", "wanted", "blocklist", "qualityprofile",
    "rootfolder", "health", "system/status", "diskspace",
)
# Backstop: values under these keys never leave MediaShelf, whatever the path
SECRET_KEYS = {
    "apikey", "password", "passwordconfirmation", "accesstoken", "refreshtoken", "token",
    "webhookurl", "secret", "clientsecret", "authtoken", "sessionid", "cookie",
}

# Fields each write may carry; everything else is dropped before it's stored or sent
_ID = "id"
_IDS = "ids"
COMMAND_FIELDS = {
    "ManualImport": {"importMode": "mode", "files": "files"},
    "DownloadedEpisodesScan": {"path": "str", "importMode": "mode"},
    "DownloadedMoviesScan": {"path": "str", "importMode": "mode"},
    "EpisodeSearch": {"episodeIds": _IDS},
    "SeasonSearch": {"seriesId": _ID, "seasonNumber": _ID},
    "SeriesSearch": {"seriesId": _ID},
    "MoviesSearch": {"movieIds": _IDS},
    "RefreshSeries": {"seriesId": _ID},
    "RefreshMovie": {"movieIds": _IDS},
}
FILE_FIELDS = {
    "path": "str", "seriesId": _ID, "episodeIds": _IDS, "movieId": _ID, "quality": "obj",
    "languages": "list", "releaseGroup": "str", "downloadId": "str", "indexerFlags": _ID,
    "releaseType": "str",
}
_QUEUE_ITEM = re.compile(r"^/api/v3/queue/\d+$")


class StepRejected(ValueError):
    """The read or proposed step is outside what's allowed; the message goes back to Claude."""


def _clean_path(path: str) -> str:
    decoded = unquote(path or "")
    if not _SAFE_PATH.match(decoded) or "//" in decoded or ".." in decoded:
        raise StepRejected("Paths must be plain paths under /api/v3/ (no host, query string or '..').")
    return decoded


def normalize_get(path: str) -> str:
    decoded = _clean_path(path)
    rest = decoded[len("/api/v3/"):].rstrip("/")
    if not any(rest == p or rest.startswith(p + "/") for p in READ_PREFIXES):
        raise StepRejected(f"Reads are limited to: {', '.join(READ_PREFIXES)}.")
    return decoded


def redact(value):
    if isinstance(value, dict):
        return {
            k: "********" if str(k).lower() in SECRET_KEYS and v not in (None, "") else redact(v)
            for k, v in value.items()
        }
    if isinstance(value, list):
        return [redact(v) for v in value]
    return value


def _check_duplicates(value) -> None:
    """Sonarr/Radarr read JSON keys case-insensitively, so 'name' and 'Name' would collide."""
    if isinstance(value, dict):
        seen = set()
        for key, inner in value.items():
            folded = str(key).casefold()
            if folded in seen:
                raise StepRejected(f"Duplicate key '{key}' (keys are case-insensitive).")
            seen.add(folded)
            _check_duplicates(inner)
    elif isinstance(value, list):
        for inner in value:
            _check_duplicates(inner)


def _field(name: str, kind: str, value):
    if kind == _ID:
        if not isinstance(value, int) or isinstance(value, bool):
            raise StepRejected(f"{name} must be a whole number.")
        return value
    if kind == _IDS:
        if not isinstance(value, list) or not all(isinstance(v, int) and not isinstance(v, bool) for v in value):
            raise StepRejected(f"{name} must be a list of whole numbers.")
        return value
    if kind == "str":
        if not isinstance(value, str):
            raise StepRejected(f"{name} must be text.")
        return value
    if kind == "mode":
        if str(value).lower() not in IMPORT_MODES:
            raise StepRejected("importMode must be auto, move or copy.")
        return str(value).lower()
    if kind == "obj":
        if not isinstance(value, dict):
            raise StepRejected(f"{name} must be an object.")
        return value
    if kind == "list":
        if not isinstance(value, list):
            raise StepRejected(f"{name} must be a list.")
        return value
    if kind == "files":
        if not isinstance(value, list) or not value:
            raise StepRejected("files must be a non-empty list.")
        return [_pick(f, FILE_FIELDS, "file") for f in value]
    raise StepRejected(f"Unexpected field {name}.")


def _pick(source, fields: dict, what: str) -> dict:
    if not isinstance(source, dict):
        raise StepRejected(f"Each {what} must be an object.")
    return {k: _field(k, kind, source[k]) for k, kind in fields.items() if source.get(k) is not None}


def rebuild_body(path: str, body) -> dict:
    """A fresh body with only the fields we allow; Claude's dict is never forwarded as-is."""
    _check_duplicates(body)
    if path == "/api/v3/release":
        rebuilt = _pick(body or {}, {"guid": "str", "indexerId": _ID}, "release")
        if set(rebuilt) != {"guid", "indexerId"}:
            raise StepRejected("Grabbing a release needs guid and indexerId.")
        return rebuilt
    name = (body or {}).get("name")
    if name not in COMMAND_FIELDS:
        raise StepRejected(f"Command must be one of: {', '.join(sorted(COMMAND_FIELDS))}.")
    return {"name": name, **_pick(body, COMMAND_FIELDS[name], "command")}


def _mentions_delete_files(value) -> bool:
    if isinstance(value, dict):
        return any(
            str(k).casefold().replace("ı", "i") == "deletefiles" or _mentions_delete_files(v)
            for k, v in value.items()
        )
    if isinstance(value, list):
        return any(_mentions_delete_files(v) for v in value)
    return False


def validate_step(service: str, method: str, path: str, query: dict, body) -> tuple[str, str, dict, dict | None]:
    """Check a proposed write against the allowlist; returns (method, path, query, rebuilt body)."""
    if service not in SERVICES:
        raise StepRejected("service must be 'sonarr' or 'radarr'.")
    method = (method or "").upper()
    path = _clean_path(path)
    query = dict(query or {})
    _check_duplicates(query)
    if any(str(k).casefold().replace("ı", "i") == "deletefiles" for k in query) or _mentions_delete_files(body):
        raise StepRejected("Deleting files is never allowed.")

    if method == "POST" and path in ("/api/v3/command", "/api/v3/release"):
        if query:
            raise StepRejected("This change takes no query parameters.")
        return method, path, {}, rebuild_body(path, body)
    if method == "DELETE" and _QUEUE_ITEM.match(path):
        unknown = set(query) - QUEUE_DELETE_PARAMS
        if unknown:
            raise StepRejected(f"Removing a download only takes: {', '.join(sorted(QUEUE_DELETE_PARAMS))}.")
        bad = [k for k, v in query.items() if str(v).lower() not in ("true", "false")]
        if bad:
            raise StepRejected("Those options must be true or false.")
        return method, path, {k: str(v).lower() for k, v in query.items()}, None
    raise StepRejected(
        "Only these changes can be proposed: POST /api/v3/command (allowed commands), "
        "DELETE /api/v3/queue/{id}, POST /api/v3/release. Deleting or editing series, movies, "
        "files or settings is not allowed — explain it for the owner instead."
    )
