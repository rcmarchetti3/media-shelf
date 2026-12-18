import { useCallback, useEffect, useState } from "react";
import { toast } from "sonner";
import { apiFetch, ApiError } from "@/lib/api";
import { logPlay, undoablePlayToast } from "@/lib/plays";
import type { Play, TurntableRecord } from "@/lib/types";
import { useTuneshine } from "./useTuneshine";

/**
 * Your records, your recent plays, and the Tuneshine, with logging and removing plays.
 * Shared by the Turntable page and the dashboard so both log a play the same way.
 */
export function useTurntable(recentLimit = 10) {
  const [records, setRecords] = useState<TurntableRecord[]>([]);
  const [recent, setRecent] = useState<Play[]>([]);
  const [loaded, setLoaded] = useState(false);
  const tuneshine = useTuneshine();

  const reload = useCallback(() => {
    Promise.allSettled([
      apiFetch<TurntableRecord[]>("/turntable/records").then(setRecords),
      apiFetch<Play[]>(`/plays?limit=${recentLimit}`).then(setRecent),
    ]).then(() => setLoaded(true));
  }, [recentLimit]);

  useEffect(() => {
    reload();
  }, [reload]);

  /**
   * Logs the play and resolves as soon as it's saved (false if it wasn't). The Tuneshine
   * update runs on after that, so a slow device never holds the search box open for a second tap.
   */
  const play = useCallback(
    async (record: TurntableRecord): Promise<boolean> => {
      try {
        const logged = await logPlay(record.id);
        reload();
        undoablePlayToast(logged, () => {
          reload();
          tuneshine.refresh();
        });
      } catch (err) {
        toast.error(err instanceof ApiError ? err.message : "Couldn't log that play");
        return false;
      }
      void tuneshine.show(record.id);
      return true;
    },
    [reload, tuneshine]
  );

  const removePlay = useCallback(
    async (p: Play) => {
      try {
        await apiFetch(`/plays/${p.id}`, { method: "DELETE" });
        setRecent((list) => list.filter((x) => x.id !== p.id));
        toast(`Removed ${p.title} from your plays`);
        reload();
        tuneshine.refresh();
      } catch (err) {
        toast.error(err instanceof ApiError ? err.message : "Couldn't remove that play");
      }
    },
    [reload, tuneshine]
  );

  return { records, recent, loaded, reload, play, removePlay, tuneshine };
}
