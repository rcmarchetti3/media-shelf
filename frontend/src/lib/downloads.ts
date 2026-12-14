import { apiFetch } from "./api";

/** Where an Up Next movie/show stands in Seerr. */
export type DownloadState = "none" | "requested" | "available" | "unknown" | "unavailable";

export const DOWNLOADABLE_TYPES = ["movie", "show"];

export function fetchDownloadStates(
  itemIds: string[]
): Promise<{ enabled: boolean; states: Record<string, DownloadState> }> {
  return apiFetch("/downloads/status", {
    method: "POST",
    body: JSON.stringify({ item_ids: itemIds }),
  });
}

export function requestDownload(itemId: string): Promise<{ state: DownloadState }> {
  return apiFetch(`/downloads/${itemId}`, { method: "POST" });
}
