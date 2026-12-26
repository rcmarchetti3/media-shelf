// RecordCard.swift
// On a record you own: Playing this, how often you've played it, and its
// digital copy. Replaces that row of ItemDetailPage.tsx and DigitalCopyButton.tsx.

import SwiftUI

struct RecordCard: View {
    let item: CollectionItem
    let model: RecordModel
    /// Reloads the item after something here changed it.
    let onChange: @MainActor () async -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            // Beside each other when the line gets a readable width, stacked in
            // the inner display's narrow column.
            ViewThatFits(in: .horizontal) {
                HStack(spacing: 12) {
                    playButton
                    plays.frame(minWidth: 140, idealWidth: 140, maxWidth: .infinity, alignment: .leading)
                }
                VStack(alignment: .leading, spacing: 8) {
                    playButton
                    plays
                }
            }
            if let copy = model.copy { digitalCopy(copy) }
        }
        .shelfCard()
    }

    private var playButton: some View {
        Button("Playing this") { Task { await model.play(item, onChange: onChange) } }
            .buttonStyle(.borderedProminent)
            .foregroundStyle(Theme.onBrass)
            .fixedSize()
            .disabled(model.isLogging)
            .accessibilityIdentifier("detail.play")
    }

    private var plays: some View {
        Text(playsLine)
            .font(.subheadline)
            .foregroundStyle(Theme.mutedForeground)
            .accessibilityIdentifier("detail.plays")
    }

    private var playsLine: String {
        guard let count = item.playCount, count > 0, let last = item.lastPlayedAt else { return "Never played" }
        return "Last played \(TurntableModel.playedAgo(last)) · Played \(count) \(count == 1 ? "time" : "times")"
    }

    @ViewBuilder
    private func digitalCopy(_ state: DownloadState) -> some View {
        switch state {
        case .available:
            copyLabel("Digital copy in your music library", symbol: "checkmark")
        case .requested:
            copyLabel("Digital copy requested", symbol: "clock")
        case .downloading:
            VStack(alignment: .leading, spacing: 6) {
                copyLabel(downloadingLine, symbol: "arrow.down.circle")
                ProgressView(value: Double(model.copyProgress?.percent ?? 0), total: 100).tint(Theme.brass)
            }
        case .stuck:
            copyLabel("Digital copy stuck. Check Lidarr's queue.", symbol: "exclamationmark.triangle")
        case .none, .elsewhere, .unknown, .unavailable:
            Button(model.isMatching ? "Matching…" : "Get digital copy", systemImage: "arrow.down.circle") {
                Task { await model.requestCopy(of: item, onChange: onChange) }
            }
            .buttonStyle(.bordered)
            .lineLimit(1)
            .minimumScaleFactor(0.8)
            .disabled(model.isMatching)
            .accessibilityIdentifier("detail.digitalCopy")
        }
    }

    private var downloadingLine: String {
        ["Downloading \(model.copyProgress?.percent ?? 0)%", DownloadsModel.describeTimeLeft(model.copyProgress?.timeleft)]
            .compactMap { $0 }.joined(separator: " · ")
    }

    private func copyLabel(_ text: String, symbol: String) -> some View {
        Label(text, systemImage: symbol)
            .font(.subheadline)
            .foregroundStyle(Theme.foreground)
    }
}
