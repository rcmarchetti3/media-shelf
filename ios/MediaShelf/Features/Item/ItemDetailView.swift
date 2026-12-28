// ItemDetailView.swift
// One item. Replaces frontend/src/pages/ItemDetailPage.tsx.
//
// The cover stands on a plank in front of its own art, blurred, like the
// sleeve propped against the wall. Status and rating are live controls
// right under the title (the brief asked for them near the top, not after
// the metadata). A record you own also gets Playing this and its digital
// copy. Everything else edits in a sheet, and tapping the cover changes it.
//
// Compact: everything stacks. Regular (inner display): an ArrangementView
// gives the sleeve one half and the details the other, split on the fold.
// Held wide that's sleeve left, details right; held tall (or half folded
// and stood up) it's sleeve above, details below. Only the details scroll.
//
// Edits are sent as a PATCH with explicit nulls for cleared fields, same as
// the web app.

import SwiftUI

struct ItemDetailView: View {
    let itemID: UUID
    var onChange: @MainActor (CollectionItem) -> Void = { _ in }
    var onDelete: @MainActor (UUID) -> Void = { _ in }

    /// Optional so previews don't need one.
    @Environment(AuthStore.self) private var auth: AuthStore?
    @Environment(\.dismiss) private var dismiss
    @Environment(\.horizontalSizeClass) private var sizeClass
    @Environment(\.verticalSizeClass) private var verticalSizeClass
    @State private var item: CollectionItem?

    /// Cover beside the details on the inner display, and on any phone
    /// held sideways, where stacking would push the title off screen.
    private var sideBySide: Bool {
        sizeClass == .regular || verticalSizeClass == .compact
    }
    @State private var error: String?
    @State private var showEdit = false
    @State private var showArtwork = false
    @State private var showTheater = false
    @State private var record = RecordModel()
    /// How many seasons TMDB says there are now. New ones air.
    @State private var liveSeasons: Int?
    @State private var confirmDelete = false

    private let api = APIClient.shared

    init(itemID: UUID,
         onChange: @escaping @MainActor (CollectionItem) -> Void = { _ in },
         onDelete: @escaping @MainActor (UUID) -> Void = { _ in }) {
        self.itemID = itemID
        self.onChange = onChange
        self.onDelete = onDelete
    }

    #if DEBUG
    /// Preview only: start with an item instead of fetching one.
    init(preview item: CollectionItem) {
        self.itemID = item.id
        _item = State(initialValue: item)
    }
    #endif

    var body: some View {
        Group {
            if let item {
                layout(item).shelfBackground()
            } else if let error {
                ContentUnavailableView("Couldn't load", systemImage: "wifi.slash", description: Text(error))
                    .shelfBackground()
            } else {
                ProgressView()
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
                    .shelfBackground()
            }
        }
        .navigationTitle(item?.title ?? "")
        .navigationBarTitleDisplayMode(.inline)
        // Both halves show at once here, so the big title is always near.
        .toolbar(removing: sizeClass == .regular ? .title : nil)
        .toolbar {
            ToolbarItem(placement: .primaryAction) {
                Button("Edit", systemImage: "pencil") { showEdit = true }
                    .disabled(item == nil)
            }
            ToolbarItem(placement: .secondaryAction) {
                Button(item?.isFavorite == true ? "Unfavorite" : "Favorite",
                       systemImage: item?.isFavorite == true ? "heart.fill" : "heart") {
                    Task { await toggleFavorite() }
                }
                .disabled(item == nil)
            }
            ToolbarItem(placement: .secondaryAction) {
                Button("Delete", systemImage: "trash", role: .destructive) { confirmDelete = true }
                    .disabled(item == nil)
            }
        }
        .sheet(isPresented: $showEdit) {
            if let item {
                EditItemSheet(item: item, statuses: statusChoices(for: item), liveSeasons: liveSeasons) { fields in
                    await save(fields)
                }
            }
        }
        .sheet(isPresented: $showTheater) {
            if let item {
                TheaterVisitSheet(item: item) { fields in await save(fields) }
            }
        }
        .sheet(isPresented: $showArtwork) {
            if let item {
                ArtworkSheet(item: item) { fields in await save(fields) }
            }
        }
        .noticeBar(record.notices, screen: "detail")
        .alert("Something went wrong", isPresented: Binding(
            get: { error != nil && item != nil },
            set: { if !$0 { error = nil } }
        )) {
            Button("OK") {}
        } message: {
            Text(error ?? "")
        }
        .confirmationDialog("Remove from shelf?", isPresented: $confirmDelete, titleVisibility: .visible) {
            Button("Remove", role: .destructive) { Task { await delete() } }
        }
        .task(id: itemID) { await load() }
        .task(id: copyID) { if let copyID { await record.watchCopy(of: copyID) } }
        .task(id: showLookupID) { await countSeasons() }
    }

    /// The record whose digital copy to check. Only admins may ask.
    private var copyID: UUID? {
        guard let item, auth?.user?.isAdmin == true, RecordModel.isOnShelf(item) else { return nil }
        return item.id
    }

    private var showLookupID: String? {
        guard let item, item.mediaType == .show else { return nil }
        return item.metadata["tmdb_id"]?.displayString ?? item.externalId
    }

    // MARK: Layout

    @ViewBuilder
    private func layout(_ item: CollectionItem) -> some View {
        if sizeClass == .regular {
            if #available(iOS 27.1, *) {
                // The system keeps the two halves on their own sides of the
                // fold. It has to sit outside any scroll view to do that.
                ArrangementView {
                    sleeve(item)
                } secondary: {
                    ScrollView { details(item) }
                }
                .arrangementViewStyle(.split)
            } else {
                HStack(spacing: 0) {
                    sleeve(item).frame(maxWidth: .infinity)
                    ScrollView { details(item) }.frame(maxWidth: .infinity)
                }
            }
        } else {
            ScrollView {
                if sideBySide {
                    HStack(alignment: .top, spacing: 0) {
                        hero(item).frame(width: 300)
                        details(item).padding(.top, 24)
                    }
                } else {
                    VStack(spacing: 0) {
                        hero(item)
                        details(item)
                    }
                }
            }
        }
    }

    // MARK: Sleeve (inner display)

    /// The cover as large as its half allows, standing on a plank.
    private func sleeve(_ item: CollectionItem) -> some View {
        VStack(spacing: -3) {
            Spacer(minLength: 0)
            coverButton(item)
                .padding(.horizontal, 44)
                .layoutPriority(1)
                .zIndex(1)
            ShelfPlank().padding(.horizontal, 20)
            Spacer(minLength: 0)
        }
        // Room for the record that sticks up out of the sleeve.
        .padding(.top, 36)
        .padding(.bottom, 20)
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .background {
            backdrop(item)
                // Glow out from the sleeve, gone before it reaches the fold.
                .mask {
                    EllipticalGradient(stops: [.init(color: .black, location: 0),
                                               .init(color: .black.opacity(0.7), location: 0.5),
                                               .init(color: .clear, location: 1)])
                }
        }
    }

    private func coverButton(_ item: CollectionItem) -> some View {
        Button { showArtwork = true } label: {
            MediaCover(mediaType: item.mediaType, imageURL: item.imageURL,
                       title: item.title, glow: item.itemStatus?.glow, cornerRadius: 4)
        }
        .buttonStyle(CoverButtonStyle())
        .accessibilityLabel("Change artwork")
        .accessibilityIdentifier("detail.artwork")
    }

    // MARK: Hero (outer display)

    /// The cover on a plank, in front of a blurred, darkened copy of itself.
    private func hero(_ item: CollectionItem) -> some View {
        coverButton(item)
            .frame(maxWidth: 160)
            .padding(.horizontal, 48)
            .padding(.top, 28)
            .padding(.bottom, ShelfPlank.totalHeight - 3)
            .frame(maxWidth: .infinity)
            .background(alignment: .bottom) { ShelfPlank().padding(.horizontal, 24) }
            // The backdrop is a background, so it can only ever be as tall
            // as the cover and plank. It bleeds up under the nav bar.
            .background {
                backdrop(item)
                    .ignoresSafeArea(edges: .top)
                    // Beside the details, the backdrop is a column, so
                    // dissolve its side and top edges instead of showing a box.
                    .mask {
                        if sideBySide {
                            LinearGradient(
                                stops: [.init(color: .clear, location: 0), .init(color: .black, location: 0.2),
                                        .init(color: .black, location: 0.8), .init(color: .clear, location: 1)],
                                startPoint: .leading, endPoint: .trailing)
                            .mask {
                                LinearGradient(
                                    stops: [.init(color: .clear, location: 0), .init(color: .black, location: 0.3)],
                                    startPoint: .top, endPoint: .bottom)
                            }
                        } else {
                            Color.black
                        }
                    }
            }
    }

    /// The cover's own art, blurred and faded into the wall.
    private func backdrop(_ item: CollectionItem) -> some View {
        GeometryReader { geo in
            RemoteImage(url: item.imageURL) { phase in
                if case .success(let image) = phase {
                    image.resizable().scaledToFill()
                        .frame(width: geo.size.width, height: geo.size.height)
                        .blur(radius: 40)
                        .saturation(1.3)
                        .opacity(0.6)
                } else {
                    Theme.card
                }
            }
            .frame(width: geo.size.width, height: geo.size.height)
            .clipped()
            .overlay {
                LinearGradient(
                    stops: [
                        .init(color: Theme.background.opacity(0.2), location: 0),
                        .init(color: Theme.background.opacity(0.6), location: 0.65),
                        .init(color: Theme.background, location: 1),
                    ],
                    startPoint: .top, endPoint: .bottom)
            }
        }
        .allowsHitTesting(false)
        .accessibilityHidden(true)
    }

    // MARK: Details

    private func details(_ item: CollectionItem) -> some View {
        VStack(alignment: .leading, spacing: 20) {
            titleBlock(item)
            quickControls(item)

            if RecordModel.isOnShelf(item) {
                RecordCard(item: item, model: record, onChange: reload)
            }
            if auth?.user?.isAdmin == true, DownloadsModel.isDownloadable(item) {
                DownloadCard(item: item)
            }
            if item.mediaType == .show, item.currentSeason != nil || totalSeasons(item) != nil {
                seasonsCard(item)
            }
            if let about = item.about {
                card("About") {
                    Text(about).font(.subheadline).foregroundStyle(Theme.mutedForeground)
                }
            }
            if let notes = item.notes, !notes.isEmpty {
                card("Notes") {
                    Text(notes).font(.subheadline).foregroundStyle(Theme.foreground)
                }
            }
            if !item.tags.isEmpty {
                card("Tags") {
                    FlowChips(items: item.tags)
                }
            }
            specsCard(item)
            if item.metadata["source"]?.displayString == "rawg" { RawgCredit() }

            Text(footer(item))
                .font(.caption)
                .foregroundStyle(Theme.mutedForeground)
                .frame(maxWidth: .infinity, alignment: .center)
                .padding(.top, 4)
        }
        .padding(.horizontal)
        .padding(.top, 20)
        .padding(.bottom, 32)
    }

    private func titleBlock(_ item: CollectionItem) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            Text(item.title)
                .font(Theme.heading(.title))
                .foregroundStyle(Theme.foreground)
                .accessibilityIdentifier("detail.title")
            if let metaLine = item.metaLine {
                Text(metaLine)
                    .font(.subheadline)
                    .foregroundStyle(Theme.mutedForeground)
            }
            HStack(spacing: 8) {
                Chip(text: item.mediaType.singular, systemImage: item.mediaType.symbol)
                if item.isFavorite { Chip(text: "Favorite", systemImage: "heart.fill", tint: Theme.glowWishlist) }
            }
        }
    }

    /// Stars you tap, a status chip that opens a menu, and for movies whether
    /// you saw it in theaters. All PATCH right away.
    private func quickControls(_ item: CollectionItem) -> some View {
        VStack(alignment: .leading, spacing: 12) {
            // Side by side when there's room, stacked when the column is narrow.
            ViewThatFits(in: .horizontal) {
                HStack(alignment: .center, spacing: 14) {
                    starRating(item)
                    Spacer(minLength: 0)
                    statusMenu(item)
                }
                VStack(alignment: .leading, spacing: 12) {
                    starRating(item)
                    statusMenu(item)
                }
            }
            if item.mediaType.playsInTheaters {
                let seen = item.seenInTheaters ?? false
                // The server also marks it watched if it was still on Up Next.
                TheatersToggle(isOn: seen) {
                    Task {
                        // Marked already; the date and theater are there to fill in or skip.
                        if await save(["seen_in_theaters": .bool(!seen)]), !seen { showTheater = true }
                    }
                }
                .accessibilityIdentifier("detail.theaters")
                if seen {
                    Button { showTheater = true } label: {
                        HStack(alignment: .firstTextBaseline, spacing: 6) {
                            Text(TheaterVisit(item: item).text ?? "Add date and theater")
                                .multilineTextAlignment(.leading)
                            Image(systemName: "pencil").accessibilityHidden(true)
                        }
                        .font(.subheadline)
                        .foregroundStyle(Theme.foreground)
                        .frame(minHeight: 44)
                        .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .accessibilityHint("Edits the date and theater")
                    .accessibilityIdentifier("detail.theaterVisit")
                }
            }
        }
        .shelfCard()
    }

    private func starRating(_ item: CollectionItem) -> some View {
        StarRating(rating: item.rating ?? 0) { newValue in
            Task { await save(["rating": newValue == 0 ? .null : .number(Double(newValue))]) }
        }
    }

    private func statusMenu(_ item: CollectionItem) -> some View {
        Menu {
            Picker("Status", selection: Binding(
                get: { item.itemStatus },
                set: { newValue in
                    Task { await save(["status": newValue.map { .string($0.rawValue) } ?? .null]) }
                }
            )) {
                Text("None").tag(ItemStatus?.none)
                ForEach(statusChoices(for: item), id: \.rawValue) { s in
                    Label(s.label, systemImage: s.symbol).tag(ItemStatus?.some(s))
                }
            }
        } label: {
            if let status = item.itemStatus {
                Chip(text: status.label, systemImage: status.symbol, tint: status.tint)
            } else {
                Chip(text: "Set status", systemImage: "circle.dashed")
            }
        }
        .accessibilityLabel("Status")
        .accessibilityValue(item.itemStatus?.label ?? "None")
        .accessibilityIdentifier("detail.status")
    }

    private func seasonsCard(_ item: CollectionItem) -> some View {
        card("Seasons") {
            let watched = item.seasonsWatched.count
            // Ticked seasons say more than the one you're on.
            let done = watched > 0 ? watched : item.currentSeason ?? 0
            let total = max(totalSeasons(item) ?? 0, done, 1)
            VStack(alignment: .leading, spacing: 8) {
                Text(watched > 0 ? "\(watched) of \(total) seasons watched" : "Season \(done) of \(total)")
                    .font(.subheadline.weight(.semibold))
                    .foregroundStyle(Theme.foreground)
                ProgressView(value: Double(done), total: Double(total))
                    .tint(Theme.brass)
            }
        }
    }

    private func totalSeasons(_ item: CollectionItem) -> Int? {
        [item.totalSeasons, liveSeasons].compactMap { $0 }.max()
    }

    /// The free-form metadata from the source API as a spec sheet, in as many
    /// columns as fit, minus keys shown elsewhere. Same filter as SEASON_KEYS
    /// in statuses.ts, plus ids and the long-form text.
    @ViewBuilder
    private func specsCard(_ item: CollectionItem) -> some View {
        let rows = item.specRows
        if !rows.isEmpty {
            card("Details") {
                LazyVGrid(columns: [GridItem(.adaptive(minimum: 110), alignment: .topLeading)],
                          alignment: .leading, spacing: 14) {
                    ForEach(rows, id: \.0) { row in
                        VStack(alignment: .leading, spacing: 2) {
                            Text(row.0.uppercased())
                                .font(.caption2.weight(.semibold))
                                .tracking(0.8)
                                .foregroundStyle(Theme.mutedForeground)
                            Text(row.1)
                                .font(.subheadline)
                                .foregroundStyle(Theme.foreground)
                                .lineLimit(3)
                        }
                    }
                }
            }
        }
    }

    private func card<Content: View>(_ title: String, @ViewBuilder content: () -> Content) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            Text(title)
                .font(Theme.heading(.headline, weight: .semibold))
                .foregroundStyle(Theme.foreground)
            content()
        }
        .shelfCard()
    }

    private func footer(_ item: CollectionItem) -> String {
        var text = "Added \(item.addedAt.formatted(date: .abbreviated, time: .omitted))"
        if let by = item.addedByName { text += " by \(by)" }
        return text
    }

    /// The type's statuses, plus whatever the item already has if it's not
    /// one of them (older data, or a value set from the web).
    private func statusChoices(for item: CollectionItem) -> [ItemStatus] {
        var choices = item.mediaType.statuses
        if let current = item.itemStatus, !choices.contains(current) {
            choices.append(current)
        }
        return choices
    }

    // MARK: Actions

    private func load() async {
        // Previews start with an item and have no server to ask.
        if item != nil, ProcessInfo.processInfo.environment["XCODE_RUNNING_FOR_PREVIEWS"] == "1" { return }
        do {
            item = try await api.collectionItem(itemID)
        } catch {
            self.error = error.localizedDescription
        }
    }

    /// After a play or a digital copy, which change the item on the server.
    private func reload() async {
        if let fresh = try? await api.collectionItem(itemID) { item = fresh }
    }

    private func countSeasons() async {
        guard let id = showLookupID else { return }
        // Offline or no TMDB key: the total can still be typed in.
        let details = try? await api.catalogDetails(.show, externalID: id)
        if let count = details?.metadata["seasons_count"]?.intValue, count > 0 { liveSeasons = count }
    }

    /// Returns true on success so the edit sheet knows whether to dismiss.
    @discardableResult
    private func save(_ fields: [String: JSONValue]) async -> Bool {
        do {
            var updated = try await api.updateCollectionItem(itemID, fields: fields)
            // Only the detail route knows about plays.
            updated.lastPlayedAt = item?.lastPlayedAt
            updated.playCount = item?.playCount
            withAnimation(.spring(duration: 0.35)) { item = updated }
            onChange(updated)
            return true
        } catch {
            self.error = error.localizedDescription
            return false
        }
    }

    private func toggleFavorite() async {
        guard let item else { return }
        await save(["is_favorite": .bool(!item.isFavorite)])
    }

    private func delete() async {
        do {
            try await api.deleteCollectionItem(itemID)
            onDelete(itemID)
            dismiss()
        } catch {
            self.error = error.localizedDescription
        }
    }
}

// MARK: - Derived display fields

extension CollectionItem {
    private static let hiddenSpecKeys: Set<String> = [
        "current_season", "total_seasons", "seasons_count", "seasons_watched",
        "overview", "description", "tmdb_id", "google_books_id", "genre_ids",
        "musicbrainz_album_id", "musicbrainz_album_source",
        "digital_copy_requested_at", "digital_copy_skipped_at", "digital_copy_skip_reason",
        "album_seconds_source", "year_source", "source", "master_id", "external_id",
        "rawg_id", "rawg_slug", "backdrop_url",
    ]

    /// Keys whose name doesn't read well once capitalized.
    private static let specLabels = [
        "album_seconds": "Length", "vinyl_color": "Color", "pressed_year": "Pressed",
        "format_details": "Format", "catalog_number": "Catalog no.", "vote_average": "TMDB score",
        "isbn_10": "ISBN-10", "isbn_13": "ISBN-13",
    ]

    /// Shown first, in this order. The rest follow alphabetically.
    private static let leadingSpecKeys = ["artist", "authors", "year", "album_seconds", "label"]

    /// Long-form text from the source, if any.
    var about: String? {
        let text = (metadata["overview"] ?? metadata["description"])?.displayString
        return text?.isEmpty == false ? text : nil
    }

    /// "2022 · Drama · 2 seasons" under the title. Same parts as
    /// heroMetaLine in ItemDetailPage.tsx.
    var metaLine: String? {
        let authors = (metadata["authors"] ?? metadata["author"])?.displayString
        let parts: [String?] = switch mediaType {
        case .movie: [year, shortGenres]
        case .show: [year, shortGenres, totalSeasons.flatMap { $0 > 0 ? "\($0) \($0 == 1 ? "season" : "seasons")" : nil }]
        case .book, .audiobook: [authors, year]
        case .vinyl: [artistIfNotInTitle, metadata["label"]?.displayString, shortGenres]
        case .documentary, .game: [shortGenres]
        }
        let line = parts.compactMap { $0 }.filter { !$0.isEmpty }.joined(separator: " · ")
        return line.isEmpty ? nil : line
    }

    /// Discogs titles are "Artist - Album"; others need the artist spelled out.
    private var artistIfNotInTitle: String? {
        guard let artist = metadata["artist"]?.displayString,
              !title.localizedCaseInsensitiveContains(artist) else { return nil }
        return artist
    }

    private var year: String? {
        for key in ["year", "release_date", "first_air_date", "publish_year", "publish_date"] {
            if let text = metadata[key]?.displayString, text.count >= 4 { return String(text.prefix(4)) }
        }
        return nil
    }

    /// At most two, so the line stays short. One that only repeats the media
    /// type ("Documentary") says nothing.
    private var shortGenres: String? {
        (metadata["genre"] ?? metadata["genres"])?.displayString?
            .split(separator: ",")
            .map { $0.trimmingCharacters(in: .whitespaces) }
            .filter { !$0.isEmpty && $0.lowercased() != mediaType.rawValue }
            .prefix(2)
            .joined(separator: ", ")
    }

    var specRows: [(String, String)] {
        metadata
            .filter { !Self.hiddenSpecKeys.contains($0.key) }
            .compactMap { key, value -> (String, String)? in
                guard let text = Self.specText(key, value) else { return nil }
                return (key, text)
            }
            .sorted { Self.specOrder($0.0) < Self.specOrder($1.0) }
            .map { (Self.specLabels[$0.0] ?? $0.0.replacingOccurrences(of: "_", with: " ").capitalized, $0.1) }
    }

    private static func specOrder(_ key: String) -> (Int, String) {
        (leadingSpecKeys.firstIndex(of: key) ?? leadingSpecKeys.count, key)
    }

    private static func specText(_ key: String, _ value: JSONValue) -> String? {
        if key == "album_seconds" {
            guard let seconds = value.intValue, seconds > 0 else { return nil }
            return "\(max(1, Int((Double(seconds) / 60).rounded()))) min"
        }
        return value.displayString
    }
}

// MARK: - Controls

/// Five brass stars. Tap to rate; tap the current rating again to clear it.
struct StarRating: View {
    let rating: Int
    var onChange: (Int) -> Void

    var body: some View {
        HStack(spacing: 6) {
            ForEach(1...5, id: \.self) { i in
                Button {
                    onChange(i == rating ? 0 : i)
                } label: {
                    Image(systemName: i <= rating ? "star.fill" : "star")
                        .font(.title3)
                        .foregroundStyle(i <= rating ? Theme.brass : Theme.mutedForeground.opacity(0.6))
                        .symbolEffect(.bounce, value: rating >= i ? rating : 0)
                }
                .buttonStyle(.plain)
                .accessibilityLabel("\(i) star\(i == 1 ? "" : "s")")
                .accessibilityIdentifier("detail.star.\(i)")
            }
        }
        .accessibilityElement(children: .contain)
        .accessibilityLabel("Rating")
        .accessibilityValue(rating == 0 ? "Not rated" : "\(rating) of 5")
        .accessibilityIdentifier("detail.rating")
    }
}

/// Tags as wrapping chips.
struct FlowChips: View {
    let items: [String]

    var body: some View {
        FlowLayout(spacing: 6) {
            ForEach(items, id: \.self) { tag in
                Chip(text: tag)
            }
        }
    }
}

/// Minimal left-to-right wrapping layout for chips.
struct FlowLayout: Layout {
    var spacing: CGFloat = 6

    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) -> CGSize {
        let width = proposal.width ?? .infinity
        var x: CGFloat = 0, y: CGFloat = 0, rowHeight: CGFloat = 0
        for view in subviews {
            let size = view.sizeThatFits(.unspecified)
            if x > 0, x + size.width > width {
                x = 0
                y += rowHeight + spacing
                rowHeight = 0
            }
            x += size.width + spacing
            rowHeight = max(rowHeight, size.height)
        }
        return CGSize(width: width == .infinity ? x : width, height: y + rowHeight)
    }

    func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) {
        var x = bounds.minX, y = bounds.minY, rowHeight: CGFloat = 0
        for view in subviews {
            let size = view.sizeThatFits(.unspecified)
            if x > bounds.minX, x + size.width > bounds.maxX {
                x = bounds.minX
                y += rowHeight + spacing
                rowHeight = 0
            }
            view.place(at: CGPoint(x: x, y: y), proposal: .unspecified)
            x += size.width + spacing
            rowHeight = max(rowHeight, size.height)
        }
    }
}

#if DEBUG
#Preview("Detail") {
    NavigationStack {
        ItemDetailView(preview: PreviewData.items[0])
    }
    .tint(Theme.brass)
}
#endif
