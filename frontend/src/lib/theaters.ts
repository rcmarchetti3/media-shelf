import type { CollectionItem } from "./types";
import { localDateOf } from "./year";

/** A YYYY-MM-DD day as the server stores it: noon in New York, so no US time zone shifts the day. */
export function finishedAtFor(day: string): string | null {
  return day ? `${day}T16:00:00Z` : null;
}

/** "Jul 4, 2025 · AMC Lincoln Square", with whichever parts are known; "" if neither is. */
export function theaterVisitText(item: Pick<CollectionItem, "finished_at" | "theater">): string {
  const day = item.finished_at
    ? new Date(`${localDateOf(item.finished_at)}T12:00:00`).toLocaleDateString("en-US", {
        month: "short",
        day: "numeric",
        year: "numeric",
      })
    : "";
  return [day, item.theater].filter(Boolean).join(" · ");
}
