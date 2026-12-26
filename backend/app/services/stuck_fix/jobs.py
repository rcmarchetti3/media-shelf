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

from app.config import settings
from app.models.collection_item import CollectionItem
from app.models.kids_item import KidsItem
from app.services.external.arr import ArrClient, ArrError
from app.services.external.claude import claude_client
from app.services.stuck_fix import agent, claude_code
from app.services.stuck_fix.agent import FixFailed
from app.services.stuck_fix.guard import scope_from_context, vet
from app.services.stuck_fix.policy import StepRejected

log = logging.getLogger(__name__)

JOB_TTL = timedelta(minutes=30)
INVESTIGATE_TIMEOUT_SECONDS = 300
MAX_QUEUE_RECORDS = 25
# After queuing a command, wait this long for Sonarr/Radarr to say how it went
COMMAND_WAIT_SECONDS = 30
COMMAND_POLL_SECONDS = 1.0
_COMMAND_DONE = {"completed", "failed", "aborted", "cancelled", "orphaned"}
SERVICE_FOR_TYPE = {"movie": "radarr", "documentary": "radarr", "show": "sonarr"}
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


def default_investigator():
    if settings.FIX_PROVIDER == "api":
        return agent.investigate
    return claude_code.investigate_with_claude_code


def fix_ready() -> tuple[bool, str | None]:
    """Is the Fix button usable with the configured provider? (ready, reason if not)"""
    if settings.FIX_PROVIDER == "api":
        if claude_client.is_configured:
            return True, None
        return False, "Add ANTHROPIC_API_KEY to MediaShelf's .env to use Fix."
    if claude_code.runner_ready():
        return True, None
    return False, "Set FIX_RUNNER_URL and FIX_RUNNER_SECRET to use Fix."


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


async def _context(item: CollectionItem | KidsItem, service: str, arr: ArrClient) -> dict:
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


async def _investigate(job: dict, item: CollectionItem | KidsItem, arrs: dict, investigate_fn) -> None:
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


async def _command_outcome(arr, payload) -> tuple[bool, str | None]:
    """Wait for a queued command to finish; (ok, detail)."""
    command_id = payload.get("id") if isinstance(payload, dict) else None
    if not isinstance(command_id, int):
        return True, None
    waited = 0.0
    while waited < COMMAND_WAIT_SECONDS:
        await asyncio.sleep(COMMAND_POLL_SECONDS)
        waited += COMMAND_POLL_SECONDS
        try:
            command = await arr.get_json(f"/api/v3/command/{command_id}")
        except ArrError:
            continue
        status = str(command.get("status", "")).lower()
        if status in _COMMAND_DONE:
            if status == "completed" and str(command.get("result", "successful")).lower() != "unsuccessful":
                return True, None
            return False, command.get("message") or f"{arr.kind.capitalize()} reported it {status}."
    return True, f"Still running in {arr.kind.capitalize()}; check back in a bit."


def start_fix(user_id, item: CollectionItem | KidsItem, arrs: dict | None = None, investigate_fn=None) -> str:
    _expire()
    job_id = str(uuid.uuid4())
    job = {
        "user_id": user_id,
        "item": item,
        "created": _now(),
        "status": "running",
        "explanation": None,
        "steps": [],
        "results": [],
        "message": None,
        "stats": {},
    }
    _jobs[job_id] = job
    task = asyncio.create_task(
        _investigate(job, item, arrs or configured_arrs(), investigate_fn or default_investigator())
    )
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)
    return job_id


def _view(job: dict) -> dict:
    return {
        "status": job["status"],
        "explanation": job["explanation"],
        "steps": [{"description": s.description, "note": s.summary} for s in job["steps"]],
        "results": job["results"],
        "message": job["message"],
        "usd": job["stats"].get("usd"),
    }


def get_job(job_id: str, user_id) -> dict | None:
    job = _owned(job_id, user_id)
    return _view(job) if job else None


def _claim(job_id: str, user_id) -> dict:
    job = _owned(job_id, user_id)
    if job is None:
        raise JobNotFound(job_id)
    if job["status"] != "ready":
        raise JobConflict(f"This fix is {job['status']}.")
    if not job["steps"]:
        raise JobConflict("There's nothing to apply.")
    job["status"] = "applying"
    return job


async def apply(job_id: str, user_id, arrs: dict | None = None) -> dict:
    """Run the steps and wait for the outcome (tests and internal use)."""
    job = _claim(job_id, user_id)
    return await _run_steps(job, arrs or configured_arrs())


def start_apply(job_id: str, user_id) -> dict:
    """Claim the job and run its steps in the background; the client polls get_job."""
    job = _claim(job_id, user_id)
    task = asyncio.create_task(_run_steps_safely(job, configured_arrs()))
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)
    return _view(job)


async def _run_steps_safely(job: dict, arrs: dict) -> None:
    try:
        await _run_steps(job, arrs)
    except Exception:
        log.exception("stuck fix apply crashed")
        job.update(status="failed", message="Something went wrong while applying. Check Sonarr or Radarr.")


async def _run_steps(job: dict, arrs: dict) -> dict:
    # Re-check every step against the queue as it is now, before anything runs
    item = job["item"]
    service = SERVICE_FOR_TYPE[item.media_type]
    try:
        scope = scope_from_context(await _context(item, service, arrs[service]))
        for step in job["steps"]:
            await vet(step.service, step.method, step.path, step.query, step.body, scope, arrs[step.service])
    except (StepRejected, ArrError, KeyError) as exc:
        log.info("stuck fix re-check refused: %s", exc)
        job.update(status="failed", message="Things changed since Claude looked, so nothing was run. Start the fix again.")
        return _view(job)

    for step in job["steps"]:
        arr = arrs[step.service]
        try:
            _, payload = await arr.send(step.method, step.path, step.query, step.body)
            ok, detail = (True, None)
            if step.path == "/api/v3/command":
                ok, detail = await _command_outcome(arr, payload)
        except ArrError as exc:
            ok, detail = False, str(exc)
        job["results"].append({"summary": step.description or step.summary, "ok": ok, "detail": detail})
        if not ok:
            job.update(status="failed", message="A step didn't work, so the rest were skipped.")
            log.warning("stuck fix step failed: %s — %s", step.description, detail)
            return _view(job)
    job["status"] = "applied"
    log.info("stuck fix applied: %d steps", len(job["steps"]))
    return _view(job)
