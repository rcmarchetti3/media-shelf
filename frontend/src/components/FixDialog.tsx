import { useCallback, useEffect, useState } from "react";
import { CheckIcon, LoaderCircleIcon, XIcon } from "lucide-react";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { ApiError } from "@/lib/api";
import { applyFix, getFix, startFix, type FixJob } from "@/lib/downloads";

const POLL_MS = 2_000;

type FixDialogProps = {
  itemId: string;
  title: string;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  /** Called when the dialog closes after a fix ran, so the status label can refresh. */
  onApplied: () => void;
};

/**
 * Claude looks into a stuck download and suggests steps. Nothing changes in
 * Sonarr/Radarr until the owner clicks Apply. Render it only while open.
 */
export function FixDialog({ itemId, title, open, onOpenChange, onApplied }: FixDialogProps) {
  const [jobId, setJobId] = useState<string | null>(null);
  const [job, setJob] = useState<FixJob | null>(null);
  const [error, setError] = useState<string | null>(null);

  const run = useCallback(() => {
    startFix(itemId)
      .then((res) => setJobId(res.job_id))
      .catch((err) => setError(err instanceof ApiError ? err.message : "Couldn't start the fix."));
  }, [itemId]);

  // Mounted only while open, so each opening starts a fresh look
  useEffect(() => {
    run();
  }, [run]);

  const retry = () => {
    setJob(null);
    setError(null);
    setJobId(null);
    run();
  };

  const busy = !error && (!job || job.status === "running" || job.status === "applying");

  useEffect(() => {
    if (!open || !jobId || !busy) return;
    let cancelled = false;
    const poll = () =>
      getFix(jobId)
        .then((next) => {
          if (!cancelled) setJob(next);
        })
        .catch((err) => {
          if (!cancelled) setError(err instanceof ApiError ? err.message : "Lost track of the fix.");
        });
    poll();
    const timer = window.setInterval(poll, POLL_MS);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [open, jobId, busy]);

  const handleApply = async () => {
    if (!jobId || !job || job.status !== "ready") return;
    setJob({ ...job, status: "applying" });
    try {
      // Runs in the background on the server; polling picks up each step's result
      setJob(await applyFix(jobId));
    } catch (err) {
      // The request may have failed in transit while the server still ran it: re-read the job
      getFix(jobId)
        .then(setJob)
        .catch(() => setError(err instanceof ApiError ? err.message : "Couldn't apply the fix."));
    }
  };

  const settled = job?.status === "applied" || (job?.status === "failed" && job.results.length > 0);

  // Re-check the item's status only once the owner closes the dialog, so the
  // results stay on screen (a status change would otherwise unmount it)
  const handleOpenChange = (next: boolean) => {
    if (!next && settled) onApplied();
    onOpenChange(next);
  };

  const canApply = job?.status === "ready" && job.steps.length > 0;
  const finished = settled;

  return (
    <Dialog open={open} onOpenChange={handleOpenChange}>
      <DialogContent className="max-w-lg">
        <DialogHeader>
          <DialogTitle>Fix “{title}”</DialogTitle>
          <DialogDescription>
            Claude looks into the download and suggests steps. Nothing changes until you click Apply.
          </DialogDescription>
        </DialogHeader>

        <div className="space-y-4 text-sm">
          {error ? (
            <p className="text-foreground">{error}</p>
          ) : !job || job.status === "running" ? (
            <p className="flex items-center gap-2 text-muted-foreground">
              <LoaderCircleIcon className="size-4 animate-spin" strokeWidth={1.5} aria-hidden="true" />
              Claude is looking into it. This can take a minute.
            </p>
          ) : (
            <>
              {job.explanation && <p className="leading-relaxed">{job.explanation}</p>}
              {job.status === "failed" && job.message && <p className="text-foreground">{job.message}</p>}

              {job.steps.length > 0 && !finished && (
                <div className="space-y-2">
                  <p className="font-medium">If you apply this, MediaShelf will:</p>
                  <ol className="list-decimal space-y-2 pl-5">
                    {job.steps.map((step, i) => (
                      <li key={i}>
                        {step.description}
                        {step.note && (
                          <span className="block text-xs text-muted-foreground">Claude: {step.note}</span>
                        )}
                      </li>
                    ))}
                  </ol>
                </div>
              )}

              {job.results.length > 0 && (
                <ul className="space-y-1.5">
                  {job.results.map((r, i) => (
                    <li key={i} className="flex gap-2">
                      {r.ok ? (
                        <CheckIcon className="mt-0.5 size-4 shrink-0 text-primary" strokeWidth={1.5} aria-label="Done" />
                      ) : (
                        <XIcon className="mt-0.5 size-4 shrink-0 text-destructive" strokeWidth={1.5} aria-label="Failed" />
                      )}
                      <span>
                        {r.summary}
                        {r.detail && <span className="block text-xs text-muted-foreground">{r.detail}</span>}
                      </span>
                    </li>
                  ))}
                </ul>
              )}

              {job.status === "applying" && (
                <p className="flex items-center gap-2 text-muted-foreground">
                  <LoaderCircleIcon className="size-4 animate-spin" strokeWidth={1.5} aria-hidden="true" />
                  Applying…
                </p>
              )}
              {job.status === "applied" && (
                <p className="text-muted-foreground">Done. Sonarr or Radarr takes it from here.</p>
              )}
              {job.usd != null && job.usd > 0 && (
                <p className="text-xs text-muted-foreground">Claude cost about ${job.usd.toFixed(2)}.</p>
              )}
            </>
          )}
        </div>

        <DialogFooter>
          {(error || job?.status === "failed") && !busy && (
            <Button variant="outline" onClick={retry}>
              Try again
            </Button>
          )}
          <Button variant={canApply ? "outline" : "default"} onClick={() => handleOpenChange(false)}>
            {canApply ? "Cancel" : "Close"}
          </Button>
          {canApply && <Button onClick={handleApply}>Apply</Button>}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
