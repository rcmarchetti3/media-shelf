// KidsViews.swift
// The child's part of the Shelf tab, a title on it, and the search that adds
// to it. Replaces frontend/src/pages/KidsPage.tsx and `/search?for=kids`.

import SwiftUI

/// Everything under the section switch. ShelfView owns the scrolling, the
/// search field, and the notices.
struct KidsShelfView: View {
    @Environment(\.horizontalSizeClass) private var sizeClass
    @Bindable var model: KidsModel
    let searchText: String
    let onAdd: @MainActor () -> Void

    @State private var selected: KidsItem?

    var body: some View {
        let items = model.shown(matching: searchText)
        VStack(alignment: .leading, spacing: 14) {
            SecondaryText("Shows and movies you add here download to \(model.possessive) Plex library.")
                .padding(.horizontal)
            typeChips
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(.vertical, 8)

        ShelvedGrid(items: items,
                    columns: sizeClass == .regular ? ShelfGrid.fullWidthColumns : ShelfGrid.compactColumns) { item in
            Button { selected = item } label: { KidsCover(item: item, download: model.entries[item.id]) }
                .buttonStyle(CoverButtonStyle())
                .accessibilityIdentifier("kids.item.\(item.title)")
        }
        .sheet(item: $selected) { KidsItemSheet(item: $0, model: model) }

        if items.isEmpty { emptyState.padding(.top, 24) }
    }

    private var typeChips: some View {
        ScrollView(.horizontal, showsIndicators: false) {
            HStack(spacing: 8) {
                TypeChip(label: "All", symbol: "square.grid.2x2", isSelected: model.filter == nil) { model.filter = nil }
                ForEach(KidsModel.types) { type in
                    TypeChip(label: type.label, symbol: type.symbol, isSelected: model.filter == type) {
                        model.filter = type
                    }
                }
            }
            .padding(.horizontal)
        }
        .sidewaysStrip()
    }

    @ViewBuilder
    private var emptyState: some View {
        if model.isLoading {
            ProgressView()
        } else if let error = model.error {
            ContentUnavailableView("Couldn’t load", systemImage: "wifi.slash", description: Text(error))
        } else if !searchText.isEmpty {
            ContentUnavailableView.search(text: searchText)
        } else {
            ContentUnavailableView {
                Label("Nothing here yet", systemImage: "balloon")
            } actions: {
                Button("Find something for \(model.name)", action: onAdd)
            }
        }
    }
}

private struct KidsCover: View {
    let item: KidsItem
    let download: DownloadsModel.Entry?

    var body: some View {
        MediaCover(mediaType: item.mediaType, imageURL: item.imageURL, title: item.title) {
            CoverCaption(title: item.title) { Text(item.mediaType.singular) }
        }
        .overlay(alignment: .topLeading) {
            if let download { DownloadBadge(download: download) }
        }
        .contentShape(Rectangle())
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(item.title)
        .accessibilityValue([item.mediaType.singular, download?.spokenState].compactMap { $0 }.joined(separator: ", "))
    }
}

/// One title: where its download stands, and the way off the shelf.
private struct KidsItemSheet: View {
    let item: KidsItem
    let model: KidsModel

    @Environment(\.dismiss) private var dismiss
    @State private var isRemoving = false

    private var about: String? {
        (item.metadata["overview"] ?? item.metadata["description"])?.displayString
    }

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(spacing: 20) {
                    PreviewHeader(mediaType: item.mediaType, imageURL: item.imageURL, title: item.title)
                    VStack(spacing: 20) {
                        if let entry = model.entries[item.id] {
                            DownloadStatusCard(itemID: item.id, title: item.title, entry: entry,
                                               error: model.requestErrors[item.id],
                                               isRequesting: model.requesting.contains(item.id),
                                               fixEnabled: model.fixEnabled,
                                               onRequest: { await model.download(item.id) },
                                               onRefresh: { await model.refreshStatus() })
                        } else if let error = model.requestErrors[item.id] {
                            SecondaryText(error)
                        }
                        if let about, !about.isEmpty { TextCard(title: "About", text: about) }
                        VStack(spacing: 8) {
                            Button("Remove from shelf", systemImage: "minus.circle") {
                                isRemoving = true
                                Task {
                                    if await model.remove(item) { dismiss() }
                                    isRemoving = false
                                }
                            }
                            .buttonStyle(.bordered)
                            .disabled(isRemoving)
                            .accessibilityIdentifier("kids.remove")
                            if item.mediaType.isDownloadable {
                                SecondaryText("This leaves the download and Plex alone.")
                            }
                        }
                    }
                    .padding(.horizontal)
                }
                .padding(.bottom, 24)
            }
            .shelfBackground()
            .navigationTitle(item.title)
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("Done", systemImage: "xmark") { dismiss() }
                }
            }
        }
    }
}

/// Finds something for the child. Adding a movie or show starts its download.
struct KidsSearchView: View {
    let model: KidsModel

    @Environment(\.dismiss) private var dismiss
    @State private var search = SearchModel(mediaType: .show, marksOwned: false)
    @State private var path: [SearchResult] = []

    var body: some View {
        NavigationStack(path: $path) {
            ScrollView {
                typeChips.padding(.top, 8)
                ShelvedGrid(items: search.results, columns: ShelfGrid.compactColumns) { result in
                    Button { path.append(result) } label: {
                        SearchResultCover(result: result, isAdded: model.contains(result, as: search.mediaType))
                    }
                    .buttonStyle(CoverButtonStyle())
                    .accessibilityIdentifier("kids.result.\(result.title)")
                    .onAppear { Task { await search.loadMoreIfNeeded(current: result) } }
                }
                .padding(.top, 8)
            }
            .shelfBackground()
            .overlay { placeholder }
            .searchable(text: $search.query, placement: .navigationBarDrawer(displayMode: .always),
                        prompt: "Search \(search.mediaType.label.lowercased())")
            .navigationTitle("Add for \(model.name)")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("Done", systemImage: "xmark") { dismiss() }
                }
            }
            .navigationDestination(for: SearchResult.self) { result in
                KidsResultView(result: result, mediaType: search.mediaType, model: model) { path.removeAll() }
            }
        }
        .noticeBar(model.notices, screen: "kids")
    }

    private var typeChips: some View {
        HStack(spacing: 8) {
            ForEach(KidsModel.types) { type in
                TypeChip(label: type.label, symbol: type.symbol, isSelected: search.mediaType == type) {
                    search.mediaType = type
                }
                .accessibilityIdentifier("kids.search.\(type.rawValue)")
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(.horizontal)
    }

    @ViewBuilder
    private var placeholder: some View {
        if !search.results.isEmpty {
            EmptyView()
        } else if search.isSearching {
            ProgressView()
        } else if let error = search.error {
            ContentUnavailableView("Search failed", systemImage: "exclamationmark.triangle", description: Text(error))
        } else if search.query.count >= 2 {
            ContentUnavailableView.search(text: search.query)
        }
    }
}

private struct KidsResultView: View {
    let result: SearchResult
    /// What it's added as.
    let mediaType: MediaType
    let model: KidsModel
    let onAdded: @MainActor () -> Void

    @State private var isAdding = false

    private var about: String? {
        (result.metadata["overview"] ?? result.metadata["description"])?.displayString
    }

    var body: some View {
        let isAdded = model.contains(result, as: mediaType)
        ScrollView {
            VStack(spacing: 20) {
                PreviewHeader(mediaType: mediaType, imageURL: result.imageURL, title: result.title,
                              subtitle: result.subtitle == result.year ? nil : result.subtitle,
                              chips: [result.year].compactMap { $0 })
                Button {
                    isAdding = true
                    Task {
                        if await model.add(result, as: mediaType) { onAdded() }
                        isAdding = false
                    }
                } label: {
                    Label(isAdded ? "On \(model.possessive) shelf" : mediaType.isDownloadable ? "Add and download" : "Add to shelf",
                          systemImage: isAdded ? "checkmark" : mediaType.isDownloadable ? "arrow.down.circle" : "plus")
                        .font(.headline)
                        .frame(maxWidth: 240)
                }
                .buttonStyle(.borderedProminent)
                .foregroundStyle(Theme.onBrass)
                .disabled(isAdded || isAdding)
                .accessibilityIdentifier("kids.addResult")
                if let about, !about.isEmpty { TextCard(title: "About", text: about).padding(.horizontal) }
            }
            .padding(.bottom, 24)
        }
        .shelfBackground()
        .navigationTitle(result.title)
        .navigationBarTitleDisplayMode(.inline)
    }
}
