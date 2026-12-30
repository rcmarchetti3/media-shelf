// TurntableView.swift
// The Turntable tab. Replaces frontend/src/pages/TurntablePage.tsx.
//
// What's on the platter, a search to log what you're putting on, picks for
// a mood, what you played lately, and what's gathering dust.
//
// Compact (outer display): one column, in the order you use it. Regular
// (inner display): two equal columns, so the gap between them sits near the
// fold, with the dust shelf running underneath. Above them, your records
// stand in a rack across the whole display.
//
// Half folded on a desk, the inner display becomes a turntable: covers to
// flip through on the upright half, with all of the above under them, and
// the deck on the half that lies flat.

import SwiftUI

struct TurntableView: View {
    @Environment(\.horizontalSizeClass) private var sizeClass
    @Environment(\.scenePhase) private var scenePhase
    @Environment(AppRouter.self) private var router
    @State private var model = TurntableModel()
    @State private var mood = ""

    /// Records opened from the rack, the flipper, or any link on the page.
    @State private var path: [UUID] = []
    /// The sleeve facing you when the phone stands half folded.
    @State private var facing: UUID?
    /// How far open the hinge is, for squeezing the rack.
    @State private var openness = 1.0
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    var body: some View {
        NavigationStack(path: $path) {
            content
                .scrollDismissesKeyboard(.interactively)
                .shelfBackground()
                .navigationTitle("Turntable")
                .navigationBarTitleDisplayMode(.inline)
                .refreshable { await model.load() }
                .overlay { placeholder }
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

    // MARK: Poses

    @ViewBuilder
    private var content: some View {
        if sizeClass == .regular {
            GeometryReader { geo in
                if let fold = deskFold(in: geo), !model.crate.isEmpty {
                    standing(fold: fold, width: geo.size.width)
                } else {
                    page(rackHeight: min(geo.size.height * 0.58, geo.size.width * 0.5, 270))
                }
            }
            .modifier(HingeOpenness(openness: $openness))
        } else {
            page(rackHeight: nil)
        }
    }

    /// The crease, when it runs across the screen and the phone is part folded:
    /// the pose where the bottom half lies on a desk.
    private func deskFold(in geo: GeometryProxy) -> CGRect? {
        guard #available(iOS 27.1, *),
              let fold = geo.reservedRegions(kind: .division).first?.frame,
              fold.width > fold.height, fold.minY > 0, fold.maxY < geo.size.height
        else { return nil }
        return fold
    }

    private func page(rackHeight: CGFloat?) -> some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 32) {
                if model.isLoaded {
                    if let rackHeight, !model.crate.isEmpty { rack(rackHeight) }
                    plaques
                    sections(twoColumns: sizeClass == .regular)
                    dustShelf
                }
            }
            .padding(.vertical)
        }
        .safeAreaInset(edge: .bottom) { TurntableNoticeBar(model: model, screen: "turntable") }
    }

    private func rack(_ height: CGFloat) -> some View {
        VStack(alignment: .leading, spacing: 14) {
            HStack {
                SectionHeading("Your records")
                Spacer()
                if let hero = model.hero { heroPill(hero) }
            }
            // The pill's height, so the rack doesn't jump when it appears.
            .frame(minHeight: 44)
            RecordRack(records: model.crate, sleeve: height, openness: reduceMotion ? 1 : openness,
                       start: model.hero?.id, isDisabled: model.isLogging,
                       onPlay: log, onOpen: { path.append($0) })
        }
        .padding(.horizontal)
    }

    /// What's on, up beside the rack. The full version is further down.
    private func heroPill(_ hero: TurntableModel.Hero) -> some View {
        NavigationLink(value: hero.id) {
            HStack(spacing: 10) {
                VinylDisc(title: hero.title, imageURL: hero.imageURL, isSpinning: model.isPlaying(hero.id), size: 34)
                VStack(alignment: .leading, spacing: 1) {
                    Text(heroCaption.uppercased())
                        .font(.system(size: 9, weight: .bold))
                        .tracking(0.6)
                        .foregroundStyle(Theme.brass)
                    Text(hero.title)
                        .font(.caption.weight(.semibold))
                        .foregroundStyle(Theme.foreground)
                }
                .lineLimit(1)
            }
            .padding(.leading, 5)
            .padding(.trailing, 14)
            .padding(.vertical, 5)
            .background(Theme.card, in: Capsule())
            .overlay(Capsule().strokeBorder(Theme.border, lineWidth: 1))
        }
        .buttonStyle(.plain)
        .frame(maxWidth: 260, alignment: .trailing)
        .accessibilityElement(children: .combine)
        .accessibilityIdentifier("turntable.pill")
    }

    private var facingRecord: TurntableRecord? {
        model.crate.first { $0.id == facing } ?? model.crate.first
    }

    private func standing(fold: CGRect, width: CGFloat) -> some View {
        VStack(spacing: 0) {
            ScrollView {
                VStack(alignment: .leading, spacing: 32) {
                    flipper(width: width, height: fold.minY)
                    plaques
                    sections(twoColumns: false)
                    dustShelf
                }
                .padding(.bottom)
            }
            .frame(height: fold.minY)
            .clipped()
            Color.clear.frame(height: fold.height)
            if let record = facingRecord {
                TurntableDeck(record: record, isPlaying: model.isPlaying(record.id), isDisabled: model.isLogging,
                              onDrop: { log(record.id) },
                              onLift: { Task { await model.liftNeedle() } })
            }
        }
        // Over the deck rather than under it, so the deck doesn't shrink.
        .overlay(alignment: .bottom) { TurntableNoticeBar(model: model, screen: "turntable") }
        .onAppear { if facing == nil { facing = model.hero?.id ?? model.crate.first?.id } }
        // A pick or a search result put on from the list comes to the front.
        .onChange(of: model.hero?.id) { _, id in
            guard let id else { return }
            withAnimation(reduceMotion ? nil : .snappy) { facing = id }
        }
    }

    private func flipper(width: CGFloat, height: CGFloat) -> some View {
        VStack(spacing: 12) {
            if let record = facingRecord {
                VStack(spacing: 1) {
                    Text(record.title).font(Theme.heading(.headline)).foregroundStyle(Theme.foreground)
                    if !record.artist.isEmpty, !record.title.hasPrefix(record.artist) {
                        Text(record.artist).font(.caption).foregroundStyle(Theme.mutedForeground)
                    }
                }
                .lineLimit(1)
                .padding(.horizontal)
                .accessibilityElement(children: .combine)
                .accessibilityIdentifier("turntable.facing")
            }
            // What's left of the half after the title and the plank.
            SleeveFlipper(records: model.crate, sleeve: max(min(height - 84, width * 0.5), 80), width: width,
                          facing: $facing, onOpen: { path.append($0) })
        }
        .padding(.top, 8)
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
    private func sections(twoColumns: Bool) -> some View {
        if twoColumns {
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
                BrassPlaque(label: "Spins this week", count: model.spinsThisWeek())
                BrassPlaque(label: "Records", count: model.records.count)
                BrassPlaque(label: "Never played", count: model.neverPlayed)
            }
            .padding(.horizontal)
        }
        .sidewaysStrip()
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
            RecordSearch(model: model, prompt: "Search your records…", screen: "turntable")
        }
    }

    // MARK: What should I play?

    private var pickSection: some View {
        VStack(alignment: .leading, spacing: 14) {
            SectionHeading("What should I play?")
            HStack(spacing: 8) {
                ShelfField("mellow, rainy morning…", text: $mood)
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
                    SecondaryText("Pulling records off your shelf… this can take up to a minute.")
                }
            } else if model.picks == nil {
                SecondaryText("Leave it blank to be surprised.")
            }
            if let picks = model.picks {
                PicksCaption(onPhone: picks.onPhone == true, when: picks.createdAt,
                             purpose: picks.mood.isEmpty ? "to surprise you" : "for \(picks.mood)")
                if let message = picks.message { SecondaryText(message) }
                ForEach(picks.picks) { pickRow($0) }
            }
        }
    }

    private func ask(_ mood: String) {
        Task { await model.ask(mood) }
    }

    private func pickRow(_ pick: TurntablePick) -> some View {
        HStack(alignment: .top, spacing: 12) {
            NavigationLink(value: pick.id) {
                CoverThumbnail(url: pick.item.imageURL, title: pick.item.title, width: 64)
            }
            .buttonStyle(.plain)
            .accessibilityLabel(pick.item.title)
            VStack(alignment: .leading, spacing: 6) {
                RecordTitle(title: pick.item.title, artist: pick.item.artist)
                SecondaryText(pick.reason ?? pick.item.lastPlayedAt.map {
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
            SectionHeading("Recently played")
            if model.recent.isEmpty {
                SecondaryText("Nothing logged yet.")
            }
            ForEach(model.recent.prefix(TurntableModel.recentShown)) { play in
                HStack(spacing: 8) {
                    NavigationLink(value: play.itemId) {
                        RecordRow(title: play.title, artist: play.artist, imageURL: play.imageURL)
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
                    SectionHeading("Gathering dust")
                    SecondaryText("Never played, or the longest since you did.")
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
}

/// Follows the hinge, so folding the phone squeezes the rack.
private struct HingeOpenness: ViewModifier {
    @Binding var openness: Double

    func body(content: Content) -> some View {
        if #available(iOS 27.1, *) {
            content.onHingeChange { _, new in
                let now = new.hinge.map { RackGeometry.openness(hingeDegrees: $0.angle.degrees) } ?? 1
                if now != openness { openness = now }
            }
        } else {
            content
        }
    }
}
