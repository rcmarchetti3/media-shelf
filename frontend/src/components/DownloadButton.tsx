import { useState } from "react";
import { toast } from "sonner";
import { CheckIcon, ClockIcon, DownloadIcon } from "lucide-react";
import { Button } from "@/components/ui/button";
import { ApiError } from "@/lib/api";
import { requestDownload, type DownloadState } from "@/lib/downloads";

type DownloadButtonProps = {
  itemId: string;
  title: string;
  state: DownloadState;
  onRequested: (state: DownloadState) => void;
  className?: string;
};

/** Sends an Up Next movie or show to Seerr, then shows where it stands. */
export function DownloadButton({ itemId, title, state, onRequested, className }: DownloadButtonProps) {
  const [busy, setBusy] = useState(false);

  if (state === "unavailable") return null;

  if (state === "requested" || state === "available") {
    const Icon = state === "available" ? CheckIcon : ClockIcon;
    return (
      <Button size="xs" variant="secondary" disabled className={className}>
        <Icon data-icon="inline-start" strokeWidth={1.5} />
        {state === "available" ? "Available" : "Requested"}
      </Button>
    );
  }

  const handleClick = async (e: React.MouseEvent) => {
    e.preventDefault();
    e.stopPropagation();
    if (busy) return;
    setBusy(true);
    try {
      const result = await requestDownload(itemId);
      toast.success(`Requested "${title}"`);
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
