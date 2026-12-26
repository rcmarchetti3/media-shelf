import { useEffect, useState } from "react";
import { useAuth } from "@/lib/auth";
import { fetchKidsShelf, type KidsShelf } from "@/lib/kids";

const OFF: KidsShelf = { enabled: false, name: "" };

// The nav and several pages all ask, and it only changes with the server's settings
let asked: { userId: string; reply: Promise<KidsShelf> } | null = null;

const listeners = new Set<(shelf: KidsShelf) => void>();

/** After a rename, so the nav and pages show the new name right away. */
export function shareKidsShelf(shelf: KidsShelf) {
  if (asked) asked = { ...asked, reply: Promise.resolve(shelf) };
  listeners.forEach((tell) => tell(shelf));
}

/** The child's section, or null until the server has said whether there is one. */
export function useKidsShelf(): KidsShelf | null {
  const { user, isAdmin } = useAuth();
  const [shelf, setShelf] = useState<KidsShelf | null>(null);
  const userId = user?.id;

  useEffect(() => {
    if (!userId || !isAdmin) return;
    if (asked?.userId !== userId) {
      const reply = fetchKidsShelf().catch(() => {
        asked = null; // Ask again next time
        return OFF;
      });
      asked = { userId, reply };
    }
    let cancelled = false;
    listeners.add(setShelf);
    asked.reply.then((s) => {
      if (!cancelled) setShelf(s);
    });
    return () => {
      cancelled = true;
      listeners.delete(setShelf);
    };
  }, [userId, isAdmin]);

  return isAdmin ? shelf : OFF;
}
