import Photos
import SwiftUI

struct HomeView: View {
    @Environment(AppModel.self) private var model
    @Environment(\.openURL) private var openURL
    @State private var settings = false
    @State private var pairing = false
    @State private var selected: PHAsset?

    var body: some View {
        ScrollView {
            LazyVStack(alignment: .leading, spacing: 20) {
                StatusCard()
                if model.needsNewPairing {
                    Notice(text: "The PC no longer knows this iPhone.", action: "Pair Again") { pairing = true }
                }
                if model.access == .limited {
                    Notice(text: "Only the photos you selected are backed up.", action: "Allow All Photos") {
                        openURL(URL(string: UIApplication.openSettingsURLString)!)
                    }
                }
                if model.problems > 0 {
                    Notice(text: model.problems == 1 ? "1 item could not be sent." : "\(model.problems) items could not be sent.",
                           action: "Retry All") { Task { await model.retry(nil) } }
                }
                Text("Recent Photos").font(.title3.bold()).accessibilityAddTraits(.isHeader)
                RecentGrid(selected: $selected)
            }
            .padding(.horizontal)
            .padding(.bottom)
        }
        .background(Color(.systemGroupedBackground))
        .navigationTitle("PhotoBridge")
        .toolbar {
            ToolbarItem(placement: .topBarTrailing) {
                Button("Settings", systemImage: "gearshape") { settings = true }
            }
        }
        .safeAreaBar(edge: .bottom) { SyncButton().padding(.bottom, 8) }
        .sheet(isPresented: $settings) { SettingsView() }
        .sheet(isPresented: $pairing) { NavigationStack { PairView() } }
        .sheet(item: $selected) { PhotoSheet(asset: $0) }
    }
}

extension PHAsset: @retroactive Identifiable { public var id: String { localIdentifier } }

private struct Notice: View {
    let text: String, action: String
    let perform: () -> Void
    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            Label(text, systemImage: "exclamationmark.triangle.fill").foregroundStyle(.primary, .orange)
            Button(action, action: perform).font(.body.weight(.semibold)).frame(minHeight: 32)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding()
        .background(Color(.secondarySystemGroupedBackground), in: .rect(cornerRadius: 20))
    }
}

private struct StatusCard: View {
    @Environment(AppModel.self) private var model
    @Environment(\.dynamicTypeSize) private var size

    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            HStack(spacing: 12) {
                Image(systemName: model.online ? "desktopcomputer" : "desktopcomputer.trianglebadge.exclamationmark")
                    .font(.title2).foregroundStyle(model.online ? .green : .orange).accessibilityHidden(true)
                VStack(alignment: .leading) {
                    Text(model.pairing?.hub ?? "PC").font(.headline)
                    Text(model.online ? "Online" : "Offline").font(.subheadline).foregroundStyle(.secondary)
                }
            }
            .accessibilityElement(children: .combine)
            Divider()
            let layout = size.isAccessibilitySize ? AnyLayout(VStackLayout(alignment: .leading, spacing: 8)) : AnyLayout(HStackLayout())
            layout {
                Count(value: model.waiting, label: "Waiting")
                Count(value: model.sent, label: "Sent")
                Count(value: model.problems, label: model.problems == 1 ? "Problem" : "Problems")
            }
            if let current = model.current {
                VStack(alignment: .leading, spacing: 6) {
                    Text(current.name).font(.subheadline.weight(.medium)).lineLimit(1).truncationMode(.middle)
                    ProgressView(value: current.progress)
                }
                .accessibilityElement(children: .ignore)
                .accessibilityLabel("Sending \(current.name)")
                .accessibilityValue(current.progress.formatted(.percent.precision(.fractionLength(0))))
            }
            VStack(alignment: .leading, spacing: 4) {
                if model.linkLost { Text("Connection lost. Sending continues when the PC is back.") }
                else if !model.message.isEmpty { Text(model.message) }
                if let last = model.lastSync {
                    Text("Last sync: \(last, format: .relative(presentation: .named))")
                } else { Text("Last sync: never") }
            }
            .font(.footnote).foregroundStyle(.secondary)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding()
        .background(Color(.secondarySystemGroupedBackground), in: .rect(cornerRadius: 24))
    }
}

private struct Count: View {
    let value: Int, label: String
    @Environment(\.accessibilityReduceMotion) private var still
    var body: some View {
        VStack(alignment: .leading) {
            Text(value, format: .number).font(.title.bold()).monospacedDigit().minimumScaleFactor(0.6).lineLimit(1)
                .contentTransition(still ? .identity : .numericText())
                .animation(still ? nil : .default, value: value)
            Text(label).font(.caption).foregroundStyle(.secondary)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .accessibilityElement(children: .combine)
    }
}

private struct SyncButton: View {
    @Environment(AppModel.self) private var model
    var body: some View {
        if model.syncing {
            Button { model.stop() } label: { label(model.stopping ? "Stopping…" : "Stop", "stop.fill") }
                .buttonStyle(.glass).controlSize(.large).disabled(model.stopping)
        } else {
            Button { model.startSync() } label: { label("Sync Now", "arrow.triangle.2.circlepath") }
                .buttonStyle(.glassProminent).controlSize(.large).disabled(model.needsNewPairing)
        }
    }
    private func label(_ text: LocalizedStringKey, _ image: String) -> some View {
        Label(text, systemImage: image).font(.headline).frame(minWidth: 180)
    }
}

private struct RecentGrid: View {
    @Environment(AppModel.self) private var model
    @Binding var selected: PHAsset?
    var body: some View {
        if model.recent.isEmpty {
            ContentUnavailableView("No Photos", systemImage: "photo.on.rectangle", description: Text("Photos you take appear here."))
        } else {
            LazyVGrid(columns: [GridItem(.adaptive(minimum: 100), spacing: 3)], spacing: 3) {
                ForEach(model.recent) { asset in
                    let mark = model.mark(for: asset)
                    Button { selected = asset } label: { Thumbnail(asset: asset, side: 130).overlay(alignment: .bottomTrailing) { MarkView(mark: mark) } }
                        .buttonStyle(.plain)
                        .accessibilityLabel("\(asset.mediaType == .video ? "Video" : "Photo"), \(asset.creationDate?.formatted(date: .abbreviated, time: .shortened) ?? "no date")")
                        .accessibilityValue(mark.title)
                }
            }
            .clipShape(.rect(cornerRadius: 16))
        }
    }
}

extension Mark {
    var title: String {
        switch self {
        case .notIncluded: "Not included"
        case .waiting: "Waiting"
        case .sending: "Sending"
        case .onPC: "On your PC"
        case .onPixel: "On your Pixel"
        case .confirmed: "In Google Photos"
        case .problem: "Problem"
        }
    }
    var explanation: String {
        switch self {
        case .notIncluded: "Your settings leave this item out of the backup."
        case .waiting: "This has not been sent yet."
        case .sending: "This is being sent now."
        case .onPC: "The PC has a checked copy of the original."
        case .onPixel: "The PC has a checked copy, and it was delivered to the Pixel."
        case .confirmed: "The PC has a checked copy, and you confirmed it is in Google Photos."
        case .problem(let why): why
        }
    }
    var symbol: String? {
        switch self {
        case .notIncluded: nil
        case .waiting: "clock.fill"
        case .sending: "arrow.up.circle.fill"
        case .onPC: "checkmark.circle.fill"
        case .onPixel, .confirmed: "checkmark.seal.fill"
        case .problem: "exclamationmark.triangle.fill"
        }
    }
    var color: Color {
        switch self {
        case .notIncluded, .waiting: .gray
        case .sending: .blue
        case .onPC: .green
        case .onPixel, .confirmed: .indigo
        case .problem: .red
        }
    }
}

private struct MarkView: View {
    let mark: Mark
    var body: some View {
        if let symbol = mark.symbol {
            Image(systemName: symbol)
                .symbolRenderingMode(.palette).foregroundStyle(.white, mark.color)
                .font(.system(size: 20)).shadow(radius: 1.5).padding(5)
        }
    }
}

struct Thumbnail: View {
    let asset: PHAsset
    let side: CGFloat
    @Environment(\.displayScale) private var scale
    @State private var image: UIImage?

    var body: some View {
        Color(.secondarySystemFill)
            .aspectRatio(1, contentMode: .fit)
            .overlay { if let image { Image(uiImage: image).resizable().scaledToFill() } }
            .overlay(alignment: .topLeading) {
                if asset.mediaType == .video {
                    Image(systemName: "video.fill").font(.caption).foregroundStyle(.white).shadow(radius: 2).padding(6)
                }
            }
            .clipped()
            .contentShape(.rect)
            .task(id: asset.localIdentifier) {
                for await next in Self.images(asset, side * scale) { image = next }
            }
    }

    private static func images(_ asset: PHAsset, _ pixels: CGFloat) -> AsyncStream<UIImage> {
        AsyncStream { feed in
            let options = PHImageRequestOptions()
            options.deliveryMode = .opportunistic
            options.resizeMode = .fast
            let id = PHImageManager.default().requestImage(for: asset, targetSize: CGSize(width: pixels, height: pixels), contentMode: .aspectFill, options: options) { image, info in
                if let image { feed.yield(image) }
                if info?[PHImageResultIsDegradedKey] as? Bool != true { feed.finish() }
            }
            feed.onTermination = { _ in PHImageManager.default().cancelImageRequest(id) }
        }
    }
}

private struct PhotoSheet: View {
    let asset: PHAsset
    @Environment(AppModel.self) private var model
    @Environment(\.dismiss) private var dismiss
    var body: some View {
        let mark = model.mark(for: asset)
        NavigationStack {
            ScrollView {
                VStack(spacing: 16) {
                    Thumbnail(asset: asset, side: 160).frame(width: 160).clipShape(.rect(cornerRadius: 16)).accessibilityHidden(true)
                    Label { Text(mark.title) } icon: { if let symbol = mark.symbol { Image(systemName: symbol).foregroundStyle(mark.color) } }
                        .font(.title3.bold())
                    Text(mark.explanation).multilineTextAlignment(.center).foregroundStyle(.secondary)
                    if case .problem = mark {
                        Button("Retry") { Task { await model.retry(asset.localIdentifier) }; dismiss() }
                            .buttonStyle(.glassProminent).controlSize(.large)
                    }
                }
                .frame(maxWidth: .infinity)
                .padding()
            }
            .toolbar { ToolbarItem(placement: .confirmationAction) { Button("Done", systemImage: "checkmark") { dismiss() } } }
        }
        .presentationDetents([.medium, .large])
    }
}
