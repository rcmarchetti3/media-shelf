import { useEffect, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { toast } from "sonner";
import { apiFetch, ApiError } from "@/lib/api";
import { playedAgo } from "@/lib/plays";
import { getStatusIcon, getStatusLabel } from "@/lib/statuses";
import type { SavedWatchPicks, WatchJob, WatchKind, WatchPick, WatchSource } from "@/lib/types";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { cn } from "@/lib/utils";

const POLL_MS = 2000;
const PROMPTS = ["Something light", "Under two hours", "Edge of my seat", "A comfort rewatch", "Something to binge"];

const KINDS: { value: WatchKind; label: string }[] = [
  { value: "any", label: "Either" },
  { value: "movie", label: "Movies" },
  { value: "show", label: "TV Shows" },
];
const SOURCES: { value: WatchSource; label: string }[] = [
  { value: "both", label: "Both" },
  { value: "mine", label: "From my list" },
  { value: "new", label: "Something new" },
];
const TYPE_LABEL: Record<string, string> = { movie: "Movie", show: "TV Show", documentary: "Documentary" };

function pickKey(p: WatchPick) {
  return p.item_id ?? `${p.media_type}:${p.external_id}`;
}

/** A small segmented switch, styled like Tabs: brass text and rule on the chosen one. */
function Segmented<T extends string>({
  label,
  options,
  value,
  onChange,
  disabled,
}: {
  label: string;
  options: { value: T; label: string }[];
  value: T;
  onChange: (v: T) => void;
  disabled?: boolean;
}) {
  return (
    <div role="radiogroup" aria-label={label} className="inline-flex h-8 items-center rounded-lg bg-muted p-[3px]">
      {options.map((o) => (
        <button
          key={o.value}
          type="button"
          role="radio"
          aria-checked={value === o.value}
          disabled={disabled}
          onClick={() => onChange(o.value)}
          className={cn(
            "h-full rounded-md border border-transparent px-2.5 text-sm font-medium whitespace-nowrap text-foreground/60 transition-colors outline-none focus-visible:border-ring focus-visible:ring-[3px] focus-visible:ring-ring/50 disabled:pointer-events-none disabled:opacity-50",
            value === o.value && "border-primary/30 bg-background text-primary",
          )}
        >
          {o.label}
        </button>
      ))}
    </div>
  );
}

/** Where a pick stands, with its status glyph whenever a status is named. */
function standing(p: WatchPick): string {
  if (!p.item_id) return ["New to you", TYPE_LABEL[p.media_type], p.year].filter(Boolean).join(" · ");
  const status = p.status ? `${getStatusIcon(p.status) ?? ""} ${getStatusLabel(p.status)}`.trim() : "";
  const parts = [status];
  if (p.status === "watching" && p.current_season)
    parts.push(`season ${p.current_season}${p.total_seasons ? ` of ${p.total_seasons}` : ""}`);
  else if (p.status === "want_to_watch" && p.source === "new") parts.push("just added");
  else if (p.status === "want_to_watch" && p.added_at) parts.push(`added ${playedAgo(p.added_at)}`);
  else if (p.status === "watched" || p.status === "completed") parts.push("a rewatch");
  parts.push(TYPE_LABEL[p.media_type]);
  return parts.filter(Boolean).join(" · ");
}

function Poster({ pick }: { pick: WatchPick }) {
  return pick.image_url ? (
    <img
      src={pick.image_url}
      alt=""
      className="aspect-[92/136] w-14 rounded-[2px] object-cover shadow-[var(--shadow-cover)]"
    />
  ) : (
    <div className="grid aspect-[92/136] w-14 place-items-center rounded-[2px] bg-muted font-heading text-xl font-bold">
      {pick.title[0]}
    </div>
  );
}

export function WatchPicker() {
  const [prompt, setPrompt] = useState("");
  const [kind, setKind] = useState<WatchKind>("any");
  const [source, setSource] = useState<WatchSource>("both");
  const [jobId, setJobId] = useState<string | null>(null);
  const [asked, setAsked] = useState<Pick<SavedWatchPicks, "prompt" | "kind" | "source"> | null>(null);
  const [result, setResult] = useState<SavedWatchPicks | null>(null);
  const [adding, setAdding] = useState<string | null>(null);

  // Last time's picks; don't let a slow load overwrite a newer ask
  useEffect(() => {
    apiFetch<SavedWatchPicks | null>("/watch/picks")
      .then((saved) => {
        if (!saved) return;
        setResult((r) => r ?? saved);
        setKind((k) => (k === "any" ? saved.kind : k));
        setSource((s) => (s === "both" ? saved.source : s));
      })
      .catch(() => {});
  }, []);

  // Picking runs in the background on the server; check back until it's done
  useEffect(() => {
    if (!jobId || !asked) return;
    const timer = setInterval(() => {
      apiFetch<WatchJob>(`/watch/ask/${jobId}`)
        .then((job) => {
          if (job.status === "pending") return;
          setJobId(null);
          if (job.status === "done")
            setResult({
              ...asked,
              created_at: new Date().toISOString(),
              picks: job.picks,
              fallback: job.fallback,
              message: job.message,
            });
          else toast.error("Couldn't pick right now. Try again.");
        })
        .catch((e) => {
          setJobId(null);
          toast.error(e instanceof ApiError ? e.message : "Couldn't pick right now. Try again.");
        });
    }, POLL_MS);
    return () => clearInterval(timer);
  }, [jobId, asked]);

  const ask = async (text: string) => {
    if (jobId) return;
    const request = { prompt: text.trim(), kind, source };
    setAsked(request);
    try {
      const { job_id } = await apiFetch<{ job_id: string }>("/watch/ask", {
        method: "POST",
        body: JSON.stringify(request),
      });
      setJobId(job_id);
    } catch (err) {
      toast.error(err instanceof ApiError ? err.message : "Couldn't pick right now. Try again.");
    }
  };

  const submit = (e: FormEvent) => {
    e.preventDefault();
    ask(prompt);
  };

  const updatePick = (key: string, change: Partial<WatchPick> | null) =>
    setResult(
      (r) =>
        r && {
          ...r,
          picks: change
            ? r.picks.map((p) => (pickKey(p) === key ? { ...p, ...change } : p))
            : r.picks.filter((p) => pickKey(p) !== key),
        },
    );

  const addToUpNext = async (pick: WatchPick) => {
    const key = pickKey(pick);
    setAdding(key);
    try {
      const item = await apiFetch<{ id: string }>("/collection/", {
        method: "POST",
        body: JSON.stringify({
          media_type: pick.media_type,
          external_id: pick.external_id,
          title: pick.title,
          image_url: pick.image_url,
          metadata: pick.metadata ?? {},
          status: "want_to_watch",
        }),
      });
      updatePick(key, { item_id: item.id, status: "want_to_watch" });
      toast.success(`Added ${pick.title} to Up Next`);
    } catch (err) {
      toast.error(err instanceof ApiError && err.status === 409 ? "Already in your collection" : "Couldn't add that");
    } finally {
      setAdding(null);
    }
  };

  // Same "Not interested" as For You: never suggested there or here again
  const notInterested = async (pick: WatchPick) => {
    const key = { media_type: pick.media_type, external_id: pick.external_id ?? "" };
    updatePick(pickKey(pick), null);
    try {
      await apiFetch("/recommendations/feedback", {
        method: "POST",
        body: JSON.stringify({ ...key, title: pick.title, kind: "not_interested" }),
      });
      toast(`Won't suggest ${pick.title} again`, {
        duration: 10_000,
        action: {
          label: "Undo",
          onClick: () =>
            apiFetch(`/recommendations/feedback?${new URLSearchParams(key)}`, { method: "DELETE" })
              .then(() => setResult((r) => r && { ...r, picks: [...r.picks, pick] }))
              .catch(() => toast.error("Couldn't undo that")),
        },
      });
    } catch {
      setResult((r) => r && { ...r, picks: [...r.picks, pick] });
      toast.error("Couldn't save that");
    }
  };

  const picks = result?.picks ?? [];
  const busy = !!jobId;

  return (
    <section className="space-y-4">
      <div>
        <h2 className="text-xl font-semibold">What should I watch?</h2>
        <p className="text-sm text-muted-foreground">
          Tell it what you're in the mood for. It picks from your Up Next, finds something new, or both.
        </p>
      </div>
      <form onSubmit={submit} className="flex max-w-2xl gap-2">
        <Input
          value={prompt}
          onChange={(e) => setPrompt(e.target.value)}
          maxLength={200}
          placeholder="a slow-burn thriller I can finish tonight…"
          aria-label="What you're in the mood for"
          disabled={busy}
        />
        <Button type="submit" disabled={busy}>
          {busy ? "Picking…" : "Pick"}
        </Button>
      </form>
      <div className="flex flex-wrap gap-2">
        <Segmented label="Movies or shows" options={KINDS} value={kind} onChange={setKind} disabled={busy} />
        <Segmented label="Where to look" options={SOURCES} value={source} onChange={setSource} disabled={busy} />
      </div>
      <div className="flex flex-wrap gap-2">
        {PROMPTS.map((p) => (
          <Button
            key={p}
            type="button"
            variant="outline"
            size="sm"
            className="rounded-full"
            disabled={busy}
            onClick={() => {
              setPrompt(p);
              ask(p);
            }}
          >
            {p}
          </Button>
        ))}
      </div>

      {busy ? (
        <p className="flex items-center gap-3 text-sm text-muted-foreground" role="status">
          <span className="size-5 shrink-0 animate-spin rounded-full border-2 border-primary border-t-transparent motion-reduce:animate-none" />
          Looking through your list and beyond… this can take a minute or two.
        </p>
      ) : (
        !result && <p className="text-sm text-muted-foreground">Leave it blank to be surprised.</p>
      )}

      {result && (
        <p className="text-sm text-muted-foreground">
          Picked {result.created_at ? playedAgo(result.created_at) : "earlier"}
          {result.prompt ? <> for <span className="text-foreground">{result.prompt}</span></> : " to surprise you"}
          {busy && " · new picks on the way"}
        </p>
      )}
      {result?.message && <p className="text-sm text-muted-foreground">{result.message}</p>}

      {picks.length > 0 && (
        <ul className="grid gap-x-8 gap-y-5 lg:grid-cols-2">
          {picks.map((pick) => {
            const key = pickKey(pick);
            const href = pick.item_id ? `/collection/${pick.item_id}` : null;
            return (
              <li key={key} className="flex items-start gap-3">
                {href ? (
                  <Link to={href} className="shrink-0">
                    <Poster pick={pick} />
                  </Link>
                ) : (
                  <div className="shrink-0">
                    <Poster pick={pick} />
                  </div>
                )}
                <div className="min-w-0 flex-1 space-y-1">
                  <p className="truncate font-medium">
                    {href ? (
                      <Link to={href} className="hover:text-primary">
                        {pick.title}
                      </Link>
                    ) : (
                      pick.title
                    )}
                  </p>
                  <p className="text-xs text-muted-foreground">{standing(pick)}</p>
                  <p className="text-sm text-muted-foreground">{pick.reason ?? pick.overview}</p>
                  {!pick.item_id && (
                    <div className="flex flex-wrap gap-2 pt-1">
                      <Button
                        variant="outline"
                        size="sm"
                        onClick={() => addToUpNext(pick)}
                        disabled={adding === key}
                      >
                        {adding === key ? "Adding…" : "Add to Up Next"}
                      </Button>
                      <Button variant="ghost" size="sm" onClick={() => notInterested(pick)}>
                        Not interested
                      </Button>
                    </div>
                  )}
                </div>
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}
