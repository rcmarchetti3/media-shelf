import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, type KeyboardEvent } from "react";
import { ChevronLeft, ChevronRight } from "lucide-react";
import { Button } from "@/components/ui/button";
import { filed, scaleAt, slotWidth, spineOffset, spineText, spotOf, turn, SPINE } from "@/lib/rack";
import type { TurntableRecord } from "@/lib/types";

type RecordRackProps = {
  records: TurntableRecord[];
  /** The record to start at. */
  startId?: string;
  /** Logs a play. */
  onPlay: (record: TurntableRecord) => Promise<unknown>;
};

const MIN_SLEEVE = 220;
const MAX_SLEEVE = 290;

/**
 * Your records standing edge-on along a shelf, titles on their spines, parting in the middle.
 * The wide-screen half of the iPhone app's Turntable rack. Click a sleeve to log it as playing.
 * One stop for the Tab key; the arrow keys, Home and End move along it.
 */
export function RecordRack({ records, startId, onPlay }: RecordRackProps) {
  const crate = useMemo(() => filed(records), [records]);
  const scroller = useRef<HTMLDivElement>(null);
  const sleeves = useRef(new Map<string, HTMLButtonElement>());
  const [sleeve, setSleeve] = useState(MAX_SLEEVE);
  const [busy, setBusy] = useState(false);
  const [activeId, setActiveId] = useState<string | null>(null);
  const [ends, setEnds] = useState({ start: true, end: false });
  const slot = slotWidth(sleeve);

  // Straight to the elements: every sleeve turns a little on every scrolled pixel, too often for React
  const pose = useCallback(() => {
    const box = scroller.current;
    if (!box) return;
    const width = box.clientWidth;
    // A few records sit in the middle of the shelf rather than filling it
    const inset = Math.max((width - crate.length * slot) / 2, 0);
    crate.forEach((record, i) => {
      const el = sleeves.current.get(record.id);
      if (!el) return;
      const spot = spotOf(inset + (i + 0.5) * slot - box.scrollLeft, width);
      const key = `${spot.toFixed(4)}/${sleeve}`;
      if (el.dataset.pose === key) return;
      el.dataset.pose = key;
      const onLeft = spot < 0;
      const scale = scaleAt(spot);
      const spine = spineOffset(spot, slot);
      const place = (x: number) => slot / 2 + (x - slot / 2) * scale;
      // Smaller sleeves still stand on the plank, a touch further back
      const drop = (1 - scale) * sleeve * 0.4;
      const face = el.children[0] as HTMLElement;
      face.style.transformOrigin = onLeft ? "0 50%" : "100% 50%";
      face.style.transform =
        `translate(${place(onLeft ? spine + SPINE : spine) - (onLeft ? 0 : sleeve)}px, ${drop}px) scale(${scale}) ` +
        `perspective(${sleeve * 2.9}px) rotateY(${turn(spot, sleeve, slot)}deg)`;
      (el.children[1] as HTMLElement).style.transform = `translate(${place(spine)}px, ${drop}px) scale(${scale})`;
    });
    const start = box.scrollLeft <= 1;
    const end = box.scrollLeft >= box.scrollWidth - width - 1;
    setEnds((e) => (e.start === start && e.end === end ? e : { start, end }));
  }, [crate, sleeve, slot]);

  // When the window or the sleeves change size, the record in the middle stays in the middle
  const middle = useRef<number | null>(null);
  const recentre = useCallback(() => {
    const box = scroller.current;
    if (box && middle.current !== null) box.scrollLeft = middle.current * slot - box.clientWidth / 2;
    pose();
  }, [pose, slot]);

  useLayoutEffect(recentre, [recentre]);

  useEffect(() => {
    const box = scroller.current;
    if (!box) return;
    let frame = 0;
    const onScroll = () => {
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(() => {
        middle.current = (box.scrollLeft + box.clientWidth / 2) / slot;
        pose();
      });
    };
    const resize = new ResizeObserver(() => {
      setSleeve(Math.round(Math.min(Math.max(box.clientWidth * 0.3, MIN_SLEEVE), MAX_SLEEVE)));
      recentre();
    });
    resize.observe(box);
    box.addEventListener("scroll", onScroll, { passive: true });
    return () => {
      cancelAnimationFrame(frame);
      resize.disconnect();
      box.removeEventListener("scroll", onScroll);
    };
  }, [pose, recentre, slot]);

  const bring = useCallback(
    (index: number, behavior: ScrollBehavior) => {
      const box = scroller.current;
      const calm = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
      // An instant move is remembered here: its scroll event can lose the race with a resize
      if (behavior === "instant") middle.current = index + 0.5;
      box?.scrollTo({ left: (index + 0.5) * slot - box.clientWidth / 2, behavior: calm ? "instant" : behavior });
    },
    [slot]
  );

  // Once, on the first record we're given: after that the rack stays where you left it
  const placed = useRef(false);
  useEffect(() => {
    if (placed.current || !startId) return;
    placed.current = true;
    const index = crate.findIndex((r) => r.id === startId);
    if (index >= 0) bring(index, "instant");
  }, [startId, crate, bring]);

  const play = async (record: TurntableRecord) => {
    if (busy) return;
    setActiveId(record.id);
    setBusy(true);
    try {
      await onPlay(record);
    } finally {
      setBusy(false);
    }
  };

  const found = crate.findIndex((r) => r.id === (activeId ?? startId));
  const active = Math.max(found, 0);

  const onKeyDown = (e: KeyboardEvent) => {
    const last = crate.length - 1;
    const to = { ArrowLeft: active - 1, ArrowRight: active + 1, Home: 0, End: last }[e.key];
    if (to === undefined) return;
    e.preventDefault();
    const next = Math.min(Math.max(to, 0), last);
    setActiveId(crate[next].id);
    sleeves.current.get(crate[next].id)?.focus({ preventScroll: true });
    bring(next, "smooth");
  };

  const page = (way: 1 | -1) => {
    const box = scroller.current;
    const calm = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    box?.scrollBy({ left: way * box.clientWidth * 0.7, behavior: calm ? "instant" : "smooth" });
  };

  const overflows = !(ends.start && ends.end);

  return (
    <section className="space-y-3" aria-labelledby="rack-heading">
      <div className="flex items-end justify-between gap-4">
        <div>
          <h2 id="rack-heading" className="text-xl font-semibold">Your records</h2>
          <p className="text-sm text-muted-foreground">Click one to log it as playing.</p>
        </div>
        {overflows && (
          <div className="flex gap-2">
            <Button variant="outline" size="icon" aria-label="Earlier records" disabled={ends.start} onClick={() => page(-1)}>
              <ChevronLeft />
            </Button>
            <Button variant="outline" size="icon" aria-label="Later records" disabled={ends.end} onClick={() => page(1)}>
              <ChevronRight />
            </Button>
          </div>
        )}
      </div>
      <div className="rack" style={{ "--sleeve": `${sleeve}px`, "--slot": `${slot}px`, "--spine": `${SPINE}px` } as React.CSSProperties}>
        <div ref={scroller} className="rack-scroller" onKeyDown={onKeyDown}>
          <div className="rack-row">
            {crate.map((record, i) => (
              <button
                key={record.id}
                ref={(el) => {
                  if (el) sleeves.current.set(record.id, el);
                  else sleeves.current.delete(record.id);
                }}
                type="button"
                className="rack-sleeve"
                tabIndex={i === active ? 0 : -1}
                aria-label={`${spineText(record)}, log a play`}
                title={spineText(record)}
                onFocus={() => setActiveId(record.id)}
                onClick={() => play(record)}
              >
                <span className="rack-face">
                  {record.image_url ? <img src={record.image_url} alt="" loading="lazy" draggable={false} /> : record.title[0]}
                </span>
                <span className="rack-spine">
                  {record.image_url && <img src={record.image_url} alt="" loading="lazy" draggable={false} />}
                  <span className="rack-title">{spineText(record)}</span>
                </span>
              </button>
            ))}
          </div>
        </div>
      </div>
    </section>
  );
}
