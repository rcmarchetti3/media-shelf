// ItemStatus.swift
// Status values stored on a collection item. The backend stores a free string,
// so unknown values decode as `.other`. Glow colors are the web's `.status-*`
// rules: done is green, in progress is blue, wishlist is magenta, dropped is
// red, owned is a faint brass.

import SwiftUI

enum ItemStatus: Hashable, Sendable {
    case owned, wishlist, reading, inProgress, completed, dropped
    case watched, wantToWatch, watching
    case playing, wantToPlay, beat, lettingGo
    case other(String)

    /// Every "don't have it yet" status. These items live on Up Next, not in
    /// the collection.
    static let wants: [ItemStatus] = [.wantToWatch, .wantToPlay, .wishlist]

    init(rawValue: String) {
        switch rawValue {
        case "owned": self = .owned
        case "wishlist": self = .wishlist
        case "reading": self = .reading
        case "in_progress": self = .inProgress
        case "completed": self = .completed
        case "dropped": self = .dropped
        case "watched": self = .watched
        case "want_to_watch": self = .wantToWatch
        case "watching": self = .watching
        case "playing": self = .playing
        case "want_to_play": self = .wantToPlay
        case "beat": self = .beat
        case "letting_go": self = .lettingGo
        default: self = .other(rawValue)
        }
    }

    var rawValue: String {
        switch self {
        case .owned: "owned"
        case .wishlist: "wishlist"
        case .reading: "reading"
        case .inProgress: "in_progress"
        case .completed: "completed"
        case .dropped: "dropped"
        case .watched: "watched"
        case .wantToWatch: "want_to_watch"
        case .watching: "watching"
        case .playing: "playing"
        case .wantToPlay: "want_to_play"
        case .beat: "beat"
        case .lettingGo: "letting_go"
        case .other(let s): s
        }
    }

    var label: String {
        switch self {
        case .owned: "Owned"
        case .wishlist: "Wishlist"
        case .reading: "Reading"
        case .inProgress: "In Progress"
        case .completed: "Completed"
        case .dropped: "Dropped"
        case .watched: "Watched"
        case .wantToWatch: "Want to Watch"
        case .watching: "Watching"
        case .playing: "Playing"
        case .wantToPlay: "Want to Play"
        case .beat: "Beat"
        case .lettingGo: "Letting go"
        case .other(let s): s.replacingOccurrences(of: "_", with: " ").capitalized
        }
    }

    var symbol: String {
        switch self {
        case .completed, .watched, .beat: "checkmark"
        case .reading, .watching, .playing, .inProgress: "play.fill"
        case .owned: "circle.fill"
        case .wishlist, .wantToWatch, .wantToPlay: "heart"
        case .dropped, .lettingGo: "xmark"
        case .other: "circle"
        }
    }

    /// The ring and glow around the cover. Nil means no glow (unknown status).
    var glow: Color? {
        switch self {
        case .completed, .watched, .beat: Theme.glowCompleted
        case .reading, .watching, .playing, .inProgress: Theme.glowInProgress
        case .wishlist, .wantToWatch, .wantToPlay: Theme.glowWishlist
        case .dropped, .lettingGo: Theme.glowDropped.opacity(0.8)
        case .owned: Theme.glowOwned.opacity(0.7)
        case .other: nil
        }
    }

    /// Color for labels and icons that talk about this status. The owned and
    /// dropped glows are too dark to read as text, so those get lighter ones.
    var tint: Color {
        switch self {
        case .owned: Theme.statusOwnedText
        case .dropped, .lettingGo: Theme.statusDroppedText
        default: glow ?? Theme.mutedForeground
        }
    }
}
