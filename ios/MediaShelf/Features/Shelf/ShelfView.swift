// ShelfView.swift
// The Shelf tab. Replaces frontend/src/pages/CollectionPage.tsx.
//
// The shelf always gets the whole screen, on both displays, and an item opens
// over it on a screen of its own. Shelf and item side by side left the inner
// display too cramped for either. Going back returns to the same spot, and
// folding or unfolding the phone keeps the item open.
//
// A switch at the top flips between Collection and Up Next, which are two
// pages on the web, and the child's shelf when the server has one. Movies,
// TV Shows, and Documentaries open with a Coming soon shelf.
//
// Filters live in the toolbar as menus, and the media type also gets a row
// of brass chips at the top of the shelf so switching sections is one tap.
// Every toolbar item has an icon and a title so iOS can draw them on the
// side of the outer display or fold them into the overflow menu.

import SwiftUI

struct ShelfView: View {
    @Environment(AppRouter.self) private var router
    @Environment(AuthStore.self) private var auth
    @State private var model = ShelfModel()
    @AppStorage("shelf.showsList") private var showsList = false
    @State private var comingSoon = ComingSoonModel()
    @Environment(KidsModel.self) private var kids
    @State private var isAddingForKids = false
    @Environment(DownloadsModel.self) private var downloads
    @State private var path: [UUID] = []
    @State private var handledRequestID: UUID?
    @Namespace private var coverZoom

    var body: some View {
        stack
            .task {
                // Applying a filter already kicks off a load; don't start a second.
                if !applyPendingRequest() {
                    await model.loadIfEmpty()
                }
            }
            .onChange(of: router.shelfRequest?.id) { _ = applyPendingRequest() }
            .task(id: model.upcomingType) {
                if let type = model.upcomingType { await comingSoon.show(type) }
            }
            .task(id: downloadIDs) { await downloads.watch(downloadIDs) }
            .task(id: auth.user?.isAdmin) { await kids.loadShelf(isAdmin: auth.user?.isAdmin == true) }
            .task(id: model.section) { if model.section == .kids { await kids.watch() } }
            .sheet(isPresented: $isAddingForKids) { KidsSearchView(model: kids) }
    }

    /// The titles whose download state goes on their cover. Only admins may ask.
    private var downloadIDs: [UUID] {
        guard model.section == .upNext, auth.user?.isAdmin == true else { return [] }
        return model.items.filter(DownloadsModel.isDownloadable).map(\.id)
    }

    private func open(_ id: UUID) {
        path.append(id)
    }

    /// A plaque on Home asked for this tab with a filter. Apply it once, and
    /// come back to the grid if a detail screen was open. Returns true if a
    /// request was applied (which reloads the model).
    @discardableResult
    private func applyPendingRequest() -> Bool {
        guard let request = router.shelfRequest, request.id != handledRequestID else { return false }
        handledRequestID = request.id
        // A link to one item opens it over whatever the shelf was showing.
        if let itemID = request.itemID {
            path = [itemID]
            return false
        }
        path.removeAll()
        model.favoritesOnly = false
        model.theatersOnly = false
        model.searchText = ""
        // Each of these reloads when it changes. When neither does, reload by hand.
        let isSame = model.section == request.section && model.mediaType == request.mediaType
        model.section = request.section
        model.mediaType = request.mediaType
        if isSame { model.reload() }
        return true
    }

    /// Tapping a cover zooms it up into the detail screen.
    private var stack: some View {
        NavigationStack(path: $path) {
            grid
                .navigationTitle(title)
                .toolbar { filterToolbar }
                .navigationDestination(for: UUID.self) { id in
                    ItemDetailView(itemID: id, onChange: model.replace, onDelete: { id in
                        model.remove(id: id)
                        path.removeAll()
                    })
                    .navigationTransition(.zoom(sourceID: id, in: coverZoom))
                }
        }
    }

    // MARK: Shared pieces

    private var title: String {
        if model.section == .kids { return "\(kids.possessive) shelf" }
        return model.mediaType?.label ?? (model.section == .upNext ? "Up Next" : "Shelf")
    }

    /// "127 records · Owned", in the heading face.
    private var countLine: String? {
        guard model.total > 0 else { return nil }
        let noun: String = switch model.mediaType {
        case .vinyl: model.total == 1 ? "record" : "records"
        case .some(let type): model.total == 1 ? type.singular.lowercased() : type.label.lowercased()
        case .none: model.total == 1 ? "item" : "items"
        }
        var line = "\(model.total) \(noun)"
        if let status = model.status { line += " · \(status.label)" }
        if model.favoritesOnly { line += " · Favorites" }
        if model.theatersOnly { line += " · Saw in theaters" }
        return line
    }

    private var grid: some View {
        ScrollView {
            sectionPicker
            if model.section == .kids {
                KidsShelfView(model: kids, searchText: model.searchText) { isAddingForKids = true }
            } else {
                ownShelf
            }
        }
        .shelfBackground()
        .searchable(text: $model.searchText,
                    prompt: model.section == .kids ? "Search \(kids.possessive) shelf" : "Search your shelf")
        .refreshable {
            if model.section == .kids { return await kids.load() }
            async let items: () = model.refresh()
            if model.upcomingType != nil { await comingSoon.load() }
            await downloads.refresh(downloadIDs)
            await items
        }
        .noticeBar(model.section == .kids ? kids.notices : comingSoon.notices, screen: "shelf")
        .overlay {
            if model.upcomingType == nil, model.section != .kids { emptyState }
        }
    }

    private var sectionPicker: some View {
        Picker("Section", selection: $model.section) {
            Text("Collection").tag(ShelfModel.Section.collection)
            Text("Up Next").tag(ShelfModel.Section.upNext)
            if kids.isEnabled { Text(kids.name).tag(ShelfModel.Section.kids) }
        }
        .pickerStyle(.segmented)
        .padding(.horizontal)
        .accessibilityIdentifier("shelf.section")
        .padding(.top, 8)
    }

    /// Collection and Up Next.
    @ViewBuilder
    private var ownShelf: some View {
        VStack(alignment: .leading, spacing: 14) {
            typeChips
            // Above Coming soon, which hides while this is on, so it stays put.
            if model.canFilterTheaters {
                ToggleChip(label: "Saw in theaters", symbol: "ticket", isSelected: model.theatersOnly) {
                    model.theatersOnly.toggle()
                }
                .accessibilityIdentifier("shelf.theaters")
                .padding(.horizontal)
            }
            if model.upcomingType != nil {
                ComingSoonShelf(model: comingSoon,
                                onAdded: { if model.section == .upNext { model.reload() } },
                                onOpen: open)
            }
            if let countLine {
                Text(countLine)
                    .font(Theme.heading(.title3, weight: .semibold))
                    .foregroundStyle(Theme.foreground)
                    .accessibilityIdentifier("shelf.count")
                    .padding(.horizontal)
                    .contentTransition(.numericText())
                    .animation(.default, value: model.total)
            }
        }
        .padding(.top, 8)
        .padding(.bottom, 4)

        let shownDownloads = model.section == .upNext ? downloads.entries : [:]
        if showsList {
            ShelfList(items: model.items, onSelect: { open($0.id) },
                      onReachEnd: model.loadMoreIfNeeded(current:), downloads: shownDownloads)
        } else {
            ShelfGrid(items: model.items, onSelect: { open($0.id) },
                      onReachEnd: model.loadMoreIfNeeded(current:),
                      zoomNamespace: coverZoom, downloads: shownDownloads)
        }

        if model.isLoading {
            ProgressView().padding()
        }
        // Below a Coming soon shelf there's no middle of the screen to
        // center on, so the empty message scrolls with everything else.
        if model.upcomingType != nil { emptyState.padding(.top, 24) }
    }

    @ViewBuilder
    private var emptyState: some View {
        if model.items.isEmpty, !model.isLoading {
            if let error = model.error {
                ContentUnavailableView("Couldn't load", systemImage: "wifi.slash", description: Text(error))
            } else if model.section == .upNext {
                ContentUnavailableView("Nothing up next", systemImage: "heart",
                    description: Text("Things you want to watch, play, read or pick up go here."))
            } else {
                ContentUnavailableView("Empty shelf", systemImage: "books.vertical",
                    description: Text("Nothing matches these filters."))
            }
        }
    }

    /// All, then one chip per media type. The selected one is brass.
    private var typeChips: some View {
        ScrollView(.horizontal, showsIndicators: false) {
            HStack(spacing: 8) {
                TypeChip(label: "All", symbol: "square.grid.2x2", isSelected: model.mediaType == nil) {
                    model.mediaType = nil
                }
                .accessibilityIdentifier("shelf.chip.all")
                ForEach(MediaType.allCases) { type in
                    TypeChip(label: type.label, symbol: type.symbol, isSelected: model.mediaType == type) {
                        model.mediaType = type
                    }
                    .accessibilityIdentifier("shelf.chip.\(type.rawValue)")
                }
            }
            .padding(.horizontal)
        }
        .sidewaysStrip()
    }

    @ToolbarContentBuilder
    private var filterToolbar: some ToolbarContent {
        if model.section == .kids {
            ToolbarItem(placement: .primaryAction) {
                Button("Add for \(kids.name)", systemImage: "plus") { isAddingForKids = true }
                    .accessibilityIdentifier("kids.add")
            }
        } else {
            ownShelfToolbar
        }
    }

    @ToolbarContentBuilder
    private var ownShelfToolbar: some ToolbarContent {
        ToolbarItem(placement: .primaryAction) {
            Menu("Type", systemImage: model.mediaType?.symbol ?? "square.grid.2x2") {
                Picker("Type", selection: $model.mediaType) {
                    Label("All", systemImage: "square.grid.2x2").tag(MediaType?.none)
                    ForEach(MediaType.allCases) { type in
                        Label(type.label, systemImage: type.symbol).tag(MediaType?.some(type))
                    }
                }
            }
        }
        ToolbarItem(placement: .primaryAction) {
            Button("Add items", systemImage: "plus") { router.showSearch(model.mediaType ?? .vinyl) }
                .accessibilityIdentifier("shelf.add")
        }
        ToolbarItem(placement: .secondaryAction) {
            Menu("View", systemImage: showsList ? "list.bullet" : "books.vertical") {
                Picker("View", selection: $showsList) {
                    Label("Shelves", systemImage: "books.vertical").tag(false)
                    Label("List", systemImage: "list.bullet").tag(true)
                }
            }
        }
        ToolbarItem(placement: .secondaryAction) {
            Menu("Status", systemImage: "checkmark.circle") {
                Picker("Status", selection: $model.status) {
                    Text("Any").tag(ItemStatus?.none)
                    ForEach(model.availableStatuses, id: \.rawValue) { status in
                        Label(status.label, systemImage: status.symbol).tag(ItemStatus?.some(status))
                    }
                }
            }
        }
        ToolbarItem(placement: .secondaryAction) {
            Menu("Sort", systemImage: "arrow.up.arrow.down") {
                Picker("Sort by", selection: $model.sortField) {
                    ForEach(model.sortFields) { field in
                        Text(field.label(for: model.mediaType)).tag(field)
                    }
                }
                Toggle("Descending", systemImage: "arrow.down", isOn: $model.sortDescending)
            }
        }
        ToolbarItem(placement: .secondaryAction) {
            Toggle("Favorites", systemImage: model.favoritesOnly ? "heart.fill" : "heart", isOn: $model.favoritesOnly)
        }
    }
}

/// A brass tag for one media type. Selected: solid brass. Otherwise: card.
struct TypeChip: View {
    let label: String
    let symbol: String
    let isSelected: Bool
    let action: () -> Void

    var body: some View {
        Button {
            action()
        } label: {
            Label(label, systemImage: symbol)
                .font(.subheadline.weight(.semibold))
                .foregroundStyle(isSelected ? Theme.onBrass : Theme.foreground)
                .padding(.horizontal, 12)
                .padding(.vertical, 7)
                .background {
                    if isSelected {
                        Capsule().fill(Theme.plaqueGradient)
                    } else {
                        Capsule().fill(Theme.card)
                    }
                }
                .overlay(Capsule().strokeBorder(isSelected ? Theme.plaqueBorder : Theme.border, lineWidth: 1))
                .shadow(color: .black.opacity(isSelected ? 0.25 : 0), radius: 3, y: 2)
        }
        .buttonStyle(PlaqueButtonStyle())
        .animation(.spring(duration: 0.3), value: isSelected)
        .accessibilityAddTraits(isSelected ? .isSelected : [])
    }
}

#if DEBUG
#Preview("Chips") {
    NavigationStack {
        ScrollView {
            VStack(alignment: .leading, spacing: 14) {
                ScrollView(.horizontal, showsIndicators: false) {
                    HStack(spacing: 8) {
                        TypeChip(label: "All", symbol: "square.grid.2x2", isSelected: false) {}
                        ForEach(MediaType.allCases) { type in
                            TypeChip(label: type.label, symbol: type.symbol, isSelected: type == .show) {}
                        }
                    }
                    .padding(.horizontal)
                }
                Text("47 TV shows · Watching")
                    .font(Theme.heading(.title3, weight: .semibold))
                    .foregroundStyle(Theme.foreground)
                    .padding(.horizontal)
            }
            .padding(.top, 8)
            ShelfGrid(items: PreviewData.items, onSelect: { _ in })
        }
        .shelfBackground()
        .navigationTitle("TV Shows")
    }
    .tint(Theme.brass)
}
#endif
