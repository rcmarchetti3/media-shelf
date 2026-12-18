import { useCallback, useEffect, useMemo, useState, type FormEvent } from "react";
import { toast } from "sonner";
import { Link } from "react-router-dom";
import { X } from "lucide-react";
import { apiFetch, ApiError } from "@/lib/api";
import { logPlay, playedAgo, undoablePlayToast } from "@/lib/plays";
import type { AskJob, Play, TurntablePick, TurntableRecord } from "@/lib/types";
import { ShelfGrid } from "@/components/ShelfGrid";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { useTuneshine } from "@/hooks/useTuneshine";
import { minutesLeft } from "@/lib/tuneshine";

const POLL_MS = 2000;
const MAX_MATCHES = 8;

function toShelf(r: TurntableRecord) {
  return { id: r.id, title: r.title, image_url: r.image_url, media_type: "vinyl" as const };
}

export function TurntablePage() {
  const [mood, setMood] = useState("");
  const [jobId, setJobId] = useState<string | null>(null);
  const [result, setResult] = useState<AskJob | null>(null);
  const [records, setRecords] = useState<TurntableRecord[]>([]);
  const [recent, setRecent] = useState<Play[]>([]);
  const [query, setQuery] = useState("");
  const tuneshine = useTuneshine();

  const loadLists = useCallback(() => {
    apiFetch<TurntableRecord[]>("/turntable/records").then(setRecords).catch(() => {});
    apiFetch<Play[]>("/plays?limit=10").then(setRecent).catch(() => {});
  }, []);

  useEffect(() => {
    loadLists();
  }, [loadLists]);

  // Picking runs in the background on the server; check back until it's done
  useEffect(() => {
    if (!jobId) return;
    const timer = setInterval(() => {
      apiFetch<AskJob>(`/turntable/ask/${jobId}`)
        .then((job) => {
          if (job.status === "pending") return;
          setJobId(null);
          if (job.status === "done") setResult(job);
          else toast.error("Couldn't pick right now. Try again.");
        })
        .catch((e) => {
          setJobId(null);
          toast.error(e instanceof ApiError ? e.message : "Couldn't pick right now. Try again.");
        });
    }, POLL_MS);
    return () => clearInterval(timer);
  }, [jobId]);

  const ask = async (e: FormEvent) => {
    e.preventDefault();
    if (jobId) return;
    setResult(null);
    try {
      const { job_id } = await apiFetch<{ job_id: string }>("/turntable/ask", {
        method: "POST",
        body: JSON.stringify({ mood }),
      });
      setJobId(job_id);
    } catch (err) {
      toast.error(err instanceof ApiError ? err.message : "Couldn't pick right now. Try again.");
    }
  };

  const play = async (record: TurntableRecord) => {
    try {
      const logged = await logPlay(record.id);
      setQuery("");
      loadLists();
      undoablePlayToast(logged, () => {
        loadLists();
        tuneshine.refresh();
      });
    } catch (err) {
      toast.error(err instanceof ApiError ? err.message : "Couldn't log that play");
      return;
    }
    await tuneshine.show(record.id);
  };

  const setStatus = (id: string, status: string) =>
    apiFetch(`/collection/${id}`, { method: "PATCH", body: JSON.stringify({ status }) });

  // Marks the record Letting go so it's never suggested again; Undo puts it back
  const letGo = async (pick: TurntablePick) => {
    const { item } = pick;
    try {
      await setStatus(item.id, "letting_go");
    } catch (err) {
      toast.error(err instanceof ApiError ? err.message : "Couldn't change that record");
      return;
    }
    setResult((r) => r && { ...r, picks: r.picks.filter((p) => p.item.id !== item.id) });
    toast(`${item.title} won't be suggested again`, {
      duration: 10_000,
      action: {
        label: "Undo",
        onClick: () => {
          setStatus(item.id, "owned")
            .then(() =>
              setResult((r) => {
                if (!r || r.picks.some((p) => p.item.id === item.id)) return r;
                return { ...r, picks: [...r.picks, pick] };
              }),
            )
            .catch(() => toast.error("Couldn't undo that"));
        },
      },
    });
  };

  const removePlay = async (p: Play) => {
    try {
      await apiFetch(`/plays/${p.id}`, { method: "DELETE" });
      setRecent((list) => list.filter((x) => x.id !== p.id));
      toast(`Removed ${p.title} from your plays`);
      loadLists();
      tuneshine.refresh();
    } catch (err) {
      toast.error(err instanceof ApiError ? err.message : "Couldn't remove that play");
    }
  };

  const matches = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return [];
    return records
      .filter((r) => `${r.artist} ${r.title}`.toLowerCase().includes(q))
      .slice(0, MAX_MATCHES);
  }, [query, records]);

  const picks = result?.picks ?? [];

  return (
    <div className="space-y-8">
      <div>
        <h1 className="text-2xl font-bold tracking-tight sm:text-3xl">Turntable</h1>
        <p className="text-muted-foreground">
          Pick something from your own shelf, and keep track of what you put on.
        </p>
      </div>

      <section className="space-y-4">
        <h2 className="text-xl font-semibold">What should I play?</h2>
        <form onSubmit={ask} className="flex gap-2">
          <Input
            value={mood}
            onChange={(e) => setMood(e.target.value)}
            maxLength={200}
            placeholder="mellow, rainy morning…"
            aria-label="Your mood"
            disabled={!!jobId}
          />
          <Button type="submit" disabled={!!jobId}>
            {jobId ? "Picking…" : "Pick"}
          </Button>
        </form>
        <p className="text-sm text-muted-foreground">
          {jobId
            ? "Picking from your shelf… this can take up to a minute."
            : "Leave it blank to be surprised."}
        </p>

        {result?.message && <p className="text-sm text-muted-foreground">{result.message}</p>}

        {picks.length > 0 && (
          <>
            <ShelfGrid items={picks.map((p) => toShelf(p.item))} />
            <ul className="space-y-3">
              {picks.map((pick) => {
                const { item, reason } = pick;
                return (
                <li key={item.id} className="flex items-start justify-between gap-4">
                  <div className="min-w-0">
                    <Link to={`/collection/${item.id}`} className="font-medium hover:text-primary">
                      {item.title}
                    </Link>
                    <span className="text-muted-foreground"> · {item.artist}</span>
                    <p className="text-sm text-muted-foreground">
                      {reason ??
                        (item.last_played_at
                          ? `Last played ${playedAgo(item.last_played_at)}`
                          : "Never played")}
                    </p>
                  </div>
                  <div className="flex shrink-0 items-center gap-2">
                    <Button
                      variant="ghost"
                      size="sm"
                      onClick={() => letGo(pick)}
                      title="Marks this record Letting go"
                    >
                      Don't suggest this
                    </Button>
                    <Button variant="outline" size="sm" onClick={() => play(item)}>
                      Playing this
                    </Button>
                  </div>
                </li>
                );
              })}
            </ul>
          </>
        )}
      </section>

      <section className="space-y-3">
        <h2 className="text-xl font-semibold">Now playing</h2>
        {tuneshine.showing && (
          <div className="flex items-center justify-between gap-4 text-sm">
            <p className="min-w-0 truncate text-muted-foreground">
              On the Tuneshine:{" "}
              <span className="font-medium text-foreground">{tuneshine.showing.title}</span>
              {" · "}clears in {minutesLeft(tuneshine.showing.clears_at)} min
            </p>
            <Button variant="outline" size="sm" onClick={tuneshine.stop}>
              Stop
            </Button>
          </div>
        )}
        <Input
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="Search your records…"
          aria-label="Search your records"
        />
        {query.trim() &&
          (matches.length > 0 ? (
            <ul className="divide-y divide-border">
              {matches.map((r) => (
                <li key={r.id}>
                  <button
                    type="button"
                    onClick={() => play(r)}
                    className="flex w-full items-center gap-3 py-2 text-left transition-colors hover:text-primary"
                  >
                    {r.image_url ? (
                      <img src={r.image_url} alt="" className="size-10 rounded-[2px] object-cover" />
                    ) : (
                      <div className="size-10 rounded-[2px] bg-muted" />
                    )}
                    <span className="min-w-0 flex-1 truncate">
                      {r.title}
                      <span className="text-muted-foreground"> · {r.artist}</span>
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          ) : (
            <p className="text-sm text-muted-foreground">No records match that.</p>
          ))}
      </section>

      <section className="space-y-3">
        <h2 className="text-xl font-semibold">Recently played</h2>
        {recent.length > 0 ? (
          <ul className="space-y-2">
            {recent.map((p) => (
              <li key={p.id} className="flex items-center justify-between gap-4">
                <Link to={`/collection/${p.item_id}`} className="min-w-0 truncate hover:text-primary">
                  {p.title}
                  <span className="text-muted-foreground"> · {p.artist}</span>
                </Link>
                <span className="flex shrink-0 items-center gap-2 text-sm text-muted-foreground">
                  {playedAgo(p.played_at)}
                  <Button
                    variant="ghost"
                    size="icon-xs"
                    onClick={() => removePlay(p)}
                    aria-label={`Remove ${p.title} from recently played`}
                    title="Remove this play"
                  >
                    <X />
                  </Button>
                </span>
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-sm text-muted-foreground">Nothing logged yet.</p>
        )}
      </section>
    </div>
  );
}
