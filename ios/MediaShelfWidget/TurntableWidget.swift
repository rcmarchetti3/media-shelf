// TurntableWidget.swift
// The Home Screen widget: the Turntable's last picks, standing on a shelf.
// Tapping a record opens its page in the app, "Spin this" opens the
// Turntable and logs the play, and anywhere else opens the Turntable.
//
//   small   the first pick; the whole widget opens it
//   medium  the first pick, why, and Spin this
//   large   all three picks

import AppIntents
import SwiftUI
import WidgetKit

@main
struct TurntableWidget: Widget {
    var body: some WidgetConfiguration {
        AppIntentConfiguration(kind: "Turntable", intent: TurntableWidgetIntent.self, provider: TurntableProvider()) { entry in
            TurntableWidgetView(entry: entry)
                .containerBackground(for: .widget) {
                    ZStack {
                        Theme.background
                        WoodGrain()
                    }
                    .environment(\.colorScheme, .dark)
                }
                // Always walnut, like the app.
                .environment(\.colorScheme, .dark)
        }
        .configurationDisplayName("Turntable")
        .description("Records to put on, from your own shelf.")
        .supportedFamilies([.systemSmall, .systemMedium, .systemLarge])
    }
}

struct TurntableWidgetView: View {
    @Environment(\.widgetFamily) private var family
    let entry: TurntableEntry

    var body: some View {
        content
            .foregroundStyle(Theme.foreground)
            .widgetURL(family == .systemSmall ? entry.picks.first?.itemLink ?? WidgetLinks.turntable : WidgetLinks.turntable)
    }

    @ViewBuilder
    private var content: some View {
        if entry.isPlaceholder {
            small(WidgetPick(id: UUID(), title: "Record title", artist: "Artist", imageUrl: nil, reason: nil))
                .redacted(reason: .placeholder)
        } else if let first = entry.picks.first {
            switch family {
            case .systemSmall: small(first)
            case .systemMedium: medium(first)
            default: large
            }
        } else {
            empty
        }
    }

    // MARK: Sizes

    private func small(_ pick: WidgetPick) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            Shelf(picks: [pick], covers: entry.covers, linksCovers: false)
            names(pick)
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .leading)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("Turntable pick: \(pick.title), \(pick.artist)")
    }

    private func medium(_ pick: WidgetPick) -> some View {
        HStack(spacing: 14) {
            Shelf(picks: [pick], covers: entry.covers)
                .aspectRatio(0.92, contentMode: .fit)
            VStack(alignment: .leading, spacing: 4) {
                names(pick)
                if let reason = pick.reason, !reason.isEmpty {
                    Text(reason)
                        .font(.caption)
                        .foregroundStyle(Theme.parchment)
                        .lineLimit(2)
                }
                Spacer(minLength: 0)
                HStack(spacing: 8) {
                    SpinLink(pick: pick)
                    Spacer(minLength: 0)
                    NewPicksButton(mood: entry.mood)
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
    }

    private var large: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack {
                Text("Turntable")
                    .font(Theme.heading(.headline))
                Spacer()
                NewPicksButton(mood: entry.mood)
            }
            Shelf(picks: entry.picks, covers: entry.covers)
            ForEach(entry.picks) { pick in
                HStack(spacing: 10) {
                    Link(destination: pick.itemLink) {
                        VStack(alignment: .leading, spacing: 1) {
                            names(pick)
                            if let reason = pick.reason, !reason.isEmpty {
                                Text(reason)
                                    .font(.caption2)
                                    .foregroundStyle(Theme.parchment)
                                    .lineLimit(1)
                            }
                        }
                        .frame(maxWidth: .infinity, alignment: .leading)
                    }
                    SpinLink(pick: pick)
                }
            }
        }
        .frame(maxHeight: .infinity, alignment: .top)
    }

    private var empty: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(entry.isUnreachable ? "Can't reach your shelf" : "No picks yet")
                .font(Theme.heading(.headline))
            Text(entry.isUnreachable ? "It'll try again in a few minutes." : "Open the Turntable to ask for some.")
                .font(.caption)
                .foregroundStyle(Theme.parchment)
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .leading)
    }

    private func names(_ pick: WidgetPick) -> some View {
        VStack(alignment: .leading, spacing: 1) {
            Text(pick.title)
                .font(Theme.heading(.subheadline, weight: .semibold))
                .lineLimit(1)
            if !pick.artist.isEmpty {
                Text(pick.artist)
                    .font(.caption)
                    .foregroundStyle(Theme.parchment)
                    .lineLimit(1)
            }
        }
    }
}

// MARK: - Pieces

/// Sleeves standing on a thin plank. Takes whatever height is left.
private struct Shelf: View {
    let picks: [WidgetPick]
    let covers: [UUID: Data]
    var linksCovers = true

    var body: some View {
        VStack(spacing: 0) {
            HStack(alignment: .bottom, spacing: 12) {
                ForEach(picks) { pick in
                    if linksCovers {
                        Link(destination: pick.itemLink) { sleeve(pick) }
                            .accessibilityLabel("Open \(pick.title)")
                    } else {
                        sleeve(pick)
                    }
                }
            }
            .padding(.horizontal, 6)
            .frame(maxWidth: .infinity)
            RoundedRectangle(cornerRadius: 2)
                .fill(Theme.plankGradient)
                .frame(height: 7)
        }
    }

    private func sleeve(_ pick: WidgetPick) -> some View {
        Color.clear
            .aspectRatio(1, contentMode: .fit)
            .overlay {
                if let data = covers[pick.id], let image = UIImage(data: data) {
                    Image(uiImage: image)
                        .resizable()
                        // Real artwork, so it keeps its colors on a tinted Home Screen.
                        .widgetAccentedRenderingMode(.fullColor)
                        .scaledToFill()
                } else {
                    ZStack {
                        Theme.coverBackground
                        Text(pick.title.prefix(1).uppercased())
                            .font(Theme.heading(.title))
                            .foregroundStyle(Theme.coverDetail)
                    }
                }
            }
            .clipShape(RoundedRectangle(cornerRadius: 2))
            .shadow(color: Theme.coverShadow, radius: 4, x: 2)
    }
}

private struct SpinLink: View {
    @Environment(\.widgetRenderingMode) private var renderingMode
    let pick: WidgetPick

    var body: some View {
        // On a tinted Home Screen every color becomes one, so brass with dark
        // text would be a blank pill. A faint fill keeps the words readable.
        let isFullColor = renderingMode == .fullColor
        Link(destination: pick.spinLink) {
            Text("Spin this")
                .font(.caption.weight(.semibold))
                .fixedSize()
                .foregroundStyle(isFullColor ? Theme.onBrass : Theme.foreground)
                .padding(.horizontal, 12)
                .frame(minHeight: 32)
                .background(isFullColor ? Theme.brass : Theme.foreground.opacity(0.2), in: Capsule())
        }
        .accessibilityLabel("Spin \(pick.title)")
    }
}

private struct NewPicksButton: View {
    let mood: Mood

    var body: some View {
        Button(intent: NewPicksIntent(mood: mood)) {
            Image(systemName: "arrow.clockwise")
                .font(.footnote.weight(.semibold))
                .foregroundStyle(Theme.brass)
                .frame(width: 32, height: 32)
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel("New picks")
    }
}
