import { useState } from "react";
import { toast } from "sonner";
import { AlertTriangleIcon, CheckIcon, ClockIcon, DownloadIcon } from "lucide-react";
import { Button } from "@/components/ui/button";
import { FixDialog } from "@/components/FixDialog";
import { ApiError } from "@/lib/api";
import {
  describeTimeLeft,
  requestDownload,
  stateLabel,
  type DownloadProgress,
  type DownloadState,
} from "@/lib/downloads";

type DownloadButtonProps = {
  itemId: string;
  title: string;
  state: DownloadState;
  progress?: DownloadProgress;
  onRequested: (state: DownloadState) => void;
  /** Asks for the download; the child's section has its own way. */
  request?: (itemId: string) => Promise<{ state: DownloadState }>;
  /** Stuck items get a Fix action when Claude is set up. */
  fixEnabled?: boolean;
  /** After a fix is applied, re-check where things stand. */
  onFixed?: () => void;
  className?: string;
};

const LABEL = "inline-flex h-6 items-center gap-1 rounded-md pl-1.5 pr-2 text-xs font-medium whitespace-nowrap [&_svg]:size-3";

/** Sends an Up Next movie or show to Seerr, then shows where it stands. */
export function DownloadButton({
  itemId,
  title,
  state,
  progress,
  onRequested,
  request = requestDownload,
  fixEnabled = false,
  onFixed,
  className,
}: DownloadButtonProps) {
  const [busy, setBusy] = useState(false);
  const [fixing, setFixing] = useState(false);
  const extra = className ?? "";

  if (state === "unavailable") return null;

  // Status labels, not dimmed controls: full opacity so they stay readable over cover art
  if (state === "available" || state === "elsewhere" || state === "requested") {
    const Icon = state === "requested" ? ClockIcon : CheckIcon;
    return (
      <span className={`${LABEL} bg-secondary text-secondary-foreground ${extra}`}>
        <Icon strokeWidth={1.5} aria-hidden="true" />
        {stateLabel(state)}
      </span>
    );
  }

  if (state === "downloading") {
    const percent = progress?.percent ?? 0;
    return (
      <span
        className={`${LABEL} relative overflow-hidden bg-secondary text-secondary-foreground ${extra}`}
        title={describeTimeLeft(progress?.timeleft ?? null) ?? undefined}
      >
        <DownloadIcon strokeWidth={1.5} aria-hidden="true" />
        Downloading {percent}%
        <span
          className="absolute bottom-0 left-0 h-0.5 bg-primary"
          style={{ width: `${percent}%` }}
          aria-hidden="true"
        />
      </span>
    );
  }

  if (state === "stuck") {
    const label = (
      <>
        <AlertTriangleIcon strokeWidth={1.5} className="text-destructive" aria-hidden="true" />
        Stuck
      </>
    );
    if (!fixEnabled) {
      return (
        <span
          className={`${LABEL} border border-destructive/40 bg-background text-foreground ${extra}`}
          title="The download stalled. Check Sonarr or Radarr."
        >
          {label}
        </span>
      );
    }
    return (
      <>
        <button
          type="button"
          className={`${LABEL} border border-destructive/40 bg-background text-foreground hover:bg-muted ${extra}`}
          title="The download stalled. Click to have Claude suggest a fix."
          onClick={(e) => {
            e.preventDefault();
            e.stopPropagation();
            setFixing(true);
          }}
        >
          {label}
          <span className="text-muted-foreground">· Fix</span>
        </button>
        {fixing && (
          <FixDialog
            itemId={itemId}
            title={title}
            open={fixing}
            onOpenChange={setFixing}
            onApplied={() => onFixed?.()}
          />
        )}
      </>
    );
  }

  const handleClick = async (e: React.MouseEvent) => {
    e.preventDefault();
    e.stopPropagation();
    if (busy) return;
    setBusy(true);
    try {
      const result = await request(itemId);
      if (result.state === "requested") toast.success(`Requested "${title}"`);
      onRequested(result.state);
    } catch (err) {
      toast.error(err instanceof ApiError ? err.message : "Couldn't reach Seerr");
    } finally {
      setBusy(false);
    }
  };

  return (
    <Button size="xs" disabled={busy} onClick={handleClick} className={className}>
      <DownloadIcon data-icon="inline-start" strokeWidth={1.5} />
      {busy ? "Requesting…" : "Download"}
    </Button>
  );
}
