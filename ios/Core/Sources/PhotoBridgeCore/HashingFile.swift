import CryptoKit
import Foundation

public struct ExportedFile: Sendable {
    public let url: URL
    public let sha: String
    public let size: Int64
    public func delete() { try? FileManager.default.removeItem(at: url) }
}

public enum ExportError: Error, Equatable, LocalizedError {
    case noSpace, missing, unreadable(String)
    public var errorDescription: String? {
        switch self {
        case .noSpace: "Not enough free space on this iPhone to prepare the file. Free some space, then tap Retry."
        case .missing: "This item has no original file in Photos."
        case .unreadable(let why): "Photos could not provide the original: \(why)"
        }
    }
}

/// Writes bytes to a temporary file and hashes those same bytes as they pass through.
/// Used from one callback queue at a time; the lock makes that safe to check.
public final class HashingFile: @unchecked Sendable {
    public static let reserve: Int64 = 300 * 1024 * 1024
    private let lock = NSLock()
    private let url: URL
    private let handle: FileHandle
    private let freeSpace: @Sendable () -> Int64
    private var hasher = SHA256()
    private var size: Int64 = 0
    private var nextCheck: Int64 = 0

    public init(folder: URL, freeSpace: (@Sendable () -> Int64)? = nil) throws {
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        url = folder.appending(path: UUID().uuidString)
        self.freeSpace = freeSpace ?? { HashingFile.free(at: folder) }
        guard FileManager.default.createFile(atPath: url.path, contents: nil) else { throw ExportError.noSpace }
        handle = try FileHandle(forWritingTo: url)
    }

    public static func free(at folder: URL) -> Int64 {
        var fresh = URL(fileURLWithPath: folder.path)
        fresh.removeAllCachedResourceValues()
        return (try? fresh.resourceValues(forKeys: [.volumeAvailableCapacityForImportantUsageKey]))?
            .volumeAvailableCapacityForImportantUsage ?? 0
    }

    public func write(_ data: Data) throws {
        try lock.withLock {
            if size >= nextCheck {
                guard freeSpace() > Self.reserve + Int64(data.count) else { throw ExportError.noSpace }
                nextCheck = size + 64 * 1024 * 1024
            }
            do { try handle.write(contentsOf: data) } catch CocoaError.fileWriteOutOfSpace { throw ExportError.noSpace }
            hasher.update(data: data)
            size += Int64(data.count)
        }
    }

    public func finish() throws -> ExportedFile {
        try lock.withLock {
            try handle.close()
            return ExportedFile(url: url, sha: hasher.finalize().hex, size: size)
        }
    }

    public func discard() {
        lock.withLock { try? handle.close(); try? FileManager.default.removeItem(at: url) }
    }
}

extension Sequence where Element == UInt8 {
    var hex: String { map { String(format: "%02x", $0) }.joined() }
}
