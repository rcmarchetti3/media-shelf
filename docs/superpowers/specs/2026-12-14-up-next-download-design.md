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
