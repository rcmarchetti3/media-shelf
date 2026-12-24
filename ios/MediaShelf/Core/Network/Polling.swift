// Polling.swift
// The server runs slow work (picking, fixing a download) in the background
// and hands back a job id. This checks on one until it's finished.

import Foundation

/// Fetches a job every `interval` until `isPending` says it's done. A dropped
/// connection along the way (the phone locked, say) is retried rather than
/// losing the job; anything else, or running past `timeout`, throws.
@MainActor
func finishedJob<Job: Sendable>(
    every interval: Duration, within timeout: Duration,
    _ fetch: @MainActor () async throws -> Job,
    isPending: @MainActor (Job) -> Bool
) async throws -> Job {
    let deadline = ContinuousClock.now + timeout
    while true {
        try await Task.sleep(for: interval)
        do {
            let job = try await fetch()
            if !isPending(job) { return job }
        } catch APIError.transport(let message) {
            if ContinuousClock.now >= deadline { throw APIError.transport(message) }
        }
        if ContinuousClock.now >= deadline {
            throw APIError.transport("This is taking too long. Try again.")
        }
    }
}
