""""What should I watch?" asks run in the background, like Turntable's: a local
model can take a minute, longer than the proxy and tunnel will hold a request.
The client starts a job, then polls it. Jobs live in memory for JOB_TTL.
"""

import asyncio
import logging
import random
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta

import anthropic
import httpx
from sqlalchemy import select

from app.database import async_session
from app.models.collection_item import CollectionItem
from app.models.recommendation_feedback import RecommendationFeedback
from app.services import watch_picks
from app.services.external.claude import ClaudeRefused
from app.services.external.ollama import OllamaUnavailable
from app.services.external.tmdb import tmdb_client
from app.services.recommendation_store import model_lock
from app.services.recommendations import llm
from app.services.taste import taste_profile
from app.services.watch import (
    KINDS,
    NEW_KEPT,
    Title,
    build_pool,
    build_prompt,
    catalog_type,
    fallback_titles,
    fit_to_budget,
    list_bounds,
    match_result,
    norm,
    pick_schema,
    suggestions,
    validate_list_picks,
)

log = logging.getLogger(__name__)

Search = Callable[[str, str], Awaitable[list[dict]]]

_FROM_LIST = ", so here are a few from your Up Next."
MESSAGES = {
    "offline": "The AI model is offline",
    "busy": "The AI model is busy right now",
    "failed": "The AI model didn't come up with anything",
    "no_tmdb": "Finding something new needs TMDB set up on the server",
}
UNCONFIGURED = "Here are a few from your Up Next."
NOTHING_LINED_UP = "Nothing on your Up Next to pick from yet. Try Something new."
NO_NEW_FOUND = "Couldn't find anything new that fit, so these are all from your list."
FEEDBACK_IN_PROMPT = 20
JOB_TTL = timedelta(minutes=10)
# Suggest-and-check takes longer than Turntable's pick-from-a-list
ASK_TIMEOUT_SECONDS = 180

_jobs: dict[str, dict] = {}
_tasks: set[asyncio.Task] = set()


def _fallback(pool: list[Title], rng: random.Random, reason: str | None) -> dict:
    titles = fallback_titles(pool, rng)
    if reason is None:
        message = UNCONFIGURED if titles else NOTHING_LINED_UP
    else:
        message = MESSAGES[reason] + (_FROM_LIST if titles else ". Try again in a bit.")
    return {
        "picks": [{"source": "list", "title": t, "reason": None} for t in titles],
        "fallback": True,
        "message": message,
    }


async def _verify(
    wanted: list[dict],
    search: Search,
    avoid_keys: set[tuple[str, str]],
    avoid_titles: set[tuple[str, str]],
    keep: int,
) -> list[dict]:
    """Suggestions that are real TMDB titles they don't already have, in order."""
    found, seen = [], set()
    for s in wanted:
        if (s["media_type"], norm(s["title"])) in avoid_titles:
            continue
        try:
            results = await search(s["media_type"], s["title"])
        except (httpx.HTTPError, KeyError):
            continue
        match = match_result(s, results)
        if match is None:
            continue
        key = (s["media_type"], str(match.get("external_id", "")))
        if not key[1] or key in avoid_keys or key in seen or (s["media_type"], norm(match["title"])) in avoid_titles:
            continue
        seen.add(key)
        found.append({"source": "new", "result": match, "reason": s["reason"]})
        if len(found) == keep:
            break
    return found


async def choose(
    prompt: str,
    kind: str,
    source: str,
    pool: list[Title],
    *,
    client,
    lock: asyncio.Lock,
    now: datetime,
    rng: random.Random,
    taste: str = "",
    avoid_keys: set[tuple[str, str]] | None = None,
    avoid_titles: set[tuple[str, str]] | None = None,
    search: Search | None = None,
    timeout: float = ASK_TIMEOUT_SECONDS,
) -> dict:
    avoid_keys, avoid_titles = avoid_keys or set(), avoid_titles or set()
    if source != "mine" and search is None:
        if source == "new":
            return _fallback(pool, rng, "no_tmdb")
        source = "mine"
    if source == "both" and not pool:
        source = "new"
    if source == "mine" and not pool:
        return {"picks": [], "fallback": False, "message": NOTHING_LINED_UP}
    if not client.is_configured:
        return _fallback(pool, rng, None)
    if lock.locked():
        # Don't queue behind a recommendations refresh that may take minutes
        return _fallback(pool, rng, "busy")

    fitted = fit_to_budget(pool, now) if source != "new" else []

    async def ask_model():
        async with lock:
            system, user = build_prompt(prompt, kind, source, fitted, taste, now)
            return await client.chat_json(system, user, pick_schema(source, len(fitted), kind))

    try:
        raw, _ = await asyncio.wait_for(ask_model(), timeout)
    except (TimeoutError, OllamaUnavailable, ClaudeRefused, httpx.HTTPError, anthropic.APIError):
        return _fallback(pool, rng, "offline")
    except (ValueError, KeyError, TypeError):
        return _fallback(pool, rng, "failed")
    if not isinstance(raw, dict):
        return _fallback(pool, rng, "failed")

    picks: list[dict] = []
    if source != "new":
        limit = list_bounds(source, len(fitted))[1]
        picks += [{"source": "list", "title": t, "reason": r} for t, r in validate_list_picks(raw, fitted, limit)]
    new_wanted = suggestions(raw, kind) if source != "mine" else []
    if new_wanted and search is not None:
        picks += await _verify(new_wanted, search, avoid_keys, avoid_titles, NEW_KEPT[source])

    if not picks:
        return _fallback(pool, rng, "failed")
    found_new = any(p["source"] == "new" for p in picks)
    return {
        "picks": picks,
        "fallback": False,
        "message": NO_NEW_FOUND if source == "both" and not found_new else None,
    }


async def tmdb_search(media_type: str, title: str) -> list[dict]:
    data = await (tmdb_client.search_shows(title) if media_type == "show" else tmdb_client.search_movies(title))
    return data.get("results", [])


def taste_text(items: list[CollectionItem], feedback: list[RecommendationFeedback], kind: str, rng) -> str:
    """The watch-type summaries from For You's taste profile, plus what they passed on."""
    types = KINDS[kind]
    profile = taste_profile([i for i in items if i.media_type in types], rng)
    text = "\n\n".join(profile[t] for t in types if t in profile)
    passed = [f.title for f in feedback if f.kind == "not_interested" and f.media_type in types]
    if passed:
        text += "\n\nPassed on: " + "; ".join(passed[:FEEDBACK_IN_PROMPT])
    return text


def avoid_sets(
    items: list[CollectionItem], feedback: list[RecommendationFeedback]
) -> tuple[set[tuple[str, str]], set[tuple[str, str]]]:
    """Catalog keys and titles of everything they have, want or waved off."""
    watchable = KINDS["any"]
    keys = {(catalog_type(i.media_type), i.external_id) for i in items if i.media_type in watchable and i.external_id}
    keys |= {(catalog_type(f.media_type), f.external_id) for f in feedback if f.media_type in watchable}
    titles = {(catalog_type(i.media_type), norm(i.title)) for i in items if i.media_type in watchable}
    titles |= {(catalog_type(f.media_type), norm(f.title)) for f in feedback if f.media_type in watchable}
    return keys, titles


def _purge() -> None:
    cutoff = datetime.now(UTC) - JOB_TTL
    for job_id in [j for j, job in _jobs.items() if job["created"] < cutoff]:
        del _jobs[job_id]


async def _run(job_id: str, user_id: uuid.UUID, prompt: str, kind: str, source: str) -> None:
    job = _jobs[job_id]
    rng = random.Random()
    try:
        async with async_session() as db:
            items = list(
                (await db.execute(select(CollectionItem).where(CollectionItem.user_id == user_id))).scalars()
            )
            feedback = list(
                (
                    await db.execute(
                        select(RecommendationFeedback)
                        .where(RecommendationFeedback.user_id == user_id)
                        .order_by(RecommendationFeedback.created_at.desc())
                    )
                ).scalars()
            )
        keys, titles = avoid_sets(items, feedback)
        result = await choose(
            prompt,
            kind,
            source,
            build_pool(items, kind, rng),
            client=llm(),
            lock=model_lock,
            now=datetime.now(UTC),
            rng=rng,
            taste=taste_text(items, feedback, kind, rng),
            avoid_keys=keys,
            avoid_titles=titles,
            search=tmdb_search if tmdb_client.is_configured else None,
        )
        job["result"] = result
        job["status"] = "done"
    except Exception:
        log.exception("Watch ask failed")
        job["status"] = "failed"
        return
    try:
        async with async_session() as db:
            await watch_picks.save(db, user_id, result, prompt, kind, source, datetime.now(UTC))
    except Exception:
        log.exception("Couldn't save watch picks")


def start_job(user_id: uuid.UUID, prompt: str, kind: str, source: str) -> str:
    _purge()
    job_id = uuid.uuid4().hex
    _jobs[job_id] = {"user_id": user_id, "created": datetime.now(UTC), "status": "pending", "result": None}
    task = asyncio.create_task(_run(job_id, user_id, prompt, kind, source))
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)
    return job_id


def get_job(user_id: uuid.UUID, job_id: str) -> dict | None:
    _purge()
    job = _jobs.get(job_id)
    if job is None or job["user_id"] != user_id:
        return None
    return job
