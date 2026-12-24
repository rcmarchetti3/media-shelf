// RootView.swift
// The auth gate. Replaces the ProtectedRoute logic in frontend/src/App.tsx.
//
// Links are caught here rather than in the tabs, so one that arrives while
// the app is launching or signed out waits in the router until there's a
// tab to handle it.

import SwiftUI

struct RootView: View {
    @Environment(AuthStore.self) private var auth
    @State private var router = AppRouter()

    var body: some View {
        content
            .environment(router)
            .onOpenURL { router.open($0) }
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
