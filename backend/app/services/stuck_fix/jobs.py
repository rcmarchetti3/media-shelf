"""Stuck-download fixes run in the background: Claude can take a minute, longer than
the tunnel holds a request. The client starts a job, polls it, then applies it.

The proposed steps stay here on the server; Apply takes only the job id, so what
runs is exactly what Claude proposed and the owner saw. Jobs live in memory (the
api runs a single worker) for JOB_TTL.
"""

import asyncio
import logging
import uuid
from datetime import UTC, datetime, timedelta

from app.models.collection_item import CollectionItem
from app.services.external.arr import ArrClient, ArrError
from app.services.stuck_fix.agent import FixFailed, investigate

log = logging.getLogger(__name__)

JOB_TTL = timedelta(minutes=30)
INVESTIGATE_TIMEOUT_SECONDS = 180
MAX_QUEUE_RECORDS = 25
SERVICE_FOR_TYPE = {"movie": "radarr", "show": "sonarr"}
_QUEUE_FIELDS = (
    "id", "title", "status", "trackedDownloadState", "trackedDownloadStatus", "statusMessages",
    "errorMessage", "downloadId", "outputPath", "size", "sizeleft", "protocol", "downloadClient",
    "seriesId", "episodeId", "seasonNumber", "movieId", "episode",
)

_jobs: dict[str, dict] = {}
# Keep references so running jobs aren't garbage-collected mid-flight
_tasks: set[asyncio.Task] = set()


class JobNotFound(Exception):
    pass


class JobConflict(Exception):
    pass


def configured_arrs() -> dict[str, ArrClient]:
    clients = {"sonarr": ArrClient(kind="sonarr"), "radarr": ArrClient(kind="radarr")}
    return {k: c for k, c in clients.items() if c.is_configured}


def _now() -> datetime:
    return datetime.now(UTC)


def _expire() -> None:
    cutoff = _now() - JOB_TTL
    for job_id in [j for j, job in _jobs.items() if job["created"] < cutoff]:
        del _jobs[job_id]


def _owned(job_id: str, user_id) -> dict | None:
    _expire()
    job = _jobs.get(job_id)
    if job is None or job["user_id"] != user_id:
        return None
    return job


async def _context(item: CollectionItem, service: str, arr: ArrClient) -> dict:
    include = "includeSeries" if service == "sonarr" else "includeMovie"
    key = "series" if service == "sonarr" else "movie"
    queue = await arr.get_json("/api/v3/queue", {"pageSize": "1000", include: "true"})
    records = [
        {f: r[f] for f in _QUEUE_FIELDS if f in r}
        for r in (queue or {}).get("records", [])
        if str((r.get(key) or {}).get("tmdbId")) == str(item.external_id)
    ]
    return {
        "title": item.title,
        "media_type": item.media_type,
        "service": service,
        "tmdb_id": str(item.external_id),
        "queue": records[:MAX_QUEUE_RECORDS],
    }


async def _investigate(job: dict, item: CollectionItem, arrs: dict, investigate_fn) -> None:
    service = SERVICE_FOR_TYPE[item.media_type]
    try:
        context = await _context(item, service, arrs[service])
        result = await asyncio.wait_for(
            investigate_fn(context, arrs), timeout=INVESTIGATE_TIMEOUT_SECONDS
        )
    except FixFailed as exc:
        job.update(status="failed", message=str(exc))
        return
    except ArrError:
        job.update(status="failed", message=f"Couldn't reach {service.capitalize()}.")
        return
    except TimeoutError:
        job.update(status="failed", message="Claude took too long. Try again.")
        return
    except Exception:
        log.exception("stuck fix investigation failed")
        job.update(status="failed", message="Something went wrong while Claude was looking. Try again.")
        return
    log.info("stuck fix for %r: %d steps, %s", item.title, len(result.steps), result.stats)
    job.update(status="ready", explanation=result.explanation, steps=result.steps, stats=result.stats)


def start_fix(user_id, item: CollectionItem, arrs: dict | None = None, investigate_fn=investigate) -> str:
    _expire()
    job_id = str(uuid.uuid4())
    job = {
        "user_id": user_id,
        "created": _now(),
        "status": "running",
        "explanation": None,
        "steps": [],
        "results": [],
        "message": None,
        "stats": {},
    }
    _jobs[job_id] = job
    task = asyncio.create_task(_investigate(job, item, arrs or configured_arrs(), investigate_fn))
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)
    return job_id


def _view(job: dict) -> dict:
    return {
        "status": job["status"],
        "explanation": job["explanation"],
        "steps": [s.summary for s in job["steps"]],
        "results": job["results"],
        "message": job["message"],
        "usd": job["stats"].get("usd"),
    }


def get_job(job_id: str, user_id) -> dict | None:
    job = _owned(job_id, user_id)
    return _view(job) if job else None


async def apply(job_id: str, user_id, arrs: dict | None = None) -> dict:
    job = _owned(job_id, user_id)
    if job is None:
        raise JobNotFound(job_id)
    if job["status"] != "ready":
        raise JobConflict(f"This fix is {job['status']}.")
    if not job["steps"]:
        raise JobConflict("There's nothing to apply.")
    job["status"] = "applying"
    arrs = arrs or configured_arrs()
    for step in job["steps"]:
        try:
            arr = arrs[step.service]
            await arr.send(step.method, step.path, step.query, step.body)
        except (ArrError, KeyError) as exc:
            detail = str(exc) if isinstance(exc, ArrError) else f"{step.service} isn't set up"
            job["results"].append({"summary": step.summary, "ok": False, "detail": detail})
            job.update(status="failed", message="A step didn't work, so the rest were skipped.")
            log.warning("stuck fix step failed: %s — %s", step.summary, detail)
            return _view(job)
        job["results"].append({"summary": step.summary, "ok": True, "detail": None})
    job["status"] = "applied"
    log.info("stuck fix applied: %d steps", len(job["steps"]))
    return _view(job)
