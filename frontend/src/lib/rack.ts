import type { TurntableRecord } from "./types";

/**
 * The numbers behind the Turntable's record rack. Same rules as RackGeometry in
 * ios/MediaShelf/Features/Turntable/RecordRack.swift, so the two look alike.
 * A spot runs from -1 (left edge) to 1 (right edge).
 */
export const SPINE = 15;
/** How much smaller a sleeve's far edge looks, roughly. */
const FAR_EDGE = 0.75;

const clamp = (n: number, low: number, high: number) => Math.min(Math.max(n, low), high);

export const slotWidth = (sleeve: number) => sleeve * 0.23;

export function spotOf(middle: number, width: number) {
  return width > 0 ? clamp((middle - width / 2) / (width / 2), -1, 1) : 0;
}

/** Degrees a sleeve is turned: edge-on in the middle, so its two faces swap out of sight. */
export function turn(spot: number, sleeve: number, slot: number) {
  const face = Math.max(slot - SPINE - 3, 1);
  const outermost = (Math.acos(Math.min(face / (sleeve * FAR_EDGE), 1)) * 180) / Math.PI;
  const degrees = 90 - (90 - outermost) * Math.min(Math.abs(spot) * 3, 1);
  return spot < 0 ? degrees : -degrees;
}

/** The spine is on the outer side, whichever half the sleeve stands in. */
export const spineOffset = (spot: number, slot: number) => clamp(0.5 + spot * 6, 0, 1) * (slot - SPINE);

/** Sleeves near the middle stand further back. */
export const scaleAt = (spot: number) => 0.84 + 0.16 * Math.abs(spot);

const startsWithArtist = (r: TurntableRecord) => !r.artist || r.title.startsWith(r.artist);

/** "Rumours · Fleetwood Mac". Many titles already start with the artist. */
export const spineText = (r: TurntableRecord) => (startsWithArtist(r) ? r.title : `${r.title} · ${r.artist}`);

/** Every record filed by artist, whichever field the artist is in. */
export function filed(records: TurntableRecord[]) {
  const key = (r: TurntableRecord) => (startsWithArtist(r) ? r.title : `${r.artist} ${r.title}`);
  return [...records].sort((a, b) => key(a).localeCompare(key(b), undefined, { numeric: true, sensitivity: "base" }));
}
