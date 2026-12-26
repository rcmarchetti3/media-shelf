// KeptOnPhone.swift
// Picks the phone made, kept until the next ones. They belong to whoever is
// signed in, so signing in or out clears them.

import Foundation

struct KeptOnPhone<Value: Codable & Sendable>: Sendable {
    let key: String

    var value: Value? {
        get { ServerConfig.defaults.data(forKey: keptOnPhonePrefix + key).flatMap { try? JSONDecoder().decode(Value.self, from: $0) } }
        nonmutating set { ServerConfig.defaults.set(newValue.flatMap { try? JSONEncoder().encode($0) }, forKey: keptOnPhonePrefix + key) }
    }
}

private let keptOnPhonePrefix = "keptOnPhone."

func clearKeptOnPhone() {
    for key in ServerConfig.defaults.dictionaryRepresentation().keys where key.hasPrefix(keptOnPhonePrefix) {
        ServerConfig.defaults.removeObject(forKey: key)
    }
}
