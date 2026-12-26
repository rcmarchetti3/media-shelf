// MockServer+Discovery.swift
// The mock's For You, Coming soon, downloads, and Year in review routes.
// Same idea as MockServer.swift: just enough of the real rules to run the
// app and its tests.

#if DEBUG
import Foundation

/// What these routes remember between calls.
struct MockDiscovery {
    /// "media_type:external_id" of everything waved off.
    var dismissed: Set<String> = []
    var refreshPollsLeft = 0
    var watchPollsLeft = 0
    var watch: SavedWatchPicks?
    var services: Set<String> = ["netflix"]
    /// Keyed by item. Anything missing is `.none`.
    var downloads: [UUID: DownloadState] = MockFixtures.downloads
    var fix: FixJob?
    var finished: [UUID: Date] = MockFixtures.finished
    /// Records with a digital copy on the way. Anything missing is `.none`.
    var copies: [UUID: DownloadState] = [:]
    var customFields: [CustomField] = []
    /// Empty name: the server has no child's shelf.
    var kidsName = "Sam"
    var kids: [KidsItem] = []
    /// Titles the main library already has, by external id.
    var mainLibrary: Set<String> = []
    /// Set to make the next downloads fail.
    var kidsError: String?
}

extension MockRouter {
    static func discovery(
        _ method: String, _ path: String, query: [String: String], json: [String: JSONValue], store: MockStore
    ) -> Reply? {
        if let reply = forYou(method, path, query: query, json: json, store: store) { return reply }
        if path.hasPrefix("/digital-copies/") { return digitalCopies(method, path, json: json, store: store) }
        if path.hasPrefix("/custom-fields") { return customFields(method, path, json: json, store: store) }
        if path.hasPrefix("/kids") { return kids(method, path, json: json, store: store) }
        if path.hasPrefix("/downloads/") { return downloads(method, path, json: json, store: store) }

        switch (method, path) {
        case ("GET", "/upcoming"):
            let services = store.discovery { state in
                MockFixtures.services.map {
                    StreamingService(key: $0.key, name: $0.name, selected: state.services.contains($0.key))
                }
            }
            let items = services.contains(where: \.selected) ? upcoming(query["media_type"] ?? "", store: store) : []
            return ok(UpcomingResponse(configured: true, services: services, items: items, unavailable: [], canDownload: true))
        case ("PUT", "/upcoming/services"):
            store.discovery { $0.services = Set(stringArray(json["services"])) }
            return ok([StreamingService]())
        case ("GET", _) where path.hasPrefix("/search/show/"):
            return ok(CatalogDetails(metadata: ["seasons_count": .number(3)]))
        case ("GET", _) where path.hasPrefix("/year/"):
            guard let year = Int(path.dropFirst("/year/".count)) else { return error(404, "Not found") }
            return ok(yearData(year, store: store))
        default:
            return nil
        }
    }

    // MARK: For You

    private static func forYou(
        _ method: String, _ path: String, query: [String: String], json: [String: JSONValue], store: MockStore
    ) -> Reply? {
        switch (method, path) {
        case ("GET", "/recommendations"):
            let owned = Set(store.items.map { "\($0.mediaType.rawValue):\($0.externalId ?? "")" })
            return store.discovery { state in
                defer { state.refreshPollsLeft = max(0, state.refreshPollsLeft - 1) }
                return ok(RecommendationsResponse(
                    enabled: true, refreshing: state.refreshPollsLeft > 0,
                    recommendations: MockFixtures.recommendations.filter {
                        !state.dismissed.contains($0.id) && !owned.contains($0.id)
                    },
                    generatedAt: .now, lastError: nil, provider: "claude:mock-model"))
            }
        case ("GET", "/recommendations/candidates"):
            let dismissed = store.discovery { $0.dismissed }
            return ok(CandidatesResponse(
                candidates: [CatalogCandidate(MockFixtures.candidate, as: .show)],
                passed: dismissed.compactMap { key in
                    let parts = key.split(separator: ":", maxSplits: 1).map(String.init)
                    guard parts.count == 2, let type = MediaType(rawValue: parts[0]) else { return nil }
                    return .init(mediaType: type, externalId: parts[1], title: parts[1], kind: "not_interested")
                }))
        case ("POST", "/recommendations/refresh"):
            store.discovery { $0.refreshPollsLeft = 1 }
            return ok(["refreshing": true], status: 202)
        case ("POST", "/recommendations/feedback"):
            store.discovery {
                _ = $0.dismissed.insert("\(json["media_type"]?.displayString ?? ""):\(json["external_id"]?.displayString ?? "")")
            }
            return Reply(status: 204, body: Data())
        case ("DELETE", "/recommendations/feedback"):
            store.discovery { _ = $0.dismissed.remove("\(query["media_type"] ?? ""):\(query["external_id"] ?? "")") }
            return Reply(status: 204, body: Data())
        case ("GET", "/search/vinyl/rec-blue-train"):
            return ok(CatalogDetails(metadata: ["genres": .array([.string("Jazz")]), "label": .string("Blue Note"),
                                                "tracklist": .array([.string("Blue Train"), .string("Moment's Notice")])]))
        case ("GET", "/watch/picks"):
            return ok(store.discovery { $0.watch })
        case ("POST", "/watch/ask"):
            let mine = store.items.first { $0.mediaType == .show && $0.status == "want_to_watch" }.map(MockFixtures.watchPick)
            store.discovery {
                $0.watch = SavedWatchPicks(
                    prompt: json["prompt"]?.displayString ?? "",
                    kind: json["kind"]?.displayString.flatMap(WatchKind.init(rawValue:)) ?? .any,
                    source: json["source"]?.displayString.flatMap(WatchSource.init(rawValue:)) ?? .both,
                    createdAt: .now, picks: [mine, MockFixtures.newWatchPick].compactMap { $0 }, message: nil)
                $0.watchPollsLeft = 1
            }
            return ok(AskStarted(jobId: "watch-1"), status: 202)
        case ("GET", "/watch/ask/watch-1"):
            return store.discovery { state in
                guard state.watchPollsLeft == 0, let watch = state.watch else {
                    state.watchPollsLeft -= 1
                    return ok(WatchJob(status: "pending", picks: [], message: nil))
                }
                return ok(WatchJob(status: "done", picks: watch.picks, message: nil))
            }
        default:
            return nil
        }
    }

    // MARK: Coming soon

    private static func upcoming(_ type: String, store: MockStore) -> [UpcomingItem] {
        let dismissed = store.discovery { $0.dismissed }
        return MockFixtures.upcoming.filter { $0.mediaType.rawValue == type && !dismissed.contains($0.id) }.map { item in
            var item = item
            let mine = store.items.first { $0.mediaType == item.mediaType && $0.externalId == item.externalId }
            item.itemId = mine?.id
            item.status = mine?.status
            return item
        }
    }

    // MARK: Downloads

    private static func downloads(_ method: String, _ path: String, json: [String: JSONValue], store: MockStore) -> Reply? {
        let parts = path.split(separator: "/").map(String.init)
        switch (method, parts.count) {
        case ("POST", 2) where parts[1] == "status":
            let ids = stringArray(json["item_ids"])
            guard ids.count <= APIClient.downloadStatusLimit else { return error(422, "Too many items") }
            let mine = store.items.filter { ids.contains($0.id.uuidString.lowercased()) || ids.contains($0.id.uuidString) }
                .filter(DownloadsModel.isDownloadable)
            return store.discovery { state in
                var states: [String: DownloadState] = [:]
                var progress: [String: DownloadProgress] = [:]
                for item in mine {
                    let key = item.id.uuidString.lowercased()
                    states[key] = state.downloads[item.id] ?? DownloadState.none
                    if states[key] == .downloading { progress[key] = DownloadProgress(percent: 42, timeleft: "01:10:00") }
                }
                return ok(DownloadStatusResponse(enabled: true, states: states, progress: progress, fixEnabled: true))
            }
        case ("GET", 3) where parts[1] == "fix":
            return ok(store.discovery { state in
                // Looking takes one poll, then the suggestion is ready; applying takes one more.
                defer {
                    if state.fix?.status == .running { state.fix = MockFixtures.fix(.ready) }
                    if state.fix?.status == .applying { state.fix = MockFixtures.fix(.applied) }
                }
                return state.fix
            })
        case ("POST", 4) where parts[1] == "fix" && parts[3] == "apply":
            store.discovery { $0.fix = MockFixtures.fix(.applying) }
            return ok(MockFixtures.fix(.applying))
        case ("POST", 3) where parts[2] == "fix":
            guard let id = UUID(uuidString: parts[1]), store.discovery({ $0.downloads[id] }) == .stuck else {
                return error(409, "This download isn't stuck anymore.")
            }
            store.discovery { $0.fix = MockFixtures.fix(.running) }
            return ok(FixStarted(jobId: "fix-1"), status: 202)
        case ("POST", 2):
            guard let id = UUID(uuidString: parts[1]), let item = store.items.first(where: { $0.id == id })
            else { return error(404, "Item not found") }
            guard DownloadsModel.isDownloadable(item) else {
                return error(422, "Only Up Next movies and shows can be downloaded.")
            }
            store.discovery { $0.downloads[id] = .requested }
            return ok(DownloadRequested(state: .requested))
        default:
            return nil
        }
    }

    // MARK: The child's shelf

    private static func kids(_ method: String, _ path: String, json: [String: JSONValue], store: MockStore) -> Reply? {
        let parts = path.split(separator: "/").map(String.init)
        let id = parts.count > 2 ? UUID(uuidString: parts[2]) : nil
        return store.discovery { state in
            if parts.count == 1 { return ok(KidsShelf(enabled: !state.kidsName.isEmpty, name: state.kidsName)) }
            switch (method, parts[1], parts.count) {
            case ("PUT", "name", 2):
                state.kidsName = json["name"]?.displayString ?? "Kids"
                return ok(KidsShelf(enabled: true, name: state.kidsName))
            case ("GET", "items", 2):
                return ok(state.kids)
            case ("GET", "status", 2):
                var states: [String: DownloadState] = [:]
                for item in state.kids where item.mediaType.isDownloadable {
                    states[item.id.uuidString.lowercased()] = state.downloads[item.id] ?? DownloadState.none
                }
                return ok(DownloadStatusResponse(enabled: true, states: states, progress: [:], fixEnabled: true))
            case ("POST", "items", 2):
                guard let type = json["media_type"]?.displayString.flatMap(MediaType.init(rawValue:)),
                      let externalID = json["external_id"]?.displayString, let title = json["title"]?.displayString
                else { return error(422, "media_type, external_id and title are required") }
                guard !state.kids.contains(where: { $0.externalId == externalID && $0.mediaType == type }) else {
                    return error(409, "Already on this shelf")
                }
                var metadata: [String: JSONValue] = [:]
                if case .object(let sent)? = json["metadata"] { metadata = sent }
                let item = KidsItem(id: UUID(), mediaType: type, externalId: externalID, title: title,
                                    imageUrl: json["image_url"]?.displayString, metadata: metadata, addedAt: .now)
                state.kids.insert(item, at: 0)
                guard type.isDownloadable else { return ok(KidsAdded(item: item, state: nil, error: nil), status: 201) }
                let result: DownloadState = state.kidsError != nil ? .none
                    : state.mainLibrary.contains(externalID) ? .elsewhere : .requested
                state.downloads[item.id] = result
                return ok(KidsAdded(item: item, state: result, error: state.kidsError), status: 201)
            case ("DELETE", "items", 3):
                state.kids.removeAll { $0.id == id }
                return Reply(status: 204, body: Data())
            case ("POST", "items", 4):
                guard let id, state.kids.contains(where: { $0.id == id }) else { return error(404, "Item not found") }
                if let message = state.kidsError { return error(502, message) }
                state.downloads[id] = .requested
                return ok(DownloadRequested(state: .requested))
            default:
                return nil
            }
        }
    }

    // MARK: Digital copies and custom fields

    private static func digitalCopies(_ method: String, _ path: String, json: [String: JSONValue], store: MockStore) -> Reply? {
        let last = path.split(separator: "/").last.map(String.init) ?? ""
        guard method == "POST" else { return nil }
        if last == "status" {
            let copies = store.discovery { $0.copies }
            let mine = stringArray(json["item_ids"]).compactMap(UUID.init(uuidString:))
            let states = Dictionary(uniqueKeysWithValues: mine.map {
                ($0.uuidString.lowercased(), copies[$0] ?? DownloadState.none)
            })
            return ok(CopyStatusResponse(enabled: true, states: states, progress: [:]))
        }
        guard let id = UUID(uuidString: last), store.items.contains(where: { $0.id == id && $0.mediaType == .vinyl })
        else { return error(404, "Item not found") }
        store.discovery { $0.copies[id] = .requested }
        return ok(DownloadRequested(state: .requested))
    }

    private static func customFields(_ method: String, _ path: String, json: [String: JSONValue], store: MockStore) -> Reply? {
        switch method {
        case "GET":
            return ok(store.discovery { $0.customFields })
        case "POST":
            let field = CustomField(id: UUID(), name: json["name"]?.displayString ?? "",
                                    fieldKey: json["field_key"]?.displayString ?? "",
                                    fieldType: json["field_type"]?.displayString ?? "text",
                                    options: stringArray(json["options"]), mediaTypes: stringArray(json["media_types"]))
            let isTaken = store.discovery { state in
                if state.customFields.contains(where: { $0.fieldKey == field.fieldKey }) { return true }
                state.customFields.append(field)
                return false
            }
            return isTaken ? error(409, "Field key '\(field.fieldKey)' already exists") : ok(field, status: 201)
        case "DELETE":
            store.discovery { state in state.customFields.removeAll { path.hasSuffix($0.id.uuidString.lowercased()) } }
            return Reply(status: 204, body: Data())
        default:
            return nil
        }
    }

    // MARK: Year in review

    private static func yearData(_ year: Int, store: MockStore) -> YearData {
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = YearReviewModel.timeZone
        let finished = store.discovery { $0.finished }
        func review(_ item: CollectionItem) -> YearReviewItem {
            YearReviewItem(id: item.id, title: item.title, mediaType: item.mediaType, status: item.status,
                           imageUrl: item.imageUrl, finishedAt: finished[item.id], removable: finished[item.id] != nil)
        }
        let done = store.items.filter {
            $0.mediaType != .vinyl && ["watched", "completed", "beat"].contains($0.status ?? "")
        }
        let dated = done.filter { finished[$0.id].map { calendar.component(.year, from: $0) } == year }
        return YearData(
            year: year,
            totals: Dictionary(grouping: dated, by: \.mediaType.rawValue).mapValues(\.count),
            review: .init(dated: dated.map(review), importDay: done.filter { finished[$0.id] == nil }.map(review)))
    }
}

// MARK: - Fixtures

extension MockFixtures {
    static let services = [
        StreamingService(key: "netflix", name: "Netflix", selected: false),
        StreamingService(key: "max", name: "HBO Max", selected: false),
    ]

    /// A day this many days from now, as the server writes it.
    static func day(_ offset: Int) -> String {
        let date = Calendar.current.date(byAdding: .day, value: offset, to: .now) ?? .now
        let parts = Calendar.current.dateComponents([.year, .month, .day], from: date)
        return String(format: "%04d-%02d-%02d", parts.year ?? 0, parts.month ?? 0, parts.day ?? 0)
    }

    private static func upcomingItem(_ title: String, _ type: MediaType, id: String, inDays: Int, season: Int? = nil,
                                     match: UpcomingItem.Match? = nil) -> UpcomingItem {
        UpcomingItem(externalId: id, mediaType: type, title: title, year: "2027", imageUrl: cover(id),
                     metadata: ["overview": .string("What it's about."), "genres": .array([.string("Drama")])],
                     services: ["Netflix"], date: day(inDays), dateKind: .streaming, season: season,
                     itemId: nil, status: nil, match: match)
    }

    /// Date order, like the server sends. The best match isn't the soonest.
    static let upcoming: [UpcomingItem] = [
        upcomingItem("Out Already", .show, id: "up-out", inDays: -1),
        upcomingItem("Next Week's Show", .show, id: "up-week", inDays: 7),
        upcomingItem("Star Crossed", .show, id: "up-match", inDays: 20, season: 2,
                 match: .init(score: 0.9, reason: "Because you loved Andor")),
        upcomingItem("A Movie", .movie, id: "up-movie", inDays: 10),
    ]

    static let recommendations: [Recommendation] = [
        Recommendation(externalId: "rec-blue-train", mediaType: .vinyl, title: "John Coltrane - Blue Train",
                       subtitle: "LP", imageUrl: cover("bluetrain"), year: "1957", metadata: nil,
                       reason: "Hard bop to sit next to Kind of Blue.", upcoming: nil),
        Recommendation(externalId: "rec-expanse", mediaType: .show, title: "The Expanse", subtitle: "2015",
                       imageUrl: cover("expanse"), year: "2015", metadata: ["overview": .string("A missing ship.")],
                       reason: "Politics in space, like Andor.",
                       upcoming: UpcomingInfo(date: day(5), dateKind: .streaming, services: ["Netflix"], season: nil)),
    ]

    static let candidate = SearchResult(
        externalId: "tmdb-darkmatter", title: "Dark Matter", subtitle: "2024", imageUrl: cover("darkmatter"),
        mediaType: "show", year: "2024", metadata: ["overview": .string("A man is pulled into another life.")])

    static func watchPick(_ item: CollectionItem) -> WatchPick {
        WatchPick(source: "list", reason: "It's been waiting on your list.", itemId: item.id, mediaType: item.mediaType,
                  title: item.title, year: nil, imageUrl: item.imageUrl, externalId: item.externalId, status: item.status,
                  addedAt: item.addedAt, currentSeason: nil, totalSeasons: nil, overview: nil, metadata: nil)
    }

    static let newWatchPick = WatchPick(
        source: "new", reason: "Tense and under two hours.", itemId: nil, mediaType: .movie, title: "Green Room",
        year: "2015", imageUrl: cover("greenroom"), externalId: "tmdb-greenroom", status: nil, addedAt: nil,
        currentSeason: nil, totalSeasons: nil, overview: "A band sees something it shouldn't.",
        metadata: ["release_date": .string("2015-05-17")])

    private static func id(_ title: String) -> UUID { items.first { $0.title == title }?.id ?? UUID() }

    static let downloads: [UUID: DownloadState] = [id("Documentary Now!"): .downloading]

    static func fix(_ status: FixJob.Status) -> FixJob {
        FixJob(status: status, explanation: status == .running ? nil : "The file has no seeders left.",
               steps: status == .running ? [] : [.init(description: "Remove the download and search again", note: "A better copy exists.")],
               results: status == .applied ? [.init(summary: "Removed the download and searched again", ok: true, detail: nil)] : [],
               message: nil, usd: nil)
    }

    /// Superbad was finished this year; everything else done came with the import.
    static let finished: [UUID: Date] = [id("Superbad"): .now]
}
#endif
