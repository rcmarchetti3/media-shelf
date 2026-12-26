// YearReviewModel.swift
// What you finished in a year, and fixing the month. Replaces lib/year.ts
// and the state in YearReviewPage.tsx.

import Foundation
import Observation

@MainActor
@Observable
final class YearReviewModel {
    /// The server sorts dates into years in this zone (YEAR_TZ in its config).
    nonisolated static let timeZone = TimeZone(identifier: "America/New_York") ?? .current
    /// The order sections appear in, like the web's.
    static let typeOrder: [MediaType] = [.show, .movie, .documentary, .book, .audiobook, .game, .vinyl]
    static let firstYear = 2000

    struct Group: Identifiable {
        let type: MediaType
        let items: [YearReviewItem]
        var id: MediaType { type }
    }

    let thisYear: Int
    private(set) var year: Int
    private(set) var data: YearData?
    private(set) var error: String?
    private(set) var isSaving = false

    let notices: Notices
    private let api: APIClient

    init(api: APIClient = .shared, notices: Notices = Notices(), now: Date = .now) {
        self.api = api
        self.notices = notices
        let current = Calendar.current.component(.year, from: now)
        thisYear = current
        year = current
    }

    var dated: [Group] { Self.grouped(data?.review.dated ?? []) }
    var fromImport: [Group] { Self.grouped(data?.review.importDay ?? []) }

    func isDated(_ item: YearReviewItem) -> Bool {
        data?.review.dated.contains { $0.id == item.id } ?? false
    }

    /// "12 TV shows · 30 movies"
    var totalsLine: String? {
        guard let data else { return nil }
        let parts = Self.typeOrder.compactMap { type -> String? in
            guard let count = data.totals[type.rawValue], count > 0 else { return nil }
            return "\(count) \(type.label)"
        }
        return parts.isEmpty ? "Nothing in this year yet." : parts.joined(separator: " · ")
    }

    private static func grouped(_ items: [YearReviewItem]) -> [Group] {
        typeOrder.compactMap { type in
            let matching = items.filter { $0.mediaType == type }
            return matching.isEmpty ? nil : Group(type: type, items: matching)
        }
    }

    func show(_ newYear: Int) async {
        guard newYear != year, (Self.firstYear...thisYear).contains(newYear) else { return }
        year = newYear
        data = nil
        await load()
    }

    func load() async {
        let wanted = year
        do {
            let loaded = try await api.year(wanted)
            // Tapping through years quickly: only the last one counts.
            guard wanted == year else { return }
            data = loaded
            error = nil
        } catch {
            guard wanted == year, !error.isCancellation else { return }
            self.error = error.localizedDescription
        }
    }

    func setMonth(_ month: Int, for item: YearReviewItem) async {
        await save(item, finishedAt: .string(Self.dateString(year: year, month: month)), done: "added to \(year)")
    }

    func remove(_ item: YearReviewItem) async {
        await save(item, finishedAt: .null, done: "removed from \(year)")
    }

    private func save(_ item: YearReviewItem, finishedAt: JSONValue, done: String) async {
        guard !isSaving else { return }
        isSaving = true
        defer { isSaving = false }
        do {
            _ = try await api.updateCollectionItem(item.id, fields: ["finished_at": finishedAt])
            notices.say("\(item.title) \(done)")
            await load()
        } catch {
            notices.say(error.localizedDescription)
        }
    }

    /// The 15th at 16:00 UTC, noon in New York: safely inside the month in
    /// any US time zone.
    nonisolated static func dateString(year: Int, month: Int) -> String {
        String(format: "%04d-%02d-15T16:00:00Z", year, month)
    }

    /// Month (1 to 12) a date falls in, the way the server reads it.
    nonisolated static func month(of date: Date) -> Int {
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = timeZone
        return calendar.component(.month, from: date)
    }
}
