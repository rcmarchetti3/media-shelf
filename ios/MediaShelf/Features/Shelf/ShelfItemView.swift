// ShelfItemView.swift
// One cover on the shelf. Replaces frontend/src/components/ShelfItem.tsx.
//
// The cover is a MediaCover (per-type treatment plus status glow) with the
// web's `.item-info` caption on its face: title, status mark and type, and
// stars in brass over a dark gradient. The web only shows that on hover;
// there's no hover on a phone, so it's always on. A favorite heart sits in
// the top corner. The wooden shelf is drawn by ShelfRow, not here.

import SwiftUI

struct ShelfItemView: View {
    let item: CollectionItem
    /// Where an Up Next title's download stands, when that's known.
    var download: DownloadsModel.Entry? = nil

    var body: some View {
        MediaCover(mediaType: item.mediaType, imageURL: item.imageURL,
                   title: item.title, glow: item.itemStatus?.glow) {
            caption
        }
        .overlay(alignment: .topTrailing) {
            if item.isFavorite {
                Image(systemName: "heart.fill")
                    .font(.caption2)
                    .foregroundStyle(Theme.glowWishlist)
                    .shadow(color: .black.opacity(0.6), radius: 2)
                    .padding(5)
                    .accessibilityLabel("Favorite")
            }
        }
        .overlay(alignment: .topLeading) {
            if let download { DownloadBadge(download: download) }
        }
        .contentShape(Rectangle())
        .accessibilityElement(children: .combine)
    }

    private var caption: some View {
        CoverCaption(title: item.title) {
            if let status = item.itemStatus {
                Image(systemName: status.symbol)
                    .font(.system(size: 7, weight: .bold))
                    .foregroundStyle(status.tint)
                    .accessibilityLabel(status.label)
            }
            Text(item.mediaType.singular)
            if let rating = item.rating, rating > 0 {
                Text(String(repeating: "★", count: rating))
                    .foregroundStyle(Theme.brass)
                    .accessibilityLabel("\(rating) of 5 stars")
            }
        }
    }
}

/// Lifts the cover off the shelf while it's pressed, the way the web's
/// `.shelf-item:hover` raises and brightens it.
struct CoverButtonStyle: ButtonStyle {
    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .offset(y: configuration.isPressed ? -10 : 0)
            .brightness(configuration.isPressed ? 0.08 : 0)
            .animation(.spring(duration: 0.25, bounce: 0.4), value: configuration.isPressed)
    }
}

#if DEBUG
#Preview("Items") {
    HStack(alignment: .bottom, spacing: 12) {
        ForEach(PreviewData.items.prefix(3)) { ShelfItemView(item: $0) }
    }
    .padding()
    .background(Theme.background)
}
#endif
