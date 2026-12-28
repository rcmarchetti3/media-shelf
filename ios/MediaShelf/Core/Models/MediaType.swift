// MediaType.swift
// The seven media types the backend accepts. Mirrors frontend/src/lib/statuses.ts
// and the regex on CollectionItemCreate in backend/app/schemas/collection.py.

import SwiftUI

enum MediaType: String, Codable, CaseIterable, Identifiable, Sendable {
    case vinyl, movie, show, book, audiobook, documentary, game

    var id: String { rawValue }

    var label: String {
        switch self {
        case .vinyl: "Vinyl"
        case .movie: "Movies"
        case .show: "TV Shows"
        case .book: "Books"
        case .audiobook: "Audiobooks"
        case .documentary: "Documentaries"
        case .game: "Games"
        }
    }

    var singular: String {
        switch self {
        case .vinyl: "Record"
        case .movie: "Movie"
        case .show: "TV Show"
        case .book: "Book"
        case .audiobook: "Audiobook"
        case .documentary: "Documentary"
        case .game: "Game"
        }
    }

    /// SF Symbol. The brief says to use these, not the web icon set.
    var symbol: String {
        switch self {
        case .vinyl: "opticaldisc"
        case .movie: "film"
        case .show: "tv"
        case .book: "book"
        case .audiobook: "headphones"
        case .documentary: "video"
        case .game: "gamecontroller"
        }
    }

    /// Which /api/v1/search/{endpoint} serves this type. Several types share
    /// one upstream source, same as the web app's SearchPage.
    var searchEndpoint: String {
        switch self {
        case .vinyl: "vinyl"
        case .book, .audiobook: "books"
        case .movie, .documentary: "movies"
        case .show: "shows"
        case .game: "games"
        }
    }

    /// Which /api/v1/search/{type}/{id} knows this type's titles.
    var detailsEndpoint: String {
        switch self {
        case .audiobook: "book"
        case .documentary: "movie"
        default: rawValue
        }
    }

    /// What streaming services carry, so these sections get a Coming soon shelf.
    var hasUpcoming: Bool { isDownloadable }

    /// What Seerr can fetch.
    var isDownloadable: Bool {
        switch self {
        case .movie, .show, .documentary: true
        case .vinyl, .book, .audiobook, .game: false
        }
    }

    /// Plays in theaters, so it gets the "Saw it in theaters" mark. Same as
    /// canSeeInTheaters in statuses.ts.
    var playsInTheaters: Bool { self == .movie || self == .documentary }

    /// "Already …" for a suggestion you know.
    var alreadyKnownLabel: String {
        switch self {
        case .book, .audiobook: "Already read it"
        case .game: "Already played it"
        case .vinyl: "Already heard it"
        case .movie, .show, .documentary: "Already seen it"
        }
    }

    var statuses: [ItemStatus] {
        switch self {
        case .vinyl: [.owned, .wishlist, .lettingGo]
        case .book, .audiobook: [.reading, .completed, .wishlist, .dropped]
        case .movie, .documentary: [.watched, .wantToWatch]
        case .show: [.watching, .completed, .wantToWatch, .dropped]
        case .game: [.playing, .wantToPlay, .beat, .dropped]
        }
    }

    var defaultStatus: ItemStatus {
        switch self {
        case .vinyl: .owned
        case .book, .audiobook: .wishlist
        case .movie, .documentary, .show: .wantToWatch
        case .game: .wantToPlay
        }
    }

    /// The "don't have it yet" status, for adding a suggestion to Up Next.
    var wantStatus: ItemStatus {
        switch self {
        case .movie, .show, .documentary: .wantToWatch
        case .game: .wantToPlay
        case .vinyl, .book, .audiobook: .wishlist
        }
    }

    /// Cover art aspect ratio (width / height), matching the `.type-*`
    /// rules in index.css: sleeves and jewel cases are square, books are a
    /// trade paperback, movie cases are a little narrower,
    /// game cases are 3:4.
    var coverAspect: CGFloat {
        switch self {
        case .vinyl, .audiobook: 1
        case .book: 105 / 150
        case .movie, .show, .documentary: 92 / 136
        case .game: 3 / 4
        }
    }
}
