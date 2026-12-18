# Letting go Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A vinyl status `letting_go` that keeps a record owned everywhere but out of Turntable picks and out of For You's taste signals.

**Architecture:** `letting_go` is a plain status string (not in `WANT_STATUSES`, so still owned). The Turntable ask job filters it out of its pool, taste summaries treat it like `dropped`, and the frontend adds the status plus a "Don't suggest this" action on pick cards.

**Tech Stack:** FastAPI/SQLAlchemy (pytest via `scripts/test-backend.sh`), React + TypeScript + sonner.

**Spec:** `docs/superpowers/specs/2026-12-18-letting-go-design.md`

## Global Constraints

- Status value `letting_go`, label `Letting go`.
- Still owned: `WANT_STATUSES` and `owned_clause()` stay unchanged.
- Shelf look reuses `status-dropped` and glyph `✕`.
- No migration.

## Review Focus

- A letting_go record must still be loggable as played → covered by `test_letting_go_is_owned_vinyl` (Task 1).
- A collection where every record is letting_go → the ask returns the "No records on your shelf yet." empty message, not an error (Task 1, `test_run_skips_letting_go`, all-letting-go case).
- Undo after "Don't suggest this" → the status goes back to `owned` (picks are never wishlist/letting_go, so `owned` is the only previous status that matters; null and `owned` mean the same thing).
- Now Playing search still lists letting_go records: `/turntable/records` is not changed.

---

### Task 1: Backend — keep letting_go out of Turntable picks

**Files:**
- Modify: `backend/app/services/plays.py`, `backend/app/services/turntable_jobs.py` (`_run`)
- Test: `backend/tests/test_plays.py`, `backend/tests/test_turntable_jobs.py`

**Interfaces:**
- Produces: `LETTING_GO = "letting_go"` and `suggestable(item: CollectionItem) -> bool` in `app.services.plays`

- [ ] Tests: `test_letting_go_is_owned_vinyl` (`is_owned_vinyl(_vinyl("letting_go")) is True`); `test_suggestable` (None/"owned" → True, "letting_go" → False); `test_run_skips_letting_go` (monkeypatch `turntable_jobs.async_session`, `owned_vinyl_with_last_played` to return one owned + one letting_go item, and `choose` to capture `records`; assert only the owned one is passed; with only letting_go items, `records == []`).
- [ ] Run, expect FAIL.
- [ ] Implement: `_run` filters `rows` with `suggestable(item)` before `record_from_item`.
- [ ] Run full backend suite, expect PASS. Commit.

### Task 2: Backend — taste treats letting_go like dropped

**Files:**
- Modify: `backend/app/services/taste.py`
- Test: `backend/tests/test_taste.py`

- [ ] Test `test_letting_go_vinyl`: a vinyl item with status `letting_go`, rating 5, genre "Disco" → summary has no "Disco" in Genres, is not in `Loved:`, is not in examples, appears on a `Letting go: <title>` line, still counted in "N owned".
- [ ] Run, expect FAIL.
- [ ] Implement: a `_not_kept(i)` helper (`status in ("dropped", LETTING_GO)`) replaces the `!= "dropped"` checks for liked/loved/pool. Collect `letting_go` items (capped at `MAX_DROPPED`) and pass them to `_build`, which emits `Letting go: …` after `Didn't finish:`. Cut them under the length cap the same way as dropped.
- [ ] Run suite, PASS. Commit.

### Task 3: Frontend — status and "Don't suggest this"

**Files:**
- Modify: `frontend/src/lib/statuses.ts`, `frontend/src/lib/types.ts` (`ItemStatus`), `frontend/src/components/ShelfItem.tsx`, `frontend/src/pages/TurntablePage.tsx`

- [ ] `statuses.ts`: add `{ value: "letting_go", label: "Letting go" }` to `VINYL_STATUSES` and `ALL_STATUSES`; `getStatusIcon` returns `✕` for it. `ShelfItem.getStatusClass` returns `status-dropped`. Add it to the `ItemStatus` union.
- [ ] `TurntablePage`: `letGo(item)` PATCHes `/collection/{id}` with `{status: "letting_go"}`, removes the pick from `result.picks`, and shows the toast `"<title> won't be suggested again"` with action Undo → PATCH `{status: "owned"}` and put the pick back. A ghost button "Don't suggest this" sits next to "Playing this".
- [ ] `npm run build` (typecheck + build) passes; lint passes. Commit.

### Task 4: Verify end to end

- [ ] `scripts/dev-stack.sh up && seed`; on :8094, mark a record Letting go from a pick, ask again, and confirm it doesn't come back; confirm Undo; confirm the collection filter shows it; `down`.
