// Keychain.swift
// Minimal Keychain wrapper for the two JWTs. The web app keeps these in
// localStorage; on the phone they go in the Keychain so they survive
// reinstalls and never sit in plain text.

import Foundation
import Security

enum Keychain {
    enum Key: String {
        case accessToken = "mediashelf.accessToken"
        case refreshToken = "mediashelf.refreshToken"
    }

    /// Tests and the mock server get their own entries. See `ServerConfig.isPretend`.
    private static func account(for key: Key) -> String {
        ServerConfig.isPretend ? "mock." + key.rawValue : key.rawValue
    }

    static func set(_ value: String, for key: Key) {
        let data = Data(value.utf8)
        let query: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrAccount as String: account(for: key),
        ]
        let attributes: [String: Any] = [
            kSecValueData as String: data,
            kSecAttrAccessible as String: kSecAttrAccessibleAfterFirstUnlock,
        ]
        let status = SecItemUpdate(query as CFDictionary, attributes as CFDictionary)
        if status == errSecItemNotFound {
            var insert = query
            insert.merge(attributes) { _, new in new }
            SecItemAdd(insert as CFDictionary, nil)
        }
    }

    static func get(_ key: Key) -> String? {
        let query: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrAccount as String: account(for: key),
            kSecReturnData as String: true,
            kSecMatchLimit as String: kSecMatchLimitOne,
        ]
        var result: AnyObject?
        guard SecItemCopyMatching(query as CFDictionary, &result) == errSecSuccess,
              let data = result as? Data
        else { return nil }
        return String(data: data, encoding: .utf8)
    }

    static func delete(_ key: Key) {
        let query: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrAccount as String: account(for: key),
        ]
        SecItemDelete(query as CFDictionary)
    }

    static func clearTokens() {
        delete(.accessToken)
        delete(.refreshToken)
    }
}
