// YearReviewView.swift
// Year in review, opened from Home. Replaces
// frontend/src/pages/YearReviewPage.tsx.
//
// One shelf per media type for what's dated in the year, then what came in
// with the first import and has no date. Tapping a cover opens a small sheet
// to set the month or take it out.

import SwiftUI

struct YearReviewView: View {
    @Environment(\.horizontalSizeClass) private var sizeClass
    @State private var model = YearReviewModel()
    @State private var selected: YearReviewItem?

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 28) {
                VStack(alignment: .leading, spacing: 12) {
                    yearStepper
                    SecondaryText("What you finished, dropped, are still into, and added to your records. This is the list your website shows.")
                    if let totals = model.totalsLine {
                        Text(totals)
                            .font(.subheadline.weight(.medium))
                            .foregroundStyle(Theme.foreground)
                            .accessibilityIdentifier("year.totals")
                    }
                }
                .padding(.horizontal)

                if model.data != nil {
                    section("In your \(String(model.year)) list",
                            "Tap one to change its month or take it out.",
                            model.dated, empty: "Nothing dated in \(String(model.year)) yet.")
                    if !model.fromImport.isEmpty {
                        section("From your first import",
                                "There's no date to go on for these. Finished any of them in \(String(model.year))? Tap one to add it.",
                                model.fromImport, empty: "")
                    }
                }
            }
            .padding(.vertical)
        }
        .shelfBackground()
        .navigationTitle("Year in review")
        .navigationBarTitleDisplayMode(.inline)
        .refreshable { await model.load() }
        .overlay {
            if model.data == nil {
                if let error = model.error {
                    ContentUnavailableView("Couldn't load", systemImage: "wifi.slash", description: Text(error))
                } else {
                    ProgressView()
                }
            }
        }
        .noticeBar(model.notices, screen: "year")
        .task { await model.load() }
        .sheet(item: $selected) { YearItemSheet(model: model, item: $0) }
    }

    private var yearStepper: some View {
        HStack(spacing: 16) {
            Button("Previous year", systemImage: "chevron.left") { step(-1) }
                .disabled(model.year <= YearReviewModel.firstYear)
            Text(String(model.year))
                .font(Theme.heading(.largeTitle).monospacedDigit())
                .foregroundStyle(Theme.foreground)
                .contentTransition(.numericText())
                .accessibilityIdentifier("year.title")
            Button("Next year", systemImage: "chevron.right") { step(1) }
                .disabled(model.year >= model.thisYear)
        }
        .labelStyle(.iconOnly)
        .buttonStyle(.bordered)
        .buttonBorderShape(.circle)
    }

    private func step(_ by: Int) {
        Task { await model.show(model.year + by) }
    }

    private func section(_ title: String, _ subtitle: String, _ groups: [YearReviewModel.Group], empty: String) -> some View {
        VStack(alignment: .leading, spacing: 18) {
            VStack(alignment: .leading, spacing: 2) {
                SectionHeading(title)
                SecondaryText(groups.isEmpty ? empty : subtitle)
            }
            .padding(.horizontal)
            ForEach(groups) { group in
                VStack(alignment: .leading, spacing: 4) {
                    Text("\(group.type.label) · \(group.items.count)".uppercased())
                        .font(.caption.weight(.semibold))
                        .tracking(0.8)
                        .foregroundStyle(Theme.mutedForeground)
                        .padding(.horizontal)
                    ShelvedGrid(items: group.items, columns: ShelfGrid.columns(for: sizeClass)) { item in
                        Button { selected = item } label: { cover(item) }
                            .buttonStyle(CoverButtonStyle())
                            .accessibilityIdentifier("year.item.\(item.title)")
                    }
                }
            }
        }
    }

    private func cover(_ item: YearReviewItem) -> some View {
        MediaCover(mediaType: item.mediaType, imageURL: item.imageURL, title: item.title, glow: item.itemStatus?.glow) {
            CoverCaption(title: item.title) {
                if let status = item.itemStatus {
                    Image(systemName: status.symbol)
                        .font(.system(size: 7, weight: .bold))
                        .foregroundStyle(status.tint)
                    Text(status.label)
                }
            }
        }
        .contentShape(Rectangle())
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(item.title)
        .accessibilityValue(item.itemStatus?.label ?? "No status")
    }
}

private struct YearItemSheet: View {
    let model: YearReviewModel
    let item: YearReviewItem

    @Environment(\.dismiss) private var dismiss
    @State private var month: Int

    init(model: YearReviewModel, item: YearReviewItem) {
        self.model = model
        self.item = item
        _month = State(initialValue: item.finishedAt.map(YearReviewModel.month(of:)) ?? 1)
    }

    private var isDated: Bool { model.isDated(item) }

    var body: some View {
        NavigationStack {
            Form {
                Section {
                    if let status = item.itemStatus {
                        LabeledContent("Status") {
                            Chip(text: status.label, systemImage: status.symbol, tint: status.tint)
                        }
                    }
                    Picker("Month", selection: $month) {
                        ForEach(1...12, id: \.self) { Text(Calendar.current.standaloneMonthSymbols[$0 - 1]).tag($0) }
                    }
                    .accessibilityIdentifier("year.month")
                } footer: {
                    if isDated, !item.removable {
                        Text("It's in because you added it this year. Change its status to leave it out.")
                    }
                }
                .shelfRow()
                Section {
                    Button(isDated ? "Change month" : "Add to \(String(model.year))") {
                        dismiss()
                        Task { await model.setMonth(month, for: item) }
                    }
                    .accessibilityIdentifier("year.save")
                    if isDated, item.removable {
                        Button("Remove from \(String(model.year))", role: .destructive) {
                            dismiss()
                            Task { await model.remove(item) }
                        }
                    }
                }
                .shelfRow()
            }
            .shelfBackground()
            .navigationTitle(item.title)
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("Cancel", systemImage: "xmark") { dismiss() }
                }
            }
        }
        .presentationDetents([.medium, .large])
    }
}
