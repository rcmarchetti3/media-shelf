# Letting go: keep records out of Turntable picks

Short design, 2026-12-18. Small change.

## Why

Rich owns records he doesn't really listen to and will probably get rid of. Turntable
keeps recommending them. He wants them to stop coming up, and they are on their way
out of the collection rather than merely "not right now".

## Goals

- A record marked **Letting go** is never suggested by Turntable, neither in model picks
  nor in fallback picks.
- It can be marked from the record's page (status dropdown) and straight from a
  Turntable pick card ("Don't suggest this"), with Undo.
- The collection can be filtered to Letting go, giving the get-rid-of list.
- For You stops treating these records as Rich's taste.

## Non-goals

- No expiry / snooze. This is permanent until the status is changed back.
- No selling or listing workflow.
- Logging a play is unchanged: a Letting go record can still be found in the Now Playing
  search and marked as playing.

## Anti-goals

- Letting go records must not drop out of "owned" anywhere else: collection counts,
  Year in Review, play logging, and Tuneshine still treat them as owned.

## Approaches considered

- **A. New vinyl status `letting_go` (picked).** It records the real intent (on the way
  out), filtering the collection gives the sell list, and the existing status dropdown
  already edits it. Because it's not a "want" status, everything that checks
  `WANT_STATUSES` / `owned_clause()` keeps treating it as owned with no change.
- B. A separate per-record "skip on Turntable" flag (new column). Narrower meaning, but
  doesn't capture "getting rid of it", and needs a migration.
- C. A magic tag like `no-turntable`. Hidden convention; tags are fed into the prompt.
  Rejected.

## Design

Backend
- `services/plays.py`: add `LETTING_GO = "letting_go"`. `owned_vinyl_with_last_played`
  gets a `include_letting_go: bool = True` flag. The Turntable ask job passes False, so the
  pool (and therefore model and fallback picks) excludes them. `/turntable/records`
  (Now Playing search) keeps them.
- `services/taste.py`: treat `letting_go` like `dropped`. It's left out of liked
  genres/styles, Loved, and examples. *My call:* list up to `MAX_DROPPED` of them on a
  `Letting go:` line so the model reads them as a negative signal. They still count in
  "N owned", decades and most-owned artists.
- No schema or migration: `status` is a free string column.

Frontend
- `lib/statuses.ts`: add `{ value: "letting_go", label: "Letting go" }` to the vinyl
  statuses and the all-statuses list; `lib/types.ts` status union. In `ShelfItem.tsx`
  it reuses the existing `status-dropped` glow ring and its ✕ glyph (*my call*: the
  design system has no other "on the way out" status, and this avoids inventing a new
  colour or glyph).
- `TurntablePage.tsx`: each pick card gets a small "Don't suggest this" action. It PATCHes
  the item's status to `letting_go` and removes the card, and a toast offers Undo, which
  restores the previous status.

Tests
- Turntable ask pool excludes `letting_go`; `/turntable/records` still includes it.
- Play logging still accepts a `letting_go` record.
- Taste summary leaves it out of liked signals and lists it on the Letting go line.

## Left to the builder

Exact button placement and styling on the pick card, and the toast copy.
