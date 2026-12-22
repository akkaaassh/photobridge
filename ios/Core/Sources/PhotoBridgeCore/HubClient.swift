import CryptoKit
import Foundation
import Security

/// What the uploader and sync engine need from the PC. Tests replace it.
public protocol HubAPI: Sendable {
    func connect() async throws -> HubStatus
    func heartbeat(freeBytes: Int64, battery: Int, waiting: Int) async throws
    func check(_ items: [UploadItem]) async throws -> [String: String]
    func begin(_ item: UploadItem) async throws -> UploadReply
    func put(_ sha: String, offset: Int64, data: Data, last: Bool,
             progress: @escaping @Sendable (Int64) -> Void) async throws -> UploadReply
}

/// Accepts exactly one certificate: the one whose SHA-256 was in the pairing code.
/// Hostname and chain are ignored, and there is no fallback.
struct Pin: Sendable {
    let fingerprint: String

    func accepts(_ certificate: Data) -> Bool { SHA256.hash(data: certificate).hex == fingerprint }

    func credential(for challenge: URLAuthenticationChallenge) -> URLCredential? {
        guard challenge.protectionSpace.authenticationMethod == NSURLAuthenticationMethodServerTrust,
              let trust = challenge.protectionSpace.serverTrust,
              let leaf = (SecTrustCopyCertificateChain(trust) as? [SecCertificate])?.first,
              accepts(SecCertificateCopyData(leaf) as Data) else { return nil }
        return URLCredential(trust: trust)
    }
}

/// Watches one call: checks the certificate, refuses redirects, reports bytes sent.
/// The session has no delegate of its own: without this one the self-signed certificate is simply refused.
private final class CallDelegate: NSObject, URLSessionTaskDelegate, @unchecked Sendable {
    typealias Decision = @Sendable (URLSession.AuthChallengeDisposition, URLCredential?) -> Void
    private let pin: Pin
    private let progress: (@Sendable (Int64) -> Void)?
    private let lock = NSLock()
    private var _refused = false
    var refused: Bool { lock.withLock { _refused } }

    init(pin: Pin, progress: (@Sendable (Int64) -> Void)? = nil) { self.pin = pin; self.progress = progress }

    private func decide(_ challenge: URLAuthenticationChallenge, _ done: Decision) {
        if let credential = pin.credential(for: challenge) { return done(.useCredential, credential) }
        lock.withLock { _refused = true }
        done(.cancelAuthenticationChallenge, nil)
    }
    func urlSession(_ session: URLSession, didReceive challenge: URLAuthenticationChallenge,
                    completionHandler: @escaping Decision) { decide(challenge, completionHandler) }
    func urlSession(_ session: URLSession, task: URLSessionTask, didReceive challenge: URLAuthenticationChallenge,
                    completionHandler: @escaping Decision) { decide(challenge, completionHandler) }
    func urlSession(_ session: URLSession, task: URLSessionTask, willPerformHTTPRedirection response: HTTPURLResponse,
                    newRequest request: URLRequest, completionHandler: @escaping @Sendable (URLRequest?) -> Void) {
        completionHandler(nil)
    }
    func urlSession(_ session: URLSession, task: URLSessionTask, didSendBodyData bytesSent: Int64,
                    totalBytesSent: Int64, totalBytesExpectedToSend: Int64) { progress?(totalBytesSent) }
}

public actor HubClient: HubAPI {
    private var urls: [URL]
    private var token: String?
    private let session: URLSession
    private let pin: Pin
    private let allowCellular: Bool
    /// Looks for the PC by Bonjour when no known address answers.
    private let discover: (@Sendable (String) async -> URL?)?

    public init(urls: [URL], fingerprint: String, token: String?, allowCellular: Bool = false,
                discover: (@Sendable (String) async -> URL?)? = nil) {
        self.urls = urls; self.token = token; self.allowCellular = allowCellular; self.discover = discover
        pin = Pin(fingerprint: fingerprint)
        let config = URLSessionConfiguration.ephemeral
        config.httpShouldSetCookies = false
        config.urlCache = nil
        config.waitsForConnectivity = false
        config.timeoutIntervalForResource = 3600
        session = URLSession(configuration: config)
    }

    /// Ends the connections; URLSession otherwise keeps itself alive.
    public func close() { session.invalidateAndCancel() }

    public func pair(deviceID: String, name: String, code: String) async throws -> PairReply {
        struct Body: Encodable { var device_id, name, code: String }
        let body = try JSONEncoder().encode(Body(device_id: deviceID, name: name, code: code))
        return try await firstAnswer { url in
            do {
                let reply = try JSONDecoder().decode(PairReply.self, from: await self.call("POST", "v1/pair", body, base: url, timeout: 15, auth: false))
                self.token = reply.token
                return reply
            } catch HubError.pairAgain {
                throw HubError.server("This pairing code has expired or was already used. Make a new one on the PC.")
            }
        }
    }

    public func connect() async throws -> HubStatus {
        try await firstAnswer { url in
            try JSONDecoder().decode(HubStatus.self, from: await self.call("GET", "v1/status", nil, base: url, timeout: 5))
        }
    }

    /// Tries each address, then Bonjour, and keeps the one that answered first in line.
    private func firstAnswer<T: Sendable>(_ ask: (URL) async throws -> T) async throws -> T {
        var failure = HubError.unreachable("No address")
        for url in urls {
            do {
                let answer = try await ask(url)
                urls.removeAll { $0 == url }; urls.insert(url, at: 0)
                return answer
            } catch HubError.unreachable(let why) { if failure != .wrongCertificate { failure = .unreachable(why) } }
            catch HubError.wrongCertificate { failure = .wrongCertificate }
        }
        if let url = await discover?(pin.fingerprint), !urls.contains(url) {
            let answer = try await ask(url)
            urls.insert(url, at: 0)
            return answer
        }
        throw failure
    }

    public func heartbeat(freeBytes: Int64, battery: Int, waiting: Int) async throws {
        struct Body: Encodable { var free_bytes: Int64; var battery, waiting: Int }
        _ = try await call("POST", "v1/heartbeat", JSONEncoder().encode(Body(free_bytes: freeBytes, battery: battery, waiting: waiting)), timeout: 15)
    }

    public func check(_ items: [UploadItem]) async throws -> [String: String] {
        struct Body: Encodable { var items: [UploadItem] }
        struct Reply: Decodable { var states: [String: String] }
        return try JSONDecoder().decode(Reply.self, from: await call("POST", "v1/check", JSONEncoder().encode(Body(items: items)), timeout: 120)).states
    }

    public func begin(_ item: UploadItem) async throws -> UploadReply {
        // The PC may have to hash a fully received file before it answers.
        try JSONDecoder().decode(UploadReply.self, from: await call("POST", "v1/upload/begin", JSONEncoder().encode(item), timeout: 600))
    }

    public func put(_ sha: String, offset: Int64, data: Data, last: Bool,
                    progress: @escaping @Sendable (Int64) -> Void) async throws -> UploadReply {
        let reply = try await call("PUT", "v1/upload/\(sha)", data, headers: ["Upload-Offset": String(offset)],
                                   timeout: last ? 600 : 60, progress: progress)
        return try JSONDecoder().decode(UploadReply.self, from: reply)
    }

    private func call(_ method: String, _ path: String, _ body: Data?, base: URL? = nil, headers: [String: String] = [:],
                      timeout: TimeInterval, auth: Bool = true,
                      progress: (@Sendable (Int64) -> Void)? = nil) async throws -> Data {
        guard let base = base ?? urls.first else { throw HubError.unreachable("No address") }
        var request = URLRequest(url: base.appending(path: path), timeoutInterval: timeout)
        request.httpMethod = method
        request.allowsCellularAccess = allowCellular
        for (k, v) in headers { request.setValue(v, forHTTPHeaderField: k) }
        if auth {
            guard let token else { throw HubError.pairAgain }
            request.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        }
        let watcher = CallDelegate(pin: pin, progress: progress)
        let data: Data, response: URLResponse
        do {
            if let body {
                request.setValue(method == "PUT" ? "application/octet-stream" : "application/json", forHTTPHeaderField: "Content-Type")
                (data, response) = try await session.upload(for: request, from: body, delegate: watcher)
            } else {
                (data, response) = try await session.data(for: request, delegate: watcher)
            }
        } catch {
            if watcher.refused { throw HubError.wrongCertificate }
            if Task.isCancelled { throw CancellationError() }
            throw HubError.unreachable(error.localizedDescription)
        }
        guard let status = (response as? HTTPURLResponse)?.statusCode else { throw HubError.server("The PC sent no reply.") }
        guard status == 200 else { throw HubError(status: status, body: data) }
        return data
    }
}
