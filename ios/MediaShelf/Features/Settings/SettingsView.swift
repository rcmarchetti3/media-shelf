// SettingsView.swift
// Settings, a sheet opened from Home. Replaces frontend/src/pages/SettingsPage.tsx.
// Plain Form on the shelf background. Theme toggle is dropped on purpose:
// the app is always the dark wood library. Household admin lists users, and
// leads to the custom fields. There's no password change: the web page has
// one, but the server ignores it.

import SwiftUI

struct SettingsView: View {
    @Environment(AuthStore.self) private var auth
    @Environment(\.dismiss) private var dismiss

    @State private var displayName = ""
    @State private var email = ""
    @State private var serverURL = ServerConfig.urlString
    @State private var users: [UserListItem] = []
    @State private var message: String?
    @State private var isSaving = false

    private let api = APIClient.shared

    var body: some View {
        NavigationStack {
            Form {
                Section("Profile") {
                    TextField("Display name", text: $displayName)
                    TextField("Email", text: $email)
                        .keyboardType(.emailAddress)
                        .textInputAutocapitalization(.never)
                        .autocorrectionDisabled()
                    Button("Save profile", systemImage: "checkmark") {
                        Task { await saveProfile() }
                    }
                    .disabled(isSaving || !profileChanged)
                    if let user = auth.user {
                        LabeledContent("Username", value: user.username)
                    }
                }
                .shelfRow()

                Section {
                    TextField("Server URL", text: $serverURL)
                        .keyboardType(.URL)
                        .textInputAutocapitalization(.never)
                        .autocorrectionDisabled()
                        .onSubmit { switchServer(to: serverURL) }
                    ServerPicker(url: $serverURL) { switchServer(to: $0) }
                } header: {
                    Text("Server")
                } footer: {
                    Text("Changing the server signs you out.")
                }
                .shelfRow()

                if auth.user?.isAdmin == true {
                    Section("Household") {
                        if users.isEmpty {
                            Text("Loading…").foregroundStyle(Theme.mutedForeground)
                        }
                        ForEach(users) { u in
                            LabeledContent(u.displayName) {
                                Text(u.role.capitalized).foregroundStyle(Theme.mutedForeground)
                            }
                        }
                        NavigationLink("Custom fields") { CustomFieldsView() }
                            .accessibilityIdentifier("settings.customFields")
                    }
                    .shelfRow()
                }

                if let message {
                    Section { Text(message).foregroundStyle(Theme.mutedForeground) }
                        .shelfRow()
                }

                Section {
                    Button("Sign out", systemImage: "rectangle.portrait.and.arrow.right", role: .destructive) {
                        Task { await auth.signOut() }
                    }
                    .accessibilityIdentifier("settings.signOut")
                } footer: {
                    if let user = auth.user {
                        Text("Signed in as \(user.username) on \(ServerConfig.urlString)")
                    }
                }
                .shelfRow()
            }
            .shelfBackground()
            .navigationTitle("Settings")
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("Done", systemImage: "xmark") { dismiss() }
                }
            }
            .task { await load() }
        }
    }

    /// A different server means a different account and different tokens,
    /// so switching signs out.
    private func switchServer(to url: String) {
        guard url != ServerConfig.urlString else { return }
        ServerConfig.urlString = url
        Task { await auth.signOut() }
    }

    private var profileChanged: Bool {
        guard let user = auth.user else { return false }
        return displayName != user.displayName || email != user.email
    }

    private func load() async {
        if let user = auth.user {
            displayName = user.displayName
            email = user.email
            if user.isAdmin {
                users = (try? await api.listUsers()) ?? []
            }
        }
    }

    private func saveProfile() async {
        isSaving = true
        defer { isSaving = false }
        do {
            _ = try await api.updateProfile(UserUpdateRequest(displayName: displayName, email: email))
            await auth.refreshUser()
            message = "Profile saved."
        } catch {
            message = error.localizedDescription
        }
    }
}
