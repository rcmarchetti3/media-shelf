// WatchModel.swift
// "What should I watch?" on For You. Replaces the state in
// frontend/src/components/WatchPicker.tsx.

import Foundation
import Observation

@MainActor
@Observable
final class WatchModel {
    static let prompts = ["Something light", "Under two hours", "Edge of my seat", "A comfort rewatch", "Something to binge"]
    static let promptLimit = 200

    var kind: WatchKind = .any
    var source: WatchSource = .both
    private(set) var result: SavedWatchPicks?
    private(set) var isPicking = false
    /// The pick being added to Up Next.
    private(set) var adding: WatchPick.ID?

    let notices: Notices
    private let api: APIClient
    private let pollInterval: Duration
    private let timeout: Duration
    private let phoneModel: @MainActor () -> PhoneModel?
    private let phoneTimeout: Duration
    private let kept = KeptOnPhone<SavedWatchPicks>(key: "watch")

    init(api: APIClient = .shared, notices: Notices = Notices(),
         pollInterval: Duration = .seconds(2), timeout: Duration = .seconds(300),
         phoneModel: @escaping @MainActor () -> PhoneModel? = { .current }, phoneTimeout: Duration = .seconds(120)) {
        self.phoneModel = phoneModel
        self.phoneTimeout = phoneTimeout
        self.api = api
        self.notices = notices
        self.pollInterval = pollInterval
        self.timeout = timeout
    }

    /// Last time's picks, with the switches set the way they were. The page
    /// works without them, and a newer ask always wins.
    func load() async {
        guard result == nil, !isPicking else { return }
        let asked = (try? await api.watchPicks()) ?? nil
        // The server doesn't know about picks made here, so the newest wins.
        let newest = [asked, kept.value].compactMap { $0 }.max { ($0.createdAt ?? .distantPast) < ($1.createdAt ?? .distantPast) }
        guard let saved = newest, result == nil, !isPicking else { return }
        result = saved
        kind = saved.kind
        source = saved.source
    }

    /// The phone's own model picks; the server's AI is the backup.
    func ask(_ prompt: String) async {
        guard !isPicking else { return }
        isPicking = true
        defer { isPicking = false }
        let ask = WatchAsk(
            prompt: String(prompt.trimmingCharacters(in: .whitespacesAndNewlines).prefix(Self.promptLimit)),
            kind: kind, source: source)
        if await pickOnPhone(ask) || Task.isCancelled { return }
        do {
            let id = try await api.askWatch(ask).jobId
            let job = try await finishedJob(every: pollInterval, within: timeout) {
                try await api.watchAsk(id)
            } isPending: { $0.status == "pending" }
            guard job.status == "done" else { return notices.say("Couldn't pick right now. Try again.") }
            result = SavedWatchPicks(prompt: ask.prompt, kind: ask.kind, source: ask.source,
                                     createdAt: .now, picks: job.picks, message: job.message)
        } catch {
            if !error.isCancellation { notices.say(error.localizedDescription) }
        }
    }

    private func pickOnPhone(_ ask: WatchAsk) async -> Bool {
        guard let model = phoneModel() else { return false }
        do {
            // Read again for every ask, so it goes by the library as it is now.
            let library = try await Library.load(from: api)
            let made = try await PhonePicker.within(phoneTimeout) { [api] in
                try await PhoneWatch.pick(for: ask, library: library, using: model) {
                    try await PhoneCatalog.load(from: api, library: library)
                }
            }
            result = SavedWatchPicks(prompt: ask.prompt, kind: ask.kind, source: ask.source, createdAt: .now,
                                     picks: made.picks, message: made.message, onPhone: true)
            keep()
            return true
        } catch {
            return false
        }
    }

    /// Added and waved off picks have to stay that way next time.
    private func keep() {
        if result?.onPhone == true { kept.value = result }
    }

    func addToUpNext(_ pick: WatchPick) async {
        guard adding == nil, pick.itemId == nil else { return }
        adding = pick.id
        defer { adding = nil }
        let status = pick.mediaType.wantStatus.rawValue
        do {
            let item = try await api.addToCollection(CollectionItemCreate(
                mediaType: pick.mediaType, externalId: pick.externalId, title: pick.title,
                imageUrl: pick.imageUrl, metadata: pick.metadata ?? [:], status: status))
            if let i = result?.picks.firstIndex(where: { $0.id == pick.id }) {
                result?.picks[i].itemId = item.id
                result?.picks[i].status = status
                keep()
            }
            notices.say("Added \(pick.title) to Up Next")
        } catch APIError.http(status: 409, detail: _) {
            notices.say("\(pick.title) is already in your collection")
        } catch {
            notices.say(error.localizedDescription)
        }
    }

    /// Never suggested again, here or in the picks below.
    func notInterested(_ pick: WatchPick) async {
        guard let externalID = pick.externalId,
              let index = result?.picks.firstIndex(where: { $0.id == pick.id })
        else { return }
        result?.picks.remove(at: index)
        keep()
        do {
            try await api.sendFeedback(FeedbackCreate(
                mediaType: pick.mediaType, externalId: externalID, title: pick.title, kind: .notInterested))
            notices.say("Won't suggest \(pick.title) again") { [weak self] in
                await self?.undoNotInterested(pick, externalID: externalID, at: index)
            }
        } catch {
            putBack(pick, at: index)
            notices.say(error.localizedDescription)
        }
    }

    private func undoNotInterested(_ pick: WatchPick, externalID: String, at index: Int) async {
        do {
            try await api.removeFeedback(pick.mediaType, externalID: externalID)
            putBack(pick, at: index)
        } catch {
            notices.say("Couldn't undo that")
        }
    }

    private func putBack(_ pick: WatchPick, at index: Int) {
        guard let count = result?.picks.count, result?.picks.contains(where: { $0.id == pick.id }) == false else { return }
        result?.picks.insert(pick, at: min(index, count))
        keep()
    }
}
