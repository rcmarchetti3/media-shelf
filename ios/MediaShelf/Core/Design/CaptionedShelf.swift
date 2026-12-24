// CaptionedShelf.swift
// One horizontal shelf with a short caption under each cover. Covers are
// bottom-aligned to a fixed height so the plank can sit at one known y
// across mixed aspect ratios. The plank stays put; only the covers scroll.

import SwiftUI

struct CaptionedShelf<Item: Identifiable, Cover: View>: View {
    let items: [Item]
    let coverWidth: CGFloat
    let caption: (Item) -> String
    @ViewBuilder let cover: (Item) -> Cover

    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @State private var isShown = false

    private var coverHeight: CGFloat { coverWidth / (92 / 136) }
    private let topInset: CGFloat = 12

    var body: some View {
        ScrollView(.horizontal, showsIndicators: false) {
            LazyHStack(alignment: .top, spacing: 14) {
                ForEach(Array(items.enumerated()), id: \.element.id) { index, item in
                    VStack(alignment: .leading, spacing: 10) {
                        cover(item)
                            .frame(width: coverWidth)
                            .frame(height: coverHeight, alignment: .bottom)
                            .padding(.bottom, ShelfPlank.totalHeight - 3)

                        Text(caption(item))
                            .font(.caption2)
                            .foregroundStyle(Theme.mutedForeground)
                            .lineLimit(3, reservesSpace: true)
                            .frame(width: coverWidth, alignment: .leading)
                    }
                    .opacity(isShown ? 1 : 0)
                    .offset(y: isShown || reduceMotion ? 0 : -36)
                    .animation(.spring(duration: 0.55, bounce: 0.35).delay(0.15 + Double(min(index, 6)) * 0.07),
                               value: isShown)
                }
            }
            .padding(.horizontal, 12)
            .padding(.top, topInset)
        }
        .scrollClipDisabled()
        .background(alignment: .top) {
            ShelfPlank()
                .offset(y: topInset + coverHeight - 3)
                .scaleEffect(x: isShown || reduceMotion ? 1 : 0.02, anchor: .leading)
                .opacity(isShown ? 1 : 0)
                .animation(.spring(duration: 0.5, bounce: 0.12), value: isShown)
        }
        .onAppear { isShown = true }
    }
}
