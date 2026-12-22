import Foundation
import SQLite3

/// What this iPhone remembers about each item. It is only a memory: the PC decides what is stored.
public actor Store {
    public struct AssetRow: Sendable, Equatable {
        public var modified: Double
        public var stored: StoredState?
        public var problem: String?
        /// A problem worth trying again by itself, such as a failed iCloud download.
        public var retry: Bool
    }
    public struct FileRow: Sendable, Equatable {
        public var item: UploadItem
        public var modified: Double
        public var stored: StoredState?
    }
    public struct Failure: Error, LocalizedError {
        public var message: String
        public var errorDescription: String? { "The app’s own list could not be saved: \(message)" }
    }
    private enum Value { case text(String?), int(Int64), real(Double) }
    // Only touched on the actor; closed when the actor goes away.
    private nonisolated(unsafe) let db: OpaquePointer

    public init(path: String) throws {
        var handle: OpaquePointer?
        guard sqlite3_open_v2(path, &handle, SQLITE_OPEN_READWRITE | SQLITE_OPEN_CREATE | SQLITE_OPEN_FULLMUTEX, nil) == SQLITE_OK, let handle else {
            throw Failure(message: "cannot open")
        }
        db = handle
        let schema = """
        PRAGMA journal_mode=WAL;
        CREATE TABLE IF NOT EXISTS files(asset_id TEXT, resource TEXT, modified REAL, sha TEXT, size INTEGER, name TEXT,
          captured_at TEXT, state TEXT, PRIMARY KEY(asset_id, resource));
        CREATE INDEX IF NOT EXISTS files_sha ON files(sha);
        CREATE TABLE IF NOT EXISTS assets(asset_id TEXT PRIMARY KEY, modified REAL, state TEXT, problem TEXT, retry INTEGER DEFAULT 0);
        CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT);
        """
        guard sqlite3_exec(handle, schema, nil, nil, nil) == SQLITE_OK else {
            throw Failure(message: String(cString: sqlite3_errmsg(handle)))
        }
    }
    deinit { sqlite3_close_v2(db) }

    @discardableResult
    private func run<T>(_ sql: String, _ values: [Value] = [], row: (OpaquePointer) -> T = { _ in () }) throws -> [T] {
        var statement: OpaquePointer?
        defer { sqlite3_finalize(statement) }
        guard sqlite3_prepare_v2(db, sql, -1, &statement, nil) == SQLITE_OK, let statement else { throw failure }
        let copy = unsafeBitCast(-1, to: sqlite3_destructor_type.self)
        for (i, value) in values.enumerated() {
            let n = Int32(i + 1)
            switch value {
            case .text(let s): if let s { sqlite3_bind_text(statement, n, s, -1, copy) } else { sqlite3_bind_null(statement, n) }
            case .int(let v): sqlite3_bind_int64(statement, n, v)
            case .real(let v): sqlite3_bind_double(statement, n, v)
            }
        }
        var rows: [T] = []
        while true {
            switch sqlite3_step(statement) {
            case SQLITE_ROW: rows.append(row(statement))
            case SQLITE_DONE: return rows
            default: throw failure
            }
        }
    }
    private var failure: Failure { Failure(message: String(cString: sqlite3_errmsg(db))) }
    private static func text(_ s: OpaquePointer, _ i: Int32) -> String? { sqlite3_column_text(s, i).map { String(cString: $0) } }

    private func transaction(_ work: () throws -> Void) throws {
        try run("BEGIN IMMEDIATE")
        do { try work(); try run("COMMIT") } catch { _ = try? run("ROLLBACK"); throw error }
    }

    // MARK: Assets
    public func assets() throws -> [String: AssetRow] {
        let rows = try run("SELECT asset_id, modified, state, problem, retry FROM assets") { s in
            (Self.text(s, 0) ?? "", AssetRow(modified: sqlite3_column_double(s, 1), stored: Self.text(s, 2).flatMap(StoredState.init),
                                             problem: Self.text(s, 3), retry: sqlite3_column_int(s, 4) != 0))
        }
        return Dictionary(rows, uniquingKeysWith: { $1 })
    }
    public func setStored(_ id: String, modified: Double, state: StoredState) throws {
        try run("INSERT OR REPLACE INTO assets VALUES(?,?,?,NULL,0)", [.text(id), .real(modified), .text(state.rawValue)])
    }
    public func setProblem(_ id: String, modified: Double, reason: String, retry: Bool) throws {
        try run("INSERT OR REPLACE INTO assets VALUES(?,?,NULL,?,?)", [.text(id), .real(modified), .text(reason), .int(retry ? 1 : 0)])
    }
    /// Puts problems back in the queue: one asset, or all that may succeed by themselves.
    public func clearProblem(_ id: String? = nil) throws {
        if let id { try run("DELETE FROM assets WHERE asset_id=? AND problem IS NOT NULL", [.text(id)]) }
        else { try run("DELETE FROM assets WHERE problem IS NOT NULL AND retry=1") }
    }

    // MARK: Files
    private static let columns = "sha,size,name,asset_id,resource,captured_at,modified,state"
    private static func file(_ s: OpaquePointer) -> FileRow {
        FileRow(item: UploadItem(sha: text(s, 0) ?? "", size: sqlite3_column_int64(s, 1), name: text(s, 2) ?? "", assetID: text(s, 3) ?? "",
                                 resource: ResourceKind(rawValue: text(s, 4) ?? "") ?? .photo, capturedAt: text(s, 5)),
                modified: sqlite3_column_double(s, 6), stored: text(s, 7).flatMap(StoredState.init))
    }
    public func files(of id: String) throws -> [FileRow] {
        try run("SELECT \(Self.columns) FROM files WHERE asset_id=?", [.text(id)], row: Self.file)
    }
    public func storedFiles() throws -> [FileRow] {
        try run("SELECT \(Self.columns) FROM files WHERE state IS NOT NULL ORDER BY rowid", row: Self.file)
    }
    public func save(_ item: UploadItem, modified: Double, stored: StoredState?) throws {
        try run("INSERT OR REPLACE INTO files(\(Self.columns)) VALUES(?,?,?,?,?,?,?,?)",
                [.text(item.sha), .int(item.size), .text(item.name), .text(item.asset_id), .text(item.resource.rawValue),
                 .text(item.captured_at), .real(modified), .text(stored?.rawValue)])
    }
    /// Forgets files an asset no longer has, for example after an edit was reverted.
    public func keepOnly(_ kinds: [ResourceKind], of id: String) throws {
        for row in try files(of: id) where !kinds.contains(row.item.resource) {
            try run("DELETE FROM files WHERE asset_id=? AND resource=?", [.text(id), .text(row.item.resource.rawValue)])
        }
    }
    /// Applies a `/v1/check` answer. A file the PC no longer has loses its tick and is sent again.
    public func apply(_ states: [String: String], to rows: [FileRow]) throws {
        try transaction {
            var touched = Set<String>()
            for row in rows {
                let now = states[row.item.sha].flatMap(StoredState.init)
                guard states[row.item.sha] != nil, now != row.stored else { continue }
                try run("UPDATE files SET state=? WHERE asset_id=? AND resource=?",
                        [.text(now?.rawValue), .text(row.item.asset_id), .text(row.item.resource.rawValue)])
                touched.insert(row.item.asset_id)
            }
            for id in touched {
                let all = try files(of: id).map(\.stored)
                if let least = all.contains(nil) ? nil : all.compactMap({ $0 }).min() {
                    try run("UPDATE assets SET state=? WHERE asset_id=? AND state IS NOT NULL", [.text(least.rawValue), .text(id)])
                } else {
                    try run("DELETE FROM assets WHERE asset_id=? AND state IS NOT NULL", [.text(id)])
                }
            }
        }
    }

    // MARK: Which PC this belongs to
    public func meta(_ key: String) throws -> String? {
        try run("SELECT value FROM meta WHERE key=?", [.text(key)]) { Self.text($0, 0) }.first ?? nil
    }
    public func setMeta(_ key: String, _ value: String?) throws {
        try run("INSERT OR REPLACE INTO meta VALUES(?,?)", [.text(key), .text(value)])
    }
    /// Ticks earned on one PC mean nothing on another.
    public func belongs(to fingerprint: String) throws {
        guard try meta("hub") != fingerprint else { return }
        try transaction {
            try run("DELETE FROM assets"); try run("DELETE FROM files"); try run("DELETE FROM meta")
            try setMeta("hub", fingerprint)
        }
    }
}
