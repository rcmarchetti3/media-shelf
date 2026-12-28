// TheaterVisit.swift
// When and where a movie was seen in theaters. Same as TheaterFields.tsx and
// theaters.ts on the web. The date is the item's finished date, so it also
// decides which year the movie counts in.

import SwiftUI

struct TheaterVisit: Equatable, Sendable {
    /// A local day; only its year, month, and day count. Nil when unknown.
    var day: Date?
    var theater = ""

    init(day: Date? = .now, theater: String = "") {
        self.day = day
        self.theater = theater
    }

    init(item: CollectionItem) {
        day = item.finishedAt.map(ItemEdits.localDay)
        theater = item.theater ?? ""
    }

    /// Nil when blank.
    var trimmedTheater: String? {
        let name = theater.trimmingCharacters(in: .whitespacesAndNewlines)
        return name.isEmpty ? nil : name
    }

    /// Noon in New York, so it's the same day in any US time zone.
    var finishedAt: String? { day.map { "\(ItemEdits.dayString($0))T16:00:00Z" } }

    /// "Jul 4, 2025 · AMC Lincoln Square", with whichever parts are known.
    var text: String? {
        let parts = [day?.formatted(date: .abbreviated, time: .omitted), trimmedTheater].compactMap { $0 }
        return parts.isEmpty ? nil : parts.joined(separator: " · ")
    }

    /// Only what changed from `item`, for a PATCH.
    func patch(from item: CollectionItem) -> [String: JSONValue] {
        let old = TheaterVisit(item: item)
        var out: [String: JSONValue] = [:]
        if finishedAt != old.finishedAt { out["finished_at"] = finishedAt.map(JSONValue.string) ?? .null }
        if trimmedTheater != old.trimmedTheater { out["theater"] = trimmedTheater.map(JSONValue.string) ?? .null }
        return out
    }
}

/// "Saw it in theaters": brass when it's on.
struct TheatersToggle: View {
    let isOn: Bool
    let action: () -> Void

    var body: some View {
        ToggleChip(label: "Saw it in theaters", symbol: "ticket", isSelected: isOn, action: action)
    }
}

/// The date, which can be left unknown, and the theater. Rows in a form or a card.
struct TheaterVisitFields: View {
    /// Where to scroll so the theater box and its suggestions clear the keyboard.
    static let nameID = "theater.name"

    @Binding var visit: TheaterVisit
    var api: APIClient = .shared
    /// Runs when suggestions show or change.
    var onSuggest: @MainActor () -> Void = {}

    @FocusState private var isNaming: Bool
    @State private var suggestions: [TheaterSuggestion] = []

    var body: some View {
        Toggle("I know the date", isOn: Binding(
            get: { visit.day != nil },
            set: { visit.day = $0 ? .now : nil }))
            .accessibilityIdentifier("theater.knowsDate")
        if visit.day != nil {
            DatePicker("Date seen", selection: Binding(
                get: { visit.day ?? .now },
                set: { visit.day = $0 }), displayedComponents: .date)
        }
        TextField("Theater, like AMC Lincoln Square", text: $visit.theater)
            .textInputAutocapitalization(.words)
            // Its bubble covers the first suggestion, and theater names aren't dictionary words.
            .autocorrectionDisabled()
            .focused($isNaming)
            .id(Self.nameID)
            .accessibilityIdentifier("theater.name")
            .task(id: isNaming ? visit.theater : nil) { await suggest() }
        if isNaming, !suggestions.isEmpty {
            ForEach(suggestions) { theater in
                Button {
                    visit.theater = theater.value
                    isNaming = false
                } label: {
                    VStack(alignment: .leading, spacing: 2) {
                        Text(theater.name).foregroundStyle(Theme.foreground)
                        if let place = theater.place {
                            Text(place).font(.caption).foregroundStyle(Theme.mutedForeground)
                        }
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .contentShape(.rect)
                }
                .buttonStyle(.plain)
                .accessibilityIdentifier("theater.suggestion")
            }
            if suggestions.contains(where: { !$0.fromShelf }) { OpenStreetMapCredit() }
        }
    }

    /// Theaters used before, then OpenStreetMap's. Any name can still be typed.
    private func suggest() async {
        guard isNaming else { suggestions = []; return }
        let query = visit.theater.trimmingCharacters(in: .whitespacesAndNewlines)
        if !query.isEmpty { try? await Task.sleep(for: .milliseconds(350)) }
        guard !Task.isCancelled else { return }
        let found = (try? await api.theaters(matching: query)) ?? []
        guard !Task.isCancelled else { return }
        suggestions = found
        guard !found.isEmpty else { return }
        // Once the rows and the keyboard are in place.
        try? await Task.sleep(for: .milliseconds(300))
        if !Task.isCancelled { onSuggest() }
    }
}

/// Fills in the date and theater after a movie is marked.
struct TheaterVisitSheet: View {
    let item: CollectionItem
    var onSave: @MainActor ([String: JSONValue]) async -> Bool

    @Environment(\.dismiss) private var dismiss
    @State private var visit: TheaterVisit
    @State private var isSaving = false
    @State private var failed = false

    init(item: CollectionItem, onSave: @escaping @MainActor ([String: JSONValue]) async -> Bool) {
        self.item = item
        self.onSave = onSave
        _visit = State(initialValue: TheaterVisit(item: item))
    }

    var body: some View {
        NavigationStack {
            Form {
                if failed {
                    Section { Text("Couldn't save that. Try again.").foregroundStyle(Theme.foreground) }
                        .shelfRow()
                }
                Section {
                    TheaterVisitFields(visit: $visit)
                }
                .shelfRow()
            }
            .shelfBackground()
            .navigationTitle("Saw it in theaters")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("Close", systemImage: "xmark") { dismiss() }
                }
                ToolbarItem(placement: .confirmationAction) {
                    Button("Save", systemImage: "checkmark") { Task { await save() } }
                        .disabled(isSaving)
                }
            }
        }
        .presentationDetents([.medium, .large])
    }

    private func save() async {
        let patch = visit.patch(from: item)
        guard !patch.isEmpty else { return dismiss() }
        isSaving = true
        defer { isSaving = false }
        failed = false
        if await onSave(patch) { dismiss() } else { failed = true }
    }
}
