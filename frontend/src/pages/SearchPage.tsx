import { useState, useEffect, useCallback } from "react";
import { Navigate, useNavigate, useSearchParams } from "react-router-dom";
import { apiFetch, ApiError } from "@/lib/api";
import { Input } from "@/components/ui/input";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Card, CardContent } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { Badge } from "@/components/ui/badge";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Label } from "@/components/ui/label";
import { toast } from "sonner";
import type { SearchResult, SearchResponse, MediaType } from "@/lib/types";
import { canSeeInTheaters, getStatusesForType, getDefaultStatusForType, WANT_STATUSES } from "@/lib/statuses";
import { useKidsShelf } from "@/hooks/useKidsShelf";
import { addForKids, describeAdded, KIDS_TYPES, possessive } from "@/lib/kids";
import { RawgCredit } from "@/components/RawgCredit";
import { NavIcon } from "@/components/NavIcon";
import { TheaterFields } from "@/components/TheaterFields";
import { finishedAtFor } from "@/lib/theaters";
import { localDateOf } from "@/lib/year";

const MEDIA_TABS: { value: MediaType; label: string }[] = [
  { value: "vinyl", label: "Vinyl" },
  { value: "book", label: "Books" },
  { value: "movie", label: "Movies" },
  { value: "show", label: "Shows" },
  { value: "game", label: "Games" },
];

function emptyAddForm(mediaType: string) {
  return { status: getDefaultStatusForType(mediaType), rating: "", seen_in_theaters: false, day: localDateOf(new Date().toISOString()), theater: "" };
}

function useDebounce<T>(value: T, delay: number): T {
  const [debounced, setDebounced] = useState(value);
  useEffect(() => {
    const timer = setTimeout(() => setDebounced(value), delay);
    return () => clearTimeout(timer);
  }, [value, delay]);
  return debounced;
}

// Map collection media types to the available search tabs
function toSearchTab(type: string): MediaType {
  if (type === "documentary") return "movie";
  if (type === "audiobook") return "book";
  if ((["vinyl", "book", "movie", "show", "game"] as string[]).includes(type)) return type as MediaType;
  return "vinyl";
}

/** `/search`, or `/search?for=kids` to add to the child's section instead. */
export function SearchPage() {
  const [searchParams] = useSearchParams();
  const kids = useKidsShelf();
  if (searchParams.get("for") !== "kids") return <Search key="own" />;
  if (!kids) return null;
  return kids.enabled ? <Search key="kids" kidsName={kids.name} /> : <Navigate to="/search" replace />;
}

function Search({ kidsName }: { kidsName?: string }) {
  const [searchParams] = useSearchParams();
  const navigate = useNavigate();
  const tabs = kidsName ? KIDS_TYPES : MEDIA_TABS;
  const requestedTab = toSearchTab(searchParams.get("type") ?? "vinyl");
  const initialTab = tabs.some((t) => t.value === requestedTab) ? requestedTab : tabs[0].value;
  const [query, setQuery] = useState("");
  const [tab, setTab] = useState<MediaType>(initialTab);
  const [results, setResults] = useState<SearchResult[]>([]);
  const [isLoading, setIsLoading] = useState(false);
  const [page, setPage] = useState(1);
  const [totalPages, setTotalPages] = useState(0);
  const [selected, setSelected] = useState<SearchResult | null>(null);
  const [addForm, setAddForm] = useState(() => emptyAddForm(initialTab));
  const [isAdding, setIsAdding] = useState(false);

  const debouncedQuery = useDebounce(query, 300);

  const search = useCallback(async () => {
    if (!debouncedQuery.trim()) {
      setResults([]);
      setTotalPages(0);
      return;
    }
    setIsLoading(true);
    try {
      const endpoint =
        tab === "book" ? "books" :
        tab === "vinyl" ? "vinyl" :
        tab === "movie" ? "movies" :
        tab === "game" ? "games" : "shows";
      const data = await apiFetch<SearchResponse>(
        `/search/${endpoint}?q=${encodeURIComponent(debouncedQuery)}&page=${page}`
      );
      setResults(data.results);
      setTotalPages(data.total_pages);
    } catch (err) {
      if (err instanceof ApiError && err.status === 503) {
        toast.error("API key not configured for this media type");
      } else {
        toast.error("Search failed. Please try again.");
      }
      setResults([]);
    } finally {
      setIsLoading(false);
    }
  }, [debouncedQuery, tab, page]);

  useEffect(() => {
    search();
  }, [search]);

  useEffect(() => {
    setPage(1);
    setResults([]);
  }, [tab, debouncedQuery]);

  // Each title starts fresh, so nothing picked for the last one carries over
  const openResult = (result: SearchResult) => {
    setAddForm(emptyAddForm(tab));
    setSelected(result);
  };

  const handleAdd = async () => {
    if (!selected) return;
    setIsAdding(true);
    try {
      // For shows, auto-populate total_seasons from TMDB's seasons_count field
      const metadata = { ...(selected.metadata ?? {}) };
      if (tab === "show" && metadata.seasons_count != null && metadata.total_seasons == null) {
        metadata.total_seasons = metadata.seasons_count;
      }

      await apiFetch("/collection/", {
        method: "POST",
        body: JSON.stringify({
          media_type: tab,
          external_id: selected.external_id,
          title: selected.title,
          image_url: selected.image_url,
          metadata,
          status: addForm.status,
          rating: addForm.rating ? parseInt(addForm.rating) : null,
          ...(addForm.seen_in_theaters
            ? { seen_in_theaters: true, theater: addForm.theater, finished_at: finishedAtFor(addForm.day) }
            : {}),
        }),
      });
      toast.success(`Added "${selected.title}" to your collection`);
      setSelected(null);
    } catch (err) {
      if (err instanceof ApiError && err.status === 409) {
        // Want-list items live on Up Next and don't show on the Collection page
        const { item_id, status } = err.body as { item_id: string; status: string | null };
        const where = status && WANT_STATUSES.includes(status) ? "Up Next" : "your collection";
        toast.info(`"${selected.title}" is already in ${where}`, {
          action: { label: "Open", onClick: () => navigate(`/collection/${item_id}`) },
        });
        setSelected(null);
      } else {
        toast.error("Failed to add item");
      }
    } finally {
      setIsAdding(false);
    }
  };

  const handleAddForKids = async (name: string) => {
    if (!selected) return;
    setIsAdding(true);
    try {
      const added = await addForKids(selected, tab);
      if (added.error) toast.error(`Added, but the download didn't start: ${added.error}`);
      else toast.success(describeAdded(added, name));
      setSelected(null);
    } catch (err) {
      toast.error(err instanceof ApiError ? err.message : "Failed to add item");
    } finally {
      setIsAdding(false);
    }
  };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-3xl font-bold tracking-tight">{kidsName ? `Add for ${kidsName}` : "Search"}</h1>
        <p className="text-muted-foreground">
          {kidsName
            ? `Shows and movies start downloading to ${possessive(kidsName)} Plex library when you add them.`
            : "Find media to add to your collection."}
        </p>
      </div>

      <div className="max-w-md">
        <Input
          placeholder={kidsName ? "Search for a title..." : "Search for titles, artists, authors..."}
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          autoFocus
        />
      </div>

      <Tabs value={tab} onValueChange={(v) => setTab(v as MediaType)}>
        <TabsList>
          {tabs.map((t) => (
            <TabsTrigger key={t.value} value={t.value}>
              {t.label}
            </TabsTrigger>
          ))}
        </TabsList>

        {tabs.map((t) => (
          <TabsContent key={t.value} value={t.value}>
            {isLoading ? (
              <div className="grid gap-4 sm:grid-cols-2 md:grid-cols-3 lg:grid-cols-4 xl:grid-cols-5">
                {Array.from({ length: 10 }).map((_, i) => (
                  <Skeleton key={i} className="aspect-[3/4] rounded-lg" />
                ))}
              </div>
            ) : results.length === 0 ? (
              <div className="py-12 text-center text-muted-foreground">
                {debouncedQuery
                  ? "No results found."
                  : "Type something to search."}
              </div>
            ) : (
              <>
                <div className="grid gap-4 sm:grid-cols-2 md:grid-cols-3 lg:grid-cols-4 xl:grid-cols-5">
                  {results.map((result) => (
                    <Card
                      key={result.external_id}
                      className="cursor-pointer overflow-hidden transition-colors hover:bg-accent"
                      onClick={() => openResult(result)}
                    >
                      <div className="aspect-[3/4] bg-muted flex items-center justify-center">
                        {result.image_url ? (
                          <img
                            src={result.image_url}
                            alt={result.title}
                            className="h-full w-full object-cover"
                          />
                        ) : (
                          <span className="text-4xl text-muted-foreground">
                            {result.title[0]}
                          </span>
                        )}
                      </div>
                      <CardContent className="p-3">
                        <p className="truncate text-sm font-medium">
                          {result.title}
                        </p>
                        {result.subtitle && (
                          <p className="truncate text-xs text-muted-foreground">
                            {result.subtitle}
                          </p>
                        )}
                      </CardContent>
                    </Card>
                  ))}
                </div>

                {results.some((r) => r.metadata?.source === "rawg") && (
                  <RawgCredit className="pt-4 text-center" />
                )}

                {totalPages > 1 && (
                  <div className="flex items-center justify-center gap-2 pt-6">
                    <Button
                      variant="outline"
                      size="sm"
                      disabled={page <= 1}
                      onClick={() => setPage((p) => p - 1)}
                    >
                      Previous
                    </Button>
                    <span className="text-sm text-muted-foreground">
                      Page {page} of {totalPages}
                    </span>
                    <Button
                      variant="outline"
                      size="sm"
                      disabled={page >= totalPages}
                      onClick={() => setPage((p) => p + 1)}
                    >
                      Next
                    </Button>
                  </div>
                )}
              </>
            )}
          </TabsContent>
        ))}
      </Tabs>

      <Dialog open={!!selected} onOpenChange={() => setSelected(null)}>
        <DialogContent className="max-w-lg">
          {selected && (
            <>
              <DialogHeader>
                <DialogTitle>{selected.title}</DialogTitle>
              </DialogHeader>
              <div className="flex gap-4">
                {selected.image_url && (
                  <img
                    src={selected.image_url}
                    alt={selected.title}
                    className="h-40 w-28 rounded-md object-cover"
                  />
                )}
                <div className="flex-1 space-y-2">
                  {selected.subtitle && (
                    <p className="text-sm text-muted-foreground">
                      {selected.subtitle}
                    </p>
                  )}
                  {selected.year && (
                    <Badge variant="secondary">{selected.year}</Badge>
                  )}
                </div>
              </div>
              {!kidsName && <div className="grid grid-cols-2 gap-4 pt-2">
                <div className="space-y-2">
                  <Label>Status</Label>
                  <Select
                    value={addForm.status}
                    onValueChange={(v) =>
                      setAddForm((prev) => {
                        const status = v ?? getDefaultStatusForType(tab);
                        return {
                          ...prev,
                          status,
                          // Not watched yet means not seen in theaters either
                          seen_in_theaters: prev.seen_in_theaters && !WANT_STATUSES.includes(status),
                        };
                      })
                    }
                  >
                    <SelectTrigger>
                      <SelectValue>
                        {getStatusesForType(tab).find((s) => s.value === addForm.status)?.label ?? addForm.status}
                      </SelectValue>
                    </SelectTrigger>
                    <SelectContent>
                      {getStatusesForType(tab).map((s) => (
                        <SelectItem key={s.value} value={s.value}>
                          {s.label}
                        </SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                </div>
                <div className="space-y-2">
                  <Label>Rating</Label>
                  <Select
                    value={addForm.rating}
                    onValueChange={(v) =>
                      setAddForm((prev) => ({ ...prev, rating: v ?? "" }))
                    }
                  >
                    <SelectTrigger>
                      <SelectValue placeholder="None">
                        {addForm.rating ? `${"★".repeat(parseInt(addForm.rating))}` : "None"}
                      </SelectValue>
                    </SelectTrigger>
                    <SelectContent>
                      <SelectItem value="">None</SelectItem>
                      <SelectItem value="1">★</SelectItem>
                      <SelectItem value="2">★★</SelectItem>
                      <SelectItem value="3">★★★</SelectItem>
                      <SelectItem value="4">★★★★</SelectItem>
                      <SelectItem value="5">★★★★★</SelectItem>
                    </SelectContent>
                  </Select>
                </div>
                {canSeeInTheaters(tab) && (
                  <Button
                    type="button"
                    variant={addForm.seen_in_theaters ? "secondary" : "outline"}
                    className="col-span-2"
                    aria-pressed={addForm.seen_in_theaters}
                    onClick={() =>
                      setAddForm((prev) => ({
                        ...prev,
                        seen_in_theaters: !prev.seen_in_theaters,
                        status: prev.seen_in_theaters ? prev.status : "watched",
                      }))
                    }
                  >
                    <NavIcon name="Ticket" className={addForm.seen_in_theaters ? "h-4 w-4 text-primary" : "h-4 w-4"} />
                    {addForm.seen_in_theaters && "✓ "}Saw it in theaters
                  </Button>
                )}
                {addForm.seen_in_theaters && (
                  <div className="col-span-2">
                    <TheaterFields
                      day={addForm.day}
                      theater={addForm.theater}
                      onChange={(next) => setAddForm((prev) => ({ ...prev, ...next }))}
                    />
                  </div>
                )}
              </div>}
              <Button
                className="w-full"
                onClick={() => (kidsName ? handleAddForKids(kidsName) : handleAdd())}
                disabled={isAdding}
              >
                {isAdding
                  ? "Adding..."
                  : !kidsName
                    ? "Add to Collection"
                    : tab === "book"
                      ? `Add to ${possessive(kidsName)} shelf`
                      : "Add and download"}
              </Button>
            </>
          )}
        </DialogContent>
      </Dialog>
    </div>
  );
}
