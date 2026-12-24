// ServerPicksModel.swift
// "Recommended for you": the picks the server builds from your whole
// library. Replaces the state in frontend/src/components/RecommendedShelf.tsx.
// Not to be confused with RecommendationModel, which makes Home's "You might
// like" on the phone.

import Foundation
import Observation

@MainActor
@Observable
final class ServerPicksModel {
    private(set) var response: RecommendationsResponse?
    private(set) var error: String?
    private(set) var isAdding = false

    let notices: Notices
    private let api: APIClient
    private let pollInterval: Duration

    init(api: APIClient = .shared, notices: Notices = Notices(), pollInterval: Duration = .seconds(5)) {
        self.api = api
        self.notices = notices
        self.pollInterval = pollInterval
    }

    var isRefreshing: Bool { response?.refreshing ?? false }

    func load() async {
        do {
            response = try await api.recommendations()
            error = nil
        } catch {
            if !error.isCancellation { self.error = error.localizedDescription }
        }
    }

    /// While a rebuild runs in the background, check back until it finishes.
    func followRefresh() async {
        while isRefreshing {
            do { try await Task.sleep(for: pollInterval) } catch { return }
            await load()
        }
    }

    func refresh() async {
        do {
            try await api.refreshRecommendations()
            response?.refreshing = true
        } catch APIError.http(status: 409, detail: _) {
            // Someone else in the house started one; wait for that.
            response?.refreshing = true
        } catch {
            notices.say(error.localizedDescription)
        }
    }

    /// Full details, for a pick saved without anything to read.
    func details(for pick: Recommendation) async -> [String: JSONValue]? {
        try? await api.catalogDetails(pick.mediaType, externalID: pick.externalId).metadata
    }

    func add(_ pick: Recommendation) async {
        guard !isAdding else { return }
        isAdding = true
        defer { isAdding = false }
        do {
            _ = try await api.addToCollection(CollectionItemCreate(
                mediaType: pick.mediaType, externalId: pick.externalId, title: pick.title,
                imageUrl: pick.imageUrl, metadata: pick.metadata ?? [:], status: pick.mediaType.wantStatus.rawValue))
            notices.say("Added \(pick.title) to Up Next")
        } catch APIError.http(status: 409, detail: _) {
            notices.say("\(pick.title) is already in your collection")
        } catch {
            return notices.say(error.localizedDescription)
        }
        await load()  // the server drops picks you now own
    }

    func dismiss(_ pick: Recommendation, as kind: FeedbackCreate.Kind) async {
        // Off the shelf right away; the server leaves it out from now on.
        response?.recommendations.removeAll { $0.id == pick.id }
        do {
            try await api.sendFeedback(FeedbackCreate(
                mediaType: pick.mediaType, externalId: pick.externalId, title: pick.title, kind: kind))
            notices.say("Won't recommend \(pick.title) again") { [weak self] in await self?.undoDismiss(pick) }
        } catch {
            notices.say(error.localizedDescription)
            await load()
        }
    }

    private func undoDismiss(_ pick: Recommendation) async {
        do {
            try await api.removeFeedback(pick.mediaType, externalID: pick.externalId)
            await load()
        } catch {
            notices.say("Couldn't undo that")
        }
    }

    // MARK: Text

    /// "claude:claude-opus-5-5" is "claude-opus-5-5".
    static func modelName(_ provider: String?) -> String {
        guard let provider else { return "AI" }
        return provider.firstIndex(of: ":").map { String(provider[provider.index(after: $0)...]) } ?? provider
    }

    /// The synopsis from whichever field the source uses, as plain text.
    static func synopsis(_ metadata: [String: JSONValue]?) -> String? {
        let raw = metadata?["overview"]?.displayString ?? metadata?["description"]?.displayString
        guard let text = raw.map(plainText), !text.isEmpty else { return nil }
        return text
    }

    /// Google Books sends HTML.
    static func plainText(_ html: String) -> String {
        var text = html
            .replacingOccurrences(of: "<br\\s*/?>|</p>", with: "\n", options: [.regularExpression, .caseInsensitive])
            .replacingOccurrences(of: "</?[a-z][^>]*>", with: "", options: [.regularExpression, .caseInsensitive])
        // Ampersand last, so "&amp;lt;" doesn't become a bracket.
        for (entity, character) in [("&nbsp;", " "), ("&quot;", "\""), ("&#39;", "'"), ("&lt;", "<"), ("&gt;", ">"), ("&amp;", "&")] {
            text = text.replacingOccurrences(of: entity, with: character)
        }
        return text.trimmingCharacters(in: .whitespacesAndNewlines)
    }

    /// Discogs has no synopsis, so records get a line of facts instead.
    static func vinylFacts(_ metadata: [String: JSONValue]?) -> String? {
        guard let metadata else { return nil }
        func strings(_ key: String) -> [String] {
            if case .array(let values)? = metadata[key] { values.compactMap(\.displayString) } else { [] }
        }
        var parts = [(strings("genres") + strings("styles")).prefix(4).joined(separator: ", ")]
        parts.append(metadata["label"]?.displayString ?? "")
        if case .array(let tracks)? = metadata["tracklist"] { parts.append("\(tracks.count) tracks") }
        let line = parts.filter { !$0.isEmpty }.joined(separator: " · ")
        return line.isEmpty ? nil : line
    }
}
