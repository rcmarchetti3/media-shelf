"""AI recommendations from the owner's library.

The model never gets the last word on what exists. Candidates come from real
catalogs (TMDB's own recommendations, plus model suggestions that must match a
real search result), and the model only picks from that list and explains why.
That keeps a small local model from recommending things that don't exist.
"""

import random
import re
import time
import uuid

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models.collection_item import CollectionItem
from app.models.recommendation_feedback import RecommendationFeedback
from app.models.user import User
from app.services import upcoming, upcoming_taste
from app.services.external.claude import claude_client
from app.services.external.discogs import discogs_client
from app.services.external.googlebooks import googlebooks_client
from app.services.external.igdb import igdb_client
from app.services.external.ollama import ollama_client
from app.services.external.rawg import rawg_client
from app.services.external.tmdb import tmdb_client
from app.services.plays import WANT_STATUSES
from app.services.taste import LABELS, taste_profile
from app.services.tmdb_genres import catalog_type
from app.services.taste import creator as _creator  # noqa: F401  (re-exported; Turntable uses it)

TMDB_SEEDS_PER_TYPE = 3
TMDB_RECS_PER_SEED = 4
UPCOMING_CANDIDATES = 6
# Room for the coming-soon titles on top of the 40 from everywhere else
MAX_CANDIDATES = 40 + UPCOMING_CANDIDATES
MAX_PICKS = 10
# Most recent feedback titles put in prompts; older ones still filter, just silently
FEEDBACK_IN_PROMPT = 20

SUGGESTABLE_TYPES = ["vinyl", "book", "game", "audiobook"]


def llm():
    """The configured model provider; both expose is_configured and chat_json()."""
    return claude_client if settings.AI_PROVIDER == "claude" else ollama_client


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()


# Summary line labels; a "reason" that starts with one was copied, not written
_SUMMARY_LABELS = re.compile(
    r"^\s*(Loved|Also in the collection|Didn't finish|Letting go|Wants|Genres|Styles|Decades|Most-owned \w+):",
    re.IGNORECASE,
)


RANK_SYSTEM_PROMPT = (
    "You pick recommendations for a collector from a numbered candidate list. "
    "Only use candidate numbers from the list. Each reason is one short, complete "
    "sentence in your own words saying why they'd enjoy it, naming a title they own "
    "and enjoyed (from Loved or Also in the collection) that it resembles, e.g. "
    "\"A tense tech-paranoia thriller in the vein of Mr. Robot.\" Never copy lines "
    "from the collection summary, and never cite titles under Wants, Didn't finish or "
    "Letting go (records they're getting rid of)."
)


def clean_reason(text: str) -> str:
    """Plain text; empty if the model echoed a summary line instead of a sentence."""
    # Small models like *italic* titles; the UI shows plain text
    text = (text or "").replace("*", "").strip()
    return "" if _SUMMARY_LABELS.match(text) else text


def collection_text(profile: dict[str, str]) -> str:
    """Every media type's summary, for the ranking step."""
    return "\n\n".join(profile.values())


def pick_seeds(
    items: list[CollectionItem], media_type: str, rng: random.Random, n: int = TMDB_SEEDS_PER_TYPE
) -> list[CollectionItem]:
    """A few owned, not-dropped titles with a TMDB id, different each run."""
    eligible = [
        i for i in items
        if i.media_type == media_type
        and i.status not in WANT_STATUSES
        and i.status != "dropped"
        and (i.metadata_ or {}).get("tmdb_id")
    ]
    return rng.sample(eligible, min(n, len(eligible)))


def _feedback_text(feedback: list[RecommendationFeedback]) -> str:
    """Prompt section for past picks the user waved off (newest first)."""
    passed = [f for f in feedback if f.kind == "not_interested"][:FEEDBACK_IN_PROMPT]
    if not passed:
        return ""
    lines = "\n".join(f"- [{f.media_type}] {f.title}" for f in passed)
    return f"\n\nThey passed on these earlier recommendations; lean away from close matches:\n{lines}"


def _candidate_line(n: int, c: dict) -> str:
    line = f"{n}. [{c['media_type']}] {c['title']}"
    if c.get("year"):
        line += f" ({c['year']})"
    if c.get("because"):
        line += f" — similar to {c['because']}"
    if c.get("upcoming"):
        when = upcoming.when_text(c["upcoming"])
        line += f" — {when}; {', '.join((c['metadata'].get('genres') or [])[:3])}"
    return line


async def _search_one(media_type: str, title: str, creator: str) -> dict | None:
    """First real catalog hit whose title matches the suggestion, else None."""
    query = f"{title} {creator}".strip()
    try:
        if media_type == "vinyl" and discogs_client.is_configured:
            data = await discogs_client.search(query)
        elif media_type in ("book", "audiobook") and googlebooks_client.is_configured:
            data = await googlebooks_client.search(query)
        elif media_type == "game" and igdb_client.is_configured:
            data = await igdb_client.search(title)
        elif media_type == "game" and rawg_client.is_configured:
            data = await rawg_client.search(title)
        else:
            return None
    except (httpx.HTTPError, KeyError):
        return None

    wanted = _norm(title)
    for result in data.get("results", [])[:5]:
        # Discogs titles are "Artist - Album"; a substring match covers both shapes
        if wanted and wanted in _norm(result.get("title", "")):
            return {**result, "media_type": media_type}
    return None


async def _tmdb_candidates(items: list[CollectionItem], rng: random.Random) -> list[dict]:
    if not tmdb_client.is_configured:
        return []
    candidates = []
    for media_type in ("movie", "show"):
        for seed in pick_seeds(items, media_type, rng):
            try:
                recs = await tmdb_client.recommendations(media_type, seed.metadata_["tmdb_id"])
            except httpx.HTTPError:
                continue
            candidates += [{**r, "because": seed.title} for r in recs[:TMDB_RECS_PER_SEED]]
    return candidates


async def _upcoming_candidates(
    db: AsyncSession, user_id: uuid.UUID, items: list[CollectionItem], feedback: list[RecommendationFeedback]
) -> list[dict]:
    """What's coming to their streaming services that best fits the genres they like."""
    user = await db.get(User, user_id)
    keys = upcoming.chosen(user.preferences if user else None)
    if not keys or not upcoming.client.is_configured:
        return []
    entries, _ = await upcoming.coming_soon(keys)
    passed = {(catalog_type(f.media_type), f.external_id) for f in feedback}
    mine = upcoming.personalize(entries, items, passed)
    matched = await upcoming_taste.tailor([e for e in mine if e["item_id"] is None], items)
    best = sorted((e for e in matched if e["match"]), key=lambda e: e["match"]["score"], reverse=True)
    return [upcoming.as_candidate(e) for e in best[:UPCOMING_CANDIDATES]]


def drop_known(
    candidates: list[dict], items: list[CollectionItem], feedback: list[RecommendationFeedback]
) -> list[dict]:
    """Candidates without repeats, anything owned or wanted, or anything waved off."""
    # Waved-off picks are excluded exactly like owned items
    known_ids = {(i.media_type, i.external_id) for i in items if i.external_id}
    known_ids |= {(f.media_type, f.external_id) for f in feedback}
    known_titles = {_norm(i.title) for i in items} | {_norm(f.title) for f in feedback}
    seen, pool = set(), []
    for c in candidates:
        key = (c["media_type"], c["external_id"])
        if key in known_ids or key in seen or _norm(c["title"]) in known_titles:
            continue
        seen.add(key)
        pool.append(c)
    return pool


async def load_library(
    db: AsyncSession, user_id: uuid.UUID
) -> tuple[list[CollectionItem], list[RecommendationFeedback]]:
    """The whole collection, and everything waved off (newest first)."""
    items = (await db.execute(select(CollectionItem).where(CollectionItem.user_id == user_id))).scalars()
    feedback = (
        await db.execute(
            select(RecommendationFeedback)
            .where(RecommendationFeedback.user_id == user_id)
            .order_by(RecommendationFeedback.created_at.desc())
        )
    ).scalars()
    return list(items), list(feedback)


async def catalog_candidates(
    db: AsyncSession, user_id: uuid.UUID, items: list[CollectionItem], feedback: list[RecommendationFeedback],
    rng: random.Random,
) -> list[dict]:
    """Real film and TV titles close to what they own. No model involved.
    What's coming to their streaming services goes first, so a cap can't drop it."""
    return await _upcoming_candidates(db, user_id, items, feedback) + await _tmdb_candidates(items, rng)


SUGGESTIONS_PER_TYPE = 4

# minItems matters: without it an empty list is valid output, and the model
# takes that shortcut. Ollama enforces these bounds while generating.
SUGGEST_SCHEMA = {
    "type": "object",
    "properties": {
        "suggestions": {
            "type": "array",
            "minItems": SUGGESTIONS_PER_TYPE,
            "maxItems": SUGGESTIONS_PER_TYPE,
            "items": {
                "type": "object",
                "properties": {
                    "title": {"type": "string"},
                    "creator": {"type": "string"},
                },
                "required": ["title", "creator"],
            },
        }
    },
    "required": ["suggestions"],
}

SUGGEST_HINTS = {
    "vinyl": "albums on vinyl; title is the album, creator is the artist",
    "book": "books; creator is the author",
    "audiobook": "audiobooks; creator is the author",
    "game": "video games; creator is the developer",
}


def _rank_schema(pool_size: int) -> dict:
    picks = min(MAX_PICKS, pool_size)
    return {
        "type": "object",
        "properties": {
            "picks": {
                "type": "array",
                "minItems": picks,
                "maxItems": picks,
                "items": {
                    "type": "object",
                    "properties": {
                        "candidate": {"type": "integer", "minimum": 0, "maximum": pool_size - 1},
                        "reason": {"type": "string"},
                    },
                    "required": ["candidate", "reason"],
                },
            }
        },
        "required": ["picks"],
    }


async def build_recommendations(
    db: AsyncSession, user_id: uuid.UUID, rng: random.Random | None = None
) -> dict:
    started = time.monotonic()
    rng = rng or random.Random()
    items, feedback = await load_library(db, user_id)
    # A bounded summary of each media type, from the whole collection
    profile = taste_profile(items, rng)
    # The dislikes ride along with the summaries, so both model steps see them
    feedback_text = _feedback_text(feedback)
    llm_stats = []

    # 1. Model suggests music/books/games, one type per call (asked for all at
    #    once, it fills up on the first type), each verified against a real catalog.
    #    These go first so the candidate cap below can't crowd them out.
    candidates, suggested_count = [], 0
    for media_type in (t for t in SUGGESTABLE_TYPES if t in profile):
        summary = profile[media_type]
        # Name what they've already seen or passed on, so suggestions aren't spent on it
        known = [f.title for f in feedback if f.media_type == media_type][:FEEDBACK_IN_PROMPT]
        avoid = f"\nDon't suggest these, they already know them: {'; '.join(known)}." if known else ""
        suggested, stats = await llm().chat_json(
            system=(
                "You recommend media to a collector. Suggest real, well-known titles "
                "that are NOT in their library. Use exact official titles."
            ),
            user=(
                f"Their {LABELS[media_type].lower()} collection:\n{summary}{feedback_text}\n\n"
                f"Suggest {SUGGESTIONS_PER_TYPE} {SUGGEST_HINTS[media_type]}, "
                f"matched to the tastes above.{avoid}"
            ),
            schema=SUGGEST_SCHEMA,
        )
        llm_stats.append({"step": f"suggest:{media_type}", **stats})
        for s in suggested.get("suggestions", []):
            suggested_count += 1
            match = await _search_one(media_type, s["title"], s.get("creator", ""))
            if match:
                candidates.append({**match, "because": None})
    verified_count = len(candidates)

    # 2. Real candidates for film/TV straight from TMDB
    candidates += await catalog_candidates(db, user_id, items, feedback, rng)

    # 3. Drop owned and duplicate candidates
    pool = drop_known(candidates, items, feedback)[:MAX_CANDIDATES]
    if not pool:
        return {"recommendations": [], "stats": {"candidates": 0, "llm": llm_stats}}

    # 4. Model picks the best and explains each pick against the library
    listing = "\n".join(_candidate_line(n, c) for n, c in enumerate(pool))
    ranked, stats = await llm().chat_json(
        system=RANK_SYSTEM_PROMPT,
        user=(
            f"Their collection:\n{collection_text(profile)}{feedback_text}\n\nCandidates:\n{listing}\n\n"
            f"Pick the {MAX_PICKS} best matches, varied across media types."
        ),
        schema=_rank_schema(len(pool)),
    )
    llm_stats.append({"step": "rank", **stats})

    picks, used = [], set()
    for p in ranked.get("picks", []):
        n = p.get("candidate")
        if isinstance(n, int) and 0 <= n < len(pool) and n not in used:
            used.add(n)
            reason = clean_reason(p.get("reason", ""))
            picks.append({**pool[n], "reason": reason})

    return {
        "recommendations": picks,
        "stats": {
            "library_items": len(items),
            "summary_chars": len(collection_text(profile)),
            "suggested": suggested_count,
            "verified": verified_count,
            "candidates": len(pool),
            "llm": llm_stats,
            "total_seconds": round(time.monotonic() - started, 1),
        },
    }
