import { useCallback, useEffect, useMemo, useState } from "react";
import {
  ACTIVE_STATES,
  DOWNLOADABLE_TYPES,
  fetchDownloadStates,
  type DownloadProgress,
  type DownloadState,
} from "@/lib/downloads";

const REFRESH_MS = 60_000;

type Entry = { id: string; media_type: string };
type Loaded = {
  key: string;
  states: Record<string, DownloadState>;
  progress: Record<string, DownloadProgress>;
  fixEnabled: boolean;
};

/**
 * Seerr + download-queue status for the movies/shows among `items`.
 * `states` is null until known (or when the feature is off), so callers render nothing.
 * Re-checks every minute while anything is requested, downloading or stuck.
 */
export function useDownloadStates(items: Entry[], enabled: boolean) {
  const ids = useMemo(
    () => items.filter((i) => DOWNLOADABLE_TYPES.includes(i.media_type)).map((i) => i.id),
    [items]
  );
  const key = enabled ? ids.join(",") : "";
  const [loaded, setLoaded] = useState<Loaded | null>(null);
  const [tick, setTick] = useState(0);

  useEffect(() => {
    if (!key) return;
    let cancelled = false;
    fetchDownloadStates(key.split(","))
      .then((res) => {
        if (!cancelled && res.enabled) {
          setLoaded({
            key,
            states: res.states,
            progress: res.progress ?? {},
            fixEnabled: res.fix_enabled ?? false,
          });
        }
      })
      .catch(() => {
        /* Download status is a nice-to-have; the page works without it */
      });
    return () => {
      cancelled = true;
    };
  }, [key, tick]);

  const current = loaded && loaded.key === key ? loaded : null;
  const active = current ? Object.values(current.states).some((s) => ACTIVE_STATES.includes(s)) : false;

  useEffect(() => {
    if (!active) return;
    const timer = window.setInterval(() => setTick((t) => t + 1), REFRESH_MS);
    return () => window.clearInterval(timer);
  }, [active]);

  const setState = useCallback((id: string, state: DownloadState) => {
    setLoaded((prev) => (prev ? { ...prev, states: { ...prev.states, [id]: state } } : prev));
  }, []);

  /** Re-check now (e.g. after a fix was applied). */
  const refresh = useCallback(() => setTick((t) => t + 1), []);

  return {
    states: current?.states ?? null,
    progress: current?.progress ?? {},
    fixEnabled: current?.fixEnabled ?? false,
    setState,
    refresh,
  };
}
