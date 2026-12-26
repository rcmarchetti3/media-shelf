// Library.swift
// Everything on your shelves, read fresh for each set of picks, and a short
// summary of your taste for the phone's model. The summary follows
// backend/app/services/taste.py: it's built from the whole library but kept
// small, because the model's room is.

import Foundation

struct Library: Sendable {
    let items: [CollectionItem]

    /// Pages through the whole collection, Up Next included.
    static func load(from api: APIClient) async throws -> Library {
        var items: [CollectionItem] = []
        var seen = Set<UUID>()
        var page = 1
        while true {
            let result = try await api.listCollection(.init(page: page, pageSize: 100))
            items += result.items.filter { seen.insert($0.id).inserted }
            guard result.hasMore, page < 100 else { return Library(items: items) }
            page += 1
        }
    }

    func items(of types: [MediaType]) -> [CollectionItem] {
        items.filter { types.contains($0.mediaType) }
    }

    // MARK: Taste

    /// How a summary's lines start. A "reason" that starts with one was copied.
    static let summaryLabels = ["Loved", "Genres", "Styles", "Most-owned", "Also have", "Didn't finish", "Letting go", "Decades"]

    /// A summary of each of these types that they have any of, sharing `limit`
    /// characters evenly.
    func taste(for types: [MediaType], limit: Int) -> String {
        let present = types.filter { type in items.contains { $0.mediaType == type && $0.isOwned } }
        guard !present.isEmpty else { return "Not much to go on yet." }
        let share = limit / present.count
        return present.map { Self.summary(of: $0, items.filter { $0.isOwned }, limit: share) }.joined(separator: "\n\n")
    }

    private static func summary(of type: MediaType, _ owned: [CollectionItem], limit: Int) -> String {
        let owned = owned.filter { $0.mediaType == type }
        let liked = owned.filter { !$0.isNotKept }
        let loved = liked.filter { ($0.rating ?? 0) >= 4 || $0.isFavorite }
            .sorted { ($0.rating ?? 0, $0.isFavorite ? 1 : 0) > ($1.rating ?? 0, $1.isFavorite ? 1 : 0) }
        let lovedIDs = Set(loved.map(\.id))
        // Different ones each time, so the picks don't circle the same few.
        let others = liked.filter { !lovedIDs.contains($0.id) }.shuffled()

        // Most telling first: what doesn't fit is left off the end.
        let lines: [(label: String, values: [String], separator: String)] = [
            ("Loved", loved.prefix(8).map(\.title), "; "),
            ("Genres", counted(liked.flatMap(\.genres), top: 6), ", "),
            ("Most-owned", counted(liked.map(\.creator).filter { !$0.isEmpty }, top: 5, atLeast: 2), ", "),
            ("Styles", counted(liked.flatMap(\.styles), top: 5), ", "),
            ("Also have", others.prefix(5).map(\.title), "; "),
            ("Didn't finish", owned.filter { $0.itemStatus == .dropped }.prefix(3).map(\.title), "; "),
            ("Letting go", owned.filter { $0.itemStatus == .lettingGo }.prefix(3).map(\.title), "; "),
            ("Decades", counted(liked.compactMap(\.decade), top: 4), ", "),
        ]
        var text = "\(type.label): \(owned.count) owned."
        for line in lines where !line.values.isEmpty {
            // Long lists lose their end rather than the whole line.
            var values = line.values
            while !values.isEmpty {
                let full = "\n\(line.label): " + values.joined(separator: line.separator)
                if text.count + full.count <= limit {
                    text += full
                    break
                }
                values.removeLast()
            }
        }
        return text
    }

    /// "Jazz (12)", most common first.
    private static func counted(_ values: [String], top: Int, atLeast: Int = 1) -> [String] {
        Dictionary(values.map { ($0, 1) }, uniquingKeysWith: +)
            .filter { $0.value >= atLeast }
            .sorted { ($1.value, $0.key) < ($0.value, $1.key) }
            .prefix(top)
            .map { "\($0.key) (\($0.value))" }
    }
}

extension CollectionItem {
    /// Not something they only want.
    var isOwned: Bool { !(itemStatus.map(ItemStatus.wants.contains) ?? false) }

    /// Owned but not their taste: given up on, or on its way out.
    fileprivate var isNotKept: Bool { itemStatus == .dropped || itemStatus == .lettingGo }

    private func strings(_ key: String) -> [String] {
        guard case .array(let values)? = metadata[key] else { return [] }
        return values.compactMap(\.displayString)
    }

    var genres: [String] {
        let genres = strings("genres")
        if !genres.isEmpty { return genres }
        guard case .string(let legacy)? = metadata["genre"] else { return [] }
        return legacy.split(separator: ",").map { $0.trimmingCharacters(in: .whitespaces) }.filter { !$0.isEmpty }
    }

    var styles: [String] { strings("styles") }

    /// The artist, author, developer or director; empty when nobody's named.
    var creator: String {
        for key in ["artist", "author", "developer", "director"] {
            if let name = metadata[key]?.displayString { return name }
        }
        for key in ["artists", "authors"] {
            let names = strings(key)
            if !names.isEmpty { return names.prefix(2).joined(separator: ", ") }
        }
        return ""
    }

    var releaseYear: Int? {
        for key in ["year", "release_date", "first_air_date"] {
            if let text = metadata[key]?.displayString, let year = Int(text.prefix(4)), year > 1000 { return year }
        }
        return nil
    }

    fileprivate var decade: String? { releaseYear.map { "\($0 / 10 * 10)s" } }
}
