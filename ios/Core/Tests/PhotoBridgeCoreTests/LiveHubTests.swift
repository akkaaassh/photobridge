#if os(macOS)
import Foundation
import Testing
@testable import PhotoBridgeCore

/// Runs the real gateway.py. Needs PHOTOBRIDGE_PYTHON pointing at a Python with `cryptography`.
let python = ProcessInfo.processInfo.environment["PHOTOBRIDGE_PYTHON"]

final class RealHub: @unchecked Sendable {
    let folder: URL; private(set) var port = 0
    private var process = Process(), input = Pipe(), output = Pipe()
    init() throws { folder = temp(); try start() }
    func start() throws {
        process = Process(); input = Pipe(); output = Pipe()
        process.executableURL = URL(filePath: python!)
        process.arguments = [URL(filePath: #filePath).deletingLastPathComponent().deletingLastPathComponent().appending(path: "hub.py").path, folder.path, String(port)]
        process.standardInput = input; process.standardOutput = output
        try process.run(); port = try #require(Int(line()))
    }
    private func line() -> String {
        var s = Data()
        while let b = try? output.fileHandleForReading.read(upToCount: 1), !b.isEmpty, b != Data([10]) { s += b }
        return String(decoding: s, as: UTF8.self)
    }
    func code() throws -> PairingCode { input.fileHandleForWriting.write(Data("\n".utf8)); return try PairingCode(line()) }
    func kill() { Foundation.kill(process.processIdentifier, SIGKILL); process.waitUntilExit() }
    var library: URL { folder.appending(path: "library") }
    /// SHA-256 → names of everything in the library, without part files.
    func files() throws -> [String: [String]] {
        var out: [String: [String]] = [:]
        for case let u as URL in FileManager.default.enumerator(at: library, includingPropertiesForKeys: nil)! {
            var dir: ObjCBool = false; FileManager.default.fileExists(atPath: u.path, isDirectory: &dir)
            if dir.boolValue || u.path.contains(".photobridge-incoming") { continue }
            out[sha(try Data(contentsOf: u)), default: []].append(u.lastPathComponent)
        }
        return out
    }
    func lose(_ name: String) throws {
        for case let u as URL in FileManager.default.enumerator(at: library, includingPropertiesForKeys: nil)! where u.lastPathComponent == name { try FileManager.default.removeItem(at: u) }
    }
    deinit { kill(); try? FileManager.default.removeItem(at: folder) }
}

actor FakeLibrary: PhotoSource {
    struct Item { var ref: AssetRef; var files: [(ResourceKind, String, Data)]; var broken = false }
    var items: [Item]; var exports = 0
    init(_ items: [Item]) { self.items = items }
    func assets() -> [AssetRef] { items.map(\.ref) }
    func resources(of id: String) -> [ResourceRef] { items.first { $0.ref.id == id }?.files.map { .init(kind: $0.0, name: $0.1) } ?? [] }
    func export(_ kind: ResourceKind, of id: String, to file: HashingFile) throws {
        exports += 1
        let item = items.first { $0.ref.id == id }!
        if item.broken { throw ExportError.unreadable("iCloud") }
        let d = item.files.first { $0.0 == kind }!.2
        for i in stride(from: 0, to: d.count, by: 1 << 20) { try file.write(d[i..<min(i + 1 << 20, d.count)]) }
    }
    func add(_ i: Item) { items.append(i) }
    func change(_ id: String, _ edit: (inout Item) -> Void) { edit(&items[items.firstIndex { $0.ref.id == id }!]) }
}

func bytes(_ n: Int, _ seed: UInt8) -> Data { var x = UInt32(seed) &+ 1; return Data((0..<n).map { _ in x = x &* 1664525 &+ 1013904223; return UInt8(truncatingIfNeeded: x >> 16) }) }
func asset(_ id: String, _ files: [(ResourceKind, String, Data)], broken: Bool = false) -> FakeLibrary.Item {
    .init(ref: .init(id: id, modified: 1, created: Date(timeIntervalSince1970: 1_709_353_800)), files: files, broken: broken)
}

@Suite(.enabled(if: python != nil)) struct LiveHubTests {
    let hub: RealHub, store: Store
    init() throws { hub = try RealHub(); store = try Store(path: temp().path) }

    func paired() async throws -> HubClient {
        let c = try hub.code(), client = HubClient(urls: c.urls, fingerprint: c.fingerprint, token: nil)
        let r = try await client.pair(deviceID: "test-iphone-0000001", name: "Test", code: c.code)
        #expect(r.role == "iphone" && r.protocol == 2); return client
    }
    func engine(_ s: Store, _ lib: FakeLibrary, _ c: HubClient, on: @escaping @Sendable (SyncEvent) async -> Void = { _ in }) -> SyncEngine {
        SyncEngine(store: s, source: lib, hub: c, uploader: Uploader(hub: c, reconnectWaits: [0.2, 0.5, 1, 2, 2]), folder: temp(), on: on)
    }

    @Test func wrongCertificateFails() async throws {
        let c = try hub.code()
        let wrong = HubClient(urls: c.urls, fingerprint: print64, token: "x")
        await #expect(throws: HubError.wrongCertificate) { try await wrong.connect() }
        await #expect(throws: HubError.wrongCertificate) { try await wrong.pair(deviceID: "test-iphone-0000001", name: "T", code: c.code) }
        // The one-time code was never spent, so nothing reached the hub; the right fingerprint still works.
        _ = try await HubClient(urls: c.urls, fingerprint: c.fingerprint, token: nil).pair(deviceID: "test-iphone-0000001", name: "T", code: c.code)
    }
    @Test func badTokenAndUsedCode() async throws {
        let c = try hub.code()
        await #expect(throws: HubError.pairAgain) { try await HubClient(urls: c.urls, fingerprint: c.fingerprint, token: "bad").connect() }
        let ok = HubClient(urls: c.urls, fingerprint: c.fingerprint, token: nil)
        _ = try await ok.pair(deviceID: "test-iphone-0000001", name: "T", code: c.code)
        await #expect(throws: HubError.self) { try await ok.pair(deviceID: "test-iphone-0000001", name: "T", code: c.code) }
    }
    @Test func mixedLibrary() async throws {
        let client = try await paired()
        let same = bytes(5000, 9)
        let lib = FakeLibrary([
            asset("live", [(.photo, "IMG_1.HEIC", bytes(90_000, 1)), (.pairedVideo, "IMG_1.MOV", bytes(200_000, 2))]),
            asset("bad", [(.photo, "notes.xyz", bytes(100, 3))]),
            asset("cloud", [(.photo, "IMG_2.HEIC", bytes(100, 4))], broken: true),
            asset("empty", [(.photo, "IMG_3.HEIC", Data())]),
            asset("edited", [(.photo, "IMG_4.HEIC", bytes(7000, 5)), (.fullSizePhoto, "IMG_E4.JPG", bytes(8000, 6))]),
            asset("twinA", [(.photo, "IMG_5.HEIC", bytes(6000, 7))]), asset("twinB", [(.photo, "IMG_5.HEIC", bytes(6000, 8))]),
            asset("copyA", [(.photo, "IMG_6.HEIC", same)]), asset("copyB", [(.photo, "IMG_7.HEIC", same)]),
        ])
        let end = await engine(store, lib, client).run()
        #expect(end == .finished)
        let rows = try await store.assets()
        for id in ["live", "edited", "twinA", "twinB", "copyA", "copyB"] { #expect(rows[id]?.stored == .archived, "\(id)") }
        for id in ["bad", "cloud", "empty"] { #expect(rows[id]?.stored == nil && rows[id]?.problem != nil, "\(id)") }
        // Every hash the app recorded is really in the library, and nothing else is.
        let onPC = try hub.files(), sent = Set(try await store.storedFiles().map(\.item.sha))
        #expect(Set(onPC.keys) == sent && sent.count == 7)
        // Second run: only the retryable problem is tried again.
        let before = await lib.exports
        #expect(await engine(store, lib, client).run() == .finished)
        #expect(await lib.exports == before + 1)
        #expect(try hub.files() == onPC)
        // iCloud works again; a favourite only changes the date: hashed again, not duplicated.
        await lib.change("cloud") { $0.broken = false }
        await lib.change("twinA") { $0.ref.modified = 2 }
        #expect(await engine(store, lib, client).run() == .finished)
        #expect(try await store.assets()["cloud"]?.stored == .archived)
        #expect(try hub.files().count == 8)
    }
    @Test func hubKilledMidUploadResumes() async throws {
        let client = try await paired(), data = bytes(70_000_000, 11), hub = hub
        let killed = Once()
        let lib = FakeLibrary([asset("video", [(.video, "IMG_9.MOV", data)])])
        let end = await engine(store, lib, client) { event in
            if case .sending(_, _, let p) = event, p > 0.4, killed.first() {
                hub.kill()
                #expect((try? await self.store.assets()["video"]?.stored) == nil)
                _ = Task { try await Task.sleep(for: .seconds(1)); try hub.start() }
            }
        }.run()
        #expect(killed.used && end == .finished)
        #expect(await lib.exports == 1)
        #expect(try hub.files() == [sha(data): ["IMG_9.MOV"]])
        #expect(try await store.storedFiles().map(\.item.sha) == [sha(data)])
    }
    @Test func hubGoneIsAPauseNotAProblem() async throws {
        let client = try await paired(), hub = hub, once = Once()
        let lib = FakeLibrary([asset("video", [(.video, "IMG_9.MOV", bytes(30_000_000, 12))])])
        let end = await engine(store, lib, client) { if case .sending(_, _, let p) = $0, p > 0, once.first() { hub.kill() } }.run()
        guard case .paused = end else { Issue.record("\(end)"); return }
        #expect(try await store.assets().isEmpty)
        try hub.start()
        #expect(await engine(store, lib, client).run() == .finished)
        #expect(try hub.files().count == 1)
    }
    @Test func stopThenContinue() async throws {
        let client = try await paired()
        let lib = FakeLibrary((0..<6).map { asset("a\($0)", [(.photo, "IMG_\($0).HEIC", bytes(3_000_000, UInt8($0)))]) })
        let box = Box()
        box.task = Task { await engine(store, lib, client) { if case .changed(let id, _) = $0, id == "a2" { box.task?.cancel() } }.run() }
        #expect(await box.task!.value == .stopped)
        #expect(try await store.assets().count == 3)
        #expect(await engine(store, lib, client).run() == .finished)
        #expect(await lib.exports <= 7); #expect(try hub.files().count == 6)
    }
    @Test func reinstallAsksBeforeSending() async throws {
        let client = try await paired()
        let lib = FakeLibrary((0..<5).map { asset("a\($0)", [(.photo, "IMG_\($0).HEIC", bytes(3000, UInt8($0)))]) })
        #expect(await engine(store, lib, client).run() == .finished)
        let files = try hub.files(), fresh = try Store(path: temp().path), sent = Once()
        await lib.add(asset("new", [(.photo, "IMG_9.HEIC", bytes(3000, 99))]))
        #expect(await engine(fresh, lib, client) { if case .sending(let id, _, _) = $0, id != "new" { _ = sent.first() } }.run() == .finished)
        #expect(!sent.used)
        #expect(try await fresh.assets().values.filter { $0.stored == .archived }.count == 6)
        #expect(try hub.files().count == files.count + 1)
    }
    @Test func lostOnPCIsSentAgainAndMissingLibraryPauses() async throws {
        let client = try await paired(), data = bytes(3000, 1), lib = FakeLibrary([asset("a", [(.photo, "IMG_1.HEIC", data)])])
        #expect(await engine(store, lib, client).run() == .finished)
        try hub.lose("IMG_1.HEIC")
        #expect(await engine(store, lib, client).run() == .finished)
        #expect(try hub.files() == [sha(data): ["IMG_1.HEIC"]])
        try FileManager.default.moveItem(at: hub.library, to: hub.folder.appending(path: "away"))
        guard case .paused = await engine(store, lib, client).run() else { Issue.record("should pause"); return }
        #expect(try await store.assets()["a"]?.stored == .archived)
    }
    @Test func anotherPCStartsClean() async throws {
        try await store.belongs(to: "one"); try await store.setStored("a", modified: 1, state: .confirmed)
        try await store.belongs(to: "one"); #expect(try await store.assets().count == 1)
        try await store.belongs(to: "two"); #expect(try await store.assets().isEmpty)
    }
}
final class Once: @unchecked Sendable {
    private let lock = NSLock(); private var done = false
    func first() -> Bool { lock.withLock { defer { done = true }; return !done } }
    var used: Bool { lock.withLock { done } }
}
final class Box: @unchecked Sendable { var task: Task<SyncEnd, Never>? }
#endif
