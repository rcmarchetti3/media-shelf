// RecordSearch.swift
// Type an artist or title, tap a match, and it's logged as playing.
// Replaces RecordSearch.tsx. Used by the Turntable tab and Home, which also
// share the record row and the notice with Undo below.

import SwiftUI

struct RecordSearch: View {
    let model: TurntableModel
    let prompt: String
    /// Prefix for the accessibility identifiers, like "turntable".
    let screen: String

    @State private var query = ""

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            ShelfField(prompt, text: $query)
                .accessibilityIdentifier("\(screen).search")

            let matches = model.matches(query)
            ForEach(matches) { record in
                Button {
                    query = ""
                    Task { await model.play(record.id) }
                } label: {
                    RecordRow(title: record.title, artist: record.artist, imageURL: record.imageURL)
                }
                .buttonStyle(.plain)
                .disabled(model.isLogging)
                .accessibilityHint("Logs a play")
                .accessibilityIdentifier("\(screen).match.\(record.title)")
            }
            if matches.isEmpty, !query.trimmingCharacters(in: .whitespaces).isEmpty {
                SecondaryText("No records match that.")
            }
        }
    }
}

struct RecordTitle: View {
    let title: String
    let artist: String

    var body: some View {
        VStack(alignment: .leading, spacing: 1) {
            Text(title).font(.subheadline.weight(.medium)).foregroundStyle(Theme.foreground)
            Text(artist).font(.caption).foregroundStyle(Theme.mutedForeground)
        }
        .lineLimit(1)
    }
}

struct RecordRow: View {
    let title: String
    let artist: String
    let imageURL: URL?

    var body: some View {
        HStack(spacing: 12) {
            CoverThumbnail(url: imageURL, title: title, width: 44)
            RecordTitle(title: title, artist: artist)
            Spacer(minLength: 0)
        }
        .contentShape(Rectangle())
        .accessibilityElement(children: .combine)
    }
}

/// The model's latest line, with Undo when there's something to take back.
struct TurntableNoticeBar: View {
    let model: TurntableModel
    let screen: String

    var body: some View {
        if let notice = model.notice {
            NoticeBar(id: notice.id, text: notice.text, screen: screen,
                      onUndo: undoAction(for: notice),
                      onDismiss: { model.dismiss(notice) })
        }
    }

    private func undoAction(for notice: TurntableModel.Notice) -> (@MainActor () async -> Void)? {
        guard notice.undo != nil else { return nil }
        return { await model.undo(notice) }
    }
}
