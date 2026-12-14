# Tuneshine Now Playing Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Pressing "Playing this" puts the record's cover on the LAN Tuneshine and clears it after the album's length.

**Architecture:** A small device client (`POST/DELETE /image`, `GET /state`) plus a Pillow cover converter; an album-length resolver (cache → Discogs → MusicBrainz → 45 min); one DB row per user holding what's showing and `clears_at`, cleared by a 30 s lifespan loop; a `/tuneshine` router; frontend calls it after logging a play and shows status + Stop on the Turntable page.

**Tech Stack:** FastAPI, SQLAlchemy async, Alembic, httpx (MockTransport in tests), Pillow, React + TS.

**Spec:** `docs/superpowers/specs/2026-12-14-tuneshine-now-playing-design.md`

## Global Constraints

- `TUNESHINE_URL` blank = feature off (`enabled: false`, endpoints 404/no-op, no loop work).
- MediaShelf calls only `GET /state`, `POST /image`, `DELETE /image` on the device. Never `DELETE /state`, `/wifi`, `/name`, `/brightness`, `/diagnostics`.
- Image: WebP, exactly 64×64, ≤ 768 kB; multipart field `image` (`image/webp`) + `metadata` JSON string.
- Metadata: `{albumName, artistName, serviceName: "MediaShelf", itemId: "mediashelf-<uuid4 hex>"}`.
- Clear only when device `/state` `localMetadata.itemId` equals our token; drop our row either way.
- Length bounds 600–9000 s (10–150 min); default 2700 s (45 min).
- MusicBrainz User-Agent exactly `MediaShelf/1.0 (self-hosted)`; no personal details.
- Device timeout 5 s; MusicBrainz total budget 10 s.
- A Tuneshine failure never fails or rolls back play logging.
- UI follows `CLAUDE.md` design system (brass only accent, Geist body, no emoji).
- Tests: `scripts/test-backend.sh`; frontend `npm run build` and `npx eslint` (no new errors).

## Review Focus

1. Item with no `image_url` or cover download fails → show returns a clear 502-style error, nothing saved, play still logged.
2. Device unreachable during the timer clear → row still removed, loop keeps running (no crash, no retry storm).
3. Someone else's image on screen when timer fires (Spotify took over, or the app set something) → not deleted.
4. MusicBrainz returns a release with some tracks missing `length` → treated as unknown, falls back, not a too-short timer.
5. Pressing Playing this twice quickly / on a second record → exactly one row per user, the newer token wins.

Each line has a pinned test in the owning task (marked **[RF n]**).

---

### Task 1: Device client and cover converter

**Files:**
- Create: `backend/app/services/external/tuneshine.py`
- Modify: `backend/app/config.py` (add `TUNESHINE_URL: str = ""`), `backend/requirements.txt` (add `Pillow>=10`)
- Test: `backend/tests/test_tuneshine_client.py`

**Interfaces:**
- Produces:
  - `class TuneshineError(Exception)`
  - `class TuneshineClient(url: str | None = None, transport: httpx.AsyncBaseTransport | None = None)`; `.is_configured: bool`
  - `async show(webp: bytes, metadata: dict) -> None` — multipart `POST /image`
  - `async clear_if_ours(token: str) -> bool` — `GET /state`, then `DELETE /image` only if `localMetadata.itemId == token`; returns whether it deleted
  - `def cover_webp(image: bytes) -> bytes` — center-crop square, LANCZOS to 64×64, WebP; raises `TuneshineError` on undecodable input
  - `async fetch_cover(url: str, transport=None) -> bytes` — GET the cover (10 s, follow redirects); `TuneshineError` on non-200/network

- [ ] **Step 1: Write failing tests** (MockTransport, as in `test_seerr.py`)
  - `test_show_posts_multipart_webp_and_metadata`: asserts `POST /image`, body contains `name="image"`, `image/webp`, and `"serviceName": "MediaShelf"` in `name="metadata"` part.
  - `test_clear_if_ours_deletes_matching_token`: state `{"imageSource":"local","localMetadata":{"itemId":"mediashelf-abc"}}` → returns True, second request `DELETE /image`.
  - `test_clear_if_ours_leaves_other_image` **[RF 3]**: `localMetadata` null or other itemId → False, no DELETE sent.
  - `test_network_error_raises_tuneshine_error`: transport raises `httpx.ConnectError` → `TuneshineError`.
  - `test_unconfigured_client`: `TuneshineClient(url="")` → `is_configured is False`.
  - `test_cover_webp_is_64_square`: a 300×200 PNG made with Pillow → output opens as WEBP, size `(64, 64)`, `len < 768_000`.
  - `test_cover_webp_rejects_garbage`: `b"not an image"` → `TuneshineError`.
  - `test_fetch_cover_non_200_raises` **[RF 1]**: 404 → `TuneshineError`.
- [ ] **Step 2:** `scripts/test-backend.sh tests/test_tuneshine_client.py` → FAIL (module missing).
- [ ] **Step 3:** Implement. URL from `settings.TUNESHINE_URL` when `url is None`, trailing slash stripped. Timeout 5 s.
- [ ] **Step 4:** Same command → PASS.
- [ ] **Step 5:** Commit `feat(tuneshine): device client and 64x64 cover converter`.

### Task 2: Album length resolver

**Files:**
- Create: `backend/app/services/album_length.py`
- Test: `backend/tests/test_album_length.py`

**Interfaces:**
- Consumes: `DiscogsClient().get_release(id)` (returns `metadata.tracklist[{duration}]`), `taste.creator(item)`.
- Produces:
  - `DEFAULT_SECONDS = 2700`, `MIN_SECONDS = 600`, `MAX_SECONDS = 9000`
  - `def parse_duration(text: str) -> int | None` — `"4:32"`→272, `"1:02:03"`→3723, `""`/garbage→None
  - `def artist_and_album(item) -> tuple[str, str]` — creator, else split `"Artist - Album"` on first `" - "`; else `("", title)`
  - `async musicbrainz_seconds(artist: str, album: str, transport=None) -> int | None`
  - `async album_seconds(item, discogs=None, mb_lookup=musicbrainz_seconds) -> tuple[int, str]` — returns `(seconds, source)`, source ∈ `cached|discogs|musicbrainz|default`; on a found length writes `item.metadata_ = {**meta, "album_seconds": s, "album_seconds_source": src}` (new dict, so SQLAlchemy sees the change; caller commits)

- [ ] **Step 1: Write failing tests**
  - `test_parse_duration` (cases above).
  - `test_artist_and_album_splits_title`: metadata `{}`, title `"Prince And The Revolution - Purple Rain"` → `("Prince And The Revolution", "Purple Rain")`; metadata `{"artist":"Bob Seger"}`, title `"Stranger in Town"` → `("Bob Seger","Stranger in Town")`.
  - `test_cached_length_used`: metadata `album_seconds: 2400` → `(2400, "cached")`, no lookups called.
  - `test_discogs_sum_when_all_tracks_timed`: fake discogs tracklist `["20:00","21:00"]`, item `external_id="1"` → `(2460, "discogs")`, cached on item.
  - `test_discogs_with_blank_duration_falls_through`: `["20:00",""]` → uses mb_lookup.
  - `test_out_of_bounds_ignored`: mb returns 120 → `(2700, "default")`, nothing cached.
  - `test_musicbrainz_prefers_vinyl_and_sums_lengths`: MockTransport: search returns two releases score 100 (CD first, `12" Vinyl` second); lookup `/ws/2/release/<vinyl id>` with `media[].tracks[].length` ms `[1_200_000, 1_300_000]` → 2500; asserts User-Agent `MediaShelf/1.0 (self-hosted)` and lookup used the vinyl id.
  - `test_musicbrainz_missing_track_length_is_unknown` **[RF 4]**: one track `length: null` → None.
  - `test_musicbrainz_low_score_is_none`: only score 70 → None.
- [ ] **Step 2:** run file → FAIL.
- [ ] **Step 3:** Implement. MusicBrainz: `GET https://musicbrainz.org/ws/2/release?query=release:"<album>" AND artist:"<artist>"&fmt=json&limit=10` (quotes in values escaped), pick first score ≥ 90 with any medium format containing `Vinyl`, else first ≥ 90; then `GET /ws/2/release/<id>?inc=recordings&fmt=json`. Whole function wrapped in `asyncio.wait_for(..., 10)`; any error → None. Discogs errors → treated as unknown. No artist → skip MusicBrainz.
- [ ] **Step 4:** run file → PASS.
- [ ] **Step 5:** Commit `feat(tuneshine): album length from Discogs or MusicBrainz, 45 min default`.

### Task 3: Display row, show/stop/clear service, timer loop

**Files:**
- Create: `backend/app/models/tuneshine_display.py`, `backend/alembic/versions/f7a8b9c0d1e2_add_tuneshine_display.py` (down_revision `e6f7a8b9c0d1`), `backend/app/services/tuneshine_display.py`
- Modify: `backend/app/models/__init__.py` (export `TuneshineDisplay`)
- Test: `backend/tests/test_tuneshine_display.py`

**Interfaces:**
- Consumes: Task 1 client/`cover_webp`/`fetch_cover`, Task 2 `album_seconds`, `artist_and_album`.
- Produces:
  - Model `TuneshineDisplay` table `tuneshine_display`: `id` uuid pk, `user_id` fk users **unique**, `item_id` fk collection_items (ondelete CASCADE), `token` str(64), `clears_at` timestamptz.
  - `@dataclass Showing(item_id, title, artist, clears_at)`
  - `async show_item(db, user_id, item, client, now=None, lengths=album_seconds, fetch=fetch_cover) -> Showing` — fetch+convert cover (no `image_url` → `TuneshineError("This record has no cover")`), resolve length, `client.show(...)` with new token, then replace the user's row and commit. If any step before the upload fails, no row is written.
  - `async current(db, user_id) -> Showing | None`
  - `async stop(db, user_id, client, item_id=None) -> None` — if a row exists (and matches `item_id` when given), `clear_if_ours(token)` (swallowing `TuneshineError`), delete row, commit
  - `async clear_due(db, client, now) -> int` — for rows with `clears_at <= now`: try `clear_if_ours`, swallow `TuneshineError`, delete row; returns count
  - `async clear_loop(interval=30)` — forever: open `async_session()`, `clear_due`, log & continue on any exception; returns immediately if client not configured

- [ ] **Step 1: Write failing tests** (fake client recording calls; fake db like `test_downloads.py`, or a stub with `get/execute/add/delete/commit` — keep it minimal)
  - `test_show_item_uploads_and_saves_row`: fixed `now`, lengths→`(2400,"musicbrainz")` → client.show called once with metadata `albumName/artistName/serviceName/itemId` (itemId starts `mediashelf-`), row `clears_at == now + 40 min`, row token == itemId.
  - `test_show_item_without_cover_saves_nothing` **[RF 1]**: `image_url=None` → `TuneshineError`, no show call, no row.
  - `test_show_item_device_down_saves_nothing`: client.show raises → error, no row.
  - `test_second_show_replaces_row` **[RF 5]**: two shows → one row for the user, token of the second.
  - `test_clear_due_device_down_still_drops_row` **[RF 2]**: `clear_if_ours` raises → row deleted, returns 1.
  - `test_clear_due_skips_future_rows`.
  - `test_stop_with_other_item_id_does_nothing`.
- [ ] **Step 2:** run file → FAIL.
- [ ] **Step 3:** Implement model, migration, service.
- [ ] **Step 4:** run file → PASS; also `scripts/test-backend.sh` whole suite green.
- [ ] **Step 5:** Commit `feat(tuneshine): display row, timed clearing loop`.

### Task 4: API, undo hook, lifespan

**Files:**
- Create: `backend/app/api/v1/tuneshine/__init__.py`, `backend/app/api/v1/tuneshine/router.py`
- Modify: `backend/app/api/v1/router.py` (prefix `/tuneshine`), `backend/app/api/v1/plays/router.py` (`undo_play` calls `stop(db, user, client, item_id=play.item_id)` after delete, errors swallowed), `backend/app/main.py` (start `clear_loop()` task, cancel on shutdown)
- Test: `backend/tests/test_tuneshine_api.py`

**Interfaces:**
- Consumes: Task 3 service.
- Produces (all `get_current_user`):
  - `GET /api/v1/tuneshine` → `{"enabled": bool, "showing": {"item_id","title","artist","clears_at"} | null}`
  - `POST /api/v1/tuneshine/{item_id}` → 200 `showing`; 404 not found/not owner or feature off; 422 not owned vinyl (`is_owned_vinyl`); 502 `{"detail": "<TuneshineError text>"}` on device/cover failure
  - `DELETE /api/v1/tuneshine` → 204
  - Router dependency `get_tuneshine_client()` returning `TuneshineClient()` (overridable in tests)

- [ ] **Step 1: Write failing tests** calling the route functions directly (pattern of `test_downloads.py`): status off/on; show 404 for other user's item; 422 for wishlist vinyl; 502 maps `TuneshineError("Couldn't reach the Tuneshine")`; delete calls `stop`; undo_play calls stop with the play's item_id and still returns when stop raises.
- [ ] **Step 2:** run → FAIL. **Step 3:** implement. **Step 4:** run file + whole suite → PASS.
- [ ] **Step 5:** Commit `feat(tuneshine): API endpoints, clear on undo, timer in lifespan`.

### Task 5: Frontend

**Files:**
- Create: `frontend/src/lib/tuneshine.ts`
- Modify: `frontend/src/pages/TurntablePage.tsx`, `frontend/src/pages/ItemDetailPage.tsx`, `frontend/src/lib/plays.ts` (if a shared helper fits)

**Interfaces:**
- Consumes: Task 4 endpoints.
- Produces: `type TuneshineShowing = {item_id; title; artist; clears_at}`, `fetchTuneshine(): Promise<{enabled; showing}>`, `showOnTuneshine(itemId): Promise<TuneshineShowing>`, `stopTuneshine(): Promise<void>`, `minutesLeft(clearsAt: string, now?: number): number` (ceil, min 0).

- [ ] **Step 1:** After a successful `logPlay` on both pages, if enabled call `showOnTuneshine`; on error `toast("Couldn't reach the Tuneshine")` (neutral toast, not error-red — the play still logged). Undo's `onUndone` refreshes the status.
- [ ] **Step 2:** Turntable page, under "Now playing" heading: when `showing`, one line "On the Tuneshine: **{title}** · clears in {n} min" + small outline `Stop` button; refresh status every 60 s while showing and after show/stop/undo; hidden when disabled or nothing showing.
- [ ] **Step 3:** `cd frontend && npm run build` → OK; `npx eslint src` → same 6 pre-existing errors, none new.
- [ ] **Step 4:** Commit `feat(tuneshine): show on Playing this, status line and Stop`.

### Task 6: Config docs and live check

**Files:** Modify `.env.example`, `README.md`.

- [ ] **Step 1:** Document `TUNESHINE_URL=http://192.168.4.26` (blank = off; use the IP, not `.local`, the device docs warn about IPv6 delays) and what the feature does/doesn't touch.
- [ ] **Step 2:** Dev-stack check (`scripts/dev-stack.sh up` with `TUNESHINE_URL` set): show a record → device `/state` shows `imageSource: local`, our itemId; Stop → device back to cloud image. Restore whatever was on the device.
- [ ] **Step 3:** Commit `docs(tuneshine): config and README`.
