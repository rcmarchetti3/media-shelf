import { useEffect, useMemo, useRef, useState, useSyncExternalStore, type FormEvent } from "react";
import { toast } from "sonner";
import { Link, useSearchParams } from "react-router-dom";
import { X } from "lucide-react";
import { apiFetch, ApiError } from "@/lib/api";
import { playedAgo } from "@/lib/plays";
import type { AskJob, SavedPicks, TurntablePick, TurntableRecord } from "@/lib/types";
import { ShelfGrid } from "@/components/ShelfGrid";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { RecordRack } from "@/components/RecordRack";
import { RecordSearch } from "@/components/RecordSearch";
import { useTurntable } from "@/hooks/useTurntable";
import { minutesLeft } from "@/lib/tuneshine";

const POLL_MS = 2000;
/** Plays fetched: enough to count a week of listening; the list shows the newest few. */
const PLAY_HISTORY = 100;
const RECENT_SHOWN = 10;
const WEEK_MS = 7 * 86_400_000;
const MOODS = ["Mellow", "Upbeat", "Late night", "Sunday morning", "Something I haven't played in a while"];

function toShelf(r: TurntableRecord) {
  return { id: r.id, title: r.title, image_url: r.image_url, media_type: "vinyl" as const };
}

/** Never played first, then the longest since a play. Letting go records are on their way out, so they're left off. */
function gatheringDust(records: TurntableRecord[]) {
  const at = (r: TurntableRecord) => (r.last_played_at ? new Date(r.last_played_at).getTime() : -Infinity);
  return records.filter((r) => r.suggestable !== false).sort((a, b) => at(a) - at(b));
}

/** The sleeve with its disc slid out. The label is the cover art; it turns while it's playing. */
function Platter({ title, imageUrl, spinning }: { title: string; imageUrl: string | null; spinning: boolean }) {
  return (
    <div className="np-stage" aria-hidden="true">
      <div className={`np-disc ${spinning ? "np-spin" : ""}`}>
        <div className="np-label">{imageUrl && <img src={imageUrl} alt="" />}</div>
      </div>
      <div className="np-sleeve">{imageUrl ? <img src={imageUrl} alt="" /> : title[0]}</div>
    </div>
  );
}

const WIDE = "(min-width: 768px)";

/** Whether there's room for the record rack. Not hidden with CSS, so phones never load its covers. */
function useWide() {
  return useSyncExternalStore(onWideChange, () => window.matchMedia(WIDE).matches);
}

function onWideChange(changed: () => void) {
  const query = window.matchMedia(WIDE);
  query.addEventListener("change", changed);
  return () => query.removeEventListener("change", changed);
}

function Plaque({ label, value }: { label: string; value: number }) {
  return (
    <div className="stat-plaque inline-flex shrink-0 items-center gap-2 rounded-lg px-3 py-1.5">
      <span className="text-xs font-semibold uppercase tracking-wider text-primary-foreground/70">{label}</span>
      <span className="text-sm font-bold tabular-nums text-primary-foreground">{value.toLocaleString()}</span>
    </div>
  );
}

export function TurntablePage() {
  const [mood, setMood] = useState("");
  const [jobId, setJobId] = useState<string | null>(null);
  // The picks on screen: the saved set on arrival, replaced only when a new ask finishes
  const [result, setResult] = useState<SavedPicks | null>(null);
  const [askedMood, setAskedMood] = useState("");
  // "This week" is measured from when the page opened; render stays pure
  const [openedAt] = useState(() => Date.now());
  const wide = useWide();
  const { records, recent, loaded, play, removePlay, tuneshine } = useTurntable(PLAY_HISTORY);

  // "Spin this" from the iPhone widget opens /turntable?spin=<record id>: log it once, like a search pick
  const [params, setParams] = useSearchParams();
  const spinId = params.get("spin");
  const spun = useRef(false);
  useEffect(() => {
    if (!spinId || !loaded || spun.current) return;
    spun.current = true;
    const record = records.find((r) => r.id === spinId);
    if (record) void play(record);
    else toast.error("That record isn't on your shelf");
    setParams((p) => {
      p.delete("spin");
      return p;
    }, { replace: true });
  }, [spinId, loaded, records, play, setParams]);

  // Last time's picks; don't let a slow load overwrite a newer ask
  useEffect(() => {
    apiFetch<SavedPicks | null>("/turntable/picks")
      .then((saved) => saved && setResult((r) => r ?? saved))
      .catch(() => {});
  }, []);

  // Picking runs in the background on the server; check back until it's done
  useEffect(() => {
    if (!jobId) return;
    const timer = setInterval(() => {
      apiFetch<AskJob>(`/turntable/ask/${jobId}`)
        .then((job) => {
          if (job.status === "pending") return;
          setJobId(null);
          if (job.status === "done")
            setResult({
              mood: askedMood,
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
  }, [jobId, askedMood]);

  const ask = async (text: string) => {
    if (jobId) return;
    setAskedMood(text.trim());
    try {
      const { job_id } = await apiFetch<{ job_id: string }>("/turntable/ask", {
        method: "POST",
        body: JSON.stringify({ mood: text }),
      });
      setJobId(job_id);
    } catch (err) {
      toast.error(err instanceof ApiError ? err.message : "Couldn't pick right now. Try again.");
    }
  };

  const submit = (e: FormEvent) => {
    e.preventDefault();
    ask(mood);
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

  const chooseMood = (m: string) => {
    setMood(m);
    ask(m);
  };

  const byId = useMemo(() => new Map(records.map((r) => [r.id, r])), [records]);
  const { showing } = tuneshine;
  const lastPlay = recent[0];

  // On the Tuneshine wins; otherwise the last thing you logged sits on the platter, still
  const heroId = showing?.item_id ?? lastPlay?.item_id;
  const hero = heroId
    ? {
        id: heroId,
        title: showing?.title ?? lastPlay.title,
        artist: showing?.artist ?? lastPlay.artist,
        // The last play's cover only stands in when it's the same record
        image_url:
          byId.get(heroId)?.image_url ?? (lastPlay?.item_id === heroId ? lastPlay.image_url : null),
      }
    : null;
  const heroRecord = heroId ? byId.get(heroId) : undefined;

  const weekAgo = openedAt - WEEK_MS;
  const thisWeek = recent.filter((p) => new Date(p.played_at).getTime() >= weekAgo).length;
  const neverPlayed = records.filter((r) => !r.last_played_at).length;
  const dusty = useMemo(() => gatheringDust(records).slice(0, 12).map(toShelf), [records]);
  const picks = result?.picks ?? [];

  return (
    <div className="space-y-6">
      <div className="space-y-3">
        <div>
          <h1 className="text-2xl font-bold tracking-tight sm:text-3xl">Turntable</h1>
          <p className="text-muted-foreground">
            Pick something from your own shelf, and keep track of what you put on.
          </p>
        </div>
        {loaded && records.length > 0 && (
          <div className="-mx-4 flex gap-2 overflow-x-auto px-4 pb-1 [scrollbar-width:none] sm:mx-0 sm:flex-wrap sm:px-0 [&::-webkit-scrollbar]:hidden">
            <Plaque label="Spins this week" value={thisWeek} />
            <Plaque label="Records" value={records.length} />
            <Plaque label="Never played" value={neverPlayed} />
          </div>
        )}
      </div>

      {/* Like the iPhone app: the rack needs a wide screen, so phones go straight to the rest */}
      {wide && loaded && records.length > 0 && <RecordRack records={records} startId={heroId} onPlay={play} />}

      {/* Below xl: one column in the order you use it. xl (1280+, room beside the sidebar): two columns.
          The column wrappers are `contents` on phones so their sections can interleave by order. */}
      <div className="flex flex-col gap-10 xl:grid xl:grid-cols-[minmax(0,3fr)_minmax(0,2fr)] xl:items-start xl:gap-12">
        <div className="contents xl:flex xl:flex-col xl:gap-10">
          {/* Now spinning */}
          <section className="order-1 space-y-5">
            {hero ? (
              <div className="flex items-center gap-4 sm:gap-6">
                {/* Side by side at every width: stacked, the platter pushed the search below the fold on phones */}
                <Platter title={hero.title} imageUrl={hero.image_url} spinning={!!showing} />
                <div className="min-w-0 flex-1 space-y-1">
                  <p className="text-xs font-semibold uppercase tracking-wider text-primary">
                    {showing ? "Now spinning" : `Last played ${lastPlay ? playedAgo(lastPlay.played_at) : ""}`}
                  </p>
                  <Link
                    to={`/collection/${hero.id}`}
                    className="line-clamp-2 font-heading text-xl font-bold leading-tight tracking-tight hover:text-primary sm:text-2xl lg:text-3xl"
                  >
                    {hero.title}
                  </Link>
                  <p className="text-muted-foreground">{hero.artist}</p>
                  {showing && (
                    <p className="text-sm text-muted-foreground">
                      On the Tuneshine · clears in {minutesLeft(showing.clears_at)} min
                    </p>
                  )}
                  <div className="flex gap-2 pt-1 sm:pt-2">
                    {showing ? (
                      <Button variant="outline" size="sm" onClick={tuneshine.stop}>
                        Stop
                      </Button>
                    ) : (
                      heroRecord && (
                        <Button variant="outline" size="sm" onClick={() => play(heroRecord)}>
                          Play it again
                        </Button>
                      )
                    )}
                  </div>
                </div>
              </div>
            ) : (
              loaded && (
                <p className="text-muted-foreground">
                  {records.length
                    ? "Nothing on the platter yet. Search below when you put a record on."
                    : "Add some vinyl to your collection and it'll show up here."}
                </p>
              )
            )}
            {records.length > 0 && (
              <div className="space-y-2">
                <h2 className="text-sm font-medium">Putting something on?</h2>
                <RecordSearch records={records} onPick={play} />
              </div>
            )}
          </section>

          {/* Recently played */}
          <section className="order-3 space-y-3">
            <h2 className="text-xl font-semibold">Recently played</h2>
            {recent.length > 0 ? (
              <ul className="divide-y divide-border">
                {recent.slice(0, RECENT_SHOWN).map((p) => (
                  <li key={p.id} className="flex items-center gap-3 py-2">
                    {p.image_url ? (
                      <img src={p.image_url} alt="" className="size-10 shrink-0 rounded-[2px] object-cover" />
                    ) : (
                      <div className="size-10 shrink-0 rounded-[2px] bg-muted" />
                    )}
                    <Link to={`/collection/${p.item_id}`} className="min-w-0 flex-1 truncate hover:text-primary">
                      {p.title}
                      <span className="text-muted-foreground"> · {p.artist}</span>
                    </Link>
                    <span className="flex shrink-0 items-center gap-1 text-sm text-muted-foreground">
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

        <div className="contents xl:flex xl:flex-col xl:gap-10">
          {/* What should I play? */}
          <section className="order-2 space-y-4">
            <h2 className="text-xl font-semibold">What should I play?</h2>
            <form onSubmit={submit} className="flex gap-2">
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
            <div className="flex flex-wrap gap-2">
              {MOODS.map((m) => (
                <Button
                  key={m}
                  type="button"
                  variant="outline"
                  size="sm"
                  className="rounded-full"
                  disabled={!!jobId}
                  onClick={() => chooseMood(m)}
                >
                  {m}
                </Button>
              ))}
            </div>
            {jobId ? (
              <p className="flex items-center gap-3 text-sm text-muted-foreground" role="status">
                <span className="size-5 shrink-0 animate-spin rounded-full border-2 border-primary border-t-transparent motion-reduce:animate-none" />
                Pulling records off your shelf… this can take up to a minute.
              </p>
            ) : (
              !result && <p className="text-sm text-muted-foreground">Leave it blank to be surprised.</p>
            )}

            {result && (
              <p className="text-sm text-muted-foreground">
                Picked {result.created_at ? playedAgo(result.created_at) : "earlier"}
                {result.mood ? <> for <span className="text-foreground">{result.mood}</span></> : " to surprise you"}
                {jobId && " · new picks on the way"}
              </p>
            )}
            {result?.message && <p className="text-sm text-muted-foreground">{result.message}</p>}

            {picks.length > 0 && (
              <ul className="space-y-4">
                {picks.map((pick) => {
                  const { item, reason } = pick;
                  return (
                  <li key={item.id} className="flex items-start gap-3">
                    <Link to={`/collection/${item.id}`} className="shrink-0">
                      {item.image_url ? (
                        <img
                          src={item.image_url}
                          alt=""
                          className="size-16 rounded-[2px] object-cover shadow-[var(--shadow-cover)]"
                        />
                      ) : (
                        <div className="grid size-16 place-items-center rounded-[2px] bg-muted font-heading text-xl font-bold">
                          {item.title[0]}
                        </div>
                      )}
                    </Link>
                    <div className="min-w-0 flex-1 space-y-1">
                      <p className="truncate">
                        <Link to={`/collection/${item.id}`} className="font-medium hover:text-primary">
                          {item.title}
                        </Link>
                        <span className="text-muted-foreground"> · {item.artist}</span>
                      </p>
                      <p className="text-sm text-muted-foreground">
                        {reason ??
                          (item.last_played_at ? `Last played ${playedAgo(item.last_played_at)}` : "Never played")}
                      </p>
                      <div className="flex flex-wrap gap-2">
                        <Button variant="outline" size="sm" onClick={() => play(item)}>
                          Playing this
                        </Button>
                        <Button
                          variant="ghost"
                          size="sm"
                          onClick={() => letGo(pick)}
                          title="Marks this record Letting go"
                        >
                          Don't suggest this
                        </Button>
                      </div>
                    </div>
                  </li>
                  );
                })}
              </ul>
            )}
          </section>

          {/* Gathering dust */}
          {dusty.length > 0 && (
            <section className="order-4 space-y-3">
              <div>
                <h2 className="text-xl font-semibold">Gathering dust</h2>
                <p className="text-sm text-muted-foreground">Never played, or the longest since you did.</p>
              </div>
              <ShelfGrid items={dusty} maxRows={1} />
            </section>
          )}
        </div>
      </div>
    </div>
  );
}
