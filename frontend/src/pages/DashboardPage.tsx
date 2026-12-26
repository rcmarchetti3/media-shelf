import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { useAuth } from "@/lib/auth";
import { apiFetch } from "@/lib/api";
import { playedAgo } from "@/lib/plays";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { ShelfGrid } from "@/components/ShelfGrid";
import { RecordSearch } from "@/components/RecordSearch";
import { NavIcon } from "@/components/NavIcon";
import { collectionNavItems } from "@/components/layout/nav-items";
import { useTurntable } from "@/hooks/useTurntable";
import { minutesLeft } from "@/lib/tuneshine";
import { WANT_STATUSES } from "@/lib/statuses";
import type { CollectionItem, CollectionStats, Play } from "@/lib/types";

/** Enough plays that a full plank survives deduping repeat spins of one record. */
const RECENT_PLAYS = 18;

/** One cover per record, newest play first, so a record you spun twice shows once. */
function playedShelf(plays: Play[]) {
  const seen = new Set<string>();
  return plays
    .filter((p) => !seen.has(p.item_id) && seen.add(p.item_id))
    .map((p) => ({ id: p.item_id, title: p.title, image_url: p.image_url, media_type: "vinyl" as const }));
}

export function DashboardPage() {
  const { user } = useAuth();
  const [stats, setStats] = useState<CollectionStats | null>(null);
  const [recent, setRecent] = useState<CollectionItem[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const turntable = useTurntable(RECENT_PLAYS);

  useEffect(() => {
    Promise.all([
      apiFetch<CollectionStats>("/collection/stats"),
      apiFetch<{ items: CollectionItem[] }>(
        `/collection/?sort_by=added_at&sort_order=desc&page_size=12&${WANT_STATUSES.map((s) => `exclude_status=${s}`).join("&")}`
      ),
    ])
      .then(([statsData, collectionData]) => {
        setStats(statsData);
        setRecent(collectionData.items);
      })
      .catch(() => {})
      .finally(() => setIsLoading(false));
  }, []);

  // "All" becomes the total; media types you don't collect stay off the strip
  const plaques = collectionNavItems
    .map((item) => ({
      ...item,
      to: item.type === "all" ? "/collection" : `/collection?type=${item.type}`,
      count: item.type === "all" ? stats?.total ?? 0 : stats?.[item.type] ?? 0,
    }))
    .filter((p) => p.type === "all" || p.count > 0);

  const played = useMemo(() => playedShelf(turntable.recent), [turntable.recent]);
  const lastPlay = turntable.recent[0];
  const { showing } = turntable.tuneshine;
  const hasVinyl = (stats?.vinyl ?? 0) > 0;

  return (
    <div className="space-y-8">
      <div className="space-y-4">
        <h1 className="text-2xl font-bold tracking-tight sm:text-3xl">
          Welcome back, {user?.display_name?.split(" ")[0]}
        </h1>

        {/* One row of small nameplates: scrolls sideways on a phone, wraps on wider screens */}
        <div className="-mx-4 flex gap-2 overflow-x-auto px-4 pb-1 [scrollbar-width:none] sm:mx-0 sm:flex-wrap sm:overflow-visible sm:px-0 [&::-webkit-scrollbar]:hidden">
          {isLoading
            ? Array.from({ length: 5 }).map((_, i) => (
                <Skeleton key={i} className="h-8 w-24 shrink-0 rounded-lg" />
              ))
            : plaques.map((p) => (
                <Link
                  key={p.type}
                  to={p.to}
                  aria-label={`${p.label}: ${p.count}`}
                  className="stat-plaque stat-plaque-link inline-flex shrink-0 items-center gap-2 rounded-lg px-3 py-1.5"
                >
                  <NavIcon name={p.icon} className="h-4 w-4 text-primary-foreground/60" />
                  <span className="text-xs font-semibold uppercase tracking-wider text-primary-foreground/70">
                    {p.label}
                  </span>
                  <span className="text-sm font-bold tabular-nums text-primary-foreground">
                    {p.count.toLocaleString()}
                  </span>
                </Link>
              ))}
        </div>

        <div className="flex flex-wrap gap-2">
          <Link to="/up-next" className="glass-pill glass-pill-action">
            <NavIcon name="Heart" className="h-4 w-4 text-primary" />
            Up Next
          </Link>
          <Link to="/year-review" className="glass-pill glass-pill-action">
            <NavIcon name="Calendar" className="h-4 w-4 text-primary" />
            Year in review
          </Link>
        </div>
      </div>

      {hasVinyl && (
        <section className="space-y-4">
          <div className="flex items-center justify-between">
            <h2 className="text-xl font-semibold">On the turntable</h2>
            <Link to="/turntable" className="text-sm text-muted-foreground hover:text-primary">
              Pick something
            </Link>
          </div>

          {showing && (
            <div className="flex items-center justify-between gap-4 text-sm">
              <p className="min-w-0 truncate text-muted-foreground">
                On the Tuneshine:{" "}
                <span className="font-medium text-foreground">{showing.title}</span>
                {" · "}clears in {minutesLeft(showing.clears_at)} min
              </p>
              <Button variant="outline" size="sm" onClick={turntable.tuneshine.stop}>
                Stop
              </Button>
            </div>
          )}

          <RecordSearch
            records={turntable.records}
            onPick={turntable.play}
            placeholder="Putting a record on? Search to log it…"
          />

          {!turntable.loaded ? (
            <Skeleton className="aspect-[6/1] w-full rounded-lg" />
          ) : played.length > 0 ? (
            <div className="space-y-2">
              <ShelfGrid items={played} maxRows={1} />
              {lastPlay && (
                <p className="text-sm text-muted-foreground">
                  Last played{" "}
                  <Link to={`/collection/${lastPlay.item_id}`} className="text-foreground hover:text-primary">
                    {lastPlay.title}
                  </Link>{" "}
                  · {lastPlay.artist}, {playedAgo(lastPlay.played_at)}
                </p>
              )}
            </div>
          ) : (
            <p className="text-sm text-muted-foreground">
              Nothing logged yet. Search above when you put a record on.
            </p>
          )}
        </section>
      )}

      <section>
        <div className="mb-4 flex items-center justify-between">
          <h2 className="text-xl font-semibold">Recently Added</h2>
          <Link
            to="/collection"
            className="text-sm text-muted-foreground hover:text-primary"
          >
            View all
          </Link>
        </div>
        {isLoading ? (
          <div className="grid grid-cols-2 gap-4 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-6">
            {Array.from({ length: 6 }).map((_, i) => (
              <Skeleton key={i} className="aspect-square rounded-lg" />
            ))}
          </div>
        ) : recent.length === 0 ? (
          <Card>
            <CardContent className="flex flex-col items-center justify-center py-12 text-center">
              <p className="text-muted-foreground">
                Your collection is empty.
              </p>
              <Link
                to="/search"
                className="mt-2 text-sm text-primary hover:underline"
              >
                Start searching to add items
              </Link>
            </CardContent>
          </Card>
        ) : (
          <ShelfGrid items={recent} />
        )}
      </section>
    </div>
  );
}
