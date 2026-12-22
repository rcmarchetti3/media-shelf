import type { UpcomingInfo } from "./types";

/** Sections with a Coming soon shelf: what streaming services carry. */
const UPCOMING_TYPES = ["movie", "show", "documentary"];

export function hasUpcoming(mediaType: string): boolean {
  return UPCOMING_TYPES.includes(mediaType);
}

/** "2027-01-09" as a local calendar day; new Date(string) would read it as UTC. */
function localDay(date: string): Date {
  const [y, m, d] = date.split("-").map(Number);
  return new Date(y, m - 1, d);
}

function isOut(date: string): boolean {
  return localDay(date) <= new Date();
}

/** Short label for the cover: "Jan 9", or "Out now". */
export function upcomingTag(u: UpcomingInfo): string {
  if (isOut(u.date)) return "Out now";
  return localDay(u.date).toLocaleDateString(undefined, { month: "short", day: "numeric" });
}

/** "Netflix · Season 2" */
export function upcomingNote(u: UpcomingInfo): string {
  const where =
    u.date_kind === "theaters" ? "In theaters" : u.date_kind === "digital" ? "Digital release" : u.services.join(", ");
  return u.season && u.season > 1 ? `${where} · Season ${u.season}` : where;
}

/** "Season 2 comes to Netflix on Friday, January 9." */
export function upcomingLine(u: UpcomingInfo): string {
  const day = localDay(u.date).toLocaleDateString(undefined, { weekday: "long", month: "long", day: "numeric" });
  const services = u.services.join(" and ");
  const out = isOut(u.date);
  if (u.date_kind === "theaters")
    return `${out ? "Opened" : "Opens"} in theaters on ${day}. No ${services} date yet.`;
  if (u.date_kind === "digital")
    return `${out ? "Released" : "Releases"} digitally on ${day}. It may be a rental before it's on ${services}.`;
  const what = u.season && u.season > 1 ? `Season ${u.season}` : "";
  if (out) return `${what || "Out"}${what ? " is out" : ""} now on ${services}, since ${day}.`;
  return `${what ? `${what} comes` : "Comes"} to ${services} on ${day}.`;
}
