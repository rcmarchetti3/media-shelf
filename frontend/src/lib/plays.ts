import { toast } from "sonner";
import { apiFetch } from "./api";
import type { Play } from "./types";

export function logPlay(itemId: string): Promise<Play> {
  return apiFetch<Play>("/plays", { method: "POST", body: JSON.stringify({ item_id: itemId }) });
}

/** "Logged Kind of Blue", with Undo for 10 seconds. */
export function undoablePlayToast(play: Play, onUndone?: () => void): void {
  toast(`Logged ${play.title}`, {
    duration: 10_000,
    action: {
      label: "Undo",
      onClick: () => {
        apiFetch(`/plays/${play.id}`, { method: "DELETE" })
          .then(() => onUndone?.())
          .catch(() => toast.error("Couldn't undo that play"));
      },
    },
  });
}

/** "today", "yesterday", "12 days ago" */
export function playedAgo(iso: string): string {
  const start = (d: Date) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
  const days = Math.round((start(new Date()) - start(new Date(iso))) / 86_400_000);
  if (days <= 0) return "today";
  if (days === 1) return "yesterday";
  return `${days} days ago`;
}
