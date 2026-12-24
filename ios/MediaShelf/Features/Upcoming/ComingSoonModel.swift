// ComingSoonModel.swift
// What's landing on the streaming services you picked, for one media type.
// Replaces the state in frontend/src/components/ComingSoonShelf.tsx.

import Foundation
import Observation

@MainActor
@Observable
final class ComingSoonModel {
    enum Order: CaseIterable {
        case match, date
        var label: String { self == .match ? "Best for you" : "By date" }
    }

    private(set) var mediaType: MediaType?
    private(set) var response: UpcomingResponse?
    private(set) var error: String?
    private(set) var isBusy = false
    var order: Order = .match

    let notices: Notices
    private let api: APIClient

    init(api: APIClient = .shared, notices: Notices = Notices()) {
        self.api = api
        self.notices = notices
    }

    var selectedServices: [StreamingService] { response?.services.filter(\.selected) ?? [] }

    /// Whether anything stands out for this library, so there's an order to choose.
    var isTailored: Bool { response?.items.contains { $0.match != nil } ?? false }

    /// The server sends date order. Sorting is stable, so ties stay in it.
    var items: [UpcomingItem] {
        let items = response?.items ?? []
        guard isTailored, order == .match else { return items }
        return items.sorted { ($0.match?.score ?? 0) > ($1.match?.score ?? 0) }
    }

    /// Loads a section the first time it's shown and keeps it after that.
    func show(_ type: MediaType) async {
        if mediaType != type {
            mediaType = type
            response = nil
            error = nil
        }
        if response == nil { await load() }
    }

    func load() async {
        guard let type = mediaType else { return }
        do {
            let loaded = try await api.upcoming(type)
            guard type == mediaType, !Task.isCancelled else { return }
            response = loaded
            error = nil
        } catch {
            guard type == mediaType, !error.isCancellation else { return }
            self.error = error.localizedDescription
        }
    }

    /// Returns true when the new choice was saved.
    func choose(_ keys: [String]) async -> Bool {
        do {
            try await api.chooseServices(keys)
        } catch {
            return false
        }
        response = nil
        await load()
        return true
    }

    /// Puts it on Up Next, and asks Seerr for it too if `download` is set.
    /// Returns true when it was added.
    func add(_ item: UpcomingItem, download: Bool) async -> Bool {
        guard !isBusy else { return false }
        isBusy = true
        defer { isBusy = false }
        let status = item.mediaType.wantStatus.rawValue
        let added: CollectionItem
        do {
            added = try await api.addToCollection(CollectionItemCreate(
                mediaType: item.mediaType, externalId: item.externalId, title: item.title,
                imageUrl: item.imageUrl, metadata: item.metadata, status: status))
        } catch APIError.http(status: 409, detail: _) {
            notices.say("\(item.title) is already in your collection")
            await load()
            return false
        } catch {
            notices.say(error.localizedDescription)
            return false
        }
        if let i = response?.items.firstIndex(where: { $0.id == item.id }) {
            response?.items[i].itemId = added.id
            response?.items[i].status = status
        }
        guard download else {
            notices.say("Added \(item.title) to Up Next")
            return true
        }
        do {
            _ = try await api.requestDownload(added.id)
            notices.say("Added \(item.title) to Up Next and requested it")
        } catch {
            notices.say("Added to Up Next, but the download didn't go through: \(error.localizedDescription)")
        }
        return true
    }

    func notInterested(_ item: UpcomingItem) async {
        response?.items.removeAll { $0.id == item.id }
        do {
            try await api.sendFeedback(FeedbackCreate(
                mediaType: item.mediaType, externalId: item.externalId, title: item.title, kind: .notInterested))
            notices.say("Won't suggest \(item.title) again") { [weak self] in await self?.undoFeedback(item) }
        } catch {
            notices.say(error.localizedDescription)
            await load()
        }
    }

    private func undoFeedback(_ item: UpcomingItem) async {
        do {
            try await api.removeFeedback(item.mediaType, externalID: item.externalId)
            await load()
        } catch {
            notices.say("Couldn't undo that")
        }
    }
}
