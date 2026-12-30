// MockBackendTests.swift
// Tests that go through the real APIClient and models against MockServer.
// They share the Keychain, ServerConfig, and MockStore, so the suite runs
// serialized and every test starts from a known state.

import Foundation
import os
import Testing
import UIKit
@testable import MediaShelf

/// Fresh client, fresh store, signed-in tokens. Call at the top of each test.
@MainActor
private func freshClient(items: [CollectionItem] = MockFixtures.items, signedIn: Bool = true) -> APIClient {
    MockServer.install()
    ServerConfig.urlString = MockServer.baseURLString
    MockStore.shared.reset(items: items)
    Keychain.clearTokens()
    clearKeptOnPhone()
    if signedIn {
        Keychain.set(MockServer.accessToken, for: .accessToken)
        Keychain.set(MockServer.refreshToken, for: .refreshToken)
    }
    return APIClient(session: MockServer.session())
}

/// Wait for an @Observable model to settle, polling until `condition` holds.
@MainActor
private func eventually(timeout: Duration = .seconds(5), _ condition: @MainActor () -> Bool) async -> Bool {
    let deadline = ContinuousClock.now + timeout
    while ContinuousClock.now < deadline {
        if condition() { return true }
        try? await Task.sleep(for: .milliseconds(25))
    }
    return condition()
}

/// Every request fails, like a phone with no signal.
private final class OfflineURLProtocol: URLProtocol {
    override class func canInit(with request: URLRequest) -> Bool { true }
    override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
    override func startLoading() { client?.urlProtocol(self, didFailWithError: URLError(.notConnectedToInternet)) }
    override func stopLoading() {}
}

/// Drops the first request, says it's busy on the second, then sends a cover.
private final class FlakyCoverURLProtocol: URLProtocol {
    static let requests = OSAllocatedUnfairLock(initialState: 0)

    override class func canInit(with request: URLRequest) -> Bool { true }
    override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
    override func startLoading() {
        let count = Self.requests.withLock { $0 += 1; return $0 }
        guard count > 1, let url = request.url,
              let response = HTTPURLResponse(url: url, statusCode: count == 2 ? 503 : 200,
                                             httpVersion: "HTTP/1.1", headerFields: nil)
        else {
            client?.urlProtocol(self, didFailWithError: URLError(.networkConnectionLost))
            return
        }
        client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
        if count > 2 { client?.urlProtocol(self, didLoad: MockCovers.png(named: url.path())) }
        client?.urlProtocolDidFinishLoading(self)
    }
    override func stopLoading() {}
}

/// Says the access token expired, then drops the connection on the refresh.
private final class RefreshFailsURLProtocol: URLProtocol {
    override class func canInit(with request: URLRequest) -> Bool { true }
    override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
    override func startLoading() {
        guard let url = request.url, url.lastPathComponent != "refresh",
              let response = HTTPURLResponse(url: url, statusCode: 401, httpVersion: "HTTP/1.1", headerFields: nil)
        else {
            client?.urlProtocol(self, didFailWithError: URLError(.networkConnectionLost))
            return
        }
        client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
        client?.urlProtocolDidFinishLoading(self)
    }
    override func stopLoading() {}
}

/// One serialized parent so the three suites below never run at the same
/// time. `.serialized` on a suite is inherited by its nested suites; on
/// sibling suites it is not, and they would trample the shared store.
@Suite(.serialized)
struct MockBackend {

@Suite(.serialized)
@MainActor
struct APIClientAgainstMock {

    @Test("Sign in with the test account stores tokens and /auth/me works")
    func loginSucceeds() async throws {
        let api = freshClient(signedIn: false)
        #expect(await api.hasSession == false)
        let tokens = try await api.login(username: MockServer.username, password: MockServer.password)
        #expect(tokens.accessToken == MockServer.accessToken)
        #expect(await api.hasSession)
        let me = try await api.me()
        #expect(me.username == "tester")
        #expect(me.isAdmin)
    }

    @Test("Wrong password surfaces the server's message")
    func loginFails() async {
        let api = freshClient(signedIn: false)
        do {
            _ = try await api.login(username: MockServer.username, password: "nope")
            Issue.record("Expected a 401")
        } catch let error as APIError {
            guard case .http(let status, let detail) = error else { Issue.record("Wrong error: \(error)"); return }
            #expect(status == 401)
            #expect(detail == "Incorrect username or password")
        } catch {
            Issue.record("Unexpected error type: \(error)")
        }
    }

    @Test("A stale access token is refreshed once and the call retried")
    func refreshFlow() async throws {
        let api = freshClient()
        Keychain.set("stale", for: .accessToken)
        let stats = try await api.collectionStats()
        #expect(stats.total == MockFixtures.owned.count, "Want-list items don't count")
        #expect(Keychain.get(.accessToken) == MockServer.accessToken, "Refresh should have replaced the token")
        let log = MockStore.shared.requestLog
        #expect(log.contains("POST /auth/refresh"))
        #expect(log.filter { $0 == "GET /collection/stats" }.count == 2, "Original call plus one retry")
    }

    @Test("Both tokens bad means signed out, not an endless loop")
    func refreshFailureSignsOut() async {
        let api = freshClient()
        Keychain.set("stale", for: .accessToken)
        Keychain.set("also-stale", for: .refreshToken)
        let expired = OSAllocatedUnfairLock(initialState: false)
        await api.setSessionExpiredHandler { expired.withLock { $0 = true } }
        do {
            _ = try await api.collectionStats()
            Issue.record("Expected unauthorized")
        } catch let error as APIError {
            guard case .unauthorized = error else { Issue.record("Wrong error: \(error)"); return }
        } catch {
            Issue.record("Unexpected error type: \(error)")
        }
        #expect(expired.withLock { $0 })
        #expect(await api.hasSession == false)
    }

    @Test("Collection filters and paging are honored")
    func listCollection() async throws {
        let api = freshClient(items: MockFixtures.bulk(60))
        let first = try await api.listCollection(.init(page: 1))
        #expect(first.items.count == 24)
        #expect(first.total == 60)
        #expect(first.totalPages == 3)
        #expect(first.hasMore)

        let last = try await api.listCollection(.init(page: 3))
        #expect(last.items.count == 12)
        #expect(last.hasMore == false)

        let vinyl = try await api.listCollection(.init(mediaType: .vinyl, pageSize: 100))
        #expect(vinyl.items.allSatisfy { $0.mediaType == .vinyl })
        #expect(vinyl.total == 9)

        let byTitle = try await api.listCollection(.init(sortBy: "title", sortOrder: "asc", pageSize: 3))
        #expect(byTitle.items.map(\.title) == ["Bulk Item 000", "Bulk Item 001", "Bulk Item 002"])
    }

    @Test("Add, patch with explicit nulls, and delete round-trip")
    func mutateItem() async throws {
        let api = freshClient(items: [])
        let created = try await api.addToCollection(CollectionItemCreate(
            mediaType: .vinyl, externalId: "x1", title: "Test Record", imageUrl: nil,
            metadata: ["label": .string("Mock")], rating: 4, status: "owned"))
        #expect(created.rating == 4)
        #expect(created.addedByName == "Tess Tester")

        let cleared = try await api.updateCollectionItem(created.id, fields: ["rating": .null, "notes": .string("hi")])
        #expect(cleared.rating == nil, "Explicit null must clear the rating")
        #expect(cleared.notes == "hi")
        #expect(cleared.status == "owned", "Untouched fields stay put")

        try await api.deleteCollectionItem(created.id)
        let page = try await api.listCollection()
        #expect(page.total == 0)

        do {
            _ = try await api.collectionItem(created.id)
            Issue.record("Deleted item should 404")
        } catch {}
    }

    @Test("Saw it in theaters moves a movie off Up Next, and other edits keep it")
    func seenInTheaters() async throws {
        let api = freshClient(items: [])
        let created = try await api.addToCollection(CollectionItemCreate(
            mediaType: .movie, externalId: "m1", title: "Dune", imageUrl: nil, metadata: [:], status: "want_to_watch"))
        #expect(created.seenInTheaters == false)

        let seen = try await api.updateCollectionItem(created.id, fields: ["seen_in_theaters": .bool(true)])
        #expect(seen.seenInTheaters == true)
        #expect(seen.itemStatus == .watched)

        let rated = try await api.updateCollectionItem(created.id, fields: ["rating": .number(5)])
        #expect(rated.seenInTheaters == true)

        let undone = try await api.updateCollectionItem(created.id, fields: ["seen_in_theaters": .bool(false)])
        #expect(undone.seenInTheaters == false)
        #expect(undone.itemStatus == .watched)
    }

    @Test("The date and theater save, change one at a time, and clear")
    func theaterVisit() async throws {
        let api = freshClient(items: [])
        let day = try #require(Calendar.current.date(from: DateComponents(year: 2025, month: 7, day: 4, hour: 12)))
        let visit = TheaterVisit(day: day, theater: " AMC Lincoln Square ")
        let created = try await api.addToCollection(CollectionItemCreate(
            mediaType: .movie, externalId: "m2", title: "Dune", imageUrl: nil, metadata: [:], status: "watched",
            seenInTheaters: true, theater: visit.trimmedTheater, finishedAt: visit.finishedAt.map(JSONValue.string)))
        #expect(created.theater == "AMC Lincoln Square")
        #expect(created.finishedAt == APIClient.parseDate("2025-07-04T16:00:00Z"))

        var edited = TheaterVisit(item: created)
        #expect(edited.patch(from: created).isEmpty, "Nothing changed, nothing sent")
        edited.theater = "Alamo Drafthouse"
        #expect(edited.patch(from: created) == ["theater": .string("Alamo Drafthouse")])

        edited = TheaterVisit(day: nil, theater: " ")
        #expect(edited.text == nil)
        #expect(edited.patch(from: created) == ["theater": .null, "finished_at": .null])
        let cleared = try await api.updateCollectionItem(created.id, fields: edited.patch(from: created))
        #expect(cleared.theater == nil)
        #expect(cleared.finishedAt == nil)
        #expect(cleared.seenInTheaters == true)
    }

    @Test("Theater suggestions put ones used before first")
    func theaterSuggestions() async throws {
        let api = freshClient(items: [])
        _ = try await api.addToCollection(CollectionItemCreate(
            mediaType: .movie, externalId: "m2", title: "Dune", imageUrl: nil, metadata: [:], status: "watched",
            seenInTheaters: true, theater: "Nitehawk Williamsburg", finishedAt: nil))
        #expect(try await api.theaters(matching: "").map(\.value) == ["Nitehawk Williamsburg"])
        let found = try await api.theaters(matching: "nite")
        #expect(found.map(\.value) == ["Nitehawk Williamsburg", "Nitehawk, Brooklyn NY"])
        #expect(found.map(\.fromShelf) == [true, false])
    }

    @Test("A movie added without knowing the date stays undated")
    func theaterVisitWithoutDate() async throws {
        let api = freshClient(items: [])
        func add(_ id: String, finishedAt: JSONValue?) async throws -> CollectionItem {
            try await api.addToCollection(CollectionItemCreate(
                mediaType: .movie, externalId: id, title: id, imageUrl: nil, metadata: [:], status: "watched",
                seenInTheaters: true, finishedAt: finishedAt))
        }
        #expect(try await add("unknown", finishedAt: .null).finishedAt == nil)
        #expect(try await add("left out", finishedAt: nil).finishedAt != nil)
    }

    @Test("Adding the same external id twice is rejected")
    func duplicateAdd() async throws {
        let api = freshClient()
        do {
            _ = try await api.addToCollection(CollectionItemCreate(
                mediaType: .vinyl, externalId: "discogs-rumours", title: "Dup", imageUrl: nil, metadata: [:]))
            Issue.record("Expected a 409")
        } catch let error as APIError {
            guard case .http(let status, _) = error else { Issue.record("Wrong error: \(error)"); return }
            #expect(status == 409)
        }
    }

    @Test("Search routes by type and matches title or subtitle")
    func search() async throws {
        let api = freshClient()
        let vinyl = try await api.search(.vinyl, query: "fleetwood")
        #expect(vinyl.results.count == 3)
        #expect(vinyl.results.allSatisfy { $0.mediaType == "vinyl" })

        let books = try await api.search(.audiobook, query: "martin")
        #expect(books.results.count == 3, "Audiobooks share the books endpoint")

        let none = try await api.search(.show, query: "zzzz")
        #expect(none.results.isEmpty)
    }

    @Test("Covers are served through the shared session, which AsyncImage uses")
    func coversViaSharedSession() async throws {
        _ = freshClient()
        let url = try #require(URL(string: MockFixtures.cover("andor")))
        let (data, response) = try await URLSession.shared.data(from: url)
        #expect((response as? HTTPURLResponse)?.statusCode == 200)
        #expect(UIImage(data: data) != nil, "Cover bytes should decode as an image")
        #expect(MockStore.shared.requestLog.contains("GET /covers/andor.png"))
    }

    @Test("Covers with http addresses load over https, except on the home network", arguments: [
        ("http://books.google.com/books/content?id=a&zoom=2", "https://books.google.com/books/content?id=a&zoom=2"),
        ("https://i.discogs.com/a.jpg", "https://i.discogs.com/a.jpg"),
        ("http://192.168.5.118:8084/a.jpg", "http://192.168.5.118:8084/a.jpg"),
    ])
    func securesCovers(address: String, expected: String) throws {
        let url = try #require(URL(string: address))
        #expect(ImageLoader.secured(url).absoluteString == expected)
    }

    @Test("A cover that fails to download is tried again")
    func retriesCovers() async throws {
        FlakyCoverURLProtocol.requests.withLock { $0 = 0 }
        let config = URLSessionConfiguration.ephemeral
        config.protocolClasses = [FlakyCoverURLProtocol.self]
        let loader = ImageLoader(session: URLSession(configuration: config),
                                 retryDelays: [.milliseconds(1), .milliseconds(1)])
        let url = try #require(URL(string: "https://covers.test/a.png"))
        #expect(try await loader.load(url).size.width > 0)
        #expect(FlakyCoverURLProtocol.requests.withLock { $0 } == 3)
    }

    @Test("ImageLoader fetches a mock cover, caches it, and shares in-flight loads")
    func imageLoader() async throws {
        _ = freshClient()
        let loader = ImageLoader()
        let url = try #require(URL(string: MockFixtures.cover("rumours")))
        #expect(loader.cached(url) == nil)

        async let a = loader.load(url)
        async let b = loader.load(url)
        let (first, second) = try await (a, b)
        #expect(first.size.width > 0)
        #expect(second.size == first.size)
        #expect(loader.cached(url) != nil)
        #expect(MockStore.shared.requestLog.filter { $0 == "GET /covers/rumours.png" }.count == 1,
                "Two concurrent loads should hit the server once")

        let bad = try #require(URL(string: "\(MockServer.baseURLString)/api/v1/collection/stats"))
        await #expect(throws: ImageLoader.LoadError.self) { try await loader.load(bad) }
    }

    @Test("Tunnel hostnames default to https, home addresses to http")
    func schemeDefaults() {
        let cases: [(String, String)] = [
            ("shelf.marchettimedia.com", "https://shelf.marchettimedia.com/api/v1"),
            ("shelf.marchettimedia.com/", "https://shelf.marchettimedia.com/api/v1"),
            ("rj-server:8080", "http://rj-server:8080/api/v1"),
            ("192.168.5.118:8080", "http://192.168.5.118:8080/api/v1"),
            ("10.0.0.4", "http://10.0.0.4/api/v1"),
            ("172.20.1.9", "http://172.20.1.9/api/v1"),
            ("100.101.102.103:8080", "http://100.101.102.103:8080/api/v1"),
            ("macmini.local", "http://macmini.local/api/v1"),
            ("localhost:8080", "http://localhost:8080/api/v1"),
            ("8.8.8.8", "https://8.8.8.8/api/v1"),
            ("172.32.0.1", "https://172.32.0.1/api/v1"),
            ("http://shelf.example.com", "http://shelf.example.com/api/v1"),
        ]
        for (input, expected) in cases {
            #expect(ServerConfig.apiBaseURL(from: input)?.absoluteString == expected, "\(input)")
        }
        #expect(ServerConfig.apiBaseURL(from: "   ") == nil)
    }

    @Test("Saved servers round-trip, dedupe by address, and forget")
    func savedServers() {
        let original = ServerConfig.savedServers
        defer { ServerConfig.savedServers = original }
        ServerConfig.savedServers = []

        ServerConfig.save(name: "Home", url: "rj-server:8080")
        ServerConfig.save(name: "Tunnel", url: "shelf.marchettimedia.com")
        #expect(ServerConfig.savedServers.map(\.name) == ["Home", "Tunnel"])

        // Same address typed differently replaces, not duplicates.
        ServerConfig.save(name: "Away", url: "https://shelf.marchettimedia.com/")
        #expect(ServerConfig.savedServers.map(\.name) == ["Home", "Away"])
        #expect(ServerConfig.savedServer(for: "shelf.marchettimedia.com/api/v1")?.name == "Away")

        // A blank name falls back to a sensible default.
        let unnamed = ServerConfig.save(name: "  ", url: "100.64.1.2")
        #expect(unnamed?.name == "Home network")
        #expect(ServerConfig.save(name: "x", url: "") == nil)

        if let away = ServerConfig.savedServer(for: "shelf.marchettimedia.com") {
            ServerConfig.remove(away)
        }
        #expect(ServerConfig.savedServer(for: "shelf.marchettimedia.com") == nil)
        #expect(ServerConfig.savedServers.count == 2)
    }

    @Test("Server URL normalization")
    func serverConfig() {
        ServerConfig.urlString = "rj-server:8080/"
        #expect(ServerConfig.apiBaseURL?.absoluteString == "http://rj-server:8080/api/v1")
        ServerConfig.urlString = "https://shelf.example.com/api/v1/"
        #expect(ServerConfig.apiBaseURL?.absoluteString == "https://shelf.example.com/api/v1")
        ServerConfig.urlString = "   "
        #expect(ServerConfig.isConfigured == false)
    }
}

@Suite(.serialized)
@MainActor
struct ShelfModelAgainstMock {

    @Test("Loads a page, then loads more from the last row")
    func paging() async {
        let api = freshClient(items: MockFixtures.bulk(60))
        let model = ShelfModel(api: api)
        await model.loadIfEmpty()
        #expect(model.items.count == 24)
        #expect(model.total == 60)

        model.loadMoreIfNeeded(current: model.items[0])
        #expect(model.items.count == 24, "Only the last row should trigger more")

        model.loadMoreIfNeeded(current: model.items[23])
        #expect(await eventually { model.items.count == 48 })

        model.loadMoreIfNeeded(current: model.items[47])
        #expect(await eventually { model.items.count == 60 })

        model.loadMoreIfNeeded(current: model.items[59])
        try? await Task.sleep(for: .milliseconds(200))
        #expect(model.items.count == 60, "No more pages, no more requests")
    }

    @Test("Changing media type clears the status filter and reloads")
    func typeChangeResetsStatus() async {
        let api = freshClient()
        let model = ShelfModel(api: api)
        await model.loadIfEmpty()
        model.status = .wishlist
        #expect(await eventually { model.items.allSatisfy { $0.status == "wishlist" } && !model.items.isEmpty })

        model.mediaType = .vinyl
        #expect(model.status == nil)
        #expect(await eventually { !model.items.isEmpty && model.items.allSatisfy { $0.mediaType == .vinyl } })
        #expect(model.availableStatuses == MediaType.vinyl.statuses)
    }

    @Test("Saw in theaters narrows movies, and other types drop it")
    func theatersFilter() async throws {
        let api = freshClient()
        let movie = try #require(MockFixtures.items.first { $0.title == "Superbad" })
        let model = ShelfModel(api: api)
        #expect(!model.canFilterTheaters)
        model.mediaType = .movie
        #expect(model.canFilterTheaters)
        #expect(await eventually { model.total == 1 })

        model.theatersOnly = true
        #expect(model.upcomingType == nil)
        #expect(await eventually { model.total == 0 && !model.isLoading })

        _ = try await api.updateCollectionItem(movie.id, fields: ["seen_in_theaters": .bool(true)])
        await model.refresh()
        #expect(model.items.map(\.title) == ["Superbad"])

        model.mediaType = .documentary
        #expect(model.theatersOnly)
        model.mediaType = .show
        #expect(!model.theatersOnly)
    }

    @Test("Sorts by the day you saw it, undated last, and vinyl drops the sort")
    func finishedSort() async throws {
        let api = freshClient(items: [])
        for (title, day) in [("Old", "2025-07-04"), ("Undated", nil), ("New", "2026-03-01")] as [(String, String?)] {
            _ = try await api.addToCollection(CollectionItemCreate(
                mediaType: .movie, externalId: title, title: title, imageUrl: nil, metadata: [:], status: "watched",
                seenInTheaters: true, finishedAt: day.map { JSONValue.string("\($0)T16:00:00Z") } ?? JSONValue.null))
        }
        let model = ShelfModel(api: api)
        model.mediaType = .movie
        model.sortField = .finishedAt
        #expect(model.sortField.label(for: model.mediaType) == "Date Watched")
        #expect(await eventually { model.items.map(\.title) == ["New", "Old", "Undated"] })
        model.sortDescending = false
        #expect(await eventually { model.items.map(\.title) == ["Old", "New", "Undated"] })

        model.mediaType = .vinyl
        #expect(model.sortField == .addedAt)
    }

    @Test("Collection leaves out what you only want; Up Next is only that")
    func sections() async {
        let model = ShelfModel(api: freshClient())
        await model.loadIfEmpty()
        #expect(model.total == MockFixtures.owned.count)

        model.section = .upNext
        #expect(await eventually { model.total == MockFixtures.items.count - MockFixtures.owned.count })
        #expect(model.items.allSatisfy { $0.itemStatus.map(ItemStatus.wants.contains) == true })
        #expect(model.availableStatuses == [.wishlist, .wantToWatch, .wantToPlay])
    }

    @Test("Coming soon shows while browsing movies and shows, not while filtering")
    func upcomingType() {
        let model = ShelfModel(api: freshClient())
        #expect(model.upcomingType == nil)
        model.mediaType = .show
        #expect(model.upcomingType == .show)
        model.searchText = "and"
        #expect(model.upcomingType == nil)
        model.searchText = ""
        model.mediaType = .vinyl
        #expect(model.upcomingType == nil)
    }

    @Test("Search text is debounced and filters by title")
    func searchDebounce() async {
        let api = freshClient()
        let model = ShelfModel(api: api)
        await model.loadIfEmpty()
        let before = MockStore.shared.requestLog.count
        model.searchText = "an"
        model.searchText = "ando"
        model.searchText = "andor"
        #expect(await eventually { model.items.count == 1 && model.items.first?.title == "Andor" })
        let searches = MockStore.shared.requestLog.dropFirst(before).filter { $0 == "GET /collection" }.count
        #expect(searches == 1, "Three keystrokes should produce one request")
    }

    @Test("Edits patch in place and deletes drop the row")
    func replaceAndRemove() async {
        let api = freshClient()
        let model = ShelfModel(api: api)
        await model.loadIfEmpty()
        let original = model.items[0]
        let edited = PreviewData.item("Renamed", original.mediaType, status: original.status)
        model.replace(edited)
        #expect(model.items[0].title == original.title, "Different id must not replace")

        model.remove(id: original.id)
        #expect(!model.items.contains { $0.id == original.id })
        #expect(model.total == MockFixtures.owned.count - 1)
    }
}

@Suite(.serialized)
@MainActor
struct TurntableModelAgainstMock {

    private func loadedModel() async -> TurntableModel {
        let model = TurntableModel(api: freshClient(), pollInterval: .milliseconds(10))
        await model.load()
        return model
    }

    @Test("Loads owned records only, and nothing on the platter before a play")
    func loads() async {
        let model = await loadedModel()
        #expect(model.isLoaded)
        #expect(model.error == nil)
        #expect(model.records.count == 4, "Three owned plus one letting go; the wishlist record stays out")
        #expect(model.picks == nil)
        #expect(model.hero == nil)
        #expect(model.neverPlayed == 4)
        #expect(!model.gatheringDust.contains { $0.title.contains("Talking Heads") }, "Letting go isn't suggested")
    }

    @Test("Spin this logs one play before anything has loaded, and Undo takes it back")
    func spinAndUndo() async throws {
        let model = TurntableModel(api: freshClient())
        await model.play(MockFixtures.rumoursID)
        #expect(MockStore.shared.plays.map(\.itemId) == [MockFixtures.rumoursID])
        #expect(model.hero?.id == MockFixtures.rumoursID)
        #expect(model.spinsThisWeek() == 1)
        #expect(model.gatheringDust.last?.id == MockFixtures.rumoursID)

        let notice = try #require(model.notice)
        #expect(notice.text == "Logged Fleetwood Mac - Rumours")
        await model.undo(notice)
        #expect(MockStore.shared.plays.isEmpty)
        #expect(model.recent.isEmpty)
        #expect(model.notice == nil)
    }

    @Test("The needle stays on a record until it's lifted or the play is undone")
    func needle() async throws {
        let model = await loadedModel()
        #expect(!model.isPlaying(MockFixtures.rumoursID))
        await model.play(MockFixtures.rumoursID)
        #expect(model.isPlaying(MockFixtures.rumoursID))

        await model.liftNeedle()
        #expect(!model.isPlaying(MockFixtures.rumoursID))
        #expect(MockStore.shared.plays.count == 1, "Lifting it doesn't take the play back")

        await model.play(MockFixtures.rumoursID)
        await model.undo(try #require(model.notice))
        #expect(!model.isPlaying(MockFixtures.rumoursID))
        #expect(MockStore.shared.plays.count == 1)
    }

    @Test("The crate holds every record, filed by artist")
    func crate() async {
        let model = await loadedModel()
        #expect(Set(model.crate.map(\.id)) == Set(model.records.map(\.id)))
        #expect(model.crate.map(\.title) == model.crate.map(\.title).sorted())
    }

    @Test("The played shelf shows a record once, newest first")
    func playedShelf() async throws {
        let model = await loadedModel()
        let other = try #require(model.records.first { $0.id != MockFixtures.rumoursID })
        await model.play(MockFixtures.rumoursID)
        await model.play(other.id)
        await model.play(MockFixtures.rumoursID)
        #expect(model.recent.count == 3)
        #expect(model.playedShelf.map(\.itemId) == [MockFixtures.rumoursID, other.id])
    }

    @Test("Two taps at once log one play")
    func doubleTap() async {
        let model = await loadedModel()
        async let a: () = model.play(MockFixtures.rumoursID)
        async let b: () = model.play(MockFixtures.rumoursID)
        _ = await (a, b)
        #expect(MockStore.shared.plays.count == 1)
    }

    @Test("A record that isn't yours says so and logs nothing")
    func unknownRecord() async {
        let model = await loadedModel()
        await model.play(UUID())
        #expect(model.notice?.text == "That record isn't on your shelf")
        #expect(model.notice?.undo == nil)
        #expect(MockStore.shared.plays.isEmpty)
        #expect(!model.isLogging)
    }

    @Test("Asking polls until the picks are done")
    func ask() async {
        let model = await loadedModel()
        await model.ask("  Mellow ")
        #expect(model.picks?.mood == "Mellow")
        #expect(model.picks?.picks.count == 3)
        #expect(!model.isPicking)
        #expect(MockStore.shared.requestLog.filter { $0 == "GET /turntable/ask/job-1" }.count == 2)
    }

    @Test("Don't suggest this marks the record Letting go, and Undo restores it")
    func letGo() async throws {
        let model = await loadedModel()
        await model.ask("")
        let pick = try #require(model.picks?.picks.first)
        await model.letGo(pick)
        #expect(MockStore.shared.items.first { $0.id == pick.id }?.status == "letting_go")
        #expect(model.picks?.picks.contains { $0.id == pick.id } == false)

        await model.undo(try #require(model.notice))
        #expect(MockStore.shared.items.first { $0.id == pick.id }?.status == "owned")
        #expect(model.picks?.picks.contains { $0.id == pick.id } == true)
    }
}

/// A stand-in for the phone's model: takes numbers from the top of the list
/// and remembers what it was asked.
private final class PretendModel: Sendable {
    struct Refused: Error {}
    let prompts = OSAllocatedUnfairLock(initialState: [String]())
    let refuses: Bool
    let numbers: [Int]
    let titles: [PhoneModel.Named]

    init(numbers: [Int] = [1, 2, 3], titles: [PhoneModel.Named] = [], refuses: Bool = false) {
        self.numbers = numbers
        self.titles = titles
        self.refuses = refuses
    }

    private func ask(_ prompt: String) throws {
        prompts.withLock { $0.append(prompt) }
        if refuses { throw Refused() }
    }

    func model(promptLimit: Int = 9_000) -> PhoneModel {
        PhoneModel(
            promptLimit: promptLimit,
            pick: { _, prompt, _ in
                try self.ask(prompt)
                return self.numbers.map { .init(number: $0, reason: "*Because* \($0)") }
            },
            shortlist: { _, prompt in
                try self.ask(prompt)
                return self.numbers.map { .init(number: $0) }
            },
            suggest: { _, prompt in
                try self.ask(prompt)
                return self.titles
            })
    }
}

@Suite(.serialized)
@MainActor
struct PicksOnThePhone {

    private func requests(_ line: String) -> Int { MockStore.shared.requestLog.filter { $0 == line }.count }

    @Test("Turntable picks come from the phone, from your records, and are shared with the server")
    func turntable() async throws {
        let api = freshClient()
        let pretend = PretendModel()
        let model = TurntableModel(api: api, phoneModel: { pretend.model() })
        await model.load()
        await model.ask(" Mellow ")
        let picks = try #require(model.picks)
        #expect(picks.onPhone == true)
        #expect(picks.mood == "Mellow")
        #expect(picks.picks.count == 3)
        #expect(!picks.picks.contains { $0.item.title.contains("Talking Heads") }, "Letting go isn't suggested")
        #expect(picks.picks.first?.reason == "Because 1")
        #expect(requests("POST /turntable/ask") == 0)
        #expect(MockStore.shared.picks?.onPhone == true)

        let prompt = try #require(pretend.prompts.withLock { $0 }.first)
        #expect(prompt.contains("Mood: Mellow"))
        #expect(prompt.contains("Loved: Fleetwood Mac - Rumours"))
        #expect(prompt.contains("Miles Davis - Kind of Blue (1959)"))
        #expect(prompt.contains("never played"))
    }

    @Test("Each ask reads the library again")
    func freshLibrary() async throws {
        let pretend = PretendModel()
        let model = TurntableModel(api: freshClient(), phoneModel: { pretend.model() })
        await model.ask("")
        MockStore.shared.update { $0.append(PreviewData.item("Sade - Diamond Life", .vinyl, status: "owned", rating: 5)) }
        await model.ask("")
        let prompts = pretend.prompts.withLock { $0 }
        #expect(prompts.count == 2)
        #expect(!prompts[0].contains("Diamond Life"))
        #expect(prompts[1].contains("Diamond Life"))
    }

    @Test("When the phone can't pick, the server does")
    func fallsBack() async {
        let model = TurntableModel(api: freshClient(), pollInterval: .milliseconds(10),
                                   phoneModel: { PretendModel(refuses: true).model() })
        await model.ask("Mellow")
        #expect(model.picks?.picks.count == 3)
        #expect(model.picks?.onPhone != true)
        #expect(requests("POST /turntable/ask") == 1)
    }

    @Test("A phone that takes too long gives way to the server")
    func tooSlow() async {
        let slow = PhoneModel(
            promptLimit: 9_000,
            // Never notices it was cancelled.
            pick: { _, _, _ in
                await Task.detached { try? await Task.sleep(for: .seconds(3)) }.value
                return []
            },
            shortlist: { _, _ in [] }, suggest: { _, _ in [] })
        let model = TurntableModel(api: freshClient(), pollInterval: .milliseconds(10),
                                   phoneModel: { slow }, phoneTimeout: .milliseconds(50))
        await model.ask("")
        #expect(model.picks?.picks.count == 3)
        #expect(model.picks?.onPhone != true)
        #expect(!model.isPicking)
    }

    @Test("Watch picks come from the list and from titles a catalog really has")
    func watch() async throws {
        let api = freshClient()
        let pretend = PretendModel(titles: [
            .init(title: "The Mandalorian", creator: "Jon Favreau", year: 2019),
            .init(title: "Andor", creator: "Tony Gilroy", year: 2022),
            .init(title: "A Show That Never Was", creator: "Nobody", year: 2020),
        ])
        let model = WatchModel(api: api, phoneModel: { pretend.model() })
        model.kind = .show
        await model.ask("Something light")
        let result = try #require(model.result)
        #expect(result.onPhone == true)
        #expect(requests("POST /watch/ask") == 0)
        let mine = result.picks.filter { $0.itemId != nil }
        #expect(Set(mine.map(\.title)) == ["Severance", "Andor"])
        let new = result.picks.filter { $0.itemId == nil }
        #expect(Set(new.map(\.title)) == ["The Mandalorian", "Dark Matter"], "Made up and owned titles are dropped")

        let later = WatchModel(api: api)
        await later.load()
        #expect(later.result?.picks.count == result.picks.count)
        #expect(later.result?.onPhone == true)
    }

    @Test("Recommendations are made on the phone, and one you wave off stays gone")
    func recommendations() async throws {
        let api = freshClient()
        let pretend = PretendModel()
        let model = ServerPicksModel(api: api, phoneModel: { pretend.model() })
        await model.load()
        #expect(!model.onPhone)
        await model.refresh()
        #expect(model.onPhone)
        #expect(!model.isRefreshing)
        #expect(requests("POST /recommendations/refresh") == 0)
        let titles = Set(model.response?.recommendations.map(\.title) ?? [])
        #expect(titles == ["Fleetwood Mac - Tusk", "Fleetwood Mac - Tango in the Night", "Dark Matter"],
                "Records by artists you love, without the one you own")

        let show = try #require(model.response?.recommendations.first { $0.mediaType == .show })
        await model.dismiss(show, as: .notInterested)
        let later = ServerPicksModel(api: api)
        await later.load()
        #expect(later.response?.recommendations.contains { $0.id == show.id } == false)
        #expect(later.response?.recommendations.count == 2)
        await model.notices.undoCurrent()
        #expect(model.response?.recommendations.count == 3)
    }

    @Test("Signing out clears picks made on the phone")
    func signOut() async {
        let api = freshClient()
        let model = TurntableModel(api: api, phoneModel: { PretendModel().model() })
        await model.ask("")
        #expect(KeptOnPhone<SavedPicks>(key: "turntable").value != nil)
        await AuthStore(api: api).signOut()
        #expect(KeptOnPhone<SavedPicks>(key: "turntable").value == nil)
    }

    @Test("A long list is read in parts, and every line is seen")
    func longList() async throws {
        let pretend = PretendModel(numbers: [1, 2, 99, 2])
        let lines = (0..<60).map { "Record number \($0) with a fairly long name to fill the line up" }
        let choices = try await PhonePicker.choose(
            .few, from: lines, question: "Mood: any", instructions: "Pick.", using: pretend.model(promptLimit: 1_800))
        #expect(choices.count == 2, "Numbers off the list and repeats are dropped")
        let prompts = pretend.prompts.withLock { $0 }
        #expect(prompts.count > 2)
        #expect(prompts.allSatisfy { $0.count <= 1_800 })
        let shown = prompts.dropLast().joined(separator: "\n")
        #expect(lines.allSatisfy { shown.contains($0 + "\n") || shown.hasSuffix($0) })
    }

    @Test("A mood with a button only chooses from records that sound like it")
    func suitsTheMood() async throws {
        func record(_ i: Int, _ style: String?) -> CollectionItem {
            PreviewData.item("\(style ?? "Plain") \(i)", .vinyl, status: "owned",
                             metadata: style.map { ["styles": .array([.string($0)])] } ?? [:])
        }
        let items = (0..<10).map { record($0, "Funk") } + (0..<10).map { record($0, "Ambient") } + [record(0, nil)]
        let records = items.map {
            TurntableRecord(id: $0.id, title: $0.title, artist: "", imageUrl: nil, lastPlayedAt: nil, suggestable: true)
        }
        let pretend = PretendModel()
        _ = try await PhoneTurntable.pick(for: "Upbeat", from: records, library: Library(items: items), using: pretend.model())
        let prompt = try #require(pretend.prompts.withLock { $0 }.last)
        let list = prompt.components(separatedBy: "The list:").last ?? ""
        #expect(list.contains("Funk 3"))
        #expect(list.contains("Plain 0"), "Nobody labelled it, so it still gets a chance")
        #expect(!list.contains("Ambient"))
    }

    @Test("When the number and the title disagree, the title wins")
    func titleWins() async throws {
        let lines = ["Alpha", "Bravo", "Charlie"]
        let model = PhoneModel(
            promptLimit: 9_000,
            pick: { _, prompt, _ in
                let numbered = prompt.components(separatedBy: "\n").first { $0.hasSuffix(". Alpha") } ?? ""
                let right = Int(numbered.prefix(1)) ?? 0
                return [.init(number: right % 3 + 1, title: "Alpha", reason: "Yes")]
            },
            shortlist: { _, _ in [] }, suggest: { _, _ in [] })
        let choices = try await PhonePicker.choose(.few, from: lines, question: "", instructions: "", using: model)
        #expect(choices.map(\.index) == [0])
    }

    @Test("A list line copied into the reason is taken off")
    func copiedReason() {
        let line = "Curtis Mayfield - Super Fly (1972) · Funk · never played"
        #expect(PhonePicker.cleaned("\(line) — a vibrant, overlooked groove.", line: line) == "A vibrant, overlooked groove.")
        #expect(PhonePicker.cleaned(line, line: line).isEmpty)
        #expect(PhonePicker.cleaned("Super Fly · Funk · never played", line: line).isEmpty)
        #expect(PhonePicker.cleaned("Loved: Dune", line: line).isEmpty)
        #expect(PhonePicker.cleaned("*Warm* and loose.", line: line) == "Warm and loose.")
    }

    @Test("A named title matches the release nearest its year, and a wrong year still finds it")
    func matching() {
        let results = ["1984", "2021"].map {
            SearchResult(externalId: $0, title: "Dune", subtitle: nil, imageUrl: nil, mediaType: "movie", year: $0, metadata: [:])
        }
        func match(_ title: String, _ year: Int) -> String? {
            PhoneCatalog.match(.init(title: title, creator: "", year: year), in: results, type: .movie)?.externalId
        }
        #expect(match("Dune", 2021) == "2021")
        #expect(match("Dune", 2003) == "1984")
        #expect(match("Dune Messiah", 2021) == nil)
    }

    @Test("The taste summary covers the whole library and stays in its limit")
    func taste() {
        let library = Library(items: MockFixtures.items)
        let taste = library.taste(for: MediaType.allCases, limit: 2_000)
        #expect(taste.count <= 2_000 + 20)
        #expect(taste.contains("Loved: Andor"))
        #expect(taste.contains("Didn't finish: Castle Rock"))
        #expect(taste.contains("Letting go: Talking Heads"))
        #expect(!taste.contains("Memoirs of a Geisha"), "Wanted isn't owned")
    }
}

@Suite(.serialized)
@MainActor
struct AuthStoreAgainstMock {

    @Test("Opening the app with the server down keeps you signed in")
    func offlineLaunchKeepsSession() async {
        _ = freshClient()
        let config = URLSessionConfiguration.ephemeral
        config.protocolClasses = [OfflineURLProtocol.self]
        let api = APIClient(session: URLSession(configuration: config))
        let auth = AuthStore(api: api)
        await auth.bootstrap()
        guard case .unreachable = auth.state else { Issue.record("Got \(auth.state)"); return }
        #expect(await api.hasSession)
    }

    @Test("Losing the connection during a token refresh keeps the tokens")
    func offlineRefreshKeepsSession() async {
        _ = freshClient()
        let config = URLSessionConfiguration.ephemeral
        config.protocolClasses = [RefreshFailsURLProtocol.self]
        let api = APIClient(session: URLSession(configuration: config))
        await #expect(throws: APIError.self) { _ = try await api.collectionStats() }
        #expect(await api.hasSession)
    }

    @Test("A session the server turns down goes to sign in")
    func rejectedSessionSignsOut() async {
        let api = freshClient()
        Keychain.set("stale", for: .accessToken)
        Keychain.set("also-stale", for: .refreshToken)
        let auth = AuthStore(api: api)
        await auth.bootstrap()
        #expect(auth.state == .signedOut)
    }
}

@Suite(.serialized)
@MainActor
struct SearchModelAgainstMock {

    @Test("Results already on the shelf are marked owned, new ones are not")
    func ownedMarking() async {
        let api = freshClient()
        let model = SearchModel(api: api)
        model.query = "fleetwood"
        #expect(await eventually { model.results.count == 3 })

        let rumours = model.results.first { $0.title == "Fleetwood Mac - Rumours" }
        let tusk = model.results.first { $0.title == "Fleetwood Mac - Tusk" }
        #expect(rumours.map(model.isOwned) == true, "Rumours is on the shelf (same Discogs id)")
        #expect(tusk.map(model.isOwned) == false)

        if let tusk {
            await model.add(tusk)
            #expect(model.isOwned(tusk))
            #expect(model.addError == nil)
        }
    }

    @Test("Adding uses the status and rating that were picked")
    func addWithChoices() async throws {
        let model = SearchModel(api: freshClient())
        model.query = "tusk"
        #expect(await eventually { !model.results.isEmpty })
        await model.add(try #require(model.results.first), status: .wishlist, rating: 4)
        let added = try #require(MockStore.shared.items.first { $0.title == "Fleetwood Mac - Tusk" })
        #expect(added.status == "wishlist")
        #expect(added.rating == 4)
    }

    @Test("Audiobooks on the shelf count as owned for book results")
    func sharedSourceOwnership() async {
        let audiobook = PreviewData.item("Fire & Blood", .audiobook, status: "completed")
        let owned = CollectionItem(
            id: audiobook.id, userId: audiobook.userId, mediaType: .audiobook,
            externalId: MockFixtures.searchResults.first { $0.title == "Fire & Blood" }?.externalId,
            title: audiobook.title, imageUrl: nil, metadata: [:], rating: nil, status: "completed",
            notes: nil, tags: [], isFavorite: false, addedAt: .now, updatedAt: .now, addedByName: nil)
        let api = freshClient(items: [owned])
        let model = SearchModel(api: api)
        model.mediaType = .book
        model.query = "fire"
        #expect(await eventually { !model.results.isEmpty })
        let fire = model.results.first { $0.title == "Fire & Blood" }
        #expect(fire.map(model.isOwned) == true)
    }
}

@Suite(.serialized)
@MainActor
struct RecommendationModelAgainstMock {

    @Test("Seeds from 4+ star vinyl and books, never suggests what's owned")
    func buildsSuggestions() async {
        let api = freshClient()
        let model = RecommendationModel(api: api)
        await model.loadIfNeeded()
        #expect(model.phase == .ready)
        #expect(!model.suggestions.isEmpty)

        let owned = Set(MockFixtures.items.map { $0.title.lowercased() })
        for s in model.suggestions {
            #expect(!owned.contains(s.result.title.lowercased()), "\(s.result.title) is already on the shelf")
            #expect(!s.reason.isEmpty)
        }
        let titles = model.suggestions.map(\.result.title)
        #expect(titles.contains("Fleetwood Mac - Tusk"))
        #expect(titles.contains("Fire & Blood"))
        #expect(!titles.contains("Fleetwood Mac - Rumours"))
    }

    @Test("Interleaves seeds so one artist doesn't fill the row")
    func interleaves() async {
        let api = freshClient()
        let model = RecommendationModel(api: api)
        await model.loadIfNeeded()
        let seeds = model.suggestions.prefix(3).map(\.seedTitle)
        #expect(Set(seeds).count >= 2, "First three should come from at least two seeds: \(seeds)")
    }

    @Test("No ratings and nothing recent to seed from asks for ratings")
    func needsRatings() async {
        let api = freshClient(items: [PreviewData.item("Unrated Movie", .movie, status: "watched")])
        let model = RecommendationModel(api: api)
        await model.loadIfNeeded()
        #expect(model.phase == .needsRatings)
        #expect(model.suggestions.isEmpty)
    }

    @Test("A load that's cut off can be run again")
    func cancelledLoadRecovers() async {
        let model = RecommendationModel(api: freshClient())
        let first = Task { await model.loadIfNeeded() }
        first.cancel()
        await first.value
        #expect(model.phase == .idle)

        await model.loadIfNeeded()
        #expect(model.phase == .ready)
        #expect(!model.suggestions.isEmpty)
    }

    @Test("A refresh that's cut off keeps the suggestions and stops loading")
    func cancelledRefreshKeepsSuggestions() async {
        let model = RecommendationModel(api: freshClient())
        await model.loadIfNeeded()
        let before = Set(model.suggestions.map(\.id))

        let refresh = Task { await model.refresh() }
        refresh.cancel()
        await refresh.value
        #expect(model.phase == .ready)
        #expect(Set(model.suggestions.map(\.id)) == before)
    }

    @Test("Adding a suggestion posts it with the type's default status")
    func addSuggestion() async {
        let api = freshClient()
        let model = RecommendationModel(api: api)
        await model.loadIfNeeded()
        guard let pick = model.suggestions.first(where: { $0.mediaType == .vinyl }) else {
            Issue.record("No vinyl suggestion to add")
            return
        }
        await model.add(pick)
        #expect(model.addedIDs.contains(pick.id))
        #expect(model.addError == nil)
        let added = MockStore.shared.items.first { $0.title == pick.result.title }
        #expect(added?.status == "owned")
    }
}

@Suite(.serialized)
@MainActor
struct ForYouAgainstMock {

    @Test("Asking polls until the picks are done, then they're there next time")
    func ask() async {
        let api = freshClient()
        let model = WatchModel(api: api, pollInterval: .milliseconds(10))
        model.kind = .movie
        await model.ask("  Something light ")
        #expect(model.result?.prompt == "Something light")
        #expect(model.result?.picks.map(\.title) == ["Severance", "Green Room"])
        #expect(!model.isPicking)

        let later = WatchModel(api: api)
        await later.load()
        #expect(later.result?.picks.count == 2)
        #expect(later.kind == .movie)
    }

    @Test("A new pick goes on Up Next and keeps its place")
    func addToUpNext() async throws {
        let model = WatchModel(api: freshClient(), pollInterval: .milliseconds(10))
        await model.ask("")
        let pick = try #require(model.result?.picks.last)
        await model.addToUpNext(pick)
        let added = try #require(MockStore.shared.items.first { $0.title == "Green Room" })
        #expect(added.status == "want_to_watch")
        #expect(model.result?.picks.last?.itemId == added.id)
        #expect(model.result?.picks.last?.id == pick.id)
    }

    @Test("Not interested drops a pick, and Undo puts it back where it was")
    func notInterested() async throws {
        let model = WatchModel(api: freshClient(), pollInterval: .milliseconds(10))
        await model.ask("")
        let pick = try #require(model.result?.picks.first)
        await model.notInterested(pick)
        #expect(model.result?.picks.map(\.title) == ["Green Room"])
        #expect(MockStore.shared.discovery { $0.dismissed } == [pick.id])

        await model.notices.undoCurrent()
        #expect(model.result?.picks.first?.id == pick.id)
        #expect(MockStore.shared.discovery { $0.dismissed }.isEmpty)
    }

    @Test("Server picks load, refresh in the background, and settle")
    func refreshPicks() async {
        let model = ServerPicksModel(api: freshClient(), pollInterval: .milliseconds(10))
        await model.load()
        #expect(model.response?.recommendations.count == 2)
        await model.refresh()
        #expect(model.isRefreshing)
        await model.followRefresh()
        #expect(!model.isRefreshing)
    }

    @Test("Adding a server pick takes it off the shelf; already seen does too, with Undo")
    func addAndDismiss() async throws {
        let model = ServerPicksModel(api: freshClient())
        await model.load()
        let vinyl = try #require(model.response?.recommendations.first { $0.mediaType == .vinyl })
        await model.add(vinyl)
        #expect(MockStore.shared.items.first { $0.title == vinyl.title }?.status == "wishlist")
        #expect(model.response?.recommendations.map(\.title) == ["The Expanse"])

        let show = try #require(model.response?.recommendations.first)
        await model.dismiss(show, as: .seen)
        #expect(model.response?.recommendations.isEmpty == true)
        await model.notices.undoCurrent()
        #expect(model.response?.recommendations.map(\.title) == ["The Expanse"])
    }
}

@Suite(.serialized)
@MainActor
struct ComingSoonAgainstMock {

    private func loaded(_ type: MediaType = .show) async -> ComingSoonModel {
        let model = ComingSoonModel(api: freshClient())
        await model.show(type)
        return model
    }

    @Test("Best match first, or date order")
    func order() async {
        let model = await loaded()
        #expect(model.items.map(\.title) == ["Star Crossed", "Out Already", "Next Week's Show"])
        model.order = .date
        #expect(model.items.map(\.title) == ["Out Already", "Next Week's Show", "Star Crossed"])
    }

    @Test("Add and download puts it on Up Next and asks Seerr")
    func addAndDownload() async throws {
        let model = await loaded()
        let item = try #require(model.items.first)
        #expect(await model.add(item, download: true))
        let added = try #require(MockStore.shared.items.first { $0.title == item.title })
        #expect(added.status == "want_to_watch")
        #expect(MockStore.shared.discovery { $0.downloads[added.id] } == .requested)
        #expect(model.items.first?.itemId == added.id)
        #expect(model.notices.current?.text == "Added Star Crossed to Up Next and requested it")
    }

    @Test("Not interested hides it, and Undo brings it back")
    func notInterested() async throws {
        let model = await loaded()
        let item = try #require(model.items.first)
        await model.notInterested(item)
        #expect(!model.items.contains { $0.id == item.id })
        await model.notices.undoCurrent()
        #expect(model.items.contains { $0.id == item.id })
    }

    @Test("Dropping every service empties the shelf")
    func services() async {
        let model = await loaded()
        #expect(model.selectedServices.map(\.name) == ["Netflix"])
        #expect(await model.choose([]))
        #expect(model.selectedServices.isEmpty)
        #expect(model.items.isEmpty)
    }
}

@Suite(.serialized)
@MainActor
struct KidsAgainstMock {

    private func result(_ title: String) throws -> SearchResult {
        try #require(MockFixtures.searchResults.first { $0.title == title })
    }

    @Test("Only admins ask for the shelf, and it carries the name you give it")
    func shelf() async throws {
        let model = KidsModel(api: freshClient())
        await model.loadShelf(isAdmin: false)
        #expect(!model.isEnabled)
        #expect(!MockStore.shared.requestLog.contains("GET /kids"))
        await model.loadShelf(isAdmin: true)
        #expect(model.isEnabled)
        #expect(model.name == "Sam")
        #expect(model.possessive == "Sam’s")
        try await model.rename(to: " Ana & Leo ")
        #expect(model.name == "Ana & Leo")

        MockStore.shared.discovery { $0.kidsName = "Kids" }
        let unnamed = KidsModel(api: APIClient(session: MockServer.session()))
        await unnamed.loadShelf(isAdmin: true)
        #expect(unnamed.possessive == "Kids’")
    }

    @Test("Adding a show downloads it by itself and stays off your own shelf")
    func addDownloads() async throws {
        let model = KidsModel(api: freshClient())
        let andor = try result("Andor")
        #expect(await model.add(andor, as: .show))
        let item = try #require(model.items.first)
        #expect(model.entries[item.id]?.state == .requested)
        #expect(model.contains(andor, as: .show))
        #expect(!MockStore.shared.items.contains { $0.externalId == andor.externalId })
        #expect(!MockStore.shared.requestLog.contains { $0.hasPrefix("POST /collection") })

        await model.load()
        #expect(model.items.map(\.id) == [item.id])
        #expect(model.entries[item.id]?.state == .requested)
    }

    @Test("A title in the main library isn't downloaded again, and says so")
    func elsewhere() async throws {
        let model = KidsModel(api: freshClient())
        let movie = try result("Booksmart")
        MockStore.shared.discovery { _ = $0.mainLibrary.insert(movie.externalId) }
        _ = await model.add(movie, as: .movie)
        #expect(model.entries.values.map(\.state) == [.elsewhere])
        #expect(model.notices.current?.text.contains("main library") == true)
    }

    @Test("A download that fails keeps the title, and can be tried again")
    func retry() async throws {
        let model = KidsModel(api: freshClient())
        MockStore.shared.discovery { $0.kidsError = "Couldn't reach Seerr" }
        #expect(await model.add(try result("Andor"), as: .show))
        let id = try #require(model.items.first?.id)
        #expect(model.entries[id]?.state == DownloadState.none)
        await model.download(id)
        #expect(model.requestErrors[id] == "Couldn't reach Seerr")

        MockStore.shared.discovery { $0.kidsError = nil }
        await model.download(id)
        #expect(model.entries[id]?.state == .requested)
        #expect(model.requestErrors[id] == nil)
    }

    @Test("Books have no download, filters narrow the shelf, and removing takes one off")
    func booksFilterRemove() async throws {
        let model = KidsModel(api: freshClient())
        _ = await model.add(try result("Children of Dune"), as: .book)
        _ = await model.add(try result("Andor"), as: .show)
        #expect(model.entries.count == 1)
        model.filter = .book
        #expect(model.shown(matching: "").map(\.title) == ["Children of Dune"])
        #expect(model.shown(matching: "andor").isEmpty)
        #expect(await model.remove(try #require(model.shown(matching: "").first)))
        #expect(model.items.map(\.title) == ["Andor"])
    }
}

@Suite(.serialized)
@MainActor
struct DownloadsAgainstMock {

    private func fixture(_ title: String) throws -> CollectionItem {
        try #require(MockFixtures.items.first { $0.title == title })
    }

    @Test("States and progress come back per item, and only for Up Next titles")
    func states() async throws {
        let model = DownloadsModel(api: freshClient())
        let (documentary, show, watched) = (try fixture("Documentary Now!"), try fixture("Severance"), try fixture("Superbad"))
        await model.refresh([documentary.id, show.id, watched.id])
        #expect(model.entries[documentary.id]?.state == .downloading)
        #expect(model.entries[documentary.id]?.progress?.percent == 42)
        #expect(model.entries[show.id]?.state == DownloadState.none)
        #expect(model.entries[watched.id] == nil)
        #expect(model.fixEnabled)

        await model.request(show.id)
        #expect(model.entries[show.id]?.state == .requested)
    }

    @Test("More than the server takes at once goes in batches")
    func batches() async {
        let model = DownloadsModel(api: freshClient())
        await model.refresh((0..<150).map { _ in UUID() })
        #expect(MockStore.shared.requestLog.filter { $0 == "POST /downloads/status" }.count == 2)
    }

    @Test("A request that fails says why")
    func requestFails() async throws {
        let model = DownloadsModel(api: freshClient())
        let watched = try fixture("Superbad")
        await model.request(watched.id)
        #expect(model.errors[watched.id] == "Only Up Next movies and shows can be downloaded.")
        #expect(model.requesting.isEmpty)
    }

    @Test("A fix only suggests until Apply, then reports what it did")
    func fix() async throws {
        let api = freshClient()
        let show = try fixture("Severance")
        MockStore.shared.discovery { $0.downloads[show.id] = .stuck }
        let model = FixModel(itemID: show.id, api: api, pollInterval: .milliseconds(10))
        await model.start()
        #expect(model.canApply)
        #expect(!MockStore.shared.requestLog.contains { $0.hasSuffix("/apply") })

        await model.apply()
        #expect(model.job?.status == .applied)
        #expect(model.job?.results.map(\.ok) == [true])
        #expect(model.didRun)
    }

    @Test("Fixing something that isn't stuck says so")
    func fixNotStuck() async throws {
        let model = FixModel(itemID: try fixture("Severance").id, api: freshClient(), pollInterval: .milliseconds(10))
        await model.start()
        #expect(model.error == "This download isn't stuck anymore.")
        #expect(!model.isBusy)
    }
}

@Suite(.serialized)
@MainActor
struct YearReviewAgainstMock {

    @Test("Dates move things in and out of the year")
    func addAndRemove() async throws {
        let model = YearReviewModel(api: freshClient())
        await model.load()
        #expect(model.dated.flatMap(\.items).map(\.title) == ["Superbad"])
        #expect(model.totalsLine == "1 Movies")

        let game = try #require(model.fromImport.flatMap(\.items).first { $0.title == "Hades" })
        #expect(!model.isDated(game))
        await model.setMonth(1, for: game)
        #expect(model.isDated(game))
        let dated = try #require(model.dated.flatMap(\.items).first { $0.id == game.id })
        #expect(dated.finishedAt.map(YearReviewModel.month(of:)) == 1)

        await model.remove(dated)
        #expect(!model.isDated(game))
    }

    @Test("Stops at this year")
    func noFuture() async {
        let model = YearReviewModel(api: freshClient())
        await model.show(model.thisYear + 1)
        #expect(model.year == model.thisYear)
        await model.show(model.thisYear - 1)
        #expect(model.year == model.thisYear - 1)
        #expect(model.totalsLine == "Nothing in this year yet.")
    }
}

}

@Suite(.serialized)
@MainActor
struct RecordModelAgainstMock {

    @Test("Playing this logs a play the item shows, and Undo takes it back")
    func play() async throws {
        let api = freshClient()
        let model = RecordModel(api: api)
        let item = try await api.collectionItem(MockFixtures.rumoursID)
        #expect(item.playCount == 0)
        var reloads = 0
        await model.play(item) { reloads += 1 }
        #expect(try await api.collectionItem(item.id).playCount == 1)
        #expect(model.notices.current?.text == "Logged Fleetwood Mac - Rumours")
        await model.notices.undoCurrent()
        #expect(try await api.collectionItem(item.id).playCount == 0)
        #expect(reloads == 2)
    }

    @Test("A digital copy goes from none to requested")
    func digitalCopy() async throws {
        let api = freshClient()
        let model = RecordModel(api: api)
        let item = try await api.collectionItem(MockFixtures.rumoursID)
        await model.refreshCopy(of: item.id)
        #expect(model.copy == DownloadState.none)
        await model.requestCopy(of: item) {}
        #expect(model.copy == .requested)
        #expect(model.notices.current?.text == "Looking for a digital copy of Fleetwood Mac - Rumours")
    }
}

@Suite(.serialized)
@MainActor
struct CustomFieldsAgainstMock {

    @Test("Add, refuse a duplicate, delete")
    func roundTrip() async throws {
        let model = CustomFieldsModel(api: freshClient())
        #expect(await model.add(name: "Vinyl Color", type: "select", options: "Red, Black", mediaTypes: [.vinyl]))
        let field = try #require(model.fields.first)
        #expect(field.fieldKey == "vinyl_color")
        #expect(field.options == ["Red", "Black"])
        #expect(field.mediaTypes == ["vinyl"])
        #expect(await model.add(name: "vinyl color", type: "text", options: "", mediaTypes: []) == false)
        #expect(model.error?.contains("already exists") == true)
        await model.delete(field)
        #expect(model.fields.isEmpty)
    }
}
