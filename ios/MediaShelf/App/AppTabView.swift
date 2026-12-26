// AppTabView.swift
// Home, Shelf, For You, Turntable, and Search. Replaces the Sidebar +
// AppLayout in frontend/src/components/layout/. Five is the most a tab bar
// shows before folding the rest into "More", so Settings opens from Home.
//
// iPhone Duo moves this tab bar to the side on the outer display. That's the
// system's job; nothing here knows about the hinge. Tab selection is owned
// by AppRouter so other screens (Home's plaques) can switch tabs.
//
// Search is a standard tab, not the `.search` role. The role's tab-bar
// search field never rendered on the Duo's side-mounted bar, so the Search
// screen shows its own field at the top instead (the HIG's "standard tab"
// style). Works the same on every iPhone.

import SwiftUI

struct AppTabView: View {
    @Environment(AppRouter.self) private var router
    @State private var downloads = DownloadsModel()
    @State private var kids = KidsModel()

    var body: some View {
        @Bindable var router = router
        TabView(selection: $router.tab) {
            Tab("Home", systemImage: "house", value: .home) {
                HomeView()
            }
            Tab("Shelf", systemImage: "books.vertical", value: .shelf) {
                ShelfView()
            }
            Tab("For You", systemImage: "sparkles", value: .forYou) {
                ForYouView()
            }
            Tab("Turntable", systemImage: "opticaldisc", value: .turntable) {
                TurntableView()
            }
            Tab("Search", systemImage: "magnifyingglass", value: .search) {
                SearchView()
            }
        }
        .environment(downloads)
        .environment(kids)
    }
}
