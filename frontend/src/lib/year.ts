import { apiFetch } from "./api";
import type { MediaType } from "./types";

export interface YearPublicItem {
  title: string;
  release_year: number | null;
  image_url: string | null;
  status_label: string;
  finished_month: number | null;
  rating: number | null;
  is_favorite: boolean;
}

export interface YearReviewItem {
  id: string;
  title: string;
  media_type: MediaType;
  status: string | null;
  image_url: string | null;
  finished_at: string | null;
  removable: boolean;
}

export interface YearData {
  year: number;
  groups: { type: MediaType; items: YearPublicItem[] }[];
  totals: Partial<Record<MediaType, number>>;
  review: { dated: YearReviewItem[]; import_day: YearReviewItem[] };
}

export const MONTHS = [
  "January", "February", "March", "April", "May", "June",
  "July", "August", "September", "October", "November", "December",
];

export function getYear(year: number) {
  return apiFetch<YearData>(`/year/${year}`);
}

export function setFinished(id: string, iso: string | null) {
  return apiFetch(`/collection/${id}`, {
    method: "PATCH",
    body: JSON.stringify({ finished_at: iso }),
  });
}

/** The 15th at 16:00 UTC (noon US Eastern): safely inside the month in any US zone. */
export function monthPickIso(year: number, month: number): string {
  return new Date(Date.UTC(year, month - 1, 15, 16)).toISOString();
}

/** Month (1–12) an ISO date falls in, read in the given zone. */
export function monthOf(iso: string, timeZone = "America/New_York"): number {
  return Number(new Intl.DateTimeFormat("en-US", { month: "numeric", timeZone }).format(new Date(iso)));
}

/** YYYY-MM-DD of an ISO date in the given zone (for date inputs). */
export function localDateOf(iso: string, timeZone = "America/New_York"): string {
  return new Intl.DateTimeFormat("en-CA", { timeZone }).format(new Date(iso));
}
