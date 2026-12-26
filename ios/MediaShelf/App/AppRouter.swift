// AppRouter.swift
// Cross-tab navigation and links from outside the app. Lives in the
// environment from RootView down so a screen in one tab can send the user
// to another, like the web's sidebar links from the dashboard into
// /collection?media_type=vinyl.
//
// Shelf requests carry a fresh id so tapping the same plaque twice still
// fires; the Shelf tab remembers which id it last handled. A spin is taken
// once and gone, because handling it twice would log two plays.

import Foundation
import Observation

@MainActor
@Observable
final class AppRouter {
    enum Tab: Hashable { case home, shelf, forYou, turntable, search }

    struct ShelfRequest: Equatable {
        let id = UUID()
        /// Nil means the whole collection.
        let mediaType: MediaType?
        var section: ShelfModel.Section = .collection
        /// Set to open one item instead of filtering the grid.
        var itemID: UUID? = nil
    }

    struct SearchRequest: Equatable {
        let id = UUID()
        let mediaType: MediaType
    }

    var tab: Tab = .home
    private(set) var searchRequest: SearchRequest?
    private(set) var shelfRequest: ShelfRequest?
    /// A record a link asked to log, until the Turntable tab takes it.
    private(set) var pendingSpin: UUID?

    /// Switch to the Shelf tab filtered to one media type (or everything).
    func showShelf(_ mediaType: MediaType?) {
        shelfRequest = ShelfRequest(mediaType: mediaType)
        tab = .shelf
    }

    /// Switch to the Shelf tab on Up Next, all types.
    func showUpNext() {
        shelfRequest = ShelfRequest(mediaType: nil, section: .upNext)
        tab = .shelf
    }

    /// Switch to the Search tab, looking for one media type.
    func showSearch(_ mediaType: MediaType) {
        searchRequest = SearchRequest(mediaType: mediaType)
        tab = .search
    }

    /// Hands over the pending spin, once.
    func takeSpin() -> UUID? {
        defer { pendingSpin = nil }
        return pendingSpin
    }

    // MARK: Links

    enum Link: Equatable {
        case turntable(spin: UUID?)
        case item(UUID)
    }

    func open(_ url: URL) {
        switch Self.link(from: url) {
        case .turntable(let spin):
            if let spin { pendingSpin = spin }
            tab = .turntable
        case .item(let id):
            shelfRequest = ShelfRequest(mediaType: nil, itemID: id)
            tab = .shelf
        case nil:
            break
        }
    }

    /// The web app's own addresses, so one link works in both places:
    /// /turntable, /turntable?spin=<record id>, /collection/<item id>.
    /// `mediashelf://turntable?spin=…` means the same thing.
    nonisolated static func link(from url: URL) -> Link? {
        guard let components = URLComponents(url: url, resolvingAgainstBaseURL: false) else { return nil }
        var parts = components.path.split(separator: "/").map(String.init)
        if components.scheme == "mediashelf", let host = components.host { parts.insert(host, at: 0) }

        switch (parts.first, parts.count) {
        case ("turntable", 1):
            let spin = components.queryItems?.first { $0.name == "spin" }?.value
            return .turntable(spin: spin.flatMap(UUID.init(uuidString:)))
        case ("collection", 2):
            return UUID(uuidString: parts[1]).map(Link.item)
        default:
            return nil
        }
    }
}
