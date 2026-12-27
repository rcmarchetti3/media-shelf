// Passkeys.swift
// Signing in with Face ID or Touch ID. Replaces frontend/src/lib/passkeys.ts:
// the server's options become a request for the system's passkey sheet, and
// the sheet's answer goes back in the shape the server checks.
//
// iOS only offers a site's passkeys to an app that site names, which needs a
// paid developer team. So the normal build has no linked site and hides them;
// see "Website links and passkeys" in ios/README.md.

import AuthenticationServices
import Foundation
import SwiftUI

struct PasskeyChallenge: Codable, Sendable {
    let challengeId: String
    let options: JSONValue
}

struct PasskeyOptionsRequest: Encodable, Sendable {
    let currentPassword: String
}

struct PasskeyAnswer: Encodable, Sendable {
    let challengeId: String
    /// Only when adding one.
    var name: String? = nil
    let credential: JSONValue
}

struct Passkey: Codable, Identifiable, Sendable, Hashable {
    let id: UUID
    let name: String
    let createdAt: Date
    let lastUsedAt: Date?
}

enum Passkeys {
    enum Failure: LocalizedError {
        case badOptions, unexpectedAnswer

        var errorDescription: String? {
            switch self {
            case .badOptions: "The server's passkey request couldn't be read."
            case .unexpectedAnswer: "That passkey couldn't be used."
            }
        }
    }

    /// Shows the system's passkey sheet. `AuthorizationController.performRequest`.
    typealias Sheet = @MainActor (ASAuthorizationRequest) async throws -> ASAuthorizationResult

    /// The site this build is tied to; nil without a paid team.
    static let linkedSite = Bundle.main.object(forInfoDictionaryKey: "MediaShelfLinkedSite") as? String

    /// Passkeys belong to one site, so not on the server's LAN address.
    static func work(on server: URL?, linkedSite: String? = linkedSite) -> Bool {
        guard let linkedSite, let server else { return false }
        return server.scheme == "https" && server.host() == linkedSite
    }

    // MARK: To the sheet

    static func signInRequest(_ options: JSONValue) throws -> ASAuthorizationPlatformPublicKeyCredentialAssertionRequest {
        guard let site = options["rpId"]?.text, let challenge = options["challenge"]?.text.flatMap(Data.init(base64URL:))
        else { throw Failure.badOptions }
        let request = ASAuthorizationPlatformPublicKeyCredentialProvider(relyingPartyIdentifier: site)
            .createCredentialAssertionRequest(challenge: challenge)
        request.userVerificationPreference = .required
        return request
    }

    static func newPasskeyRequest(_ options: JSONValue) throws -> ASAuthorizationPlatformPublicKeyCredentialRegistrationRequest {
        guard let site = options["rp"]?["id"]?.text,
              let challenge = options["challenge"]?.text.flatMap(Data.init(base64URL:)),
              let user = options["user"]?["id"]?.text.flatMap(Data.init(base64URL:)),
              let name = options["user"]?["name"]?.text
        else { throw Failure.badOptions }
        let request = ASAuthorizationPlatformPublicKeyCredentialProvider(relyingPartyIdentifier: site)
            .createCredentialRegistrationRequest(challenge: challenge, name: name, userID: user)
        request.userVerificationPreference = .required
        if case .array(let existing)? = options["excludeCredentials"] {
            // So the same phone isn't added twice.
            request.excludedCredentials = existing
                .compactMap { $0["id"]?.text.flatMap(Data.init(base64URL:)) }
                .map(ASAuthorizationPlatformPublicKeyCredentialDescriptor.init(credentialID:))
        }
        return request
    }

    // MARK: From the sheet

    static func answer(_ result: ASAuthorizationResult) throws -> JSONValue {
        switch result {
        case .passkeyAssertion(let passkey):
            return credential(id: passkey.credentialID, response: [
                "clientDataJSON": passkey.rawClientDataJSON,
                "authenticatorData": passkey.rawAuthenticatorData,
                "signature": passkey.signature,
                "userHandle": passkey.userID,
            ])
        case .passkeyRegistration(let passkey):
            return credential(id: passkey.credentialID, response: [
                "clientDataJSON": passkey.rawClientDataJSON,
                "attestationObject": passkey.rawAttestationObject,
            ])
        default:
            throw Failure.unexpectedAnswer
        }
    }

    /// What a browser's `PublicKeyCredential.toJSON()` gives.
    static func credential(id: Data, response: [String: Data?]) -> JSONValue {
        .object([
            "id": .string(id.base64URL),
            "rawId": .string(id.base64URL),
            "type": .string("public-key"),
            "clientExtensionResults": .object([:]),
            "response": .object(response.compactMapValues { $0.map { .string($0.base64URL) } }),
        ])
    }

    /// Closing the sheet isn't an error worth a message.
    static func wasCancelled(_ error: any Error) -> Bool {
        (error as? ASAuthorizationError)?.code == .canceled
    }
}

private extension JSONValue {
    subscript(key: String) -> JSONValue? {
        if case .object(let values) = self { values[key] } else { nil }
    }

    var text: String? {
        if case .string(let text) = self { text } else { nil }
    }
}

extension Data {
    /// Base64 as web addresses and passkeys write it: no padding, "-" and "_".
    init?(base64URL text: String) {
        var base64 = text.replacingOccurrences(of: "-", with: "+").replacingOccurrences(of: "_", with: "/")
        base64 += String(repeating: "=", count: (4 - base64.count % 4) % 4)
        self.init(base64Encoded: base64)
    }

    var base64URL: String {
        base64EncodedString().replacingOccurrences(of: "+", with: "-").replacingOccurrences(of: "/", with: "_")
            .replacingOccurrences(of: "=", with: "")
    }
}
