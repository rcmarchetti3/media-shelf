// AuthStore.swift
// Replaces frontend/src/lib/auth.tsx. Owns "who's signed in" for the whole app.
// Injected once at the root with .environment(authStore) and read anywhere
// with @Environment(AuthStore.self).

import Foundation
import Observation

@MainActor
@Observable
final class AuthStore {
    enum State: Equatable {
        case checking          // app just launched, asking /auth/me
        case signedOut
        case signedIn(User)
        case unreachable(String)  // signed in, but the server didn't answer

        static func == (lhs: State, rhs: State) -> Bool {
            switch (lhs, rhs) {
            case (.checking, .checking), (.signedOut, .signedOut): true
            case (.signedIn(let a), .signedIn(let b)): a.id == b.id
            case (.unreachable(let a), .unreachable(let b)): a == b
            default: false
            }
        }
    }

    private(set) var state: State = .checking
    var lastError: String?

    var user: User? {
        if case .signedIn(let u) = state { return u }
        return nil
    }

    private let api: APIClient

    init(api: APIClient = .shared) {
        self.api = api
    }

    /// Called once on launch. If there's a refresh token and a server, try to
    /// resume the session; otherwise land on sign in. No answer from the
    /// server keeps the tokens, so opening the app offline doesn't sign you out.
    func bootstrap() async {
        await api.setSessionExpiredHandler { [weak self] in
            Task { @MainActor in self?.state = .signedOut }
        }
        guard ServerConfig.isConfigured, await api.hasSession else {
            state = .signedOut
            return
        }
        do {
            state = .signedIn(try await api.me())
        } catch APIError.unauthorized {
            state = .signedOut
        } catch APIError.http(let status, _) where status == 401 || status == 403 {
            await signOut()
        } catch {
            state = .unreachable(error.localizedDescription)
        }
    }

    /// Try again from the "can't reach your server" screen.
    func retry() async {
        state = .checking
        await bootstrap()
    }

    func signIn(username: String, password: String) async {
        lastError = nil
        do {
            _ = try await api.login(username: username, password: password)
            clearKeptOnPhone()
            state = .signedIn(try await api.me())
        } catch {
            lastError = error.localizedDescription
        }
    }

    /// `sheet` shows the system's passkey sheet. Closing it changes nothing.
    func signInWithPasskey(_ sheet: Passkeys.Sheet) async {
        lastError = nil
        do {
            let challenge = try await api.passkeySignInOptions()
            let result = try await sheet(Passkeys.signInRequest(challenge.options))
            try await api.login(passkey: PasskeyAnswer(
                challengeId: challenge.challengeId, credential: Passkeys.answer(result)))
            clearKeptOnPhone()
            state = .signedIn(try await api.me())
        } catch {
            if !Passkeys.wasCancelled(error) { lastError = error.localizedDescription }
        }
    }

    func register(_ request: RegisterRequest) async {
        lastError = nil
        do {
            _ = try await api.register(request)
            clearKeptOnPhone()
            state = .signedIn(try await api.me())
        } catch {
            lastError = error.localizedDescription
        }
    }

    func signOut() async {
        await api.signOut()
        clearKeptOnPhone()
        state = .signedOut
    }

    /// Re-fetch /auth/me after a profile edit.
    func refreshUser() async {
        if let u = try? await api.me() { state = .signedIn(u) }
    }
}
