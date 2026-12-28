// SearchView.swift
// The Search tab. Replaces frontend/src/pages/SearchPage.tsx.
//
// Results are covers on shelves, same as the collection, so adding
// something feels like picking it off a store shelf and putting it on
// yours. Already-owned results glow brass with a check.
//
// The results get the whole screen on both displays, like the Shelf tab, and
// a tapped cover opens over them with the Add button.
// The search field is pinned under the title so it is always visible, and
// the media type chips sit under it, like the Shelf tab's. (A search scope
// bar cut seven labels down to "TV S…" and hid when the field lost focus.)

import SwiftUI

struct SearchView: View {
    @Environment(\.horizontalSizeClass) private var sizeClass
    @Environment(AppRouter.self) private var router
    @State private var model = SearchModel()
    @State private var handledRequestID: UUID?
    @State private var selected: SearchResult?
    @Namespace private var coverZoom

    var body: some View {
        NavigationStack {
            resultsGrid
                .navigationDestination(item: $selected) { result in
                    OpenedResult(result: result, model: model)
                        .navigationTransition(.zoom(sourceID: result.id, in: coverZoom))
                }
        }
        .alert("Couldn't add", isPresented: Binding(
            get: { model.addError != nil },
            set: { if !$0 { model.addError = nil } }
        )) {
            Button("OK") {}
        } message: {
            Text(model.addError ?? "")
        }
        .onAppear(perform: applyRequest)
        .onChange(of: router.searchRequest) { applyRequest() }
    }

    /// Add on the Shelf tab asked for a media type. Apply it once, and come
    /// back to the results if one was open.
    private func applyRequest() {
        guard let request = router.searchRequest, request.id != handledRequestID else { return }
        handledRequestID = request.id
        selected = nil
        model.mediaType = request.mediaType
    }

    /// `.searchable` has to sit on content inside the navigation container,
    /// and the field is pinned (`.always`) so nobody has to hunt for it.
    /// Both were found by the UI tests: outside it, or left to the
    /// `.search` tab role, no field rendered on iPhone Duo.
    private var resultsGrid: some View {
        searchResultsContent
            .searchable(text: $model.query,
                        placement: .navigationBarDrawer(displayMode: .always),
                        prompt: "Search \(model.mediaType.label.lowercased())")
    }

    /// What to search for. Scrolls to the selected one, since Add on the
    /// Shelf tab can pick a type that starts off the edge.
    private var typeChips: some View {
        ScrollViewReader { proxy in
            ScrollView(.horizontal, showsIndicators: false) {
                HStack(spacing: 8) {
                    ForEach(MediaType.allCases) { type in
                        TypeChip(label: type.label, symbol: type.symbol, isSelected: model.mediaType == type) {
                            model.mediaType = type
                        }
                        .accessibilityIdentifier("search.chip.\(type.rawValue)")
                        .id(type)
                    }
                }
                .padding(.horizontal)
            }
            .sidewaysStrip()
            .onAppear { proxy.scrollTo(model.mediaType, anchor: .center) }
            .onChange(of: model.mediaType) { _, type in
                withAnimation { proxy.scrollTo(type, anchor: .center) }
            }
        }
    }

    private var searchResultsContent: some View {
        ScrollView {
            typeChips.padding(.top, 8)
            if !model.results.isEmpty {
                Text(resultsLine)
                    .font(Theme.heading(.title3, weight: .semibold))
                    .foregroundStyle(Theme.foreground)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding(.horizontal)
                    .padding(.top, 8)
            }
            ShelvedGrid(items: model.results,
                        columns: sizeClass == .regular ? ShelfGrid.fullWidthColumns : ShelfGrid.compactColumns) { result in
                Button { selected = result } label: {
                    SearchResultCover(result: result, isAdded: model.isOwned(result))
                }
                .buttonStyle(CoverButtonStyle())
                .accessibilityIdentifier("search.result.\(result.title)")
                .zoomSource(id: result.id, in: coverZoom)
                .onAppear { Task { await model.loadMoreIfNeeded(current: result) } }
            }
            .padding(.top, 8)
            if model.results.contains(where: { $0.metadata["source"]?.displayString == "rawg" }) {
                RawgCredit().padding()
            }
        }
        .shelfBackground()
        .navigationTitle("Search")
        .overlay {
            if model.isSearching, model.results.isEmpty {
                ProgressView()
            } else if let error = model.error, model.results.isEmpty {
                ContentUnavailableView("Search failed", systemImage: "exclamationmark.triangle", description: Text(error))
            } else if model.results.isEmpty, model.query.count >= 2 {
                ContentUnavailableView.search(text: model.query)
            } else if model.results.isEmpty {
                SearchWelcome(mediaType: model.mediaType)
            }
        }
    }

    private var resultsLine: String {
        "\(model.total) \(model.mediaType.label.lowercased()) for “\(model.query.trimmingCharacters(in: .whitespaces))”"
    }
}

/// Reads the model in its own body, so the screen updates once it's added.
/// Read in the navigation destination itself, it didn't.
private struct OpenedResult: View {
    let result: SearchResult
    let model: SearchModel

    var body: some View {
        SearchResultPreview(result: result, mediaType: model.mediaType,
                            isAdded: model.isOwned(result)) { status, rating, inTheaters in
            await model.add(result, status: status, rating: rating, seenInTheaters: inTheaters)
        }
    }
}

extension SearchResult {
    /// The result's type, falling back to a poster shape for anything unknown.
    var resolvedMediaType: MediaType { MediaType(rawValue: mediaType) ?? .movie }
}

/// A result as a cover on the shelf: title and subtitle on its face, brass
/// glow and a check once it's on your shelf.
struct SearchResultCover: View {
    let result: SearchResult
    let isAdded: Bool

    var body: some View {
        MediaCover(mediaType: result.resolvedMediaType, imageURL: result.imageURL,
                   title: result.title, glow: isAdded ? Theme.glowOwned : nil) {
            CoverCaption(title: result.title) {
                if let line = [result.subtitle, result.year].compactMap({ $0 }).first {
                    Text(line)
                }
            }
        }
        .overlay(alignment: .topTrailing) {
            if isAdded {
                Image(systemName: "checkmark.circle.fill")
                    .font(.caption)
                    .foregroundStyle(Theme.onBrass, Theme.brass)
                    .shadow(color: .black.opacity(0.5), radius: 2)
                    .padding(5)
            }
        }
        .contentShape(Rectangle())
        // One element: the title, and whether it's already on the shelf.
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(result.title)
        .accessibilityValue(isAdded ? "On your shelf" : "Not on your shelf")
    }
}

/// Before anyone has typed: the logo on a shelf and where results come from.
struct SearchWelcome: View {
    let mediaType: MediaType

    private var source: String {
        switch mediaType {
        case .vinyl: "Discogs"
        case .book, .audiobook: "Google Books"
        case .movie, .documentary, .show: "TMDB"
        case .game: "IGDB"
        }
    }

    var body: some View {
        VStack(spacing: 18) {
            AppLogo()
                .frame(width: 56, height: 56)
                .padding(.horizontal, 44)
                .padding(.bottom, ShelfPlank.totalHeight - 2)
                .background(alignment: .bottom) { ShelfPlank() }
            VStack(spacing: 6) {
                Text("Find something new")
                    .font(Theme.heading(.title2))
                    .foregroundStyle(Theme.foreground)
                Text("Searching \(source) for \(mediaType.label.lowercased()). Pick a type above to look for something else.")
                    .font(.subheadline)
                    .foregroundStyle(Theme.mutedForeground)
                    .multilineTextAlignment(.center)
            }
            .padding(.horizontal, 32)
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
    }
}

/// Large cover on a plank, metadata, and the Add button.
struct SearchResultPreview: View {
    let result: SearchResult
    let isAdded: Bool
    var onAdd: @MainActor (ItemStatus, Int?, TheaterVisit?) async -> Void

    private let statuses: [ItemStatus]
    private let playsInTheaters: Bool
    @State private var status: ItemStatus
    @State private var rating = 0
    /// Set when it was seen in theaters.
    @State private var visit: TheaterVisit?
    @State private var isAdding = false

    /// `mediaType` is what it's added as. A book result can be an audiobook.
    init(result: SearchResult, mediaType: MediaType, isAdded: Bool,
         onAdd: @escaping @MainActor (ItemStatus, Int?, TheaterVisit?) async -> Void) {
        self.result = result
        self.isAdded = isAdded
        self.onAdd = onAdd
        statuses = mediaType.statuses
        playsInTheaters = mediaType.playsInTheaters
        _status = State(initialValue: mediaType.defaultStatus)
    }

    private var about: String? {
        (result.metadata["overview"] ?? result.metadata["description"])?.displayString
    }

    var body: some View {
        ScrollViewReader { proxy in page(scroll: proxy) }
            .shelfBackground()
            .navigationTitle(result.title)
            .navigationBarTitleDisplayMode(.inline)
    }

    private func page(scroll: ScrollViewProxy) -> some View {
        ScrollView {
            VStack(spacing: 20) {
                PreviewHeader(mediaType: result.resolvedMediaType, imageURL: result.imageURL, title: result.title,
                              subtitle: result.subtitle == result.year ? nil : result.subtitle,
                              chips: [result.year].compactMap { $0 })

                if !isAdded { choices(scroll: scroll).padding(.horizontal) }

                Button {
                    isAdding = true
                    Task { await onAdd(status, rating == 0 ? nil : rating, visit); isAdding = false }
                } label: {
                    Label(isAdded ? "On your shelf" : "Add to shelf",
                          systemImage: isAdded ? "checkmark" : "plus")
                        .font(.headline)
                        .frame(maxWidth: 240)
                }
                .buttonStyle(.borderedProminent)
                .disabled(isAdded || isAdding)
                .accessibilityIdentifier("preview.add")

                if let about, !about.isEmpty {
                    TextCard(title: "About", text: about)
                        .frame(maxWidth: 640)
                        .padding(.horizontal)
                }
            }
            .padding(.bottom, 24)
        }
    }

    /// The status and rating it goes on the shelf with.
    private func choices(scroll: ScrollViewProxy) -> some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack {
                Text("Status").foregroundStyle(Theme.mutedForeground)
                Spacer()
                Picker("Status", selection: $status) {
                    ForEach(statuses, id: \.self) { Label($0.label, systemImage: $0.symbol).tag($0) }
                }
                .accessibilityIdentifier("preview.status")
            }
            HStack {
                Text("Rating").foregroundStyle(Theme.mutedForeground)
                Spacer()
                StarRating(rating: rating) { rating = $0 }
            }
            if playsInTheaters {
                TheatersToggle(isOn: visit != nil) {
                    visit = visit == nil ? TheaterVisit() : nil
                    if visit != nil { status = .watched }
                }
                .accessibilityIdentifier("preview.theaters")
                if visit != nil {
                    TheaterVisitFields(visit: Binding(
                        get: { visit ?? TheaterVisit() },
                        // A field closing after the toggle goes off mustn't turn it back on.
                        set: { if visit != nil { visit = $0 } }), onSuggest: {
                            withAnimation { scroll.scrollTo(TheaterVisitFields.nameID, anchor: .top) }
                        })
                        .foregroundStyle(Theme.foreground)
                }
            }
        }
        .font(.subheadline)
        // Not watched yet means not seen in theaters either.
        .onChange(of: status) { if ItemStatus.wants.contains(status) { visit = nil } }
        .shelfCard()
        .frame(maxWidth: 420)
    }
}
