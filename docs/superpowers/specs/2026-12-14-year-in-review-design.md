# Year in Review: "What I finished in 2026" — design

Date: 2026-12-14 · Spans two repos: **media-shelf** (this repo) and **rcmarchetti3-website** (`~/website-rebuild/site`).

## Intent

Rich writes an annual "A Year in Review" post on rcmarchetti3.com (2018→2025; the 2026 one is next). He wants that post to
show everything he watched, read, played and spun in 2026, pulled from MediaShelf instead of typed by hand, grouped by
media type, with posters. Going forward it should build itself each year.

## Goals

- MediaShelf records **when** an item was finished (`finished_at`), automatically, from now on.
- 2026 is reconstructed as well as the data allows (see Backfill), with a one-time review screen so Rich makes the final call.
- A public, read-only, opt-in endpoint returns one user's year list with only safe fields.
- The website renders a poster grid inside a post wherever the body contains `[shelf-year 2026]`, styled to the Aqua site.
- The post keeps working if the home server is down: the website stores a **snapshot**.

## Non-goals

- Plex/Tautulli matching (not needed; the backup has real timestamps).
- Per-episode or rewatch tracking; a single `finished_at` per item (latest finish wins).
- Changing the website's design beyond the grid itself.

## Anti-goals

- Leaking notes, tags, user ids, item ids, or anything not deliberately listed in the public response.
- The public endpoint being on by default or exposing another user's shelf.
- Overwriting the live DB's data without a backup first.

## Approaches (decided)

- **A — `finished_at` + backfill from the pre-backfill DB backup + review screen + public API + website snapshot. ← chosen.**
- B — hand-tag items "2026" — rejected: 100+ clicks a year, no automatic future.
- C — website reads Tautulli directly — rejected: two sources, misses non-Plex viewing, books, games.
Earlier draft of A used Tautulli for dates; dropped once we found the 2026-12-11 01:37 backup preserves real `updated_at`
values (the For You genre backfill later reset 141 of them to 2026-12-11).

## What "in the 2026 list" means

Grouped by `media_type` in this order: show, movie, documentary, book, audiobook, game, vinyl. Each entry has a status label.

| Bucket | Statuses | Included when |
|---|---|---|
| Finished | completed, watched, beat | `finished_at` in the year |
| Dropped | dropped | `finished_at` in the year (label "dropped") |
| Still going | watching, in_progress, reading, playing | `added_at` in the year **and not on the import day**, or ticked on the review screen (label "still going") |
| Vinyl | owned (any status) | `added_at` in the year **and not on the import day** → "new to the shelf"; plus play count for the year from `play_logs`. Vinyl appears only in this bucket — its status is ignored, so a record never repeats. |

Wishlist / want_to_* are never included. Rich confirmed: include all types and all of these statuses.

**Import day (2026-03-10, in the year's time zone)** is the 212-item bulk import; its dates mean nothing. Nothing from that day
appears automatically in any bucket — those items only get in when Rich ticks them on the review screen (which therefore lists
import-day finished, dropped, *and* in-progress items; ticking an in-progress item sets `finished_at` as an "included in year" marker
while it keeps its status and the "still going" label).

**Time zone** *(builder's call, Rich can override)*: year boundaries and `finished_month` use `YEAR_TZ` from `.env`, default
`America/New_York`. `finished_at` is stored as timestamptz; conversion happens in the query (`finished_at AT TIME ZONE :tz`).
Review-screen month picks set the 15th at noon in that zone, so they can never slip across a month or year.

## MediaShelf changes

1. **Migration** `e6f7a8b9c0d1_add_finished_at`: nullable `finished_at timestamptz` on `collection_items`, index `(user_id, finished_at)`.
2. **Auto-set**: in `update_item`/`create_item`, when status moves *into* {completed, watched, beat, dropped} from anything else, set
   `finished_at = now()`; moving *out* of those clears it. An explicit `finished_at` in the request wins (so the review screen
   and item page can set a date). Add `finished_at` to `CollectionItemUpdate`, `CollectionItemCreate` and `CollectionItemResponse`.
3. **Backfill script** `python -m app.scripts.backfill_finished_at --from <tsv>`: input = id→timestamp rows derived from the
   2026-12-11 01:37 backup (`updated_at` for finished/dropped items). Rules: only set where `finished_at IS NULL`; skip rows whose
   timestamp is on the import day 2026-03-10 (those are ambiguous; leave NULL). The genre backfill reset `updated_at` on 141 items
   after the backup, so the live `updated_at` is **not** trusted by itself. Rule *(builder's call)*: for each item that is finished/dropped
   in the live DB —
   - status in the backup was already finished/dropped → use the **backup** `updated_at` (genre-only touches are ignored);
   - status in the backup was not finished (or the item didn't exist yet) → it was finished after 01:37 on 12-11 → use the **live**
     `updated_at`.
   Vinyl is skipped (not part of finished buckets). Dry-run prints a per-type/per-month table; `--apply` writes. Live DB is dumped
   to `~/backups/media-shelf/` first.
4. **Review screen** `/year-review` (frontend page, linked from Settings): two lists for the chosen year.
   - "Dated" — items the year list will include, with month; each can be removed (clear `finished_at`) or re-dated (month picker).
   - "Import day — did you finish any of these in 2026?" — finished/dropped items with NULL `finished_at`; checkbox + month picker
     sets `finished_at` to the 15th of that month.
   Follows the design system (shelf/cover rendering, status glyph+glow, Bitter/Geist, brass accent).
   Item detail page also shows/edits "Finished on".
5. **Year endpoint (authed)** `GET /api/v1/year/{year}` — the grouped list for the logged-in user (drives the review screen preview).
6. **Public endpoint** `GET /api/v1/public/year/{year}` — no auth. Off unless `.env` has `PUBLIC_YEAR_USER=<username>`; otherwise 404.
   Returns only: `{year, generated_at, groups:[{type, items:[{title, year (release), image_url, status_label, finished_month, rating, is_favorite, plays?}]}], totals}`.
   CORS not needed (website fetches server-side). Response `Cache-Control: public, max-age=300`.

## Website changes (rcmarchetti3-website)

1. **D1 migration** `0003_year_lists.sql`: `year_lists(year INTEGER PRIMARY KEY, data TEXT /*JSON*/, fetched_at TEXT)`.
2. **Admin**: "Year list" panel → button "Pull 2026 from MediaShelf" → `functions/api/admin/year.js` fetches
   `${SHELF_URL}/api/v1/public/year/2026`, copies each poster into R2 (`year/2026/<hash>.jpg`, so the post doesn't depend on TMDB/
   Discogs URLs) and stores the JSON with R2 URLs in `year_lists`. Shows counts per type after pulling. `SHELF_URL` is a plain var in
   wrangler.toml (`https://shelf.marchettimedia.com`).
3. **Render**: a shared `lib/shelfyear.js` replaces `[shelf-year 2026]` in `body_html` with the grid HTML, in both
   `functions/api/posts/[slug].js` (used by desktop + iPhone readers) and `functions/blog/[slug].js`. Missing snapshot → the marker
   becomes nothing (never a broken box).
4. **Grid look**: per type a small heading ("Shows · 28"), then a wrapping row of posters (~96px wide; vinyl square), title under each,
   small label for dropped/still going, ★ for favorites. Filter chips by type at the top. Works inside the TextEdit window and the
   iPhone reader (posters ~30% width on phone). CSS lives in the shell and permalink page. Readers insert `body_html` via
   `innerHTML`, so scripts in the body never run: the chip filter is a delegated click handler in `shell.html` and the permalink page
   (without JS, all groups simply show).

## Constraints

- MediaShelf deploy = rsync from a clone to `~/docker/media-shelf` + `docker compose up -d --build`, DB backup first; tests via
  `scripts/test-backend.sh`. Another branch (`feature/up-next-download`) has uncommitted work in `~/src/media-shelf`; this feature is
  built in the worktree `~/src/media-shelf-yir` off `main`. Deploying must not ship or drop the other branch's work.
- Website deploy = `npx wrangler pages deploy --branch=main --commit-dirty=true` with nvm Node 22 + CF token; D1 migrations `--remote`.
- Deploys and pushes need Rich's go-ahead each time.

## Left to the builder

Exact component split in the frontend, poster sizes, copy wording, R2 key scheme, test layout.
