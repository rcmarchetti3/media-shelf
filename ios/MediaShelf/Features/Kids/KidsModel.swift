// KidsModel.swift
// The child's shelf: what's on it and where each download stands. Movies and
// shows added here go to the child's own Plex library by themselves.
// Replaces frontend/src/lib/kids.ts and the state in KidsPage.tsx.
//
// The server decides whether there is one and whose name it carries, and only
// tells admins.

import Foundation
import Observation

@MainActor
@Observable
final class KidsModel {
    static let types: [MediaType] = [.show, .movie, .book]

    private(set) var shelf: KidsShelf?
    private(set) var items: [KidsItem] = []
    private(set) var entries: [UUID: DownloadsModel.Entry] = [:]
    private(set) var fixEnabled = false
    private(set) var isLoading = false
    private(set) var error: String?
    /// Titles with a request on its way to the server.
    private(set) var requesting: Set<UUID> = []
    /// Why the last download request for a title didn't go through.
    private(set) var requestErrors: [UUID: String] = [:]
    /// Nil shows everything.
    var filter: MediaType?
    let notices = Notices()

    private let api: APIClient
    private let refreshInterval: Duration

    init(api: APIClient = .shared, refreshInterval: Duration = .seconds(60)) {
        self.api = api
        self.refreshInterval = refreshInterval
    }

    var isEnabled: Bool { shelf?.enabled == true }
    var name: String { shelf?.name ?? "" }
    /// "Sam’s", or "Kids’" for the name it has until the server gives it another.
    var possessive: String { name == "Kids" ? "Kids’" : "\(name)’s" }

    func shown(matching search: String) -> [KidsItem] {
        let search = search.trimmingCharacters(in: .whitespaces)
        return items.filter {
            (filter == nil || $0.mediaType == filter) && (search.isEmpty || $0.title.localizedCaseInsensitiveContains(search))
        }
    }

    func contains(_ result: SearchResult, as type: MediaType) -> Bool {
        items.contains { $0.externalId == result.externalId && $0.mediaType == type }
    }

    /// Asks whether to show the section. An older server doesn't know, so a
    /// failure just leaves it off.
    func loadShelf(isAdmin: Bool) async {
        guard isAdmin, shelf == nil else { return }
        shelf = try? await api.kidsShelf()
    }

    /// Changes what you call the section, here and on the web.
    func rename(to name: String) async throws {
        shelf = try await api.renameKidsShelf(name.trimmingCharacters(in: .whitespaces))
    }

    func load() async {
        isLoading = true
        defer { isLoading = false }
        error = nil
        do {
            items = try await api.kidsItems()
        } catch {
            if !error.isCancellation { self.error = error.localizedDescription }
        }
        await refreshStatus()
    }

    /// Loads the shelf, then checks downloads every minute while any can still
    /// change. Runs until its task is cancelled.
    func watch() async {
        await load()
        while !Task.isCancelled {
            try? await Task.sleep(for: refreshInterval)
            if Task.isCancelled { return }
            if entries.values.contains(where: \.state.isActive) { await refreshStatus() }
        }
    }

    /// Download status is a nice-to-have: a failure leaves what's there.
    func refreshStatus() async {
        guard let status = try? await api.kidsStatus() else { return }
        fixEnabled = status.fixEnabled
        var fresh: [UUID: DownloadsModel.Entry] = [:]
        for (key, state) in status.states {
            guard let id = UUID(uuidString: key) else { continue }
            fresh[id] = .init(state: state, progress: status.progress[key])
        }
        entries = fresh
    }

    /// Puts a title on the shelf. True when it's there afterwards.
    func add(_ result: SearchResult, as type: MediaType) async -> Bool {
        do {
            let added = try await api.addForKids(KidsItemCreate(
                mediaType: type, externalId: result.externalId, title: result.title,
                imageUrl: result.imageUrl, metadata: result.metadata))
            items.insert(added.item, at: 0)
            if let state = added.state { entries[added.item.id] = .init(state: state) }
            notices.say(line(for: added))
            return true
        } catch {
            notices.say(error.localizedDescription)
            return false
        }
    }

    private func line(for added: KidsAdded) -> String {
        let title = added.item.title
        if let error = added.error { return "Added, but the download didn’t start: \(error)" }
        return switch added.state {
        case .requested: "Downloading “\(title)” for \(name)"
        case .available: "Added. “\(title)” is already in \(possessive) library"
        case .elsewhere: "Added. “\(title)” is already in the main library, so it wasn’t downloaded again"
        default: "Added “\(title)” to \(possessive) shelf"
        }
    }

    /// Off the shelf only. The download and its files in Plex stay.
    func remove(_ item: KidsItem) async -> Bool {
        do {
            try await api.removeForKids(item.id)
            items.removeAll { $0.id == item.id }
            entries[item.id] = nil
            notices.say("Took “\(item.title)” off \(possessive) shelf")
            return true
        } catch {
            requestErrors[item.id] = error.localizedDescription
            return false
        }
    }

    /// Tries again after a download that didn't start.
    func download(_ id: UUID) async {
        guard requesting.insert(id).inserted else { return }
        defer { requesting.remove(id) }
        requestErrors[id] = nil
        do {
            entries[id] = .init(state: try await api.downloadForKids(id))
        } catch {
            requestErrors[id] = error.localizedDescription
        }
    }
}
