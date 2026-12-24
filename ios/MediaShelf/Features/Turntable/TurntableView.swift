// TurntableView.swift
// The Turntable tab. Replaces frontend/src/pages/TurntablePage.tsx.
//
// What's on the platter, a search to log what you're putting on, picks for
// a mood, what you played lately, and what's gathering dust.
//
// Compact (outer display): one column, in the order you use it. Regular
// (inner display): two equal columns, so the gap between them sits near the
// fold, with the dust shelf running underneath.

import SwiftUI

struct TurntableView: View {
    @Environment(\.horizontalSizeClass) private var sizeClass
    @Environment(\.scenePhase) private var scenePhase
    @Environment(AppRouter.self) private var router
    @State private var model = TurntableModel()
    @State private var query = ""
    @State private var mood = ""

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 32) {
                    if model.isLoaded {
                        plaques
                        sections
                        dustShelf
                    }
                }
                .padding(.vertical)
            }
            .scrollDismissesKeyboard(.interactively)
            .shelfBackground()
            .navigationTitle("Turntable")
            .navigationBarTitleDisplayMode(.inline)
            .refreshable { await model.load() }
            .overlay { placeholder }
            .safeAreaInset(edge: .bottom) { noticeBar }
            .navigationDestination(for: UUID.self) { ItemDetailView(itemID: $0) }
        }
        .task {
            if !logPendingSpin() { await model.load() }
        }
        .onChange(of: router.pendingSpin) { logPendingSpin() }
        // The widget and the web log plays too, so catch up on return.
        .onChange(of: scenePhase) { old, new in
            if new == .active, old != .active, model.isLoaded { Task { await model.load() } }
        }
    }

    /// "Spin this" from the widget. Runs on its own so switching tabs can't
    /// cancel a play that's halfway to the server.
    @discardableResult
    private func logPendingSpin() -> Bool {
        guard let id = router.takeSpin() else { return false }
        Task {
            await model.play(id)
            // A play that didn't go through skips the reload.
            if !model.isLoaded { await model.load() }
        }
        return true
    }

    @ViewBuilder
    private var placeholder: some View {
        if !model.isLoaded {
            if let error = model.error {
                ContentUnavailableView("Couldn't load", systemImage: "wifi.slash", description: Text(error))
            } else {
                ProgressView()
            }
        }
    }

    @ViewBuilder
    private var sections: some View {
        if sizeClass == .regular {
            HStack(alignment: .top, spacing: 32) {
                VStack(alignment: .leading, spacing: 32) {
                    platter
                    recentlyPlayed
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                pickSection.frame(maxWidth: .infinity, alignment: .leading)
            }
            .padding(.horizontal)
        } else {
            VStack(alignment: .leading, spacing: 32) {
                platter
                pickSection
                recentlyPlayed
            }
            .padding(.horizontal)
        }
    }

    // MARK: Plaques

    private var plaques: some View {
        ScrollView(.horizontal, showsIndicators: false) {
            HStack(spacing: 8) {
                plaque("Spins this week", model.spinsThisWeek())
                plaque("Records", model.records.count)
                plaque("Never played", model.neverPlayed)
            }
            .padding(.horizontal)
        }
        .scrollClipDisabled()
    }

    private func plaque(_ label: String, _ value: Int) -> some View {
        HStack(spacing: 8) {
            Text(label.uppercased())
                .font(.caption2.weight(.semibold))
                .tracking(0.8)
            Text(value, format: .number)
                .font(.subheadline.weight(.bold).monospacedDigit())
                .contentTransition(.numericText())
        }
        .foregroundStyle(Theme.onBrass)
        .padding(.horizontal, 12)
        .padding(.vertical, 7)
        .background(Theme.plaqueGradient, in: RoundedRectangle(cornerRadius: 8))
        .overlay(RoundedRectangle(cornerRadius: 8).strokeBorder(Theme.plaqueBorder, lineWidth: 1))
        .accessibilityElement(children: .combine)
    }

    // MARK: On the platter

    private var platter: some View {
        VStack(alignment: .leading, spacing: 20) {
            if let hero = model.hero {
                HStack(spacing: 16) {
                    Platter(title: hero.title, imageURL: hero.imageURL,
                            isSpinning: model.tuneshine?.showing != nil, size: 112)
                    heroText(hero)
                    Spacer(minLength: 0)
                }
            } else {
                Text(model.records.isEmpty
                     ? "Add some vinyl to your collection and it'll show up here."
                     : "Nothing on the platter yet. Search below when you put a record on.")
                    .foregroundStyle(Theme.mutedForeground)
            }
            if !model.records.isEmpty { recordSearch }
        }
    }

    private func heroText(_ hero: TurntableModel.Hero) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(heroCaption.uppercased())
                .font(.caption2.weight(.semibold))
                .tracking(0.8)
                .foregroundStyle(Theme.brass)
                .accessibilityIdentifier("turntable.heroCaption")
            NavigationLink(value: hero.id) {
                Text(hero.title)
                    .font(Theme.heading(.title3))
                    .foregroundStyle(Theme.foreground)
                    .lineLimit(2)
                    .multilineTextAlignment(.leading)
            }
            .buttonStyle(.plain)
            .accessibilityIdentifier("turntable.hero")
            Text(hero.artist)
                .font(.subheadline)
                .foregroundStyle(Theme.mutedForeground)
                .lineLimit(1)
            if model.tuneshine?.showing != nil {
                Button("Stop") { Task { await model.stopTuneshine() } }
                    .buttonStyle(.bordered)
                    .controlSize(.small)
            } else if model.records.contains(where: { $0.id == hero.id }) {
                Button("Play it again") { log(hero.id) }
                    .buttonStyle(.bordered)
                    .controlSize(.small)
                    .disabled(model.isLogging)
            }
        }
    }

    private var heroCaption: String {
        if model.tuneshine?.showing != nil { return "Now spinning" }
        return "Last played " + (model.recent.first.map { TurntableModel.playedAgo($0.playedAt) } ?? "")
    }

    private func log(_ id: UUID) {
        Task { await model.play(id) }
    }

    private var recordSearch: some View {
        VStack(alignment: .leading, spacing: 10) {
            Text("Putting something on?")
                .font(.subheadline.weight(.medium))
                .foregroundStyle(Theme.foreground)
            field("Search your records…", text: $query)
                .accessibilityIdentifier("turntable.search")

            let matches = model.matches(query)
            ForEach(matches) { record in
                Button {
                    query = ""
                    log(record.id)
                } label: {
                    row(title: record.title, artist: record.artist, imageURL: record.imageURL)
                }
                .buttonStyle(.plain)
                .disabled(model.isLogging)
                .accessibilityHint("Logs a play")
                .accessibilityIdentifier("turntable.match.\(record.title)")
            }
            if matches.isEmpty, !query.trimmingCharacters(in: .whitespaces).isEmpty {
                Text("No records match that.")
                    .font(.subheadline)
                    .foregroundStyle(Theme.mutedForeground)
            }
        }
    }

    // MARK: What should I play?

    private var pickSection: some View {
        VStack(alignment: .leading, spacing: 14) {
            heading("What should I play?")
            HStack(spacing: 8) {
                field("mellow, rainy morning…", text: $mood)
                    .submitLabel(.go)
                    .onSubmit { ask(mood) }
                    .accessibilityLabel("Your mood")
                Button(model.isPicking ? "Picking…" : "Pick") { ask(mood) }
                    .buttonStyle(.borderedProminent)
                    .foregroundStyle(Theme.onBrass)
                    .accessibilityIdentifier("turntable.pick")
            }
            .disabled(model.isPicking)
            FlowLayout(spacing: 8) {
                ForEach(TurntableModel.moods, id: \.self) { m in
                    Button(m) {
                        mood = m
                        ask(m)
                    }
                    .buttonStyle(.bordered)
                    .buttonBorderShape(.capsule)
                    .controlSize(.small)
                }
            }
            .disabled(model.isPicking)

            if model.isPicking {
                HStack(spacing: 12) {
                    ProgressView()
                    secondary("Pulling records off your shelf… this can take up to a minute.")
                }
            } else if model.picks == nil {
                secondary("Leave it blank to be surprised.")
            }
            if let picks = model.picks {
                secondary(caption(for: picks))
                if let message = picks.message { secondary(message) }
                ForEach(picks.picks) { pickRow($0) }
            }
        }
    }

    private func ask(_ mood: String) {
        Task { await model.ask(mood) }
    }

    private func caption(for picks: SavedPicks) -> String {
        let when = picks.createdAt.map { TurntableModel.playedAgo($0) } ?? "earlier"
        return "Picked \(when) " + (picks.mood.isEmpty ? "to surprise you" : "for \(picks.mood)")
    }

    private func pickRow(_ pick: TurntablePick) -> some View {
        HStack(alignment: .top, spacing: 12) {
            NavigationLink(value: pick.id) {
                thumbnail(pick.item.imageURL, title: pick.item.title, size: 64)
            }
            .buttonStyle(.plain)
            .accessibilityLabel(pick.item.title)
            VStack(alignment: .leading, spacing: 6) {
                titleLine(pick.item.title, pick.item.artist)
                secondary(pick.reason ?? pick.item.lastPlayedAt.map {
                    "Last played \(TurntableModel.playedAgo($0))"
                } ?? "Never played")
                HStack(spacing: 8) {
                    Button("Playing this") { log(pick.id) }
                        .buttonStyle(.bordered)
                        .disabled(model.isLogging)
                        .accessibilityIdentifier("turntable.play.\(pick.item.title)")
                    Button("Don't suggest this") { Task { await model.letGo(pick) } }
                        .buttonStyle(.borderless)
                        .foregroundStyle(Theme.mutedForeground)
                        .accessibilityHint("Marks this record Letting go")
                }
                .controlSize(.small)
            }
        }
    }

    // MARK: Recently played

    private var recentlyPlayed: some View {
        VStack(alignment: .leading, spacing: 10) {
            heading("Recently played")
            if model.recent.isEmpty {
                secondary("Nothing logged yet.")
            }
            ForEach(model.recent.prefix(TurntableModel.recentShown)) { play in
                HStack(spacing: 8) {
                    NavigationLink(value: play.itemId) {
                        row(title: play.title, artist: play.artist, imageURL: play.imageURL)
                    }
                    .buttonStyle(.plain)
                    Text(TurntableModel.playedAgo(play.playedAt))
                        .font(.caption)
                        .foregroundStyle(Theme.mutedForeground)
                    Button("Remove \(play.title) from recently played", systemImage: "xmark") {
                        Task { await model.removePlay(play) }
                    }
                    .labelStyle(.iconOnly)
                    .font(.caption)
                    .foregroundStyle(Theme.mutedForeground)
                    .frame(minWidth: 44, minHeight: 44)
                }
            }
        }
    }

    // MARK: Gathering dust

    @ViewBuilder
    private var dustShelf: some View {
        let columns = ShelfGrid.columns(for: sizeClass)
        let dusty = Array(model.gatheringDust.prefix(columns * 2))
        if !dusty.isEmpty {
            VStack(alignment: .leading, spacing: 10) {
                VStack(alignment: .leading, spacing: 2) {
                    heading("Gathering dust")
                    secondary("Never played, or the longest since you did.")
                }
                .padding(.horizontal)
                ShelvedGrid(items: dusty, columns: columns) { record in
                    NavigationLink(value: record.id) {
                        MediaCover(mediaType: .vinyl, imageURL: record.imageURL, title: record.title)
                    }
                    .buttonStyle(CoverButtonStyle())
                    .accessibilityIdentifier("turntable.dust.\(record.title)")
                }
            }
        }
    }

    // MARK: Notice

    @ViewBuilder
    private var noticeBar: some View {
        if let notice = model.notice {
            HStack(spacing: 12) {
                Text(notice.text)
                    .font(.subheadline)
                    .foregroundStyle(Theme.foreground)
                    .lineLimit(2)
                    .accessibilityIdentifier("turntable.notice")
                Spacer(minLength: 0)
                if notice.undo != nil {
                    Button("Undo") { Task { await model.undo(notice) } }
                        .font(.subheadline.weight(.semibold))
                        .foregroundStyle(Theme.brass)
                        .accessibilityIdentifier("turntable.undo")
                }
            }
            .shelfCard()
            .padding(.horizontal)
            .padding(.bottom, 8)
            .transition(.move(edge: .bottom).combined(with: .opacity))
            .task(id: notice.id) {
                AccessibilityNotification.Announcement(notice.text).post()
                try? await Task.sleep(for: .seconds(10))
                if !Task.isCancelled { model.dismiss(notice) }
            }
        }
    }

    // MARK: Pieces

    private func heading(_ text: String) -> some View {
        Text(text)
            .font(Theme.heading(.title2, weight: .semibold))
            .foregroundStyle(Theme.foreground)
    }

    private func secondary(_ text: String) -> some View {
        Text(text)
            .font(.subheadline)
            .foregroundStyle(Theme.mutedForeground)
    }

    private func field(_ prompt: String, text: Binding<String>) -> some View {
        TextField(prompt, text: text)
            .autocorrectionDisabled()
            .foregroundStyle(Theme.foreground)
            .padding(.horizontal, 12)
            .padding(.vertical, 10)
            .background(Theme.card, in: RoundedRectangle(cornerRadius: 8))
            .overlay(RoundedRectangle(cornerRadius: 8).strokeBorder(Theme.border, lineWidth: 1))
    }

    private func titleLine(_ title: String, _ artist: String) -> some View {
        VStack(alignment: .leading, spacing: 1) {
            Text(title).font(.subheadline.weight(.medium)).foregroundStyle(Theme.foreground)
            Text(artist).font(.caption).foregroundStyle(Theme.mutedForeground)
        }
        .lineLimit(1)
    }

    private func row(title: String, artist: String, imageURL: URL?) -> some View {
        HStack(spacing: 12) {
            thumbnail(imageURL, title: title, size: 44)
            titleLine(title, artist)
            Spacer(minLength: 0)
        }
        .contentShape(Rectangle())
        .accessibilityElement(children: .combine)
    }

    private func thumbnail(_ url: URL?, title: String, size: CGFloat) -> some View {
        RemoteImage(url: url) { phase in
            if case .success(let image) = phase {
                image.resizable().scaledToFill()
            } else {
                ZStack {
                    Theme.coverBackground
                    Text(title.prefix(1).uppercased())
                        .font(.system(size: size * 0.34, design: .serif).weight(.bold))
                        .foregroundStyle(Theme.coverPlaceholderText)
                }
            }
        }
        .frame(width: size, height: size)
        .clipShape(RoundedRectangle(cornerRadius: 2))
    }
}
