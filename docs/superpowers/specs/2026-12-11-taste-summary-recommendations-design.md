# For You: whole-collection taste summaries — Design

Date: 2026-12-11 · Branch: `feature/taste-summary`

## Why

Rich felt "For You" kept leaning on the same few things. The profile sent to
the model was the top 6 items per media type by rating/status/favourite. Only
74 of 344 items are rated and none are favourites, so for unrated types the
"top 6" was just the 6 most recently added, identical every day, and want-list
items (e.g. unreleased GTA VI) counted as favourites. He wants recommendations
drawn from his **whole** collection, distilled into a summary rather than a
list of every item, so prompt length stays bounded as the collection grows.

## Goals

1. Each media type's suggest step sees a **summary of that whole type**
   (approach B), not 6 items.
2. Summaries are **distilled**: counts, top genres/styles, decades, most-owned
   creators: bounded length regardless of collection size.
3. Variety day to day: a few **example titles rotate** randomly each run; TMDB
   movie/show **seeds rotate** through all owned titles.
4. Want-list items are labelled **wants**, not favourites; dropped items are
   labelled **didn't finish** (a dislike signal); ratings are shown only where
   they exist.
5. Movies, shows and documentaries get **TMDB genre names**: a one-time
   backfill of existing items, and new items get them when added.

## Non-goals

- Changing the candidate pipeline (model suggests → verified against real
  catalogs → model ranks), feedback handling, schedule, or UI.
- Subjects/categories for books (no data source chosen); games keep IGDB genres.

## Constraints

- Ollama `num_ctx: 8192`; current model `qwen3:14b`.
- Runs in the background once a day; a slower run is acceptable.
- Same "owned" rule as Turntable: status not in `want_to_watch`,
  `want_to_play`, `wishlist` (null = owned).

## Approaches considered

- A. Every item, one line each, in every call. Complete, but ~4k tokens × 5
  calls and grows without bound.
- **B. Each type's step sees all of its own type: chosen,** refined by Rich to
  a distilled summary per type instead of item lines.
- C. Rated items plus a random handful. Small, but never sees the whole
  collection.

## Design

**Per-type summary** (built in code, no model call), e.g.:

```
Vinyl: 135 owned, 6 wanted.
Genres: Hip Hop (61), Rock (38), Jazz (17), Funk / Soul (15), …
Styles: Pop Rap (14), Conscious (12), Hard Rock (9), …
Decades: 1990s (34), 2000s (29), 1970s (22), …
Most-owned artists: Eminem (5), Beastie Boys (4), …
Loved: Kind of Blue ★5, …            (rated 4–5, highest first)
Also on the shelf: Paul's Boutique, Rumours, …   (random, rotates each run)
Didn't finish: …                      (dropped)
Wants: …                              (want-list titles)
```

- Genres: `genres` list (Discogs/IGDB/TMDB), else the legacy `genre` string
  split on commas; vinyl also `styles`.
- Decade from `year`, `release_date` or `first_air_date`.
- Creators via the existing `_creator()`; only those owned ≥ 2 times.
- Bounded: top 8 genres, 8 styles, 5 decades, 8 creators, 10 loved,
  6 examples, 5 dropped, 5 wants; hard cap ~1,500 chars per type.

**Prompts:** suggest step for type T gets T's summary (+ existing "passed on"
feedback); rank step gets all type summaries. Wording changes from "Their
favorites" to "Their collection".

**TMDB seeds:** 3 random owned movies and 3 random owned shows with a
`tmdb_id`, chosen fresh each run. *My call:* pure rotation, no preference
for rated items, because variety is the point.

**Genres for movies/shows/docs:** `metadata.genres` (names) from TMDB details
(`get_movie` for movie and documentary, `get_show` for show).
- Backfill: an idempotent module run once in the api container; skips items
  that already have `genres` or no `tmdb_id`.
- On add: `create_item` fetches genres when a movie/show/documentary has a
  `tmdb_id` and no `genres`; failure never blocks the add.

## Left to the builder

Exact wording, list caps, and the stats fields saved with each run.
