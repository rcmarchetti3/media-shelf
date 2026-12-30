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

    private(set) var records: [TurntableRecord] = [] {
        didSet {
            crate = records.sorted { $0.filedUnder.localizedStandardCompare($1.filedUnder) == .orderedAscending }
        }
    }
    /// Every record filed by artist, the way they stand on the Duo's rack.
    private(set) var crate: [TurntableRecord] = []
    /// The record you last put the needle on here, until it's lifted.
    private(set) var needle: UUID?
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
    private let phoneModel: @MainActor () -> PhoneModel?
    private let phoneTimeout: Duration
    private let kept = KeptOnPhone<SavedPicks>(key: "turntable")

    init(api: APIClient = .shared, pollInterval: Duration = .seconds(2), pickTimeout: Duration = .seconds(180),
         phoneModel: @escaping @MainActor () -> PhoneModel? = { .current }, phoneTimeout: Duration = .seconds(60)) {
        self.api = api
        self.phoneModel = phoneModel
        self.phoneTimeout = phoneTimeout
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

    /// The Tuneshine knows best. Without one, it's where you left the needle.
    func isPlaying(_ id: UUID) -> Bool {
        if let showing = tuneshine?.showing { return showing.itemId == id }
        return needle == id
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

    /// One play per record, newest first, so a record you spun twice shows once.
    var playedShelf: [Play] {
        var seen = Set<UUID>()
        return recent.filter { seen.insert($0.itemId).inserted }
    }

    func matches(_ query: String) -> [TurntableRecord] {
        let q = query.trimmingCharacters(in: .whitespaces).lowercased()
        guard !q.isEmpty else { return [] }
        return Array(records.filter { "\($0.artist) \($0.title)".lowercased().contains(q) }.prefix(Self.maxMatches))
    }

    /// Whole minutes until the Tuneshine goes back to what it was doing.
    nonisolated static func minutesLeft(_ clearsAt: Date, now: Date = .now) -> Int {
        max(0, Int((clearsAt.timeIntervalSince(now) / 60).rounded(.up)))
    }

    /// "today", "yesterday", "12 days ago"
    nonisolated static func playedAgo(_ date: Date, now: Date = .now, calendar: Calendar = .current) -> String {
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
            guard !error.isCancellation else { return }
            if isLoaded { say(error.localizedDescription) } else { self.error = error.localizedDescription }
        }
        // Extras: the page works without them. Picks on their way in win
        // over the saved set.
        let saved = (try? await picks) ?? nil
        if !isPicking { showNewest(saved) }
        if let status = try? await tuneshine {
            // The Tuneshine went back to what it was doing, so this record's over.
            if let was = self.tuneshine?.showing?.itemId, status.showing == nil, needle == was { needle = nil }
            self.tuneshine = status
        }
    }

    /// The server's saved picks, or the ones made here if those are newer.
    /// That happens when the server couldn't be told about them.
    private func showNewest(_ saved: SavedPicks?) {
        if var mine = kept.value, (mine.createdAt ?? .distantPast) > (saved?.createdAt ?? .distantPast) {
            let shelf = Dictionary(records.filter(\.suggestable).map { ($0.id, $0) }, uniquingKeysWith: { a, _ in a })
            mine.picks = mine.picks.compactMap { pick in
                shelf[pick.id].map { TurntablePick(item: $0, reason: pick.reason) }
            }
            if !mine.picks.isEmpty { return picks = mine }
        }
        if let saved { picks = saved }
    }

    // MARK: Plays

    func play(_ itemID: UUID) async {
        guard !isLogging else { return }
        isLogging = true
        do {
            let logged = try await api.logPlay(itemID)
            needle = itemID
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
            if needle == play.itemId, recent.first?.id == play.id { needle = nil }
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

    /// The play stays logged; Undo is what takes that back.
    func liftNeedle() async {
        if tuneshine?.showing != nil { await stopTuneshine() } else { needle = nil }
    }

    func stopTuneshine() async {
        do {
            try await api.stopTuneshine()
            tuneshine?.showing = nil
            needle = nil
        } catch {
            say("Couldn't reach the Tuneshine")
        }
    }

    // MARK: Picking

    /// The phone's own model picks. The server's AI only steps in when the
    /// phone can't, or takes too long.
    func ask(_ mood: String) async {
        guard !isPicking else { return }
        isPicking = true
        defer { isPicking = false }
        let mood = String(mood.trimmingCharacters(in: .whitespacesAndNewlines).prefix(Self.moodLimit))
        if await pickOnPhone(mood) || Task.isCancelled { return }
        do {
            let id = try await api.askTurntable(mood: mood).jobId
            let job = try await finishedJob(every: pollInterval, within: pickTimeout) {
                try await api.turntableAsk(id)
            } isPending: { $0.status == "pending" }
            guard job.status == "done" else { return say("Couldn't pick right now. Try again.") }
            picks = SavedPicks(mood: mood, createdAt: .now, picks: job.picks,
                               fallback: job.fallback, message: job.message)
        } catch {
            guard !error.isCancellation else { return }
            say(error.localizedDescription)
        }
    }

    private func pickOnPhone(_ mood: String) async -> Bool {
        guard let model = phoneModel() else { return false }
        do {
            // Read again for every ask, so new records, ratings and plays count.
            async let library = Library.load(from: api)
            async let fresh = api.turntableRecords()
            let (shelf, current) = try await (library, fresh)
            records = current
            let chosen = try await PhonePicker.within(phoneTimeout) {
                try await PhoneTurntable.pick(for: mood, from: current, library: shelf, using: model)
            }
            let made = SavedPicks(mood: mood, createdAt: .now, picks: chosen, fallback: false, message: nil, onPhone: true)
            picks = made
            kept.value = made
            // Not being able to share them doesn't spoil them.
            try? await api.saveTurntablePicks(PhonePicksUpdate(
                mood: mood, picks: chosen.map { .init(itemId: $0.id, reason: $0.reason) }))
            return true
        } catch {
            return false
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
                if needle == play.itemId { needle = nil }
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
