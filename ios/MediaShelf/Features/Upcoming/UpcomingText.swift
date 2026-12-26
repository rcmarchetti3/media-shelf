// UpcomingText.swift
// How a release date reads. Ports frontend/src/lib/upcoming.ts.

import Foundation

extension UpcomingInfo {
    /// The date as a local calendar day; parsing it as a timestamp would read
    /// it as UTC and land on the day before.
    private func day(_ calendar: Calendar) -> Date? {
        let parts = date.split(separator: "-").compactMap { Int($0) }
        guard parts.count == 3 else { return nil }
        return calendar.date(from: DateComponents(year: parts[0], month: parts[1], day: parts[2]))
    }

    /// Short label for the cover: "Jan 9", or "Out now".
    func tag(now: Date = .now, calendar: Calendar = .current) -> String {
        guard let day = day(calendar) else { return date }
        return day <= now ? "Out now" : day.formatted(.dateTime.month(.abbreviated).day())
    }

    /// "Netflix · Season 2"
    var note: String {
        let place = switch dateKind {
        case .theaters: "In theaters"
        case .digital: "Digital release"
        case .streaming: services.joined(separator: ", ")
        }
        return laterSeason.map { "\(place) · Season \($0)" } ?? place
    }

    /// "Season 2 comes to Netflix on Friday, January 9."
    func line(now: Date = .now, calendar: Calendar = .current) -> String {
        guard let day = day(calendar) else { return note }
        let when = day.formatted(.dateTime.weekday(.wide).month(.wide).day())
        let isOut = day <= now
        let places = services.joined(separator: " and ")
        switch dateKind {
        case .theaters:
            return "\(isOut ? "Opened" : "Opens") in theaters on \(when). No \(places) date yet."
        case .digital:
            return "\(isOut ? "Released" : "Releases") digitally on \(when). It may be a rental before it's on \(places)."
        case .streaming:
            if isOut {
                return "\(laterSeason.map { "Season \($0) is out" } ?? "Out") now on \(places), since \(when)."
            }
            return "\(laterSeason.map { "Season \($0) comes" } ?? "Comes") to \(places) on \(when)."
        }
    }

    /// Only worth naming past the first.
    private var laterSeason: Int? { season.flatMap { $0 > 1 ? $0 : nil } }
}
