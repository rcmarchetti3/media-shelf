import { useCallback, useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { toast } from "sonner";
import { apiFetch, ApiError } from "@/lib/api";
import { requestDownload } from "@/lib/downloads";
import { getStatusIcon, getStatusLabel, getWantStatusForType } from "@/lib/statuses";
import { upcomingLine, upcomingNote, upcomingTag } from "@/lib/upcoming";
import type { CollectionItem, StreamingService, UpcomingItem, UpcomingResponse } from "@/lib/types";
import { useDownloadStates } from "@/hooks/useDownloadStates";
import { DownloadButton } from "@/components/DownloadButton";
import { Segmented } from "@/components/Segmented";
import { ShelfGrid } from "@/components/ShelfGrid";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Skeleton } from "@/components/ui/skeleton";

type ShelfUpcoming = UpcomingItem & { id: string; tag: string; note: string };

type Order = "match" | "date";
const ORDERS: { value: Order; label: string }[] = [
  { value: "match", label: "Best for you" },
  { value: "date", label: "By date" },
];

function upcomingKey(u: UpcomingItem): string {
  return `${u.media_type}:${u.external_id}`;
}

/** What's landing on the streaming services you picked, for one media section. */
export function ComingSoonShelf({ mediaType, onAdded }: { mediaType: string; onAdded?: () => void }) {
  const [data, setData] = useState<UpcomingResponse | null>(null);
  const [failed, setFailed] = useState(false);
  const [selectedKey, setSelectedKey] = useState<string | null>(null);
  const [order, setOrder] = useState<Order>("match");
  const [showAll, setShowAll] = useState(false);
  const [hidden, setHidden] = useState(0);
  const [choosing, setChoosing] = useState(false);
  const [busy, setBusy] = useState(false);

  const load = useCallback(
    () =>
      apiFetch<UpcomingResponse>(`/upcoming/?media_type=${mediaType}`)
        .then((d) => {
          setData(d);
          setFailed(false);
        })
        .catch(() => setFailed(true)),
    [mediaType]
  );

  useEffect(() => {
    load();
  }, [load]);

  const selected = data?.items.find((u) => upcomingKey(u) === selectedKey) ?? null;

  // Once it's on Up Next, the dialog shows where the download stands
  const listedId = selected?.status === "want_to_watch" ? selected.item_id : null;
  const listed = useMemo(
    () => (listedId ? [{ id: listedId, media_type: mediaType }] : []),
    [listedId, mediaType]
  );
  const download = useDownloadStates(listed, data?.can_download ?? false);
  const downloadState = listedId ? download.states?.[listedId] : undefined;

  const patch = (key: string, change: Partial<UpcomingItem>) =>
    setData((prev) => prev && {
      ...prev,
      items: prev.items.map((u) => (upcomingKey(u) === key ? { ...u, ...change } : u)),
    });

  const add = async (u: UpcomingItem, thenDownload: boolean) => {
    setBusy(true);
    try {
      const status = getWantStatusForType(u.media_type);
      const item = await apiFetch<CollectionItem>("/collection/", {
        method: "POST",
        body: JSON.stringify({
          media_type: u.media_type,
          external_id: u.external_id,
          title: u.title,
          image_url: u.image_url,
          metadata: u.metadata,
          status,
        }),
      });
      if (thenDownload) {
        try {
          await requestDownload(item.id);
          toast.success(`Added "${u.title}" to Up Next and requested it`);
        } catch (err) {
          toast.error(
            `Added to Up Next, but the download didn't go through: ${err instanceof ApiError ? err.message : "Couldn't reach Seerr"}`
          );
        }
      } else {
        toast.success(`Added "${u.title}" to Up Next`);
      }
      // After the request, so the status shown next already includes it
      patch(upcomingKey(u), { item_id: item.id, status });
      onAdded?.();
    } catch (err) {
      const known = err instanceof ApiError && err.status === 409;
      toast.error(known ? "Already in your collection" : "Failed to add item");
      if (known) load();
    } finally {
      setBusy(false);
    }
  };

  const notInterested = async (u: UpcomingItem) => {
    const key = { media_type: u.media_type, external_id: u.external_id };
    setSelectedKey(null);
    setData((prev) => prev && { ...prev, items: prev.items.filter((x) => x !== u) });
    try {
      await apiFetch("/recommendations/feedback", {
        method: "POST",
        body: JSON.stringify({ ...key, title: u.title, kind: "not_interested" }),
      });
      toast(`Won't suggest "${u.title}" again`, {
        action: {
          label: "Undo",
          onClick: () =>
            apiFetch(`/recommendations/feedback?${new URLSearchParams(key)}`, { method: "DELETE" })
              .then(load)
              .catch(() => toast.error("Couldn't undo")),
        },
      });
    } catch {
      toast.error("Couldn't save that");
      load();
    }
  };

  // Without TMDB on the server there's nothing to show or set up here
  if (data && !data.configured) return null;

  const picked = data?.services.filter((s) => s.selected) ?? [];
  const tailored = data?.items.some((u) => u.match) ?? false;
  // The server sends date order; sorting is stable, so ties and the rest stay in it
  const ordered =
    tailored && order === "match"
      ? [...(data?.items ?? [])].sort((a, b) => (b.match?.score ?? 0) - (a.match?.score ?? 0))
      : (data?.items ?? []);
  const items: ShelfUpcoming[] = ordered.map((u) => ({
    ...u,
    id: upcomingKey(u),
    tag: upcomingTag(u),
    note: upcomingNote(u),
  }));
  const overview = typeof selected?.metadata.overview === "string" ? selected.metadata.overview : "";
  const genres = Array.isArray(selected?.metadata.genres) ? (selected.metadata.genres as string[]) : [];

  return (
    <section>
      <div className="mb-4 flex items-end justify-between gap-4">
        <div>
          <h2 className="text-xl font-semibold">Coming soon</h2>
          <p className="text-sm text-muted-foreground">
            {picked.length > 0
              ? `New on ${picked.map((s) => s.name).join(", ")}.`
              : "See what's on the way to your streaming services."}
          </p>
        </div>
        {picked.length > 0 && (
          <div className="flex shrink-0 gap-2">
            {(showAll || hidden > 0) && (
              <Button variant="ghost" size="sm" onClick={() => setShowAll((v) => !v)}>
                {showAll ? "Show less" : "Show all"}
              </Button>
            )}
            <Button variant="outline" size="sm" onClick={() => setChoosing(true)}>
              Services
            </Button>
          </div>
        )}
      </div>

      {tailored && (
        <div className="mb-3">
          <Segmented label="Order" options={ORDERS} value={order} onChange={setOrder} />
        </div>
      )}

      {data && data.unavailable.length > 0 && (
        <p className="mb-3 text-sm text-muted-foreground">
          Couldn't check {data.unavailable.join(", ")} just now. Try again in a bit.
        </p>
      )}

      {failed && !data ? (
        <p className="text-sm text-muted-foreground">Couldn't load what's coming. Try again in a bit.</p>
      ) : !data ? (
        <div className="grid grid-cols-3 gap-4 md:grid-cols-6" role="status" aria-label="Looking up what's coming">
          {Array.from({ length: 6 }).map((_, i) => (
            <Skeleton key={i} className="aspect-[92/136] rounded-[2px]" />
          ))}
        </div>
      ) : picked.length === 0 ? (
        <Button onClick={() => setChoosing(true)}>Pick your services</Button>
      ) : items.length > 0 ? (
        <ShelfGrid
          items={items}
          onSelect={(u) => setSelectedKey(u.id)}
          maxRows={showAll ? undefined : 1}
          onHidden={setHidden}
        />
      ) : (
        data.unavailable.length < picked.length && (
          <p className="text-sm text-muted-foreground">Nothing announced here yet. Check back soon.</p>
        )
      )}

      {data && choosing && (
        <ServicesDialog
          services={data.services}
          onClose={() => setChoosing(false)}
          onSaved={() => {
            setChoosing(false);
            setData(null);
            load();
          }}
        />
      )}

      <Dialog open={!!selected} onOpenChange={() => setSelectedKey(null)}>
        <DialogContent className="max-w-lg">
          {selected && (
            <>
              <DialogHeader>
                <DialogTitle>{selected.title}</DialogTitle>
                <DialogDescription>{upcomingLine(selected)}</DialogDescription>
              </DialogHeader>
              <div className="flex gap-4">
                {selected.image_url && (
                  <img
                    src={selected.image_url}
                    alt=""
                    className="h-40 w-28 rounded-[2px] object-cover shadow-[var(--shadow-cover)]"
                  />
                )}
                <div className="min-w-0 flex-1 space-y-2">
                  <div className="flex flex-wrap gap-2">
                    {selected.services.map((s) => (
                      <Badge key={s} variant="secondary">{s}</Badge>
                    ))}
                    {genres.slice(0, 3).map((g) => (
                      <Badge key={g} variant="outline">{g}</Badge>
                    ))}
                  </div>
                  <p className="max-h-40 overflow-y-auto text-sm leading-relaxed text-muted-foreground">
                    {overview || "No description yet."}
                  </p>
                </div>
              </div>
              {selected.match && !selected.item_id && (
                <p className="border-l-2 border-primary pl-3 text-sm">
                  <span className="font-medium text-primary">Why: </span>
                  {selected.match.reason}
                </p>
              )}
              {selected.item_id ? (
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <p className="text-sm">
                    {selected.status
                      ? `${getStatusIcon(selected.status) ?? ""} ${getStatusLabel(selected.status)}`.trim()
                      : "In your collection"}
                    {" · "}
                    <Link to={`/collection/${selected.item_id}`} className="text-primary hover:underline">
                      Open it
                    </Link>
                  </p>
                  {listedId && downloadState && (
                    <DownloadButton
                      itemId={listedId}
                      title={selected.title}
                      state={downloadState}
                      progress={download.progress[listedId]}
                      fixEnabled={download.fixEnabled}
                      onFixed={download.refresh}
                      onRequested={(next) => download.setState(listedId, next)}
                    />
                  )}
                </div>
              ) : (
                <div className="space-y-2">
                  <Button className="w-full" onClick={() => add(selected, false)} disabled={busy}>
                    {busy ? "Adding…" : "Add to Up Next"}
                  </Button>
                  <div className={data?.can_download ? "grid grid-cols-2 gap-2" : "grid"}>
                    {data?.can_download && (
                      <Button variant="outline" onClick={() => add(selected, true)} disabled={busy}>
                        Add and download
                      </Button>
                    )}
                    <Button variant="outline" onClick={() => notInterested(selected)} disabled={busy}>
                      Not interested
                    </Button>
                  </div>
                </div>
              )}
            </>
          )}
        </DialogContent>
      </Dialog>
    </section>
  );
}

function ServicesDialog({
  services,
  onClose,
  onSaved,
}: {
  services: StreamingService[];
  onClose: () => void;
  onSaved: () => void;
}) {
  const [chosen, setChosen] = useState(() => services.filter((s) => s.selected).map((s) => s.key));
  const [saving, setSaving] = useState(false);

  const save = async () => {
    setSaving(true);
    try {
      await apiFetch("/upcoming/services", { method: "PUT", body: JSON.stringify({ services: chosen }) });
      onSaved();
    } catch {
      toast.error("Couldn't save your services");
      setSaving(false);
    }
  };

  return (
    <Dialog open onOpenChange={onClose}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Your streaming services</DialogTitle>
          <DialogDescription>
            Coming soon and For You will look at what's new on these.
          </DialogDescription>
        </DialogHeader>
        <div className="flex flex-wrap gap-2">
          {services.map((s) => {
            const on = chosen.includes(s.key);
            return (
              <Button
                key={s.key}
                type="button"
                size="sm"
                variant={on ? "default" : "outline"}
                aria-pressed={on}
                onClick={() => setChosen((prev) => (on ? prev.filter((k) => k !== s.key) : [...prev, s.key]))}
              >
                {on && "✓ "}
                {s.name}
              </Button>
            );
          })}
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={onClose}>Cancel</Button>
          <Button onClick={save} disabled={saving}>{saving ? "Saving…" : "Save"}</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
