// HomeView.swift
// The Home tab. Replaces frontend/src/pages/DashboardPage.tsx.
//
// Top to bottom: greeting, a strip of brass plaques (each opens the Shelf tab
// filtered to that type), links to Up Next and Year in review, what's on the
// turntable, and the recently added shelves, like the web. "You might like"
// (see Features/Recommendations) is the app's own and comes last.
//
// Compact (outer display): the plaques scroll sideways. Regular (inner
// display): they wrap.

import SwiftUI

struct HomeView: View {
    @Environment(\.horizontalSizeClass) private var sizeClass
    @Environment(AuthStore.self) private var auth
    @Environment(AppRouter.self) private var router
    @State private var model = HomeModel()
    @State private var turntable = TurntableModel()
    @State private var recommendations = RecommendationModel()
    @State private var suggestionSheet: Suggestion?
    @State private var showSettings = false
    @Namespace private var coverZoom

    private var columns: Int { ShelfGrid.columns(for: sizeClass) }

    private var firstName: String? {
        auth.user?.displayName.split(separator: " ").first.map(String.init)
    }

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 28) {
                    VStack(alignment: .leading, spacing: 16) {
                        greeting
                        plaques
                        links
                    }
                    if (model.stats?.vinyl ?? 0) > 0 { turntableSection }
                    recentShelf
                    suggestionShelf.padding(.horizontal)
                }
                .padding(.vertical)
            }
            .shelfBackground()
            .navigationTitle("Home")
            .navigationBarTitleDisplayMode(.inline)
            .refreshable {
                // In its own task: SwiftUI cancels this one when loading
                // redraws Home, which would cut the refresh short.
                await Task {
                    async let a: () = model.load()
                    async let b: () = recommendations.refresh()
                    async let c: () = turntable.load()
                    _ = await (a, b, c)
                }.value
            }
            .task { await model.load() }
            .task { await turntable.load() }
            .task { await recommendations.loadIfNeeded() }
            .scrollDismissesKeyboard(.interactively)
            .safeAreaInset(edge: .bottom) { TurntableNoticeBar(model: turntable, screen: "home") }
            .overlay {
                if let error = model.error, model.stats == nil {
                    ContentUnavailableView("Couldn't load", systemImage: "wifi.slash", description: Text(error))
                }
            }
            .toolbar {
                ToolbarItem(placement: .primaryAction) {
                    Button("Settings", systemImage: "gear") { showSettings = true }
                }
            }
            .sheet(isPresented: $showSettings) { SettingsView() }
            .navigationDestination(for: Destination.self) { destination in
                switch destination {
                case .yearReview: YearReviewView()
                }
            }
            .navigationDestination(for: CollectionItem.self) { item in
                ItemDetailView(itemID: item.id)
                    .navigationTransition(.zoom(sourceID: item.id, in: coverZoom))
            }
            .navigationDestination(for: UUID.self) { ItemDetailView(itemID: $0) }
            .sheet(item: $suggestionSheet) { suggestion in
                NavigationStack {
                    SearchResultPreview(result: suggestion.result, mediaType: suggestion.mediaType,
                                        isAdded: recommendations.addedIDs.contains(suggestion.id)) { status, rating in
                        await recommendations.add(suggestion, status: status, rating: rating)
                    }
                    .toolbar {
                        ToolbarItem(placement: .cancellationAction) {
                            Button("Done", systemImage: "xmark") { suggestionSheet = nil }
                        }
                    }
                }
            }
            .alert("Couldn't add", isPresented: Binding(
                get: { recommendations.addError != nil },
                set: { if !$0 { recommendations.addError = nil } }
            )) {
                Button("OK") {}
            } message: {
                Text(recommendations.addError ?? "")
            }
        }
    }

    /// "Welcome back, Rich" in the serif heading face, like the web dashboard.
    private var greeting: some View {
        Text(firstName.map { "Welcome back, \($0)" } ?? "Welcome back")
            .font(Theme.heading(.largeTitle))
            .foregroundStyle(Theme.foreground)
            .padding(.horizontal)
    }

    private enum Destination: Hashable { case yearReview }

    /// Side by side: Up Next lives on the Shelf tab, Year in review is pushed.
    private var links: some View {
        HStack(spacing: 12) {
            Button { router.showUpNext() } label: {
                linkLabel("Up Next", systemImage: "heart")
            }
            .buttonStyle(PlaqueButtonStyle())
            .accessibilityIdentifier("home.upNext")
            NavigationLink(value: Destination.yearReview) {
                linkLabel("Year in review", systemImage: "calendar")
            }
            .buttonStyle(PlaqueButtonStyle())
            .accessibilityIdentifier("home.yearReview")
        }
        .padding(.horizontal)
    }

    private func linkLabel(_ title: String, systemImage: String) -> some View {
        Label {
            Text(title).foregroundStyle(Theme.foreground)
        } icon: {
            Image(systemName: systemImage).foregroundStyle(Theme.brass)
        }
        .font(.subheadline.weight(.semibold))
        .lineLimit(1)
        .minimumScaleFactor(0.8)
        .shelfCard()
    }

    // MARK: Plaques

    @ViewBuilder
    private var plaques: some View {
        if sizeClass == .regular {
            FlowLayout(spacing: 8) { plaqueStrip }.padding(.horizontal)
        } else {
            ScrollView(.horizontal, showsIndicators: false) {
                HStack(spacing: 8) { plaqueStrip }.padding(.horizontal)
            }
            .sidewaysStrip()
        }
    }

    /// The total, then each type you have something of.
    @ViewBuilder
    private var plaqueStrip: some View {
        if let stats = model.stats {
            plaque("All", stats.total, symbol: "books.vertical", type: nil)
            ForEach(MediaType.allCases.filter { stats.count(for: $0) > 0 }) { type in
                plaque(type.label, stats.count(for: type), symbol: type.symbol, type: type)
            }
        } else if model.isLoading {
            ForEach(0..<4, id: \.self) { _ in
                RoundedRectangle(cornerRadius: 8).fill(Theme.muted).frame(width: 96, height: 32)
            }
        }
    }

    private func plaque(_ label: String, _ count: Int, symbol: String, type: MediaType?) -> some View {
        Button { router.showShelf(type) } label: {
            BrassPlaque(label: label, count: count, symbol: symbol)
                // The plaque is small; the area that takes the tap isn't.
                .padding(.vertical, 6)
                .contentShape(Rectangle())
        }
        .buttonStyle(PlaqueButtonStyle())
        .accessibilityIdentifier("home.plaque.\(type?.rawValue ?? "all")")
        .accessibilityHint(type.map { "Shows \($0.label.lowercased()) on the shelf" } ?? "Shows the whole shelf")
    }

    // MARK: On the turntable

    private var turntableSection: some View {
        VStack(alignment: .leading, spacing: 14) {
            VStack(alignment: .leading, spacing: 14) {
                HStack(alignment: .firstTextBaseline) {
                    SectionHeading("On the turntable")
                    Spacer()
                    headingLink("Pick something") { router.tab = .turntable }
                        .accessibilityIdentifier("home.pickSomething")
                }
                if let showing = turntable.tuneshine?.showing { tuneshineLine(showing) }
                RecordSearch(model: turntable, prompt: "Putting a record on? Search to log it…", screen: "home")
            }
            .padding(.horizontal)

            if !turntable.playedShelf.isEmpty {
                ShelvedGrid(items: Array(turntable.playedShelf.prefix(columns)), columns: columns) { play in
                    NavigationLink(value: play.itemId) {
                        MediaCover(mediaType: .vinyl, imageURL: play.imageURL, title: play.title)
                    }
                    .buttonStyle(CoverButtonStyle())
                    .accessibilityIdentifier("home.played.\(play.title)")
                }
                if let last = turntable.recent.first { lastPlayed(last).padding(.horizontal) }
            } else if turntable.isLoaded {
                SecondaryText("Nothing logged yet. Search above when you put a record on.")
                    .padding(.horizontal)
            } else if let error = turntable.error {
                SecondaryText(error).padding(.horizontal)
            }
        }
    }

    private func tuneshineLine(_ showing: TuneshineShowing) -> some View {
        HStack(spacing: 12) {
            SecondaryText("On the Tuneshine: \(showing.title) · clears in \(TurntableModel.minutesLeft(showing.clearsAt)) min")
                .lineLimit(2)
            Spacer(minLength: 0)
            Button("Stop") { Task { await turntable.stopTuneshine() } }
                .buttonStyle(.bordered)
                .controlSize(.small)
        }
    }

    private func lastPlayed(_ play: Play) -> some View {
        NavigationLink(value: play.itemId) {
            SecondaryText("Last played \(play.title) · \(play.artist), \(TurntableModel.playedAgo(play.playedAt))")
                .multilineTextAlignment(.leading)
        }
        .buttonStyle(.plain)
        .accessibilityIdentifier("home.lastPlayed")
    }

    // MARK: Shelves

    private func headingLink(_ title: String, action: @escaping () -> Void) -> some View {
        Button(title, action: action)
            .font(.subheadline)
            .foregroundStyle(Theme.mutedForeground)
    }

    private var recentShelf: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(alignment: .firstTextBaseline) {
                SectionHeading("Recently Added")
                Spacer()
                headingLink("View all") { router.showShelf(nil) }
                    .accessibilityIdentifier("home.viewAll")
            }
            .padding(.horizontal)
            if model.recent.isEmpty, !model.isLoading {
                SecondaryText("Nothing on the shelf yet. Search to add something.")
                    .padding(.horizontal)
            } else {
                ShelvedGrid(items: model.recent, columns: columns) { item in
                    NavigationLink(value: item) { ShelfItemView(item: item) }
                        .buttonStyle(CoverButtonStyle())
                        .accessibilityIdentifier("home.recent.\(item.title)")
                        .matchedTransitionSource(id: item.id, in: coverZoom)
                }
            }
        }
    }

    @ViewBuilder
    private var suggestionShelf: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                SectionHeading("You might like")
                if recommendations.rankedOnDevice {
                    Image(systemName: "apple.intelligence")
                        .font(.subheadline)
                        .foregroundStyle(Theme.brass)
                        .accessibilityLabel("Ranked on this phone with Apple Intelligence")
                }
                Spacer()
                if recommendations.phase == .loading {
                    ProgressView().controlSize(.small)
                }
            }
            switch recommendations.phase {
            case .idle, .loading:
                if recommendations.suggestions.isEmpty {
                    Text("Looking through what you've rated…")
                        .foregroundStyle(Theme.mutedForeground)
                } else {
                    suggestionRow
                }
            case .needsRatings:
                Text("Rate a few records or books 4 stars or more and suggestions will show up here.")
                    .foregroundStyle(Theme.mutedForeground)
            case .ready:
                if recommendations.suggestions.isEmpty {
                    Text("Nothing new found from the artists and authors you've rated. Pull to refresh after adding more.")
                        .foregroundStyle(Theme.mutedForeground)
                } else {
                    suggestionRow
                }
            case .failed(let message):
                Text(message).foregroundStyle(Theme.mutedForeground)
            }
        }
    }

    private var suggestionRow: some View {
        SuggestionShelf(suggestions: recommendations.suggestions,
                        addedIDs: recommendations.addedIDs,
                        coverWidth: sizeClass == .regular ? 130 : 104) { suggestion in
            suggestionSheet = suggestion
        }
    }
}

// MARK: - Suggestions

/// Suggested covers on a shelf with a one-line reason under each, as the
/// brief describes.
struct SuggestionShelf: View {
    let suggestions: [Suggestion]
    let addedIDs: Set<String>
    let coverWidth: CGFloat
    var onTap: (Suggestion) -> Void

    var body: some View {
        CaptionedShelf(items: suggestions, coverWidth: coverWidth, caption: \.reason) { suggestion in
            Button { onTap(suggestion) } label: {
                SearchResultCover(result: suggestion.result, isAdded: addedIDs.contains(suggestion.id))
            }
            .buttonStyle(CoverButtonStyle())
            .accessibilityIdentifier("home.suggestion.\(suggestion.result.title)")
        }
    }
}

#if DEBUG
#Preview("Suggestions") {
    VStack(alignment: .leading, spacing: 8) {
        HStack(spacing: 8) {
            Text("You might like")
                .font(Theme.heading(.title2, weight: .semibold))
                .foregroundStyle(Theme.foreground)
            Image(systemName: "apple.intelligence").foregroundStyle(Theme.brass)
        }
        SuggestionShelf(suggestions: PreviewData.suggestions, addedIDs: [PreviewData.suggestions[1].id],
                        coverWidth: 104) { _ in }
    }
    .padding()
    .frame(maxHeight: .infinity, alignment: .top)
    .background(Theme.background)
}
#endif
