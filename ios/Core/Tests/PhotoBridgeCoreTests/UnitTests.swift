import CryptoKit
import Foundation
import Testing
@testable import PhotoBridgeCore

let print64 = String(repeating: "ab", count: 32)
func temp() -> URL { FileManager.default.temporaryDirectory.appending(path: "pb-" + UUID().uuidString) }
func sha(_ d: Data) -> String { SHA256.hash(data: d).map { String(format: "%02x", $0) }.joined() }

@Suite struct PairingCodeTests {
    @Test func homeAndTailscale() throws {
        let c = try PairingCode("  PB2|https://192.168.1.5:8765,https://100.101.1.2:8765|\(print64.uppercased())|abc-_1\n")
        #expect(c.urls.map(\.absoluteString) == ["https://192.168.1.5:8765", "https://100.101.1.2:8765"])
        #expect(c.fingerprint == print64 && c.code == "abc-_1")
    }
    @Test(arguments: [("PB1|https://1.2.3.4:1|x|y", PairingCode.Problem.pixelCode), ("https://example.com", .notPhotoBridge), ("", .notPhotoBridge),
                      ("PB2|https://1.2.3.4:1|\(print64)", .damaged), ("PB2|http://1.2.3.4:1|\(print64)|c", .damaged),
                      ("PB2||\(print64)|c", .damaged), ("PB2|https://1.2.3.4|abcd|c", .damaged), ("PB2|https://1.2.3.4|\(print64)|", .damaged)])
    func refused(_ text: String, _ problem: PairingCode.Problem) { #expect(throws: problem) { try PairingCode(text) } }
}

@Suite struct NamingTests {
    @Test(arguments: [("IMG_1234.HEIC", "heic", "IMG_E1234.HEIC"), ("IMG_1234.HEIC", "jpeg", "IMG_E1234.JPG"), ("IMG_1234.MOV", "mov", "IMG_E1234.MOV"),
                      ("img_7.png", "jpg", "img_E7.jpg"), ("Holiday.final.jpg", "jpg", "Holiday.final-Edited.jpg"), ("IMG_1234.HEIC", "", "IMG_E1234.HEIC")])
    func edited(_ o: String, _ e: String, _ want: String) { #expect(Naming.edited(original: o, editedExtension: e) == want) }
    @Test func extensions() {
        #expect(Naming.ensureExtension("scan", fallback: "png") == "scan.png")
        #expect(Naming.ensureExtension("IMG_1.HEIC", fallback: "png") == "IMG_1.HEIC")
    }
    @Test func timestampHasOffset() {
        #expect(UploadItem.timestamp(Date(timeIntervalSince1970: 1_709_353_800), zone: TimeZone(identifier: "Asia/Kolkata")!) == "2024-03-02T10:00:00+05:30")
    }
}

@Suite struct HashingTests {
    @Test func hashesExactlyWhatIsWritten() throws {
        let f = try HashingFile(folder: temp(), freeSpace: { .max }); var all = Data()
        for i in 0..<50 { let d = Data(repeating: UInt8(i), count: i * 997); all += d; try f.write(d) }
        let out = try f.finish()
        #expect(try Data(contentsOf: out.url) == all); #expect(out.sha == sha(all)); #expect(out.size == Int64(all.count))
        out.delete(); #expect(!FileManager.default.fileExists(atPath: out.url.path))
    }
    @Test func emptyFileHash() throws {
        #expect(try HashingFile(folder: temp(), freeSpace: { .max }).finish().sha == "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855")
    }
    @Test func stopsWhenThePhoneIsFull() throws {
        let f = try HashingFile(folder: temp(), freeSpace: { 1000 })
        #expect(throws: ExportError.noSpace) { try f.write(Data(count: 10)) }
        f.discard()
    }
}

@Suite struct ErrorTableTests {
    @Test(arguments: [(401, "", HubError.pairAgain), (409, #"{"error":"x","code":"offset","offset":42}"#, .resume(42)), (409, #"{"error":"x","code":"begin_required"}"#, .beginAgain),
                      (409, #"{"error":"x","code":"busy"}"#, .busy), (409, #"{"error":"x","code":"checksum_mismatch","offset":0}"#, .exportAgain),
                      (400, #"{"error":"Unsupported file type: .x"}"#, .rejected("Unsupported file type: .x")), (503, #"{"error":"full"}"#, .libraryUnavailable("full")),
                      (500, #"{"error":"oops"}"#, .server("oops")), (409, "junk", .server("The PC answered with error 409."))])
    func mapping(_ status: Int, _ body: String, _ want: HubError) { #expect(HubError(status: status, body: Data(body.utf8)) == want) }

    @Test(arguments: ["missing", "upload", "ok", "Archived", ""]) func noTick(_ s: String) { #expect(UploadReply(state: s, offset: 0).stored == nil) }
    @Test(arguments: ["archived", "on_pixel", "confirmed"]) func tick(_ s: String) { #expect(UploadReply(state: s, offset: 0).stored != nil) }
}

/// Plays back scripted answers.
actor ScriptedHub: HubAPI {
    var script: [Result<UploadReply, HubError>], log: [String] = []
    init(_ script: [Result<UploadReply, HubError>]) { self.script = script }
    func next() throws -> UploadReply { if script.isEmpty { throw HubError.unreachable("end") }; return try script.removeFirst().get() }
    func connect() throws -> HubStatus { log.append("connect"); return HubStatus(ready: true, hub: "t", files: 0) }
    func heartbeat(freeBytes: Int64, battery: Int, waiting: Int) {}
    func check(_ items: [UploadItem]) -> [String: String] { [:] }
    func begin(_ item: UploadItem) throws -> UploadReply { log.append("begin"); return try next() }
    func put(_ sha: String, offset: Int64, data: Data, last: Bool, progress: @escaping @Sendable (Int64) -> Void) throws -> UploadReply {
        log.append("put \(offset)+\(data.count)\(last ? " last" : "")"); return try next()
    }
}

@Suite struct UploaderTests {
    static func up(_ o: Int64) -> Result<UploadReply, HubError> { .success(.init(state: "upload", offset: o)) }
    static let done: Result<UploadReply, HubError> = .success(.init(state: "archived", offset: 100))
    func run(_ script: [Result<UploadReply, HubError>], waits: [Double] = [0, 0]) async throws -> (Result<StoredState, HubError>, [String]) {
        let url = temp(); try Data(count: 100).write(to: url); defer { try? FileManager.default.removeItem(at: url) }
        let hub = ScriptedHub(script), item = UploadItem(sha: print64, size: 100, name: "a.jpg", assetID: "a", resource: .photo, capturedAt: nil)
        let u = Uploader(hub: hub, reconnectWaits: waits, sleep: { _ in })
        do { return (.success(try await u.send(item, file: url) { _ in }), await hub.log) } catch let e as HubError { return (.failure(e), await hub.log) }
    }
    @Test func alreadyStoredSendsNothing() async throws { let r = try await run([Self.done]); #expect(r.0 == .success(.archived) && r.1 == ["begin"]) }
    @Test func resumesFromOffset() async throws { let r = try await run([Self.up(40), Self.done]); #expect(r.1 == ["begin", "put 40+60 last"]) }
    @Test func offsetConflict() async throws { let r = try await run([Self.up(0), .failure(.resume(70)), Self.done]); #expect(r.1 == ["begin", "put 0+100 last", "put 70+30 last"]) }
    @Test func beginRequired() async throws { let r = try await run([Self.up(0), .failure(.beginAgain), Self.up(0), Self.done]); #expect(r.1.filter { $0 == "begin" }.count == 2 && r.0 == .success(.archived)) }
    @Test func busyWaits() async throws { let r = try await run([.failure(.busy), .failure(.busy), Self.done]); #expect(r.0 == .success(.archived)) }
    @Test func droppedConnectionReconnects() async throws {
        let r = try await run([Self.up(0), .failure(.unreachable("x")), Self.up(30), Self.done]); #expect(r.1 == ["begin", "put 0+100 last", "connect", "begin", "put 30+70 last"])
    }
    @Test func reportsLostAndRestoredLink() async throws {
        let url = temp(); try Data(count: 100).write(to: url); defer { try? FileManager.default.removeItem(at: url) }
        let hub = ScriptedHub([Self.up(0), .failure(.unreachable("x")), Self.up(30), Self.done]), seen = Links()
        let item = UploadItem(sha: print64, size: 100, name: "a.jpg", assetID: "a", resource: .photo, capturedAt: nil)
        _ = try await Uploader(hub: hub, reconnectWaits: [0], sleep: { _ in }).send(item, file: url, link: { await seen.add($0) }) { _ in }
        #expect(await seen.all == [true, false, true, true])
    }
    @Test func givesUpWhenGone() async throws { #expect(try await run([]).0 == .failure(.unreachable("end"))) }
    @Test(arguments: [HubError.pairAgain, .libraryUnavailable("x"), .rejected("x"), .exportAgain, .wrongCertificate])
    func passedOn(_ e: HubError) async throws { #expect(try await run([Self.up(0), .failure(e)]).0 == .failure(e)) }
    @Test func neverLoopsForever() async throws {
        let r = try await run(Array(repeating: Self.up(0), count: 100)); #expect(throws: HubError.self) { try r.0.get() }
    }
    @Test func unknownReplyIsNotATick() async throws { let r = try await run(Array(repeating: .success(.init(state: "ok", offset: 100)), count: 9)); #expect(throws: HubError.self) { try r.0.get() } }
}

actor Links { var all: [Bool] = []; func add(_ up: Bool) { all.append(up) } }

@Suite struct OriginTests {
    let shot = Date(timeIntervalSince1970: 1_797_967_726)
    func origin(_ gap: TimeInterval?, duration: TimeInterval = 0, timelapse: Bool = false, screen: Bool = false) -> Origin? {
        .of(screenCapture: screen, created: shot, joined: gap.map(shot.addingTimeInterval), duration: duration, timelapse: timelapse)
    }
    @Test func onlyCapturesThatJoinRightAwayAreFromTheCamera() {
        #expect(origin(2) == .camera)
        #expect(origin(620, duration: 600) == .camera)              // saved when a 10-minute video ends
        #expect(origin(3 * 3600, duration: 25, timelapse: true) == .camera)
        #expect(origin(3 * 3600, duration: 25) == .added)
        #expect(origin(600) == .added)                              // AirDrop ten minutes later
        #expect(origin(-86400) == .added)
        #expect(origin(2, screen: true) == .screenshot)
        #expect(origin(nil) == nil)
    }
    @Test func theHubReceivesIt() throws {
        var item = UploadItem(sha: print64, size: 1, name: "a.jpg", assetID: "a", resource: .photo, capturedAt: nil, origin: .added)
        #expect(String(decoding: try JSONEncoder().encode(item), as: UTF8.self).contains(#""origin":"added""#))
        item.origin = nil
        #expect(!String(decoding: try JSONEncoder().encode(item), as: UTF8.self).contains("origin"))
    }
}
