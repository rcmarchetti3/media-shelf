// ShelfModel.swift
// State for the Shelf tab: the section (Collection or Up Next), the filter
// set, and the paged item list.
// Replaces the useSearchParams + apiFetch block in CollectionPage.tsx.
// Any filter change resets to page 1; scrolling near the end loads the next.

import Foundation
import Observation

@MainActor
@Observable
final class ShelfModel {
    enum SortField: String, CaseIterable, Identifiable {
        // Only columns that exist on CollectionItem. The backend falls back
        // to added_at for anything else, so "year" (a metadata key) can't be
        // sorted server-side until the API supports it.
        case addedAt = "added_at", title, rating, finishedAt = "finished_at"
        var id: String { rawValue }
        /// What finishing is called depends on the type.
        func label(for type: MediaType?) -> String {
            switch self {
            case .addedAt: "Date Added"
            case .title: "Title"
            case .rating: "Rating"
            case .finishedAt: type.map { $0.playsInTheaters || $0 == .show } == true ? "Date Watched" : "Date Finished"
            }
        }
    }

    /// What you have, and what you want. A title moves from one to the other
    /// when its status changes. The child's shelf is a list of its own, which
    /// KidsModel loads.
    enum Section {
        case collection, upNext, kids
    }

    // Filters. Setting any of these reloads from page 1.
    var section: Section = .collection { didSet { if section != oldValue { dropStaleFilters(); reload() } } }
    var mediaType: MediaType? { didSet { if mediaType != oldValue { dropStaleFilters(); reload() } } }
    var status: ItemStatus? { didSet { if status != oldValue { reload() } } }
    var favoritesOnly = false { didSet { if favoritesOnly != oldValue { reload() } } }
    var theatersOnly = false { didSet { if theatersOnly != oldValue { reload() } } }
    var sortField: SortField = .addedAt { didSet { if sortField != oldValue { reload() } } }
    var sortDescending = true { didSet { if sortDescending != oldValue { reload() } } }
    var searchText = "" { didSet { if searchText != oldValue { debouncedReload() } } }

    private(set) var items: [CollectionItem] = []
    private(set) var total = 0
    private(set) var isLoading = false
    var error: String?

    private var page = 1
    private var hasMore = true
    private var loadTask: Task<Void, Never>?
    private let api: APIClient

    init(api: APIClient = .shared) { self.api = api }

    /// Only offered where it can match: movies and documentaries you have seen.
    var canFilterTheaters: Bool { section == .collection && mediaType?.playsInTheaters == true }

    /// The day you saw or finished it only where things can be finished.
    var sortFields: [SortField] {
        SortField.allCases.filter { $0 != .finishedAt || (section == .collection && mediaType != .vinyl) }
    }

    /// After a new section or type, drops the filters that don't carry over.
    private func dropStaleFilters() {
        status = nil
        if !canFilterTheaters { theatersOnly = false }
        if !sortFields.contains(sortField) { sortField = .addedAt }
    }

    var availableStatuses: [ItemStatus] {
        let all = mediaType?.statuses ?? [.owned, .wishlist, .reading, .inProgress, .completed, .dropped, .watched,
                                          .wantToWatch, .watching, .playing, .wantToPlay, .beat, .lettingGo]
        return section == .upNext ? all.filter(ItemStatus.wants.contains) : all
    }

    /// Movies, shows, and documentaries get a Coming soon shelf, but only
    /// while browsing a section, not while searching or filtering it.
    var upcomingType: MediaType? {
        guard let mediaType, mediaType.hasUpcoming, status == nil, !favoritesOnly, !theatersOnly,
              searchText.isEmpty else { return nil }
        return mediaType
    }

    /// A picked status wins, so Collection can still show want items on
    /// purpose. Otherwise each section keeps to its own.
    private var statusScope: (only: [ItemStatus], except: [ItemStatus]) {
        if let status { return ([status], []) }
        return section == .upNext ? (ItemStatus.wants, []) : ([], ItemStatus.wants)
    }

    func loadIfEmpty() async {
        if items.isEmpty { await load(reset: true) }
    }

    func reload() {
        loadTask?.cancel()
        loadTask = Task { await load(reset: true) }
    }

    /// Awaitable version for pull-to-refresh, so the spinner stays until done.
    func refresh() async {
        loadTask?.cancel()
        await load(reset: true)
    }

    private func debouncedReload() {
        loadTask?.cancel()
        loadTask = Task {
            try? await Task.sleep(for: .milliseconds(300))
            guard !Task.isCancelled else { return }
            await load(reset: true)
        }
    }

    /// Call from the last visible row.
    func loadMoreIfNeeded(current item: CollectionItem) {
        guard hasMore, !isLoading, items.last?.id == item.id else { return }
        loadTask = Task { await load(reset: false) }
    }

    /// After an edit on the detail screen, patch the row in place so the grid
    /// doesn't flash.
    func replace(_ item: CollectionItem) {
        if let i = items.firstIndex(where: { $0.id == item.id }) { items[i] = item }
    }

    func remove(id: UUID) {
        items.removeAll { $0.id == id }
        total = max(0, total - 1)
    }

    private func load(reset: Bool) async {
        guard section != .kids else { return }
        if reset { page = 1; hasMore = true }
        isLoading = true
        defer { isLoading = false }
        error = nil
        do {
            let scope = statusScope
            let result = try await api.listCollection(.init(
                mediaType: mediaType,
                statuses: scope.only,
                excludedStatuses: scope.except,
                isFavorite: favoritesOnly ? true : nil,
                seenInTheaters: theatersOnly ? true : nil,
                q: searchText.isEmpty ? nil : searchText,
                sortBy: sortField.rawValue,
                sortOrder: sortDescending ? "desc" : "asc",
                page: page))
            guard !Task.isCancelled else { return }
            items = reset ? result.items : items + result.items
            total = result.total
            hasMore = result.hasMore
            page += 1
        } catch {
            guard !error.isCancellation else { return }
            self.error = error.localizedDescription
        }
    }
}
