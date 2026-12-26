// WidgetTurntable.swift
// What the Home Screen widget knows about the Turntable: the last picks, how
// to ask for new ones, and the links that open the app. Built into both the
// app and the widget, so the app's tests cover it.
//
// The widget can't see the app's sign-in or its saved server. It reads the
// server's public Turntable feed instead (PUBLIC_YEAR_USER), at the address
// set as MediaShelfServer in project.yml. No tokens leave the app.

import Foundation

struct WidgetPick: Codable, Identifiable, Hashable, Sendable {
    let id: UUID
    let title: String
    let artist: String
    let imageUrl: String?
    let reason: String?

    var imageURL: URL? { imageUrl.flatMap(URL.init(string:)) }

    /// Opens the record's page.
    var itemLink: URL { WidgetLinks.url("collection/\(id.uuidString)") }
    /// Opens the Turntable and logs a play, like the web's "Spin this" link.
    var spinLink: URL { WidgetLinks.url("turntable?spin=\(id.uuidString)") }
}

struct WidgetPicks: Codable, Hashable, Sendable {
    let mood: String?
    let picks: [WidgetPick]

    static func decode(_ data: Data) throws -> WidgetPicks {
        let decoder = JSONDecoder()
        decoder.keyDecodingStrategy = .convertFromSnakeCase
        return try decoder.decode(WidgetPicks.self, from: data)
    }
}

enum WidgetLinks {
    static let turntable = url("turntable")

    static func url(_ path: String) -> URL {
        // Only ever built from fixed text and UUIDs, so it always parses.
        URL(string: "mediashelf://" + path) ?? URL(filePath: "/")
    }
}

/// The server's public Turntable routes.
struct WidgetTurntableAPI: Sendable {
    enum Failure: Error { case badStatus(Int) }

    private struct Started: Decodable { let jobId: String }
    private struct Job: Decodable { let status: String }

    let base: URL
    var session: URLSession = .shared

    func picks() async throws -> WidgetPicks {
        try WidgetPicks.decode(try await data(for: URLRequest(url: base.appending(path: "turntable"))))
    }

    /// Asks for new picks and waits up to `patience` for them. True when
    /// they're ready; the model can take longer than a widget may run, and
    /// then they show up at a later refresh.
    func ask(mood: String, patience: Duration = .seconds(20), pollEvery: Duration = .seconds(2)) async throws -> Bool {
        var request = URLRequest(url: base.appending(path: "turntable/ask"))
        request.httpMethod = "POST"
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.httpBody = try JSONEncoder().encode(["mood": mood])
        let decoder = JSONDecoder()
        decoder.keyDecodingStrategy = .convertFromSnakeCase
        let job = try decoder.decode(Started.self, from: try await data(for: request)).jobId

        let deadline = ContinuousClock.now + patience
        while ContinuousClock.now < deadline {
            try await Task.sleep(for: pollEvery)
            let reply = try await data(for: URLRequest(url: base.appending(path: "turntable/ask/\(job)")))
            if try decoder.decode(Job.self, from: reply).status != "pending" { return true }
        }
        return false
    }

    private func data(for request: URLRequest) async throws -> Data {
        var request = request
        request.timeoutInterval = 10
        request.cachePolicy = .reloadIgnoringLocalCacheData
        let (data, response) = try await session.data(for: request)
        let status = (response as? HTTPURLResponse)?.statusCode ?? 0
        guard (200..<300).contains(status) else { throw Failure.badStatus(status) }
        return data
    }
}
