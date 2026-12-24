// Notices.swift
// One line at the bottom of a screen, with Undo when there's something to
// take back. Stands in for the web's toasts.

import Observation
import SwiftUI

struct Notice: Identifiable {
    let id = UUID()
    let text: String
    var undo: (@MainActor () async -> Void)? = nil
}

/// The notice a screen is showing. Models on one screen share it, so a new
/// line always replaces the old one.
@MainActor
@Observable
final class Notices {
    private(set) var current: Notice?

    func say(_ text: String, undo: (@MainActor () async -> Void)? = nil) {
        current = Notice(text: text, undo: undo)
    }

    func dismiss(_ id: UUID) {
        if current?.id == id { current = nil }
    }

    func undoCurrent() async {
        guard let undo = current?.undo else { return }
        current = nil
        await undo()
    }
}

struct NoticeBar: View {
    let id: UUID
    let text: String
    /// Prefix for the accessibility identifiers, like "turntable".
    let screen: String
    /// Nil when there's nothing to take back.
    var onUndo: (@MainActor () async -> Void)?
    let onDismiss: @MainActor () -> Void

    var body: some View {
        HStack(spacing: 12) {
            Text(text)
                .font(.subheadline)
                .foregroundStyle(Theme.foreground)
                .lineLimit(3)
                .accessibilityIdentifier("\(screen).notice")
            Spacer(minLength: 0)
            if let onUndo {
                Button("Undo") { Task { await onUndo() } }
                    .font(.subheadline.weight(.semibold))
                    .foregroundStyle(Theme.brass)
                    .accessibilityIdentifier("\(screen).undo")
            }
        }
        .shelfCard()
        .padding(.horizontal)
        .padding(.bottom, 8)
        .transition(.move(edge: .bottom).combined(with: .opacity))
        .task(id: id) {
            AccessibilityNotification.Announcement(text).post()
            try? await Task.sleep(for: .seconds(10))
            if !Task.isCancelled { onDismiss() }
        }
    }
}

extension View {
    /// Shows a screen's notices along its bottom edge.
    func noticeBar(_ notices: Notices, screen: String) -> some View {
        safeAreaInset(edge: .bottom) {
            if let notice = notices.current {
                NoticeBar(id: notice.id, text: notice.text, screen: screen,
                          onUndo: notice.undo == nil ? nil : { await notices.undoCurrent() },
                          onDismiss: { notices.dismiss(notice.id) })
            }
        }
    }
}
