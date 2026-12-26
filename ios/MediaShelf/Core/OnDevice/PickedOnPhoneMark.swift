// PickedOnPhoneMark.swift
// The Apple Intelligence symbol, next to anything the phone's own model
// picked. Picks without it came from the server.

import SwiftUI

struct PickedOnPhoneMark: View {
    var label = "Picked on this phone with Apple Intelligence"

    var body: some View {
        Image(systemName: "apple.intelligence")
            .font(.subheadline)
            .foregroundStyle(Theme.brass)
            .accessibilityLabel(label)
    }
}

/// When and why a set of picks was made, and by what.
struct PicksCaption: View {
    let onPhone: Bool
    let when: Date?
    /// "for Mellow" or "to surprise you"
    let purpose: String

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: 6) {
            if onPhone { PickedOnPhoneMark().accessibilityHidden(true) }
            SecondaryText("Picked \(onPhone ? "on this phone" : "by your server") "
                          + "\(when.map { TurntableModel.playedAgo($0) } ?? "earlier") \(purpose)")
        }
        .accessibilityElement(children: .combine)
    }
}
