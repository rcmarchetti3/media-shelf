# Up Next → Download via Seerr — Design

Date: 2026-12-14 · Status: approved by Rich

## Intent
Rich wants to download the movies and shows sitting in his Up Next list
straight from MediaShelf, so they land in Plex without a detour through
Seerr/Sonarr/Radarr UIs.

## Goals
- A **Download** button on movie and show items in Up Next (status `want_to_watch`).
- Download starts **only on click** (Rich's decision) — never automatically,
  including for For You recommendations accepted into Up Next.
- Button reflects state: *Download* → *Requested* → *Available*; already-in-Plex
  items show *Available* and cannot be re-requested.

## Non-goals
- Documentaries or any other media type.
- Auto-download, quality-profile selection, per-season picking (all seasons
  requested; trim in Seerr if needed; picker can come later).

## Approaches
- **Through Seerr (chosen by Rich).** One API, TMDB IDs native, request history
  kept, auto-approved for admin, Plex Notifier bot DMs on availability.
- Direct Sonarr/Radarr. More control (profiles, seasons) but loses request
  history and the Notifier DM; needs two integrations. Rejected.

## Prerequisite: Overseerr → Seerr migration (separate step, done first)
- Back up `/mnt/media/config/overseerr`.
- In `~/docker/media-stack/docker-compose.yml`, swap `sctx/overseerr:latest` for
  `ghcr.io/seerr-team/seerr:latest`; config dir must be writable by UID 1000.
- Seerr migrates data on first start. Verify UI, requests, Sonarr/Radarr links,
  and that plex-notifier (uses `OVERSEERR_URL`/API key, receives webhook) still works.
- Rollback: restore backup + old image.

## MediaShelf design
- Config: `SEERR_URL`, `SEERR_API_KEY` in `.env`; blank → feature off, button hidden.
  Live value `http://192.168.5.118:5055` (separate Docker networks).
- Backend: service in `app/services/external/seerr.py`; endpoints under `/api/v1`
  to (a) report Seerr status for an item and (b) create a request.
  Matching uses the item's `external_id` (TMDB ID). Movies → `mediaType: movie`;
  shows → `mediaType: tv`, all seasons. Requests made with the API key, so they
  are filed under the Seerr admin (Rich) and auto-approved.
- Frontend: button on Up Next items for `movie`/`show`, following the design system.
- Verify the actual Seerr API (`/api-docs` on the live instance) before coding
  against it — Overseerr compatibility is reported, not officially guaranteed.

## Left to the builder
Endpoint shapes, status caching/polling, error toasts, test coverage.

## Addendum (2026-12-14): download progress — approved by Rich

Rich and his wife want to see from MediaShelf what is downloading and what is done.

- **States:** `Requested` (Seerr has it, nothing in the download queue yet) → `Downloading 42%` → `Available` (in Plex). Plus **`Stuck`** when the queue entry has `trackedDownloadState` `importBlocked`/`importFailed`/`failedPending` or `trackedDownloadStatus` `error` — "check Sonarr/Radarr".
- **Source (Rich chose):** SABnzbd progress as relayed by the Sonarr and Radarr queue APIs (`/api/v3/queue?includeSeries|includeMovie=true`), which map each SAB job to a TMDB ID. Not SABnzbd directly (release-name matching is fragile).
- **Percent:** `1 - Σsizeleft / Σsize` over **distinct `downloadId`s** for the item (season packs repeat one job per episode). Tooltip shows `timeleft` of the slowest job.
- **Queue entry wins:** if an item has queue entries it shows Downloading/Stuck even when Seerr says partially available.
- **Refresh:** every 60 s while Up Next or the item page is open, only while something is requested/downloading.
- **Item page:** the same status/button on a movie/show's detail page (admin, `want_to_watch`).
- **Config:** `SONARR_URL`, `SONARR_API_KEY`, `RADARR_URL`, `RADARR_API_KEY`; missing → no progress, Requested/Available still work. Each queue is fetched once per status call (not per item); a failure just drops progress.
- **Deploy** only after progress is done (Rich).
