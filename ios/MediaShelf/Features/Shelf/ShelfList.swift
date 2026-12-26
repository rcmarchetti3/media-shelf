// ShelfList.swift
// The shelf as plain rows, for scanning titles instead of covers. Replaces
// the list view in CollectionPage.tsx.

import SwiftUI

struct ShelfList: View {
    let items: [CollectionItem]
    var onSelect: @MainActor (CollectionItem) -> Void
    var onReachEnd: @MainActor (CollectionItem) -> Void = { _ in }
    var downloads: [UUID: DownloadsModel.Entry] = [:]

    var body: some View {
        LazyVStack(spacing: 0) {
            ForEach(items) { item in
                Button { onSelect(item) } label: { ShelfListRow(item: item, download: downloads[item.id]) }
                    .buttonStyle(.plain)
                    .accessibilityIdentifier("shelf.item.\(item.title)")
                    .onAppear { onReachEnd(item) }
                Rectangle().fill(Theme.border.opacity(0.6)).frame(height: 1)
            }
        }
        .padding(.horizontal)
    }
}

private struct ShelfListRow: View {
    let item: CollectionItem
    let download: DownloadsModel.Entry?

    var body: some View {
        HStack(spacing: 12) {
            CoverThumbnail(url: item.imageURL, title: item.title, width: 40)
            VStack(alignment: .leading, spacing: 2) {
                HStack(spacing: 5) {
                    Text(item.title)
                        .font(.subheadline.weight(.medium))
                        .foregroundStyle(Theme.foreground)
                        .lineLimit(1)
                    if item.isFavorite {
                        Image(systemName: "heart.fill")
                            .font(.caption2)
                            .foregroundStyle(Theme.brass)
                            .accessibilityLabel("Favorite")
                    }
                }
                Text(detail)
                    .font(.caption)
                    .foregroundStyle(Theme.mutedForeground)
                    .lineLimit(1)
            }
            Spacer(minLength: 0)
            VStack(alignment: .trailing, spacing: 2) {
                if let status = item.itemStatus {
                    Label(status.label, systemImage: status.symbol)
                        .font(.caption)
                        .foregroundStyle(Theme.mutedForeground)
                }
                if let rating = item.rating, rating > 0 {
                    Text(String(repeating: "★", count: rating))
                        .font(.caption)
                        .foregroundStyle(Theme.brass)
                        .accessibilityLabel("\(rating) of 5 stars")
                }
            }
            .lineLimit(1)
            .fixedSize()
            if let download { DownloadBadge(download: download) }
        }
        .padding(.vertical, 8)
        .contentShape(Rectangle())
        .accessibilityElement(children: .combine)
    }

    private var detail: String {
        [item.mediaType.singular, item.metaLine].compactMap { $0 }.joined(separator: " · ")
    }
}
