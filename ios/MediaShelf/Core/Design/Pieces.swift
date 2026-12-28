// Pieces.swift
// Small shared parts: section headings, quiet text, the text field, list
// thumbnails, and what's printed on the face of a cover.

import SwiftUI

struct SectionHeading: View {
    let text: String
    init(_ text: String) { self.text = text }

    var body: some View {
        Text(text)
            .font(Theme.heading(.title2, weight: .semibold))
            .foregroundStyle(Theme.foreground)
    }
}

struct SecondaryText: View {
    let text: String
    init(_ text: String) { self.text = text }

    var body: some View {
        Text(text)
            .font(.subheadline)
            .foregroundStyle(Theme.mutedForeground)
    }
}

/// A single-line field on a card-colored ground.
struct ShelfField: View {
    let prompt: String
    @Binding var text: String

    init(_ prompt: String, text: Binding<String>) {
        self.prompt = prompt
        _text = text
    }

    var body: some View {
        TextField(prompt, text: $text)
            .autocorrectionDisabled()
            .foregroundStyle(Theme.foreground)
            .padding(.horizontal, 12)
            .padding(.vertical, 10)
            .background(Theme.card, in: RoundedRectangle(cornerRadius: 8))
            .overlay(RoundedRectangle(cornerRadius: 8).strokeBorder(Theme.border, lineWidth: 1))
    }
}

/// Flat art for a list row, with the title's first letter when there's none.
struct CoverThumbnail: View {
    let url: URL?
    let title: String
    let width: CGFloat
    var aspect: CGFloat = 1

    var body: some View {
        RemoteImage(url: url) { phase in
            if case .success(let image) = phase {
                image.resizable().scaledToFill()
            } else {
                ZStack {
                    Theme.coverBackground
                    Text(title.prefix(1).uppercased())
                        .font(.system(size: width * 0.34, design: .serif).weight(.bold))
                        .foregroundStyle(Theme.coverPlaceholderText)
                }
            }
        }
        .frame(width: width, height: width / aspect)
        .clipShape(RoundedRectangle(cornerRadius: 2))
    }
}

/// Title and one line of detail over a dark fade, for the bottom of a cover.
/// The title gets two lines: records are "Artist - Album", and one line on a
/// small cover cut off the album.
struct CoverCaption<Detail: View>: View {
    let title: String
    @ViewBuilder let detail: Detail

    var body: some View {
        VStack(alignment: .leading, spacing: 1) {
            Text(title)
                .font(.caption2.weight(.semibold))
                .foregroundStyle(Theme.coverTitle)
                .lineLimit(2)
                .shadow(color: Theme.coverFade, radius: 2, y: 1)
            HStack(spacing: 3) { detail }
                .font(.system(size: 9))
                .foregroundStyle(Theme.coverDetail)
        }
        .lineLimit(1)
        .minimumScaleFactor(0.8)
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(.horizontal, 6)
        .padding(.bottom, 6)
        .padding(.top, 26)
        // Dark enough by the first line of a two-line title.
        .background(LinearGradient(
            stops: [.init(color: .clear, location: 0),
                    .init(color: Theme.coverFade.opacity(0.75), location: 0.4),
                    .init(color: Theme.coverFade, location: 1)],
            startPoint: .top, endPoint: .bottom))
    }
}

/// A small brass tag for the top corner of a cover, like a release date.
struct CoverTag: View {
    let text: String

    var body: some View {
        Text(text)
            .font(.system(size: 10, weight: .bold))
            .lineLimit(1)
            .foregroundStyle(Theme.onBrass)
            .padding(.horizontal, 6)
            .padding(.vertical, 3)
            .background(Theme.plaqueGradient, in: RoundedRectangle(cornerRadius: 3))
            .shadow(color: .black.opacity(0.4), radius: 2, y: 1)
            .padding(5)
    }
}

/// The top of a preview screen: a large cover on a plank, the title, and
/// chips for what it is.
struct PreviewHeader: View {
    let mediaType: MediaType
    let imageURL: URL?
    let title: String
    var subtitle: String?
    var chips: [String] = []

    var body: some View {
        VStack(spacing: 20) {
            MediaCover(mediaType: mediaType, imageURL: imageURL, title: title, cornerRadius: 4)
                .frame(maxWidth: 240)
                .padding(.horizontal, 32)
                .padding(.top, 24)
                .padding(.bottom, ShelfPlank.totalHeight - 3)
                .frame(maxWidth: .infinity)
                .background(alignment: .bottom) { ShelfPlank() }

            VStack(spacing: 8) {
                Text(title)
                    .font(Theme.heading(.title2))
                    .foregroundStyle(Theme.foreground)
                    .multilineTextAlignment(.center)
                    .accessibilityIdentifier("preview.title")
                if let subtitle, !subtitle.isEmpty {
                    Text(subtitle).foregroundStyle(Theme.mutedForeground)
                }
                HStack(spacing: 8) {
                    Chip(text: mediaType.singular, systemImage: mediaType.symbol)
                    ForEach(chips.filter { !$0.isEmpty }, id: \.self) { Chip(text: $0) }
                }
            }
            .padding(.horizontal)
        }
    }
}

/// A heading and body text on a card.
struct TextCard: View {
    let title: String
    let text: String

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(title)
                .font(Theme.heading(.headline, weight: .semibold))
                .foregroundStyle(Theme.foreground)
            SecondaryText(text)
        }
        .shelfCard()
    }
}

/// OpenStreetMap asks for this wherever its data shows.
struct OpenStreetMapCredit: View {
    var body: some View {
        HStack(spacing: 4) {
            Text("Theaters ©")
            if let url = URL(string: "https://www.openstreetmap.org/copyright") {
                Link("OpenStreetMap", destination: url).foregroundStyle(Theme.brass)
            }
        }
        .font(.caption)
        .foregroundStyle(Theme.mutedForeground)
    }
}

/// RAWG's free tier asks for a visible link wherever its data shows.
struct RawgCredit: View {
    var body: some View {
        HStack(spacing: 4) {
            Text("Game data from")
            if let url = URL(string: "https://rawg.io") {
                Link("RAWG", destination: url).foregroundStyle(Theme.brass)
            }
        }
        .font(.caption)
        .foregroundStyle(Theme.mutedForeground)
    }
}
