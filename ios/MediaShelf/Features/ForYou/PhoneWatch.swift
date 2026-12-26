// PhoneWatch.swift
// "What should I watch?" on the phone's own model. Follows
// backend/app/services/watch.py: picks from what's lined up, new titles that
// a real catalog has, or both.

import Foundation

enum PhoneWatch {
    struct Made: Sendable {
        let picks: [WatchPick]
        let message: String?
    }

    static let nothingLinedUp = "Nothing on your Up Next to pick from yet. Try Something new."
    static let noNewFound = "Couldn't find anything new that fit, so these are all from your list."
    private static let maxRewatches = 25
    private static let tasteLimit = 1_200

    private static let rules = """
        Fit the request first. Give each pick one short sentence on why it fits, in your own words, going by \
        what its line says. Only mention another title if the line says it's similar to it. Speak to them as "you". Plain text.
        """
    private static let fromList = """
        You help someone choose what to watch next from a list of what they already have lined up. Pick by \
        number. Prefer things they haven't seen; only pick a rewatch when the request asks for a rewatch or \
        comfort viewing, or nothing else fits. \(rules)
        """
    private static let fromCatalog = """
        You help someone find something new to watch. Pick by number from titles they haven't seen, going by \
        the request and their taste. \(rules)
        """
    private static let naming = """
        You suggest things to watch. Name real, well-known titles that fit the request and the person's taste. \
        Use exact official titles. Never name anything they already have.
        """

    /// `catalog` is only loaded when the ask wants something new.
    static func pick(
        for ask: WatchAsk, library: Library, using model: PhoneModel, now: Date = .now,
        catalog: @Sendable () async throws -> PhoneCatalog
    ) async throws -> Made {
        let types: [MediaType] = switch ask.kind {
        case .any: [.movie, .documentary, .show]
        case .movie: [.movie, .documentary]
        case .show: [.show]
        }
        let wanted = switch ask.kind {
        case .any: "a movie or a TV show"
        case .movie: "a movie (documentaries count)"
        case .show: "a TV show"
        }
        let request = (ask.prompt.isEmpty ? "No particular request: surprise them." : "Request: \(ask.prompt)")
            + "\nThey want \(wanted).\n\nTheir taste:\n\(library.taste(for: types, limit: tasteLimit))"
        let linedUp = lineUp(in: library.items(of: types), for: ask.prompt)

        var picks: [WatchPick] = []
        if ask.source != .new {
            if !linedUp.isEmpty {
                let choices = try await PhonePicker.choose(
                    .few, from: linedUp.map { line($0, now: now) }, question: request, instructions: fromList, using: model)
                picks = choices.prefix(ask.source == .both ? 3 : 5).map { listPick(linedUp[$0.index], reason: $0.reason) }
            } else if ask.source == .mine {
                return Made(picks: [], message: nothingLinedUp)
            }
        }
        guard ask.source != .mine else { return Made(picks: picks, message: nil) }

        let new = try await somethingNew(
            kind: ask.kind, request: request, catalog: try await catalog(), using: model, keep: ask.source == .both ? 3 : 5)
        if new.isEmpty, picks.isEmpty { throw PhoneModel.Failure.nothingFit }
        return Made(picks: picks + new, message: new.isEmpty ? noNewFound : nil)
    }

    /// Titles the model names, once a catalog confirms them, along with real
    /// ones close to what they own; then the best of all of those.
    private static func somethingNew(
        kind: WatchKind, request: String, catalog: PhoneCatalog, using model: PhoneModel, keep: Int
    ) async throws -> [WatchPick] {
        let types: [MediaType] = switch kind {
        case .any: [.movie, .show]
        case .movie: [.movie]
        case .show: [.show]
        }
        let passed = catalog.turnedDown.filter { types.contains($0.mediaType) }.prefix(8).map(\.title)
        let question = request + (passed.isEmpty ? "" : "\n\nThey passed on: " + passed.joined(separator: "; "))
        var found: [CatalogCandidate] = []
        for type in types {
            let named = try? await model.suggest(
                naming, "\(question)\n\nName \(type == .show ? "TV shows" : "movies"), with who made each and the year.")
            found += try await catalog.verified(named ?? [], as: type)
        }
        // Nothing that isn't out yet: this is for tonight.
        let named = Set(found.map(\.id))
        found += catalog.candidates.filter { types.contains($0.mediaType) && $0.upcoming == nil && !named.contains($0.id) }
        guard !found.isEmpty else { return [] }
        let choices = try await PhonePicker.choose(
            .few, from: found.map(\.line), question: question, instructions: fromCatalog, using: model)
        return choices.prefix(keep).map { newPick(found[$0.index], reason: $0.reason) }
    }

    /// What's lined up, newest first. Loved titles worth another go are only
    /// offered when they ask for one or there's little else, since the model
    /// picks them too readily.
    private static func lineUp(in items: [CollectionItem], for prompt: String) -> [CollectionItem] {
        let prompt = prompt.lowercased()
        var items = items
        if prompt.contains("under two hours") || prompt.contains("under 2 hours") {
            items.removeAll { $0.mediaType != .show && ($0.metadata["runtime"]?.intValue ?? 0) >= 120 }
        }
        let linedUp = items.filter { $0.itemStatus == .wantToWatch || $0.itemStatus == .watching }
        let loved = items.filter { isRewatch($0) && (($0.rating ?? 0) >= 4 || $0.isFavorite) }
        let again = ["rewatch", "comfort", "again", "favorite", "favourite"].contains { prompt.contains($0) }
        if again, loved.count >= 3 { return Array(loved.shuffled().prefix(maxRewatches)) }
        guard again || linedUp.count < 5 else { return linedUp.sorted { $0.addedAt > $1.addedAt } }
        return linedUp.sorted { $0.addedAt > $1.addedAt } + loved.shuffled().prefix(maxRewatches)
    }

    private static func isRewatch(_ item: CollectionItem) -> Bool {
        item.itemStatus == .watched || item.itemStatus == .completed
    }

    static func line(_ item: CollectionItem, now: Date) -> String {
        var parts = ["[\(item.mediaType.singular)] \(item.title)" + (item.releaseYear.map { " (\($0))" } ?? "")]
        if !item.genres.isEmpty { parts.append(item.genres.prefix(3).joined(separator: "; ")) }
        if !item.creator.isEmpty { parts.append(item.creator) }
        if let minutes = item.metadata["runtime"]?.intValue, minutes > 0 { parts.append("\(minutes) minutes") }
        if item.itemStatus == .watching {
            parts.append("watching" + (item.currentSeason.map { ", on season \($0)" } ?? "")
                         + (item.totalSeasons.map { " of \($0)" } ?? ""))
        } else if isRewatch(item) {
            parts.append("seen it" + (item.rating.map { " ★\($0)" } ?? "") + " (rewatch)")
        } else {
            parts.append("added \(TurntableModel.playedAgo(item.addedAt, now: now))")
        }
        return parts.joined(separator: " · ")
    }

    private static func listPick(_ item: CollectionItem, reason: String) -> WatchPick {
        WatchPick(source: "list", reason: reason.isEmpty ? nil : reason, itemId: item.id, mediaType: item.mediaType,
                  title: item.title, year: item.releaseYear.map(String.init), imageUrl: item.imageUrl,
                  externalId: item.externalId, status: item.status, addedAt: item.addedAt,
                  currentSeason: item.currentSeason, totalSeasons: item.totalSeasons,
                  overview: ServerPicksModel.synopsis(item.metadata), metadata: nil)
    }

    private static func newPick(_ title: CatalogCandidate, reason: String) -> WatchPick {
        WatchPick(source: "new", reason: reason.isEmpty ? nil : reason, itemId: nil, mediaType: title.mediaType,
                  title: title.title, year: title.year, imageUrl: title.imageUrl, externalId: title.externalId,
                  status: nil, addedAt: nil, currentSeason: nil, totalSeasons: nil,
                  overview: ServerPicksModel.synopsis(title.metadata), metadata: title.metadata)
    }
}
