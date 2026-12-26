// PhoneModel.swift
// The phone's own language model (Apple Intelligence), through Apple's
// Foundation Models framework. Every recommendation in the app tries this
// first; the server's AI is only the backup.
//
// It's a struct of closures so tests can hand the features a pretend model.
// The real one holds about 4,000 tokens for the question and the answer
// together, so nothing here sends a whole library at once: see PhonePicker.

import Foundation

struct PhoneModel: Sendable {
    /// One choice from a numbered list.
    struct Pick: Sendable, Equatable {
        let number: Int
        /// The title the model says that number is. Catches a slip in the number.
        var title = ""
        var reason = ""
    }

    /// A title the model came up with. It might not exist, so it's only ever
    /// used to search a real catalog.
    struct Named: Sendable, Equatable {
        let title: String
        let creator: String
        var year: Int?
    }

    enum Amount: Sendable {
        /// Three to five.
        case few
        /// Eight to ten.
        case many
    }

    enum Failure: Error {
        case tooSlow
        case nothingFit
    }

    /// The most characters the instructions and the question can take up.
    let promptLimit: Int
    let pick: @Sendable (_ instructions: String, _ prompt: String, _ amount: Amount) async throws -> [Pick]
    /// No reasons: quick enough to run over each part of a long list.
    let shortlist: @Sendable (_ instructions: String, _ prompt: String) async throws -> [Pick]
    let suggest: @Sendable (_ instructions: String, _ prompt: String) async throws -> [Named]
}

#if canImport(FoundationModels)
import FoundationModels

@Generable(description: "One pick from the numbered list")
struct GeneratedPick {
    @Guide(description: "The pick's number, exactly as it appears in the list")
    var number: Int

    @Guide(description: "The title on that line")
    var title: String

    @Guide(description: "One short sentence on why it fits, speaking to them as you")
    var reason: String
}

@Generable(description: "The best few from the list, best first")
struct FewPicks {
    @Guide(description: "Three to five different picks", .minimumCount(3), .maximumCount(5))
    var picks: [GeneratedPick]
}

@Generable(description: "The best from the list, best first")
struct ManyPicks {
    @Guide(description: "Eight to ten different picks", .minimumCount(8), .maximumCount(10))
    var picks: [GeneratedPick]
}

@Generable(description: "One line from the numbered list")
struct GeneratedLine {
    @Guide(description: "The line's number, exactly as it appears in the list")
    var number: Int

    @Guide(description: "What that line is called")
    var title: String
}

@Generable(description: "The lines that fit best")
struct Shortlist {
    @Guide(description: "Different lines from the list, best first", .minimumCount(5), .maximumCount(10))
    var lines: [GeneratedLine]
}

@Generable(description: "A real title that was released")
struct GeneratedTitle {
    @Guide(description: "The exact official title")
    var title: String

    @Guide(description: "Who made it: the artist, author, director or developer")
    var creator: String

    @Guide(description: "The year it came out")
    var year: Int
}

@Generable(description: "Titles to look up")
struct GeneratedTitles {
    @Guide(description: "Different titles", .minimumCount(4), .maximumCount(6))
    var titles: [GeneratedTitle]
}

extension PhoneModel {
    /// Tokens kept free for the answer and its format.
    private static let answerTokens = 1_100
    /// Apple says three to four characters a token in English, but a list of
    /// records measured 2.9: names and numbers run short.
    private static let charactersPerToken = 2.7
    /// Newer phones have room for more, but shorter questions got quicker
    /// answers and better reasons.
    private static let longestPrompt = 9_000

    /// Nil when this phone can't run the model, Apple Intelligence is off, or
    /// it's still downloading. Always nil under tests and the mock server.
    static var current: PhoneModel? { ServerConfig.isPretend ? nil : live }

    /// The real model, wherever this runs.
    static var live: PhoneModel? {
        guard SystemLanguageModel.default.isAvailable else { return nil }
        let room = max(1_000, SystemLanguageModel.default.contextSize - answerTokens)
        return PhoneModel(
            promptLimit: min(longestPrompt, Int(Double(room) * charactersPerToken)),
            pick: { instructions, prompt, amount in
                // A new session each time: an old one keeps its history, which
                // would use up the room.
                let session = LanguageModelSession(instructions: instructions)
                let picks = switch amount {
                case .few: try await session.respond(to: prompt, generating: FewPicks.self).content.picks
                case .many: try await session.respond(to: prompt, generating: ManyPicks.self).content.picks
                }
                return picks.map { Pick(number: $0.number, title: $0.title, reason: $0.reason) }
            },
            shortlist: { instructions, prompt in
                let session = LanguageModelSession(instructions: instructions)
                return try await session.respond(to: prompt, generating: Shortlist.self).content.lines
                    .map { Pick(number: $0.number, title: $0.title) }
            },
            suggest: { instructions, prompt in
                let session = LanguageModelSession(instructions: instructions)
                return try await session.respond(to: prompt, generating: GeneratedTitles.self).content.titles
                    .map { Named(title: $0.title, creator: $0.creator, year: $0.year > 0 ? $0.year : nil) }
            })
    }
}
#else
extension PhoneModel {
    static var current: PhoneModel? { nil }
}
#endif
