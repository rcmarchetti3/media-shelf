import { useCallback, useEffect, useMemo, useState } from "react";
import { toast } from "sonner";
import { ApiError } from "@/lib/api";
import { getStatusIcon, getStatusLabel } from "@/lib/statuses";
import { getYear, monthOf, monthPickIso, MONTHS, setFinished, type YearData, type YearReviewItem } from "@/lib/year";
import { ShelfGrid } from "@/components/ShelfGrid";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";

const TYPE_LABELS: Record<string, string> = {
  show: "TV Shows",
  movie: "Movies",
  documentary: "Documentaries",
  book: "Books",
  audiobook: "Audiobooks",
  game: "Games",
  vinyl: "Vinyl",
};
const TYPE_ORDER = Object.keys(TYPE_LABELS);

function byType(items: YearReviewItem[]) {
  const groups = new Map<string, YearReviewItem[]>();
  for (const t of TYPE_ORDER) groups.set(t, []);
  for (const i of items) groups.get(i.media_type)?.push(i);
  return [...groups.entries()].filter(([, list]) => list.length > 0);
}

export function YearReviewPage() {
  const thisYear = new Date().getFullYear();
  const [year, setYear] = useState(thisYear);
  const [data, setData] = useState<YearData | null>(null);
  const [selected, setSelected] = useState<YearReviewItem | null>(null);
  const [month, setMonth] = useState(1);
  const [saving, setSaving] = useState(false);

  const load = useCallback(async () => {
    try {
      setData(await getYear(year));
    } catch (e) {
      toast.error(e instanceof ApiError ? e.message : "Couldn't load your year");
    }
  }, [year]);

  useEffect(() => {
    setSelected(null);
    load();
  }, [load]);

  const inList = useMemo(() => new Set(data?.review.dated.map((i) => i.id)), [data]);

  function choose(item: YearReviewItem) {
    setSelected(item);
    setMonth(item.finished_at ? monthOf(item.finished_at) : 1);
  }

  async function save(iso: string | null) {
    if (!selected) return;
    setSaving(true);
    try {
      await setFinished(selected.id, iso);
      toast.success(iso ? `Added to ${year}` : `Removed from ${year}`);
      setSelected(null);
      await load();
    } catch {
      toast.error("Couldn't save that");
    } finally {
      setSaving(false);
    }
  }

  const totals = data ? TYPE_ORDER.filter((t) => data.totals[t as keyof YearData["totals"]]) : [];

  return (
    <div className="space-y-8">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="font-heading text-2xl font-bold tracking-tight sm:text-3xl">Year in review</h1>
          <p className="text-muted-foreground">
            What you finished, dropped, are still into, and added to your records in {year}. This is the list your website shows.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <Button variant="outline" size="sm" onClick={() => setYear((y) => y - 1)} aria-label="Previous year">‹</Button>
          <span className="font-heading text-lg font-bold tabular-nums">{year}</span>
          <Button variant="outline" size="sm" onClick={() => setYear((y) => y + 1)} disabled={year >= thisYear} aria-label="Next year">›</Button>
        </div>
      </div>

      {data && (
        <p className="text-sm">
          {totals.length === 0
            ? "Nothing in this year yet."
            : totals.map((t) => `${data.totals[t as keyof YearData["totals"]]} ${TYPE_LABELS[t]}`).join(" · ")}
        </p>
      )}

      {data && (
        <section className="space-y-4">
          <div>
            <h2 className="font-heading text-xl font-bold tracking-tight">In your {year} list</h2>
            <p className="text-sm text-muted-foreground">Tap an item to change its month or take it out. Records you added this year show on the website too.</p>
          </div>
          {data.review.dated.length === 0 && <p className="text-sm">Nothing dated in {year} yet.</p>}
          {byType(data.review.dated).map(([type, items]) => (
            <div key={type} className="space-y-2">
              <h3 className="text-xs font-semibold uppercase tracking-wide">{TYPE_LABELS[type]} · {items.length}</h3>
              <ShelfGrid items={items} onSelect={choose} />
            </div>
          ))}
        </section>
      )}

      {data && data.review.import_day.length > 0 && (
        <section className="space-y-4">
          <div>
            <h2 className="font-heading text-xl font-bold tracking-tight">From your first import</h2>
            <p className="text-sm text-muted-foreground">
              These came in with the March 10 import, so there's no date to go on. Did you finish any of them in {year}? Tap one to add it.
            </p>
          </div>
          {byType(data.review.import_day).map(([type, items]) => (
            <div key={type} className="space-y-2">
              <h3 className="text-xs font-semibold uppercase tracking-wide">{TYPE_LABELS[type]} · {items.length}</h3>
              <ShelfGrid items={items} onSelect={choose} />
            </div>
          ))}
        </section>
      )}

      {selected && (
        <div className="sticky bottom-4 z-20">
        <Card>
          <CardContent className="flex flex-wrap items-center gap-3 pt-6">
            <div className="min-w-0 flex-1">
              <div className="font-medium">{selected.title}</div>
              <div className="text-sm">
                {getStatusIcon(selected.status) && <span aria-hidden>{getStatusIcon(selected.status)} </span>}
                {selected.status ? getStatusLabel(selected.status) : "No status"}
              </div>
            </div>
            <label className="flex items-center gap-2 text-sm">
              Month
              <select
                className="h-8 rounded-lg border border-input bg-background px-2 text-sm"
                value={month}
                onChange={(e) => setMonth(Number(e.target.value))}
              >
                {MONTHS.map((m, i) => (
                  <option key={m} value={i + 1}>{m}</option>
                ))}
              </select>
            </label>
            <Button size="sm" disabled={saving} onClick={() => save(monthPickIso(year, month))}>
              {inList.has(selected.id) ? "Change month" : `Add to ${year}`}
            </Button>
            {inList.has(selected.id) && selected.removable && (
              <Button size="sm" variant="outline" disabled={saving} onClick={() => save(null)}>
                Remove from {year}
              </Button>
            )}
            {inList.has(selected.id) && !selected.removable && (
              <span className="text-sm">In because you added it this year. Change its status to leave it out.</span>
            )}
            <Button size="sm" variant="ghost" onClick={() => setSelected(null)}>Cancel</Button>
          </CardContent>
        </Card>
        </div>
      )}
    </div>
  );
}
