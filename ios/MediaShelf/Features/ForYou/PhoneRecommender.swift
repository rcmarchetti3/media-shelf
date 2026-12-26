// PhoneRecommender.swift
// "Recommended for you" on the phone's own model. Follows
// backend/app/services/recommendations.py: gather real titles they don't
// have, then let the model choose the best and say why.

import Foundation

struct PhoneRecommendations: Codable, Sendable {
    var picks: [Recommendation]
    let generatedAt: Date
}

enum PhoneRecommender {
    /// Film and TV come from TMDB through the server, and records from a
    /// search for artists they love. For the rest the model names titles and
    /// a search checks them.
    private static let named: [(type: MediaType, ask: String)] = [
        (.book, "books, with the author"),
        (.audiobook, "audiobooks, with the author"),
        (.game, "video games, with the developer"),
    ]
    private static let maxPicks = 10
    private static let tasteLimit = 1_200

    private static let naming = """
        You recommend media to a collector. Name real, well-known titles that are not in their library, \
        matched to their taste. Use exact official titles.
        """
    private static let choosing = """
        You pick recommendations for a collector, by number, from titles they don't have. Vary the kinds of \
        media. Each reason is one short, complete sentence in your own words to them as "you", saying why they'd enjoy it. \
        If its line says what it's similar to, mention that title. Otherwise name no other title. Never copy lines from their taste. Plain text.
        """

    static func recommend(
        from library: Library, catalog: PhoneCatalog, using model: PhoneModel
    ) async throws -> [Recommendation] {
        var found: [CatalogCandidate] = []
        for (type, ask) in named where library.items.contains(where: { $0.mediaType == type && $0.isOwned }) {
            let passed = catalog.turnedDown.filter { $0.mediaType == type }.prefix(10).map(\.title)
            // One kind at a time: asked for all at once, a small model spends
            // its answer on the first. One that fails doesn't stop the rest.
            var tried: [String] = []
            var new: [CatalogCandidate] = []
            // It tends to name what's already on the shelf, so when little is
            // left it gets a second go.
            for _ in 1...2 where new.count < 2 {
                let titles = (try? await model.suggest(
                    naming, "\(library.taste(for: [type], limit: tasteLimit))"
                        + (passed.isEmpty ? "" : "\n\nThey passed on: " + passed.joined(separator: "; "))
                        + (tried.isEmpty ? "" : "\n\nThey already know these, so name others: " + tried.joined(separator: "; "))
                        + "\n\nName \(ask), and the year.")) ?? []
                tried += titles.map(\.title)
                let ids = Set(new.map(\.id))
                new += try await catalog.verified(titles, as: type).filter { !ids.contains($0.id) }
            }
            found += new
        }
        found += try await catalog.more(from: library, of: .vinyl)
        found += catalog.candidates
        guard !found.isEmpty else { throw PhoneModel.Failure.nothingFit }

        let types = MediaType.allCases.filter { type in library.items.contains { $0.mediaType == type && $0.isOwned } }
        let choices = try await PhonePicker.choose(
            .many, from: found.map(\.line),
            question: "Their taste:\n\(library.taste(for: types, limit: tasteLimit * 2))",
            instructions: choosing, using: model)
        return choices.prefix(maxPicks).map { choice in
            let title = found[choice.index]
            return Recommendation(
                externalId: title.externalId, mediaType: title.mediaType, title: title.title, subtitle: title.subtitle,
                imageUrl: title.imageUrl, year: title.year, metadata: title.metadata, reason: choice.reason,
                upcoming: title.upcoming)
        }
    }
}
