import { useId, useMemo, useState, type KeyboardEvent } from "react";
import { Input } from "@/components/ui/input";
import { cn } from "@/lib/utils";
import type { TurntableRecord } from "@/lib/types";

const MAX_MATCHES = 8;

type RecordSearchProps = {
  records: TurntableRecord[];
  /** Called when a match is chosen. The box clears once it resolves, unless it returns false. */
  onPick: (record: TurntableRecord) => Promise<boolean | void> | boolean | void;
  placeholder?: string;
};

/**
 * Type an artist or title, then tap a match, or use ↑/↓ and Enter (Esc clears).
 * Used by the Turntable page and the dashboard.
 */
export function RecordSearch({ records, onPick, placeholder = "Search your records…" }: RecordSearchProps) {
  const [query, setQuery] = useState("");
  const [active, setActive] = useState(0);
  const [busy, setBusy] = useState(false);
  const listId = useId();

  const matches = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return [];
    return records
      .filter((r) => `${r.artist} ${r.title}`.toLowerCase().includes(q))
      .slice(0, MAX_MATCHES);
  }, [query, records]);

  // One pick at a time, so a double tap or a held Enter can't log the same record twice
  const pick = async (record: TurntableRecord) => {
    if (busy) return;
    setBusy(true);
    try {
      if ((await onPick(record)) !== false) setQuery("");
    } finally {
      setBusy(false);
    }
  };

  const onKeyDown = (e: KeyboardEvent<HTMLInputElement>) => {
    if (e.key === "ArrowDown" && matches.length) {
      e.preventDefault();
      setActive((i) => (i + 1) % matches.length);
    } else if (e.key === "ArrowUp" && matches.length) {
      e.preventDefault();
      setActive((i) => (i - 1 + matches.length) % matches.length);
    } else if (e.key === "Enter" && matches[active]) {
      e.preventDefault();
      pick(matches[active]);
    } else if (e.key === "Escape") {
      setQuery("");
    }
  };

  const open = query.trim().length > 0;

  return (
    <div className="space-y-3">
      <Input
        value={query}
        onChange={(e) => {
          setQuery(e.target.value);
          setActive(0);
        }}
        onKeyDown={onKeyDown}
        placeholder={placeholder}
        aria-label="Search your records"
        role="combobox"
        aria-expanded={open && matches.length > 0}
        aria-controls={listId}
        aria-activedescendant={open && matches[active] ? `${listId}-${active}` : undefined}
        autoComplete="off"
      />
      {open &&
        (matches.length > 0 ? (
          <ul id={listId} role="listbox" className="divide-y divide-border">
            {matches.map((r, i) => (
              <li key={r.id} id={`${listId}-${i}`} role="option" aria-selected={i === active}>
                <button
                  type="button"
                  tabIndex={-1}
                  disabled={busy}
                  onClick={() => pick(r)}
                  onMouseEnter={() => setActive(i)}
                  className={cn(
                    "flex w-full items-center gap-3 rounded-md px-2 py-2 text-left transition-colors",
                    // An outline, not a fill: muted text drops to 3.6:1 on `muted`
                    i === active ? "text-primary ring-1 ring-inset ring-primary/50" : "hover:text-primary"
                  )}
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
                  {i === active && (
                    <kbd className="hidden shrink-0 text-xs text-muted-foreground md:inline">Enter to log</kbd>
                  )}
                </button>
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-sm text-muted-foreground">No records match that.</p>
        ))}
    </div>
  );
}
