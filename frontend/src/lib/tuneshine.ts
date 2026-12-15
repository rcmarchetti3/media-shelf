import { apiFetch } from "./api";

export type TuneshineShowing = {
  item_id: string;
  title: string;
  artist: string;
  clears_at: string;
};

export type TuneshineStatus = { enabled: boolean; showing: TuneshineShowing | null };

export function fetchTuneshine(): Promise<TuneshineStatus> {
  return apiFetch<TuneshineStatus>("/tuneshine");
}

export function showOnTuneshine(itemId: string): Promise<TuneshineShowing> {
  return apiFetch<TuneshineShowing>(`/tuneshine/${itemId}`, { method: "POST" });
}

export function stopTuneshine(): Promise<void> {
  return apiFetch<void>("/tuneshine", { method: "DELETE" });
}

/** Whole minutes until the record comes off, rounded up, never negative. */
export function minutesLeft(clearsAt: string, now: number = Date.now()): number {
  return Math.max(0, Math.ceil((new Date(clearsAt).getTime() - now) / 60_000));
}
