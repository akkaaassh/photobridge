import Foundation

/// The text inside the pairing QR: `PB2|<url>[,<url>...]|<certificate sha256>|<one-time code>`.
public struct PairingCode: Equatable, Sendable {
    public let urls: [URL]
    public let fingerprint: String
    public let code: String

    public enum Problem: Error, Equatable, LocalizedError {
        case pixelCode, notPhotoBridge, damaged
        public var errorDescription: String? {
            switch self {
            case .pixelCode: "This code is for a Pixel. On the PC, choose Devices, then Pair iPhone."
            case .notPhotoBridge: "This is not a PhotoBridge pairing code."
            case .damaged: "The pairing code is incomplete. Copy the whole code and try again."
            }
        }
    }

    public init(_ text: String) throws(Problem) {
        let parts = text.trimmingCharacters(in: .whitespacesAndNewlines)
            .split(separator: "|", omittingEmptySubsequences: false).map(String.init)
        if parts.first == "PB1" { throw .pixelCode }
        guard parts.first == "PB2" else { throw .notPhotoBridge }
        guard parts.count == 4 else { throw .damaged }
        let addresses = parts[1].split(separator: ",").map { URL(string: String($0)) }
        guard !addresses.isEmpty,
              addresses.allSatisfy({ $0?.scheme == "https" && $0?.host()?.isEmpty == false }) else { throw .damaged }
        let print = parts[2].lowercased()
        guard Self.isSHA256(print), !parts[3].isEmpty else { throw .damaged }
        urls = addresses.compactMap { $0 }
        fingerprint = print
        code = parts[3]
    }

    static func isSHA256(_ s: String) -> Bool {
        s.utf8.count == 64 && s.utf8.allSatisfy { (48...57).contains($0) || (97...102).contains($0) }
    }
}
