export type MediaType =
  | "vinyl"
  | "book"
  | "audiobook"
  | "movie"
  | "documentary"
  | "show"
  | "game";

export interface StatusOption {
  value: string;
  label: string;
}

const VINYL_STATUSES: StatusOption[] = [
  { value: "owned", label: "Owned" },
  { value: "wishlist", label: "Wishlist" },
  { value: "letting_go", label: "Letting go" },
];

const BOOK_STATUSES: StatusOption[] = [
  { value: "reading", label: "Reading" },
  { value: "completed", label: "Completed" },
  { value: "wishlist", label: "Wishlist" },
  { value: "dropped", label: "Dropped" },
];

const MOVIE_STATUSES: StatusOption[] = [
  { value: "watched", label: "Watched" },
  { value: "want_to_watch", label: "Want to Watch" },
];

const SHOW_STATUSES: StatusOption[] = [
  { value: "watching", label: "Watching" },
  { value: "completed", label: "Completed" },
  { value: "want_to_watch", label: "Want to Watch" },
  { value: "dropped", label: "Dropped" },
];

const GAME_STATUSES: StatusOption[] = [
  { value: "playing", label: "Playing" },
  { value: "want_to_play", label: "Want to Play" },
  { value: "beat", label: "Beat" },
  { value: "dropped", label: "Dropped" },
];

export function getStatusesForType(mediaType: string): StatusOption[] {
  switch (mediaType) {
    case "vinyl":
      return VINYL_STATUSES;
    case "book":
    case "audiobook":
      return BOOK_STATUSES;
    case "movie":
    case "documentary":
      return MOVIE_STATUSES;
    case "show":
      return SHOW_STATUSES;
    case "game":
      return GAME_STATUSES;
    default:
      return VINYL_STATUSES;
  }
}

export function getDefaultStatusForType(mediaType: string): string {
  switch (mediaType) {
    case "vinyl":
      return "owned";
    case "book":
    case "audiobook":
      return "wishlist";
    case "movie":
    case "documentary":
      return "want_to_watch";
    case "show":
      return "want_to_watch";
    case "game":
      return "want_to_play";
    default:
      return "owned";
  }
}

/** The "don't have it yet" status for each type, used when adding a recommendation */
export function getWantStatusForType(mediaType: string): string {
  switch (mediaType) {
    case "movie":
    case "documentary":
    case "show":
      return "want_to_watch";
    case "game":
      return "want_to_play";
    default:
      return "wishlist";
  }
}

/** Every "don't have it yet" status; these items live on Up Next, not in the Collection */
export const WANT_STATUSES = ["want_to_watch", "want_to_play", "wishlist"];

/** All statuses across every type, for collection-wide filtering */
export const ALL_STATUSES: StatusOption[] = [
  { value: "owned", label: "Owned" },
  { value: "wishlist", label: "Wishlist" },
  { value: "reading", label: "Reading" },
  { value: "in_progress", label: "In Progress" },
  { value: "completed", label: "Completed" },
  { value: "dropped", label: "Dropped" },
  { value: "watched", label: "Watched" },
  { value: "want_to_watch", label: "Want to Watch" },
  { value: "watching", label: "Watching" },
  { value: "playing", label: "Playing" },
  { value: "want_to_play", label: "Want to Play" },
  { value: "beat", label: "Beat" },
  { value: "letting_go", label: "Letting go" },
];

/** Human-readable label for any status value */
export function getStatusLabel(status: string): string {
  return ALL_STATUSES.find((s) => s.value === status)?.label ?? status;
}

/** Types that play in theaters, so they get the "Saw it in theaters" mark */
export function canSeeInTheaters(mediaType: string): boolean {
  return mediaType === "movie" || mediaType === "documentary";
}

/** Status icon symbol for shelf display */
export function getStatusIcon(status: string | null): string | null {
  switch (status) {
    case "completed":
    case "watched":
    case "beat":
      return "✓";
    case "reading":
    case "watching":
    case "playing":
      return "▶";
    case "owned":
      return "●";
    case "wishlist":
    case "want_to_watch":
    case "want_to_play":
      return "♡";
    case "dropped":
    case "letting_go":
      return "✕";
    default:
      return null;
  }
}

/** Metadata keys reserved for the season UI — hidden from generic metadata fields */
export const SEASON_KEYS = ["current_season", "total_seasons", "seasons_watched"];
