// APIClient.swift
// One thin async client for /api/v1. Mirrors frontend/src/lib/api.ts:
// attach the access token, on 401 try one refresh, then retry once.
//
// It's an actor so the refresh dance can't run twice at the same time.
// Every method here maps to exactly one backend route; the route is in the
// doc comment so you can cross-reference backend/app/api/v1/*/router.py.

import Foundation

actor APIClient {
    static let shared = APIClient()

    private let session: URLSession
    private let encoder: JSONEncoder
    private let decoder: JSONDecoder
    private var refreshTask: Task<RefreshOutcome, Never>?

    /// A refresh the server turned down ends the session. One that never got
    /// an answer (no signal, server restarting) must not: the tokens are
    /// still good and the next try can succeed.
    private enum RefreshOutcome {
        case refreshed
        case rejected
        case failed(any Error)
    }

    /// Called once when a refresh fails and the tokens are cleared, so
    /// AuthStore can drop the app back to sign in. Set by AuthStore.
    private var onSessionExpired: (@Sendable () -> Void)?

    func setSessionExpiredHandler(_ handler: @escaping @Sendable () -> Void) {
        onSessionExpired = handler
    }

    init(session: URLSession = .shared) {
        self.session = session

        let encoder = JSONEncoder()
        encoder.keyEncodingStrategy = .convertToSnakeCase
        self.encoder = encoder

        let decoder = JSONDecoder()
        decoder.keyDecodingStrategy = .convertFromSnakeCase
        decoder.dateDecodingStrategy = .custom(Self.decodeDate)
        self.decoder = decoder
    }

    // MARK: - Auth (auth/router.py)

    /// POST /auth/login
    func login(username: String, password: String) async throws -> TokenResponse {
        let tokens: TokenResponse = try await send(
            .post, "/auth/login", body: LoginRequest(username: username, password: password),
            authenticated: false)
        store(tokens)
        return tokens
    }

    /// POST /auth/register
    func register(_ request: RegisterRequest) async throws -> TokenResponse {
        let tokens: TokenResponse = try await send(
            .post, "/auth/register", body: request, authenticated: false)
        store(tokens)
        return tokens
    }

    /// GET /auth/passkeys/available. Whether the server has them turned on.
    func passkeysAvailable() async throws -> Bool {
        try await send(.get, "/auth/passkeys/available", authenticated: false)
    }

    /// POST /auth/passkeys/login/options
    func passkeySignInOptions() async throws -> PasskeyChallenge {
        try await send(.post, "/auth/passkeys/login/options", authenticated: false)
    }

    /// POST /auth/passkeys/login
    func login(passkey answer: PasskeyAnswer) async throws {
        let tokens: TokenResponse = try await send(.post, "/auth/passkeys/login", body: answer, authenticated: false)
        store(tokens)
    }

    /// GET /auth/passkeys
    func passkeys() async throws -> [Passkey] {
        try await send(.get, "/auth/passkeys")
    }

    /// POST /auth/passkeys/options
    func newPasskeyOptions(currentPassword: String) async throws -> PasskeyChallenge {
        try await send(.post, "/auth/passkeys/options", body: PasskeyOptionsRequest(currentPassword: currentPassword))
    }

    /// POST /auth/passkeys
    func addPasskey(_ answer: PasskeyAnswer) async throws -> Passkey {
        try await send(.post, "/auth/passkeys", body: answer)
    }

    /// DELETE /auth/passkeys/{id}
    func removePasskey(_ id: UUID) async throws {
        try await sendVoid(.delete, "/auth/passkeys/\(id.uuidString.lowercased())")
    }

    /// GET /auth/me
    func me() async throws -> User {
        try await send(.get, "/auth/me")
    }

    func signOut() {
        Keychain.clearTokens()
    }

    var hasSession: Bool { Keychain.get(.refreshToken) != nil }

    // MARK: - Collection (collection/router.py)

    struct CollectionQuery: Sendable {
        var mediaType: MediaType? = nil
        /// Any of these. Empty means every status.
        var statuses: [ItemStatus] = []
        var excludedStatuses: [ItemStatus] = []
        var isFavorite: Bool? = nil
        var seenInTheaters: Bool? = nil
        var tags: [String] = []
        var q: String? = nil
        var sortBy: String = "added_at"
        var sortOrder: String = "desc"
        var page: Int = 1
        var pageSize: Int = 24

        var items: [URLQueryItem] {
            var out: [URLQueryItem] = [
                .init(name: "sort_by", value: sortBy),
                .init(name: "sort_order", value: sortOrder),
                .init(name: "page", value: String(page)),
                .init(name: "page_size", value: String(pageSize)),
            ]
            if let mediaType { out.append(.init(name: "media_type", value: mediaType.rawValue)) }
            for status in statuses { out.append(.init(name: "status", value: status.rawValue)) }
            for status in excludedStatuses { out.append(.init(name: "exclude_status", value: status.rawValue)) }
            if let isFavorite { out.append(.init(name: "is_favorite", value: isFavorite ? "true" : "false")) }
            if let seenInTheaters { out.append(.init(name: "seen_in_theaters", value: seenInTheaters ? "true" : "false")) }
            if let q, !q.isEmpty { out.append(.init(name: "q", value: q)) }
            for tag in tags { out.append(.init(name: "tags", value: tag)) }
            return out
        }
    }

    /// GET /collection/
    func listCollection(_ query: CollectionQuery = .init()) async throws -> CollectionPage {
        try await send(.get, "/collection/", query: query.items)
    }

    /// GET /collection/stats
    func collectionStats() async throws -> CollectionStats {
        try await send(.get, "/collection/stats")
    }

    /// GET /collection/{id}
    func collectionItem(_ id: UUID) async throws -> CollectionItem {
        try await send(.get, "/collection/\(id.uuidString.lowercased())")
    }

    /// POST /collection/
    func addToCollection(_ item: CollectionItemCreate) async throws -> CollectionItem {
        try await send(.post, "/collection/", body: item)
    }

    /// PATCH /collection/{id}
    /// Takes a raw dictionary so a field can be set to JSON null on purpose
    /// (clearing a rating, for example). Keys are snake_case as the API wants.
    func updateCollectionItem(_ id: UUID, fields: [String: JSONValue]) async throws -> CollectionItem {
        try await send(.patch, "/collection/\(id.uuidString.lowercased())", body: fields)
    }

    /// DELETE /collection/{id}
    func deleteCollectionItem(_ id: UUID) async throws {
        try await sendVoid(.delete, "/collection/\(id.uuidString.lowercased())")
    }

    // MARK: - Search (search/router.py)

    /// GET /search/{vinyl|books|movies|shows}?q=&page=
    func search(_ type: MediaType, query: String, page: Int = 1) async throws -> SearchPage {
        try await send(
            .get, "/search/\(type.searchEndpoint)",
            query: [.init(name: "q", value: query), .init(name: "page", value: String(page))])
    }

    /// GET /search/theaters. With no query, the theaters used before.
    func theaters(matching query: String) async throws -> [TheaterSuggestion] {
        let found: TheaterSuggestions = try await send(
            .get, "/search/theaters", query: [.init(name: "q", value: query)])
        return found.results
    }

    /// GET /search/{type}/{external_id}. Full details for one catalog title.
    func catalogDetails(_ type: MediaType, externalID: String) async throws -> CatalogDetails {
        try await send(.get, "/search/\(type.detailsEndpoint)/\(externalID)")
    }

    // MARK: - For You (recommendations/router.py, watch/router.py)

    /// GET /recommendations/
    func recommendations() async throws -> RecommendationsResponse {
        try await send(.get, "/recommendations/")
    }

    /// POST /recommendations/refresh. Rebuilds in the background; poll `recommendations`.
    func refreshRecommendations() async throws {
        try await sendVoid(.post, "/recommendations/refresh")
    }

    /// GET /recommendations/candidates. Real titles for the phone to choose
    /// from, and what's been waved off. No AI runs on the server for this.
    func recommendationCandidates() async throws -> CandidatesResponse {
        try await send(.get, "/recommendations/candidates")
    }

    /// POST /recommendations/feedback. The title is never suggested again.
    func sendFeedback(_ feedback: FeedbackCreate) async throws {
        try await sendVoid(.post, "/recommendations/feedback", body: feedback)
    }

    /// DELETE /recommendations/feedback?media_type=&external_id=
    func removeFeedback(_ type: MediaType, externalID: String) async throws {
        try await sendVoid(
            .delete, "/recommendations/feedback",
            query: [.init(name: "media_type", value: type.rawValue), .init(name: "external_id", value: externalID)])
    }

    /// GET /watch/picks. Nil when nothing has been asked yet.
    func watchPicks() async throws -> SavedWatchPicks? {
        try await send(.get, "/watch/picks")
    }

    /// POST /watch/ask. Picking runs on the server; poll `watchAsk`.
    func askWatch(_ ask: WatchAsk) async throws -> AskStarted {
        try await send(.post, "/watch/ask", body: ask)
    }

    /// GET /watch/ask/{job_id}
    func watchAsk(_ jobID: String) async throws -> WatchJob {
        try await send(.get, "/watch/ask/\(jobID)")
    }

    // MARK: - Coming soon (upcoming/router.py)

    /// GET /upcoming/?media_type=
    func upcoming(_ type: MediaType) async throws -> UpcomingResponse {
        try await send(.get, "/upcoming/", query: [.init(name: "media_type", value: type.rawValue)])
    }

    /// PUT /upcoming/services
    func chooseServices(_ keys: [String]) async throws {
        try await sendVoid(.put, "/upcoming/services", body: ServicesUpdate(services: keys))
    }

    // MARK: - Downloads (downloads/router.py). Admin only.

    /// The most items the server takes in one status call.
    static let downloadStatusLimit = 100

    /// POST /downloads/status
    func downloadStatus(_ itemIDs: [UUID]) async throws -> DownloadStatusResponse {
        try await send(.post, "/downloads/status", body: DownloadStatusRequest(itemIds: itemIDs))
    }

    /// POST /downloads/{item_id}
    func requestDownload(_ itemID: UUID) async throws -> DownloadState {
        let reply: DownloadRequested = try await send(.post, "/downloads/\(itemID.uuidString.lowercased())")
        return reply.state
    }

    /// POST /downloads/{item_id}/fix. Looks only; nothing changes until `applyFix`.
    func startFix(_ itemID: UUID) async throws -> FixStarted {
        try await send(.post, "/downloads/\(itemID.uuidString.lowercased())/fix")
    }

    /// GET /downloads/fix/{job_id}
    func fix(_ jobID: String) async throws -> FixJob {
        try await send(.get, "/downloads/fix/\(jobID)")
    }

    /// POST /downloads/fix/{job_id}/apply
    func applyFix(_ jobID: String) async throws -> FixJob {
        try await send(.post, "/downloads/fix/\(jobID)/apply")
    }

    // MARK: - The child's shelf (kids/router.py). Admin only, except the first.

    /// GET /kids/
    func kidsShelf() async throws -> KidsShelf {
        try await send(.get, "/kids/")
    }

    /// PUT /kids/name. Blank goes back to the server's name for it.
    func renameKidsShelf(_ name: String) async throws -> KidsShelf {
        try await send(.put, "/kids/name", body: KidsName(name: name))
    }

    /// GET /kids/items
    func kidsItems() async throws -> [KidsItem] {
        try await send(.get, "/kids/items")
    }

    /// POST /kids/items. Movies and shows start downloading by themselves.
    func addForKids(_ item: KidsItemCreate) async throws -> KidsAdded {
        try await send(.post, "/kids/items", body: item)
    }

    /// DELETE /kids/items/{id}. The download and its files stay.
    func removeForKids(_ id: UUID) async throws {
        try await sendVoid(.delete, "/kids/items/\(id.uuidString.lowercased())")
    }

    /// POST /kids/items/{id}/download. Tries again after a request that failed.
    func downloadForKids(_ id: UUID) async throws -> DownloadState {
        let reply: DownloadRequested = try await send(.post, "/kids/items/\(id.uuidString.lowercased())/download")
        return reply.state
    }

    /// GET /kids/status
    func kidsStatus() async throws -> DownloadStatusResponse {
        try await send(.get, "/kids/status")
    }

    // MARK: - Digital copies (digital_copies/router.py). Admin only.

    /// POST /digital-copies/status
    func digitalCopyStatus(_ itemIDs: [UUID]) async throws -> CopyStatusResponse {
        try await send(.post, "/digital-copies/status", body: DownloadStatusRequest(itemIds: itemIDs))
    }

    /// POST /digital-copies/{item_id}. Matching the album can take a few seconds.
    func requestDigitalCopy(_ itemID: UUID) async throws -> DownloadState {
        let reply: DownloadRequested = try await send(.post, "/digital-copies/\(itemID.uuidString.lowercased())")
        return reply.state
    }

    // MARK: - Custom fields (custom_fields/router.py). Admins change them.

    /// GET /custom-fields/
    func customFields() async throws -> [CustomField] {
        try await send(.get, "/custom-fields/")
    }

    /// POST /custom-fields/
    func addCustomField(_ field: CustomFieldCreate) async throws -> CustomField {
        try await send(.post, "/custom-fields/", body: field)
    }

    /// DELETE /custom-fields/{id}. Values already on items stay.
    func deleteCustomField(_ id: UUID) async throws {
        try await sendVoid(.delete, "/custom-fields/\(id.uuidString.lowercased())")
    }

    // MARK: - Year in review (year/router.py)

    /// GET /year/{year}
    func year(_ year: Int) async throws -> YearData {
        try await send(.get, "/year/\(year)")
    }

    // MARK: - Turntable (turntable/router.py, plays/router.py, tuneshine/router.py)

    /// GET /turntable/records
    func turntableRecords() async throws -> [TurntableRecord] {
        try await send(.get, "/turntable/records")
    }

    /// GET /turntable/picks. Nil when nothing has been picked yet.
    func turntablePicks() async throws -> SavedPicks? {
        try await send(.get, "/turntable/picks")
    }

    /// PUT /turntable/picks. Shows picks the phone made on the web app and the
    /// widget too. Servers from before this existed answer 405.
    func saveTurntablePicks(_ picks: PhonePicksUpdate) async throws {
        try await sendVoid(.put, "/turntable/picks", body: picks)
    }

    /// POST /turntable/ask. Picking runs on the server; poll `turntableAsk`.
    func askTurntable(mood: String) async throws -> AskStarted {
        try await send(.post, "/turntable/ask", body: ["mood": mood])
    }

    /// GET /turntable/ask/{job_id}
    func turntableAsk(_ jobID: String) async throws -> AskJob {
        try await send(.get, "/turntable/ask/\(jobID)")
    }

    /// GET /plays?limit=
    func recentPlays(limit: Int) async throws -> [Play] {
        try await send(.get, "/plays", query: [.init(name: "limit", value: String(limit))])
    }

    /// POST /plays
    func logPlay(_ itemID: UUID) async throws -> Play {
        try await send(.post, "/plays", body: PlayCreate(itemId: itemID))
    }

    /// DELETE /plays/{id}
    func deletePlay(_ playID: UUID) async throws {
        try await sendVoid(.delete, "/plays/\(playID.uuidString.lowercased())")
    }

    /// GET /tuneshine
    func tuneshine() async throws -> TuneshineStatus {
        try await send(.get, "/tuneshine")
    }

    /// POST /tuneshine/{item_id}
    func showOnTuneshine(_ itemID: UUID) async throws -> TuneshineShowing {
        try await send(.post, "/tuneshine/\(itemID.uuidString.lowercased())")
    }

    /// DELETE /tuneshine
    func stopTuneshine() async throws {
        try await sendVoid(.delete, "/tuneshine")
    }

    // MARK: - Users (users/router.py)

    /// GET /users/
    func listUsers() async throws -> [UserListItem] {
        try await send(.get, "/users/")
    }

    /// PATCH /users/me
    func updateProfile(_ update: UserUpdateRequest) async throws -> UserListItem {
        try await send(.patch, "/users/me", body: update)
    }

    /// POST /users/me/password. 400 when the current password is wrong.
    func changePassword(_ change: PasswordChangeRequest) async throws {
        try await sendVoid(.post, "/users/me/password", body: change)
    }

    /// GET /users/{id}/collection
    func userCollection(_ userId: UUID, page: Int = 1, pageSize: Int = 24) async throws -> CollectionPage {
        try await send(
            .get, "/users/\(userId.uuidString.lowercased())/collection",
            query: [.init(name: "page", value: String(page)), .init(name: "page_size", value: String(pageSize))])
    }

    // MARK: - Plumbing

    enum Method: String { case get = "GET", post = "POST", put = "PUT", patch = "PATCH", delete = "DELETE" }

    private func send<T: Decodable>(
        _ method: Method, _ path: String,
        query: [URLQueryItem] = [], body: (any Encodable)? = nil,
        authenticated: Bool = true
    ) async throws -> T {
        let (data, _) = try await perform(method, path, query: query, body: body, authenticated: authenticated)
        do {
            return try decoder.decode(T.self, from: data)
        } catch {
            throw APIError.decoding(String(describing: error))
        }
    }

    private func sendVoid(
        _ method: Method, _ path: String,
        query: [URLQueryItem] = [], body: (any Encodable)? = nil
    ) async throws {
        _ = try await perform(method, path, query: query, body: body, authenticated: true)
    }

    private func perform(
        _ method: Method, _ path: String,
        query: [URLQueryItem], body: (any Encodable)?,
        authenticated: Bool, isRetry: Bool = false
    ) async throws -> (Data, HTTPURLResponse) {
        let request = try buildRequest(method, path, query: query, body: body, authenticated: authenticated)

        let data: Data
        let response: URLResponse
        do {
            (data, response) = try await session.data(for: request)
        } catch {
            throw APIError.transport(error.localizedDescription)
        }
        guard let http = response as? HTTPURLResponse else {
            throw APIError.transport("No HTTP response")
        }

        if http.statusCode == 401, authenticated, !isRetry {
            switch await refreshTokens() {
            case .refreshed:
                return try await perform(method, path, query: query, body: body, authenticated: true, isRetry: true)
            case .failed(let error):
                throw error
            case .rejected:
                Keychain.clearTokens()
                onSessionExpired?()
                throw APIError.unauthorized
            }
        }

        guard (200..<300).contains(http.statusCode) else {
            let detail = (try? decoder.decode(FastAPIErrorBody.self, from: data))?.message
            throw APIError.http(status: http.statusCode, detail: detail)
        }
        return (data, http)
    }

    private func buildRequest(
        _ method: Method, _ path: String,
        query: [URLQueryItem], body: (any Encodable)?, authenticated: Bool
    ) throws -> URLRequest {
        guard let base = ServerConfig.apiBaseURL else { throw APIError.noServer }
        guard var components = URLComponents(url: base.appending(path: path), resolvingAgainstBaseURL: false)
        else { throw APIError.invalidURL }
        if !query.isEmpty { components.queryItems = query }
        guard let url = components.url else { throw APIError.invalidURL }

        var request = URLRequest(url: url)
        request.httpMethod = method.rawValue
        request.setValue("application/json", forHTTPHeaderField: "Accept")
        if let body {
            request.setValue("application/json", forHTTPHeaderField: "Content-Type")
            request.httpBody = try encoder.encode(body)
        }
        if authenticated, let token = Keychain.get(.accessToken) {
            request.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        }
        return request
    }

    /// POST /auth/refresh. Coalesces concurrent callers onto one refresh.
    private func refreshTokens() async -> RefreshOutcome {
        if let refreshTask { return await refreshTask.value }
        let task = Task<RefreshOutcome, Never> {
            guard let refresh = Keychain.get(.refreshToken) else { return .rejected }
            do {
                let tokens: TokenResponse = try await send(
                    .post, "/auth/refresh", body: RefreshRequest(refreshToken: refresh),
                    authenticated: false)
                store(tokens)
                return .refreshed
            } catch APIError.http(let status, _) where (400..<500).contains(status) {
                return .rejected
            } catch {
                return .failed(error)
            }
        }
        refreshTask = task
        let outcome = await task.value
        refreshTask = nil
        return outcome
    }

    private func store(_ tokens: TokenResponse) {
        Keychain.set(tokens.accessToken, for: .accessToken)
        Keychain.set(tokens.refreshToken, for: .refreshToken)
    }

    /// Pydantic emits naive datetimes like "2026-04-03T21:42:38.123456" with no
    /// zone, and sometimes with a zone. Accept both, and whole seconds.
    nonisolated private static func decodeDate(_ decoder: Decoder) throws -> Date {
        let raw = try decoder.singleValueContainer().decode(String.self)
        if let date = parseDate(raw) { return date }
        throw DecodingError.dataCorruptedError(
            in: try decoder.singleValueContainer(), debugDescription: "Unrecognized date: \(raw)")
    }

    nonisolated static func parseDate(_ raw: String) -> Date? {
        let iso = ISO8601DateFormatter()
        iso.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        if let d = iso.date(from: raw) { return d }
        iso.formatOptions = [.withInternetDateTime]
        if let d = iso.date(from: raw) { return d }

        let naive = DateFormatter()
        naive.locale = Locale(identifier: "en_US_POSIX")
        naive.timeZone = TimeZone(identifier: "UTC")
        for format in ["yyyy-MM-dd'T'HH:mm:ss.SSSSSSXXXXX", "yyyy-MM-dd'T'HH:mm:ss.SSSSSS", "yyyy-MM-dd'T'HH:mm:ss.SSS", "yyyy-MM-dd'T'HH:mm:ss"] {
            naive.dateFormat = format
            if let d = naive.date(from: raw) { return d }
        }
        return nil
    }
}
