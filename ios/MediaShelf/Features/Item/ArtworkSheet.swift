// ArtworkSheet.swift
// Swap an item's cover: find it in the catalog again, which also fills in
// its details, or paste an image address. Replaces the artwork dialog in
// ItemDetailPage.tsx.

import SwiftUI

struct ArtworkSheet: View {
    let item: CollectionItem
    var onSave: @MainActor ([String: JSONValue]) async -> Bool

    @Environment(\.dismiss) private var dismiss
    @State private var query: String
    @State private var address: String
    @State private var results: [SearchResult] = []
    @State private var message: String?
    @State private var isSearching = false
    @State private var isSaving = false

    private let api = APIClient.shared
    private static let resultsShown = 8

    init(item: CollectionItem, onSave: @escaping @MainActor ([String: JSONValue]) async -> Bool) {
        self.item = item
        self.onSave = onSave
        _query = State(initialValue: item.title)
        _address = State(initialValue: item.imageUrl ?? "")
    }

    /// The new art plus whatever the catalog knows, over what's already
    /// there. A result with no art keeps the cover you have.
    static func patch(applying result: SearchResult, to item: CollectionItem) -> [String: JSONValue] {
        var out: [String: JSONValue] = [
            "metadata": .object(item.metadata.merging(result.metadata) { _, new in new }),
        ]
        if let image = result.imageUrl { out["image_url"] = .string(image) }
        return out
    }

    var body: some View {
        NavigationStack {
            Form {
                if let message {
                    Section { Text(message).foregroundStyle(Theme.foreground) }
                        .shelfRow()
                }
                Section {
                    TextField("Search title", text: $query)
                        .submitLabel(.search)
                        .onSubmit { Task { await search() } }
                        .accessibilityIdentifier("artwork.search")
                    Button(isSearching ? "Searching…" : "Search", systemImage: "magnifyingglass") {
                        Task { await search() }
                    }
                    .disabled(isSearching)
                    ForEach(results.prefix(Self.resultsShown)) { result in
                        Button { Task { await save(Self.patch(applying: result, to: item)) } } label: { row(result) }
                            .buttonStyle(.plain)
                            .disabled(isSaving)
                            .accessibilityIdentifier("artwork.result.\(result.title)")
                    }
                } header: {
                    Text("Find it again")
                } footer: {
                    Text("Tapping a result uses its artwork and details. Your rating, notes, and tags stay.")
                }
                .shelfRow()

                Section("Image address") {
                    TextField("https://example.com/cover.jpg", text: $address)
                        .keyboardType(.URL)
                        .textInputAutocapitalization(.never)
                        .autocorrectionDisabled()
                    if let url = newAddress {
                        MediaCover(mediaType: item.mediaType, imageURL: url, title: item.title)
                            .frame(width: 110)
                            .frame(maxWidth: .infinity)
                            .padding(.vertical, 8)
                    }
                    Button("Use this image", systemImage: "photo") {
                        if let url = newAddress { Task { await save(["image_url": .string(url.absoluteString)]) } }
                    }
                    .foregroundStyle(newAddress == nil || isSaving ? Theme.mutedForeground : Theme.brass)
                    .disabled(newAddress == nil || isSaving)
                }
                .shelfRow()
            }
            .shelfBackground()
            .navigationTitle("Artwork")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("Cancel", systemImage: "xmark") { dismiss() }
                }
            }
        }
    }

    /// Nil until it's a web address that isn't the one already in use.
    private var newAddress: URL? {
        let text = address.trimmingCharacters(in: .whitespacesAndNewlines)
        guard text != item.imageUrl, let url = URL(string: text), url.host() != nil,
              url.scheme == "https" || url.scheme == "http" else { return nil }
        return url
    }

    private func row(_ result: SearchResult) -> some View {
        HStack(spacing: 12) {
            CoverThumbnail(url: result.imageURL, title: result.title, width: 44, aspect: item.mediaType.coverAspect)
            VStack(alignment: .leading, spacing: 2) {
                Text(result.title).font(.subheadline.weight(.medium)).foregroundStyle(Theme.foreground)
                    .lineLimit(2)
                if let detail = [result.subtitle, result.year].compactMap({ $0 }).first {
                    Text(detail).font(.caption).foregroundStyle(Theme.mutedForeground).lineLimit(1)
                }
            }
            Spacer(minLength: 0)
        }
        .contentShape(Rectangle())
        .accessibilityElement(children: .combine)
    }

    private func search() async {
        let text = query.trimmingCharacters(in: .whitespaces)
        guard !text.isEmpty, !isSearching else { return }
        isSearching = true
        defer { isSearching = false }
        do {
            results = try await api.search(item.mediaType, query: text).results
            message = results.isEmpty ? "Nothing found for that." : nil
        } catch {
            message = error.localizedDescription
        }
    }

    private func save(_ fields: [String: JSONValue]) async {
        isSaving = true
        defer { isSaving = false }
        if await onSave(fields) { dismiss() } else { message = "Couldn't save that. Try again." }
    }
}
