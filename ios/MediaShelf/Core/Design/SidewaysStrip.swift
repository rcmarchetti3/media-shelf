// SidewaysStrip.swift
// For rows that scroll sideways. They draw outside their bounds so shadows
// and glows aren't cropped, but on iPhone Duo the toolbar and tabs sit in a
// rail on the trailing side, and an unclipped row slides underneath them.
// This stops the row at its own edges, with a short fade.

import SwiftUI

extension View {
    /// Apply to a horizontal ScrollView. Leaves room above and below for
    /// shadows, glows, and records peeking out of their sleeves.
    func sidewaysStrip() -> some View {
        scrollClipDisabled()
            // A scroll view that touches the safe area's edge grows into it.
            .padding(.trailing, 1)
            .mask {
                HStack(spacing: 0) {
                    LinearGradient(colors: [.clear, .black], startPoint: .leading, endPoint: .trailing)
                        .frame(width: 10)
                    Color.black
                    LinearGradient(colors: [.black, .clear], startPoint: .leading, endPoint: .trailing)
                        .frame(width: 10)
                }
                .padding(.vertical, -40)
            }
    }
}
