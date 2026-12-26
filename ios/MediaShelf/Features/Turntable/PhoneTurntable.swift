// PhoneTurntable.swift
// "What should I play?" on the phone's own model. The questions follow
// backend/app/services/turntable.py, cut to fit a smaller model.

import Foundation

enum PhoneTurntable {
    private static let instructions = """
        You help a vinyl collector choose what to put on the turntable next, from their own records. \
        Pick records by their number. Balance fitting the mood with rotation: prefer records that haven't \
        been played in a while or ever, unless the mood clearly calls for a recent one. Give each pick one \
        short sentence on why it fits, going only by what its line says about the music. Plain text.
        """
    private static let maxPicks = 5
    private static let tasteLimit = 700

    static func pick(
        for mood: String, from records: [TurntableRecord], library: Library, using model: PhoneModel, now: Date = .now
    ) async throws -> [TurntablePick] {
        // Longest unplayed first: a shelf too big to read whole loses what
        // was on most recently. Shuffled before, so ties differ each time.
        let shelf = records.filter(\.suggestable).shuffled().sorted {
            ($0.lastPlayedAt ?? .distantPast) < ($1.lastPlayedAt ?? .distantPast)
        }
        guard !shelf.isEmpty else { throw PhoneModel.Failure.nothingFit }
        let details = Dictionary(library.items.map { ($0.id, $0) }, uniquingKeysWith: { a, _ in a })
        let pool = try await suited(to: mood, from: shelf, details: details, using: model)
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

    // MARK: What suits the mood

    /// Sounds for the moods with a button. Left to itself, the model called
    /// slow jazz upbeat.
    private static let sounds: [String: [String]] = [
        "mellow": ["Ambient", "Cool Jazz", "Modal", "Folk", "Folk Rock", "Soft Rock", "Bossa Nova", "Downtempo", "Neo Soul",
                   "Soul", "Acoustic", "Singer/Songwriter", "Singer-Songwriter", "Dream Pop", "Trip Hop", "Yacht Rock", "Vocal",
                   "Easy Listening", "Smooth Jazz", "Ballad"],
        "upbeat": ["Funk", "Disco", "Synth-pop", "New Wave", "Power Pop", "Rock & Roll", "Dance-pop", "Afrobeat", "Ska", "Boogie",
                   "House", "Motown", "Rhythm & Blues", "Pop Rock", "Pop Rap", "Electro", "Rockabilly", "Swing", "Punk", "Salsa",
                   "Garage Rock", "Surf", "Indie Pop"],
        "late night": ["Trip Hop", "Downtempo", "Cool Jazz", "Modal", "Hard Bop", "Ambient", "Neo Soul", "Contemporary R&B",
                       "Dream Pop", "Shoegaze", "Deep House", "Minimal", "Darkwave", "Slowcore", "Blues", "Post Bop", "Boom Bap",
                       "Jazzy Hip-Hop"],
        "sunday morning": ["Folk", "Folk Rock", "Soul", "Gospel", "Bossa Nova", "Cool Jazz", "Soft Rock", "Country", "Acoustic",
                           "Country Rock", "Singer/Songwriter", "Singer-Songwriter", "Vocal", "Easy Listening", "Classical",
                           "Reggae"],
    ]
    private static let unplayedMood = "something i haven't played in a while"
    /// Enough to choose from, and few enough to read in one go.
    private static let enough = 8, most = 45
    /// Records nobody labelled with a genre still get a chance.
    private static let mostUnlabelled = 8

    /// The part of the shelf to choose from: records whose genres and styles
    /// go with the mood, or everything when that leaves too few.
    private static func suited(
        to mood: String, from shelf: [TurntableRecord], details: [UUID: CollectionItem], using model: PhoneModel
    ) async throws -> [TurntableRecord] {
        guard !mood.isEmpty, shelf.count > enough else { return shelf }
        if mood.lowercased().replacingOccurrences(of: "\u{2019}", with: "'") == unplayedMood { return Array(shelf.prefix(most)) }

        func labels(_ record: TurntableRecord) -> [String] {
            details[record.id].map { $0.styles.isEmpty ? $0.genres : $0.styles } ?? []
        }
        func sound(_ record: TurntableRecord) -> [String] {
            details[record.id].map { $0.genres + $0.styles } ?? []
        }
        let suits: Set<String>
        var heard = labels
        if let known = sounds[mood.lowercased()] {
            suits = Set(known.map { $0.lowercased() })
        } else {
            // Any other mood: which of the sounds on this shelf go with it?
            let all = Array(Set(shelf.flatMap(sound))).sorted()
            guard all.count > enough else { return shelf }
            let chosen = try? await PhonePicker.shortlist(
                all, question: "Which of these kinds of music fit this mood: \(mood)?",
                instructions: "You know music well. Choose the kinds of music that fit a mood.", using: model)
            try Task.checkCancellation()
            heard = sound
            suits = Set((chosen ?? []).map { all[$0].lowercased() })
        }
        let fits = shelf.filter { heard($0).contains { suits.contains($0.lowercased()) } }
        guard fits.count >= enough else { return shelf }
        return Array(fits.prefix(most - mostUnlabelled)) + shelf.filter { labels($0).isEmpty }.prefix(mostUnlabelled)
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
