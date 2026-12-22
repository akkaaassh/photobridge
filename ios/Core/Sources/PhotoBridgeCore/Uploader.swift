import Foundation

/// Sends one prepared file and does not return until the PC says it is stored.
public struct Uploader: Sendable {
    public static let chunk = 8 * 1024 * 1024
    let hub: any HubAPI
    let sleep: @Sendable (Double) async throws -> Void
    /// Waits between reconnection attempts. After the last one the sync pauses.
    let reconnectWaits: [Double]

    public init(hub: any HubAPI, reconnectWaits: [Double] = [1, 2, 4, 8, 15, 30],
                sleep: @escaping @Sendable (Double) async throws -> Void = { try await Task.sleep(for: .seconds($0)) }) {
        self.hub = hub; self.reconnectWaits = reconnectWaits; self.sleep = sleep
    }

    /// Throws `.exportAgain`, `.rejected` and `.server` for this file only; `.pairAgain`,
    /// `.libraryUnavailable`, `.unreachable` and `.wrongCertificate` stop the whole sync.
    /// `link` hears `false` when the PC stops answering and `true` each time it answers.
    public func send(_ item: UploadItem, file: URL, link: @Sendable (Bool) async -> Void = { _ in },
                     progress: @escaping @Sendable (Double) -> Void) async throws -> StoredState {
        let handle = try FileHandle(forReadingFrom: file)
        defer { try? handle.close() }
        var offset: Int64?          // nil: ask the PC where to start
        var furthest: Int64 = -1    // progress resets the counters below
        var drops = 0, strikes = 0, busy = 0
        while true {
            try Task.checkCancellation()
            do {
                let reply: UploadReply
                if let start = offset, start >= 0, start < item.size {
                    try handle.seek(toOffset: UInt64(start))
                    let length = Int(min(Int64(Self.chunk), item.size - start))
                    guard let data = try handle.read(upToCount: length), data.count == length else {
                        throw ExportError.unreadable("the temporary copy is incomplete")
                    }
                    reply = try await hub.put(item.sha, offset: start, data: data, last: start + Int64(length) == item.size) {
                        progress(Double(start + $0) / Double(item.size))
                    }
                } else {
                    reply = try await hub.begin(item)
                }
                await link(true)
                if let stored = reply.stored { progress(1); return stored }
                guard reply.state == "upload", let next = reply.offset, (0...item.size).contains(next) else {
                    throw HubError.server("The PC sent an unexpected reply.")
                }
                if next > furthest { furthest = next; drops = 0; strikes = 0; busy = 0 }
                else { strikes += 1 }
                offset = next == item.size ? nil : next
            } catch let error as HubError {
                switch error {
                case .resume(let next): offset = next; strikes += 1
                case .beginAgain: offset = nil; strikes += 1
                case .busy:
                    // Hashing a very large file on the PC can take minutes.
                    busy += 1; offset = nil
                    if busy > 200 { throw HubError.server("The PC stayed busy with this file for too long.") }
                    try await sleep(3)
                case .server where strikes < 3:
                    strikes += 1; offset = nil; try await sleep(2)
                case .unreachable:
                    await link(false)
                    guard drops < reconnectWaits.count else { throw error }
                    try await sleep(reconnectWaits[drops])
                    drops += 1; offset = nil
                    do { _ = try await hub.connect() } catch HubError.unreachable { continue }
                default: throw error
                }
            }
            if strikes > 10 { throw HubError.server("The PC and iPhone could not agree on where to continue.") }
        }
    }
}
