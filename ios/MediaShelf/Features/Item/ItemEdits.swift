// ItemEdits.swift
// What the edit sheet has changed so far, and the PATCH body it turns into.
// Replaces the form state and handleSave in ItemDetailPage.tsx.
//
// Only what changed is sent. The server dates an item from its status
// change, so sending an untouched status or date could move it in the year.

import Foundation

struct ItemEdits: Equatable {
    /// The season boxes own these, so they're not listed as plain fields.
    static let seasonKeys: Set<String> = ["current_season", "total_seasons", "seasons_watched"]
    static let mostSeasonsShown = 60

    struct Field: Identifiable, Equatable {
        let key: String
        var text: String
        var id: String { key }
        var label: String { key.replacingOccurrences(of: "_", with: " ").capitalized }
    }

    let item: CollectionItem
    var status: ItemStatus?
    /// A local day; only its year, month, and day count.
    var finishedOn: Date?
    var currentSeason: String
    var totalSeasons: String
    private(set) var seasonsWatched: Set<Int>
    var tags: String
    var notes: String
    private(set) var fields: [Field]

    /// `liveSeasons` is TMDB's count, which moves on when a new season airs.
    init(item: CollectionItem, liveSeasons: Int? = nil) {
        self.item = item
        status = item.itemStatus
        finishedOn = item.finishedAt.map(Self.localDay)
        currentSeason = item.currentSeason.map(String.init) ?? ""
        let total = max(item.totalSeasons ?? 0, liveSeasons ?? 0)
        totalSeasons = total > 0 ? String(total) : ""
        seasonsWatched = item.seasonsWatched
        tags = item.tags.joined(separator: ", ")
        notes = item.notes ?? ""
        fields = item.metadata
            .filter { !Self.seasonKeys.contains($0.key) && $0.value.isEditableText }
            .map { Field(key: $0.key, text: $0.value.displayString ?? "") }
            .sorted { $0.key < $1.key }
    }

    // MARK: Seasons

    var seasonCount: Int { min(Int(totalSeasons) ?? 0, Self.mostSeasonsShown) }

    /// Ticking seasons off also moves the status along, like the web does.
    mutating func toggleSeason(_ season: Int) {
        if seasonsWatched.remove(season) == nil { seasonsWatched.insert(season) }
        status = Self.suggestedStatus(from: status, watched: seasonsWatched.count, total: Int(totalSeasons) ?? 0)
    }

    static func suggestedStatus(from current: ItemStatus?, watched: Int, total: Int) -> ItemStatus? {
        // Dropping a show is a deliberate call; logging old seasons shouldn't undo it.
        if current == .dropped || watched == 0 { return current }
        if total > 0, watched >= total { return .completed }
        if current == nil || current == .wantToWatch || current == .completed { return .watching }
        return current
    }

    // MARK: Fields

    func text(for key: String) -> String { fields.first { $0.key == key }?.text ?? "" }

    mutating func setText(_ text: String, for key: String) {
        if let i = fields.firstIndex(where: { $0.key == key }) { fields[i].text = text }
    }

    mutating func removeField(_ key: String) { fields.removeAll { $0.key == key } }

    /// "Vinyl Color" is stored as "vinyl_color". False if there's already one.
    mutating func addField(named name: String, value: String) -> Bool {
        let key = name.lowercased().split(whereSeparator: \.isWhitespace).joined(separator: "_")
        guard !key.isEmpty, !Self.seasonKeys.contains(key), !fields.contains(where: { $0.key == key }) else { return false }
        // Something the form can't show, like a tracklist, is already there.
        if let existing = item.metadata[key], !existing.isEditableText, existing != .null { return false }
        fields.append(Field(key: key, text: value))
        return true
    }

    // MARK: Saving

    func patch() -> [String: JSONValue] {
        var out: [String: JSONValue] = [:]
        if status != item.itemStatus { out["status"] = status.map { .string($0.rawValue) } ?? .null }

        let day = finishedOn.map(Self.dayString)
        if day != item.finishedAt.map({ Self.dayString(Self.localDay($0)) }) {
            // Noon in New York, so it's the same day in any US time zone.
            out["finished_at"] = day.map { .string("\($0)T16:00:00Z") } ?? .null
        }

        if notes != (item.notes ?? "") { out["notes"] = notes.isEmpty ? .null : .string(notes) }

        let newTags = Self.list(tags)
        if newTags != item.tags { out["tags"] = .array(newTags.map(JSONValue.string)) }

        let metadata = editedMetadata()
        if metadata != item.metadata { out["metadata"] = .object(metadata) }
        return out
    }

    private func editedMetadata() -> [String: JSONValue] {
        var out = item.metadata
        for (key, value) in item.metadata where !Self.seasonKeys.contains(key) && value.isEditableText {
            guard let field = fields.first(where: { $0.key == key }) else {
                out[key] = nil
                continue
            }
            if field.text != (value.displayString ?? "") { out[key] = Self.parse(field.text, like: value) }
        }
        for field in fields where item.metadata[field.key] == nil || item.metadata[field.key] == .null {
            if !field.text.isEmpty { out[field.key] = .string(field.text) }
        }
        if item.mediaType == .show {
            out["current_season"] = Int(currentSeason).map { .number(Double($0)) }
            out["total_seasons"] = Int(totalSeasons).map { .number(Double($0)) }
            out["seasons_watched"] = seasonsWatched.isEmpty
                ? nil : .array(seasonsWatched.sorted().map { .number(Double($0)) })
        }
        return out
    }

    /// Keeps the kind of value that was there. Nil when it was cleared.
    private static func parse(_ text: String, like original: JSONValue) -> JSONValue? {
        if text.isEmpty { return nil }
        switch original {
        case .array: return .array(list(text).map(JSONValue.string))
        case .number: return Double(text).map(JSONValue.number) ?? .string(text)
        case .bool: return .bool(["true", "yes", "1"].contains(text.lowercased()))
        default: return .string(text)
        }
    }

    private static func list(_ text: String) -> [String] {
        text.split(separator: ",").map { $0.trimmingCharacters(in: .whitespaces) }.filter { !$0.isEmpty }
    }

    // MARK: Days

    /// The server reads dates in New York, so take the day from there and
    /// show that same day in the phone's own calendar.
    static func localDay(_ date: Date) -> Date {
        var newYork = Calendar(identifier: .gregorian)
        newYork.timeZone = YearReviewModel.timeZone
        var day = newYork.dateComponents([.year, .month, .day], from: date)
        day.hour = 12
        var local = Calendar(identifier: .gregorian)
        local.timeZone = .current
        return local.date(from: day) ?? date
    }

    static func dayString(_ day: Date) -> String {
        var local = Calendar(identifier: .gregorian)
        local.timeZone = .current
        let parts = local.dateComponents([.year, .month, .day], from: day)
        return String(format: "%04d-%02d-%02d", parts.year ?? 0, parts.month ?? 0, parts.day ?? 0)
    }
}

private extension JSONValue {
    /// Can go through a text field and come back without losing anything.
    var isEditableText: Bool {
        switch self {
        case .string, .number, .bool: true
        case .array(let values):
            values.allSatisfy { if case .string = $0 { return true } else { return false } }
        case .null, .object: false
        }
    }
}
