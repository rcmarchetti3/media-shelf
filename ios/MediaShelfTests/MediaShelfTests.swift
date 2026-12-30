// MediaShelfTests.swift
// Pure model tests: no network, no Keychain, no shared state. These run in
// parallel with everything else.

import Foundation
import os
import Testing
@testable import MediaShelf

struct ItemStatusTests {
    @Test("Every known raw value round-trips")
    func rawValuesRoundTrip() {
        for raw in ["owned", "wishlist", "reading", "in_progress", "completed", "dropped", "watched", "want_to_watch", "watching",
                    "playing", "want_to_play", "beat", "letting_go"] {
            let status = ItemStatus(rawValue: raw)
            #expect(status.rawValue == raw)
            if case .other = status { Issue.record("\(raw) decoded as .other") }
        }
    }

    @Test("Unknown statuses survive as .other with a readable label")
    func unknownStatus() {
        let status = ItemStatus(rawValue: "on_loan_to_sam")
        #expect(status.rawValue == "on_loan_to_sam")
        #expect(status.label == "On Loan To Sam")
        #expect(status.glow == nil)
    }

    @Test("Glow semantics match the web: done green, in progress blue, wishlist magenta, dropped red")
    func glowGroups() {
        #expect(ItemStatus.completed.glow == ItemStatus.watched.glow)
        #expect(ItemStatus.reading.glow == ItemStatus.watching.glow)
        #expect(ItemStatus.wishlist.glow == ItemStatus.wantToWatch.glow)
        #expect(ItemStatus.completed.glow != ItemStatus.dropped.glow)
    }
}

struct MediaTypeTests {
    @Test("Statuses per type match statuses.ts")
    func statusesPerType() {
        #expect(MediaType.vinyl.statuses == [.owned, .wishlist, .lettingGo])
        #expect(MediaType.book.statuses == [.reading, .completed, .wishlist, .dropped])
        #expect(MediaType.audiobook.statuses == MediaType.book.statuses)
        #expect(MediaType.movie.statuses == [.watched, .wantToWatch])
        #expect(MediaType.documentary.statuses == MediaType.movie.statuses)
        #expect(MediaType.game.statuses == [.playing, .wantToPlay, .beat, .dropped])
        #expect(MediaType.show.statuses == [.watching, .completed, .wantToWatch, .dropped])
    }

    @Test("Default status is in the type's own list")
    func defaultStatusIsValid() {
        for type in MediaType.allCases {
            #expect(type.statuses.contains(type.defaultStatus), "\(type) defaults to a status it doesn't offer")
        }
    }

    @Test("Search endpoints collapse onto the five backend routes")
    func searchEndpoints() {
        #expect(Set(MediaType.allCases.map(\.searchEndpoint)) == ["vinyl", "books", "movies", "shows", "games"])
    }

    @Test("Square covers for discs, portrait for everything else")
    func coverAspects() {
        #expect(MediaType.vinyl.coverAspect == 1)
        #expect(MediaType.audiobook.coverAspect == 1)
        for type in [MediaType.book, .movie, .show, .documentary, .game] {
            #expect(type.coverAspect < 1)
        }
    }
}

struct JSONValueTests {
    private let decoder = JSONDecoder()

    @Test("Decodes the shapes the backend actually sends")
    func decodesMixedMetadata() throws {
        let json = #"{"year": "1977", "page_count": 368, "vote_average": 7.5, "genres": ["Rock", "Pop"], "ok": true, "gone": null}"#
        let value = try decoder.decode([String: JSONValue].self, from: Data(json.utf8))
        #expect(value["year"] == .string("1977"))
        #expect(value["page_count"] == .number(368))
        #expect(value["vote_average"]?.displayString == "7.5")
        #expect(value["page_count"]?.displayString == "368")
        #expect(value["genres"]?.displayString == "Rock, Pop")
        #expect(value["ok"]?.displayString == "Yes")
        #expect(value["gone"] == .null)
        #expect(value["gone"]?.displayString == nil)
    }

    @Test("intValue reads numbers and numeric strings, nothing else")
    func intValue() {
        #expect(JSONValue.number(3).intValue == 3)
        #expect(JSONValue.string("12").intValue == 12)
        #expect(JSONValue.string("twelve").intValue == nil)
        #expect(JSONValue.bool(true).intValue == nil)
    }

    @Test("Empty strings and objects don't render as rows")
    func emptyValuesHide() {
        #expect(JSONValue.string("").displayString == nil)
        #expect(JSONValue.object(["a": .string("b")]).displayString == nil)
        #expect(JSONValue.array([]).displayString == nil)
    }
}

struct APIErrorTests {
    @Test("FastAPI validation errors join their messages")
    func validationBody() throws {
        let json = #"{"detail": [{"loc": ["body", "username"], "msg": "field required"}, {"msg": "too short"}]}"#
        let body = try JSONDecoder().decode(FastAPIErrorBody.self, from: Data(json.utf8))
        #expect(body.message == "field required\ntoo short")
    }

    @Test("Plain detail strings pass through")
    func stringBody() throws {
        let body = try JSONDecoder().decode(FastAPIErrorBody.self, from: Data(#"{"detail": "Nope"}"#.utf8))
        #expect(body.message == "Nope")
        #expect(APIError.http(status: 400, detail: body.message).errorDescription == "Nope")
    }

    @Test("Status-only errors still say something")
    func statusOnly() {
        #expect(APIError.http(status: 503, detail: nil).errorDescription == "Server returned 503.")
    }
}

struct CollectionItemTests {
    @Test("Shows fall back to TMDB's seasons_count for the total")
    func seasonsFallback() {
        let item = PreviewData.item("Test", .show, status: "watching",
                                    metadata: ["seasons_count": .number(4), "current_season": .string("2")])
        #expect(item.currentSeason == 2)
        #expect(item.totalSeasons == 4)
    }

    @Test("Bad image URLs don't crash, they go nil")
    func imageURL() {
        let bad = PreviewData.item("Test", .book, status: nil, image: "not a url at all ://")
        #expect(bad.imageURL == nil)
        let good = PreviewData.item("Test", .book, status: nil, image: "https://example.com/a.jpg")
        #expect(good.imageURL?.host() == "example.com")
    }
}

@MainActor
struct AppRouterTests {
    @Test("Showing the shelf switches tabs and issues a fresh request every time")
    func showShelf() {
        let router = AppRouter()
        #expect(router.tab == .home)
        router.showShelf(.vinyl)
        let first = router.shelfRequest
        #expect(router.tab == .shelf)
        #expect(first?.mediaType == .vinyl)

        router.showShelf(.vinyl)
        #expect(router.shelfRequest?.id != first?.id, "Repeat taps must still fire")

        router.showShelf(nil)
        #expect(router.shelfRequest?.mediaType == nil)
    }

    @Test("Links the web app uses open the same place here")
    func parsesLinks() throws {
        let id = UUID()
        let cases: [(String, AppRouter.Link?)] = [
            ("https://shelf.marchettimedia.com/turntable?spin=\(id.uuidString.lowercased())", .turntable(spin: id)),
            ("mediashelf://turntable?spin=\(id.uuidString)", .turntable(spin: id)),
            ("https://shelf.marchettimedia.com/turntable", .turntable(spin: nil)),
            ("https://shelf.marchettimedia.com/turntable?spin=1", .turntable(spin: nil)),
            ("https://shelf.marchettimedia.com/collection/\(id.uuidString)", .item(id)),
            ("https://shelf.marchettimedia.com/collection", nil),
            ("https://shelf.marchettimedia.com/settings", nil),
        ]
        for (text, expected) in cases {
            #expect(AppRouter.link(from: try #require(URL(string: text))) == expected, "\(text)")
        }
    }

    @Test("A spin is handed over once")
    func spinIsTakenOnce() throws {
        let id = UUID()
        let router = AppRouter()
        router.open(try #require(URL(string: "mediashelf://turntable?spin=\(id.uuidString)")))
        #expect(router.tab == .turntable)
        #expect(router.takeSpin() == id)
        #expect(router.takeSpin() == nil)
    }
}

@MainActor
struct PlayedAgoTests {
    @Test("Counts calendar days, not 24-hour blocks")
    func calendarDays() throws {
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = try #require(TimeZone(identifier: "America/New_York"))
        func date(_ day: Int, _ hour: Int) throws -> Date {
            try #require(calendar.date(from: DateComponents(year: 2026, month: 12, day: day, hour: hour)))
        }
        let now = try date(24, 1)
        #expect(TurntableModel.playedAgo(try date(24, 0), now: now, calendar: calendar) == "today")
        #expect(TurntableModel.playedAgo(try date(23, 23), now: now, calendar: calendar) == "yesterday")
        #expect(TurntableModel.playedAgo(try date(12, 12), now: now, calendar: calendar) == "12 days ago")
    }
}

struct DateParsingTests {
    @Test("Reads every way the server writes a time", arguments: [
        "2026-04-03T21:42:38.123456", "2026-04-03T21:42:38.123456+00:00", "2026-04-03T21:42:38Z",
        "2026-04-03T21:42:38", "2026-04-03T17:42:38.123456-04:00",
    ])
    func parses(_ raw: String) throws {
        let date = try #require(APIClient.parseDate(raw))
        #expect(Int(date.timeIntervalSince1970) == 1_775_252_558)
    }
}

struct UpcomingTextTests {
    private func info(_ date: String, _ kind: UpcomingInfo.DateKind = .streaming, season: Int? = nil) -> UpcomingInfo {
        UpcomingInfo(date: date, dateKind: kind, services: ["Netflix"], season: season)
    }

    @Test("Dates read as local days, and today counts as out")
    func lines() throws {
        let calendar = Calendar.current
        let now = try #require(calendar.date(from: DateComponents(year: 2027, month: 1, day: 5, hour: 9)))
        #expect(info("2027-01-09").tag(now: now) == "Jan 9")
        #expect(info("2027-01-05").tag(now: now) == "Out now")
        #expect(info("2027-01-09", season: 2).line(now: now) == "Season 2 comes to Netflix on Saturday, January 9.")
        #expect(info("2027-01-09", season: 1).line(now: now) == "Comes to Netflix on Saturday, January 9.")
        #expect(info("2027-01-04", season: 2).line(now: now) == "Season 2 is out now on Netflix, since Monday, January 4.")
        #expect(info("2027-01-09", .theaters).line(now: now) == "Opens in theaters on Saturday, January 9. No Netflix date yet.")
        #expect(info("2027-01-09", season: 3).note == "Netflix · Season 3")
    }
}

struct TimeLeftTests {
    @Test("Queue times read like a person would say them")
    func timeLeft() {
        #expect(DownloadsModel.describeTimeLeft("07:50:29") == "About 7h 50m left")
        #expect(DownloadsModel.describeTimeLeft("1.02:00:00") == "About 1d 2h left")
        #expect(DownloadsModel.describeTimeLeft("00:12:01") == "About 12m left")
        #expect(DownloadsModel.describeTimeLeft("00:00:20") == "Finishing up")
        #expect(DownloadsModel.describeTimeLeft(nil) == nil)
    }
}

@MainActor
struct ServerPicksTextTests {
    @Test("Google Books HTML becomes plain text")
    func plainText() {
        #expect(ServerPicksModel.plainText("<p>One <b>bold</b> &amp; two.</p><p>I &lt;3 it</p>") == "One bold & two.\nI <3 it")
    }

    @Test("Model names drop the provider")
    func modelName() {
        #expect(ServerPicksModel.modelName("ollama:gemma3:12b") == "gemma3:12b")
        #expect(ServerPicksModel.modelName(nil) == "AI")
    }

    @Test("Records get a line of facts")
    func vinylFacts() {
        let facts = ServerPicksModel.vinylFacts(["genres": .array([.string("Jazz")]), "label": .string("Blue Note"),
                                                 "tracklist": .array([.string("a"), .string("b")])])
        #expect(facts == "Jazz · Blue Note · 2 tracks")
    }
}

@MainActor
struct ItemEditsTests {
    private let show = PreviewData.item("Test", .show, status: "want_to_watch", metadata: [
        "genre": .array([.string("Drama"), .string("Crime")]), "episodes": .number(24),
        "cast": .array([.object(["name": .string("Someone")])]), "seasons_count": .number(2),
    ])

    @Test("Opening and saving without a change sends nothing")
    func untouched() {
        let book = PreviewData.item("Test", .book, status: "completed", metadata: ["authors": .array([.string("Le Guin, Ursula")])])
        #expect(ItemEdits(item: book).patch().isEmpty)
    }

    @Test("Ticking seasons moves the status along, and only a finished show is completed")
    func seasons() {
        var edits = ItemEdits(item: show, liveSeasons: 3)
        #expect(edits.seasonCount == 3, "TMDB's newer count wins")
        edits.toggleSeason(1)
        #expect(edits.status == .watching)
        edits.toggleSeason(2)
        edits.toggleSeason(3)
        #expect(edits.status == .completed)
        edits.toggleSeason(3)
        #expect(edits.status == .watching)

        guard case .object(let metadata)? = edits.patch()["metadata"] else {
            Issue.record("No metadata in the patch")
            return
        }
        #expect(metadata["seasons_watched"] == .array([.number(1), .number(2)]))
        #expect(metadata["total_seasons"] == .number(3))
        #expect(metadata["cast"] == show.metadata["cast"], "What the form can't show is left alone")
        #expect(ItemEdits.suggestedStatus(from: .dropped, watched: 2, total: 2) == .dropped)
    }

    @Test("Details keep their kind, blanks and removals go, new names become keys")
    func fields() {
        var edits = ItemEdits(item: show)
        edits.setText("Drama, Mystery", for: "genre")
        edits.setText("30", for: "episodes")
        edits.removeField("seasons_count")
        // #expect can't call a mutating method, so add first and check after.
        let addedNew = edits.addField(named: "Vinyl Color", value: "Red")
        let addedShown = edits.addField(named: "genre", value: "x")
        let addedHidden = edits.addField(named: "cast", value: "x")
        #expect(addedNew)
        #expect(!addedShown)
        #expect(!addedHidden)
        guard case .object(let metadata)? = edits.patch()["metadata"] else {
            Issue.record("No metadata in the patch")
            return
        }
        #expect(metadata["genre"] == .array([.string("Drama"), .string("Mystery")]))
        #expect(metadata["episodes"] == .number(30))
        #expect(metadata["seasons_count"] == nil)
        #expect(metadata["vinyl_color"] == .string("Red"))
    }

    @Test("A finished date is sent as noon in New York, and only when the day changed")
    func finished() throws {
        var item = show
        let finishedAt: Date = try #require(APIClient.parseDate("2026-04-04T03:30:00Z"))
        item.finishedAt = finishedAt
        var edits = ItemEdits(item: item)
        #expect(edits.finishedOn.map(ItemEdits.dayString) == "2026-04-03", "Still the 3rd in New York")
        #expect(edits.patch()["finished_at"] == nil)
        edits.finishedOn = nil
        #expect(edits.patch()["finished_at"] == .null)
        edits.finishedOn = ItemEdits.localDay(try #require(APIClient.parseDate("2026-05-10T16:00:00Z")))
        #expect(edits.patch()["finished_at"] == .string("2026-05-10T16:00:00Z"))
    }

    @Test("The line under the title matches the web's")
    func metaLine() {
        #expect(show.metaLine == "Drama, Crime · 2 seasons")
        let documentary = PreviewData.item("Test", .documentary, status: nil, metadata: ["genre": .string("Documentary, Music")])
        #expect(documentary.metaLine == "Music")
    }

    @Test("Custom field keys follow the server's rule")
    func customFieldKeys() {
        #expect(CustomFieldsModel.key(for: " Vinyl  Color! ") == "vinyl_color")
        #expect(CustomFieldsModel.key(for: "2nd copy") == nil)
    }
}

// MARK: - Home Screen widget

/// Answers like the server's public Turntable routes. The ask is ready on the second look.
private final class PublicTurntableURLProtocol: URLProtocol {
    static let looks = OSAllocatedUnfairLock(initialState: 0)

    override class func canInit(with request: URLRequest) -> Bool { true }
    override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
    override func startLoading() {
        guard let url = request.url else { return }
        let body: String
        switch (request.httpMethod, url.lastPathComponent) {
        case ("POST", "ask"): body = #"{"job_id": "job1"}"#
        case (_, "job1"):
            let look = Self.looks.withLock { $0 += 1; return $0 }
            body = #"{"status": "\#(look < 2 ? "pending" : "done")", "picks": []}"#
        default: body = "{}"
        }
        guard let response = HTTPURLResponse(url: url, statusCode: 200, httpVersion: "HTTP/1.1", headerFields: nil) else { return }
        client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
        client?.urlProtocol(self, didLoad: Data(body.utf8))
        client?.urlProtocolDidFinishLoading(self)
    }
    override func stopLoading() {}
}

@MainActor
struct TurntableWidgetTests {
    @Test("The public feed decodes, and its links open the right screens")
    func picksAndLinks() throws {
        let id = UUID()
        let json = """
        {"mood": "Mellow", "created_at": "2026-12-24T20:00:00+00:00", "fallback": false, "message": null, "recent": [],
         "picks": [{"id": "\(id.uuidString.lowercased())", "title": "Rumours", "artist": "Fleetwood Mac", "year": 1977,
                    "image_url": "https://i.discogs.com/a.jpg", "last_played_at": null, "reason": "It's been a while."}]}
        """
        let pick = try #require(try WidgetPicks.decode(Data(json.utf8)).picks.first)
        #expect(pick.title == "Rumours")
        #expect(pick.imageURL?.host() == "i.discogs.com")
        #expect(AppRouter.link(from: pick.itemLink) == .item(id))
        #expect(AppRouter.link(from: pick.spinLink) == .turntable(spin: id))
        #expect(AppRouter.link(from: WidgetLinks.turntable) == .turntable(spin: nil), "A plain tap must not log a play")
    }

    @Test("Asking for new picks waits until they're ready")
    func asks() async throws {
        PublicTurntableURLProtocol.looks.withLock { $0 = 0 }
        let config = URLSessionConfiguration.ephemeral
        config.protocolClasses = [PublicTurntableURLProtocol.self]
        let api = WidgetTurntableAPI(base: try #require(URL(string: "https://shelf.test/api/v1/public/now")),
                                     session: URLSession(configuration: config))
        #expect(try await api.ask(mood: "Mellow", pollEvery: .milliseconds(5)))
        #expect(PublicTurntableURLProtocol.looks.withLock { $0 } == 2)
    }
}

@MainActor
struct ItemDetailFieldTests {
    private func record(_ title: String) throws -> CollectionItem {
        var item = try #require(MockFixtures.items.first { $0.title == "Miles Davis - Kind of Blue" })
        item = CollectionItem(
            id: item.id, userId: item.userId, mediaType: item.mediaType, externalId: item.externalId, title: title,
            imageUrl: nil, metadata: item.metadata, rating: nil, status: "owned", notes: nil, tags: [],
            isFavorite: false, addedAt: item.addedAt, updatedAt: item.updatedAt, addedByName: nil)
        return item
    }

    @Test("Details lead with what matters, in words, without bookkeeping fields")
    func specs() throws {
        let rows = try record("Kind of Blue").specRows
        #expect(rows.prefix(4).map(\.0) == ["Artist", "Year", "Length", "Label"])
        #expect(rows.first { $0.0 == "Length" }?.1 == "45 min")
        #expect(!rows.contains { $0.0.contains("Source") || $0.0.contains("Seconds") })
    }

    @Test("The artist is named once")
    func artist() throws {
        #expect(try record("Kind of Blue").metaLine == "Miles Davis · Columbia · Jazz, Instrumental")
        #expect(try record("Miles Davis - Kind of Blue").metaLine == "Columbia · Jazz, Instrumental")
    }
}

// MARK: - Passkeys

struct PasskeyTests {
    @Test("Only the linked site over https has passkeys")
    func whereTheyWork() {
        let site = "shelf.example.com"
        #expect(Passkeys.work(on: URL(string: "https://shelf.example.com/api/v1"), linkedSite: site))
        #expect(!Passkeys.work(on: URL(string: "http://rj-server:8084/api/v1"), linkedSite: site))
        #expect(!Passkeys.work(on: URL(string: "https://shelf.example.com/api/v1"), linkedSite: nil))
        #expect(!Passkeys.work(on: nil, linkedSite: site))
    }

    @Test("Base64 as passkeys write it goes both ways")
    func base64URL() {
        let bytes = Data([0xfb, 0xff, 0xfe, 0x01])
        #expect(bytes.base64URL == "-__-AQ")
        #expect(Data(base64URL: "-__-AQ") == bytes)
    }

    @Test("The server's options become the system's requests")
    func requests() throws {
        let signIn = try Passkeys.signInRequest(.object(["rpId": .string("shelf.example.com"), "challenge": .string("AQID")]))
        #expect(signIn.challenge == Data([1, 2, 3]))
        #expect(signIn.relyingPartyIdentifier == "shelf.example.com")

        let new = try Passkeys.newPasskeyRequest(.object([
            "rp": .object(["id": .string("shelf.example.com"), "name": .string("MediaShelf")]),
            "user": .object(["id": .string("BAU"), "name": .string("tester")]),
            "challenge": .string("AQID"),
            "excludeCredentials": .array([.object(["id": .string("Bg"), "type": .string("public-key")])]),
        ]))
        #expect(new.userID == Data([4, 5]))
        #expect(new.excludedCredentials?.map(\.credentialID) == [Data([6])])
        #expect(throws: Passkeys.Failure.self) { try Passkeys.signInRequest(.object([:])) }
    }

    @Test("The answer keeps the names the server expects")
    func answer() throws {
        let encoder = JSONEncoder()
        encoder.keyEncodingStrategy = .convertToSnakeCase
        let credential = Passkeys.credential(id: Data([1]), response: ["clientDataJSON": Data([2]), "userHandle": nil])
        let json = String(decoding: try encoder.encode(PasskeyAnswer(challengeId: "c", credential: credential)), as: UTF8.self)
        #expect(json.contains("\"challenge_id\":\"c\""))
        #expect(json.contains("\"rawId\":\"AQ\""))
        #expect(json.contains("\"clientDataJSON\":\"Ag\""))
        #expect(!json.contains("userHandle"))
    }
}

@Suite("Turntable deck and rack")
struct TurntableGeometryTests {
    /// About the bottom half of iPhone Duo, half folded.
    private let arm = Tonearm(deck: CGSize(width: 462, height: 250))

    @Test("The needle rests off the record and plays on its grooves")
    func restAndPlay() {
        #expect(!arm.isOverRecord(arm.resting))
        #expect(arm.isOverRecord(arm.playing))
        let tip = arm.tip(at: arm.playing)
        let out = hypot(tip.x - arm.platter.x, tip.y - arm.platter.y) / arm.radius
        #expect(out > 0.45 && out < 0.95, "On the grooves, clear of the label and the rim")
    }

    @Test("The arm follows a finger but stops at its rest and before the label")
    func follows() {
        #expect(abs(arm.angle(toward: arm.tip(at: arm.playing)) - arm.playing) < 0.001)
        #expect(arm.angle(toward: CGPoint(x: 460, y: 240)) == arm.resting)
        #expect(arm.angle(toward: CGPoint(x: 0, y: 60)) == arm.playing + 12)
    }

    @Test("Folding squeezes the rack, and flat opens it all the way")
    func squeeze() {
        #expect(RackGeometry.openness(hingeDegrees: 180) == 1)
        #expect(RackGeometry.openness(hingeDegrees: 60) == 0)
        #expect(RackGeometry.slot(sleeve: 260, openness: 0) < RackGeometry.slot(sleeve: 260, openness: 1))
        #expect(RackGeometry.slot(sleeve: 260, openness: 0) > RackGeometry.spine)
    }

    @Test("Sleeves face the middle from both sides and are edge-on there")
    func turns() {
        let left = RackGeometry.turn(at: -1, sleeve: 260, slot: 60)
        #expect(left > 45 && left < 90)
        #expect(RackGeometry.turn(at: 1, sleeve: 260, slot: 60) == -left)
        #expect(abs(RackGeometry.turn(at: 0, sleeve: 260, slot: 60)) == 90)
        #expect(RackGeometry.spineOffset(at: -1, slot: 60) == 0)
        #expect(RackGeometry.spineOffset(at: 1, slot: 60) == 60 - RackGeometry.spine)
    }
}
