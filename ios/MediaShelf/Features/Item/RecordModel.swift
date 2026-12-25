// RecordModel.swift
// What the detail screen can do with a record on your shelf: log a play, and
// get a digital copy through Lidarr. Replaces handlePlay in
// ItemDetailPage.tsx and the state in DigitalCopyButton.tsx.

import Foundation
import Observation

@MainActor
@Observable
final class RecordModel {
    /// Nil until known, and for good when Lidarr isn't set up.
    private(set) var copy: DownloadState?
    private(set) var copyProgress: DownloadProgress?
    private(set) var isMatching = false
    private(set) var isLogging = false

    let notices: Notices
    private let api: APIClient
    private let refreshInterval: Duration

    init(api: APIClient = .shared, notices: Notices = Notices(), refreshInterval: Duration = .seconds(60)) {
        self.api = api
        self.notices = notices
        self.refreshInterval = refreshInterval
    }

    nonisolated static func isOnShelf(_ item: CollectionItem) -> Bool {
        item.mediaType == .vinyl && !(item.itemStatus.map(ItemStatus.wants.contains) ?? false)
    }

    /// `onChange` runs after the play is saved, and again if it's undone.
    func play(_ item: CollectionItem, onChange: @escaping @MainActor () async -> Void) async {
        guard !isLogging else { return }
        isLogging = true
        let play: Play
        do {
            play = try await api.logPlay(item.id)
        } catch {
            isLogging = false
            notices.say(error.localizedDescription)
            return
        }
        isLogging = false
        let undo: @MainActor () async -> Void = { [api, notices] in
            do {
                try await api.deletePlay(play.id)
                await onChange()
            } catch {
                notices.say("Couldn't undo that play")
            }
        }
        notices.say("Logged \(play.title)", undo: undo)
        await onChange()

        // The play counts either way; this only says the screen didn't change.
        guard (try? await api.tuneshine())?.enabled == true else { return }
        do {
            _ = try await api.showOnTuneshine(item.id)
        } catch {
            notices.say(error.localizedDescription, undo: undo)
        }
    }

    // MARK: Digital copy

    /// Checks now, then every minute while it can still change. Runs until
    /// its task is cancelled.
    func watchCopy(of id: UUID) async {
        await refreshCopy(of: id)
        while !Task.isCancelled {
            try? await Task.sleep(for: refreshInterval)
            if Task.isCancelled { return }
            if copy?.isActive == true { await refreshCopy(of: id) }
        }
    }

    /// A nice-to-have: a failure leaves what's there.
    func refreshCopy(of id: UUID) async {
        guard let status = try? await api.digitalCopyStatus([id]), status.enabled else { return }
        let key = id.uuidString.lowercased()
        copy = status.states[key]
        copyProgress = status.progress[key]
    }

    func requestCopy(of item: CollectionItem, onChange: @MainActor () async -> Void) async {
        guard !isMatching else { return }
        isMatching = true
        defer { isMatching = false }
        do {
            copy = try await api.requestDigitalCopy(item.id)
            notices.say(copy == .available
                        ? "\(item.title) is already in your music library"
                        : "Looking for a digital copy of \(item.title)")
            // The first match is saved on the record.
            await onChange()
        } catch {
            notices.say(error.localizedDescription)
        }
    }
}
