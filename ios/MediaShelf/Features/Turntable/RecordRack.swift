// RecordRack.swift
// Your records on iPhone Duo's inner display, after the MD Vinyl app.
//
// RecordRack: open flat, the sleeves stand edge-on across the whole display
// with titles on their spines, parting in the middle. Folding squeezes them
// together. SleeveFlipper: half folded on a desk, one sleeve faces you and
// its neighbours turn away.
//
// Both turn and shift covers with visualEffect, which draws without laying
// anything out again, so scrolling stays smooth with a big collection.

import SwiftUI

// MARK: - Rack

struct RecordRack: View {
    let records: [TurntableRecord]
    let sleeve: CGFloat
    /// 1 is open flat; 0 is folded as far as the rack squeezes.
    let openness: Double
    /// The record to start at.
    let start: UUID?
    let isDisabled: Bool
    let onPlay: (UUID) -> Void
    let onOpen: (UUID) -> Void

    @State private var middle: UUID?
    /// Where you last left the rack. `middle` wanders while the slots resize.
    @State private var settled: UUID?

    var body: some View {
        let slot = RackGeometry.slot(sleeve: sleeve, openness: openness)
        VStack(spacing: -4) {
            ScrollViewReader { rack in
                ScrollView(.horizontal, showsIndicators: false) {
                    LazyHStack(spacing: 0) {
                        ForEach(records) { record in
                            Button { onPlay(record.id) } label: {
                                StandingSleeve(record: record, size: sleeve, slot: slot)
                            }
                            .buttonStyle(.plain)
                            .disabled(isDisabled)
                            .contextMenu {
                                Button("Playing this", systemImage: "opticaldisc") { onPlay(record.id) }
                                Button("Open", systemImage: "info.circle") { onOpen(record.id) }
                            }
                            .accessibilityLabel(record.spineText)
                            .accessibilityHint("Logs a play")
                            .accessibilityAction(named: "Open") { onOpen(record.id) }
                            .accessibilityIdentifier("turntable.rack.\(record.title)")
                        }
                    }
                    .scrollTargetLayout()
                    .frame(height: sleeve)
                }
                .scrollPosition(id: $middle, anchor: .center)
                .onScrollPhaseChange { old, new in
                    if new == .idle, old != .idle { settled = middle }
                }
                .onChange(of: slot) {
                    if let settled { rack.scrollTo(settled, anchor: .center) }
                }
                .sidewaysStrip()
            }
            .zIndex(1)
            ShelfPlank()
        }
        .onAppear {
            if middle == nil {
                middle = start
                settled = start
            }
        }
    }
}

/// The numbers behind the rack, apart from the view so they can be tested.
enum RackGeometry {
    static let spine: CGFloat = 15
    /// How much smaller a sleeve's far edge looks, roughly.
    private static let farEdge = 0.75

    static func slot(sleeve: CGFloat, openness: Double) -> CGFloat {
        let open = sleeve * 0.23, squeezed = spine + 7
        return max(squeezed, squeezed + (open - squeezed) * min(max(openness, 0), 1))
    }

    /// 0 when the phone is folded to a right angle, 1 when it's flat.
    static func openness(hingeDegrees: Double) -> Double {
        // In steps, so a slow fold doesn't lay the rack out for every hair.
        let share = min(max((hingeDegrees - 90) / 90, 0), 1)
        return (share * 40).rounded() / 40
    }

    /// Degrees a sleeve is turned, for a spot from -1 (left edge) to 1 (right
    /// edge). Edge-on in the middle, so its two faces swap out of sight.
    static func turn(at spot: Double, sleeve: CGFloat, slot: CGFloat) -> Double {
        let face = max(slot - spine - 3, 1)
        let outermost = acos(min(face / (sleeve * farEdge), 1)) * 180 / .pi
        let opening = min(abs(spot) * 3, 1)
        let turn = 90 - (90 - outermost) * opening
        return spot < 0 ? turn : -turn
    }

    /// The spine is on the outer side: left of centre on the left, and right
    /// of it on the right.
    static func spineOffset(at spot: Double, slot: CGFloat) -> CGFloat {
        min(max(0.5 + spot * 6, 0), 1) * (slot - spine)
    }

    /// Sleeves near the middle stand further back.
    static func scale(at spot: Double) -> CGFloat {
        0.84 + 0.16 * min(abs(spot), 1)
    }

    static func spot(of middle: CGFloat, in width: CGFloat) -> Double {
        guard width > 0 else { return 0 }
        return min(max((middle - width / 2) / (width / 2), -1), 1)
    }
}

/// One sleeve in the rack: its face turned nearly edge-on, and a flat spine.
private struct StandingSleeve: View {
    let record: TurntableRecord
    let size: CGFloat
    let slot: CGFloat

    nonisolated private static let ground = UnitPoint(x: 0.5, y: 0.9)

    var body: some View {
        // Copies, because visualEffect's closure runs off the main actor.
        let size = size, slot = slot
        Color.clear
            .frame(width: slot, height: size)
            .overlay(alignment: .leading) {
                SleeveArt(title: record.title, imageURL: record.imageURL, letterSize: size * 0.34)
                    .frame(width: size, height: size)
                    .overlay(Color.black.opacity(0.12))
                    .clipShape(RoundedRectangle(cornerRadius: 2))
                    .visualEffect { face, proxy in
                        let spot = Self.spot(proxy, slot: slot)
                        let spineX = RackGeometry.spineOffset(at: spot, slot: slot)
                        let onLeft = spot < 0
                        // Shrinks toward the middle of its slot, not of the sleeve.
                        let scale = RackGeometry.scale(at: spot)
                        let edge = onLeft ? spineX + RackGeometry.spine : spineX
                        return face
                            .rotation3DEffect(.degrees(RackGeometry.turn(at: spot, sleeve: size, slot: slot)),
                                              axis: (x: 0, y: 1, z: 0),
                                              anchor: onLeft ? .leading : .trailing, perspective: 0.35)
                            .scaleEffect(scale, anchor: UnitPoint(x: onLeft ? 0 : 1, y: Self.ground.y))
                            .offset(x: slot / 2 + (edge - slot / 2) * scale - (onLeft ? 0 : size))
                    }
            }
            .overlay(alignment: .leading) {
                spine
                    .visualEffect { spine, proxy in
                        let spot = Self.spot(proxy, slot: slot)
                        let scale = RackGeometry.scale(at: spot)
                        let x = RackGeometry.spineOffset(at: spot, slot: slot)
                        return spine
                            .scaleEffect(scale, anchor: UnitPoint(x: 0, y: Self.ground.y))
                            .offset(x: slot / 2 + (x - slot / 2) * scale)
                    }
            }
            .allowsHitTesting(false)
            .contentShape(Rectangle())
    }

    /// The face and the spine both start at the slot's leading edge, so either
    /// one's frame says where the slot is.
    nonisolated private static func spot(_ proxy: GeometryProxy, slot: CGFloat) -> Double {
        let frame = proxy.frame(in: .scrollView(axis: .horizontal))
        let width = proxy.bounds(of: .scrollView(axis: .horizontal))?.width ?? 0
        return RackGeometry.spot(of: frame.minX + slot / 2, in: width)
    }

    /// The edge of the cover carried round the corner, dark enough to read
    /// the title on whatever the art is.
    private var spine: some View {
        SleeveArt(title: "", imageURL: record.imageURL, letterSize: 1, alignment: .leading)
            .frame(width: RackGeometry.spine, height: size)
            .overlay(Theme.spineShade)
            .overlay {
                Text(record.spineText)
                    .font(.system(size: 10, weight: .semibold))
                    .foregroundStyle(Theme.coverTitle)
                    .lineLimit(1)
                    .frame(width: size - 16, alignment: .leading)
                    .rotationEffect(.degrees(-90))
                    .fixedSize()
                    .frame(width: RackGeometry.spine, height: size)
            }
            .overlay(alignment: .leading) { Theme.sheen.frame(width: 1) }
            .clipShape(RoundedRectangle(cornerRadius: 1))
    }
}

extension TurntableRecord {
    /// "Rumours · Fleetwood Mac". Many titles already start with the artist.
    var spineText: String {
        artist.isEmpty || title.hasPrefix(artist) ? title : "\(title) · \(artist)"
    }

    /// Filed by artist, whichever field the artist is in.
    var filedUnder: String {
        artist.isEmpty || title.hasPrefix(artist) ? title : "\(artist) \(title)"
    }
}

// MARK: - Flipper

struct SleeveFlipper: View {
    let records: [TurntableRecord]
    let sleeve: CGFloat
    let width: CGFloat
    @Binding var facing: UUID?
    let onOpen: (UUID) -> Void

    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    var body: some View {
        let sleeve = sleeve
        // Narrow enough that the second neighbours' slots are on screen, or the
        // lazy stack leaves them out even though they're drawn tucked in.
        let slot = min(sleeve * 0.78, width / 3 - 4)
        let front = records.firstIndex { $0.id == facing } ?? 0
        VStack(spacing: -4) {
            ScrollView(.horizontal, showsIndicators: false) {
                LazyHStack(spacing: 0) {
                    ForEach(Array(records.enumerated()), id: \.element.id) { index, record in
                        Button {
                            if record.id == facing {
                                onOpen(record.id)
                            } else {
                                withAnimation(reduceMotion ? nil : .snappy) { facing = record.id }
                            }
                        } label: {
                            SleeveArt(title: record.title, imageURL: record.imageURL, letterSize: sleeve * 0.34)
                                .frame(width: sleeve, height: sleeve)
                                .clipShape(RoundedRectangle(cornerRadius: 3))
                                .shadow(color: Theme.coverShadow, radius: 7, x: 3, y: 3)
                                .visualEffect { cover, proxy in
                                    let frame = proxy.frame(in: .scrollView(axis: .horizontal))
                                    let width = proxy.bounds(of: .scrollView(axis: .horizontal))?.width ?? 0
                                    let steps = (frame.midX - width / 2) / slot
                                    let near = min(max(steps, -1), 1)
                                    // Past the first neighbour they stack up close together.
                                    let tuck = max(abs(steps) - 1, 0) * sleeve * 0.42
                                    return cover
                                        // Anchored low, so the near edge stays on the plank.
                                        .rotation3DEffect(.degrees(-66 * near), axis: (x: 0, y: 1, z: 0),
                                                          anchor: UnitPoint(x: 0.5, y: 0.95), perspective: 0.4)
                                        .scaleEffect(1 - 0.16 * abs(near), anchor: .bottom)
                                        .offset(x: steps < 0 ? tuck : -tuck)
                                }
                                .frame(width: slot, height: sleeve)
                                .contentShape(Rectangle())
                        }
                        .buttonStyle(.plain)
                        .zIndex(Double(-abs(index - front)))
                        .accessibilityLabel(record.spineText)
                        .accessibilityHint(record.id == facing ? "Opens the record" : "Brings it to the front")
                        .accessibilityIdentifier("turntable.flip.\(record.title)")
                    }
                }
                .scrollTargetLayout()
                .frame(height: sleeve)
            }
            .contentMargins(.horizontal, max((width - slot) / 2, 0), for: .scrollContent)
            .scrollTargetBehavior(.viewAligned)
            .scrollPosition(id: $facing, anchor: .center)
            .scrollClipDisabled()
            .zIndex(1)
            ShelfPlank().padding(.horizontal, 24)
        }
        .sensoryFeedback(.selection, trigger: facing)
    }
}
