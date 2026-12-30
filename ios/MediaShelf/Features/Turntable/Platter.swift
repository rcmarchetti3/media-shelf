// Platter.swift
// The sleeve with its disc slid out, from `.np-stage` in index.css. The
// label is the cover art. The disc turns while the record is on the
// Tuneshine, and stays still with Reduce Motion on.

import SwiftUI

struct Platter: View {
    let title: String
    let imageURL: URL?
    let isSpinning: Bool
    let size: CGFloat

    var body: some View {
        ZStack(alignment: .topLeading) {
            VinylDisc(title: title, imageURL: imageURL, isSpinning: isSpinning, size: size * 0.92)
                .offset(x: size * 0.53, y: size * 0.04)

            SleeveArt(title: title, imageURL: imageURL, letterSize: size * 0.34)
                .frame(width: size, height: size)
                .clipShape(RoundedRectangle(cornerRadius: 2))
                .shadow(color: Theme.coverShadow, radius: 5, x: 3)
        }
        .frame(width: size * 1.45, height: size, alignment: .topLeading)
        .accessibilityHidden(true)
    }
}

/// A record seen from above, with the cover art as its label.
struct VinylDisc: View {
    let title: String
    let imageURL: URL?
    let isSpinning: Bool
    let size: CGFloat

    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    /// One turn every 1.8 seconds: 33⅓ rpm.
    private static let secondsPerTurn = 1.8

    var body: some View {
        TimelineView(.animation(paused: !isSpinning || reduceMotion)) { context in
            disc(angle: isSpinning && !reduceMotion ? Self.angle(at: context.date) : .zero)
        }
    }

    private static func angle(at date: Date) -> Angle {
        let turn = date.timeIntervalSinceReferenceDate.truncatingRemainder(dividingBy: secondsPerTurn)
        return .degrees(turn / secondsPerTurn * 360)
    }

    private func disc(angle: Angle) -> some View {
        let d = size
        return ZStack {
            Circle().fill(Theme.vinylGroove)
            Canvas { ctx, canvas in
                let center = CGPoint(x: canvas.width / 2, y: canvas.height / 2)
                for radius in stride(from: d * 0.2, to: d / 2, by: 3) {
                    let ring = Path(ellipseIn: CGRect(x: center.x - radius, y: center.y - radius,
                                                      width: radius * 2, height: radius * 2))
                    ctx.stroke(ring, with: .color(Theme.vinylGrooveLight), lineWidth: 1.5)
                }
            }
            Circle().strokeBorder(Theme.vinylRim, lineWidth: 1)

            // The label is what shows the turning; the sheen stays put.
            SleeveArt(title: title, imageURL: imageURL, letterSize: d * 0.16)
                .frame(width: d * 0.38, height: d * 0.38)
                .background(Theme.vinylLabel)
                .clipShape(Circle())
                .overlay(Circle().strokeBorder(Theme.vinylSpindle, lineWidth: 2))
                .rotationEffect(angle)
            Circle().fill(Theme.vinylSpindle).frame(width: d * 0.04)
            Circle().fill(AngularGradient(
                stops: [
                    .init(color: .clear, location: 0.15), .init(color: Theme.sheen, location: 0.22),
                    .init(color: .clear, location: 0.30), .init(color: .clear, location: 0.65),
                    .init(color: Theme.sheen, location: 0.72), .init(color: .clear, location: 0.80),
                ],
                center: .center, angle: .degrees(-60)))
        }
        .frame(width: d, height: d)
        .shadow(color: .oklch(0.10, 0.01, 50, alpha: 0.55), radius: 6, x: 2, y: 4)
    }
}

/// The cover, cropped to fill whatever frame it's given, or the title's first
/// letter when there's none.
struct SleeveArt: View {
    let title: String
    let imageURL: URL?
    let letterSize: CGFloat
    var alignment: Alignment = .center

    var body: some View {
        RemoteImage(url: imageURL) { phase in
            if case .success(let image) = phase {
                // An overlay, so a cover that isn't square can't widen the frame.
                Color.clear.overlay(alignment: alignment) { image.resizable().scaledToFill() }
            } else {
                ZStack {
                    Theme.coverBackground
                    Text(title.prefix(1).uppercased())
                        .font(.system(size: letterSize, design: .serif).weight(.bold))
                        .foregroundStyle(Theme.coverPlaceholderText)
                }
            }
        }
    }
}

#Preview("Platter") {
    VStack(spacing: 32) {
        Platter(title: "Kind of Blue", imageURL: nil, isSpinning: true, size: 112)
        Platter(title: "Rumours", imageURL: nil, isSpinning: false, size: 168)
    }
    .padding(40)
    .background(Theme.background)
}
