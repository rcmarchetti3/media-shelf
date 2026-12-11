# Turntable: what should I play next? — Design

Date: 2026-12-11 · Branch: `feature/vinyl-next-up`

## Why

Rich's vinyl collection (140 records today, growing) has become big enough that
standing at the shelf deciding what to play is a chore. He wants to ask
MediaShelf, in his own words, what to put on, and get a few records **he already
owns** that fit his mood, nudged toward records he hasn't played in a while.
Logging what he plays should become part of his record-playing ritual: one quick
"I'm playing this right now".

## Goals

1. **Ask by mood.** Type a mood in free text ("mellow rainy Sunday", "loud, while
   I clean") and get 3–5 picks from his own vinyl, each with a one-line reason.
2. **Rotation.** Records not played in a long time (or never logged) are favoured,
   so forgotten records come back around.
3. **Log plays by hand, fast.** A "Now Playing" action that takes a couple of
   seconds: search your own records, tap, done. Also a one-tap "Playing this" on
   each pick and on every vinyl record's page.
4. **See history.** Each vinyl record shows *last played* and *play count*; the
   Turntable page shows a short *recently played* list.
5. **Runs on the existing local model** (Ollama, currently `gemma3:12b`), via the
   same provider switch the recommendations feature uses (`AI_PROVIDER`), so it
   follows Claude too if the provider is switched.

## Non-goals (not now)

- **Song recognition / Shazam-style listening.** Rich doesn't want to pay for a
  recognition API, so logging stays manual. (Free options weren't pursued.)
- Editing or back-dating past plays (only undoing a just-logged play).
- Listening stats, charts, streaks.
- Other media types (books, games…). Vinyl only.
- Recommending records to buy — that's the existing Recommendations page.

## Anti-goals (failure even if it "works")

- Suggesting a record he doesn't own. The model may only pick from the list it
  was given; anything else is dropped.
- Logging a play taking more than a couple of taps, or getting in the way of
  putting the record on.
- A hung or failed request when the model is slow or the Ollama laptop is asleep.
  He should always get *something* useful.

## Constraints

- Stack: FastAPI + SQLAlchemy async + Alembic + Postgres; React (Vite) frontend.
- The public site goes through a Cloudflare tunnel, which drops requests that run
  too long. A local-model call over ~140 records may take 20–60 s, so the ask
  must be **start-then-poll**, like `POST /recommendations/refresh` + `GET /`.
- Ollama context is set to `num_ctx: 8192` in `services/external/ollama.py`.
- Main use is on a phone, standing at the shelf: mobile-first layout.
- No paid services.

## Approaches considered (for how the model picks)

- **A. Whole collection in the prompt — chosen.** One compact line per vinyl
  record (artist, album, year, genres/styles, tags, rating/favourite, days since
  last played). The model weighs mood and rotation together and picks by index.
  Fits comfortably at 140 records. When the collection outgrows the prompt
  budget, drop the *most recently played* records first. Trade-off: each ask is
  a slow-ish single model call that grows with the collection.
- B. Shortlist the ~40 least-recently-played, then let the model pick. Faster,
  but a perfect mood match played last week can never be suggested.
- C. Two calls: model maps mood → Discogs styles, code filters, model picks.
  Scales furthest but doubles latency and failure points; overkill at 140.

Rich picked A.

## Design

### Data

New table `play_logs` (Alembic migration):

| column | type |
|---|---|
| `id` | UUID PK |
| `user_id` | FK users, indexed |
| `item_id` | FK collection_items, `ON DELETE CASCADE` |
| `played_at` | timestamptz, default now() |

Index on `(user_id, played_at desc)` and `(item_id, played_at desc)`.
*Last played* and *play count* are derived (no denormalised columns).

### API (`/api/v1`)

- `POST /plays` `{item_id}` → the new play. 404 if the item isn't the user's;
  422 if it isn't vinyl.
- `DELETE /plays/{id}` → undo (own plays only).
- `GET /plays?limit=20` → recent plays with item title/artist/cover.
- Collection item responses for vinyl gain `last_played_at` and `play_count`
  (at least on the item detail endpoint).
- `GET /turntable/records` → all owned vinyl, slim (id, title, artist, cover,
  last_played_at) for the client-side Now Playing search. The collection list
  endpoint caps `page_size` at 100, which the collection already exceeds.
  *(My call.)*
- `POST /turntable/ask` `{mood: str (optional, ≤200 chars)}` → `202 {job_id}`.
- `GET /turntable/ask/{job_id}` → `{status: pending|done|failed, picks:
  [{item, reason}], fallback: bool, message}`.

Empty mood = "surprise me": the model picks on rotation and variety alone.

### Picking

- **"His records" = owned vinyl only:** vinyl items whose status is not a
  want-status (`wishlist` etc., see `WANT_STATUSES`); no status counts as owned,
  matching the Collection page. This applies to picks, the fallback, and the
  Now Playing search. *(My call, from the anti-goal.)*
- Build the record list from those items plus their last-played date.
- Prompt: numbered lines, e.g.
  `12. Miles Davis – Kind of Blue (1959) · Jazz; Modal · tags: late-night · ★5 · last played 94 days ago`
  (`never played` when no log). System prompt: pick 3–5 records that fit the
  mood; prefer ones not played recently unless the mood clearly calls for a
  recent one; one short reason each; choose only by number.
- Structured output via the provider's `chat_json(system, user, schema)`; schema
  constrains picks to integer indexes in range, like `_rank_schema` does.
- Validate: drop out-of-range/duplicate indexes; if nothing valid remains, use
  the fallback.
- Prompt budget: if the list would exceed the budget, drop the most recently
  played records first.

### Fallback (model offline, unconfigured, errors, or returns nothing usable)

Return 5 rotation picks with no mood matching: never-played and
longest-unplayed records, sampled with some randomness so repeated asks vary.
`fallback: true` and a plain message, e.g. "The AI model is offline — here are
some you haven't played in a while." If AI isn't configured at all, the
Turntable page still works (fallback + logging).

### Jobs

In-process job store (dict keyed by job_id, short TTL, e.g. 10 min), background
`asyncio` task, same pattern as `recommendations/router.py` (keep task refs so
they aren't GC'd). Jobs are scoped to the user who started them.

### Frontend

- New nav item **Turntable** → `/turntable` (not "Up Next", which already exists
  as the want-list).
- Page, top to bottom:
  1. **Ask box**: "What should I play?" text input + go. While pending, a
     thinking state; poll every ~2 s. Results: the 3–5 picks on a shelf
     (`ShelfGrid` → `ShelfItem`, per CLAUDE.md: items never go in cards), each
     with its reason and a **Playing this** button beneath, linking to the record.
  2. **Now Playing**: search box filtering the user's vinyl client-side by
     artist/album; tap a result to log it.
  3. **Recently played**: last ~10 plays with relative time.
- After any log: a toast "Logged *Album*" with **Undo** for ~10 s.
- Vinyl item detail page: *Last played* (relative) · *Played N times*, and a
  **Playing this** button.

```
┌───────────────────────────────┐
│  What should I play?          │
│  [ mellow, rainy morning… ] ▶ │
│                               │
│  Now Playing                  │
│  [ search your records…    ]  │
│                               │
│  Recently played              │
│  Kind of Blue · Miles Davis   │
│    yesterday                  │
│  Rumours · Fleetwood Mac      │
│    3 days ago                 │
└───────────────────────────────┘
```

## Left to the builder

- Exact prompt wording and the prompt budget figure (keep well inside 8192
  tokens including the response).
- Whether the ask shares the recommendation store's one-run-at-a-time lock.
  *My call:* share a single model lock so two Ollama runs don't collide, but an
  ask must not wait behind a long recommendations refresh without telling the
  user; returning the fallback with a "model is busy" message is acceptable. Keep the
  Recommendations page's "refreshing" flag separate from the lock, so an ask
  doesn't make that page show "refreshing" or make refresh return 409.
  The image runs a single uvicorn worker, so the in-process job store is safe.
- Visual styling, following the design system per CLAUDE.md (live artifact
  wins over `docs/design-system/`; tokens not raw colours; no emoji; status
  glyphs ✓ ▶ ● ♡ ✕ keep their meaning, so don't reuse them as decoration).
- Tests: the repo has none today. *My call:* add pytest for the pure pieces
  (prompt line building, budget trimming, pick validation, fallback selection);
  UI verified by running the app.
- Deploy: the server is an rsync target, not a git checkout; deploy per
  `deploy.sh` (or copy files to `~/docker/media-shelf` and rebuild) and run the
  migration.
