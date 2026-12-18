export interface User {
  id: string;
  username: string;
  email: string;
  display_name: string;
  role: "admin" | "member";
  is_active: boolean;
  created_at: string;
}

export interface TokenResponse {
  access_token: string;
  refresh_token: string;
  token_type: string;
}

export type MediaType =
  | "vinyl"
  | "book"
  | "show"
  | "movie"
  | "documentary"
  | "audiobook"
  | "game";

export type ItemStatus =
  | "completed"
  | "in_progress"
  | "want_to_watch_read"
  | "dropped"
  | "owned"
  | "wishlist"
  | "letting_go";

export interface CollectionItem {
  id: string;
  user_id: string;
  media_type: MediaType;
  external_id: string | null;
  title: string;
  image_url: string | null;
  metadata: Record<string, unknown>;
  rating: number | null;
  status: string | null;
  notes: string | null;
  tags: string[];
  is_favorite: boolean;
  added_at: string;
  updated_at: string;
  finished_at?: string | null;
  added_by_name: string | null;
  /** Vinyl only, on the detail endpoint */
  last_played_at?: string | null;
  play_count?: number;
}

export interface PaginatedResponse<T> {
  items: T[];
  total: number;
  page: number;
  page_size: number;
  total_pages: number;
}

export interface CollectionStats {
  total: number;
  vinyl: number;
  book: number;
  movie: number;
  show: number;
  documentary: number;
  audiobook: number;
  game: number;
  [key: string]: number;
}

export interface SearchResult {
  external_id: string;
  title: string;
  subtitle: string | null;
  image_url: string | null;
  media_type: MediaType;
  year: string | null;
  metadata: Record<string, unknown>;
}

export interface SearchResponse {
  results: SearchResult[];
  total: number;
  page: number;
  total_pages: number;
}

export interface CustomField {
  id: string;
  name: string;
  field_key: string;
  field_type: "text" | "number" | "select";
  options: string[];
  media_types: string[];
  created_at: string;
}

/** A saved AI pick: a real catalog result plus the model's one-line reason. */
export interface Recommendation extends SearchResult {
  reason: string;
  because: string | null; // the library title TMDB based a film/TV pick on
}

export interface RecommendationsResponse {
  enabled: boolean;
  refreshing: boolean;
  recommendations: Recommendation[];
  generated_at: string | null;
  last_attempt_at: string | null;
  last_error: string | null;
  provider: string | null;
}

/** An owned record, slim, as the Turntable endpoints return it. */
export interface TurntableRecord {
  id: string;
  title: string;
  artist: string;
  image_url: string | null;
  last_played_at: string | null;
  /** False for Letting go records: still shown in search, never suggested. */
  suggestable: boolean;
}

export interface Play {
  id: string;
  item_id: string;
  played_at: string;
  title: string;
  artist: string;
  image_url: string | null;
}

export interface TurntablePick {
  item: TurntableRecord;
  reason: string | null;
}

export interface AskJob {
  status: "pending" | "done" | "failed";
  picks: TurntablePick[];
  fallback: boolean;
  message: string | null;
}

/** The last finished ask, kept on the server until the next one. */
export interface SavedPicks {
  mood: string;
  created_at: string | null;
  picks: TurntablePick[];
  fallback: boolean;
  message: string | null;
}
