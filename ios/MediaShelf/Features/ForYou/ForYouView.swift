// ForYouView.swift
// The For You tab. Replaces frontend/src/pages/RecommendationsPage.tsx.
//
// Ask for something to watch tonight, then browse the picks made from your
// library. The phone's own model makes both, with the server as backup. Regular width sets the watch picks in two equal columns, so
// the gap between them sits near the fold.

import SwiftUI

struct ForYouView: View {
    @Environment(\.horizontalSizeClass) private var sizeClass
    @State private var notices: Notices
    @State private var watch: WatchModel
    @State private var picks: ServerPicksModel
    @State private var prompt = ""
    @State private var selected: Recommendation?

    init() {
        let notices = Notices()
        _notices = State(initialValue: notices)
        _watch = State(initialValue: WatchModel(notices: notices))
        _picks = State(initialValue: ServerPicksModel(notices: notices))
    }

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 32) {
                    watchSection.padding(.horizontal)
                    pickSection
                }
                .padding(.vertical)
            }
            .scrollDismissesKeyboard(.interactively)
            .shelfBackground()
            .navigationTitle("For You")
            .navigationBarTitleDisplayMode(.inline)
            .refreshable { await picks.load() }
            .noticeBar(notices, screen: "forYou")
            .navigationDestination(for: UUID.self) { ItemDetailView(itemID: $0) }
            .sheet(item: $selected) { RecommendationSheet(model: picks, pick: $0) }
        }
        .task { await watch.load() }
        .task {
            await picks.load()
            picks.keepFresh()
        }
        .task(id: picks.isRefreshing) { await picks.followRefresh() }
    }

    // MARK: What should I watch?

    private var watchSection: some View {
        VStack(alignment: .leading, spacing: 14) {
            VStack(alignment: .leading, spacing: 2) {
                SectionHeading("What should I watch?")
                SecondaryText("Say what you're in the mood for. It picks from your Up Next, finds something new, or both.")
            }
            Group {
                HStack(spacing: 8) {
                    ShelfField("a slow-burn thriller I can finish tonight…", text: $prompt)
                        .submitLabel(.go)
                        .onSubmit { ask(prompt) }
                        .accessibilityLabel("What you're in the mood for")
                    Button(watch.isPicking ? "Picking…" : "Pick") { ask(prompt) }
                        .buttonStyle(.borderedProminent)
                        .foregroundStyle(Theme.onBrass)
                        .accessibilityIdentifier("forYou.pick")
                }
                VStack(spacing: 8) {
                    Picker("Movies or shows", selection: $watch.kind) {
                        ForEach(WatchKind.allCases, id: \.self) { Text($0.label).tag($0) }
                    }
                    Picker("Where to look", selection: $watch.source) {
                        ForEach(WatchSource.allCases, id: \.self) { Text($0.label).tag($0) }
                    }
                }
                .pickerStyle(.segmented)
                .frame(maxWidth: 420)
                FlowLayout(spacing: 8) {
                    ForEach(WatchModel.prompts, id: \.self) { p in
                        Button(p) {
                            prompt = p
                            ask(p)
                        }
                        .buttonStyle(.bordered)
                        .buttonBorderShape(.capsule)
                        .controlSize(.small)
                    }
                }
            }
            .disabled(watch.isPicking)

            if watch.isPicking {
                HStack(spacing: 12) {
                    ProgressView()
                    SecondaryText("Looking through your list and beyond… this can take a minute or two.")
                }
            } else if watch.result == nil {
                SecondaryText("Leave it blank to be surprised.")
            }
            if let result = watch.result {
                PicksCaption(onPhone: result.onPhone == true, when: result.createdAt,
                             purpose: result.prompt.isEmpty ? "to surprise you" : "for \(result.prompt)")
                if let message = result.message { SecondaryText(message) }
                LazyVGrid(columns: watchColumns, alignment: .leading, spacing: 20) {
                    ForEach(result.picks) { watchRow($0) }
                }
            }
        }
    }

    private var watchColumns: [GridItem] {
        Array(repeating: GridItem(.flexible(), spacing: 32, alignment: .topLeading), count: sizeClass == .regular ? 2 : 1)
    }

    private func ask(_ text: String) {
        Task { await watch.ask(text) }
    }

    private func watchRow(_ pick: WatchPick) -> some View {
        HStack(alignment: .top, spacing: 12) {
            if let id = pick.itemId {
                NavigationLink(value: id) { poster(pick) }
                    .buttonStyle(.plain)
                    .accessibilityLabel("Open \(pick.title)")
            } else {
                poster(pick).accessibilityHidden(true)
            }
            VStack(alignment: .leading, spacing: 4) {
                Text(pick.title)
                    .font(.subheadline.weight(.medium))
                    .foregroundStyle(Theme.foreground)
                    .accessibilityIdentifier("forYou.watch.\(pick.title)")
                standing(pick)
                if let reason = pick.reason ?? pick.overview { SecondaryText(reason) }
                if pick.itemId == nil {
                    HStack(spacing: 8) {
                        Button(watch.adding == pick.id ? "Adding…" : "Add to Up Next") {
                            Task { await watch.addToUpNext(pick) }
                        }
                        .buttonStyle(.bordered)
                        .disabled(watch.adding != nil)
                        .accessibilityIdentifier("forYou.add.\(pick.title)")
                        Button("Not interested") { Task { await watch.notInterested(pick) } }
                            .buttonStyle(.borderless)
                            .foregroundStyle(Theme.mutedForeground)
                    }
                    .controlSize(.small)
                    .padding(.top, 2)
                }
            }
        }
    }

    private func poster(_ pick: WatchPick) -> some View {
        CoverThumbnail(url: pick.imageURL, title: pick.title, width: 64, aspect: pick.mediaType.coverAspect)
    }

    /// Where a pick stands: its status with the glyph, or that it's new.
    private func standing(_ pick: WatchPick) -> some View {
        let status = pick.itemId == nil ? nil : pick.status.map(ItemStatus.init(rawValue:))
        return HStack(spacing: 4) {
            if let status {
                Image(systemName: status.symbol)
                    .foregroundStyle(status.tint)
                    .accessibilityHidden(true)
            }
            Text(pick.standing(status: status))
        }
        .font(.caption)
        .foregroundStyle(Theme.mutedForeground)
    }

    // MARK: Recommended for you

    private var pickSection: some View {
        VStack(alignment: .leading, spacing: 12) {
            VStack(alignment: .leading, spacing: 2) {
                HStack(alignment: .firstTextBaseline) {
                    SectionHeading("Recommended for you")
                    Spacer()
                    if picks.onPhone { PickedOnPhoneMark() }
                    if picks.response?.enabled == true {
                        Button(picks.isRefreshing ? "Refreshing…" : "Refresh") { Task { await picks.refresh() } }
                            .buttonStyle(.bordered)
                            .controlSize(.small)
                            .disabled(picks.isRefreshing)
                    }
                }
                if let response = picks.response, response.enabled { SecondaryText(subtitle(response)) }
            }
            .padding(.horizontal)
            pickContent
        }
    }

    private func subtitle(_ response: RecommendationsResponse) -> String {
        if picks.isRefreshing { return "Picking from your library… this takes about a minute." }
        guard let made = response.generatedAt else { return "Picked from what you rate highly and finish." }
        if picks.onPhone {
            return "Picked on this phone from your library · \(made.formatted(.relative(presentation: .named)))"
        }
        return "Picked by \(ServerPicksModel.modelName(response.provider)) · \(made.formatted(.relative(presentation: .named)))"
    }

    @ViewBuilder
    private var pickContent: some View {
        if let response = picks.response {
            Group {
                if !response.enabled {
                    SecondaryText("Recommendations are off: no AI provider is configured on the server.")
                } else if let error = response.lastError, !picks.isRefreshing {
                    SecondaryText(error + (response.recommendations.isEmpty ? "" : " Showing your last picks."))
                } else if response.recommendations.isEmpty {
                    if picks.isRefreshing {
                        ProgressView().frame(maxWidth: .infinity)
                    } else {
                        SecondaryText("No picks yet. Refresh to build your first set.")
                    }
                }
            }
            .padding(.horizontal)
            if response.enabled {
                ShelvedGrid(items: response.recommendations, columns: ShelfGrid.columns(for: sizeClass)) { pick in
                    Button { selected = pick } label: { RecommendationCover(pick: pick) }
                        .buttonStyle(CoverButtonStyle())
                        .accessibilityIdentifier("forYou.pick.\(pick.title)")
                }
            }
        } else if let error = picks.error {
            SecondaryText(error).padding(.horizontal)
        } else {
            ProgressView().frame(maxWidth: .infinity)
        }
    }
}

extension WatchKind {
    var label: String {
        switch self {
        case .any: "Either"
        case .movie: "Movies"
        case .show: "TV Shows"
        }
    }
}

extension WatchSource {
    var label: String {
        switch self {
        case .both: "Both"
        case .mine: "From my list"
        case .new: "Something new"
        }
    }
}

extension WatchPick {
    /// "Watching · season 2 of 4 · TV Show"
    func standing(status: ItemStatus?, now: Date = .now) -> String {
        guard itemId != nil else {
            return ["New to you", mediaType.singular, year].compactMap { $0 }.joined(separator: " · ")
        }
        var parts = [status?.label].compactMap { $0 }
        switch status {
        case .watching:
            if let currentSeason { parts.append("season \(currentSeason)" + (totalSeasons.map { " of \($0)" } ?? "")) }
        case .wantToWatch:
            if source == "new" {
                parts.append("just added")
            } else if let addedAt {
                parts.append("added \(TurntableModel.playedAgo(addedAt, now: now))")
            }
        case .watched, .completed:
            parts.append("a rewatch")
        default:
            break
        }
        parts.append(mediaType.singular)
        return parts.joined(separator: " · ")
    }
}

private struct RecommendationCover: View {
    let pick: Recommendation

    var body: some View {
        MediaCover(mediaType: pick.mediaType, imageURL: pick.imageURL, title: pick.title) {
            CoverCaption(title: pick.title) { Text(pick.mediaType.singular) }
        }
        .overlay(alignment: .topTrailing) {
            if let upcoming = pick.upcoming { CoverTag(text: upcoming.tag()) }
        }
        .contentShape(Rectangle())
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(pick.title)
        .accessibilityValue(pick.upcoming?.line() ?? pick.mediaType.singular)
    }
}

// MARK: - One pick

private struct RecommendationSheet: View {
    let model: ServerPicksModel
    let pick: Recommendation

    @Environment(\.dismiss) private var dismiss
    @State private var details: [String: JSONValue]?

    private var synopsis: String? {
        ServerPicksModel.synopsis(pick.metadata) ?? ServerPicksModel.synopsis(details)
    }

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(spacing: 20) {
                    PreviewHeader(mediaType: pick.mediaType, imageURL: pick.imageURL, title: pick.title,
                                  subtitle: pick.subtitle == pick.year ? nil : pick.subtitle,
                                  chips: [pick.year].compactMap { $0 })
                    VStack(alignment: .leading, spacing: 16) {
                        if !pick.reason.isEmpty { WhyCard(reason: pick.reason) }
                        if let upcoming = pick.upcoming {
                            Text(upcoming.line()).font(.subheadline).foregroundStyle(Theme.foreground)
                        }
                        actions
                        if pick.mediaType == .vinyl, let facts = ServerPicksModel.vinylFacts(details ?? pick.metadata) {
                            SecondaryText(facts)
                        }
                        if let synopsis { TextCard(title: "About", text: synopsis) }
                    }
                    .padding(.horizontal)
                }
                .padding(.bottom, 24)
            }
            .shelfBackground()
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("Done", systemImage: "xmark") { dismiss() }
                }
            }
        }
        .task {
            if pick.mediaType == .vinyl || synopsis == nil { details = await model.details(for: pick) }
        }
    }

    /// Each one closes the sheet; the notice on For You says how it went.
    private var actions: some View {
        VStack(spacing: 10) {
            Button {
                dismiss()
                Task { await model.add(pick) }
            } label: {
                Label("Add to Up Next", systemImage: "plus").frame(maxWidth: .infinity)
            }
            .buttonStyle(.borderedProminent)
            .foregroundStyle(Theme.onBrass)
            .accessibilityIdentifier("forYou.addPick")
            HStack(spacing: 10) {
                dismissButton(pick.mediaType.alreadyKnownLabel, kind: .seen)
                dismissButton("Not interested", kind: .notInterested)
            }
        }
        .controlSize(.large)
        .disabled(model.isAdding)
    }

    private func dismissButton(_ label: String, kind: FeedbackCreate.Kind) -> some View {
        Button {
            dismiss()
            Task { await model.dismiss(pick, as: kind) }
        } label: {
            Text(label)
                .lineLimit(1)
                .minimumScaleFactor(0.8)
                .frame(maxWidth: .infinity)
        }
        .buttonStyle(.bordered)
        .accessibilityIdentifier("forYou.\(kind.rawValue)")
    }
}
