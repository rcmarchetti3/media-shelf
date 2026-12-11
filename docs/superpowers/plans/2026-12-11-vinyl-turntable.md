# Turntable Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A Turntable page where Rich asks for vinyl by mood and gets 3–5 picks from records he owns (favouring ones not played lately), plus one-tap play logging and play history.

**Architecture:** New `play_logs` table and `plays` API. A pure picking module (`app/services/turntable.py`) builds the prompt from every owned vinyl record, validates the model's picks, and produces rotation-only fallback picks. An in-process job store runs asks in the background (start-then-poll, like recommendations). React page `/turntable` plus additions to the item detail page.

**Tech Stack:** FastAPI, SQLAlchemy 2 async, Alembic, Postgres 16, pytest (new); React 19 + Vite + Tailwind 4, sonner toasts.

**Spec:** `docs/superpowers/specs/2026-12-11-vinyl-turntable-design.md`

## Global Constraints

- Only **owned** vinyl: `media_type == "vinyl"` and `status` not in `("want_to_watch", "want_to_play", "wishlist")` (same list as `frontend/src/lib/statuses.ts` `WANT_STATUSES`); `status IS NULL` counts as owned.
- Picks: 3–5 per ask (fewer only if fewer owned records exist). The model may only choose by index from the list it was given.
- Mood: optional, ≤ 200 chars after strip; blank = "surprise me".
- Model provider: `llm()` from `app.services.recommendations` (`chat_json(system, user, schema) -> (dict, stats)`). Ollama runs with `num_ctx: 8192`.
- Asks never hold a request open: `POST` returns 202 + `job_id`; client polls every 2 s.
- Never error to the user when the model is offline, unconfigured, busy or returns junk: return fallback picks with `fallback: true` and a plain message.
- UI: follow CLAUDE.md design-system rules: items on a shelf (`ShelfGrid`/`ShelfItem`), never in cards; Bitter headings; brass `primary` the only accent; no emoji; don't reuse status glyphs ✓ ▶ ● ♡ ✕ as decoration. Read `docs/design-system/` README before UI tasks.
- Nav label **Turntable**, path `/turntable`.
- Undo toast lasts 10 s.

## Review Focus

1. **Blank or whitespace mood** → treated as "surprise me", not a 422. (Task 3 test)
2. **No owned vinyl** (or only wishlist vinyl) → ask finishes with empty picks and message "No records on your shelf yet.", no model call. (Task 4 test)
3. **Model returns duplicate / out-of-range / zero valid indexes** → keep valid unique ones; zero valid → fallback. (Task 3 test)
4. **Logging a wishlist, non-vinyl, or another user's item** → 422 / 422 / 404. (Task 2 curl checks)
5. **Model busy with a recommendations refresh** → ask returns fallback immediately with "busy" message, and Recommendations page does **not** start showing "refreshing". (Task 4 test)

---

### Task 1: Test harness, PlayLog model, migration, dev stack

**Files:**
- Create: `backend/requirements-dev.txt` (`pytest>=8`)
- Create: `backend/pytest.ini` (`[pytest]` / `testpaths = tests` / `pythonpath = .`)
- Create: `backend/tests/__init__.py`, `backend/tests/test_smoke.py`
- Create: `scripts/test-backend.sh`
- Create: `scripts/dev-stack.sh`
- Create: `backend/app/models/play_log.py`
- Modify: `backend/app/models/__init__.py` (export `PlayLog`)
- Create: `backend/alembic/versions/d5e6f7a8b9c0_add_play_logs_table.py` (`down_revision = "c4d5e6f7a8b9"`)

**Interfaces:**
- Produces: `PlayLog` with `id: UUID`, `user_id: UUID` (FK users, CASCADE, index), `item_id: UUID` (FK collection_items, CASCADE), `played_at: datetime` (timestamptz, `server_default=func.now()`). Indexes `ix_play_logs_user_played (user_id, played_at)` and `ix_play_logs_item_played (item_id, played_at)`.
- Produces: `scripts/test-backend.sh` runs backend pytest; `scripts/dev-stack.sh up|down|seed` runs a throwaway stack (later tasks verify against it on http://localhost:8094).

- [ ] **Step 1:** Write `tests/test_smoke.py`: `def test_play_log_table_name(): from app.models import PlayLog; assert PlayLog.__tablename__ == "play_logs"`.
- [ ] **Step 2:** Write `scripts/test-backend.sh`. This server has no `python3-venv`, so tests run in Docker: build image `mediashelf-api-test` from an inline Dockerfile (`FROM python:3.12-slim`, `WORKDIR /app`, copy and `pip install` `requirements.txt` + `requirements-dev.txt`), then `docker run --rm -v "$REPO/backend:/app" mediashelf-api-test python -m pytest -q "$@"`.
- [ ] **Step 3:** Run `scripts/test-backend.sh`. Expected: FAIL, `ImportError: cannot import name 'PlayLog'`.
- [ ] **Step 4:** Implement the model (style of `recommendation_feedback.py`) and the migration (style of `c4d5e6f7a8b9_…`; `downgrade` drops the table).
- [ ] **Step 5:** Run `scripts/test-backend.sh`. Expected: `1 passed`.
- [ ] **Step 6:** Write `scripts/dev-stack.sh`:
  - `up`: copies `~/docker/media-shelf/.env` to the repo root if absent (gitignored), then `COMPOSE_PROJECT_NAME=mediashelf-turntable WEB_PORT=8094 docker compose up -d --build`. The project name gives it its own volume; the Cloudflare tunnel is not in compose, so nothing public points at it.
  - `seed`: `pg_dump --clean --if-exists` from the prod `db` container (`docker compose -p media-shelf exec -T db …`, run from `~/docker/media-shelf`), piped into the dev `db` with `psql`, then `docker compose -p mediashelf-turntable restart api` so migrations run on the copy. **Read-only on prod.**
  - `down`: `docker compose -p mediashelf-turntable down -v`.
- [ ] **Step 7:** Run `scripts/dev-stack.sh up && scripts/dev-stack.sh seed`, then `docker compose -p mediashelf-turntable exec db psql -U mediashelf -d mediashelf -c '\d play_logs'`. Expected: table with both indexes; `select version_num from alembic_version` → `d5e6f7a8b9c0`.
- [ ] **Step 8:** Commit: `git add backend scripts && git commit -m "Add play_logs table, backend test harness, throwaway dev stack"`

### Task 2: Plays API, owned-records list, play stats on items

**Files:**
- Create: `backend/app/services/plays.py`
- Create: `backend/app/api/v1/plays/__init__.py`, `backend/app/api/v1/plays/router.py`
- Create: `backend/app/api/v1/turntable/__init__.py`, `backend/app/api/v1/turntable/router.py` (records endpoint now; ask endpoints in Task 4)
- Modify: `backend/app/api/v1/router.py` (prefixes `/plays`, `/turntable`)
- Modify: `backend/app/schemas/collection.py` (`CollectionItemResponse` gains `last_played_at: datetime | None = None`, `play_count: int = 0`)
- Modify: `backend/app/api/v1/collection/router.py` `get_collection_item` (fills the two fields for vinyl)
- Test: `backend/tests/test_plays.py`

**Interfaces:**
- Produces in `app/services/plays.py`:
  - `WANT_STATUSES: tuple[str, ...] = ("want_to_watch", "want_to_play", "wishlist")`
  - `def is_owned_vinyl(item: CollectionItem) -> bool`
  - `async def owned_vinyl_with_last_played(db, user_id) -> list[tuple[CollectionItem, datetime | None]]`: one query, `LEFT JOIN` on `max(played_at)` per item.
  - `async def play_stats(db, item_id) -> tuple[datetime | None, int]`
- Produces HTTP:
  - `POST /api/v1/plays` body `{"item_id": UUID}` → 201 `PlayResponse {id, item_id, played_at, title, artist, image_url}`; 404 if not the user's item; 422 `"Only records on your shelf can be logged."` if not owned vinyl.
  - `DELETE /api/v1/plays/{id}` → 204; 404 if not the user's.
  - `GET /api/v1/plays?limit=20` (1–100) → `list[PlayResponse]`, newest first.
  - `GET /api/v1/turntable/records` → `list[{id, title, artist, image_url, last_played_at}]`, all owned vinyl sorted by artist then title.
- `artist` = `_creator(item)` from `app.services.recommendations` (reuse; don't duplicate).

- [ ] **Step 1:** Write tests for `is_owned_vinyl` using unsaved `CollectionItem(...)` instances: `test_owned_when_status_none` (vinyl, `status=None` → True), `test_owned_when_status_owned` (True), `test_wishlist_not_owned` (`"wishlist"` → False), `test_book_not_owned_vinyl` (`media_type="book", status="owned"` → False).
- [ ] **Step 2:** Run `scripts/test-backend.sh tests/test_plays.py`. Expected: FAIL, import error.
- [ ] **Step 3:** Implement `app/services/plays.py`, both routers, schema fields, and detail-endpoint fill-in (build the response with `CollectionItemResponse.model_validate(item).model_copy(update=…)`).
- [ ] **Step 4:** Run `scripts/test-backend.sh`. Expected: all pass.
- [ ] **Step 5:** Rebuild the dev stack (`scripts/dev-stack.sh up`), get a token (`POST /api/v1/auth/login` on :8094 with Rich's account), and with curl check:
  - `POST /plays` on an owned vinyl → 201; `GET /plays` lists it first; `GET /collection/{id}` shows `play_count: 1` and `last_played_at` set.
  - `POST /plays` on a wishlist vinyl and on a book → 422; on a random UUID → 404.
  - `DELETE /plays/{id}` → 204, then `play_count: 0`.
  - `GET /turntable/records` count equals `select count(*) … where media_type='vinyl' and (status is null or status not in (…want statuses…))` on the dev DB.
- [ ] **Step 6:** Commit: `git commit -am "Add play logging API and owned-records list"` (plus `git add` for the new files).

### Task 3: Picking logic (pure functions)

**Files:**
- Create: `backend/app/services/turntable.py`
- Test: `backend/tests/test_turntable.py`

**Interfaces:**
- Consumes: `_creator` (recommendations), `PlayLog`/plays service types only via plain data.
- Produces (all pure; `now` and `rng` injected for tests):
  - `@dataclass(frozen=True) class Record: id: UUID; title: str; artist: str; year: int | None; genres: list[str]; styles: list[str]; tags: list[str]; rating: int | None; is_favorite: bool; last_played_at: datetime | None`
  - `def record_from_item(item: CollectionItem, last_played_at: datetime | None) -> Record`: tolerant of missing or odd metadata (`year` 0 or absent → None; missing lists → []).
  - `def normalize_mood(mood: str | None) -> str`: strip, collapse whitespace; `""` means surprise me.
  - `def record_line(n: int, r: Record, now: datetime) -> str`, e.g. `12. Miles Davis – Kind of Blue (1959) · Jazz; Modal · tags: late-night · ★5 · fav · last played 94 days ago`. Omit empty parts; `never played`; `played today` for 0 days.
  - `PROMPT_CHAR_BUDGET = 22000` (~5.5k tokens, which leaves room in 8192 for system text and the answer)
  - `def fit_to_budget(records: list[Record], now: datetime, budget: int = PROMPT_CHAR_BUDGET) -> list[Record]`: if the joined lines exceed the budget, drop the **most recently played** first (never-played are kept longest); keep the input order otherwise.
  - `MIN_PICKS, MAX_PICKS = 3, 5`
  - `def pick_schema(pool_size: int) -> dict`: like `_rank_schema`: `picks` array with `minItems = min(MIN_PICKS, pool_size)`, `maxItems = min(MAX_PICKS, pool_size)`, each `{record: int 0..pool_size-1, reason: string}`.
  - `def build_prompt(mood: str, records: list[Record], now: datetime) -> tuple[str, str]` → `(system, user)`. System says: pick 3–5 from the numbered list only; balance mood fit with rotation (prefer records not played recently unless the mood clearly calls for one); one short sentence per reason; no markdown. User contains the mood (or "No particular mood: surprise me, favouring records that haven't been played in a while.") and the numbered list.
  - `def validate_picks(raw: dict, pool: list[Record]) -> list[tuple[Record, str]]`: keep in-range, unique indexes, cap at `MAX_PICKS`, strip `*` from reasons.
  - `FALLBACK_COUNT = 5`; `def fallback_picks(records: list[Record], rng: random.Random) -> list[Record]`: sort never-played first, then oldest `last_played_at`; `rng.sample` `FALLBACK_COUNT` from the first `max(20, FALLBACK_COUNT)`, or all if fewer.

- [ ] **Step 1:** Write the failing tests (fixed `NOW = datetime(2026, 12, 11, tzinfo=UTC)`):
  - `test_record_line_full`: the example line above for a record played 94 days before `NOW`.
  - `test_record_line_sparse`: no year/genres/styles/tags/rating → `"3. Unknown Artist – Demo · never played"` (artist `"Unknown Artist"` when `_creator` is empty).
  - `test_record_from_item_tolerates_bad_metadata`: `metadata_={"year": 0, "genres": None}` → `year is None`, `genres == []`.
  - `test_normalize_mood_blank`: `normalize_mood("   ") == ""`, `normalize_mood(None) == ""`, `normalize_mood("  rainy\n sunday ") == "rainy sunday"`.
  - `test_fit_to_budget_drops_recent_first`: 3 records (never, 200 days, 1 day) with a budget that fits exactly two lines → result omits the 1-day one and keeps the input order.
  - `test_pick_schema_small_pool`: `pick_schema(2)` → minItems 2, maxItems 2, record max 1.
  - `test_validate_picks_filters`: raw picks `[0, 0, 7, 2, -1]` on a pool of 3 → records `[0, 2]`; reason `"*Kind of Blue* fits"` → `"Kind of Blue fits"`.
  - `test_validate_picks_empty`: `{"picks": []}` and `{}` → `[]`.
  - `test_fallback_prefers_unplayed`: 30 records, 5 never played → with `random.Random(1)`, 5 results, all from the 20 least recently played, no duplicates.
  - `test_build_prompt_surprise_me`: `build_prompt("", …)` user text contains `"surprise me"` and line `"0. "`.
- [ ] **Step 2:** Run `scripts/test-backend.sh tests/test_turntable.py`. Expected: FAIL, import error.
- [ ] **Step 3:** Implement `app/services/turntable.py` to the interfaces above.
- [ ] **Step 4:** Run `scripts/test-backend.sh`. Expected: all pass.
- [ ] **Step 5:** Commit: `git add backend && git commit -m "Add Turntable picking logic"`

### Task 4: Ask jobs, endpoints, shared model lock

**Files:**
- Create: `backend/app/services/turntable_jobs.py`
- Modify: `backend/app/services/recommendation_store.py` (separate "refreshing" flag from the lock; export the lock as `model_lock`)
- Modify: `backend/app/api/v1/turntable/router.py` (ask endpoints)
- Test: `backend/tests/test_turntable_jobs.py`

**Interfaces:**
- Consumes: Task 3 functions; `owned_vinyl_with_last_played` (Task 2); `llm()`.
- Modifies `recommendation_store`: `model_lock = asyncio.Lock()` (renamed from `_lock`); module flag `_refreshing: bool` set True/False around `refresh_user`'s body (`try/finally`); `is_refreshing()` returns `_refreshing`.
- Produces in `turntable_jobs.py`:
  - `MESSAGES = {"offline": "The AI model is offline, so here are some you haven't played in a while.", "busy": "The AI model is busy right now, so here are some you haven't played in a while.", "unconfigured": "Here are some you haven't played in a while.", "failed": "The AI model didn't come up with anything, so here are some you haven't played in a while.", "empty": "No records on your shelf yet."}`
  - `async def choose(mood: str, records: list[Record], *, client, lock: asyncio.Lock, now: datetime, rng: random.Random) -> dict`: returns `{"picks": [{"record": Record, "reason": str | None}], "fallback": bool, "message": str | None}`.
    - no records → empty, `fallback=False`, `MESSAGES["empty"]`, no model call;
    - `not client.is_configured` → fallback `"unconfigured"`;
    - `lock.locked()` → fallback `"busy"` (don't wait);
    - else `async with lock:` call `client.chat_json(*build_prompt(...), pick_schema(len(pool)))` on `pool = fit_to_budget(records, now)`; `OllamaUnavailable`/`httpx.HTTPError`/`anthropic.APIError`/`ClaudeRefused` → fallback `"offline"`; zero valid picks → fallback `"failed"`.
  - Job store: `JOB_TTL = timedelta(minutes=10)`; `def start_job(user_id, mood) -> str` (creates the task, keeps a reference so it isn't garbage-collected, purges expired jobs); `def get_job(user_id, job_id) -> dict | None` (None if missing, expired, or another user's). Job dict: `{"status": "pending"|"done"|"failed", "result": … }`. An unexpected exception → `"failed"` and logged.
- Produces HTTP:
  - `POST /api/v1/turntable/ask` body `{"mood": str | None}` (`max_length=200`) → 202 `{"job_id": str}`.
  - `GET /api/v1/turntable/ask/{job_id}` → `{"status", "picks": [{"item": {id, title, artist, image_url, last_played_at}, "reason"}], "fallback", "message"}`; 404 if `get_job` returns None.

- [ ] **Step 1:** Write the failing tests with a `FakeClient` (`is_configured`, async `chat_json` returning a canned dict or raising) and `asyncio.run(...)` (no pytest-asyncio):
  - `test_choose_uses_model_picks`: fake returns picks `[1, 0]` → two picks in that order with reasons, `fallback False`.
  - `test_choose_offline_falls_back`: fake raises `OllamaUnavailable("x")` → `fallback True`, `message == MESSAGES["offline"]`, 5 picks from 10 records.
  - `test_choose_busy_falls_back_without_calling`: lock already acquired → `MESSAGES["busy"]`, fake call count 0.
  - `test_choose_unconfigured`: → `MESSAGES["unconfigured"]`.
  - `test_choose_junk_falls_back`: fake returns `{"picks": [{"record": 99, "reason": "x"}]}` → `MESSAGES["failed"]`.
  - `test_choose_no_records`: `[]` → no picks, `MESSAGES["empty"]`, call count 0.
  - `test_refreshing_flag_independent_of_lock`: acquire `recommendation_store.model_lock` → `is_refreshing()` is False.
  - `test_get_job_other_user_is_none`: insert a job for user A directly into the store; `get_job(B, id) is None`, `get_job(A, id)` is not.
- [ ] **Step 2:** Run `scripts/test-backend.sh tests/test_turntable_jobs.py`. Expected: FAIL, import error.
- [ ] **Step 3:** Implement `recommendation_store` changes, `turntable_jobs.py`, and the endpoints. The job runner opens its own session (`async_session()`), loads owned vinyl via `owned_vinyl_with_last_played`, maps to `Record`s, calls `choose(... client=llm(), lock=model_lock, now=datetime.now(UTC), rng=random.Random())`.
- [ ] **Step 4:** Run `scripts/test-backend.sh`. Expected: all pass.
- [ ] **Step 5:** On the dev stack (`scripts/dev-stack.sh up`): `POST /turntable/ask {"mood":"mellow rainy morning"}`, poll `GET` every 2 s until `done`. Expected: 3–5 picks, all owned vinyl, sensible reasons, `fallback false` (if the Ollama Mac is asleep: `fallback true` with the offline message, which is also a pass; note which). Then `{"mood":"   "}` → 202, not 422. Then `{"mood": "x"*201}` → 422. Check `GET /recommendations/` shows `refreshing: false` while an ask runs.
- [ ] **Step 6:** Commit: `git add backend && git commit -m "Add Turntable ask jobs with offline and busy fallbacks"`

### Task 5: Turntable page

**Files:**
- Modify: `frontend/src/lib/types.ts` (add `TurntableRecord`, `Play`, `TurntablePick`, `AskJob`, matching Task 2/4 JSON)
- Create: `frontend/src/lib/plays.ts`: `logPlay(itemId: string): Promise<Play>` and `undoablePlayToast(play: Play, onUndone?: () => void): void` (sonner toast `Logged <title>` with **Undo** action, `duration: 10000`; Undo calls `DELETE /plays/{id}` and then `onUndone`)
- Create: `frontend/src/pages/TurntablePage.tsx`
- Modify: `frontend/src/App.tsx` (route `/turntable`), `frontend/src/components/layout/nav-items.ts` (`{ path: "/turntable", label: "Turntable", icon: "Vinyl" }` after Up Next)

**Interfaces:**
- Consumes: HTTP from Tasks 2 and 4; `apiFetch` from `@/lib/api`; `ShelfGrid`/`ShelfItem` (a `TurntableRecord` maps to `ShelfEntry` with `media_type: "vinyl"`).
- Produces: `logPlay`, `undoablePlayToast` (used by Task 6).

- [ ] **Step 1:** `cd frontend && npm ci`, then read `docs/design-system/README.md` and the shelf component READMEs.
- [ ] **Step 2:** Build the page, top to bottom (spec sketch):
  1. Heading "What should I play?"; text input (maxLength 200, placeholder `mellow, rainy morning…`) and a go button. Enter submits. While pending: a thinking state ("Picking from your shelf…"), input disabled, poll every 2000 ms, stop on unmount. Results: picks on a `ShelfGrid`; under the shelf, one row per pick: title · artist, reason, **Playing this** button. If `message`, show it above the shelf in muted text.
  2. "Now Playing": search input filtering `GET /turntable/records` client-side (case-insensitive over artist + title; show at most 8 matches; nothing until 1+ characters). Tapping a match logs it.
  3. "Recently played": `GET /plays?limit=10`; title · artist · relative time ("today", "yesterday", "N days ago"). Empty state: "Nothing logged yet."
  - After any log: `undoablePlayToast`, then refetch recent plays and records (also on undo).
- [ ] **Step 3:** Run `npm run build && npm run lint`. Expected: both exit 0.
- [ ] **Step 4:** `scripts/dev-stack.sh up`, open http://localhost:8094/turntable at phone width (≈390 px) in a browser. Check: ask → thinking → picks on a shelf; Playing this → toast → appears in Recently played; Undo removes it; Now Playing search finds a record by partial artist name; no wishlist records appear.
- [ ] **Step 5:** Commit: `git add frontend && git commit -m "Add Turntable page"`

### Task 6: Play info on the record page

**Files:**
- Modify: `frontend/src/lib/types.ts` (`CollectionItem` gains `last_played_at?: string | null; play_count?: number`)
- Modify: `frontend/src/pages/ItemDetailPage.tsx`

**Interfaces:**
- Consumes: `logPlay`, `undoablePlayToast` (Task 5); fields from Task 2.

- [ ] **Step 1:** For vinyl items whose status isn't a want-status (use `WANT_STATUSES` from `@/lib/statuses`), show "Last played <relative> · Played N times" ("Never played" when 0) in the hero meta area, plus a **Playing this** button. On log or undo, refetch the item so the counts update.
- [ ] **Step 2:** `npm run build && npm run lint`. Expected: exit 0.
- [ ] **Step 3:** Dev stack: open an owned record → Playing this → count goes 0→1, toast Undo → back to 0. Open a wishlist record → no button.
- [ ] **Step 4:** Commit: `git commit -am "Show plays and Playing this on vinyl pages"`

### Task 7: Final verification (no deploy)

- [ ] **Step 1:** `scripts/test-backend.sh` → all pass; `cd frontend && npm run build && npm run lint` → exit 0.
- [ ] **Step 2:** Walk the five Review Focus items once more on the dev stack; note any failures.
- [ ] **Step 3:** `scripts/dev-stack.sh down`.
- [ ] **Step 4:** Report to Rich. **Pushing the branch, merging and deploying to the live server are separate steps that need his go-ahead.**
