// BrassPlaque.swift
// A small brass nameplate showing one count (`.stat-plaque` on the web, the
// design system's StatPlaque): icon, label, and number on one line.

import SwiftUI

struct BrassPlaque: View {
    let label: String
    let count: Int
    var symbol: String? = nil

    var body: some View {
        HStack(spacing: 8) {
            if let symbol {
                Image(systemName: symbol)
                    .font(.footnote)
                    .foregroundStyle(Theme.onBrass.opacity(0.6))
            }
            Text(label.uppercased())
                .font(.caption.weight(.semibold))
                .tracking(0.6)
                .foregroundStyle(Theme.onBrass.opacity(0.7))
            Text(count, format: .number)
                .font(.subheadline.weight(.bold).monospacedDigit())
                .foregroundStyle(Theme.onBrass)
                .contentTransition(.numericText())
        }
        .lineLimit(1)
        .fixedSize()
        .padding(.horizontal, 12)
        .padding(.vertical, 7)
        .background(Theme.plaqueGradient, in: shape)
        .overlay {
            // Bevel: light along the top, dark along the bottom.
            shape.inset(by: 1).strokeBorder(Theme.plaqueBevel, lineWidth: 1)
        }
        .overlay(shape.strokeBorder(Theme.plaqueBorder, lineWidth: 1))
        .shadow(color: Theme.plaqueShadow, radius: 4, y: 2)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("\(label): \(count)")
    }

    private var shape: RoundedRectangle { RoundedRectangle(cornerRadius: 8) }
}

/// Presses a brass plaque into the wall: a touch smaller and dimmer.
struct PlaqueButtonStyle: ButtonStyle {
    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .scaleEffect(configuration.isPressed ? 0.97 : 1)
            .brightness(configuration.isPressed ? -0.06 : 0)
            .animation(.spring(duration: 0.2, bounce: 0.3), value: configuration.isPressed)
    }
}

#if DEBUG
#Preview("Plaques") {
    HStack {
        BrassPlaque(label: "Vinyl", count: 136, symbol: "opticaldisc")
        BrassPlaque(label: "Never played", count: 12)
    }
    .padding()
    .background(Theme.background)
}
#endif
