import { useCallback, useEffect, useState } from "react";
import { toast } from "sonner";
import { ApiError } from "@/lib/api";
import {
  fetchTuneshine,
  showOnTuneshine,
  stopTuneshine,
  type TuneshineStatus,
} from "@/lib/tuneshine";

const REFRESH_MS = 60_000;

/** Tuneshine status, plus show/stop. Refreshes every minute while a record is up. */
export function useTuneshine() {
  const [status, setStatus] = useState<TuneshineStatus>({ enabled: false, showing: null });

  const refresh = useCallback(() => {
    fetchTuneshine().then(setStatus).catch(() => {});
  }, []);

  useEffect(() => {
    refresh();
  }, [refresh]);

  const showing = status.showing;
  useEffect(() => {
    if (!showing) return;
    const timer = setInterval(refresh, REFRESH_MS);
    return () => clearInterval(timer);
  }, [showing, refresh]);

  // A failure here never undoes the play; it only says the screen didn't change
  const show = useCallback(
    async (itemId: string) => {
      if (!status.enabled) return;
      try {
        const now = await showOnTuneshine(itemId);
        setStatus({ enabled: true, showing: now });
      } catch (err) {
        // The server says why ("This record has no cover"); network trouble gets the generic line
        toast(err instanceof ApiError ? err.message : "Couldn't reach the Tuneshine");
      }
    },
    [status.enabled]
  );

  const stop = useCallback(async () => {
    try {
      await stopTuneshine();
      setStatus((s) => ({ ...s, showing: null }));
    } catch {
      toast("Couldn't reach the Tuneshine");
    }
  }, []);

  return { enabled: status.enabled, showing, refresh, show, stop };
}
