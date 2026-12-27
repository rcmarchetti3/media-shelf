// PasskeysView.swift
// Your passkeys, from Settings. Replaces frontend/src/components/PasskeysCard.tsx.

import AuthenticationServices
import SwiftUI

struct PasskeysView: View {
    @Environment(\.authorizationController) private var authorizationController
    @State private var passkeys: [Passkey] = []
    @State private var name = ""
    @State private var password = ""
    @State private var message: String?
    @State private var isBusy = false

    private let api = APIClient.shared

    var body: some View {
        Form {
            if !passkeys.isEmpty {
                Section {
                    ForEach(passkeys) { passkey in
                        HStack {
                            VStack(alignment: .leading, spacing: 2) {
                                Text(passkey.name).foregroundStyle(Theme.foreground)
                                Text(detail(passkey)).font(.caption).foregroundStyle(Theme.mutedForeground)
                            }
                            Spacer()
                            Button("Remove") { run { try await remove(passkey) } }
                                .buttonStyle(.bordered)
                                .controlSize(.small)
                                .disabled(isBusy)
                                .accessibilityLabel("Remove \(passkey.name)")
                        }
                    }
                }
                .shelfRow()
            }
            Section {
                TextField("Name, such as iPhone", text: $name)
                SecureField("Current password", text: $password)
                    .textContentType(.password)
                Button("Add a passkey", systemImage: "person.badge.key") { run(add) }
                    .disabled(isBusy || password.isEmpty)
            } footer: {
                Text(message ?? "Sign in with Face ID, Touch ID or your password manager. Your password keeps working too.")
            }
            .shelfRow()
        }
        .shelfBackground()
        .navigationTitle("Passkeys")
        .navigationBarTitleDisplayMode(.inline)
        .task { run { passkeys = try await api.passkeys() } }
    }

    private func detail(_ passkey: Passkey) -> String {
        let used = passkey.lastUsedAt.map { "Last used \($0.formatted(date: .numeric, time: .omitted))" } ?? "Not used yet"
        return "Added \(passkey.createdAt.formatted(date: .numeric, time: .omitted)) · \(used)"
    }

    private func add() async throws {
        let challenge = try await api.newPasskeyOptions(currentPassword: password)
        let result = try await authorizationController.performRequest(Passkeys.newPasskeyRequest(challenge.options))
        let trimmed = String(name.trimmingCharacters(in: .whitespacesAndNewlines).prefix(100))
        passkeys.append(try await api.addPasskey(PasskeyAnswer(
            challengeId: challenge.challengeId, name: trimmed.isEmpty ? "iPhone" : trimmed,
            credential: Passkeys.answer(result))))
        (name, password) = ("", "")
        message = "Passkey added."
    }

    private func remove(_ passkey: Passkey) async throws {
        try await api.removePasskey(passkey.id)
        passkeys.removeAll { $0.id == passkey.id }
        message = "Passkey removed. You can delete it from the Passwords app too."
    }

    private func run(_ work: @escaping @MainActor () async throws -> Void) {
        Task {
            isBusy = true
            defer { isBusy = false }
            do {
                try await work()
            } catch {
                if !Passkeys.wasCancelled(error), !error.isCancellation { message = error.localizedDescription }
            }
        }
    }
}
