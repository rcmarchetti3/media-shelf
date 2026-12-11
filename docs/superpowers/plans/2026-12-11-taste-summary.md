# Taste Summary Recommendations Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** For You builds from a bounded per-type summary of the whole collection, with rotating examples and TMDB seeds, and movies/shows/documentaries carry TMDB genre names.

**Architecture:** New pure module `app/services/taste.py` turns items into per-type summary text. `build_recommendations` swaps the top-6 profile for those summaries and picks random TMDB seeds. New `app/services/tmdb_genres.py` fetches genre names; used by `create_item` and by a one-off backfill module.

**Tech Stack:** FastAPI, SQLAlchemy async, pytest (in Docker via `scripts/test-backend.sh`).

**Spec:** `docs/superpowers/specs/2026-12-11-taste-summary-recommendations-design.md`

## Global Constraints

- Owned = status not in `WANT_STATUSES` (`app.services.plays`); null status = owned. `dropped` is owned-but-disliked.
- Per-type summary ≤ 1,500 chars; caps: 8 genres, 8 styles, 5 decades, 8 creators (owned ≥ 2), 10 loved (rating ≥ 4), 6 examples, 5 dropped, 5 wants.
- Randomness is injected (`random.Random`) so tests are deterministic.
- TMDB lookups never block or fail an add.

## Review Focus

1. **Type with no metadata at all** (books: authors only) → summary still has counts, creators, loved, examples; no empty "Genres:" line. (Task 1 test)
2. **Legacy `genre` string ("Drama, Sci-Fi")** and `genres` list both counted. (Task 1 test)
3. **Huge collection (3,000 items)** → each summary ≤ 1,500 chars. (Task 1 test)
4. **TMDB down or item without `tmdb_id`** during add → item saved, no genres, no error. (Task 2 test)
5. **Type with fewer than 3 owned movies/shows with `tmdb_id`** → seeds = what exists, no crash. (Task 3 test)

---

### Task 1: Taste summaries

**Files:** Create `backend/app/services/taste.py`; Test `backend/tests/test_taste.py`

**Interfaces:**
- Produces: `MAX_SUMMARY_CHARS = 1500`; `def summarize_type(media_type: str, items: list[CollectionItem], rng: random.Random) -> str`; `def taste_profile(items: list[CollectionItem], rng: random.Random) -> dict[str, str]` (keys = media types present, values = summaries); `def item_genres(item) -> list[str]`; `def item_decade(item) -> str | None` ("1990s").

- [ ] **Step 1: Failing tests** in `test_taste.py`:
  - `test_counts_owned_and_wanted`: 3 owned vinyl (status owned/None/dropped) + 1 wishlist → first line `"Vinyl: 3 owned, 1 wanted."`
  - `test_genres_from_list_and_legacy_string`: `metadata={"genres": ["Drama"]}` and `{"genre": "Drama, Sci-Fi"}` → line `"Genres: Drama (2), Sci-Fi (1)"`.
  - `test_vinyl_styles_line`: styles counted on a `Styles:` line.
  - `test_decades`: `year: 1994`, `release_date: "1999-03-31"`, `first_air_date: "2008-01-20"` → `"Decades: 1990s (2), 2000s (1)"`.
  - `test_creators_need_two`: artist "Eminem" ×2, "Nas" ×1 → `"Most-owned artists: Eminem (2)"` and no "Nas".
  - `test_loved_and_dropped_and_wants`: rating 5 → `"Loved: X ★5"`; status dropped → `"Didn't finish: Y"`; wishlist → `"Wants: Z"`; wishlist items never in Loved/examples/genre counts.
  - `test_no_empty_lines_for_missing_data`: books with only authors → no `"Genres:"` and no `"Decades:"` lines.
  - `test_examples_rotate`: 30 unrated owned → `Also in the collection:` line differs between `Random(1)` and `Random(2)`, has 6 titles, none loved.
  - `test_summary_bounded`: 3,000 items with long titles → `len(summary) <= 1500`.
  - `test_taste_profile_keys`: vinyl + book items → keys `{"vinyl", "book"}`.
- [ ] **Step 2:** `scripts/test-backend.sh tests/test_taste.py` → FAIL (import error).
- [ ] **Step 3:** Implement. Labels: Vinyl/Books/Audiobooks/Movies/TV shows/Documentaries/Games; creator noun: artists/authors/developers/directors. Order of lines as in the spec. Enforce the char cap by trimming the examples, then the loved list, then hard-truncating.
- [ ] **Step 4:** `scripts/test-backend.sh` → all pass.
- [ ] **Step 5:** Commit `"Summarize each media type's whole collection for recommendations"`.

### Task 2: TMDB genres on add, plus backfill

**Files:** Create `backend/app/services/tmdb_genres.py`, `backend/app/scripts/__init__.py`, `backend/app/scripts/backfill_tmdb_genres.py`; Modify `backend/app/api/v1/collection/service.py` (`create_item`); Test `backend/tests/test_tmdb_genres.py`

**Interfaces:**
- Produces: `TMDB_TYPES = {"movie": "movie", "documentary": "movie", "show": "show"}`; `def needs_genres(media_type: str, metadata: dict) -> bool` (TMDB type, has `tmdb_id`, no non-empty `genres`); `async def fetch_genres(media_type: str, tmdb_id, client=tmdb_client) -> list[str] | None` (None on any `httpx.HTTPError` or unconfigured client); backfill: `python -m app.scripts.backfill_tmdb_genres` prints `updated N, skipped M, failed K`.

- [ ] **Step 1: Failing tests:** `needs_genres` true/false cases (movie with id/no genres → True; with genres → False; no tmdb_id → False; vinyl → False); `fetch_genres("documentary", 5, client=Fake)` calls `get_movie("5")`, `"show"` calls `get_show`; Fake raising `httpx.ConnectError` → `None`; unconfigured → `None` without calling.
- [ ] **Step 2:** Run → FAIL.
- [ ] **Step 3:** Implement; in `create_item`, before building the item: `if needs_genres(...)`: `genres = await fetch_genres(...)`; set on a copy of metadata when truthy. Backfill selects movie/show/documentary items needing genres (all users), fetches sequentially (client throttles), updates `metadata` with a new dict (JSONB change detection), commits once.
- [ ] **Step 4:** `scripts/test-backend.sh` → all pass.
- [ ] **Step 5:** Dev stack (`up`, `seed`): run backfill in the api container; expect `updated` ≈ 160, then count movie/show/documentary with `genres` ≈ all with `tmdb_id`. Run again → `updated 0`.
- [ ] **Step 6:** Commit `"Fill TMDB genre names for movies and shows"`.

### Task 3: Use summaries and rotating seeds in recommendations

**Files:** Modify `backend/app/services/recommendations.py`; Test `backend/tests/test_recommendation_prompts.py`

**Interfaces:**
- Consumes: `taste_profile`, `summarize_type` (Task 1); `WANT_STATUSES`.
- Produces: `def pick_seeds(items, media_type: str, rng, n: int = TMDB_SEEDS_PER_TYPE) -> list[CollectionItem]` (owned, not dropped, has `tmdb_id`); `def collection_text(profile: dict[str, str]) -> str` (summaries joined by blank lines). `build_recommendations(db, user_id, rng: random.Random | None = None)`.
- Removes `build_profile`, `_profile_text`, `_score`, `STATUS_WEIGHT`, `PROFILE_PER_TYPE` (unused elsewhere).

- [ ] **Step 1: Failing tests:** `pick_seeds` excludes wishlist, dropped, and items without `tmdb_id`; returns ≤ n; with 2 eligible returns 2; differs across seeds for 20 eligible. `collection_text({"vinyl": "A", "book": "B"}) == "A\n\nB"`.
- [ ] **Step 2:** Run → FAIL.
- [ ] **Step 3:** Implement. Suggest step for type T: user text `"Their {label} collection:\n{summary}{feedback}\n\nSuggest …"`, only for `SUGGESTABLE_TYPES` that have owned items. Rank step: `"Their collection:\n{collection_text}{feedback}\n\nCandidates: …"`. System prompts unchanged apart from "favorites" → "collection". TMDB step uses `pick_seeds`. Stats: replace `profile_items` with `summary_chars`.
- [ ] **Step 4:** `scripts/test-backend.sh` → all pass.
- [ ] **Step 5:** Dev stack: print the vinyl summary and rank-step text for `rich`; run one refresh via `refresh_user`; expect 10 picks, `last_error` None, total time noted.
- [ ] **Step 6:** Commit `"Build For You from whole-collection summaries with rotating seeds"`.
