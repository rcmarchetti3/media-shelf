// TurntableModel.swift
// State for the Turntable tab: your records, recent plays, the last picks,
// and the Tuneshine. Replaces useTurntable.ts and the picking logic in
// TurntablePage.tsx.

import Foundation
import Observation

@MainActor
@Observable
final class TurntableModel {
    /// One line at the bottom of the screen, with Undo when there's
    /// something to take back.
    struct Notice: Identifiable, Equatable {
        enum Undo: Equatable {
            case play(Play)
            case letGo(TurntablePick)
        }
        let id = UUID()
        let text: String
        var undo: Undo? = nil
    }

    struct Hero: Equatable {
        let id: UUID
        let title: String
        let artist: String
        let imageURL: URL?
    }

    static let moods = ["Mellow", "Upbeat", "Late night", "Sunday morning", "Something I haven't played in a while"]
    static let moodLimit = 200
    /// Plays fetched: enough to count a week of listening; the list shows the newest few.
    static let playHistory = 100
    static let recentShown = 10
    private static let maxMatches = 8

    private(set) var records: [TurntableRecord] = []
    private(set) var recent: [Play] = []
    private(set) var picks: SavedPicks?
    private(set) var tuneshine: TuneshineStatus?
    private(set) var isLoaded = false
    private(set) var isPicking = false
    /// One play at a time, so a double tap can't log the same record twice.
    private(set) var isLogging = false
    /// Set only when there's nothing on screen to fall back on.
    private(set) var error: String?
    private(set) var notice: Notice?

    private let api: APIClient
    private let pollInterval: Duration
    private let pickTimeout: Duration

    init(api: APIClient = .shared, pollInterval: Duration = .seconds(2), pickTimeout: Duration = .seconds(180)) {
        self.api = api
        self.pollInterval = pollInterval
        self.pickTimeout = pickTimeout
    }

    // MARK: Derived

    /// On the Tuneshine wins; otherwise the last thing you logged.
    var hero: Hero? {
        if let showing = tuneshine?.showing {
            return Hero(id: showing.itemId, title: showing.title, artist: showing.artist,
                        imageURL: imageURL(for: showing.itemId))
        }
        return recent.first.map {
            Hero(id: $0.itemId, title: $0.title, artist: $0.artist, imageURL: imageURL(for: $0.itemId))
        }
    }

    private func imageURL(for id: UUID) -> URL? {
        records.first { $0.id == id }?.imageURL ?? recent.first { $0.itemId == id }?.imageURL
    }

    var neverPlayed: Int { records.filter { $0.lastPlayedAt == nil }.count }

    func spinsThisWeek(now: Date = .now) -> Int {
        recent.filter { $0.playedAt >= now.addingTimeInterval(-7 * 86_400) }.count
    }

    /// Never played first, then the longest since a play. Letting go records
    /// are on their way out, so they're left off.
    var gatheringDust: [TurntableRecord] {
        records.filter(\.suggestable).sorted {
            ($0.lastPlayedAt ?? .distantPast) < ($1.lastPlayedAt ?? .distantPast)
        }
    }

    func matches(_ query: String) -> [TurntableRecord] {
        let q = query.trimmingCharacters(in: .whitespaces).lowercased()
        guard !q.isEmpty else { return [] }
        return Array(records.filter { "\($0.artist) \($0.title)".lowercased().contains(q) }.prefix(Self.maxMatches))
    }

    /// "today", "yesterday", "12 days ago"
    static func playedAgo(_ date: Date, now: Date = .now, calendar: Calendar = .current) -> String {
        let days = calendar.dateComponents([.day], from: calendar.startOfDay(for: date),
                                           to: calendar.startOfDay(for: now)).day ?? 0
        return switch days {
        case ...0: "today"
        case 1: "yesterday"
        default: "\(days) days ago"
        }
    }

    // MARK: Loading

    func load() async {
        async let records = api.turntableRecords()
        async let recent = api.recentPlays(limit: Self.playHistory)
        async let picks = api.turntablePicks()
        async let tuneshine = api.tuneshine()
        do {
            (self.records, self.recent) = try await (records, recent)
            isLoaded = true
            error = nil
        } catch {
            guard !Self.isCancellation(error) else { return }
            if isLoaded { say(error.localizedDescription) } else { self.error = error.localizedDescription }
        }
        // Extras: the page works without them. Picks on their way in win
        // over the saved set.
        if let saved = try? await picks, !isPicking { self.picks = saved }
        if let status = try? await tuneshine { self.tuneshine = status }
    }

    /// Leaving the screen mid-load cancels it; that isn't worth a message.
    private static func isCancellation(_ error: any Error) -> Bool {
        Task.isCancelled || error is CancellationError
    }

    // MARK: Plays

    func play(_ itemID: UUID) async {
        guard !isLogging else { return }
        isLogging = true
        do {
            let logged = try await api.logPlay(itemID)
            say("Logged \(logged.title)", undo: .play(logged))
        } catch APIError.http(status: 404, detail: _) {
            say("That record isn't on your shelf")
            isLogging = false
            return
        } catch {
            say(error.localizedDescription)
            isLogging = false
            return
        }
        isLogging = false
        await showOnTuneshine(itemID)
        await load()
    }

    func removePlay(_ play: Play) async {
        do {
            try await api.deletePlay(play.id)
            recent.removeAll { $0.id == play.id }
            say("Removed \(play.title) from your plays")
            await load()
        } catch {
            say(error.localizedDescription)
        }
    }

    // MARK: Tuneshine

    /// A failure here never undoes the play; it only says the screen didn't
    /// change. A link can log a play before the first load, so the status
    /// may still need fetching.
    private func showOnTuneshine(_ itemID: UUID) async {
        if tuneshine == nil { tuneshine = try? await api.tuneshine() }
        guard tuneshine?.enabled == true else { return }
        do {
            tuneshine?.showing = try await api.showOnTuneshine(itemID)
        } catch {
            // Keep the Undo that's already up.
            say(error.localizedDescription, undo: notice?.undo)
        }
    }

    func stopTuneshine() async {
        do {
            try await api.stopTuneshine()
            tuneshine?.showing = nil
        } catch {
            say("Couldn't reach the Tuneshine")
        }
    }

    // MARK: Picking

    /// Picking runs on the server and can take a minute; check back until
    /// it's done. A dropped connection along the way (the phone locked, say)
    /// is retried rather than losing the ask.
    func ask(_ mood: String) async {
        guard !isPicking else { return }
        isPicking = true
        defer { isPicking = false }
        let mood = String(mood.trimmingCharacters(in: .whitespacesAndNewlines).prefix(Self.moodLimit))
        do {
            let job = try await finishedJob(try await api.askTurntable(mood: mood).jobId)
            guard job.status == "done" else { return say("Couldn't pick right now. Try again.") }
            picks = SavedPicks(mood: mood, createdAt: .now, picks: job.picks,
                               fallback: job.fallback, message: job.message)
        } catch {
            guard !Self.isCancellation(error) else { return }
            say(error.localizedDescription)
        }
    }

    private func finishedJob(_ id: String) async throws -> AskJob {
        let deadline = ContinuousClock.now + pickTimeout
        while true {
            try await Task.sleep(for: pollInterval)
            do {
                let job = try await api.turntableAsk(id)
                if job.status != "pending" { return job }
                if ContinuousClock.now >= deadline {
                    throw APIError.transport("Picking is taking too long. Try again.")
                }
            } catch APIError.transport(let message) {
                if ContinuousClock.now >= deadline { throw APIError.transport(message) }
            }
        }
    }

    /// Marks the record Letting go so it's never suggested again.
    func letGo(_ pick: TurntablePick) async {
        do {
            _ = try await api.updateCollectionItem(
                pick.id, fields: ["status": .string(ItemStatus.lettingGo.rawValue)])
            picks?.picks.removeAll { $0.id == pick.id }
            say("\(pick.item.title) won't be suggested again", undo: .letGo(pick))
            await load()
        } catch {
            say(error.localizedDescription)
        }
    }

    // MARK: Notices

    func undo(_ notice: Notice) async {
        guard let undo = notice.undo else { return }
        dismiss(notice)
        do {
            switch undo {
            case .play(let play):
                try await api.deletePlay(play.id)
            case .letGo(let pick):
                _ = try await api.updateCollectionItem(
                    pick.id, fields: ["status": .string(ItemStatus.owned.rawValue)])
                if picks?.picks.contains(where: { $0.id == pick.id }) == false { picks?.picks.append(pick) }
            }
            await load()
        } catch {
            say("Couldn't undo that")
        }
    }

    func dismiss(_ notice: Notice) {
        if self.notice?.id == notice.id { self.notice = nil }
    }

    private func say(_ text: String, undo: Notice.Undo? = nil) {
        notice = Notice(text: text, undo: undo)
    }
}
