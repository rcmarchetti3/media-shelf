// CustomFieldsView.swift
// The household's own metadata fields. Replaces CustomFieldsPanel in
// SettingsPage.tsx. Admins only, like the web.

import Observation
import SwiftUI

@MainActor
@Observable
final class CustomFieldsModel {
    static let types = [("text", "Text"), ("number", "Number"), ("select", "Dropdown")]

    private(set) var fields: [CustomField] = []
    private(set) var isLoaded = false
    private(set) var isSaving = false
    var error: String?

    private let api: APIClient

    init(api: APIClient = .shared) { self.api = api }

    func load() async {
        do {
            fields = try await api.customFields()
            isLoaded = true
            error = nil
        } catch {
            guard !error.isCancellation else { return }
            self.error = error.localizedDescription
        }
    }

    /// True once it's saved.
    func add(name: String, type: String, options: String, mediaTypes: Set<MediaType>) async -> Bool {
        guard let key = Self.key(for: name) else {
            error = "Start the name with a letter."
            return false
        }
        isSaving = true
        defer { isSaving = false }
        let choices = type == "select"
            ? options.split(separator: ",").map { $0.trimmingCharacters(in: .whitespaces) }.filter { !$0.isEmpty }
            : []
        do {
            _ = try await api.addCustomField(CustomFieldCreate(
                name: name.trimmingCharacters(in: .whitespaces), fieldKey: key, fieldType: type, options: choices,
                mediaTypes: MediaType.allCases.filter(mediaTypes.contains).map(\.rawValue)))
        } catch {
            self.error = error.localizedDescription
            return false
        }
        await load()
        return true
    }

    func delete(_ field: CustomField) async {
        do {
            try await api.deleteCustomField(field.id)
            fields.removeAll { $0.id == field.id }
            error = nil
        } catch {
            self.error = error.localizedDescription
        }
    }

    /// "Vinyl Color!" is stored as "vinyl_color". Nil when nothing usable is
    /// left: the server wants a letter first.
    nonisolated static func key(for name: String) -> String? {
        let allowed = name.lowercased().filter { ("a"..."z").contains($0) || ("0"..."9").contains($0) || $0 == " " }
        let key = allowed.split(separator: " ").joined(separator: "_")
        guard let first = key.first, ("a"..."z").contains(first) else { return nil }
        return key
    }
}

struct CustomFieldsView: View {
    @State private var model = CustomFieldsModel()
    @State private var showAdd = false
    @State private var deleting: CustomField?

    var body: some View {
        Form {
            Section {
                if !model.isLoaded, model.error == nil {
                    Text("Loading…").foregroundStyle(Theme.mutedForeground)
                } else if model.fields.isEmpty, model.isLoaded {
                    Text("No custom fields yet.").foregroundStyle(Theme.mutedForeground)
                }
                ForEach(model.fields) { field in
                    HStack {
                        row(field)
                        Spacer(minLength: 0)
                        Button("Delete \(field.name)", systemImage: "trash") { deleting = field }
                            .labelStyle(.iconOnly)
                            .buttonStyle(.borderless)
                            .foregroundStyle(Theme.mutedForeground)
                            .frame(minWidth: 44, minHeight: 44)
                    }
                }
            } footer: {
                Text("Values are stored with each item's details.")
            }
            .shelfRow()
            if let error = model.error {
                Section { Text(error).foregroundStyle(Theme.foreground) }
                    .shelfRow()
            }
        }
        .shelfBackground()
        .navigationTitle("Custom fields")
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            ToolbarItem(placement: .primaryAction) {
                Button("Add field", systemImage: "plus") {
                    model.error = nil
                    showAdd = true
                }
            }
        }
        .task { await model.load() }
        .sheet(isPresented: $showAdd) { AddCustomFieldSheet(model: model) }
        .confirmationDialog("Delete custom field?", isPresented: Binding(
            get: { deleting != nil }, set: { if !$0 { deleting = nil } }
        ), titleVisibility: .visible, presenting: deleting) { field in
            Button("Delete \(field.name)", role: .destructive) { Task { await model.delete(field) } }
        } message: { _ in
            Text("Values already saved on items stay.")
        }
    }

    private func row(_ field: CustomField) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            Text(field.name).foregroundStyle(Theme.foreground)
            Text(details(of: field)).font(.caption).foregroundStyle(Theme.mutedForeground)
        }
    }

    private func details(of field: CustomField) -> String {
        let type = CustomFieldsModel.types.first { $0.0 == field.fieldType }?.1 ?? field.fieldType
        let kinds = field.mediaTypes.compactMap { MediaType(rawValue: $0)?.label }
        var parts = [type, kinds.isEmpty ? "All types" : kinds.joined(separator: ", ")]
        if !field.options.isEmpty { parts.append(field.options.joined(separator: ", ")) }
        return parts.joined(separator: " · ")
    }
}

private struct AddCustomFieldSheet: View {
    @Bindable var model: CustomFieldsModel

    @Environment(\.dismiss) private var dismiss
    @State private var name = ""
    @State private var type = "text"
    @State private var options = ""
    @State private var mediaTypes: Set<MediaType> = []

    var body: some View {
        NavigationStack {
            Form {
                Section {
                    TextField("Name, like Vinyl Color", text: $name)
                    Picker("Type", selection: $type) {
                        ForEach(CustomFieldsModel.types, id: \.0) { Text($0.1).tag($0.0) }
                    }
                    if type == "select" {
                        TextField("Options, comma separated", text: $options)
                    }
                } footer: {
                    if let key = CustomFieldsModel.key(for: name) { Text("Stored as \(key)") }
                }
                .shelfRow()
                Section {
                    FlowLayout(spacing: 8) {
                        ForEach(MediaType.allCases) { kind in
                            ToggleChip(label: kind.label, isSelected: mediaTypes.contains(kind)) {
                                if mediaTypes.remove(kind) == nil { mediaTypes.insert(kind) }
                            }
                        }
                    }
                    .padding(.vertical, 4)
                } header: {
                    Text("Applies to")
                } footer: {
                    Text("Leave empty for every type.")
                }
                .shelfRow()
                if let error = model.error {
                    Section { Text(error).foregroundStyle(Theme.foreground) }
                        .shelfRow()
                }
            }
            .shelfBackground()
            .navigationTitle("New field")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("Cancel", systemImage: "xmark") {
                        model.error = nil
                        dismiss()
                    }
                }
                ToolbarItem(placement: .confirmationAction) {
                    Button("Save", systemImage: "checkmark") {
                        Task {
                            if await model.add(name: name, type: type, options: options, mediaTypes: mediaTypes) { dismiss() }
                        }
                    }
                    .disabled(model.isSaving || name.trimmingCharacters(in: .whitespaces).isEmpty)
                }
            }
        }
    }
}
