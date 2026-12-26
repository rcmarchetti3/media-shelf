// ServerPicksModel.swift
// "Recommended for you": picks from your whole library. The phone's own model
// makes them once a day and when you ask; until it has, or when it can't,
// these are the server's. Replaces the state in
// frontend/src/components/RecommendedShelf.tsx.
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
    private let phoneModel: @MainActor () -> PhoneModel?
    private let phoneTimeout: Duration
    private let kept = KeptOnPhone<PhoneRecommendations>(key: "recommendations")
    /// Picks made here take the place of the server's.
    private var isBuilding = false
    /// Waved off or added while a new set was being made from an older library.
    private var gone: Set<Recommendation.ID> = []
    private static let staleAfter: TimeInterval = 24 * 3_600

    init(api: APIClient = .shared, notices: Notices = Notices(), pollInterval: Duration = .seconds(5),
         phoneModel: @escaping @MainActor () -> PhoneModel? = { .current }, phoneTimeout: Duration = .seconds(240)) {
        self.phoneModel = phoneModel
        self.phoneTimeout = phoneTimeout
        self.api = api
        self.notices = notices
        self.pollInterval = pollInterval
    }

    var isRefreshing: Bool { isBuilding || (response?.refreshing ?? false) }
    /// The picks on screen were made by the phone's own model.
    private(set) var onPhone = false

    func load() async {
        if showKept() { return }
        do {
            response = try await api.recommendations()
            error = nil
        } catch {
            if !error.isCancellation { self.error = error.localizedDescription }
        }
    }

    // MARK: On the phone

    /// Makes a new set in the background when there isn't one from today.
    func keepFresh() {
        guard !isBuilding, phoneModel() != nil else { return }
        if let made = kept.value?.generatedAt, made.timeIntervalSinceNow > -Self.staleAfter { return }
        // Its own task: leaving the tab shouldn't throw the work away.
        Task { await buildOnPhone() }
    }

    @discardableResult
    private func buildOnPhone() async -> Bool {
        guard !isBuilding, let model = phoneModel() else { return false }
        isBuilding = true
        gone = []
        defer { isBuilding = false }
        do {
            // Read again every time, so it goes by the library as it is now.
            let library = try await Library.load(from: api)
            let picks = try await PhonePicker.within(phoneTimeout) { [api] in
                let catalog = try await PhoneCatalog.load(from: api, library: library)
                return try await PhoneRecommender.recommend(from: library, catalog: catalog, using: model)
            }
            kept.value = PhoneRecommendations(picks: picks.filter { !gone.contains($0.id) }, generatedAt: .now)
            showKept()
            return true
        } catch {
            return false
        }
    }

    @discardableResult
    private func showKept() -> Bool {
        guard let mine = kept.value else {
            onPhone = false
            return false
        }
        response = RecommendationsResponse(enabled: true, refreshing: false, recommendations: mine.picks,
                                           generatedAt: mine.generatedAt, lastError: nil, provider: nil)
        error = nil
        onPhone = true
        return true
    }

    private func dropKept(_ pick: Recommendation) {
        gone.insert(pick.id)
        kept.value?.picks.removeAll { $0.id == pick.id }
    }

    /// While a rebuild runs in the background, check back until it finishes.
    func followRefresh() async {
        while isRefreshing {
            do { try await Task.sleep(for: pollInterval) } catch { return }
            if !isBuilding { await load() }
        }
    }

    func refresh() async {
        if isBuilding { return }
        if await buildOnPhone() { return }
        if onPhone {
            // The phone couldn't this time, so show what the server makes.
            kept.value = nil
            await load()
        }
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
        dropKept(pick)
        await load()  // the server drops picks you now own
    }

    func dismiss(_ pick: Recommendation, as kind: FeedbackCreate.Kind) async {
        // Off the shelf right away; the server leaves it out from now on.
        response?.recommendations.removeAll { $0.id == pick.id }
        let before = kept.value
        dropKept(pick)
        do {
            try await api.sendFeedback(FeedbackCreate(
                mediaType: pick.mediaType, externalId: pick.externalId, title: pick.title, kind: kind))
            notices.say("Won't recommend \(pick.title) again") { [weak self] in await self?.undoDismiss(pick) }
        } catch {
            gone.remove(pick.id)
            if before != nil { kept.value = before }
            notices.say(error.localizedDescription)
            await load()
        }
    }

    private func undoDismiss(_ pick: Recommendation) async {
        do {
            try await api.removeFeedback(pick.mediaType, externalID: pick.externalId)
            gone.remove(pick.id)
            if onPhone, kept.value?.picks.contains(where: { $0.id == pick.id }) == false {
                kept.value?.picks.insert(pick, at: 0)
            }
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
    nonisolated static func synopsis(_ metadata: [String: JSONValue]?) -> String? {
        let raw = metadata?["overview"]?.displayString ?? metadata?["description"]?.displayString
        guard let text = raw.map(plainText), !text.isEmpty else { return nil }
        return text
    }

    /// Google Books sends HTML.
    nonisolated static func plainText(_ html: String) -> String {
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
