import { useEffect, useState } from "react";
import { Autocomplete } from "@base-ui/react/autocomplete";
import { Input } from "@/components/ui/input";
import { useDebounce } from "@/hooks/useDebounce";
import { apiFetch } from "@/lib/api";
import type { TheaterSuggestion } from "@/lib/types";

/** A theater name with suggestions: ones used before, then OpenStreetMap's. Any text is fine. */
export function TheaterInput({
  id,
  value,
  onChange,
}: {
  id: string;
  value: string;
  onChange: (value: string) => void;
}) {
  // Null until the field is used; picking a suggestion doesn't search for it again
  const [typed, setTyped] = useState<string | null>(null);
  const [results, setResults] = useState<TheaterSuggestion[]>([]);
  const query = useDebounce(typed, 350);

  useEffect(() => {
    if (query === null) return;
    const request = new AbortController();
    apiFetch<{ results: TheaterSuggestion[] }>(`/search/theaters?q=${encodeURIComponent(query.trim())}`, {
      signal: request.signal,
    })
      .then((res) => setResults(res.results))
      .catch(() => {
        if (!request.signal.aborted) setResults([]); // typing still works
      });
    return () => request.abort();
  }, [query]);

  return (
    <Autocomplete.Root
      items={results}
      mode="none"
      openOnInputClick
      value={value}
      itemToStringValue={(theater: TheaterSuggestion) => theater.value}
      onValueChange={(next, details) => {
        onChange(next);
        if (details.reason === "input-change") setTyped(next);
      }}
    >
      <Autocomplete.Input
        id={id}
        placeholder="e.g. AMC Lincoln Square"
        maxLength={200}
        onFocus={() => setTyped((prev) => prev ?? value)}
        render={<Input />}
      />
      <Autocomplete.Portal>
        <Autocomplete.Positioner sideOffset={4} className="isolate z-50 data-empty:hidden">
          <Autocomplete.Popup className="glass-menu max-h-(--available-height) w-(--anchor-width) min-w-56 overflow-y-auto rounded-xl text-popover-foreground ring-1 ring-foreground/10">
            <Autocomplete.List className="p-1">
              {(theater: TheaterSuggestion) => (
                <Autocomplete.Item
                  key={theater.value}
                  value={theater}
                  className="cursor-default rounded-md px-2 py-1.5 text-sm outline-none select-none data-highlighted:bg-accent data-highlighted:text-accent-foreground"
                >
                  <span className="block">{theater.name}</span>
                  {theater.place && <span className="block text-xs opacity-80">{theater.place}</span>}
                </Autocomplete.Item>
              )}
            </Autocomplete.List>
            {results.some((theater) => !theater.from_shelf) && (
              <p className="border-t border-border px-3 py-1.5 text-xs text-muted-foreground">
                Theaters ©{" "}
                <a
                  href="https://www.openstreetmap.org/copyright"
                  target="_blank"
                  rel="noopener noreferrer"
                  className="text-primary underline-offset-4 hover:underline"
                >
                  OpenStreetMap
                </a>
              </p>
            )}
          </Autocomplete.Popup>
        </Autocomplete.Positioner>
      </Autocomplete.Portal>
    </Autocomplete.Root>
  );
}
