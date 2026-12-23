import Foundation

/// One file, exactly as the hub expects it.
public struct UploadItem: Codable, Equatable, Sendable {
    public var sha: String
    public var size: Int64
    public var name: String
    public var asset_id: String
    public var resource: ResourceKind
    public var captured_at: String?
    /// How the item got onto this iPhone. Hubs older than 0.7 ignore it.
    public var origin: Origin?

    public init(sha: String, size: Int64, name: String, assetID: String, resource: ResourceKind, capturedAt: String?, origin: Origin? = nil) {
        self.sha = sha; self.size = size; self.name = name
        asset_id = assetID; self.resource = resource; captured_at = capturedAt; self.origin = origin
    }

    public static func timestamp(_ date: Date, zone: TimeZone = .current) -> String {
        date.formatted(Date.ISO8601FormatStyle(timeZone: zone).year().month().day()
            .timeZone(separator: .colon).time(includingFractionalSeconds: false))
    }
}

/// What the PC needs to keep everything but the owner's own captures off Google Photos.
public enum Origin: String, Codable, Sendable {
    case camera, screenshot
    /// Received or saved: AirDrop, Messages, downloads, other apps.
    case added

    /// The camera saves a capture as soon as it ends. Anything that joined the library later came from somewhere else,
    /// even if a friend took it with the same iPhone model.
    public static func of(screenCapture: Bool, created: Date?, joined: Date?, duration: TimeInterval = 0, timelapse: Bool = false) -> Origin? {
        if screenCapture { return .screenshot }
        guard let created, let joined else { return nil }
        let gap = joined.timeIntervalSince(created)
        // A time-lapse plays for seconds but may have been recorded for hours.
        let longest = timelapse ? 12 * 3600 : duration + 120
        return gap >= -120 && gap <= longest ? .camera : .added
    }
}

/// The only three replies that mean the PC has the file. Nothing else can earn a tick.
public enum StoredState: String, Codable, Sendable, Comparable {
    case archived, onPixel = "on_pixel", confirmed
    private var rank: Int { switch self { case .archived: 0; case .onPixel: 1; case .confirmed: 2 } }
    public static func < (a: Self, b: Self) -> Bool { a.rank < b.rank }
}

public struct UploadReply: Decodable, Equatable, Sendable {
    public var state: String
    public var offset: Int64?
    public var stored: StoredState? { StoredState(rawValue: state) }
    public init(state: String, offset: Int64?) { self.state = state; self.offset = offset }
}

public struct HubStatus: Decodable, Equatable, Sendable {
    public var ready: Bool
    public var hub: String
    public var files: Int
    /// Everything on the PC, from any device. Hubs older than 0.8 leave both out.
    public var stored: Int?
    public var pixel: PixelStatus?
    public init(ready: Bool, hub: String, files: Int, stored: Int? = nil, pixel: PixelStatus? = nil) {
        self.ready = ready; self.hub = hub; self.files = files; self.stored = stored; self.pixel = pixel
    }
}

/// The Pixel as the PC last saw it.
public struct PixelStatus: Decodable, Equatable, Sendable {
    public var name: String
    public var online: Bool
    public var last_seen: Double?
    public var free_bytes: Int64?
    /// -1 or missing when unknown.
    public var battery: Int?
    /// 1 or 0; -1 when unknown.
    public var charging: Int?
    /// Files the Pixel confirmed. That is not the same as being in Google Photos.
    public var delivered: Int?
}

public struct PairReply: Decodable, Sendable {
    public var token: String
    public var `protocol`: Int
    public var role: String
    public var hub: String
}

/// Every way a call can go wrong, following the error table in docs/IPHONE_API.md.
public enum HubError: Error, Equatable, LocalizedError {
    case pairAgain                      // 401
    case resume(Int64)                  // 409 offset
    case beginAgain                     // 409 begin_required
    case busy                           // 409 busy
    case exportAgain                    // 409 checksum_mismatch
    case rejected(String)               // 400: this file only
    case libraryUnavailable(String)     // 503: stop
    case server(String)                 // anything unexpected
    case unreachable(String)
    case wrongCertificate

    public init(status: Int, body: Data) {
        struct Reply: Decodable { var error: String?; var code: String?; var offset: Int64? }
        let reply = try? JSONDecoder().decode(Reply.self, from: body)
        let text = reply?.error ?? "The PC answered with error \(status)."
        switch (status, reply?.code) {
        case (401, _): self = .pairAgain
        case (409, "offset"): self = reply?.offset.map { .resume($0) } ?? .beginAgain
        case (409, "begin_required"): self = .beginAgain
        case (409, "busy"): self = .busy
        case (409, "checksum_mismatch"): self = .exportAgain
        case (400, _): self = .rejected(text)
        case (503, _): self = .libraryUnavailable(text)
        default: self = .server(text)
        }
    }

    public var errorDescription: String? {
        switch self {
        case .pairAgain: "This iPhone is no longer paired with the PC. Pair it again."
        case .resume, .beginAgain, .busy: "The PC is busy with this file. It will be tried again."
        case .exportAgain: "The file arrived damaged three times. Tap Retry to send it again."
        case .rejected(let why): "The PC did not accept this file: \(why)"
        case .libraryUnavailable(let why): why
        case .server(let why): why
        case .unreachable: "Your PC isn’t answering. Check that it’s on, Sandook is open, and it’s connected to home Wi-Fi."
        case .wrongCertificate: "A computer answered, but it is not the PC you paired with. Nothing was sent."
        }
    }
}
