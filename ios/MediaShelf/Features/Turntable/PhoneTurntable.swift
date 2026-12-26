// PhoneTurntable.swift
// "What should I play?" on the phone's own model. The questions follow
// backend/app/services/turntable.py, cut to fit a smaller model.

import Foundation

enum PhoneTurntable {
    private static let instructions = """
        You help a vinyl collector choose what to put on the turntable next, from their own records. \
        Pick records by their number. Balance fitting the mood with rotation: prefer records that haven't \
        been played in a while or ever, unless the mood clearly calls for a recent one. Give each pick one \
        short sentence on why it fits. Plain text.
        """
    private static let maxPicks = 5
    private static let tasteLimit = 700

    static func pick(
        for mood: String, from records: [TurntableRecord], library: Library, using model: PhoneModel, now: Date = .now
    ) async throws -> [TurntablePick] {
        // Longest unplayed first: a shelf too big to read whole loses what
        // was on most recently.
        let pool = records.filter(\.suggestable).sorted {
            ($0.lastPlayedAt ?? .distantPast) < ($1.lastPlayedAt ?? .distantPast)
        }
        guard !pool.isEmpty else { throw PhoneModel.Failure.nothingFit }
        let details = Dictionary(library.items.map { ($0.id, $0) }, uniquingKeysWith: { a, _ in a })
        let ask = mood.isEmpty
            ? "No particular mood: surprise me, favouring records that haven't been played in a while."
            : "Mood: \(mood)"
        let choices = try await PhonePicker.choose(
            .few, from: pool.map { line($0, details: details[$0.id], now: now) },
            question: "\(ask)\n\nTheir taste:\n\(library.taste(for: [.vinyl], limit: tasteLimit))",
            instructions: instructions, using: model)
        return choices.prefix(maxPicks).map {
            TurntablePick(item: pool[$0.index], reason: $0.reason.isEmpty ? nil : $0.reason)
        }
    }

    /// "Miles Davis – Kind of Blue (1959) · Jazz; Modal · ★5 · last played 12 days ago"
    static func line(_ record: TurntableRecord, details: CollectionItem?, now: Date) -> String {
        var parts = [record.artist.isEmpty || record.title.hasPrefix(record.artist)
            ? record.title : "\(record.artist) – \(record.title)"]
        if let year = details?.releaseYear { parts[0] += " (\(year))" }
        if let details {
            var seen = Set<String>()
            let sound = (details.genres + details.styles).filter { seen.insert($0).inserted }.prefix(4)
            if !sound.isEmpty { parts.append(sound.joined(separator: "; ")) }
            if !details.tags.isEmpty { parts.append("tags: " + details.tags.prefix(4).joined(separator: ", ")) }
            if let rating = details.rating { parts.append("★\(rating)") }
            if details.isFavorite { parts.append("favorite") }
        }
        parts.append(record.lastPlayedAt.map { "played \(TurntableModel.playedAgo($0, now: now))" } ?? "never played")
        return parts.joined(separator: " · ")
    }
}
