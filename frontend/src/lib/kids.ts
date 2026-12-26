import { apiFetch } from "./api";
import type { DownloadState, DownloadStatus } from "./downloads";
import type { MediaType, SearchResult } from "./types";

/** The child's own section, named in the server's settings. */
export type KidsShelf = { enabled: boolean; name: string };

export type KidsItem = {
  id: string;
  media_type: MediaType;
  external_id: string;
  title: string;
  image_url: string | null;
  metadata: Record<string, unknown>;
  added_at: string;
};

/** `state` is null for books; `error` says why a download didn't start. */
export type KidsAdded = { item: KidsItem; state: DownloadState | null; error: string | null };

export const KIDS_TYPES: { value: MediaType; label: string }[] = [
  { value: "show", label: "Shows" },
  { value: "movie", label: "Movies" },
  { value: "book", label: "Books" },
];

export const fetchKidsShelf = () => apiFetch<KidsShelf>("/kids/");
export const fetchKidsItems = () => apiFetch<KidsItem[]>("/kids/items");
export const fetchKidsStatus = () => apiFetch<DownloadStatus>("/kids/status");

/** Puts a title on the shelf; movies and shows start downloading by themselves. */
export function addForKids(result: SearchResult, mediaType: MediaType): Promise<KidsAdded> {
  return apiFetch("/kids/items", {
    method: "POST",
    body: JSON.stringify({
      media_type: mediaType,
      external_id: result.external_id,
      title: result.title,
      image_url: result.image_url,
      metadata: result.metadata ?? {},
    }),
  });
}

export function removeForKids(id: string): Promise<void> {
  return apiFetch(`/kids/items/${id}`, { method: "DELETE" });
}

export function downloadForKids(id: string): Promise<{ state: DownloadState }> {
  return apiFetch(`/kids/items/${id}/download`, { method: "POST" });
}

/** What to say after adding a title. */
export function describeAdded({ item, state }: KidsAdded, name: string): string {
  switch (state) {
    case "requested":
      return `Downloading "${item.title}" for ${name}`;
    case "available":
      return `Added. "${item.title}" is already in ${name}'s library`;
    case "elsewhere":
      return `Added. "${item.title}" is already in the main library, so it wasn't downloaded again`;
    default:
      return `Added "${item.title}" to ${name}'s shelf`;
  }
}
