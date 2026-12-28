// EditItemSheet.swift
// Everything about an item that isn't a live control on the detail screen:
// status and finished date, seasons, tags, notes, and the details that came
// from the catalog. Replaces the edit mode in ItemDetailPage.tsx.

import SwiftUI

struct EditItemSheet: View {
    let statuses: [ItemStatus]
    var onSave: @MainActor ([String: JSONValue]) async -> Bool

    @Environment(\.dismiss) private var dismiss
    @State private var edits: ItemEdits
    @State private var newName = ""
    @State private var newValue = ""
    @State private var message: String?
    @State private var isSaving = false

    init(item: CollectionItem, statuses: [ItemStatus], liveSeasons: Int?,
         onSave: @escaping @MainActor ([String: JSONValue]) async -> Bool) {
        self.statuses = statuses
        self.onSave = onSave
        _edits = State(initialValue: ItemEdits(item: item, liveSeasons: liveSeasons))
    }

    var body: some View {
        NavigationStack {
            Form {
                if let message {
                    Section { Text(message).foregroundStyle(Theme.foreground) }
                        .shelfRow()
                }
                statusSection
                if edits.item.mediaType == .show { seasonsSection }
                Section("Tags") {
                    TextField("Comma separated", text: $edits.tags)
                        .textInputAutocapitalization(.never)
                }
                .shelfRow()
                Section("Notes") {
                    TextEditor(text: $edits.notes)
                        .frame(minHeight: 120)
                        .accessibilityIdentifier("edit.notes")
                }
                .shelfRow()
                detailsSection
                newFieldSection
            }
            .shelfBackground()
            .navigationTitle("Edit")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("Cancel", systemImage: "xmark") { dismiss() }
                }
                ToolbarItem(placement: .confirmationAction) {
                    Button("Save", systemImage: "checkmark") { Task { await save() } }
                        .disabled(isSaving)
                }
            }
        }
    }

    private var statusSection: some View {
        Section("Status") {
            Picker("Status", selection: $edits.status) {
                Text("None").tag(ItemStatus?.none)
                ForEach(statuses, id: \.rawValue) { status in
                    Label(status.label, systemImage: status.symbol).tag(ItemStatus?.some(status))
                }
            }
            Toggle("Finished", isOn: Binding(
                get: { edits.finishedOn != nil },
                set: { edits.finishedOn = $0 ? .now : nil }))
                .accessibilityIdentifier("edit.finished")
            if edits.finishedOn != nil {
                DatePicker("Finished on", selection: Binding(
                    get: { edits.finishedOn ?? .now },
                    set: { edits.finishedOn = $0 }), displayedComponents: .date)
            }
        }
        .shelfRow()
    }

    private var seasonsSection: some View {
        Section {
            LabeledContent("Current season") { seasonField($edits.currentSeason) }
            LabeledContent("Total seasons") { seasonField($edits.totalSeasons) }
            if edits.seasonCount > 0 {
                VStack(alignment: .leading, spacing: 10) {
                    Text("Seasons watched")
                    FlowLayout(spacing: 8) {
                        ForEach(1...edits.seasonCount, id: \.self) { seasonChip($0) }
                    }
                }
                .padding(.vertical, 4)
            }
        } header: {
            Text("Seasons")
        } footer: {
            if edits.seasonCount == 0 { Text("Set the total to tick off the ones you've watched.") }
        }
        .shelfRow()
    }

    private func seasonField(_ text: Binding<String>) -> some View {
        TextField("None", text: text)
            .keyboardType(.numberPad)
            .multilineTextAlignment(.trailing)
    }

    private func seasonChip(_ season: Int) -> some View {
        let isWatched = edits.seasonsWatched.contains(season)
        return ToggleChip(label: isWatched ? "✓ S\(season)" : "S\(season)", isSelected: isWatched) {
            edits.toggleSeason(season)
        }
        .accessibilityLabel("Season \(season) watched")
        .accessibilityIdentifier("edit.season.\(season)")
    }

    @ViewBuilder
    private var detailsSection: some View {
        if !edits.fields.isEmpty {
            Section("Details") {
                ForEach(edits.fields) { field in
                    HStack(spacing: 8) {
                        VStack(alignment: .leading, spacing: 2) {
                            Text(field.label).font(.caption).foregroundStyle(Theme.mutedForeground)
                            // By key, not position, so removing a row can't
                            // leave another one's text field pointing past the end.
                            TextField(field.label, text: Binding(
                                get: { edits.text(for: field.key) },
                                set: { edits.setText($0, for: field.key) }), axis: .vertical)
                                .lineLimit(1...4)
                        }
                        Button("Remove \(field.label)", systemImage: "xmark") { edits.removeField(field.key) }
                            .labelStyle(.iconOnly)
                            .buttonStyle(.borderless)
                            .font(.caption)
                            .foregroundStyle(Theme.mutedForeground)
                            .frame(minWidth: 44, minHeight: 44)
                    }
                }
            }
            .shelfRow()
        }
    }

    private var newFieldSection: some View {
        Section("New field") {
            TextField("Name, like director", text: $newName)
                .textInputAutocapitalization(.never)
            TextField("Value", text: $newValue)
            Button("Add field", systemImage: "plus") { addField() }
                .foregroundStyle(canAddField ? Theme.brass : Theme.mutedForeground)
                .disabled(!canAddField)
        }
        .shelfRow()
    }

    private var canAddField: Bool { !newName.trimmingCharacters(in: .whitespaces).isEmpty }

    private func addField() {
        guard edits.addField(named: newName, value: newValue) else {
            message = "There's already a field called \(newName)."
            return
        }
        message = nil
        newName = ""
        newValue = ""
    }

    private func save() async {
        // A field typed but not added yet still counts.
        if canAddField {
            addField()
            if message != nil { return }
        }
        let patch = edits.patch()
        guard !patch.isEmpty else { return dismiss() }
        isSaving = true
        defer { isSaving = false }
        if await onSave(patch) {
            dismiss()
        } else {
            message = "Couldn't save that. Try again."
        }
    }
}

/// A small tag that's brass when it's on.
struct ToggleChip: View {
    let label: String
    var symbol: String? = nil
    let isSelected: Bool
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            HStack(spacing: 6) {
                if let symbol { Image(systemName: symbol).accessibilityHidden(true) }
                Text(label)
            }
            .font(.subheadline.weight(.semibold))
            .foregroundStyle(isSelected ? Theme.onBrass : Theme.foreground)
            .frame(minWidth: 32, minHeight: 24)
            .padding(.horizontal, 10)
            .padding(.vertical, 6)
            .background(isSelected ? Theme.brass : Theme.muted, in: Capsule())
            .overlay(Capsule().strokeBorder(Theme.border, lineWidth: 1))
        }
        .buttonStyle(PlaqueButtonStyle())
        .accessibilityAddTraits(isSelected ? .isSelected : [])
    }
}
