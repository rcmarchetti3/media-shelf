"""Keep every proposed change to *this* stuck download, and describe it in our own words.

policy.py decides which kinds of change exist. This module checks a change against
the item being fixed: its series/movie, its queue entries, and files inside its own
download folder. Imports that would replace a file already in the library are refused
(Sonarr/Radarr would delete the old file). The description shown to the owner is
written here from the checked values, not by Claude.
"""

import posixpath
from dataclasses import dataclass

from app.services.external.arr import ArrError
from app.services.stuck_fix.policy import StepRejected, validate_step


@dataclass
class Scope:
    service: str
    title: str
    item_field: str  # "seriesId" or "movieId"
    item_id: int
    queue: dict[int, dict]
    output_paths: list[str]


@dataclass
class Vetted:
    method: str
    path: str
    query: dict
    body: dict | None
    description: str


def scope_from_context(context: dict) -> Scope:
    service = context["service"]
    field = "seriesId" if service == "sonarr" else "movieId"
    records = [r for r in context.get("queue", []) if isinstance(r.get("id"), int)]
    ids = {r.get(field) for r in records if isinstance(r.get(field), int)}
    if not records or len(ids) != 1:
        raise StepRejected("Couldn't pin down this download in the queue, so no changes can be proposed.")
    return Scope(
        service=service,
        title=context.get("title") or "this title",
        item_field=field,
        item_id=ids.pop(),
        queue={r["id"]: r for r in records},
        output_paths=sorted({r["outputPath"] for r in records if r.get("outputPath")}),
    )


def _inside_download(path: str, scope: Scope) -> bool:
    if not path or not path.startswith("/"):
        return False
    target = posixpath.normpath(path)
    for out in scope.output_paths:
        root = posixpath.normpath(out)
        if target == root or target.startswith(root + "/"):
            return True
    return False


async def _get(arr, path: str) -> dict:
    try:
        return await arr.get_json(path)
    except ArrError as exc:
        raise StepRejected(f"Couldn't check {path}: {exc}") from exc


async def _check_episodes(episode_ids: list[int], scope: Scope, arr, need_empty: bool) -> None:
    if not episode_ids:
        raise StepRejected("Say which episodes (episodeIds).")
    for episode_id in episode_ids:
        episode = await _get(arr, f"/api/v3/episode/{episode_id}")
        if episode.get("seriesId") != scope.item_id:
            raise StepRejected(f"Episode {episode_id} isn't part of {scope.title}.")
        if need_empty and episode.get("hasFile"):
            raise StepRejected(
                f"Episode {episode_id} already has a file; importing would replace (delete) it. "
                "Tell the owner instead."
            )


async def _check_movie_empty(scope: Scope, arr) -> None:
    movie = await _get(arr, f"/api/v3/movie/{scope.item_id}")
    if movie.get("hasFile"):
        raise StepRejected(
            f"{scope.title} already has a file; importing would replace (delete) it. Tell the owner instead."
        )


async def _check_queued_episodes_empty(scope: Scope, arr) -> None:
    episode_ids = sorted({r["episodeId"] for r in scope.queue.values() if isinstance(r.get("episodeId"), int)})
    await _check_episodes(episode_ids, scope, arr, need_empty=True)


def _service_name(scope: Scope) -> str:
    return "Sonarr" if scope.service == "sonarr" else "Radarr"


async def _vet_command(body: dict, scope: Scope, arr) -> str:
    name = body["name"]
    is_show = scope.service == "sonarr"
    if name in ("SeriesSearch", "SeasonSearch", "EpisodeSearch", "RefreshSeries", "DownloadedEpisodesScan") and not is_show:
        raise StepRejected(f"{name} is a Sonarr command.")
    if name in ("MoviesSearch", "RefreshMovie", "DownloadedMoviesScan") and is_show:
        raise StepRejected(f"{name} is a Radarr command.")

    if name == "ManualImport":
        names = []
        for f in body["files"]:
            if not _inside_download(f.get("path", ""), scope):
                raise StepRejected("Files to import must come from this download's own folder.")
            if f.get(scope.item_field) != scope.item_id:
                raise StepRejected(f"Files can only be imported into {scope.title}.")
            if is_show:
                await _check_episodes(f.get("episodeIds") or [], scope, arr, need_empty=True)
            names.append(posixpath.basename(f["path"]))
        if not is_show:
            await _check_movie_empty(scope, arr)
        mode = {"move": "moving", "copy": "copying"}.get(body.get("importMode", "auto"), "")
        how = f" ({mode} the file)" if mode else ""
        return f"{_service_name(scope)}: import {', '.join(names)} into {scope.title}{how}."

    if name in ("DownloadedEpisodesScan", "DownloadedMoviesScan"):
        if not _inside_download(body.get("path", ""), scope):
            raise StepRejected("Only this download's own folder can be rescanned.")
        if is_show:
            await _check_queued_episodes_empty(scope, arr)
        else:
            await _check_movie_empty(scope, arr)
        return f"{_service_name(scope)}: rescan this download's folder and import what it finds for {scope.title}."

    if name in ("SeriesSearch", "RefreshSeries", "SeasonSearch"):
        if body.get("seriesId") != scope.item_id:
            raise StepRejected(f"Only {scope.title} can be searched or refreshed.")
        if name == "RefreshSeries":
            return f"Sonarr: refresh {scope.title}'s details."
        season = f" season {body['seasonNumber']}" if "seasonNumber" in body else ""
        return f"Sonarr: search your indexers for {scope.title}{season}."
    if name == "EpisodeSearch":
        await _check_episodes(body.get("episodeIds") or [], scope, arr, need_empty=False)
        count = len(body["episodeIds"])
        return f"Sonarr: search your indexers for {count} episode{'s' if count != 1 else ''} of {scope.title}."
    if name in ("MoviesSearch", "RefreshMovie"):
        if body.get("movieIds") != [scope.item_id]:
            raise StepRejected(f"Only {scope.title} can be searched or refreshed.")
        if name == "RefreshMovie":
            return f"Radarr: refresh {scope.title}'s details."
        return f"Radarr: search your indexers for a new copy of {scope.title}."
    raise StepRejected(f"{name} isn't supported here.")


def _describe_removal(record: dict, query: dict, scope: Scope) -> str:
    parts = [f"{_service_name(scope)}: remove the download “{record.get('title', '?')}” from the queue"]
    if query.get("removeFromClient", "true") != "false":
        parts.append("and delete it from SABnzbd")
    if query.get("blocklist") == "true":
        parts.append("block this release so it isn't grabbed again")
    if query.get("skipRedownload") != "true" and query.get("blocklist") == "true":
        parts.append("search for another copy")
    return ", ".join(parts) + "."


async def vet(service: str, method: str, path: str, query: dict, body, scope: Scope, arr) -> Vetted:
    if service != scope.service:
        raise StepRejected(f"This fix is about {scope.title} in {_service_name(scope)}.")
    method, path, query, body = validate_step(service, method, path, query, body)

    if method == "DELETE":
        queue_id = int(path.rsplit("/", 1)[1])
        record = scope.queue.get(queue_id)
        if record is None:
            raise StepRejected(f"Queue entry {queue_id} isn't part of this download.")
        return Vetted(method, path, query, body, _describe_removal(record, query, scope))
    if path == "/api/v3/release":
        return Vetted(method, path, query, body,
                      f"{_service_name(scope)}: download a specific release Claude picked from its search.")
    return Vetted(method, path, query, body, await _vet_command(body, scope, arr))
