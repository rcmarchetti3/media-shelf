// DownloadViews.swift
// A download's state on a cover, the card on the detail screen that asks for
// one, and the sheet that fixes a stuck one. Replaces DownloadButton.tsx and
// FixDialog.tsx. A cover is too small for a button on a phone, so the shelf
// only shows the state and the actions live one tap in.

import SwiftUI

extension DownloadState {
    var label: String? {
        switch self {
        case .requested: "Requested"
        case .downloading: "Downloading"
        case .stuck: "Stuck"
        case .available: "Available"
        case .elsewhere: "In main library"
        case .none, .unknown, .unavailable: nil
        }
    }

    var symbol: String {
        switch self {
        case .requested: "clock"
        case .stuck: "exclamationmark.triangle"
        case .available, .elsewhere: "checkmark"
        case .downloading, .none, .unknown, .unavailable: "arrow.down.circle"
        }
    }
}

extension DownloadsModel.Entry {
    /// The badge in words, for VoiceOver. Nil when there's no badge.
    var spokenState: String? {
        state == .downloading ? "Downloading, \(progress?.percent ?? 0) percent" : state.label
    }
}

struct DownloadBadge: View {
    let download: DownloadsModel.Entry

    var body: some View {
        if let label = download.state.label {
            Label(download.state == .downloading ? "\(download.progress?.percent ?? 0)%" : label,
                  systemImage: download.state.symbol)
                .labelStyle(.titleAndIcon)
                .font(.system(size: 9, weight: .semibold).monospacedDigit())
                .foregroundStyle(Theme.foreground)
                .lineLimit(1)
                .padding(.horizontal, 5)
                .padding(.vertical, 3)
                .background(Theme.card, in: RoundedRectangle(cornerRadius: 3))
                .overlay(RoundedRectangle(cornerRadius: 3)
                    .strokeBorder(download.state == .stuck ? Theme.glowDropped : Theme.border, lineWidth: 1))
                .padding(5)
                .accessibilityLabel(download.spokenState ?? label)
        }
    }
}

/// On an Up Next movie or show, for admins. Shows nothing until the server
/// says where it stands, and nothing at all without Seerr.
struct DownloadCard: View {
    let item: CollectionItem

    @Environment(DownloadsModel.self) private var model

    var body: some View {
        Group {
            if let entry = model.entries[item.id], entry.state != .unavailable {
                DownloadStatusCard(itemID: item.id, title: item.title, entry: entry,
                                   error: model.errors[item.id],
                                   isRequesting: model.requesting.contains(item.id),
                                   fixEnabled: model.fixEnabled,
                                   onRequest: { await model.request(item.id) },
                                   onRefresh: { await model.refresh([item.id]) })
            }
        }
        .task(id: item.id) { await model.watch([item.id]) }
    }
}

/// Where one download stands, with the button that moves it along.
struct DownloadStatusCard: View {
    let itemID: UUID
    let title: String
    let entry: DownloadsModel.Entry
    let error: String?
    let isRequesting: Bool
    let fixEnabled: Bool
    let onRequest: @MainActor () async -> Void
    let onRefresh: @MainActor () async -> Void

    @State private var isFixing = false

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack(spacing: 12) {
                status(entry)
                Spacer(minLength: 0)
                action(entry)
            }
            if entry.state == .downloading {
                ProgressView(value: Double(entry.progress?.percent ?? 0), total: 100).tint(Theme.brass)
            }
            if let error { SecondaryText(error) }
        }
        .shelfCard()
        .sheet(isPresented: $isFixing) {
            FixSheet(itemID: itemID, title: title) { Task { await onRefresh() } }
        }
    }

    private func status(_ entry: DownloadsModel.Entry) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            Label(entry.state.label ?? "Not downloaded yet", systemImage: entry.state.symbol)
                .font(.subheadline.weight(.semibold))
                .foregroundStyle(Theme.foreground)
                .accessibilityIdentifier("download.status")
            if let detail = detail(entry) {
                Text(detail).font(.caption).foregroundStyle(Theme.mutedForeground)
            }
        }
    }

    private func detail(_ entry: DownloadsModel.Entry) -> String? {
        switch entry.state {
        case .downloading:
            ["\(entry.progress?.percent ?? 0)%", DownloadsModel.describeTimeLeft(entry.progress?.timeleft)]
                .compactMap { $0 }.joined(separator: " · ")
        case .stuck:
            fixEnabled ? "The download stalled." : "The download stalled. Check Sonarr or Radarr."
        case .unknown:
            "Couldn't check with Seerr just now."
        case .elsewhere:
            "It wasn't downloaded again."
        case .none, .requested, .available, .unavailable:
            nil
        }
    }

    @ViewBuilder
    private func action(_ entry: DownloadsModel.Entry) -> some View {
        switch entry.state {
        case .none, .unknown:
            Button(isRequesting ? "Requesting…" : "Download") {
                Task { await onRequest() }
            }
            .buttonStyle(.borderedProminent)
            .foregroundStyle(Theme.onBrass)
            .disabled(isRequesting)
            .accessibilityIdentifier("download.request")
        case .stuck where fixEnabled:
            Button("Fix") { isFixing = true }
                .buttonStyle(.bordered)
                .accessibilityHint("Claude suggests steps. Nothing changes until you apply them.")
                .accessibilityIdentifier("download.fix")
        case .stuck, .requested, .downloading, .available, .elsewhere, .unavailable:
            EmptyView()
        }
    }
}

struct FixSheet: View {
    let title: String
    /// Steps ran, so the download is worth checking again.
    let onRan: @MainActor () -> Void

    @Environment(\.dismiss) private var dismiss
    @State private var model: FixModel

    init(itemID: UUID, title: String, onRan: @escaping @MainActor () -> Void) {
        self.title = title
        self.onRan = onRan
        _model = State(initialValue: FixModel(itemID: itemID))
    }

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 18) {
                    SecondaryText("Claude looks into the download and suggests steps. Nothing changes until you tap Apply.")
                    content
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding()
            }
            .shelfBackground()
            .navigationTitle("Fix \(title)")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("Close", systemImage: "xmark") { dismiss() }
                }
                if model.canApply {
                    ToolbarItem(placement: .confirmationAction) {
                        Button("Apply", systemImage: "checkmark") {
                            Task { await model.apply() }
                        }
                        .accessibilityIdentifier("fix.apply")
                    }
                }
            }
        }
        .task { await model.start() }
        .onDisappear { if model.didRun { onRan() } }
    }

    @ViewBuilder
    private var content: some View {
        if let job = model.job, job.status != .running {
            if let explanation = job.explanation { prose(explanation) }
            if job.status == .failed, let message = job.message { prose(message) }
            if !job.steps.isEmpty, !model.didRun { steps(job.steps) }
            ForEach(Array(job.results.enumerated()), id: \.offset) { _, result in outcome(result) }
            if job.status == .applying { working("Applying…") }
            if job.status == .applied { SecondaryText("Done. Sonarr or Radarr takes it from here.") }
            if let usd = job.usd, usd > 0 {
                Text("Claude cost about \(usd.formatted(.currency(code: "USD"))).")
                    .font(.caption)
                    .foregroundStyle(Theme.mutedForeground)
            }
        } else if model.error == nil {
            working("Claude is looking into it. This can take a minute.")
        }
        if let error = model.error { prose(error) }
        if model.error != nil || model.job?.status == .failed {
            Button("Try again") { Task { await model.start() } }
                .buttonStyle(.bordered)
        }
    }

    private func prose(_ text: String) -> some View {
        Text(text).font(.subheadline).foregroundStyle(Theme.foreground)
    }

    private func working(_ text: String) -> some View {
        HStack(spacing: 12) {
            ProgressView()
            SecondaryText(text)
        }
    }

    private func steps(_ steps: [FixJob.Step]) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            Text("If you apply this, MediaShelf will:")
                .font(Theme.heading(.headline, weight: .semibold))
                .foregroundStyle(Theme.foreground)
            ForEach(Array(steps.enumerated()), id: \.offset) { index, step in
                VStack(alignment: .leading, spacing: 2) {
                    prose("\(index + 1). \(step.description)")
                    if let note = step.note, !note.isEmpty {
                        Text("Claude: \(note)").font(.caption).foregroundStyle(Theme.mutedForeground)
                    }
                }
            }
        }
        .shelfCard()
    }

    private func outcome(_ result: FixJob.Outcome) -> some View {
        HStack(alignment: .firstTextBaseline, spacing: 10) {
            Image(systemName: result.ok ? "checkmark" : "xmark")
                .foregroundStyle(result.ok ? Theme.brass : Theme.foreground)
                .accessibilityLabel(result.ok ? "Done" : "Failed")
            VStack(alignment: .leading, spacing: 2) {
                prose(result.summary)
                if let detail = result.detail {
                    Text(detail).font(.caption).foregroundStyle(Theme.mutedForeground)
                }
            }
        }
    }
}
