// RootView.swift
// The auth gate. Replaces the ProtectedRoute logic in frontend/src/App.tsx.
//
// Links are caught here rather than in the tabs, so one that arrives while
// the app is launching or signed out waits in the router until there's a
// tab to handle it.

import SwiftUI
import WidgetKit

struct RootView: View {
    @Environment(AuthStore.self) private var auth
    @Environment(\.scenePhase) private var scenePhase
    @State private var router = AppRouter()

    var body: some View {
        content
            .environment(router)
            .onOpenURL { router.open($0) }
            // New picks made in the app reach the widget once you leave it.
            .onChange(of: scenePhase) { _, phase in
                if phase == .background { WidgetCenter.shared.reloadAllTimelines() }
            }
            #if DEBUG
            .task {
                if let link = MockServer.requestedLink { router.open(link) }
            }
            #endif
    }

    @ViewBuilder
    private var content: some View {
        switch auth.state {
        case .checking:
            ProgressView()
        case .signedOut:
            LoginView()
        case .signedIn:
            AppTabView()
        case .unreachable(let message):
            ContentUnavailableView {
                Label("Can't reach your server", systemImage: "wifi.slash")
            } description: {
                Text("\(ServerConfig.urlString)\n\(message)")
            } actions: {
                Button("Try again") { Task { await auth.retry() } }
                    .buttonStyle(.borderedProminent)
                    .foregroundStyle(Theme.onBrass)
                Button("Sign out or change server") { Task { await auth.signOut() } }
            }
            .shelfBackground()
        }
    }
}
