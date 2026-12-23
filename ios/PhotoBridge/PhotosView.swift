import Photos
import SwiftUI

/// The photo that is open. Own type on purpose: making PHAsset itself Identifiable stops the app when a second page presents one.
struct Shown: Identifiable { let asset: PHAsset; var id: String { asset.localIdentifier } }

struct PhotosView: View {
    @Environment(AppModel.self) private var model
    @Environment(\.accessibilityReduceMotion) private var still
    @Environment(\.openURL) private var openURL
    @State private var scrolled = false
    @State private var open = false
    @State private var pairing = false
    @State private var selected: Shown?
    @State private var position = ScrollPosition(edge: .top)
    @State private var width: CGFloat = 0
    @Namespace private var place

    var body: some View {
        ZStack(alignment: .top) {
            ScrollView {
                VStack(alignment: .leading, spacing: 0) {
                    Color.clear.frame(height: 148)
                    VStack(spacing: 12) { notices }.padding(.horizontal, 20)
                    sections
                }
                .padding(.bottom, 24)
                .background(alignment: .top) { Ambient(asset: model.recent.first) }
            }
            .scrollPosition($position)
            .scrollDisabled(open)
            .accessibilityHidden(open)
            .onScrollGeometryChange(for: Bool.self) { $0.contentOffset.y + $0.contentInsets.top > 36 } action: { _, now in
                withAnimation(still ? .easeInOut(duration: 0.2) : .spring(duration: 0.45, bounce: 0.15)) { scrolled = now }
            }
            Color.black.opacity(open ? 0.55 : 0).ignoresSafeArea().allowsHitTesting(open)
                .onTapGesture { toggle(false) }.accessibilityHidden(true)
            GlassEffectContainer(spacing: 4) {
                ZStack(alignment: .topLeading) {
                    if !open { FilterBar(width: max(0, width - (scrolled ? 70 : 0)), choose: choose).offset(y: scrolled ? 0 : 68) }
                    StatusBar(open: open, small: scrolled && !open, toggle: { toggle(!open) }, pair: { toggle(false); pairing = true })
                        .frame(width: scrolled && !open ? 60 : width)
                        .offset(x: scrolled && !open ? max(0, width - 60) : 0)
                }
                .frame(maxWidth: .infinity, alignment: .topLeading)
            }
            .onGeometryChange(for: CGFloat.self) { $0.size.width } action: { width = $0 }
            .padding(.horizontal, 12).padding(.top, 6)
        }
        .background(.page)
        .sheet(isPresented: $pairing) { NavigationStack { PairView() } }
        .fullScreenCover(item: $selected) { shown in
            PhotoView(asset: shown.asset).navigationTransition(.zoom(sourceID: shown.id, in: place))
        }
    }

    private func toggle(_ to: Bool) { withAnimation(still ? .easeInOut(duration: 0.2) : .spring(duration: 0.5, bounce: 0.2)) { open = to } }
    private func choose(_ filter: Filter) {
        withAnimation(still ? .easeInOut(duration: 0.2) : .spring(duration: 0.45, bounce: 0.25)) { model.filter = filter }
        position.scrollTo(edge: .top)
    }

    @ViewBuilder private var notices: some View {
        if model.needsNewPairing { Notice(text: "Your PC no longer knows this iPhone.", action: "Pair again") { pairing = true } }
        if model.access == .limited {
            Notice(text: "Only the photos you selected are backed up.", action: "Allow all photos") { openURL(URL(string: UIApplication.openSettingsURLString)!) }
        }
        if model.problems > 0 {
            Notice(text: "\(model.problems.many) couldn’t be sent.", action: "Try again") { Task { await model.retry(nil) } }
        }
    }

    @ViewBuilder private var sections: some View {
        let today = model.recent.filter { $0.creationDate.map(Calendar.current.isDateInToday) ?? false }
        let older = model.recent.filter { !($0.creationDate.map(Calendar.current.isDateInToday) ?? false) }
        let safe = older.filter(model.isSafe), rest = older.filter { !model.isSafe($0) }
        if model.recent.isEmpty, model.loaded {
            Text(model.filter == .all ? "No photos here yet. New ones appear after you take them." : "Nothing here yet.")
                .font(.fig(17)).foregroundStyle(.ink2).multilineTextAlignment(.center).frame(maxWidth: .infinity).padding(40).padding(.top, 40)
        }
        if !today.isEmpty { heading("New today"); row(today) }
        if !rest.isEmpty {
            heading(today.isEmpty && safe.isEmpty ? "On this iPhone" : "Only on this iPhone")
            if safe.isEmpty { grid(rest) } else { row(rest) }
        }
        if !safe.isEmpty { heading("Safe at home"); grid(safe) }
        if model.hasMore {
            ProgressView().frame(maxWidth: .infinity, minHeight: 60).id(model.recent.count)
                .onScrollVisibilityChange(threshold: 0.1) { if $0 { model.loadMore() } }
        }
    }
    private func heading(_ text: String) -> some View { Text(text).heading(24).padding(.horizontal, 20).padding(.top, 24).padding(.bottom, 14) }

    private func row(_ assets: [PHAsset]) -> some View {
        ScrollView(.horizontal) {
            LazyHStack(alignment: .top, spacing: 14) { ForEach(assets, id: \.localIdentifier) { card($0, 244, 268).frame(width: 244) } }.scrollTargetLayout()
        }
        .contentMargins(.horizontal, 20, for: .scrollContent).scrollIndicators(.hidden).scrollTargetBehavior(.viewAligned)
    }
    private func grid(_ assets: [PHAsset]) -> some View {
        LazyVGrid(columns: [GridItem(.flexible(), spacing: 14), GridItem(.flexible())], spacing: 20) { ForEach(assets, id: \.localIdentifier) { card($0, 180, 170) } }
            .padding(.horizontal, 20)
    }
    private func card(_ asset: PHAsset, _ side: CGFloat, _ height: CGFloat) -> some View {
        Button { selected = Shown(asset: asset) } label: { PhotoCard(asset: asset, side: side, height: height, place: place) }.buttonStyle(Press())
            .transition(still ? .opacity : .scale(scale: 0.94).combined(with: .opacity))
    }
}


private struct PhotoCard: View {
    let asset: PHAsset, side: CGFloat, height: CGFloat, place: Namespace.ID
    @Environment(AppModel.self) private var model
    var body: some View {
        let mark = model.mark(for: asset)
        VStack(alignment: .leading, spacing: 2) {
            Thumbnail(asset: asset, side: max(side, height)).frame(height: height)
                .clipShape(.rect(cornerRadius: height > 200 ? 22 : 20))
                .matchedTransitionSource(id: asset.localIdentifier, in: place) { $0.clipShape(.rect(cornerRadius: 20)) }
                .overlay(alignment: .topTrailing) { Badge(mark: mark).padding(10) }
                .padding(.bottom, 7)
            Text(asset.creationDate?.said ?? "No date").font(.fig(height > 200 ? 16 : 15, .semibold)).foregroundStyle(.ink).lineLimit(2)
            Text(mark.title).font(.fig(14, .regular, .subheadline)).foregroundStyle(mark.isProblem ? .amber : .ink2).lineLimit(2)
        }
        .multilineTextAlignment(.leading)
        .frame(maxWidth: .infinity, alignment: .leading)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("\(asset.mediaType == .video ? "Video" : "Photo"), \(asset.creationDate?.said ?? "no date")")
        .accessibilityValue(mark.title)
    }
}

/// White in both modes: a red arrow while waiting, a near-black tick only when the PC confirmed the file.
private struct Badge: View {
    let mark: Mark
    @Environment(\.accessibilityReduceMotion) private var still
    var body: some View {
        if let symbol = mark.symbol {
            Image(systemName: symbol).font(.system(size: 15, weight: .bold))
                .foregroundStyle(mark.isDone ? Color(red: 0.12, green: 0.11, blue: 0.11) : mark.isProblem ? Color(red: 0.6, green: 0.35, blue: 0) : .kumkum)
                .frame(width: 34, height: 34).background(.white, in: .circle).shadow(color: .black.opacity(0.18), radius: 3, y: 1)
                .keyframeAnimator(initialValue: 1, trigger: mark.isDone) { view, size in view.scaleEffect(size) } keyframes: { _ in
                    if mark.isDone, !still { MoveKeyframe(0.3); SpringKeyframe(1.22, duration: 0.25); SpringKeyframe(1, duration: 0.25) } else { MoveKeyframe(1) }
                }
        }
    }
}

extension Mark {
    var isDone: Bool { switch self { case .onPC, .onPixel, .confirmed: true; default: false } }
    var isProblem: Bool { if case .problem = self { true } else { false } }
    var title: String {
        switch self {
        case .notIncluded: "Not included"
        case .waiting: "Waiting to send"
        case .sending(let part): "Sending, \(part.formatted(.percent.precision(.fractionLength(0))))"
        case .onPC, .confirmed: "Safe on your PC"
        case .onPixel: "On your PC and Pixel"
        case .problem: "Couldn’t be sent"
        }
    }
    var symbol: String? {
        switch self {
        case .notIncluded: nil
        case .waiting, .sending: "arrow.up"
        case .onPC, .onPixel, .confirmed: "checkmark"
        case .problem: "exclamationmark"
        }
    }
}

/// The newest photo, blurred, so the glass at the top has something to bend.
private struct Ambient: View {
    let asset: PHAsset?
    @Environment(\.colorScheme) private var scheme
    @Environment(\.accessibilityReduceTransparency) private var plain
    var body: some View {
        if let asset, !plain {
            Thumbnail(asset: asset, side: 120, symbol: false).frame(maxWidth: .infinity).frame(height: 300)
                .blur(radius: 28, opaque: true).opacity(scheme == .dark ? 0.45 : 0.75)
                .mask { LinearGradient(colors: [.black, .black, .clear], startPoint: .top, endPoint: .bottom) }
                .padding(.top, -70).allowsHitTesting(false).accessibilityHidden(true)
        }
    }
}

private struct FilterBar: View {
    let width: CGFloat
    let choose: (Filter) -> Void
    @Environment(AppModel.self) private var model
    @Environment(\.accessibilityReduceMotion) private var still
    @State private var held: CGFloat?
    private static let icons: [Filter: String] = [.all: "square.on.square", .videos: "video", .live: "livephoto", .edited: "pencil", .raw: "camera"]

    var body: some View {
        let all = Filter.allCases, step = max(1, (width - 8) / CGFloat(all.count))
        let chosen = held ?? CGFloat(all.firstIndex(of: model.filter) ?? 0) * step
        let near = min(all.count - 1, max(0, Int((chosen / step).rounded())))
        HStack(spacing: 0) {
            ForEach(Array(all.enumerated()), id: \.element) { n, filter in
                Button { choose(filter) } label: {
                    VStack(spacing: 3) {
                        Image(systemName: Self.icons[filter]!).font(.system(size: 19, weight: .medium)).frame(height: 23)
                            .symbolEffect(.bounce, options: .nonRepeating, value: !still && model.filter == filter)
                        Text(filter.rawValue).font(.fig(11.5, .semibold, .caption2)).lineLimit(1).minimumScaleFactor(0.8)
                    }
                    .foregroundStyle(n == near ? .kumkumText : .ink).frame(maxWidth: .infinity, maxHeight: .infinity).contentShape(.rect)
                }
                .buttonStyle(.plain).accessibilityAddTraits(model.filter == filter ? .isSelected : [])
            }
        }
        .background(alignment: .leading) {
            Capsule().fill(.primary.opacity(0.12)).frame(width: step, height: 52).scaleEffect(held == nil || still ? 1 : 1.06).offset(x: chosen)
        }
        .padding(.horizontal, 4).frame(width: width, height: 60)
        .dynamicTypeSize(...DynamicTypeSize.xxxLarge)
        .contentShape(.capsule)
        .glassEffect(.regular.interactive(), in: .capsule)
        .simultaneousGesture(DragGesture(minimumDistance: 8).onChanged { drag in
            withAnimation(.interactiveSpring) { held = min(step * CGFloat(all.count - 1), max(0, drag.location.x - 4 - step / 2)) }
        }.onEnded { _ in
            withAnimation(still ? .easeInOut(duration: 0.2) : .spring(duration: 0.5, bounce: 0.25)) { held = nil }
            choose(all[near])
        })
        .accessibilityElement(children: .contain).accessibilityLabel("Show")
    }
}

/// One bar that always tells what is happening. It opens into the steps on the way home.
private struct StatusBar: View {
    let open: Bool, small: Bool
    let toggle: () -> Void, pair: () -> Void
    @Environment(AppModel.self) private var model

    var body: some View {
        VStack(spacing: 0) {
            Button(action: toggle) {
                HStack(spacing: 12) {
                    Ring()
                    if !small {
                        VStack(alignment: .leading, spacing: 1) {
                            Text(title).font(.fig(16, .bold)).foregroundStyle(.ink).lineLimit(1).minimumScaleFactor(0.75).contentTransition(.numericText())
                            Text(note).font(.fig(13.5, .regular, .footnote)).foregroundStyle(.ink.opacity(0.8)).lineLimit(1).minimumScaleFactor(0.75)
                        }
                        Spacer(minLength: 0)
                        Image(systemName: "chevron.down").font(.system(size: 16, weight: .semibold)).foregroundStyle(.ink).rotationEffect(.degrees(open ? 180 : 0))
                    }
                }
                .padding(.leading, 9).padding(.trailing, small ? 9 : 18).frame(height: 60).contentShape(.rect)
            }
            .buttonStyle(.plain)
            .accessibilityElement(children: .ignore).accessibilityAddTraits(.isButton)
            .accessibilityLabel("\(title). \(note)").accessibilityHint(open ? "Closes the details" : "Shows the details")
            if open { panel.transition(.opacity) }
        }
        .dynamicTypeSize(...DynamicTypeSize.accessibility1)
        .clipShape(.rect(cornerRadius: 30))
        .glassEffect(.regular.interactive(!open), in: .rect(cornerRadius: 30))
        .accessibilityAddTraits(open ? .isModal : [])
    }

    private var title: String {
        if model.pairing == nil { return "No PC paired" }
        if model.needsNewPairing { return "Pair your PC again" }
        if model.syncing { return model.waiting > 0 ? "\(model.waiting.many) on \(model.waiting == 1 ? "its" : "their") way" : "Checking with your PC" }
        if !model.loaded { return "Looking at your photos" }
        if model.waiting > 0 { return "\(model.waiting.many) waiting" }
        if model.sent == 0 { return "Nothing to send yet" }
        return "\(model.sent.many) on your PC"
    }
    private var note: String {
        if model.pairing == nil || model.needsNewPairing { return "Scan the code on your PC" }
        if model.syncing { return model.stopping ? "Stopping" : model.linkLost ? "Waiting for your PC to answer" : "Sending to your PC" }
        if !model.loaded { return "One moment" }
        if model.waiting > 0 { return model.online ? "Ready to send to your PC" : "Your PC isn’t answering" }
        return model.lastSync.map { "All checked \($0.formatted(.relative(presentation: .named)))" } ?? (model.online ? "Your PC is ready" : "Your PC isn’t answering")
    }

    private var panel: some View {
        VStack(alignment: .leading, spacing: 0) {
            Stop(symbol: "iphone", name: "iPhone", text: model.waiting > 0 ? "\(model.waiting.formatted()) waiting" : "Nothing waiting")
            Trail(asset: model.syncing && !model.linkLost ? model.current?.id : nil)
            Stop(symbol: "desktopcomputer", name: model.pairing?.hub ?? "Home PC", text: model.pairing == nil ? "Not paired" : "\(model.sent.formatted()) from this iPhone checked and stored")
            Trail(asset: nil)
            Stop(symbol: "smartphone", name: "Pixel", text: pixel)
            if !model.message.isEmpty, model.waiting > 0 || !model.syncing, !model.message.hasPrefix("Sending ") {
                Text(model.message).font(.body15).foregroundStyle(model.syncing ? .ink2 : .amber).fixedSize(horizontal: false, vertical: true).padding(.top, 14)
            }
            button.padding(.top, 18)
        }
        .padding(.horizontal, 24).padding(.top, 14).padding(.bottom, 20)
    }
    private var pixel: String {
        guard let pixel = model.hub?.pixel else { return model.hub?.stored == nil ? "Gets your camera photos from the PC" : "Not paired with your PC" }
        return "\((pixel.delivered ?? 0).formatted()) delivered"
    }
    @ViewBuilder private var button: some View {
        if model.pairing == nil || model.needsNewPairing { MainButton(title: "Scan pairing code", action: pair) }
        else if model.syncing { MainButton(title: model.stopping ? "Stopping" : "Stop", color: .neutral) { model.stop() }.disabled(model.stopping) }
        else if model.waiting == 0, let last = model.lastSync, last.timeIntervalSinceNow > -90 { MainButton(title: "Done", color: .neutral, action: toggle) }
        else { MainButton(title: "Sync now") { model.startSync() } }
    }

    private struct Stop: View {
        let symbol: String, name: String, text: String
        var body: some View {
            HStack(spacing: 18) {
                Image(systemName: symbol).font(.system(size: 21, weight: .medium)).foregroundStyle(.ink)
                    .frame(width: 54, height: 54).background(.primary.opacity(0.08), in: .rect(cornerRadius: 18)).accessibilityHidden(true)
                VStack(alignment: .leading, spacing: 2) {
                    Text(name).font(.row).foregroundStyle(.ink).lineLimit(1)
                    Text(text).font(.body15).foregroundStyle(.ink.opacity(0.8)).lineLimit(2).contentTransition(.numericText())
                }
                Spacer(minLength: 0)
            }
            .accessibilityElement(children: .combine)
        }
    }

    /// The dotted line. While a photo is really being sent, small copies of it travel down.
    private struct Trail: View {
        let asset: String?
        @Environment(\.accessibilityReduceMotion) private var still
        @State private var photo: PHAsset?
        var body: some View {
            Path { $0.move(to: .init(x: 27, y: 4)); $0.addLine(to: .init(x: 27, y: 40)) }
                .stroke(.ink2.opacity(0.7), style: .init(lineWidth: 2, lineCap: .round, dash: [0.5, 7]))
                .frame(height: 44)
                .overlay(alignment: .topLeading) {
                    if let photo, asset != nil, !still {
                        TimelineView(.animation) { time in
                            let part = time.date.timeIntervalSinceReferenceDate.truncatingRemainder(dividingBy: 1.1) / 1.1
                            Thumbnail(asset: photo, side: 30, symbol: false).frame(width: 28, height: 28).clipShape(.rect(cornerRadius: 8))
                                .offset(x: 13, y: -14 + 44 * part).opacity(min(1, 5 * min(part, 1 - part)))
                        }
                    }
                }
                .clipped().accessibilityHidden(true)
                .onChange(of: asset, initial: true) { photo = asset.flatMap { PHAsset.fetchAssets(withLocalIdentifiers: [$0], options: nil).firstObject } }
        }
    }
}

private struct Ring: View {
    @Environment(AppModel.self) private var model
    @Environment(\.accessibilityReduceMotion) private var still
    var body: some View {
        let done = model.pairing != nil && !model.needsNewPairing && !model.syncing && model.waiting == 0 && model.sent > 0
        ZStack {
            Circle().stroke(.primary.opacity(0.12), lineWidth: 4)
            if done { Circle().fill(.kumkum) }
            Circle().trim(from: 0, to: done ? 1 : max(0.015, model.progress)).stroke(done ? .kumkum : .kumkumText, style: .init(lineWidth: 4, lineCap: .round)).rotationEffect(.degrees(-90))
                .animation(still ? nil : .linear(duration: 0.3), value: model.progress)
            Image(systemName: model.pairing == nil || model.needsNewPairing ? "qrcode" : done ? "checkmark" : "arrow.up")
                .font(.system(size: 17, weight: .bold)).foregroundStyle(done ? .white : .ink).contentTransition(.symbolEffect(.replace))
        }
        .frame(width: 38, height: 38).padding(2)
    }
}

struct Thumbnail: View {
    let asset: PHAsset
    let side: CGFloat
    var symbol = true
    var fit = false
    @Environment(\.displayScale) private var scale
    @State private var image: UIImage?

    var body: some View {
        Color.card
            .overlay { if let image { Image(uiImage: image).resizable().aspectRatio(contentMode: fit ? .fit : .fill) } }
            .overlay(alignment: .bottomLeading) {
                if symbol, asset.mediaType == .video {
                    Image(systemName: "video.fill").font(.system(size: 14)).foregroundStyle(.white).shadow(radius: 3).padding(12)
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

/// One photo and where it is now.
struct PhotoView: View {
    let asset: PHAsset
    @Environment(AppModel.self) private var model
    @Environment(\.dismiss) private var dismiss
    @State private var name = ""
    @State private var fit = false
    var body: some View {
        let mark = model.mark(for: asset)
        GeometryReader { page in
            let photo = page.size.height * 0.46
            ScrollView {
                VStack(spacing: 0) {
                    Thumbnail(asset: asset, side: max(page.size.width, photo), fit: fit).frame(height: photo + page.safeAreaInsets.top + 28)
                        .onTapGesture { withAnimation { fit.toggle() } }
                        .accessibilityLabel(asset.mediaType == .video ? "Video" : "Photo").accessibilityHint("Shows the whole picture or fills the screen")
                    VStack(alignment: .leading, spacing: 0) {
                        Text(asset.creationDate?.said ?? "No date").heading(28)
                        Text(name.isEmpty ? " " : name).font(.fig(16)).foregroundStyle(.ink2).padding(.top, 4).padding(.bottom, 18).textSelection(.enabled)
                        Step(name: "iPhone", text: "Original kept", state: .yes)
                        Step(name: model.pairing?.hub ?? "Home PC", text: pc(mark), state: mark.isDone ? .yes : mark.isProblem ? .problem : .no)
                        Step(name: "Pixel", text: pixel(mark), state: mark == .onPixel ? .yes : .no)
                        // Never shown as done: nobody but Google can confirm it.
                        Step(name: "Google Photos", text: "Check in Google Photos", state: .no)
                        if mark.isProblem { MainButton(title: "Try again") { Task { await model.retry(asset.localIdentifier) }; dismiss() }.padding(.top, 14) }
                    }
                    .padding(24).frame(maxWidth: .infinity, minHeight: page.size.height * 0.54, alignment: .topLeading)
                    .background(.page, in: .rect(topLeadingRadius: 28, topTrailingRadius: 28)).padding(.top, -28)
                }
            }
            .ignoresSafeArea(edges: .top).scrollBounceBehavior(.basedOnSize)
        }
        .background(.page)
        .overlay(alignment: .topLeading) {
            Button { dismiss() } label: { Image(systemName: "chevron.left").font(.system(size: 18, weight: .semibold)).frame(width: 48, height: 48).contentShape(.circle) }
                .buttonStyle(.plain).foregroundStyle(.ink).glassEffect(.regular.interactive(), in: .circle).padding(16).accessibilityLabel("Back")
        }
        .task { name = await PhotoKitSource(scope: Scope(), mayDownload: { false }).resources(of: asset.localIdentifier).first?.name ?? "" }
    }
    private func pc(_ mark: Mark) -> String {
        switch mark {
        case .notIncluded: "Left out by your settings"
        case .waiting: "Waiting to send"
        case .sending: mark.title
        case .onPC, .onPixel, .confirmed: "Checked and stored"
        case .problem(let why): why
        }
    }
    private func pixel(_ mark: Mark) -> String {
        switch mark { case .onPixel: "Delivered"; case .onPC, .confirmed: "Not delivered yet, or kept on your PC only"; default: "After your PC" }
    }
}

private struct Step: View {
    enum Mark { case yes, no, problem }
    let name: String, text: String, state: Mark
    var body: some View {
        VStack(spacing: 0) {
            Rule()
            HStack(spacing: 14) {
                ZStack {
                    if state == .yes { Circle().fill(.ink); Image(systemName: "checkmark").font(.system(size: 12, weight: .heavy)).foregroundStyle(.page) }
                    else { Circle().strokeBorder(state == .problem ? .amber : .off, lineWidth: 2); if state == .problem { Image(systemName: "exclamationmark").font(.system(size: 13, weight: .bold)).foregroundStyle(.amber) } }
                }
                .frame(width: 28, height: 28).accessibilityHidden(true)
                VStack(alignment: .leading, spacing: 2) {
                    Text(name).font(.row).foregroundStyle(.ink)
                    Text(text).font(.body15).foregroundStyle(state == .problem ? .amber : .ink2).fixedSize(horizontal: false, vertical: true)
                }
                Spacer(minLength: 0)
            }
            .frame(minHeight: 62).padding(.vertical, 2)
            .accessibilityElement(children: .combine).accessibilityValue(state == .yes ? "Done" : "Not done")
        }
    }
}
