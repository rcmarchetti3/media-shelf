// DownloadsModel.swift
// Where Up Next movies and shows stand in Seerr and the download queue.
// Replaces useDownloadStates.ts and the calls in lib/downloads.ts. The
// server only answers admins, so callers check that first.
//
// AppTabView owns the one copy, so a download asked for on the detail screen
// shows on the shelf behind it.

import Foundation
import Observation

@MainActor
@Observable
final class DownloadsModel {
    struct Entry: Equatable {
        var state: DownloadState
        var progress: DownloadProgress?
    }

    /// Empty until known, or when Seerr isn't set up.
    private(set) var entries: [UUID: Entry] = [:]
    private(set) var fixEnabled = false
    private(set) var requesting: Set<UUID> = []
    /// Why the last request for an item didn't go through.
    private(set) var errors: [UUID: String] = [:]

    private let api: APIClient
    private let refreshInterval: Duration

    init(api: APIClient = .shared, refreshInterval: Duration = .seconds(60)) {
        self.api = api
        self.refreshInterval = refreshInterval
    }

    nonisolated static func isDownloadable(_ item: CollectionItem) -> Bool {
        item.mediaType.isDownloadable && item.itemStatus == .wantToWatch
    }

    /// Checks these items now, then again every minute while any of them can
    /// still change. Runs until its task is cancelled.
    func watch(_ ids: [UUID]) async {
        guard !ids.isEmpty else { return }
        await refresh(ids)
        while !Task.isCancelled {
            try? await Task.sleep(for: refreshInterval)
            if Task.isCancelled { return }
            // Checked after the wait, so a download requested meanwhile counts.
            if ids.contains(where: { entries[$0]?.state.isActive == true }) { await refresh(ids) }
        }
    }

    /// Download status is a nice-to-have: a failure leaves what's there.
    func refresh(_ ids: [UUID]) async {
        for start in stride(from: 0, to: ids.count, by: APIClient.downloadStatusLimit) {
            let batch = Array(ids[start..<min(start + APIClient.downloadStatusLimit, ids.count)])
            guard let status = try? await api.downloadStatus(batch), status.enabled else { return }
            fixEnabled = status.fixEnabled
            for id in batch {
                let key = id.uuidString.lowercased()
                entries[id] = status.states[key].map { Entry(state: $0, progress: status.progress[key]) }
            }
        }
    }

    func request(_ id: UUID) async {
        guard requesting.insert(id).inserted else { return }
        defer { requesting.remove(id) }
        errors[id] = nil
        do {
            entries[id] = Entry(state: try await api.requestDownload(id), progress: nil)
        } catch {
            errors[id] = error.localizedDescription
        }
    }

    /// "07:50:29" is "About 7h 50m left"; "1.02:00:00" is "About 1d 2h left".
    nonisolated static func describeTimeLeft(_ timeleft: String?) -> String? {
        guard let timeleft, !timeleft.isEmpty else { return nil }
        var days = 0
        var clock = Substring(timeleft)
        if let dot = clock.firstIndex(of: "."), dot < (clock.firstIndex(of: ":") ?? clock.endIndex) {
            days = Int(clock[..<dot]) ?? 0
            clock = clock[clock.index(after: dot)...]
        }
        let parts = clock.split(separator: ":").map { Int($0) ?? 0 }
        let hours = parts.first ?? 0
        let minutes = parts.count > 1 ? parts[1] : 0
        if days > 0 { return "About \(days)d \(hours)h left" }
        if hours > 0 { return "About \(hours)h \(minutes)m left" }
        if minutes > 0 { return "About \(minutes)m left" }
        return "Finishing up"
    }
}
