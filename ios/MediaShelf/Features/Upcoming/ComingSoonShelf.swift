// ComingSoonShelf.swift
// The Coming soon shelf at the top of Movies, TV Shows, and Documentaries.
// Replaces frontend/src/components/ComingSoonShelf.tsx.
//
// One shelf that scrolls sideways, dates on the covers. Tapping one opens a
// sheet to put it on Up Next, download it, or wave it off.

import SwiftUI

struct ComingSoonShelf: View {
    @Environment(\.horizontalSizeClass) private var sizeClass
    @Bindable var model: ComingSoonModel
    /// Something was added to Up Next.
    let onAdded: @MainActor () -> Void
    /// Open one of your own items.
    let onOpen: @MainActor (UUID) -> Void

    @State private var selected: UpcomingItem?
    @State private var isChoosing = false

    var body: some View {
        // Without TMDB on the server there's nothing to show or set up here.
        if model.response?.configured != false {
            VStack(alignment: .leading, spacing: 10) {
                header
                content
            }
            .padding(.horizontal)
            .sheet(item: $selected) { item in
                UpcomingPreview(model: model, item: item, onAdded: onAdded, onOpen: onOpen)
            }
            .sheet(isPresented: $isChoosing) {
                ServicesSheet(model: model)
            }
        }
    }

    private var header: some View {
        VStack(alignment: .leading, spacing: 2) {
            HStack(alignment: .firstTextBaseline) {
                SectionHeading("Coming soon")
                Spacer()
                if !model.selectedServices.isEmpty {
                    Button("Services") { isChoosing = true }
                        .buttonStyle(.bordered)
                        .controlSize(.small)
                        .accessibilityIdentifier("upcoming.services")
                }
            }
            SecondaryText(model.selectedServices.isEmpty
                          ? "See what's on the way to your streaming services."
                          : "New on \(model.selectedServices.map(\.name).joined(separator: ", ")).")
        }
    }

    @ViewBuilder
    private var content: some View {
        if let response = model.response {
            if !response.unavailable.isEmpty {
                SecondaryText("Couldn't check \(response.unavailable.joined(separator: ", ")) just now. Try again in a bit.")
            }
            if model.selectedServices.isEmpty {
                Button("Pick your services") { isChoosing = true }
                    .buttonStyle(.borderedProminent)
                    .foregroundStyle(Theme.onBrass)
                    .accessibilityIdentifier("upcoming.pickServices")
            } else if !model.items.isEmpty {
                if model.isTailored {
                    Picker("Order", selection: $model.order) {
                        ForEach(ComingSoonModel.Order.allCases, id: \.self) { Text($0.label).tag($0) }
                    }
                    .pickerStyle(.segmented)
                    .frame(maxWidth: 320)
                }
                CaptionedShelf(items: model.items, coverWidth: sizeClass == .regular ? 130 : 104,
                               caption: \.info.note) { item in
                    Button { selected = item } label: { cover(item) }
                        .buttonStyle(CoverButtonStyle())
                        .accessibilityIdentifier("upcoming.item.\(item.title)")
                }
            } else if response.unavailable.count < model.selectedServices.count {
                SecondaryText("Nothing announced here yet. Check back soon.")
            }
        } else if model.error != nil {
            SecondaryText("Couldn't load what's coming. Pull down to try again.")
        } else {
            ProgressView()
                .frame(maxWidth: .infinity)
                .accessibilityLabel("Looking up what's coming")
        }
    }

    private func cover(_ item: UpcomingItem) -> some View {
        MediaCover(mediaType: item.mediaType, imageURL: item.imageURL, title: item.title,
                   glow: item.status.flatMap { ItemStatus(rawValue: $0).glow }) {
            CoverCaption(title: item.title) {
                if let status = item.status.map(ItemStatus.init(rawValue:)) {
                    Image(systemName: status.symbol)
                        .font(.system(size: 7, weight: .bold))
                        .foregroundStyle(status.tint)
                    Text(status.label)
                }
            }
        }
        .overlay(alignment: .topTrailing) { CoverTag(text: item.info.tag()) }
        .contentShape(Rectangle())
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(item.title)
        .accessibilityValue(item.info.line())
    }
}

// MARK: - One title

private struct UpcomingPreview: View {
    let model: ComingSoonModel
    let item: UpcomingItem
    let onAdded: @MainActor () -> Void
    let onOpen: @MainActor (UUID) -> Void

    @Environment(\.dismiss) private var dismiss

    private var genres: [String] {
        guard case .array(let values)? = item.metadata["genres"] else { return [] }
        return Array(values.compactMap(\.displayString).prefix(3))
    }

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(spacing: 20) {
                    PreviewHeader(mediaType: item.mediaType, imageURL: item.imageURL, title: item.title,
                                  chips: [item.year].compactMap { $0 })
                    VStack(alignment: .leading, spacing: 16) {
                        Text(item.info.line()).foregroundStyle(Theme.foreground)
                        if !genres.isEmpty { FlowChips(items: genres) }
                        actions
                        if let match = item.match, item.itemId == nil { WhyCard(reason: match.reason) }
                        TextCard(title: "About", text: item.metadata["overview"]?.displayString ?? "No description yet.")
                    }
                    .padding(.horizontal)
                }
                .padding(.bottom, 24)
            }
            .shelfBackground()
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("Done", systemImage: "xmark") { dismiss() }
                }
            }
        }
    }

    @ViewBuilder
    private var actions: some View {
        if let id = item.itemId {
            HStack {
                if let status = item.status.map(ItemStatus.init(rawValue:)) {
                    Chip(text: status.label, systemImage: status.symbol, tint: status.tint)
                } else {
                    SecondaryText("In your collection")
                }
                Spacer()
                Button("Open it") {
                    dismiss()
                    onOpen(id)
                }
                .buttonStyle(.bordered)
            }
        } else {
            VStack(spacing: 10) {
                Button { add(download: false) } label: {
                    Label("Add to Up Next", systemImage: "plus").frame(maxWidth: .infinity)
                }
                .buttonStyle(.borderedProminent)
                .foregroundStyle(Theme.onBrass)
                .accessibilityIdentifier("upcoming.add")
                if model.response?.canDownload == true {
                    Button { add(download: true) } label: {
                        Label("Add and download", systemImage: "arrow.down.circle").frame(maxWidth: .infinity)
                    }
                    .buttonStyle(.bordered)
                }
                Button {
                    dismiss()
                    Task { await model.notInterested(item) }
                } label: {
                    Text("Not interested").frame(maxWidth: .infinity)
                }
                .buttonStyle(.bordered)
            }
            .controlSize(.large)
            .disabled(model.isBusy)
        }
    }

    /// Runs past the sheet closing; the shelf's notice says how it went.
    private func add(download: Bool) {
        dismiss()
        Task {
            if await model.add(item, download: download) { onAdded() }
        }
    }
}

/// "Why:" behind a brass rule, for a suggestion's reason.
struct WhyCard: View {
    let reason: String

    var body: some View {
        HStack(alignment: .top, spacing: 12) {
            Rectangle()
                .fill(Theme.brass)
                .frame(width: 2)
            Text("\(Text("Why: ").foregroundStyle(Theme.brass).fontWeight(.semibold))\(reason)")
                .font(.subheadline)
                .foregroundStyle(Theme.foreground)
                .frame(maxWidth: .infinity, alignment: .leading)
        }
        .fixedSize(horizontal: false, vertical: true)
    }
}

// MARK: - Services

private struct ServicesSheet: View {
    let model: ComingSoonModel

    @Environment(\.dismiss) private var dismiss
    @State private var chosen: Set<String>
    @State private var isSaving = false
    @State private var failed = false

    init(model: ComingSoonModel) {
        self.model = model
        // Kept separate from the model: saving clears its list while it reloads.
        _services = State(initialValue: model.response?.services ?? [])
        _chosen = State(initialValue: Set(model.selectedServices.map(\.key)))
    }

    @State private var services: [StreamingService]

    var body: some View {
        NavigationStack {
            Form {
                Section {
                    ForEach(services) { service in
                        Toggle(service.name, isOn: Binding(
                            get: { chosen.contains(service.key) },
                            set: { on in
                                if on { chosen.insert(service.key) } else { chosen.remove(service.key) }
                            }))
                            .accessibilityIdentifier("services.\(service.key)")
                    }
                } footer: {
                    Text(failed ? "Couldn't save your services. Try again."
                         : "Coming soon and For You will look at what's new on these.")
                }
                .shelfRow()
            }
            .shelfBackground()
            .navigationTitle("Your streaming services")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("Cancel", systemImage: "xmark") { dismiss() }
                }
                ToolbarItem(placement: .confirmationAction) {
                    Button("Save", systemImage: "checkmark") { save() }
                        .disabled(isSaving)
                        .accessibilityIdentifier("services.save")
                }
            }
        }
    }

    private func save() {
        isSaving = true
        // In the server's own order, so the shelf's subtitle reads the same everywhere.
        let keys = services.map(\.key).filter(chosen.contains)
        Task {
            failed = await !model.choose(keys)
            isSaving = false
            if !failed { dismiss() }
        }
    }
}
