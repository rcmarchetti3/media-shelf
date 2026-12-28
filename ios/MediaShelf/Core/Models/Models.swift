// Models.swift
// Codable types matching backend/app/schemas/*.py. Property names are camelCase
// here and snake_case on the wire; APIClient's decoder does the conversion.
// Keep these dumb. No logic, no formatting, just the shape of the JSON.

import Foundation

// MARK: - Auth (schemas/auth.py)

struct TokenResponse: Codable, Sendable {
    let accessToken: String
    let refreshToken: String
}

struct LoginRequest: Encodable, Sendable {
    let username: String
    let password: String
}

struct RegisterRequest: Encodable, Sendable {
    let username: String
    let email: String
    let password: String
    let displayName: String
    /// Only needed once the server has its first account. Omitted from the
    /// JSON when nil.
    var inviteCode: String? = nil
}

struct RefreshRequest: Encodable, Sendable {
    let refreshToken: String
}

struct User: Codable, Identifiable, Sendable {
    let id: UUID
    let username: String
    let email: String
    let displayName: String
    let role: String
    let isActive: Bool
    let createdAt: Date

    var isAdmin: Bool { role == "admin" }
}

// MARK: - Users (schemas/user.py)

struct UserListItem: Codable, Identifiable, Sendable, Hashable {
    let id: UUID
    let username: String
    let displayName: String
    let role: String
}

struct UserUpdateRequest: Encodable, Sendable {
    var displayName: String?
    var email: String?
}

struct PasswordChangeRequest: Encodable, Sendable {
    let currentPassword: String
    let newPassword: String
}

// MARK: - Collection (schemas/collection.py)

struct CollectionItem: Codable, Identifiable, Sendable, Hashable {
    let id: UUID
    let userId: UUID
    let mediaType: MediaType
    let externalId: String?
    let title: String
    let imageUrl: String?
    let metadata: [String: JSONValue]
    let rating: Int?
    let status: String?
    let notes: String?
    let tags: [String]
    let isFavorite: Bool
    let addedAt: Date
    let updatedAt: Date
    let addedByName: String?
    var finishedAt: Date? = nil
    /// Movies and documentaries. Older servers leave it out.
    var seenInTheaters: Bool? = nil
    /// Which theater. The date seen is `finishedAt`.
    var theater: String? = nil
    /// Vinyl only, and only the detail route fills these in.
    var lastPlayedAt: Date? = nil
    var playCount: Int? = nil

    var itemStatus: ItemStatus? { status.map(ItemStatus.init(rawValue:)) }
    var imageURL: URL? { imageUrl.flatMap(URL.init(string:)) }

    /// TV only. Mirrors the fallback in ItemDetailPage.tsx: older shows may
    /// only have TMDB's raw `seasons_count`.
    var currentSeason: Int? { metadata["current_season"]?.intValue }
    var totalSeasons: Int? {
        metadata["total_seasons"]?.intValue ?? metadata["seasons_count"]?.intValue
    }
    var seasonsWatched: Set<Int> {
        guard case .array(let seasons)? = metadata["seasons_watched"] else { return [] }
        return Set(seasons.compactMap(\.intValue).filter { $0 > 0 })
    }
}

struct CollectionItemCreate: Encodable, Sendable {
    let mediaType: MediaType
    let externalId: String?
    let title: String
    let imageUrl: String?
    let metadata: [String: JSONValue]
    var rating: Int? = nil
    var status: String? = nil
    var notes: String? = nil
    var tags: [String] = []
    var isFavorite: Bool = false
    var seenInTheaters: Bool = false
    var theater: String? = nil
    /// Left out of the JSON when nil, so the server dates it itself. `.null`
    /// says the date is unknown.
    var finishedAt: JSONValue? = nil
}

struct CollectionPage: Codable, Sendable {
    let items: [CollectionItem]
    let total: Int
    let page: Int
    let pageSize: Int
    let totalPages: Int

    var hasMore: Bool { page < totalPages }
}

struct CollectionStats: Codable, Sendable {
    let total: Int
    let vinyl: Int
    let book: Int
    let movie: Int
    let show: Int
    let documentary: Int
    let audiobook: Int
    let game: Int

    func count(for type: MediaType) -> Int {
        switch type {
        case .vinyl: vinyl
        case .book: book
        case .movie: movie
        case .show: show
        case .documentary: documentary
        case .audiobook: audiobook
        case .game: game
        }
    }
}

// MARK: - Turntable (turntable/router.py, plays/router.py, tuneshine/router.py)

struct TurntableRecord: Codable, Identifiable, Sendable, Hashable {
    let id: UUID
    let title: String
    let artist: String
    let imageUrl: String?
    let lastPlayedAt: Date?
    /// False for Letting go records: still yours to log, but never suggested.
    let suggestable: Bool

    var imageURL: URL? { imageUrl.flatMap(URL.init(string:)) }
}

struct TurntablePick: Codable, Identifiable, Sendable, Hashable {
    let item: TurntableRecord
    let reason: String?

    var id: UUID { item.id }
}

struct SavedPicks: Codable, Sendable {
    let mood: String
    let createdAt: Date?
    var picks: [TurntablePick]
    let fallback: Bool
    let message: String?
    /// True when the phone's own model chose them. Older servers leave it out.
    var onPhone: Bool? = nil
}

/// PUT /turntable/picks
struct PhonePicksUpdate: Encodable, Sendable {
    struct Pick: Encodable, Sendable {
        let itemId: UUID
        let reason: String?
    }

    let mood: String
    let picks: [Pick]
}

struct AskStarted: Codable, Sendable {
    let jobId: String
}

struct AskJob: Codable, Sendable {
    /// "pending", "done", or anything else for a failed ask.
    let status: String
    let picks: [TurntablePick]
    let fallback: Bool
    let message: String?
}

struct Play: Codable, Identifiable, Sendable, Hashable {
    let id: UUID
    let itemId: UUID
    let playedAt: Date
    let title: String
    let artist: String
    let imageUrl: String?

    var imageURL: URL? { imageUrl.flatMap(URL.init(string:)) }
}

struct PlayCreate: Encodable, Sendable {
    let itemId: UUID
}

struct TuneshineShowing: Codable, Sendable, Hashable {
    let itemId: UUID
    let title: String
    let artist: String
    let clearsAt: Date
}

struct TuneshineStatus: Codable, Sendable {
    let enabled: Bool
    var showing: TuneshineShowing?
}

// MARK: - Search (schemas/search.py)

struct SearchResult: Codable, Identifiable, Sendable, Hashable {
    let externalId: String
    let title: String
    let subtitle: String?
    let imageUrl: String?
    let mediaType: String
    let year: String?
    let metadata: [String: JSONValue]

    /// external_id is only unique per source, so combine with media type.
    var id: String { "\(mediaType):\(externalId)" }
    var imageURL: URL? { imageUrl.flatMap(URL.init(string:)) }
}

struct SearchPage: Codable, Sendable {
    let results: [SearchResult]
    let total: Int
    let page: Int
    let totalPages: Int
}

/// One of GET /search/theaters. `value` is what gets saved.
struct TheaterSuggestion: Codable, Equatable, Identifiable, Sendable {
    let value: String
    let name: String
    var place: String?
    var fromShelf = false

    var id: String { value }
}

struct TheaterSuggestions: Codable, Sendable {
    let results: [TheaterSuggestion]
}

// MARK: - For You (recommendations/router.py, watch/router.py)

/// When a title lands and where. Shared by Coming soon items and For You
/// picks that aren't out yet.
struct UpcomingInfo: Codable, Sendable, Hashable {
    /// "digital" is a theatrical film's home release; "theaters" means no
    /// home date is announced yet.
    enum DateKind: String, Codable, Sendable {
        case streaming, digital, theaters
    }

    /// A calendar day, YYYY-MM-DD. Not a `Date`: it has no time or zone.
    let date: String
    let dateKind: DateKind
    let services: [String]
    let season: Int?
}

/// A saved pick: a real catalog result plus the model's one-line reason.
struct Recommendation: Codable, Identifiable, Sendable, Hashable {
    let externalId: String
    let mediaType: MediaType
    let title: String
    let subtitle: String?
    let imageUrl: String?
    let year: String?
    let metadata: [String: JSONValue]?
    let reason: String
    let upcoming: UpcomingInfo?

    var id: String { "\(mediaType.rawValue):\(externalId)" }
    var imageURL: URL? { imageUrl.flatMap(URL.init(string:)) }
}

struct RecommendationsResponse: Codable, Sendable {
    let enabled: Bool
    var refreshing: Bool
    var recommendations: [Recommendation]
    let generatedAt: Date?
    let lastError: String?
    let provider: String?
}

struct FeedbackCreate: Encodable, Sendable {
    enum Kind: String, Encodable, Sendable {
        case seen
        case notInterested = "not_interested"
    }

    let mediaType: MediaType
    let externalId: String
    let title: String
    let kind: Kind
}

/// GET /search/{type}/{id}. Only the part the app reads.
struct CatalogDetails: Codable, Sendable {
    let metadata: [String: JSONValue]
}

enum WatchKind: String, Codable, CaseIterable, Sendable {
    case any, movie, show
}

enum WatchSource: String, Codable, CaseIterable, Sendable {
    case both, mine, new
}

struct WatchAsk: Encodable, Sendable {
    let prompt: String
    let kind: WatchKind
    let source: WatchSource
}

/// Something from your list, or a title you don't have yet.
struct WatchPick: Codable, Identifiable, Sendable, Hashable {
    let source: String
    let reason: String?
    /// Set when it's in your collection: always for list picks, for new ones
    /// once added.
    var itemId: UUID?
    let mediaType: MediaType
    let title: String
    let year: String?
    let imageUrl: String?
    let externalId: String?
    var status: String?
    let addedAt: Date?
    let currentSeason: Int?
    let totalSeasons: Int?
    let overview: String?
    let metadata: [String: JSONValue]?

    /// Stays the same when a new pick is added and gains an item id.
    var id: String { externalId.map { "\(mediaType.rawValue):\($0)" } ?? itemId?.uuidString ?? title }
    var imageURL: URL? { imageUrl.flatMap(URL.init(string:)) }
}

struct WatchJob: Codable, Sendable {
    /// "pending", "done", or "failed".
    let status: String
    let picks: [WatchPick]
    let message: String?
}

struct SavedWatchPicks: Codable, Sendable {
    let prompt: String
    let kind: WatchKind
    let source: WatchSource
    let createdAt: Date?
    var picks: [WatchPick]
    let message: String?
    /// True when the phone's own model chose them. The server never sends it.
    var onPhone: Bool? = nil
}

// MARK: - Coming soon (upcoming/router.py)

struct UpcomingItem: Codable, Identifiable, Sendable, Hashable {
    struct Match: Codable, Sendable, Hashable {
        let score: Double
        let reason: String
    }

    let externalId: String
    let mediaType: MediaType
    let title: String
    let year: String?
    let imageUrl: String?
    let metadata: [String: JSONValue]
    let services: [String]
    let date: String
    let dateKind: UpcomingInfo.DateKind
    let season: Int?
    /// Set when it's already in your collection.
    var itemId: UUID?
    var status: String?
    /// How well it fits your library; nil when it doesn't stand out.
    let match: Match?

    var id: String { "\(mediaType.rawValue):\(externalId)" }
    var imageURL: URL? { imageUrl.flatMap(URL.init(string:)) }
    var info: UpcomingInfo { UpcomingInfo(date: date, dateKind: dateKind, services: services, season: season) }
}

struct StreamingService: Codable, Identifiable, Sendable, Hashable {
    let key: String
    let name: String
    let selected: Bool

    var id: String { key }
}

struct UpcomingResponse: Codable, Sendable {
    let configured: Bool
    let services: [StreamingService]
    var items: [UpcomingItem]
    /// Services that couldn't be looked up just now.
    let unavailable: [String]
    let canDownload: Bool
}

struct ServicesUpdate: Encodable, Sendable {
    let services: [String]
}

// MARK: - Downloads (downloads/router.py). Admin only.

/// Where an Up Next movie or show stands in Seerr and the download queue.
enum DownloadState: String, Codable, Sendable {
    /// `elsewhere` is only for the child's shelf: it's already in the main
    /// library, so it wasn't downloaded again.
    case none, requested, downloading, stuck, available, elsewhere, unknown, unavailable

    /// Can still change on its own, so it's worth checking again.
    var isActive: Bool { self == .requested || self == .downloading || self == .stuck }
}

struct DownloadProgress: Codable, Sendable, Hashable {
    let percent: Int
    /// "07:50:29", or "1.02:00:00" with days.
    let timeleft: String?
}

struct DownloadStatusRequest: Encodable, Sendable {
    let itemIds: [UUID]
}

struct DownloadStatusResponse: Codable, Sendable {
    let enabled: Bool
    let states: [String: DownloadState]
    let progress: [String: DownloadProgress]
    let fixEnabled: Bool
}

struct DownloadRequested: Codable, Sendable {
    let state: DownloadState
}

// MARK: - The child's shelf (kids/router.py). Admin only.

/// Whether there is one, and whose. Both come from the server's settings.
struct KidsShelf: Codable, Sendable, Equatable {
    let enabled: Bool
    let name: String
}

struct KidsName: Encodable, Sendable {
    let name: String
}

struct KidsItem: Codable, Identifiable, Sendable, Hashable {
    let id: UUID
    let mediaType: MediaType
    let externalId: String
    let title: String
    let imageUrl: String?
    let metadata: [String: JSONValue]
    let addedAt: Date

    var imageURL: URL? { imageUrl.flatMap(URL.init(string:)) }
}

struct KidsItemCreate: Encodable, Sendable {
    let mediaType: MediaType
    let externalId: String
    let title: String
    let imageUrl: String?
    let metadata: [String: JSONValue]
}

struct KidsAdded: Codable, Sendable {
    let item: KidsItem
    /// Nil for books, which have nothing to download.
    let state: DownloadState?
    /// Why the download didn't start. The title is on the shelf either way.
    let error: String?
}

/// Digital copies of records (digital_copies/router.py) report the same
/// states, from Lidarr. Admin only.
struct CopyStatusResponse: Codable, Sendable {
    let enabled: Bool
    let states: [String: DownloadState]
    let progress: [String: DownloadProgress]
}

struct FixStarted: Codable, Sendable {
    let jobId: String
}

struct FixJob: Codable, Sendable {
    enum Status: String, Codable, Sendable {
        case running, ready, failed, applying, applied
    }
    struct Step: Codable, Sendable, Hashable {
        /// What will happen, written by MediaShelf.
        let description: String
        /// Claude's own note on why.
        let note: String?
    }
    struct Outcome: Codable, Sendable, Hashable {
        let summary: String
        let ok: Bool
        let detail: String?
    }

    var status: Status
    let explanation: String?
    let steps: [Step]
    let results: [Outcome]
    let message: String?
    let usd: Double?
}

// MARK: - Year in review (year/router.py)

struct YearReviewItem: Codable, Identifiable, Sendable, Hashable {
    let id: UUID
    let title: String
    let mediaType: MediaType
    let status: String?
    let imageUrl: String?
    let finishedAt: Date?
    /// False when it's in because you added it that year: there's no date to clear.
    let removable: Bool

    var itemStatus: ItemStatus? { status.map(ItemStatus.init(rawValue:)) }
    var imageURL: URL? { imageUrl.flatMap(URL.init(string:)) }
}

struct YearData: Codable, Sendable {
    struct Review: Codable, Sendable {
        let dated: [YearReviewItem]
        /// Came in with the first import, so nobody knows when they were finished.
        let importDay: [YearReviewItem]
    }

    let year: Int
    /// Keyed by media type.
    let totals: [String: Int]
    let review: Review
}

// MARK: - Custom fields (custom_fields/router.py)

struct CustomField: Codable, Identifiable, Sendable, Hashable {
    let id: UUID
    let name: String
    /// The metadata key values are stored under.
    let fieldKey: String
    let fieldType: String
    let options: [String]
    /// Empty means every type.
    let mediaTypes: [String]
}

struct CustomFieldCreate: Encodable, Sendable {
    let name: String
    let fieldKey: String
    let fieldType: String
    let options: [String]
    let mediaTypes: [String]
}
