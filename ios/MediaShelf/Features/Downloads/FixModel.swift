// FixModel.swift
// Claude looks into a stuck download on the server and suggests steps.
// Nothing changes in Sonarr or Radarr until you tap Apply. Replaces the
// state in frontend/src/components/FixDialog.tsx.

import Foundation
import Observation

@MainActor
@Observable
final class FixModel {
    private(set) var job: FixJob?
    private(set) var error: String?
    private var jobID: String?

    private let itemID: UUID
    private let api: APIClient
    private let pollInterval: Duration
    private let timeout: Duration

    init(itemID: UUID, api: APIClient = .shared, pollInterval: Duration = .seconds(2), timeout: Duration = .seconds(600)) {
        self.itemID = itemID
        self.api = api
        self.pollInterval = pollInterval
        self.timeout = timeout
    }

    var isBusy: Bool { error == nil && (job == nil || Self.isWorking(job)) }
    var canApply: Bool { error == nil && job?.status == .ready && job?.steps.isEmpty == false }
    /// Steps ran, whether or not they all worked, so the download may have moved.
    var didRun: Bool { job?.status == .applied || (job?.status == .failed && job?.results.isEmpty == false) }

    private static func isWorking(_ job: FixJob?) -> Bool {
        job?.status == .running || job?.status == .applying
    }

    /// Starts a fresh look.
    func start() async {
        job = nil
        error = nil
        jobID = nil
        do {
            let id = try await api.startFix(itemID).jobId
            jobID = id
            try await follow(id)
        } catch {
            fail(error)
        }
    }

    func apply() async {
        guard canApply, let id = jobID else { return }
        job?.status = .applying
        do {
            do {
                job = try await api.applyFix(id)
            } catch APIError.transport {
                // The reply got lost, but the server may have started anyway:
                // see where the job stands rather than sending it twice.
                job = try await api.fix(id)
            }
            if Self.isWorking(job) { try await follow(id) }
        } catch {
            fail(error)
        }
    }

    private func follow(_ id: String) async throws {
        job = try await finishedJob(every: pollInterval, within: timeout) {
            let latest = try await api.fix(id)
            job = latest
            return latest
        } isPending: { Self.isWorking($0) }
    }

    private func fail(_ error: any Error) {
        if !error.isCancellation { self.error = error.localizedDescription }
    }
}
