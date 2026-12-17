import { useCallback, useEffect, useState } from "react";
import { toast } from "sonner";
import { AlertTriangleIcon, CheckIcon, ClockIcon, DownloadIcon } from "lucide-react";
import { ApiError } from "@/lib/api";
import { describeTimeLeft } from "@/lib/downloads";
import {
  ACTIVE_COPY_STATES,
  fetchCopyStates,
  requestCopy,
  type CopyState,
} from "@/lib/digitalCopies";
import type { DownloadProgress } from "@/lib/downloads";

const REFRESH_MS = 60_000;

type Props = {
  itemId: string;
  title: string;
  /** Called with the saved MusicBrainz ID after a first match, so the page can keep it. */
  onMatched?: (albumId: string) => void;
};

/**
 * "Get digital copy" for a record on the shelf: Lidarr finds the album and SABnzbd
 * downloads it into the music folder. Renders nothing until Lidarr is set up.
 */
export function DigitalCopyButton({ itemId, title, onMatched }: Props) {
  const [state, setState] = useState<CopyState | null>(null);
  const [progress, setProgress] = useState<DownloadProgress | undefined>();
  const [busy, setBusy] = useState(false);
  const [tick, setTick] = useState(0);

  useEffect(() => {
    let cancelled = false;
    fetchCopyStates([itemId])
      .then((res) => {
        if (cancelled || !res.enabled) return;
        setState(res.states[itemId] ?? null);
        setProgress(res.progress[itemId]);
      })
      .catch(() => {
        /* A nice-to-have; the page works without it */
      });
    return () => {
      cancelled = true;
    };
  }, [itemId, tick]);

  const active = state !== null && ACTIVE_COPY_STATES.includes(state);
  useEffect(() => {
    if (!active) return;
    const timer = window.setInterval(() => setTick((t) => t + 1), REFRESH_MS);
    return () => window.clearInterval(timer);
  }, [active]);

  const handleClick = useCallback(async () => {
    if (busy) return;
    setBusy(true);
    try {
      const result = await requestCopy(itemId);
      setState(result.state);
      onMatched?.(result.musicbrainz_album_id);
      toast.success(
        result.state === "available"
          ? `"${title}" is already in your music library`
          : `Looking for a digital copy of "${title}"`
      );
    } catch (err) {
      toast.error(err instanceof ApiError ? err.message : "Couldn't reach Lidarr");
    } finally {
      setBusy(false);
    }
  }, [busy, itemId, onMatched, title]);

  if (state === null) return null;

  if (state === "available") {
    return (
      <span className="glass-pill" title="In the music library, ready to sync to an iPod">
        <CheckIcon className="size-3.5" strokeWidth={1.5} aria-hidden="true" />
        Digital copy
      </span>
    );
  }

  if (state === "requested") {
    return (
      <span className="glass-pill" title="Lidarr is looking for it">
        <ClockIcon className="size-3.5" strokeWidth={1.5} aria-hidden="true" />
        Digital copy requested
      </span>
    );
  }

  if (state === "downloading") {
    const percent = progress?.percent ?? 0;
    return (
      <span
        className="glass-pill relative overflow-hidden"
        title={describeTimeLeft(progress?.timeleft ?? null) ?? undefined}
      >
        <DownloadIcon className="size-3.5" strokeWidth={1.5} aria-hidden="true" />
        Downloading {percent}%
        <span className="absolute bottom-0 left-0 h-0.5 bg-primary" style={{ width: `${percent}%` }} aria-hidden="true" />
      </span>
    );
  }

  if (state === "stuck") {
    return (
      <span className="glass-pill" title="The download stalled. Check Lidarr's queue.">
        <AlertTriangleIcon className="size-3.5 text-destructive" strokeWidth={1.5} aria-hidden="true" />
        Digital copy stuck
      </span>
    );
  }

  // "none" or "unknown" (Lidarr unreachable just now): offer the button; a failure explains itself
  return (
    <button type="button" className="glass-pill glass-pill-action" disabled={busy} onClick={handleClick}>
      <DownloadIcon className="size-3.5" strokeWidth={1.5} aria-hidden="true" />
      {busy ? "Matching…" : "Get digital copy"}
    </button>
  );
}
