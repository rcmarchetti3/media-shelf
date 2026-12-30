// TurntableDeck.swift
// The bottom half of iPhone Duo when it stands half folded on a desk: a
// record on the platter and a tonearm. Dropping the needle on the record
// logs a play; lifting it stops the Tuneshine. The app plays no sound.

import SwiftUI

struct TurntableDeck: View {
    let record: TurntableRecord
    /// The needle is down on this record.
    let isPlaying: Bool
    let isDisabled: Bool
    let onDrop: () -> Void
    let onLift: () -> Void

    /// Where the arm is while a finger holds it.
    @State private var held: Double?

    var body: some View {
        GeometryReader { geo in
            let arm = Tonearm(deck: geo.size)
            ZStack(alignment: .topLeading) {
                platter(arm)
                    .position(arm.platter)
                tonearm(arm)
                if !isPlaying {
                    Text("Drag the needle onto the record")
                        .font(.caption)
                        .foregroundStyle(Theme.coverTitle)
                        .shadow(color: Theme.coverFade, radius: 2, y: 1)
                        .frame(maxWidth: .infinity)
                        .position(x: geo.size.width / 2, y: geo.size.height - 12)
                        .accessibilityHidden(true)
                }
            }
        }
        .background { surface.ignoresSafeArea() }
        .sensoryFeedback(.impact, trigger: isPlaying)
    }

    private func platter(_ arm: Tonearm) -> some View {
        ZStack {
            Circle()
                .fill(Theme.platterMat)
                .shadow(color: Theme.coverShadow, radius: 8, y: 5)
            // The strobe dots round the rim of a real platter.
            Canvas { ctx, size in
                let center = CGPoint(x: size.width / 2, y: size.height / 2)
                let radius = size.width / 2 - 4
                for step in 0..<72 {
                    let angle = Double(step) * .pi / 36
                    let dot = CGRect(x: center.x + cos(angle) * radius - 1, y: center.y + sin(angle) * radius - 1,
                                     width: 2, height: 2)
                    ctx.fill(Path(ellipseIn: dot), with: .color(Theme.parchment))
                }
            }
            VinylDisc(title: record.title, imageURL: record.imageURL, isSpinning: isPlaying && held == nil,
                      size: arm.radius * 2)
        }
        .frame(width: arm.radius * 2 + 16, height: arm.radius * 2 + 16)
        .accessibilityHidden(true)
    }

    /// The sleeve's own colors, blurred across the deck and darkened.
    private var surface: some View {
        ZStack {
            Theme.deckShade
            GeometryReader { geo in
                SleeveArt(title: "", imageURL: record.imageURL, letterSize: 1)
                    .frame(width: geo.size.width, height: geo.size.height)
                    .blur(radius: 50, opaque: true)
                    .saturation(1.2)
                    .opacity(0.7)
            }
            LinearGradient(colors: [Theme.deckShade.opacity(0.45), Theme.deckShade.opacity(0.15),
                                    Theme.deckShade.opacity(0.75)],
                           startPoint: .top, endPoint: .bottom)
        }
        .clipped()
        // The cover is taller than the deck. Clipping hides the rest, but it
        // would still take the touches meant for the half above.
        .allowsHitTesting(false)
        .accessibilityHidden(true)
        .animation(.easeInOut(duration: 0.4), value: record.id)
    }

    // MARK: Tonearm

    private func tonearm(_ arm: Tonearm) -> some View {
        let angle = held ?? (isPlaying ? arm.playing : arm.resting)
        return ZStack(alignment: .topLeading) {
            Circle().fill(Theme.vinylSpindle).frame(width: 44, height: 44).position(arm.pivot)
            Circle().fill(Theme.plaqueGradient).frame(width: 36, height: 36).position(arm.pivot)
            ArmShape(length: arm.length)
                .frame(width: 60, height: arm.length + 60)
                // The pivot sits 30 points in from the top and the left.
                .rotationEffect(.degrees(angle), anchor: UnitPoint(x: 0.5, y: 30 / (arm.length + 60)))
                .position(x: arm.pivot.x, y: arm.pivot.y - 30 + (arm.length + 60) / 2)
            Circle().fill(Theme.brassDark).frame(width: 14, height: 14).position(arm.pivot)

            // A target bigger than the head, for the finger.
            Circle()
                .fill(.clear)
                .frame(width: 72, height: 72)
                .contentShape(Circle())
                .gesture(drag(arm))
                .onTapGesture { toggle() }
                .accessibilityElement()
                .accessibilityLabel("Needle")
                .accessibilityValue(isPlaying ? "On the record" : "Lifted")
                .accessibilityHint(isPlaying ? "Lifts the needle" : "Drops the needle and logs a play")
                .accessibilityAddTraits(.isButton)
                .accessibilityAction { toggle() }
                .accessibilityIdentifier("turntable.needle")
                .position(arm.tip(at: angle))
        }
        .coordinateSpace(.named("deck"))
        .animation(held == nil ? .spring(duration: 0.5, bounce: 0.15) : nil, value: angle)
    }

    private func toggle() {
        guard !isDisabled else { return }
        if isPlaying { onLift() } else { onDrop() }
    }

    private func drag(_ arm: Tonearm) -> some Gesture {
        DragGesture(minimumDistance: 4, coordinateSpace: .named("deck"))
            .onChanged { held = arm.angle(toward: $0.location) }
            .onEnded { value in
                let angle = arm.angle(toward: value.location)
                held = nil
                guard !isDisabled else { return }
                if arm.isOverRecord(angle) {
                    if !isPlaying { onDrop() }
                } else if isPlaying {
                    onLift()
                }
            }
    }
}

/// Where the arm is and what it reaches, apart from the view so it can be
/// tested. Angles are degrees from straight down; more swings toward the record.
struct Tonearm: Equatable {
    let platter: CGPoint
    let radius: CGFloat
    let pivot: CGPoint
    let length: CGFloat
    /// On the outer grooves.
    let playing: Double
    let resting: Double

    init(deck: CGSize) {
        radius = max(min(deck.height * 0.41, deck.width * 0.27), 1)
        platter = CGPoint(x: deck.width * 0.43, y: deck.height * 0.47)
        pivot = CGPoint(x: deck.width * 0.83, y: deck.height * 0.17)
        let groove = CGPoint(x: platter.x + radius * 0.66, y: platter.y + radius * 0.26)
        length = hypot(pivot.x - groove.x, groove.y - pivot.y)
        playing = Self.degrees(from: pivot, to: groove)
        resting = 4
    }

    func tip(at angle: Double) -> CGPoint {
        let radians = angle * .pi / 180
        return CGPoint(x: pivot.x - length * sin(radians), y: pivot.y + length * cos(radians))
    }

    /// Follows the finger, but never off its rest or across the label.
    func angle(toward point: CGPoint) -> Double {
        min(max(Self.degrees(from: pivot, to: point), resting), playing + 12)
    }

    func isOverRecord(_ angle: Double) -> Bool {
        let tip = tip(at: angle)
        return hypot(tip.x - platter.x, tip.y - platter.y) <= radius
    }

    private static func degrees(from pivot: CGPoint, to point: CGPoint) -> Double {
        atan2(pivot.x - point.x, point.y - pivot.y) * 180 / .pi
    }
}

/// The arm hanging straight down from its pivot: counterweight, tube, head.
private struct ArmShape: View {
    let length: CGFloat

    var body: some View {
        ZStack(alignment: .topLeading) {
            RoundedRectangle(cornerRadius: 3)
                .fill(Theme.plaqueGradient)
                .frame(width: 12, height: 18)
                .position(x: 30, y: 11)
            Path { path in
                path.move(to: CGPoint(x: 30, y: 16))
                path.addLine(to: CGPoint(x: 30, y: 30 + length * 0.78))
                path.addLine(to: CGPoint(x: 26, y: 30 + length - 10))
            }
            .stroke(Theme.plaqueGradient, style: StrokeStyle(lineWidth: 4, lineCap: .round, lineJoin: .round))
            RoundedRectangle(cornerRadius: 2.5)
                .fill(Theme.vinylSpindle)
                .strokeBorder(Theme.brass, lineWidth: 1)
                .frame(width: 13, height: 24)
                .rotationEffect(.degrees(12))
                .position(x: 28, y: 30 + length - 4)
        }
        .shadow(color: Theme.coverShadow, radius: 3, x: 4, y: 5)
        .allowsHitTesting(false)
        .accessibilityHidden(true)
    }
}
