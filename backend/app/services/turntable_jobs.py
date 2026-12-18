"""Turntable asks run in the background: a local model can take a minute, longer
than the proxy and tunnel will hold a request. The client starts a job, then
polls it. Jobs live in memory (the api runs a single worker) for JOB_TTL.
"""

import asyncio
import logging
import random
import uuid
from datetime import UTC, datetime, timedelta

import anthropic
import httpx

from app.database import async_session
from app.services.external.claude import ClaudeRefused
from app.services.external.ollama import OllamaUnavailable
from app.services.plays import owned_vinyl_with_last_played, suggestable
from app.services.recommendation_store import model_lock
from app.services.recommendations import llm
from app.services import turntable_picks
from app.services.turntable import (
    Record,
    build_prompt,
    fallback_picks,
    fit_to_budget,
    pick_schema,
    record_from_item,
    validate_picks,
)

log = logging.getLogger(__name__)

MESSAGES = {
    "offline": "The AI model is offline, so here are some you haven't played in a while.",
    "busy": "The AI model is busy right now, so here are some you haven't played in a while.",
    "unconfigured": "Here are some you haven't played in a while.",
    "failed": "The AI model didn't come up with anything, so here are some you haven't played in a while.",
    "empty": "No records on your shelf yet.",
}
JOB_TTL = timedelta(minutes=10)
# Give up on the model (waiting for it included) well before the page looks stuck;
# the client read timeout alone is 10 minutes
ASK_TIMEOUT_SECONDS = 120

_jobs: dict[str, dict] = {}
# Keep references so running jobs aren't garbage-collected mid-flight
_tasks: set[asyncio.Task] = set()


def _fallback(records: list[Record], rng: random.Random, reason: str) -> dict:
    return {
        "picks": [{"record": r, "reason": None} for r in fallback_picks(records, rng)],
        "fallback": True,
        "message": MESSAGES[reason],
    }


async def choose(
    mood: str,
    records: list[Record],
    *,
    client,
    lock: asyncio.Lock,
    now: datetime,
    rng: random.Random,
    timeout: float = ASK_TIMEOUT_SECONDS,
) -> dict:
    if not records:
        return {"picks": [], "fallback": False, "message": MESSAGES["empty"]}
    if not client.is_configured:
        return _fallback(records, rng, "unconfigured")
    if lock.locked():
        # Don't queue behind a recommendations refresh that may take minutes
        return _fallback(records, rng, "busy")
    # Small models favour the top of a list, and the database returns the
    # same order every time; shuffle so no record is always first
    shuffled = list(records)
    rng.shuffle(shuffled)
    pool = fit_to_budget(shuffled, now)

    async def ask_model():
        async with lock:
            return await client.chat_json(*build_prompt(mood, pool, now), pick_schema(len(pool)))

    try:
        raw, _ = await asyncio.wait_for(ask_model(), timeout)
    except (TimeoutError, OllamaUnavailable, ClaudeRefused, httpx.HTTPError, anthropic.APIError):
        return _fallback(records, rng, "offline")
    except (ValueError, KeyError, TypeError):
        # Malformed or truncated output from the model
        return _fallback(records, rng, "failed")
    picks = validate_picks(raw, pool) if isinstance(raw, dict) else []
    if not picks:
        return _fallback(records, rng, "failed")
    return {
        "picks": [{"record": r, "reason": reason} for r, reason in picks],
        "fallback": False,
        "message": None,
    }


def _purge() -> None:
    cutoff = datetime.now(UTC) - JOB_TTL
    for job_id in [j for j, job in _jobs.items() if job["created"] < cutoff]:
        del _jobs[job_id]


async def _run(job_id: str, user_id: uuid.UUID, mood: str) -> None:
    job = _jobs[job_id]
    try:
        async with async_session() as db:
            rows = await owned_vinyl_with_last_played(db, user_id)
        records = [record_from_item(item, played) for item, played in rows if suggestable(item)]
        result = await choose(
            mood, records, client=llm(), lock=model_lock, now=datetime.now(UTC), rng=random.Random()
        )
        job["result"] = result
        job["status"] = "done"
    except Exception:
        log.exception("Turntable ask failed")
        job["status"] = "failed"
        return
    # Keep them until the next ask; if saving fails the picks still show this once
    try:
        async with async_session() as db:
            await turntable_picks.save(db, user_id, result, mood, datetime.now(UTC))
    except Exception:
        log.exception("Couldn't save Turntable picks")


def start_job(user_id: uuid.UUID, mood: str) -> str:
    _purge()
    job_id = uuid.uuid4().hex
    _jobs[job_id] = {"user_id": user_id, "created": datetime.now(UTC), "status": "pending", "result": None}
    task = asyncio.create_task(_run(job_id, user_id, mood))
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)
    return job_id


def get_job(user_id: uuid.UUID, job_id: str) -> dict | None:
    _purge()
    job = _jobs.get(job_id)
    if job is None or job["user_id"] != user_id:
        return None
    return job
