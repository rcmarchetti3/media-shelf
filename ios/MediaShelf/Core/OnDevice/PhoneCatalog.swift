// PhoneCatalog.swift
// Real titles for the phone's model to choose from.
//
// The model may name titles, but only ones a catalog search finds count, and
// nothing you have, want, or waved off gets through. The searches go through
// your server; no server AI is involved.

import Foundation

/// GET /recommendations/candidates
struct CandidatesResponse: Codable, Sendable {
    struct Passed: Codable, Sendable {
        let mediaType: MediaType
        let externalId: String
        let title: String
        let kind: String
    }

    let candidates: [CatalogCandidate]
    let passed: [Passed]
}

/// A title from a catalog that they don't have.
struct CatalogCandidate: Codable, Sendable, Identifiable {
    let externalId: String
    let mediaType: MediaType
    let title: String
    let subtitle: String?
    let imageUrl: String?
    let year: String?
    let metadata: [String: JSONValue]?
    /// The title of theirs that led to it.
    let because: String?
    let upcoming: UpcomingInfo?

    var id: String { "\(mediaType.rawValue):\(externalId)" }

    init(_ result: SearchResult, as type: MediaType) {
        externalId = result.externalId
        mediaType = type
        title = result.title
        subtitle = result.subtitle
        imageUrl = result.imageUrl
        year = result.year
        metadata = result.metadata
        because = nil
        upcoming = nil
    }

    /// How the model sees it.
    var line: String {
        var parts = ["[\(mediaType.singular)] \(title)" + (year.flatMap { $0.isEmpty ? nil : " (\($0))" } ?? "")]
        // Discogs and Google Books put the artist or author here; TMDB repeats the year.
        if let subtitle, !subtitle.isEmpty, subtitle != year { parts.append(subtitle) }
        if let because { parts.append("similar to \(because)") }
        if let upcoming { parts.append(upcoming.line()) }
        if let synopsis = ServerPicksModel.synopsis(metadata) {
            parts.append(String(synopsis.replacingOccurrences(of: "\n", with: " ").prefix(110)))
        }
        return parts.joined(separator: " · ")
    }
}

struct PhoneCatalog: Sendable {
    private let search: @Sendable (MediaType, String) async throws -> [SearchResult]
    private let knownIDs: Set<String>
    private let knownTitles: Set<String>
    /// Film and TV close to what they own, from TMDB.
    let candidates: [CatalogCandidate]
    /// Titles they said no to, newest first.
    let turnedDown: [CandidatesResponse.Passed]

    /// Throws when the server is too old to say what you've waved off, since
    /// the phone would suggest those again.
    static func load(from api: APIClient, library: Library) async throws -> PhoneCatalog {
        PhoneCatalog(library: library, response: try await api.recommendationCandidates()) { type, query in
            try await api.search(type, query: query).results
        }
    }

    init(library: Library, response: CandidatesResponse,
         search: @escaping @Sendable (MediaType, String) async throws -> [SearchResult]) {
        self.search = search
        candidates = response.candidates
        turnedDown = response.passed.filter { $0.kind == "not_interested" }
        knownIDs = Set(library.items.compactMap { item in item.externalId.map { Self.key(item.mediaType, $0) } })
            .union(response.passed.map { Self.key($0.mediaType, $0.externalId) })
        knownTitles = Set(library.items.map { Self.key($0.mediaType, Self.normalized($0.title)) })
            .union(response.passed.map { Self.key($0.mediaType, Self.normalized($0.title)) })
    }

    /// The named titles that really exist and are new to them, in order.
    func verified(_ named: [PhoneModel.Named], as type: MediaType) async throws -> [CatalogCandidate] {
        var found: [CatalogCandidate] = []
        var seen = Set<String>()
        for title in named {
            try Task.checkCancellation()
            guard !isKnown(type, id: nil, title: title.title),
                  // Records are on the shelf as "Artist - Title".
                  !isKnown(type, id: nil, title: "\(title.creator) \(title.title)") else { continue }
            // Film, TV and game catalogs search titles only.
            let query = [.vinyl, .book, .audiobook].contains(type) ? "\(title.title) \(title.creator)" : title.title
            guard let results = try? await search(type, query),
                  let match = Self.match(title, in: results, type: type),
                  !isKnown(type, id: match.externalId, title: match.title),
                  seen.insert(match.externalId).inserted
            else { continue }
            found.append(CatalogCandidate(match, as: type))
        }
        return found
    }

    private func isKnown(_ type: MediaType, id: String?, title: String) -> Bool {
        id.map { knownIDs.contains(Self.key(type, $0)) } == true
            || knownTitles.contains(Self.key(type, Self.normalized(title)))
    }

    /// The result that is the named title: the same title, and for film and
    /// TV the one from about that year if there are several. The model often
    /// gets years wrong, so a different year alone doesn't rule one out. Discogs calls records "Artist - Title", and
    /// books carry subtitles, so there the title only has to be in it.
    static func match(_ named: PhoneModel.Named, in results: [SearchResult], type: MediaType) -> SearchResult? {
        let wanted = normalized(named.title)
        guard !wanted.isEmpty else { return nil }
        let top = results.prefix(5)
        switch type {
        case .movie, .show, .documentary:
            let same = top.filter { normalized($0.title) == wanted }
            return same.first { result in
                guard let year = named.year, let released = result.year.flatMap({ Int($0.prefix(4)) }) else { return false }
                return abs(year - released) <= 1
            } ?? same.first
        case .vinyl, .book, .audiobook, .game:
            return top.first { " \(normalized($0.title)) ".contains(" \(wanted) ") }
        }
    }

    /// Documentaries are movies as far as catalogs go.
    private static func key(_ type: MediaType, _ value: String) -> String { "\(type.searchEndpoint):\(value)" }

    static func normalized(_ title: String) -> String {
        title.lowercased().split { !$0.isLetter && !$0.isNumber }.joined(separator: " ")
    }
}
