import { apiFetch } from "./api";

/** Where an Up Next movie/show stands in Seerr and the download queue. */
export type DownloadState =
  | "none"
  | "requested"
  | "downloading"
  | "stuck"
  | "available"
  /** Child's section only: already in the main library, so not downloaded again. */
  | "elsewhere"
  | "unknown"
  | "unavailable";

export type DownloadProgress = { percent: number; timeleft: string | null };

export type DownloadStatus = {
  enabled: boolean;
  states: Record<string, DownloadState>;
  progress: Record<string, DownloadProgress>;
  fix_enabled?: boolean;
};

export const DOWNLOADABLE_TYPES = ["movie", "documentary", "show"];

/** States that can still change on their own, so are worth re-checking. */
export const ACTIVE_STATES: DownloadState[] = ["requested", "downloading", "stuck"];

/** The state in a word or two, for a tag on a cover. */
export function stateLabel(state?: DownloadState, progress?: DownloadProgress): string | undefined {
  switch (state) {
    case "requested":
      return "Requested";
    case "downloading":
      return `Downloading ${progress?.percent ?? 0}%`;
    case "stuck":
      return "Stuck";
    case "available":
      return "Available";
    case "elsewhere":
      return "In main library";
    default:
      return undefined;
  }
}

export function fetchDownloadStates(itemIds: string[]): Promise<DownloadStatus> {
  return apiFetch("/downloads/status", {
    method: "POST",
    body: JSON.stringify({ item_ids: itemIds }),
  });
}

export function requestDownload(itemId: string): Promise<{ state: DownloadState }> {
  return apiFetch(`/downloads/${itemId}`, { method: "POST" });
}

/** "07:50:29" → "About 7h 50m left"; "1.02:00:00" → "About 1d 2h left"; null → null */
export function describeTimeLeft(timeleft: string | null): string | null {
  if (!timeleft) return null;
  let days = 0;
  let clock = timeleft;
  const head = timeleft.split(":")[0];
  if (head.includes(".")) {
    const [d, rest] = timeleft.split(/\.(.*)/s);
    days = parseInt(d, 10) || 0;
    clock = rest;
  }
  const [h, m] = clock.split(":").map((x) => parseInt(x, 10) || 0);
  if (days > 0) return `About ${days}d ${h}h left`;
  if (h > 0) return `About ${h}h ${m}m left`;
  if (m > 0) return `About ${m}m left`;
  return "Finishing up";
}

// --- Fix a stuck download with Claude ---

export type FixStatus = "running" | "ready" | "failed" | "applying" | "applied";

export type FixJob = {
  status: FixStatus;
  explanation: string | null;
  /** What will happen (written by MediaShelf) and Claude's own note for each step. */
  steps: { description: string; note: string }[];
  results: { summary: string; ok: boolean; detail: string | null }[];
  message: string | null;
  usd: number | null;
};

export function startFix(itemId: string): Promise<{ job_id: string }> {
  return apiFetch(`/downloads/${itemId}/fix`, { method: "POST" });
}

export function getFix(jobId: string): Promise<FixJob> {
  return apiFetch(`/downloads/fix/${jobId}`);
}

export function applyFix(jobId: string): Promise<FixJob> {
  return apiFetch(`/downloads/fix/${jobId}/apply`, { method: "POST" });
}
