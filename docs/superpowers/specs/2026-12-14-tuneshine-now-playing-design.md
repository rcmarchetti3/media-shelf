# Tuneshine: show the record that's playing

Date: 2026-12-14 · Status: approved by Rich (conversation, 2026-12-14)

## Intent

Rich and his wife have a Tuneshine (64×64 LED album-art display) on the LAN.
When they press **Playing this** on a record in MediaShelf, its cover should
appear on the Tuneshine, and come off by itself when the album would be over.

## Goals

- Pressing Playing this (Turntable page and item page) logs the play as today
  and shows the record's cover, with album and artist, on the Tuneshine.
- The cover clears automatically after the **album's length** (Rich's choice).
- A Stop button clears it early; pressing Playing this on another record
  replaces it and restarts the timer; undoing the play clears it.
- The Turntable page shows "On the Tuneshine: *Album* · clears in N min".

## Non-goals

- Per-track display, side A/B, play-position tracking.
- Any Tuneshine control besides the image (no brightness, no settings).
- Song recognition (already ruled out for Turntable).

## Anti-goals

- A record left on screen indefinitely, hiding streaming artwork.
- Clearing an image MediaShelf did not put there.
- A Tuneshine outage breaking play logging.
- Calling any destructive device endpoint (the device API has no auth and
  includes `DELETE /state` = factory reset). MediaShelf calls only
  `GET /state`, `POST /image`, `DELETE /image`.

## Facts checked on the real device (192.168.4.26, firmware 2.4.2)

From its `/openapi.json`:
- `POST /image` multipart: `image` = WebP, **must be 64×64**, max 768 kB;
  `metadata` = JSON string (TrackMetadata: `trackName`, `artistName`,
  `albumName`, `serviceName`, `itemId`, …). JSON form needs an `http://`
  image URL, so Discogs' https covers can't use it — we upload.
- `DELETE /image` removes the API image.
- `GET /state` → `imageSource` (`local` when ours) and `localMetadata.itemId`.
- API images override cloud artwork until removed.
- The api container can reach the device (`GET /health` → `alive`).

## Approaches

1. **Server-side timer persisted in the DB (chosen).** MediaShelf uploads the
   cover, stores `clears_at`, and a background loop clears it when due.
   Survives restarts and closed browsers.
2. Browser-side timer. Dies when the tab closes — rejected (anti-goal 1).
3. Stop button only. Rich chose a timer instead.

## Album length (my call, approved with the design)

Order: cached `metadata.album_seconds` on the item → Discogs release
tracklist (only when the item has a Discogs `external_id` and every track has
a duration) → MusicBrainz search by artist + title (prefer a vinyl release
with score ≥ 90, then sum its track lengths) → **45 min default**. A found
length is cached on the item (`album_seconds`, `album_seconds_source`).
Lengths outside 10–150 min are ignored. Artist comes from the item's
creator; if empty and the title is "Artist - Album", it is split.
MusicBrainz gets a generic User-Agent (`MediaShelf/1.0 (self-hosted)`), no
personal contact details.

## Design

- **Config:** `TUNESHINE_URL` (e.g. `http://192.168.4.26`); blank = feature off.
- **Show:** `POST /api/v1/tuneshine/{item_id}` (owner's owned vinyl only).
  Downloads the cover, center-crops and resizes to 64×64 WebP (Pillow),
  uploads with metadata `{albumName, artistName, serviceName: "MediaShelf",
  itemId: "mediashelf-<uuid4>"}`, saves one display row
  (item, user, token, clears_at = now + length) replacing any previous one.
  The frontend calls it right after logging a play; a failure shows a quiet
  toast ("Couldn't reach the Tuneshine"), the play stays logged.
- **Status:** `GET /api/v1/tuneshine` → `{enabled, showing: {item_id, title,
  artist, clears_at} | null}`.
- **Stop:** `DELETE /api/v1/tuneshine` clears now.
- **Undo play:** the existing undo endpoint also clears if that record is
  showing (best effort).
- **Clearing safely:** before `DELETE /image`, read `/state`; delete only if
  `localMetadata.itemId` equals our token. The display row is removed either way.
- **Timer loop:** started in the app lifespan; every 30 s clears rows whose
  `clears_at` has passed. A row from before a restart is still honored.
- Device timeouts: 5 s; MusicBrainz 10 s total budget.

## Left to the builder

Table/column names, toast wording, exact layout of the status line.
