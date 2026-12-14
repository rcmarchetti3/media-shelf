# Year in Review List Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** MediaShelf records when items are finished, reconstructs 2026, exposes an opt-in public year list; rcmarchetti3.com snapshots it and renders a poster grid via `[shelf-year 2026]` in a post.

**Architecture:** Pure-Python year logic (`app/services/year.py`) is unit-tested without a DB (repo convention: no conftest/DB in tests). Thin FastAPI routers wrap it. A one-off backfill script plans from a backup TSV and applies to live. The website stores a JSON snapshot in D1 (posters copied to R2) and expands a marker in `body_html` server-side.

**Tech Stack:** FastAPI, SQLAlchemy async, Alembic, Postgres 16, React+TS+Tailwind (MediaShelf design system); Cloudflare Pages Functions, D1, R2, `node --test`.

**Spec:** `docs/superpowers/specs/2026-12-14-year-in-review-design.md`

## Global Constraints

- FINISHED = {`completed`, `watched`, `beat`}; DROPPED = {`dropped`}; IN_PROGRESS = {`watching`, `in_progress`, `reading`, `playing`}. Wishlist / `want_to_*` never included.
- Import day = `2026-03-10` in `YEAR_TZ`; nothing dated on that day is included automatically.
- `YEAR_TZ` default `America/New_York`; `PUBLIC_YEAR_USER` default `""` (public endpoint 404s).
- Group order: show, movie, documentary, book, audiobook, game, vinyl. Vinyl: `added_at` in year (not import day) only, status ignored, no play counts.
- Public item fields only: `title, release_year, image_url, status_label, finished_month, rating, is_favorite`. Never notes, tags, ids.
- Month picks set the 15th at 12:00 in `YEAR_TZ`.
- MediaShelf UI follows `CLAUDE.md` design-system rules (tokens, Bitter/Geist, covers on shelves, status glyph+glow, no emoji).
- MediaShelf work happens only in worktree `~/src/media-shelf-yir` (branch `feature/year-in-review`). Website work on `master` of `~/website-rebuild/site`.
- No deploy, push, or live-DB write without Rich's explicit go-ahead.

## Review Focus

1. Re-marking an already-finished item finished (e.g. rating edit sends `status:"watched"` again) must NOT move `finished_at` — test in Task 2.
2. A month pick of December must stay in that year after TZ conversion; Dec 31 23:30 Eastern counts as that year — test in Task 1.
3. Public endpoint with `PUBLIC_YEAR_USER` set to a nonexistent username → 404, not 500 — test in Task 3.
4. Poster fetch failure or missing `image_url` during snapshot must not abort the pull; item kept with `image: null` and grid shows a title tile — test in Task 6.
5. Post containing a marker for a year with no snapshot renders nothing; titles with `<`/`&` are escaped — test in Task 6.

---

### Task 1: Year logic + finished_at column

**Files:**
- Create: `backend/app/services/year.py`, `backend/alembic/versions/e6f7a8b9c0d1_add_finished_at.py`, `backend/tests/test_year.py`
- Modify: `backend/app/models/collection_item.py` (add `finished_at: Mapped[datetime | None]`, `DateTime(timezone=True)`, index `ix_collection_user_finished` on `(user_id, finished_at)`), `backend/app/config.py` (`YEAR_TZ: str = "America/New_York"`, `PUBLIC_YEAR_USER: str = ""`)

**Interfaces — Produces:**
- `FINISHED, DROPPED, IN_PROGRESS: frozenset[str]`; `IMPORT_DAY = date(2026, 3, 10)`; `TYPE_ORDER: tuple[str, ...]`
- `month_pick(year: int, month: int, tz: str) -> datetime` (aware UTC)
- `year_bucket(item, year: int, tz: str) -> str | None` returns `"finished" | "dropped" | "still_going" | "new_vinyl" | None`
- `build_year(items: list[CollectionItem], year: int, tz: str) -> dict` → `{"year", "groups": [{"type", "items": [public dict]}], "totals": {type: n}}` with public dict keys exactly the Global Constraints list; `status_label` ∈ `"finished" | "dropped" | "still going" | "new to the shelf"`; `finished_month` 1–12 or null; `release_year` from metadata `year`/`release_date`/`first_air_date`/`publish_year` (first 4 digits) or null. Empty groups omitted. Within a group sort by `finished_at` (fallback `added_at`) ascending.

Rules for `year_bucket`: vinyl → `new_vinyl` iff local(`added_at`).year == year and local date != IMPORT_DAY. FINISHED/DROPPED → bucket iff `finished_at` local year == year. IN_PROGRESS → `still_going` iff (`finished_at` local year == year) or (local(`added_at`).year == year and not IMPORT_DAY). Else None.

- [ ] **Step 1: Write failing tests** in `backend/tests/test_year.py` (build `CollectionItem(...)` objects directly, as `test_plays.py` does):
  - `test_month_pick_december_stays_in_year`: `month_pick(2026,12,"America/New_York")` local == 2026-12-15 12:00.
  - `test_finished_late_dec31_eastern_counts`: finished_at = 2027-01-01T04:30Z → `year_bucket(...,2026,"America/New_York") == "finished"`.
  - `test_import_day_vinyl_excluded` / `test_vinyl_added_later_included` (2026-03-10T15:00Z vs 2026-05-02).
  - `test_vinyl_status_ignored`: vinyl with status `completed`, added 2026-06-01 → `new_vinyl`.
  - `test_in_progress_import_day_excluded_unless_marked`: added on import day, finished_at None → None; finished_at in 2026 → `still_going`.
  - `test_wishlist_never_included`.
  - `test_build_year_public_fields_only`: item with notes/tags → output dict keys == the 7 public keys; group order respects TYPE_ORDER; totals match.
- [ ] **Step 2:** `scripts/test-backend.sh tests/test_year.py` → FAIL (module missing).
- [ ] **Step 3:** Implement `year.py` (use `zoneinfo`), model column, config, migration (`revision="e6f7a8b9c0d1"`, `down_revision="d5e6f7a8b9c0"`; add column + index; downgrade drops both).
- [ ] **Step 4:** `scripts/test-backend.sh` → all pass.
- [ ] **Step 5:** Commit `feat(year): finished_at column and year list logic`.

### Task 2: Auto-set finished_at on status change

**Files:** Modify `backend/app/services/year.py`, `backend/app/api/v1/collection/service.py` (`create_item`, `update_item`), `backend/app/schemas/collection.py` (add `finished_at: datetime | None = None` to Create, Update, Response). Test: `backend/tests/test_year.py`.

**Interfaces — Produces:** `apply_finish_transition(item: CollectionItem, old_status: str | None, explicit: bool, now: datetime) -> None` — if `explicit` (caller set `finished_at` in the request), do nothing; else if new status ∈ FINISHED∪DROPPED and old ∉ FINISHED∪DROPPED → `finished_at = now`; if new ∉ FINISHED∪DROPPED∪IN_PROGRESS → `finished_at = None`; otherwise unchanged. (IN_PROGRESS keeps a review-screen marker.)

- [ ] **Step 1: Failing tests:** `test_marking_watched_sets_finished_at`, `test_resaving_finished_keeps_date` (old=`watched`, new=`watched` → unchanged), `test_explicit_date_wins`, `test_back_to_wishlist_clears`, `test_watched_to_dropped_keeps_date` (both terminal → unchanged).
- [ ] **Step 2:** Run → FAIL.
- [ ] **Step 3:** Implement; call from `update_item` (capture `old_status` before setattr, `explicit = "finished_at" in update_data`) and `create_item` (old=None, explicit = `data.finished_at is not None`).
- [ ] **Step 4:** Run full suite → PASS.
- [ ] **Step 5:** Commit `feat(year): set finished_at when an item is finished`.

### Task 3: Year endpoints (authed + public)

**Files:** Create `backend/app/api/v1/year/__init__.py`, `backend/app/api/v1/year/router.py`, `backend/tests/test_year_api.py`. Modify `backend/app/api/v1/router.py` (`include_router(year_router, prefix="/year")` and `public_year_router` at `prefix="/public/year"`).

**Interfaces — Produces:**
- `GET /api/v1/year/{year}` (auth, `get_current_user`) → `build_year(...)` output plus `"review": {"dated": [ReviewItem], "import_day": [ReviewItem]}` where `ReviewItem = {id, title, media_type, status, image_url, finished_at}`. `dated` = items with a non-None bucket that aren't vinyl; `import_day` = FINISHED∪DROPPED∪IN_PROGRESS items with `finished_at` None and local `added_at` date == IMPORT_DAY.
- `GET /api/v1/public/year/{year}` (no auth) → 404 if `settings.PUBLIC_YEAR_USER == ""` or user not found; else `build_year` output + `"generated_at"` ISO; header `Cache-Control: public, max-age=300`.
- Query helper `async def load_year_items(db, user_id) -> list[CollectionItem]` (all items of user, excluding wishlist/want_to_* statuses).

- [ ] **Step 1: Failing tests** using FastAPI `TestClient` with `app.dependency_overrides` for the DB dependency and a monkeypatched `load_year_items`/user lookup: `test_public_year_disabled_404`, `test_public_year_unknown_user_404`, `test_public_year_ok_has_cache_header_and_no_notes`.
- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement. **Step 4:** Full suite PASS.
- [ ] **Step 5:** Commit `feat(year): authed and public year endpoints`.

### Task 4: Backfill script

**Files:** Create `backend/app/scripts/backfill_finished_at.py`, test in `backend/tests/test_year.py`.

**Interfaces — Produces:** `plan_backfill(backup: dict[str, tuple[str|None, datetime]], live: list[tuple[str, str, str|None, datetime, datetime|None]], tz: str) -> list[tuple[str, datetime]]` — backup maps `id → (status, updated_at)`; live rows are `(id, media_type, status, updated_at, finished_at)`. Returns `(id, finished_at)` to set. Rules: skip vinyl; skip live `finished_at` not None; skip live status ∉ FINISHED∪DROPPED; if id in backup and backup status ∈ FINISHED∪DROPPED → use backup `updated_at`; else use live `updated_at`; skip result whose local date == IMPORT_DAY.
CLI: `python -m app.scripts.backfill_finished_at --backup /path/items.tsv [--apply]` — reads the `COPY public.collection_items` TSV (columns: id…status col 9, updated_at col 14, 1-based), prints per type × month counts, writes only with `--apply`.

- [ ] **Step 1: Failing tests:** `test_backfill_uses_backup_date_when_already_finished` (live updated 2026-12-11 by genre backfill → backup date chosen), `test_backfill_uses_live_date_when_finished_after_backup`, `test_backfill_skips_import_day`, `test_backfill_skips_vinyl_and_already_set`.
- [ ] **Step 2–4:** FAIL → implement → PASS.
- [ ] **Step 5:** Commit `feat(year): finished_at backfill script`.

### Task 5: Year Review screen + Finished-on field

**Files:** Create `frontend/src/pages/YearReviewPage.tsx`, `frontend/src/lib/year.ts`. Modify `frontend/src/App.tsx` (route `/year-review`), `frontend/src/pages/SettingsPage.tsx` (link "Year in review"), `frontend/src/pages/ItemDetailPage.tsx` ("Finished on" date input → PATCH `finished_at`), `frontend/src/lib/types.ts` (`finished_at: string | null`).

**Interfaces:** Consumes Task 3 `GET /api/v1/year/{year}` and existing `PATCH /api/v1/collection/{id}` with `{finished_at}`. `year.ts` exports `getYear(year)`, `setFinished(id, iso|null)`, `monthPickIso(year, month)` (15th 12:00 — server interprets in UTC is fine because noon-on-15th can't cross a month).

Page: year selector (default current year), preview counts per type, "In your list" (dated) grouped by type as covers on `ShelfGrid`/`ShelfItem` with month select + remove; "From import day — did you finish these in 2026?" with tick + month. Follow CLAUDE.md design rules; status glyphs from existing status components.

- [ ] **Step 1:** `cd frontend && npm run build` passes (type check is the test here; repo has no frontend test runner).
- [ ] **Step 2:** Manual check on dev stack (`scripts/dev-stack.sh up && seed`, :8094): tick an import-day item → it moves to "In your list"; remove → moves back.
- [ ] **Step 3:** Commit `feat(year): Year Review page and Finished-on field`.

### Task 6: Website — snapshot, marker rendering, grid

Repo: `~/website-rebuild/site` (`. ~/.nvm/nvm.sh` first).

**Files:** Create `migrations/0003_year_lists.sql`, `lib/shelfyear.js`, `functions/api/admin/year.js`, `test/shelfyear.test.js`. Modify `functions/api/posts/[slug].js`, `functions/blog/[slug].js`, `functions/admin/index.js` (Year list panel), `public/shell.html` (grid CSS + delegated chip handler for desktop and iPhone), `wrangler.toml` (`[vars] SHELF_URL = "https://shelf.marchettimedia.com"`), `package.json` (`"test": "node --test test/"`).

**Interfaces — Produces:**
- Table `year_lists(year INTEGER PRIMARY KEY, data TEXT NOT NULL, fetched_at TEXT NOT NULL)`.
- `renderYearGrid(data: object) -> string` (HTML, all text escaped; item without `image` → title tile).
- `async expandShelfYear(html: string, db) -> string` — replaces every `[shelf-year NNNN]` (also when wrapped in `<p>…</p>`) with the grid or `""` if no row.
- `POST /api/admin/year` `{year}` (admin cookie via `lib/auth.js`) → fetch `${SHELF_URL}/api/v1/public/year/${year}`, for each item copy `image_url` to R2 key `year/<year>/<sha1(image_url)>.<ext>` (skip on any fetch error → `image:null`), store JSON (items get `image: "/img/year/..."`), return `{totals}`.

Grid markup: `<div class="shelfyear" data-year>` → chips `<button data-sy-filter="all|<type>">`, then per group `<section data-sy-type><h3>Shows · 28</h3><div class="sy-row">` of `<figure>` (poster, `<figcaption>` title, label span when not "finished", `★` when favorite). Vinyl posters square.

- [ ] **Step 1: Failing tests** (`node --test`): `expands marker inside <p>`, `missing snapshot renders empty`, `escapes titles`, `item without image renders title tile`, `groups in given order with counts`.
- [ ] **Step 2:** `npm test` → FAIL. **Step 3:** Implement. **Step 4:** `npm test` PASS.
- [ ] **Step 5:** Local end-to-end: `npm run db:migrate:local`; run `wrangler pages dev` with `SHELF_URL` pointing at a dev MediaShelf (or a fixture JSON served locally); pull in /admin; add `[shelf-year 2026]` to a local draft post; screenshot desktop reader, iPhone reader, permalink; chips filter.
- [ ] **Step 6:** Commit `Year list: snapshot from MediaShelf and render [shelf-year] grid`.

### Task 7: Ship (each step needs Rich's go-ahead)

- [ ] Before rsync: `diff -rq` live `~/docker/media-shelf/{backend/app,frontend/src}` against `main` (they matched on 2026-12-14). If the Up Next branch has been deployed since, rebase this branch on what's live first so its work isn't dropped.
- [ ] Back up live DB to `~/backups/media-shelf/pre-year-<ts>.sql.gz`; rsync worktree to `~/docker/media-shelf` with deploy.sh excludes; set `YEAR_TZ`, `PUBLIC_YEAR_USER=rich` in `.env`; `docker compose up -d --build` (the api container runs `alembic upgrade head` on start).
- [ ] Extract TSV from `pre-turntable-20261211-0137.sql.gz`; run backfill dry-run; show Rich the table; `--apply` after OK.
- [ ] Rich reviews `/year-review`.
- [ ] Website: `npm run db:migrate` (remote), deploy, pull 2026 in /admin.
