import { apiFetch } from "./api";
import type { DownloadProgress } from "./downloads";

/** Where a record's digital copy stands in Lidarr. */
export type CopyState = "none" | "requested" | "downloading" | "stuck" | "available" | "unknown";

export type CopyStatus = {
  enabled: boolean;
  states: Record<string, CopyState>;
  progress: Record<string, DownloadProgress>;
};

/** States that can still change on their own, so are worth re-checking. */
export const ACTIVE_COPY_STATES: CopyState[] = ["requested", "downloading", "stuck"];

/** Saved on the record by the backend; shown in Edit (to fix a wrong match), not in Details. */
export const DIGITAL_COPY_KEYS = [
  "musicbrainz_album_id",
  "musicbrainz_album_source",
  "digital_copy_requested_at",
  "digital_copy_skipped_at",
  "digital_copy_skip_reason",
];

export function fetchCopyStates(itemIds: string[]): Promise<CopyStatus> {
  return apiFetch("/digital-copies/status", {
    method: "POST",
    body: JSON.stringify({ item_ids: itemIds }),
  });
}

export function requestCopy(itemId: string): Promise<{ state: CopyState; musicbrainz_album_id: string }> {
  return apiFetch(`/digital-copies/${itemId}`, { method: "POST" });
}
