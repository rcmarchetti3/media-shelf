// RemoteImage.swift
// A drop-in for AsyncImage that loads through URLSession.shared and keeps
// decoded images in memory.
//
// Two reasons it exists:
//   1. AsyncImage uses its own session, which ignores URLProtocol classes
//      registered on the shared session. With the mock backend that meant
//      every cover 404'd into a letter placeholder.
//   2. AsyncImage has no memory cache, so covers re-download and flash as
//      the shelf scrolls. ImageLoader caches by URL.
//
// Same closure shape as AsyncImage, so call sites only change the type name.

import SwiftUI
import UIKit

struct RemoteImage<Content: View>: View {
    let url: URL?
    @ViewBuilder let content: (AsyncImagePhase) -> Content

    @State private var phase: AsyncImagePhase = .empty

    var body: some View {
        content(phase)
            .task(id: url) {
                guard let url else { phase = .empty; return }
                if let cached = ImageLoader.shared.cached(url) {
                    phase = .success(Image(uiImage: cached))
                    return
                }
                phase = .empty
                do {
                    let image = try await ImageLoader.shared.load(url)
                    guard !Task.isCancelled else { return }
                    withAnimation(.easeOut(duration: 0.2)) {
                        phase = .success(Image(uiImage: image))
                    }
                } catch {
                    guard !Task.isCancelled else { return }
                    phase = .failure(error)
                }
            }
    }
}

/// Fetches and caches images. Concurrent requests for the same URL share
/// one download.
actor ImageLoader {
    static let shared = ImageLoader()

    enum LoadError: Error { case notAnImage }

    // NSCache is thread-safe, so it can be read outside the actor for the
    // synchronous first-paint check.
    private nonisolated(unsafe) let cache = NSCache<NSURL, UIImage>()
    private var inFlight: [URL: Task<UIImage, Error>] = [:]
    private let session: URLSession
    /// Waits before each new try. One dropped request shouldn't leave a
    /// letter where the cover goes.
    private let retryDelays: [Duration]

    init(session: URLSession = .shared, retryDelays: [Duration] = [.seconds(1), .seconds(3)]) {
        self.session = session
        self.retryDelays = retryDelays
        cache.countLimit = 300
    }

    /// Synchronous cache hit for first paint. Safe to call from any isolation.
    nonisolated func cached(_ url: URL) -> UIImage? {
        cache.object(forKey: url as NSURL)
    }

    /// Google Books hands out http:// covers. Browsers quietly upgrade those
    /// to https, but iOS refuses plain http outside the home network, so the
    /// cover would never load.
    static func secured(_ url: URL) -> URL {
        guard url.scheme?.lowercased() == "http", let host = url.host(), !ServerConfig.isLocalAddress(host),
              var parts = URLComponents(url: url, resolvingAgainstBaseURL: true)
        else { return url }
        parts.scheme = "https"
        return parts.url ?? url
    }

    func load(_ url: URL) async throws -> UIImage {
        if let hit = cache.object(forKey: url as NSURL) { return hit }
        if let running = inFlight[url] { return try await running.value }

        let task = Task<UIImage, Error> { [session, retryDelays] in
            let data = try await Self.fetch(Self.secured(url), session: session, retryDelays: retryDelays)
            guard let image = UIImage(data: data) else { throw LoadError.notAnImage }
            return image
        }
        inFlight[url] = task
        defer { inFlight[url] = nil }

        let image = try await task.value
        cache.setObject(image, forKey: url as NSURL)
        return image
    }

    /// Tries again after a dropped connection or a busy server. Anything else,
    /// like a cover that's gone, fails right away.
    private static func fetch(_ url: URL, session: URLSession, retryDelays: [Duration]) async throws -> Data {
        for delay in retryDelays {
            do {
                let (data, response) = try await session.data(from: url)
                let status = (response as? HTTPURLResponse)?.statusCode ?? 200
                if status != 429, status < 500 { return data }
            } catch let error as URLError where isTemporary(error) {
                // Wait below, then go round again.
            }
            try await Task.sleep(for: delay)
        }
        return try await session.data(from: url).0
    }

    private static func isTemporary(_ error: URLError) -> Bool {
        switch error.code {
        case .timedOut, .networkConnectionLost, .notConnectedToInternet, .cannotConnectToHost,
             .cannotFindHost, .dnsLookupFailed, .dataNotAllowed: true
        default: false
        }
    }

    func removeAll() {
        cache.removeAllObjects()
    }
}
