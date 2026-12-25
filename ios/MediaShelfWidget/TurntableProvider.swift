// TurntableProvider.swift
// Feeds the Turntable widget: the last picks, their covers, and a schedule.
// The last good answer is kept, so a missed refresh shows old picks instead
// of an empty shelf.

import AppIntents
import UIKit
import WidgetKit

/// The Turntable page's mood buttons. The server accepts only these.
enum Mood: String, AppEnum {
    case any, mellow, upbeat, lateNight, sundayMorning, haventPlayed

    static let typeDisplayRepresentation: TypeDisplayRepresentation = "Mood"
    static let caseDisplayRepresentations: [Mood: DisplayRepresentation] = [
        .any: "Anything",
        .mellow: "Mellow",
        .upbeat: "Upbeat",
        .lateNight: "Late night",
        .sundayMorning: "Sunday morning",
        .haventPlayed: "Haven't played in a while",
    ]

    var serverValue: String {
        switch self {
        case .any: ""
        case .mellow: "Mellow"
        case .upbeat: "Upbeat"
        case .lateNight: "Late night"
        case .sundayMorning: "Sunday morning"
        case .haventPlayed: "Something I haven't played in a while"
        }
    }
}

struct TurntableWidgetIntent: WidgetConfigurationIntent {
    static let title: LocalizedStringResource = "Turntable"
    static let description = IntentDescription("Records to put on, from your own shelf.")

    @Parameter(title: "Mood for new picks", default: .any)
    var mood: Mood
}

/// The widget's own button. Runs in the background without opening the app.
struct NewPicksIntent: AppIntent {
    static let title: LocalizedStringResource = "New Turntable picks"
    static let isDiscoverable = false

    @Parameter(title: "Mood")
    var mood: Mood

    init() { mood = .any }
    init(mood: Mood) { self.mood = mood }

    func perform() async throws -> some IntentResult {
        guard let api = WidgetStore.api else { return .result() }
        // Asked a moment ago, or no signal: keep the picks that are there.
        if let ready = try? await api.ask(mood: mood.serverValue), !ready { WidgetStore.markWaiting() }
        return .result()
    }
}

/// The widget's own settings and memory. Separate from the app's.
enum WidgetStore {
    private static let picksKey = "lastPicks"
    private static let waitingKey = "waitingSince"

    static var api: WidgetTurntableAPI? {
        guard let server = Bundle.main.object(forInfoDictionaryKey: "MediaShelfServer") as? String,
              let url = URL(string: server) else { return nil }
        return WidgetTurntableAPI(base: url.appending(path: "api/v1/public/now"))
    }

    static var lastPicks: WidgetPicks? {
        get { UserDefaults.standard.data(forKey: picksKey).flatMap { try? JSONDecoder().decode(WidgetPicks.self, from: $0) } }
        set { UserDefaults.standard.set(try? JSONEncoder().encode(newValue), forKey: picksKey) }
    }

    static func markWaiting() { UserDefaults.standard.set(Date.now, forKey: waitingKey) }

    /// New picks were asked for in the last few minutes and weren't ready.
    static var isWaiting: Bool {
        guard let since = UserDefaults.standard.object(forKey: waitingKey) as? Date else { return false }
        return Date.now.timeIntervalSince(since) < 4 * 60
    }
}

struct TurntableEntry: TimelineEntry {
    let date: Date
    var picks: [WidgetPick] = []
    /// Small JPEGs by record. The widget can't download while it draws.
    var covers: [UUID: Data] = [:]
    var mood: Mood = .any
    var isUnreachable = false
    var isPlaceholder = false
}

struct TurntableProvider: AppIntentTimelineProvider {
    func placeholder(in context: Context) -> TurntableEntry {
        TurntableEntry(date: .now, isPlaceholder: true)
    }

    func snapshot(for configuration: TurntableWidgetIntent, in context: Context) async -> TurntableEntry {
        await entry(for: configuration)
    }

    func timeline(for configuration: TurntableWidgetIntent, in context: Context) async -> Timeline<TurntableEntry> {
        let entry = await entry(for: configuration)
        let minutes: Double = WidgetStore.isWaiting ? 1 : entry.isUnreachable ? 15 : 120
        return Timeline(entries: [entry], policy: .after(.now.addingTimeInterval(minutes * 60)))
    }

    private func entry(for configuration: TurntableWidgetIntent) async -> TurntableEntry {
        let fresh = try? await WidgetStore.api?.picks()
        if let fresh { WidgetStore.lastPicks = fresh }
        let picks = Array((fresh ?? WidgetStore.lastPicks)?.picks.prefix(3) ?? [])
        return TurntableEntry(date: .now, picks: picks, covers: await covers(for: picks),
                              mood: configuration.mood, isUnreachable: fresh == nil)
    }

    private func covers(for picks: [WidgetPick]) async -> [UUID: Data] {
        await withTaskGroup(of: (UUID, Data?).self) { group in
            for pick in picks {
                group.addTask { (pick.id, await Self.cover(pick.imageURL)) }
            }
            var covers: [UUID: Data] = [:]
            for await (id, data) in group { covers[id] = data }
            return covers
        }
    }

    /// Downloaded once, then shrunk: widgets get little memory, and iOS
    /// refuses to draw one whose images are too large.
    private static func cover(_ url: URL?) async -> Data? {
        guard let url else { return nil }
        let request = URLRequest(url: url, cachePolicy: .returnCacheDataElseLoad, timeoutInterval: 10)
        guard let (data, _) = try? await URLSession.shared.data(for: request), let image = UIImage(data: data) else { return nil }
        let scale = min(1, 360 / max(image.size.width, image.size.height, 1))
        let size = CGSize(width: image.size.width * scale, height: image.size.height * scale)
        return await image.byPreparingThumbnail(ofSize: size)?.jpegData(compressionQuality: 0.85)
    }
}
