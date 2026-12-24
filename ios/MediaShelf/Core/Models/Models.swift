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

    var itemStatus: ItemStatus? { status.map(ItemStatus.init(rawValue:)) }
    var imageURL: URL? { imageUrl.flatMap(URL.init(string:)) }

    /// TV only. Mirrors the fallback in ItemDetailPage.tsx: older shows may
    /// only have TMDB's raw `seasons_count`.
    var currentSeason: Int? { metadata["current_season"]?.intValue }
    var totalSeasons: Int? {
        metadata["total_seasons"]?.intValue ?? metadata["seasons_count"]?.intValue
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
