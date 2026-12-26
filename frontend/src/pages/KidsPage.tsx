import { useCallback, useEffect, useState } from "react";
import { Link, Navigate } from "react-router-dom";
import { toast } from "sonner";
import { DownloadButton } from "@/components/DownloadButton";
import { Segmented } from "@/components/Segmented";
import { ShelfGrid } from "@/components/ShelfGrid";
import { ShelfSections } from "@/components/ShelfSections";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Skeleton } from "@/components/ui/skeleton";
import { useKidsShelf } from "@/hooks/useKidsShelf";
import { ACTIVE_STATES, stateLabel, type DownloadStatus } from "@/lib/downloads";
import {
  downloadForKids,
  fetchKidsItems,
  fetchKidsStatus,
  KIDS_TYPES,
  possessive,
  removeForKids,
  type KidsItem,
} from "@/lib/kids";

const REFRESH_MS = 60_000;
const FILTERS = [{ value: "all", label: "All" }, ...KIDS_TYPES];

export function KidsPage() {
  const shelf = useKidsShelf();
  if (shelf && !shelf.enabled) return <Navigate to="/collection" replace />;
  if (!shelf) return null;
  return <Shelf name={shelf.name} />;
}

function Shelf({ name }: { name: string }) {
  const [items, setItems] = useState<KidsItem[] | null>(null);
  const [failed, setFailed] = useState(false);
  const [status, setStatus] = useState<DownloadStatus | null>(null);
  const [filter, setFilter] = useState("all");
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [removing, setRemoving] = useState(false);

  // Download status is a nice-to-have; the page works without it
  const checkStatus = useCallback(() => fetchKidsStatus().then(setStatus).catch(() => {}), []);

  useEffect(() => {
    fetchKidsItems().then(setItems).catch(() => setFailed(true));
    checkStatus();
  }, [checkStatus]);

  const active = Object.values(status?.states ?? {}).some((s) => ACTIVE_STATES.includes(s));
  useEffect(() => {
    if (!active) return;
    const timer = window.setInterval(checkStatus, REFRESH_MS);
    return () => window.clearInterval(timer);
  }, [active, checkStatus]);

  const shown = (items ?? [])
    .filter((i) => filter === "all" || i.media_type === filter)
    .map((i) => ({ ...i, tag: stateLabel(status?.states[i.id], status?.progress[i.id]) }));
  const selected = items?.find((i) => i.id === selectedId) ?? null;
  const state = selected ? status?.states[selected.id] : undefined;
  const overview = selected?.metadata.overview ?? selected?.metadata.description;
  const addPath = `/search?for=kids${filter === "all" ? "" : `&type=${filter}`}`;

  const remove = async (item: KidsItem) => {
    setRemoving(true);
    try {
      await removeForKids(item.id);
      setItems((prev) => prev && prev.filter((i) => i.id !== item.id));
      setSelectedId(null);
      toast.success(`Took "${item.title}" off ${possessive(name)} shelf`);
    } catch {
      toast.error("Couldn't remove it");
    } finally {
      setRemoving(false);
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="text-2xl font-bold tracking-tight sm:text-3xl">{possessive(name)} shelf</h1>
          <p className="text-muted-foreground">
            Shows and movies you add here download to {possessive(name)} Plex library.
          </p>
        </div>
        <Link to={addPath}>
          <Button className="w-full sm:w-auto">Add for {name}</Button>
        </Link>
      </div>

      <ShelfSections value="kids" />

      <div>
        <Segmented label="Type" value={filter} options={FILTERS} onChange={setFilter} />
      </div>

      {failed ? (
        <p className="text-muted-foreground">Couldn't load {possessive(name)} shelf. Try again in a bit.</p>
      ) : !items ? (
        <div className="grid grid-cols-3 gap-4 md:grid-cols-6" role="status" aria-label="Loading">
          {Array.from({ length: 6 }).map((_, i) => (
            <Skeleton key={i} className="aspect-[92/136] rounded-[2px]" />
          ))}
        </div>
      ) : shown.length === 0 ? (
        <Card>
          <CardContent className="flex flex-col items-center justify-center py-12 text-center">
            <p className="text-foreground">Nothing here yet.</p>
            <Link to={addPath} className="mt-2 text-sm text-primary hover:underline">
              Find something for {name}
            </Link>
          </CardContent>
        </Card>
      ) : (
        <ShelfGrid items={shown} onSelect={(i) => setSelectedId(i.id)} />
      )}

      <Dialog open={!!selected} onOpenChange={() => setSelectedId(null)}>
        <DialogContent className="max-w-lg">
          {selected && (
            <>
              <DialogHeader>
                <DialogTitle>{selected.title}</DialogTitle>
                <DialogDescription>
                  {state === "elsewhere"
                    ? "Already in the main library, so it wasn't downloaded again."
                    : `On ${possessive(name)} shelf`}
                </DialogDescription>
              </DialogHeader>
              <div className="flex gap-4">
                {selected.image_url && (
                  <img
                    src={selected.image_url}
                    alt=""
                    className="h-40 w-28 rounded-[2px] object-cover shadow-[var(--shadow-cover)]"
                  />
                )}
                <p className="max-h-40 min-w-0 flex-1 overflow-y-auto text-sm leading-relaxed text-muted-foreground">
                  {typeof overview === "string" && overview ? overview : "No description yet."}
                </p>
              </div>
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  {state && (
                    <DownloadButton
                      itemId={selected.id}
                      title={selected.title}
                      state={state}
                      progress={status?.progress[selected.id]}
                      fixEnabled={status?.fix_enabled}
                      onFixed={checkStatus}
                      request={downloadForKids}
                      onRequested={(next) =>
                        setStatus((prev) => prev && { ...prev, states: { ...prev.states, [selected.id]: next } })
                      }
                    />
                  )}
                </div>
                <Button variant="outline" size="sm" onClick={() => remove(selected)} disabled={removing}>
                  {removing ? "Removing…" : "Remove from shelf"}
                </Button>
              </div>
              {selected.media_type !== "book" && (
                <p className="text-sm text-muted-foreground">Removing it here leaves the download and Plex alone.</p>
              )}
            </>
          )}
        </DialogContent>
      </Dialog>
    </div>
  );
}
