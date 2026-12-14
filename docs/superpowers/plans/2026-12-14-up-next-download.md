# Up Next Download via Seerr — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A Download button on Up Next movies/shows that files a Seerr request (→ Radarr/Sonarr), after migrating Overseerr to Seerr.

**Architecture:** Phase 1 swaps the Overseerr container image for Seerr in the media-stack compose, keeping the container name so the Cloudflare tunnel and plex-notifier keep working. Phase 2 adds a small Seerr client + `/api/v1/downloads` router to the FastAPI backend (admin-only), and a status-aware button on Up Next in the React frontend.

**Tech Stack:** FastAPI, httpx (`BaseAPIClient`), pytest (`scripts/test-backend.sh`); React 19 + sonner toasts; Docker Compose.

**Spec:** `docs/superpowers/specs/2026-12-14-up-next-download-design.md`

## Global Constraints

- Download starts **only on click**; nothing requests automatically.
- Only `movie` and `show` items with status `want_to_watch`. Shows request **all seasons**.
- Settings `SEERR_URL`, `SEERR_API_KEY`; either blank → feature off, button hidden. Live `SEERR_URL=http://192.168.5.118:5055`.
- Matching by the item's `external_id` (TMDB ID). No title search.
- Button states: `Download` → `Requested` → `Available`.
- UI follows CLAUDE.md design system: brass `primary` fills with `primary-foreground` text, Geist, no emoji, items stay on the shelf.
- Deploys (media-stack and MediaShelf) require Rich's explicit OK; back up first.

## Review Focus

1. **Seerr down / wrong key** — Up Next must still load; buttons fall back to `Download`, and a click toasts "Couldn't reach Seerr" instead of hanging. (Task 3, `test_status_unknown_when_seerr_errors`, `test_request_seerr_error_is_502`.)
2. **Already requested elsewhere (409 from Seerr)** — treated as success, button shows `Requested`. (Task 2, `test_request_conflict_counts_as_requested`.)
3. **Item with no TMDB `external_id`** — no button, no Seerr call. (Task 3, `test_status_unavailable_without_external_id`.)
4. **Member (non-admin) user** — requests file under Rich's Seerr account, so members get 403 and never see the button. (Task 3, `test_member_forbidden`.)
5. **Double-click** — the button disables while the request is in flight (Task 4, manual check).

---

## Phase 1 — Overseerr → Seerr (infra, `~/docker/media-stack`)

### Task 1: Migrate Overseerr to Seerr

**Files:**
- Modify: `~/docker/media-stack/docker-compose.yml` (service `overseerr`, ~line 144)

Decisions: keep service and `container_name: overseerr` (the tunnel ingress and plex-notifier's `OVERSEERR_URL=http://overseerr:5055` point at that name). Only the image changes, plus `user`/ownership.

- [ ] **Step 1: Back up** — `docker compose stop overseerr`; `sudo tar czf ~/backups/overseerr-config-2026-12-14.tgz -C /mnt/media/config overseerr`; `cp docker-compose.yml ~/backups/media-stack-compose.pre-seerr.yml`. Check the tarball lists `settings.json` and `db/db.sqlite3`.
- [ ] **Step 2: Get Rich's OK to proceed** with the swap (outward change to a shared service).
- [ ] **Step 3: Swap image** — `image: ghcr.io/seerr-team/seerr:latest`; add `init: true` if the migration guide calls for it; `sudo chown -R 1000:1000 /mnt/media/config/overseerr`. Re-check the guide at docs.seerr.dev/migration-guide for any other required change before starting.
- [ ] **Step 4: Start and watch migration** — `docker compose up -d overseerr && docker logs -f overseerr`. Expected: migration log lines, then server listening on 5055, no errors.
- [ ] **Step 5: Verify** —
  - `curl -s -H "X-Api-Key: $KEY" http://localhost:5055/api/v1/status` returns a Seerr version (key from `settings.json` → `main.apiKey`).
  - `GET /api/v1/request?take=5` shows existing requests.
  - Settings → Services: Radarr and Sonarr test OK.
  - `https://requests.marchettimedia.com` loads and Plex login works.
  - Webhook to `http://plex-notifier:9876/webhook` still configured; send Seerr's "Test" notification and confirm plex-notifier logs receive it.
- [ ] **Step 6: Record API facts for Phase 2** — from `http://localhost:5055/api-docs`, confirm: `GET /api/v1/movie/{tmdbId}` and `GET /api/v1/tv/{tmdbId}` return `mediaInfo.status` (1 unknown, 2 pending, 3 processing, 4 partially available, 5 available; note any extra values); `POST /api/v1/request` body `{mediaType, mediaId, seasons}` accepts `seasons: "all"`; duplicate request status code. Note any differences in the Task 2 file's docstring and adjust Task 2 tests to match.
- [ ] **Rollback (if needed):** restore tarball, restore compose backup, `docker compose up -d overseerr`.

---

## Phase 2 — MediaShelf (`~/src/media-shelf`, branch `feature/up-next-download`)

### Task 2: Seerr client

**Files:**
- Modify: `backend/app/config.py` — add `SEERR_URL: str = ""`, `SEERR_API_KEY: str = ""`
- Create: `backend/app/services/external/seerr.py`
- Test: `backend/tests/test_seerr.py`

**Interfaces:**
- Produces:
  - `DownloadState = Literal["none", "requested", "available"]`
  - `class SeerrError(Exception)` — raised for transport/HTTP failures other than 404/409.
  - `class SeerrClient(BaseAPIClient)` with `is_configured: bool`, `async def get_state(media_type: str, tmdb_id: str) -> DownloadState`, `async def request(media_type: str, tmdb_id: str) -> DownloadState`.
  - `def state_from_media_info(media_info: dict | None) -> DownloadState` (pure).
- Client: base `f"{SEERR_URL.rstrip('/')}/api/v1"`, header `X-Api-Key`, `Content-Type: application/json`, `rate_limit=0`; bodies sent via existing `post(path, content=json.dumps(...))`. MediaShelf `show` → Seerr `tv`; `movie` → `movie`.

- [ ] **Step 1: Write failing tests**

```python
from app.services.external.seerr import state_from_media_info

def test_state_mapping():
    assert state_from_media_info(None) == "none"
    assert state_from_media_info({"status": 1}) == "none"
    assert state_from_media_info({"status": 2}) == "requested"
    assert state_from_media_info({"status": 3}) == "requested"
    assert state_from_media_info({"status": 4}) == "available"
    assert state_from_media_info({"status": 5}) == "available"
    assert state_from_media_info({"status": 99}) == "none"
```

Plus, using `httpx.MockTransport` (patch `httpx.AsyncClient` in the module or inject a transport param on the client):
- `test_get_state_show_uses_tv_path` — `get_state("show", "1399")` hits `GET /api/v1/tv/1399`; response `{"mediaInfo": {"status": 5}}` → `"available"`.
- `test_get_state_404_is_none` — 404 → `"none"`.
- `test_request_movie_body` — `request("movie", "603")` POSTs `{"mediaType": "movie", "mediaId": 603}`; returns `"requested"`.
- `test_request_show_all_seasons` — body `{"mediaType": "tv", "mediaId": 1399, "seasons": "all"}`.
- `test_request_conflict_counts_as_requested` — 409 → `"requested"`.
- `test_request_server_error_raises` — 500 → `SeerrError`; connect error → `SeerrError`.
- `test_not_configured` — blank URL or key → `is_configured is False`.

- [ ] **Step 2: Run** `scripts/test-backend.sh tests/test_seerr.py` — Expected: FAIL (module missing).
- [ ] **Step 3: Implement** `seerr.py` per Interfaces. Status 4 maps to `available` (spec has three states; partial shows are managed in Seerr — implementer's call recorded here). Wrap `httpx.HTTPError` in `SeerrError`, handling 404/409 before raising.
- [ ] **Step 4: Run** tests — Expected: PASS.
- [ ] **Step 5: Commit** `feat(downloads): Seerr client`.

### Task 3: Downloads router

**Files:**
- Create: `backend/app/api/v1/downloads/__init__.py`, `backend/app/api/v1/downloads/router.py`
- Modify: `backend/app/api/v1/router.py` — `include_router(downloads_router, prefix="/downloads", tags=["downloads"])`
- Test: `backend/tests/test_downloads.py`

**Interfaces:**
- Consumes: `SeerrClient`, `SeerrError`, `DownloadState` (Task 2); `require_admin` (`app/dependencies.py`).
- Produces (all `Depends(require_admin)`):
  - `POST /api/v1/downloads/status` body `{"item_ids": [uuid,...]}` (max 100) → `{"enabled": bool, "states": {"<item_id>": "none"|"requested"|"available"|"unknown"|"unavailable"}}`. `enabled=false` → `states` empty, no Seerr calls. Per item: not the user's / not movie|show / not `want_to_watch` → omitted; no `external_id` → `"unavailable"`; `SeerrError` → `"unknown"`. Lookups run concurrently (`asyncio.gather`).
  - `POST /api/v1/downloads/{item_id}` → `{"state": DownloadState}`. 404 if missing/not owned; 422 if not movie/show `want_to_watch` or no `external_id`; 503 if not configured; 502 `"Couldn't reach Seerr"` on `SeerrError`.
- Testability: get the client via a dependency `get_seerr_client() -> SeerrClient` so tests override it with a fake (same shape as `FakeTMDB` in `tests/test_tmdb_genres.py`); test the handler functions directly with a stub DB as in `tests/test_plays.py`, or via `app.dependency_overrides` if the smoke test already sets that up.

- [ ] **Step 1: Write failing tests**
  - `test_status_disabled_when_unconfigured` → `{"enabled": False, "states": {}}`, fake never called.
  - `test_status_maps_items` — one movie (`external_id="603"`, fake → `"available"`), one show (fake → `"none"`) → both states present.
  - `test_status_unavailable_without_external_id` → `"unavailable"`, fake not called for it.
  - `test_status_unknown_when_seerr_errors` → `"unknown"`.
  - `test_status_skips_non_eligible` — a vinyl and a `watched` movie are omitted.
  - `test_request_happy_path` → `{"state": "requested"}`, fake received `("movie", "603")`.
  - `test_request_rejects_watched_item` → 422.
  - `test_request_seerr_error_is_502` → 502.
  - `test_member_forbidden` — `require_admin` with a member user raises 403 (assert router endpoints declare the dependency).
- [ ] **Step 2: Run** `scripts/test-backend.sh tests/test_downloads.py` — Expected: FAIL.
- [ ] **Step 3: Implement** router per Interfaces.
- [ ] **Step 4: Run** full suite `scripts/test-backend.sh` — Expected: all PASS.
- [ ] **Step 5: Commit** `feat(downloads): status and request endpoints`.

### Task 4: Up Next Download button

**Files:**
- Create: `frontend/src/lib/downloads.ts`
- Create: `frontend/src/components/DownloadButton.tsx`
- Modify: `frontend/src/components/ShelfItem.tsx`, `frontend/src/components/ShelfGrid.tsx`, `frontend/src/pages/CollectionPage.tsx`
- Modify: `frontend/src/lib/types.ts` (types below)

**Interfaces:**
- Consumes: endpoints from Task 3; `apiFetch` (`lib/api.ts`); `useAuth().isAdmin` (`lib/auth.tsx`).
- Produces:
  - `type DownloadState = "none" | "requested" | "available" | "unknown" | "unavailable"`
  - `fetchDownloadStates(itemIds: string[]): Promise<{ enabled: boolean; states: Record<string, DownloadState> }>`
  - `requestDownload(itemId: string): Promise<{ state: DownloadState }>`
  - `<DownloadButton itemId state onRequested={(s) => void} />` — `none`/`unknown` → brass "Download" button; `requested` → muted, disabled "Requested"; `available` → disabled "Available"; `unavailable` → render nothing. Disabled with "Requesting…" while in flight. Success toast `Requested "<title>"`; failure toast with the API's `detail` (e.g. "Couldn't reach Seerr").
  - `ShelfGrid`/`ShelfItem` gain optional `renderAction?: (item) => ReactNode`, rendered **below** the shelf item and **outside** its `<Link>` (no button nested in a link). No change when the prop is absent.

- [ ] **Step 1:** Read `docs/design-system/` README and the ShelfItem component README; pick tokens for the button.
- [ ] **Step 2:** Implement `downloads.ts` and `DownloadButton.tsx`.
- [ ] **Step 3:** In `CollectionPage`, when `section === "up-next"` and `isAdmin`, after items load call `fetchDownloadStates` for movie/show item ids; if `enabled`, pass `renderAction` to `ShelfGrid` and add a matching cell in list view. Failure of the status call → no buttons, no error toast.
- [ ] **Step 4: Verify** — `cd frontend && npm run build && npm run lint` pass. Then `scripts/dev-stack.sh up` + `seed`, set `SEERR_URL`/`SEERR_API_KEY` in the dev stack, open `http://localhost:8094/up-next`: movies/shows show correct states matching Seerr; vinyl/books show none; Collection page shows no buttons; double-click files one request; with a bad key, page still loads and click toasts the error. **Do not click Download on the dev stack against live Seerr except for one item Rich picks** (it files a real request).
- [ ] **Step 5: Commit** `feat(downloads): Download button on Up Next`.

### Task 5: Deploy (with Rich's OK)

- [ ] **Step 1:** Add `SEERR_URL=http://192.168.5.118:5055` and `SEERR_API_KEY=<key>` to `~/docker/media-shelf/.env` (not synced by rsync); add both, blank, to `.env.example` / README config table in the repo and commit.
- [ ] **Step 2:** Ask Rich to approve the deploy. Back up DB to `~/backups/media-shelf/`, rsync with deploy.sh's excludes, `docker compose up -d --build`.
- [ ] **Step 3: Verify** — `https://shelf.marchettimedia.com/up-next` shows buttons with correct states; `docker compose logs api` clean.

---

## Phase 3 — Download progress (addendum in spec)

### Task 6: Sonarr/Radarr queue progress (backend)

**Files:** Create `backend/app/services/external/arr.py`; modify `backend/app/config.py`, `backend/app/api/v1/downloads/router.py`; tests `backend/tests/test_arr.py`, `backend/tests/test_downloads.py`.

**Interfaces:**
- `@dataclass Progress(percent: int, stuck: bool, timeleft: str | None)`
- `def summarize_queue(records: list[dict], tmdb_key: str) -> dict[str, Progress]` — pure; `tmdb_key` is `"series"` or `"movie"`; groups by `str(record[tmdb_key]["tmdbId"])`, dedupes by `downloadId`.
- `class ArrClient(url, api_key, kind: Literal["sonarr","radarr"], transport=None)` with `is_configured` and `async def queue_progress() -> dict[str, Progress]` (GET `/api/v3/queue?pageSize=1000&include{Series|Movie}=true`, header `X-Api-Key`); raises `ArrError` on failure.
- Status response gains `"progress": {item_id: {"percent": int, "timeleft": str|null}}`; state values gain `"downloading"` and `"stuck"`.

Tests (RED first): percent over deduped jobs (season pack of 10 records = one job); two jobs aggregate; `importBlocked` → stuck; size 0 safe; client path/header; error → ArrError; router: queue entry turns `requested` into `downloading` with progress; arr failure leaves Seerr states intact; arr unconfigured → no progress.

### Task 7: Progress in the UI + auto-refresh + item page

**Files:** `frontend/src/lib/downloads.ts`, `frontend/src/components/DownloadButton.tsx`, `frontend/src/pages/CollectionPage.tsx`, `frontend/src/pages/ItemDetailPage.tsx`, new hook `frontend/src/lib/useDownloadStates.ts` (`useDownloadStates(items, enabled) -> { states, progress, setState }`, polls every 60 s while any state is requested/downloading).
Labels: `Downloading 42%` (title = "About 6h left"), `Stuck` (destructive tint label, title "Check Sonarr/Radarr"). Verify on dev stack with The Lincoln Lawyer / The Lodge (both downloading now).

### Task 8: Deploy (replaces Task 5 timing)
As Task 5, plus `SONARR_*`/`RADARR_*` in live `.env`.
