import Foundation

public struct AssetRef: Sendable, Equatable, Identifiable {
    public var id: String
    public var modified: Double
    public var created: Date?
    public var origin: Origin?
    public init(id: String, modified: Double, created: Date?, origin: Origin? = nil) {
        self.id = id; self.modified = modified; self.created = created; self.origin = origin
    }
}

public struct ResourceRef: Sendable, Equatable {
    public var kind: ResourceKind
    public var name: String
    public init(kind: ResourceKind, name: String) { self.kind = kind; self.name = name }
}

/// Read-only access to the photo library. There is deliberately no way to change anything through it.
public protocol PhotoSource: Sendable {
    /// Everything the owner wants backed up, oldest first.
    func assets() async -> [AssetRef]
    /// Empty when the asset has gone or has no original.
    func resources(of id: String) async -> [ResourceRef]
    func export(_ kind: ResourceKind, of id: String, to file: HashingFile) async throws
}

public enum SyncEvent: Sendable {
    case message(String)
    case hub(HubStatus)
    /// The PC stopped answering during an upload, or answers again.
    case link(Bool)
    case sending(id: String, name: String, progress: Double)
    case changed(id: String, Store.AssetRow)
    /// Many marks may have changed; read the store again.
    case reload
}

public enum SyncEnd: Sendable, Equatable {
    case finished
    case stopped
    case needsPairing
    case paused(String)
}

public struct SyncEngine: Sendable {
    let store: Store, source: any PhotoSource, hub: any HubAPI, uploader: Uploader, folder: URL
    let device: @Sendable () async -> (free: Int64, battery: Int)
    let on: @Sendable (SyncEvent) async -> Void
    static let batch = 500

    public init(store: Store, source: any PhotoSource, hub: any HubAPI, uploader: Uploader? = nil, folder: URL,
                device: @escaping @Sendable () async -> (free: Int64, battery: Int) = { (0, -1) },
                on: @escaping @Sendable (SyncEvent) async -> Void) {
        self.store = store; self.source = source; self.hub = hub; self.uploader = uploader ?? Uploader(hub: hub)
        self.folder = folder; self.device = device; self.on = on
    }

    /// Assets still to send. An unchanged asset that the PC has stored, or that has a lasting problem, is skipped.
    public static func waiting(_ assets: [AssetRef], _ known: [String: Store.AssetRow]) -> [AssetRef] {
        assets.filter { asset in
            guard let row = known[asset.id], row.modified == asset.modified else { return true }
            return row.stored == nil && row.problem == nil
        }
    }

    public func run() async -> SyncEnd {
        // Leftovers from a sync that was cut off.
        try? FileManager.default.removeItem(at: folder)
        do {
            await on(.message("Connecting to the PC…"))
            let status = try await hub.connect()
            await on(.hub(status))
            guard status.ready else { return .paused("The library drive on the PC is missing. Connect it, then sync again.") }
            try await store.clearProblem()
            let assets = await source.assets()
            try await refreshKnown(assets)
            try await recoverIfNeeded(status)
            let todo = Self.waiting(assets, try await store.assets())
            await report(waiting: todo.count)
            var lastReport = ContinuousClock.now
            for (n, asset) in todo.enumerated() {
                try Task.checkCancellation()
                await on(.message("Sending \(n + 1) of \(todo.count)"))
                try await send(asset)
                if ContinuousClock.now - lastReport > .seconds(20) {
                    lastReport = .now
                    await report(waiting: todo.count - n - 1)
                }
            }
            await report(waiting: 0)
            return .finished
        } catch HubError.pairAgain { return .needsPairing }
        catch is CancellationError { return .stopped }
        catch { return Task.isCancelled ? .stopped : .paused(error.localizedDescription) }
    }

    private func report(waiting: Int) async {
        let now = await device()
        try? await hub.heartbeat(freeBytes: max(0, now.free), battery: now.battery, waiting: waiting)
    }

    /// Asks the PC about every ticked file, so ticks move on to Pixel and lost files are sent again.
    /// Also tells it where each one came from, which app versions before 0.7 did not.
    private func refreshKnown(_ assets: [AssetRef]) async throws {
        let origins = Dictionary(assets.map { ($0.id, $0.origin) }) { a, _ in a }
        var rows = try await store.storedFiles()
        for i in rows.indices { rows[i].item.origin = origins[rows[i].item.asset_id] ?? nil }
        for start in stride(from: 0, to: rows.count, by: Self.batch) {
            try Task.checkCancellation()
            let part = Array(rows[start..<min(start + Self.batch, rows.count)])
            try await store.apply(try await check(part.map(\.item)), to: part)
        }
        if !rows.isEmpty { await on(.reload) }
    }

    /// One item the PC dislikes must not hide the answers for the rest of its batch.
    private func check(_ items: [UploadItem]) async throws -> [String: String] {
        do { return try await hub.check(items) } catch HubError.rejected {
            guard items.count > 1 else { return [:] }
            let half = items.count / 2
            let left = try await check(Array(items[..<half])), right = try await check(Array(items[half...]))
            return left.merging(right) { $1 }
        }
    }

    /// After a reinstall the list is empty while the PC already has files. Hash first and ask in batches.
    private func recoverIfNeeded(_ status: HubStatus) async throws {
        if try await store.meta("recovery") == nil {
            let empty = try await store.assets().isEmpty
            try await store.setMeta("recovery", status.files > 0 && empty ? "pending" : "done")
        }
        guard try await store.meta("recovery") == "pending" else { return }
        let todo = Self.waiting(await source.assets(), try await store.assets())
        var held: [(AssetRef, [UploadItem])] = []
        for (n, asset) in todo.enumerated() {
            try Task.checkCancellation()
            await on(.message("Checking what the PC already has: \(n + 1) of \(todo.count)"))
            var items: [UploadItem] = []
            let resources = await source.resources(of: asset.id)
            for resource in resources {
                do {
                    let file = try await export(resource, asset)
                    file.delete()
                    items.append(item(file, resource, asset))
                } catch is CancellationError { throw CancellationError() }
                catch { break }   // The normal pass will report it.
            }
            if !items.isEmpty, items.count == resources.count { held.append((asset, items)) }
            if held.count >= 100 { try await settle(held); held = [] }
        }
        if !held.isEmpty { try await settle(held) }
        try await store.setMeta("recovery", "done")
    }

    private func settle(_ held: [(AssetRef, [UploadItem])]) async throws {
        var states: [String: String] = [:]
        let items = held.flatMap(\.1)
        for start in stride(from: 0, to: items.count, by: Self.batch) {
            states.merge(try await check(Array(items[start..<min(start + Self.batch, items.count)]))) { $1 }
        }
        for (asset, items) in held {
            var found: [StoredState] = []
            for item in items {
                let stored = states[item.sha].flatMap(StoredState.init)
                try await store.save(item, modified: asset.modified, stored: stored)
                if let stored { found.append(stored) }
            }
            if found.count == items.count, let least = found.min() { try await mark(asset, least) }
        }
    }

    // MARK: One asset
    private func item(_ file: ExportedFile, _ resource: ResourceRef, _ asset: AssetRef) -> UploadItem {
        UploadItem(sha: file.sha, size: file.size, name: resource.name, assetID: asset.id, resource: resource.kind,
                   capturedAt: asset.created.map { UploadItem.timestamp($0) }, origin: asset.origin)
    }

    private func export(_ resource: ResourceRef, _ asset: AssetRef) async throws -> ExportedFile {
        let file = try HashingFile(folder: folder)
        do {
            try await source.export(resource.kind, of: asset.id, to: file)
            return try file.finish()
        } catch {
            file.discard()
            if Task.isCancelled { throw CancellationError() }
            throw error
        }
    }

    private func mark(_ asset: AssetRef, _ state: StoredState) async throws {
        try await store.setStored(asset.id, modified: asset.modified, state: state)
        await on(.changed(id: asset.id, .init(modified: asset.modified, stored: state, problem: nil, retry: false)))
    }

    private func send(_ asset: AssetRef) async throws {
        do {
            let resources = await source.resources(of: asset.id)
            guard !resources.isEmpty else { throw ExportError.missing }
            try await store.keepOnly(resources.map(\.kind), of: asset.id)
            let known = try await store.files(of: asset.id)
            var states: [StoredState] = []
            for resource in resources {
                if let row = known.first(where: { $0.item.resource == resource.kind }), row.modified == asset.modified,
                   row.item.name == resource.name, let stored = row.stored {
                    states.append(stored)   // Sent before the last interruption.
                } else {
                    states.append(try await send(resource, asset))
                }
            }
            if let least = states.min() { try await mark(asset, least) }
        } catch let error where Self.concernsOneFile(error) {
            let retry = switch error { case ExportError.unreadable, ExportError.noSpace, HubError.server: true; default: false }
            let reason = error.localizedDescription
            try await store.setProblem(asset.id, modified: asset.modified, reason: reason, retry: retry)
            await on(.changed(id: asset.id, .init(modified: asset.modified, stored: nil, problem: reason, retry: retry)))
        }
    }

    static func concernsOneFile(_ error: any Error) -> Bool {
        switch error {
        case is CancellationError, is Store.Failure: false
        case HubError.pairAgain, HubError.libraryUnavailable, HubError.unreachable, HubError.wrongCertificate: false
        default: true
        }
    }

    private func send(_ resource: ResourceRef, _ asset: AssetRef) async throws -> StoredState {
        var tries = 0
        while true {
            tries += 1
            await on(.sending(id: asset.id, name: resource.name, progress: 0))
            let file = try await export(resource, asset)
            defer { file.delete() }
            let item = item(file, resource, asset)
            do {
                let (progress, feed) = AsyncStream.makeStream(of: Double.self, bufferingPolicy: .bufferingNewest(1))
                async let shown: Void = { for await p in progress { await on(.sending(id: asset.id, name: resource.name, progress: p)) } }()
                let result: Result<StoredState, any Error>
                do { result = .success(try await uploader.send(item, file: file.url, link: { await on(.link($0)) }) { feed.yield($0) }) } catch { result = .failure(error) }
                feed.finish()
                await shown
                let stored = try result.get()
                try await store.save(item, modified: asset.modified, stored: stored)
                return stored
            } catch HubError.exportAgain where tries < 3 { continue }
        }
    }
}
