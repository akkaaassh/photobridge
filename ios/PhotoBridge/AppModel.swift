import Observation
import PhotoBridgeCore
import Photos
import UIKit

enum Mark: Equatable {
    case notIncluded, waiting, sending(Double), onPC, onPixel, confirmed, problem(String)
}

enum Filter: String, CaseIterable { case all = "All", videos = "Videos", live = "Live", edited = "Edited", raw = "RAW" }

@MainActor @Observable
final class AppModel {
    static let shared = AppModel()

    // Setup
    private(set) var pairing = Keychain.pairing
    private(set) var access = PHPhotoLibrary.authorizationStatus(for: .readWrite)
    private(set) var needsNewPairing = false
    var scopeChosen: Bool { didSet { defaults.set(scopeChosen, forKey: "scopeChosen") } }
    var scope: Scope { didSet { if scope != oldValue { defaults.set(try? JSONEncoder().encode(scope), forKey: "scope"); refreshSoon() } } }
    var allowCellular: Bool { didSet { if allowCellular != oldValue { defaults.set(allowCellular, forKey: "cellular"); rebuildClient() } } }

    // Shown on Photos and Devices
    /// The PC's last answer, kept while it is away so counts don't vanish.
    private(set) var hub: HubStatus?
    /// How many were waiting when this sync began, for the ring.
    private(set) var total = 0
    var filter = Filter.all { didSet { if filter != oldValue { shown = Self.pageSize; loadRecent() } } }
    private(set) var hasMore = false
    /// False until the library has been read once, so an empty page is never shown by mistake.
    private(set) var loaded = false
    private var shown = AppModel.pageSize
    private static let pageSize = 300
    private(set) var online = false
    private(set) var message = ""
    /// The PC stopped answering in the middle of a sync.
    private(set) var linkLost = false
    private(set) var syncing = false
    private(set) var stopping = false
    private(set) var current: (id: String, name: String, progress: Double)?
    private(set) var waiting = 0
    private(set) var sent = 0
    private(set) var problems = 0
    private(set) var recent: [PHAsset] = []
    private(set) var lastSync: Date? { didSet { defaults.set(lastSync, forKey: "lastSync") } }
    private var rows: [String: Store.AssetRow] = [:]

    private let defaults = UserDefaults.standard
    private let store: Store?
    private var client: HubClient?
    private var task: Task<SyncEnd, Never>?
    private var refreshTask: Task<Void, Never>?
    private let network = NetworkWatch()
    private var watcher: LibraryWatcher?
    private var stoppedByOwner = false
    private var active = false

    private init() {
        scope = defaults.data(forKey: "scope").flatMap { try? JSONDecoder().decode(Scope.self, from: $0) } ?? Scope()
        scopeChosen = defaults.bool(forKey: "scopeChosen")
        allowCellular = defaults.bool(forKey: "cellular")
        lastSync = defaults.object(forKey: "lastSync") as? Date
        let folder = URL.applicationSupportDirectory
        try? FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        store = try? Store(path: folder.appending(path: "PhotoBridge.sqlite").path)
        if store == nil { message = "The app’s list could not be opened. Restart the iPhone and try again." }
        UIDevice.current.isBatteryMonitoringEnabled = true
        rebuildClient()
        network.start { connected in Task { @MainActor in await AppModel.shared.networkChanged(connected) } }
        for name in [UIDevice.batteryStateDidChangeNotification] {
            NotificationCenter.default.addObserver(forName: name, object: nil, queue: .main) { _ in
                MainActor.assumeIsolated { AppModel.shared.updateIdleTimer() }
            }
        }
    }

    /// Real progress of this sync, counting the part of the current file that has been sent.
    var progress: Double {
        guard syncing, total > 0 else { return 0 }
        return min(1, max(0, (Double(total - waiting) + (current?.progress ?? 0)) / Double(total)))
    }
    var hasAccess: Bool { access == .authorized || access == .limited }
    var ready: Bool { pairing != nil && hasAccess && scopeChosen && store != nil }

    // MARK: Setup

    func requestAccess() async {
        access = await PHPhotoLibrary.requestAuthorization(for: .readWrite)
        await refresh()
    }

    func pair(_ text: String) async throws {
        let code = try PairingCode(text)
        guard let store else { return }
        let client = HubClient(urls: code.urls, fingerprint: code.fingerprint, token: nil, allowCellular: allowCellular)
        let reply = try await client.pair(deviceID: Keychain.deviceID, name: UIDevice.current.name, code: code.code)
        await client.close()
        guard reply.role == "iphone" else { throw PairingCode.Problem.pixelCode }
        try await store.belongs(to: code.fingerprint)
        let new = Pairing(urls: code.urls, fingerprint: code.fingerprint, token: reply.token, hub: reply.hub)
        Keychain.pairing = new
        pairing = new
        needsNewPairing = false; online = true; message = ""
        rebuildClient()
        await refresh()
        autoSync()
    }

    func unpair() async {
        await stopAndWait()
        Keychain.pairing = nil
        pairing = nil; hub = nil; online = false; needsNewPairing = false; message = ""
        rebuildClient()
    }

    private func rebuildClient() {
        let old = client
        // Never pull the connection from under a running sync; it picks up the new client next time.
        if !syncing { Task { await old?.close() } }
        client = pairing.map { p in
            HubClient(urls: p.urls, fingerprint: p.fingerprint, token: p.token, allowCellular: allowCellular) { await Finder.find($0) }
        }
    }

    // MARK: Library

    func becameActive() async {
        active = true
        access = PHPhotoLibrary.authorizationStatus(for: .readWrite)
        if hasAccess, watcher == nil { watcher = LibraryWatcher { Task { @MainActor in AppModel.shared.refreshSoon() } } }
        await refresh()
        stoppedByOwner = false
        autoSync()
    }
    func becameInactive() { active = false }

    /// Library changes and settings arrive in bursts, so wait for a quiet moment.
    func refreshSoon() {
        refreshTask?.cancel()
        refreshTask = Task {
            try? await Task.sleep(for: .seconds(1.5))
            guard !Task.isCancelled else { return }
            await refresh()
            autoSync()
        }
    }

    private var source: PhotoKitSource {
        PhotoKitSource(scope: scope, mayDownload: { [network, allowCellular] in allowCellular || !network.onCellular })
    }

    func refresh() async {
        guard hasAccess, let store else { return }
        rows = (try? await store.assets()) ?? rows
        let wanted = await source.assets()
        count(wanted)
        loadRecent()
        loaded = true
    }

    /// The newest photos for the grid. More are read as the page is scrolled.
    private func loadRecent() {
        guard hasAccess else { return }
        let options = PhotoKitSource.fetchOptions(newestFirst: true)
        var found: PHFetchResult<PHAsset>
        switch filter {
        case .videos: options.predicate = NSPredicate(format: "mediaType == %d", PHAssetMediaType.video.rawValue)
        case .live: options.predicate = NSPredicate(format: "(mediaSubtypes & %d) != 0", PHAssetMediaSubtype.photoLive.rawValue)
        case .all, .edited, .raw: break
        }
        if filter == .raw {
            guard let album = PHAssetCollection.fetchAssetCollections(with: .smartAlbum, subtype: .smartAlbumRAW, options: nil).firstObject
            else { recent = []; hasMore = false; return }
            found = PHAsset.fetchAssets(in: album, options: options)
        } else { found = PHAsset.fetchAssets(with: options) }
        if filter == .edited {
            // Photos cannot search for edits, so look one by one and stop when the page is full.
            var edited: [PHAsset] = []
            found.enumerateObjects { [shown] asset, _, stop in
                if asset.hasAdjustments { edited.append(asset) }
                if edited.count > shown { stop.pointee = true }
            }
            hasMore = edited.count > shown
            recent = Array(edited.prefix(shown))
        } else {
            hasMore = found.count > shown
            recent = found.objects(at: IndexSet(0..<min(shown, found.count)))
        }
    }
    func loadMore() { if hasMore { shown += Self.pageSize; loadRecent() } }

    /// True only when the PC confirmed the item as it is now.
    func isSafe(_ asset: PHAsset) -> Bool {
        guard let row = rows[asset.localIdentifier] else { return false }
        return row.stored != nil && row.modified == asset.ref.modified
    }

    private func count(_ wanted: [AssetRef]) {
        waiting = SyncEngine.waiting(wanted, rows).count
        let current = wanted.compactMap { asset in rows[asset.id].flatMap { $0.modified == asset.modified ? $0 : nil } }
        sent = current.count { $0.stored != nil }
        problems = current.count { $0.problem != nil }
    }

    func mark(for asset: PHAsset) -> Mark {
        // Shared albums live in iCloud, not in this library, and are not part of the backup yet.
        if asset.sourceType.contains(.typeCloudShared) { return .notIncluded }
        if let current, current.id == asset.localIdentifier { return .sending(current.progress) }
        let ref = asset.ref
        if let row = rows[ref.id], row.modified == ref.modified {
            if let problem = row.problem { return .problem(problem) }
            switch row.stored { case .archived: return .onPC; case .onPixel: return .onPixel; case .confirmed: return .confirmed; case nil: break }
        }
        return source.includes(asset) ? .waiting : .notIncluded
    }

    func retry(_ id: String?) async {
        guard let store else { return }
        for problem in rows where problem.value.problem != nil && (id == nil || problem.key == id) { try? await store.clearProblem(problem.key) }
        await refresh()
        startSync()
    }

    // MARK: Sync

    /// Starts by itself when the app opens, the library changes or the PC comes back.
    private func autoSync() {
        guard ready, !syncing, !stoppedByOwner, !needsNewPairing else { return }
        startSync()
    }

    func startSync() {
        guard ready, !syncing else { return }
        stoppedByOwner = false
        Task { _ = await sync() }
    }

    /// Runs one sync, or joins the one already running.
    func sync() async -> SyncEnd {
        if let task { return await task.value }
        guard let store, let client, ready else { return pairing == nil ? .needsPairing : .paused("Open Sandook to finish setting it up.") }
        syncing = true; stopping = false; total = waiting
        updateIdleTimer()
        let engine = SyncEngine(store: store, source: source, hub: client, folder: URL.temporaryDirectory.appending(path: "Sending"),
                                device: { await AppModel.shared.device() }, on: { await AppModel.shared.handle($0) })
        let work = Task { await engine.run() }
        task = work
        // iOS grants a short time after the app leaves the screen. The next sync continues where this one ends.
        let background = UIApplication.shared.beginBackgroundTask(withName: "Sync") { work.cancel() }
        let end = await work.value
        task = nil; syncing = false; stopping = false; current = nil; linkLost = false
        switch end {
        case .finished: lastSync = .now; message = ""; online = true
        case .stopped: message = stoppedByOwner ? "Stopped" : "Paused. It continues when the app is open."
        case .needsPairing: needsNewPairing = true; online = false; message = HubError.pairAgain.localizedDescription
        case .paused(let why): online = false; message = why
        }
        if end == .finished, let status = try? await client.connect() { hub = status }
        await refresh()
        updateIdleTimer()
        UIApplication.shared.endBackgroundTask(background)
        // Photos taken during the sync are picked up straight away.
        if end == .finished, waiting > 0, active { refreshSoon() }
        return end
    }

    func stop() {
        stoppedByOwner = true
        if syncing { stopping = true }
        task?.cancel()
    }
    private func stopAndWait() async { stop(); if let task { _ = await task.value } }

    private func networkChanged(_ connected: Bool) async {
        // Coming back is confirmed by an answer from the PC, not by the network alone.
        if connected, allowCellular || !network.onCellular { return await probe() }
        online = false
        if syncing { linkLost = true } else if pairing != nil, !needsNewPairing { message = HubError.unreachable("").localizedDescription }
    }

    /// A light check that notices when the PC comes back.
    func probe() async {
        guard active, !syncing, !needsNewPairing, let client else { return }
        do {
            let status = try await client.connect()
            guard !syncing else { return }
            hub = status
            let returned = !online
            online = true
            if returned { message = status.ready ? "" : "The library drive on the PC is missing." }
            if status.ready, returned, waiting > 0 { autoSync() }
        } catch HubError.pairAgain { needsNewPairing = true; online = false; message = HubError.pairAgain.localizedDescription }
        catch { if !syncing { online = false; message = error.localizedDescription } }
    }

    private func device() -> (free: Int64, battery: Int) {
        let level = UIDevice.current.batteryLevel
        return (HashingFile.free(at: .temporaryDirectory), level < 0 ? -1 : Int((level * 100).rounded()))
    }

    private func handle(_ event: SyncEvent) async {
        switch event {
        case .message(let text): message = text
        case .link(let up): online = up; linkLost = !up
        case .hub(let status):
            hub = status; online = true; linkLost = false
            if var p = pairing, p.hub != status.hub { p.hub = status.hub; pairing = p; Keychain.pairing = p }
        case .sending(let id, let name, let progress): current = (id, name, progress)
        case .changed(let id, let row):
            if rows[id]?.modified != row.modified || (rows[id]?.stored == nil && rows[id]?.problem == nil) {
                waiting = max(0, waiting - 1)
                if row.stored != nil { sent += 1 } else { problems += 1 }
            }
            rows[id] = row
            if current?.id == id { current = nil }
        case .reload: await refresh(); total = max(total, waiting)
        }
    }

    private func updateIdleTimer() {
        let charging = UIDevice.current.batteryState == .charging || UIDevice.current.batteryState == .full
        UIApplication.shared.isIdleTimerDisabled = syncing && charging
    }
}

private final class LibraryWatcher: NSObject, PHPhotoLibraryChangeObserver {
    private let changed: @Sendable () -> Void
    init(_ changed: @escaping @Sendable () -> Void) {
        self.changed = changed
        super.init()
        PHPhotoLibrary.shared().register(self)
    }
    func photoLibraryDidChange(_ change: PHChange) { changed() }
}
