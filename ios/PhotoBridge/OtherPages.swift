import PhotoBridgeCore
import Photos
import SwiftUI

// MARK: Albums

/// Albums as they are in Photos. Backing up whole albums comes in a later version, so there are no buttons for it here.
struct AlbumsView: View {
    struct Album: Identifiable, Hashable { let id: String, title: String, count: Int, covers: [PHAsset], collection: PHAssetCollection }
    @Environment(AppModel.self) private var model
    @State private var shared: [Album] = []
    @State private var mine: [Album] = []
    @State private var loaded = false

    var body: some View {
        NavigationStack {
            Page(title: "Albums") {
                if loaded, shared.isEmpty, mine.isEmpty {
                    Text("No albums yet. The ones you make or share in Photos appear here.").font(.fig(17)).foregroundStyle(.ink2).padding(.top, 20)
                }
                if !mine.isEmpty {
                    Text("My albums").heading(22).padding(.bottom, 14)
                    ScrollView(.horizontal) {
                        LazyHStack(alignment: .top, spacing: 14) {
                            ForEach(mine) { album in link(album) { small(album) } }
                        }
                        .scrollTargetLayout()
                    }
                    .scrollIndicators(.hidden).scrollClipDisabled().scrollTargetBehavior(.viewAligned).padding(.bottom, 32)
                }
                if !shared.isEmpty {
                    Text("Shared albums").heading(22).padding(.bottom, 14)
                    LazyVStack(alignment: .leading, spacing: 24) { ForEach(shared) { album in link(album) { large(album) } } }
                    Text("Shared albums stay in iCloud. Sandook doesn’t back them up yet.").font(.body15).foregroundStyle(.ink2).padding(.top, 24)
                }
            }
            .toolbar(.hidden, for: .navigationBar)
            .navigationDestination(for: Album.self) { AlbumView(album: $0) }
        }
        .task(id: model.recent.first?.localIdentifier) {
            (shared, mine) = await Self.load()
            loaded = true
        }
    }

    private func link(_ album: Album, @ViewBuilder _ label: () -> some View) -> some View {
        NavigationLink(value: album) { label() }.buttonStyle(Press()).accessibilityElement(children: .combine)
    }
    private func words(_ album: Album) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            Text(album.title).font(.row).foregroundStyle(.ink).lineLimit(2).multilineTextAlignment(.leading)
            Text(album.count == 1 ? "1 item" : "\(album.count.formatted()) items").font(.body15).foregroundStyle(.ink2)
        }
    }
    private func cover(_ album: Album, _ n: Int, _ side: CGFloat) -> some View {
        Group { if n < album.covers.count { Thumbnail(asset: album.covers[n], side: side, symbol: false) } else { Color.card } }
    }
    private func large(_ album: Album) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack(spacing: 3) {
                cover(album, 0, 240)
                if album.covers.count > 1 { VStack(spacing: 3) { cover(album, 1, 120); cover(album, 2, 120) }.containerRelativeFrame(.horizontal) { width, _ in (width - 40) / 3 } }
            }
            .frame(height: 236).clipShape(.rect(cornerRadius: 24))
            words(album)
        }
    }
    private func small(_ album: Album) -> some View {
        VStack(alignment: .leading, spacing: 9) { cover(album, 0, 160).frame(width: 160, height: 160).clipShape(.rect(cornerRadius: 20)); words(album) }.frame(width: 160, alignment: .leading)
    }

    @concurrent private static func load() async -> ([Album], [Album]) {
        func albums(_ subtype: PHAssetCollectionSubtype) -> [Album] {
            var found: [Album] = []
            PHAssetCollection.fetchAssetCollections(with: .album, subtype: subtype, options: nil).enumerateObjects { album, _, _ in
                let options = PHFetchOptions()
                options.sortDescriptors = [NSSortDescriptor(key: "creationDate", ascending: false)]
                let items = PHAsset.fetchAssets(in: album, options: options)
                found.append(Album(id: album.localIdentifier, title: album.localizedTitle ?? "Album", count: items.count,
                                   covers: items.objects(at: IndexSet(0..<min(3, items.count))), collection: album))
            }
            return found
        }
        return (albums(.albumCloudShared), albums(.albumRegular))
    }
}

private struct AlbumView: View {
    let album: AlbumsView.Album
    @State private var items: PHFetchResult<PHAsset>?
    @State private var selected: Shown?
    @Namespace private var place
    var body: some View {
        ScrollView {
            if let items {
                LazyVGrid(columns: [GridItem(.adaptive(minimum: 105), spacing: 4)], spacing: 4) {
                    ForEach(0..<items.count, id: \.self) { n in
                        let asset = items.object(at: n)
                        Button { selected = Shown(asset: asset) } label: { Thumbnail(asset: asset, side: 130).aspectRatio(1, contentMode: .fit).clipShape(.rect(cornerRadius: 10)) }
                            .buttonStyle(Press()).matchedTransitionSource(id: asset.localIdentifier, in: place)
                            .accessibilityLabel("\(asset.mediaType == .video ? "Video" : "Photo"), \(asset.creationDate?.said ?? "no date")")
                    }
                }
                .padding(.horizontal, 12)
            }
        }
        .frame(maxWidth: .infinity).background(.page).navigationTitle(album.title).navigationBarTitleDisplayMode(.inline).toolbarVisibility(.visible, for: .navigationBar)
        .onAppear {
            guard items == nil else { return }
            let options = PHFetchOptions()
            options.sortDescriptors = [NSSortDescriptor(key: "creationDate", ascending: false)]
            items = PHAsset.fetchAssets(in: album.collection, options: options)
        }
        .fullScreenCover(item: $selected) { PhotoView(asset: $0.asset).navigationTransition(.zoom(sourceID: $0.id, in: place)) }
    }
}

// MARK: Devices

struct DevicesView: View {
    @Environment(AppModel.self) private var model
    @State private var pairing = false
    var body: some View {
        Page(title: "Your devices") {
            VStack(spacing: 14) {
                if model.needsNewPairing { Notice(text: "Your PC no longer knows this iPhone.", action: "Pair again") { pairing = true } }
                Device(name: model.pairing?.hub ?? "Home PC", line: model.pairing == nil ? "Not paired" : model.online ? "Online" : "Not answering",
                       count: model.pairing == nil ? "Scan the code on your PC" : (model.hub?.stored ?? model.hub?.files).map(\.many) ?? "\(model.sent.many) from this iPhone") { PCDrawing() }
                if let pixel = model.hub?.pixel {
                    Device(name: pixel.name, line: line(pixel), count: "\((pixel.delivered ?? 0).many) delivered") { PhoneDrawing(tilt: 8, sky: .init(red: 0.75, green: 0.85, blue: 0.9), hill: .init(red: 0.24, green: 0.49, blue: 0.56)) }
                } else {
                    Device(name: "Pixel", line: model.hub?.stored == nil ? "Known by your PC only" : "Not paired with your PC", count: "Pair it on the PC, under Devices") { PhoneDrawing(tilt: 8, sky: .init(red: 0.75, green: 0.85, blue: 0.9), hill: .init(red: 0.24, green: 0.49, blue: 0.56)) }
                }
                Device(name: "This iPhone", line: battery, count: model.waiting > 0 ? "\(model.waiting.formatted()) left to send" : "Nothing left to send") { PhoneDrawing(tilt: -8, sky: .init(red: 0.96, green: 0.89, blue: 0.85), hill: .kumkum) }
                if model.pairing == nil { MainButton(title: "Scan pairing code") { pairing = true }.padding(.top, 8) }
            }
        }
        .sheet(isPresented: $pairing) { NavigationStack { PairView() } }
    }
    private func line(_ pixel: PixelStatus) -> String {
        let level = pixel.battery.flatMap { $0 >= 0 ? "\($0)%" : nil }
        let seen = pixel.last_seen.map { "Last seen \(Date(timeIntervalSince1970: $0).formatted(.relative(presentation: .named)))" } ?? "Offline"
        let start = pixel.charging == 1 && pixel.online ? "Charging" : pixel.online ? "Online" : seen
        return [start, level].compactMap(\.self).joined(separator: ", ")
    }
    private var battery: String {
        let level = UIDevice.current.batteryLevel, charging = UIDevice.current.batteryState != .unplugged && UIDevice.current.batteryState != .unknown
        return level < 0 ? UIDevice.current.model : "\(charging ? "Charging" : "Battery"), \(level.formatted(.percent.precision(.fractionLength(0))))"
    }
}

private struct Device<Drawing: View>: View {
    let name: String, line: String, count: String
    @ViewBuilder let drawing: Drawing
    @Environment(\.dynamicTypeSize) private var size
    var body: some View {
        HStack(spacing: 8) {
            VStack(alignment: .leading, spacing: 4) {
                Text(name).font(.fig(20, .bold, .title3)).tracking(-0.3).foregroundStyle(.ink)
                Text(line).font(.body15).foregroundStyle(.ink2)
                Text(count).font(.fig(15, .semibold, .subheadline)).foregroundStyle(.ink).padding(.top, 16)
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            if !size.isAccessibilitySize { drawing.frame(width: 138, height: 144).accessibilityHidden(true) }
        }
        .padding(.leading, 22).padding(.trailing, 12).padding(.vertical, size.isAccessibilitySize ? 20 : 8).frame(minHeight: 160)
        .background(.card, in: .rect(cornerRadius: 24))
        .accessibilityElement(children: .combine)
    }
}

private struct Hills: Shape {
    func path(in r: CGRect) -> Path {
        Path { p in
            p.move(to: .init(x: 0, y: r.height * 0.72)); p.addLine(to: .init(x: r.width * 0.28, y: r.height * 0.42))
            p.addLine(to: .init(x: r.width * 0.5, y: r.height * 0.68)); p.addLine(to: .init(x: r.width * 0.68, y: r.height * 0.52))
            p.addLine(to: .init(x: r.width, y: r.height * 0.86)); p.addLine(to: .init(x: r.width, y: r.height)); p.addLine(to: .init(x: 0, y: r.height)); p.closeSubpath()
        }
    }
}
private struct PCDrawing: View {
    var body: some View {
        VStack(spacing: 0) {
            ZStack(alignment: .topTrailing) {
                Color(red: 0.94, green: 0.79, blue: 0.42); Hills().fill(.kumkum); Circle().fill(.white).frame(width: 18).padding(12)
            }
            .clipShape(.rect(cornerRadius: 5)).padding(7).frame(width: 136, height: 88).background(.shell, in: .rect(cornerRadius: 10))
            UnevenRoundedRectangle().fill(Color(red: 0.55, green: 0.52, blue: 0.49)).frame(width: 26, height: 18)
            Capsule().fill(.shell).frame(width: 58, height: 7)
        }
    }
}
private struct PhoneDrawing: View {
    let tilt: Double, sky: Color, hill: Color
    var body: some View {
        ZStack(alignment: .top) {
            sky; Hills().fill(hill)
            Circle().fill(Color(red: 0.94, green: 0.79, blue: 0.42)).frame(width: 18).offset(x: 12, y: 30)
            Capsule().fill(.shell).frame(width: 20, height: 6).padding(.top, 5)
        }
        .clipShape(.rect(cornerRadius: 11)).padding(5).frame(width: 70, height: 134).background(.shell, in: .rect(cornerRadius: 15)).rotationEffect(.degrees(tilt))
    }
}
