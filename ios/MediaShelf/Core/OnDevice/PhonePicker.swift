// PhonePicker.swift
// Picks from a list with the phone's model, however long the list is.
//
// The model only ever sees numbered lines and answers with numbers, so it
// can't make a title up. A list that's too long for one question is dealt
// into parts; the model shortlists each part, then picks from the finalists.
// That way every line gets looked at.

import Foundation

enum PhonePicker {
    struct Choice: Sendable, Equatable {
        /// Position in the lines that were passed in.
        let index: Int
        /// Empty when the model had nothing useful to say.
        let reason: String
    }

    /// More parts than this would take too long.
    static let maxParts = 4

    /// - Parameters:
    ///   - lines: Most important first. Only a list past `maxParts` loses any, from the end.
    ///   - question: What they asked for and what they like. Goes in front of every part.
    static func choose(
        _ amount: PhoneModel.Amount, from lines: [String], question: String, instructions: String,
        using model: PhoneModel
    ) async throws -> [Choice] {
        let room = max(500, model.promptLimit - instructions.count - question.count - 150)
        // Shuffled, because small models favour the top of a list.
        let order = fitting(lines, Array(lines.indices), room: room * maxParts).shuffled()
        var finalists = order
        let parts = split(order, lines: lines, room: room)
        if parts.count > 1 {
            var shortlisted: [Int] = []
            var failure: (any Error)?
            for part in parts {
                do {
                    let picks = try await model.shortlist(
                        instructions + " This is one part of a longer list. Give the numbers of the lines that fit best.",
                        prompt(question, lines: lines, order: part))
                    shortlisted += matched(picks, in: part, lines: lines).map { $0.index }
                } catch where !error.isCancellation {
                    // The model can turn a part down over a single title.
                    // The others still count.
                    failure = error
                }
                try Task.checkCancellation()
            }
            if shortlisted.isEmpty { throw failure ?? PhoneModel.Failure.nothingFit }
            finalists = fitting(lines, shortlisted.shuffled(), room: room)
        }

        let picks = try await model.pick(
            instructions + " Don't repeat the line from the list in the reason.", prompt(question, lines: lines, order: finalists), amount)
        let choices = matched(picks, in: finalists, lines: lines).map {
            Choice(index: $0.index, reason: cleaned($0.reason, line: lines[$0.index]))
        }
        guard !choices.isEmpty else { throw PhoneModel.Failure.nothingFit }
        return choices
    }

    /// Just the positions of the lines that fit, from a list short enough to
    /// ask about in one go.
    static func shortlist(
        _ lines: [String], question: String, instructions: String, using model: PhoneModel
    ) async throws -> [Int] {
        let order = fitting(lines, Array(lines.indices).shuffled(),
                            room: max(500, model.promptLimit - instructions.count - question.count - 150))
        let picks = try await model.shortlist(instructions, prompt(question, lines: lines, order: order))
        return matched(picks, in: order, lines: lines).map { $0.index }
    }

    private static func prompt(_ question: String, lines: [String], order: [Int]) -> String {
        question + "\n\nThe list:\n"
            + order.enumerated().map { "\($0.offset + 1). \(lines[$0.element])" }.joined(separator: "\n")
    }

    /// Which line each pick means, without repeats. When the title is on
    /// another line than the number, the title is what the model had in mind.
    private static func matched(
        _ picks: [PhoneModel.Pick], in part: [Int], lines: [String]
    ) -> [(index: Int, reason: String)] {
        var seen = Set<Int>()
        return picks.compactMap { pick in
            let numbered = part.indices.contains(pick.number - 1) ? part[pick.number - 1] : nil
            let title = pick.title.trimmingCharacters(in: .whitespacesAndNewlines)
            let named = title.isEmpty || numbered.map { lines[$0].localizedCaseInsensitiveContains(title) } == true
                ? nil : part.first { lines[$0].localizedCaseInsensitiveContains(title) }
            guard let index = named ?? numbered, seen.insert(index).inserted else { return nil }
            return (index, pick.reason)
        }
    }

    /// With the number, the dot, the space and the line break.
    private static func cost(_ line: String) -> Int { line.count + 6 }

    private static func fitting(_ lines: [String], _ order: [Int], room: Int) -> [Int] {
        var used = 0
        return Array(order.prefix { used += cost(lines[$0]); return used <= room })
    }

    private static func split(_ order: [Int], lines: [String], room: Int) -> [[Int]] {
        var parts: [[Int]] = [[]]
        var used = 0
        for index in order {
            let size = cost(lines[index])
            if used + size > room, !parts[parts.count - 1].isEmpty {
                parts.append([])
                used = 0
            }
            parts[parts.count - 1].append(index)
            used += size
        }
        return parts
    }

    /// Plain text, without the list line the model sometimes copies in front.
    /// Empty if it only copied, from the list or the library summary.
    static func cleaned(_ reason: String, line: String) -> String {
        var text = reason.replacingOccurrences(of: "*", with: "").trimmingCharacters(in: .whitespacesAndNewlines)
        if text.hasPrefix(line) {
            text = String(text.dropFirst(line.count).drop { !$0.isLetter && !$0.isNumber })
            text = text.prefix(1).uppercased() + text.dropFirst()
        } else if text.contains(" · ") {
            return ""  // only list lines have these
        }
        return Library.summaryLabels.contains { text.hasPrefix($0 + ":") } ? "" : text
    }

    /// Runs `work`, but stops waiting at the limit even if the model doesn't
    /// notice it was cancelled.
    static func within<T: Sendable>(
        _ limit: Duration, _ work: @escaping @Sendable () async throws -> T
    ) async throws -> T {
        let (results, continuation) = AsyncStream<Result<T, any Error>>.makeStream()
        let job = Task {
            do {
                continuation.yield(.success(try await work()))
            } catch {
                continuation.yield(.failure(error))
            }
        }
        let clock = Task {
            try? await Task.sleep(for: limit)
            continuation.yield(.failure(PhoneModel.Failure.tooSlow))
        }
        defer {
            job.cancel()
            clock.cancel()
        }
        for await result in results { return try result.get() }
        throw CancellationError()  // the stream only ends early when we're cancelled
    }
}
