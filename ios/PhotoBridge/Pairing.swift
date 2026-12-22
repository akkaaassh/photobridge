import Foundation
import Network
import PhotoBridgeCore
import Security

/// Everything needed to reach the paired PC. Kept in the Keychain only.
struct Pairing: Codable, Equatable, Sendable {
    var urls: [URL]
    var fingerprint: String
    var token: String
    var hub: String
}

enum Keychain {
    private static func query(_ key: String) -> [CFString: Any] {
        [kSecClass: kSecClassGenericPassword, kSecAttrService: "PhotoBridge", kSecAttrAccount: key]
    }
    static func read(_ key: String) -> Data? {
        var out: CFTypeRef?
        let q = query(key).merging([kSecReturnData: true, kSecMatchLimit: kSecMatchLimitOne]) { $1 }
        return SecItemCopyMatching(q as CFDictionary, &out) == errSecSuccess ? out as? Data : nil
    }
    @discardableResult static func write(_ key: String, _ value: Data?) -> Bool {
        SecItemDelete(query(key) as CFDictionary)
        guard let value else { return true }
        let q = query(key).merging([kSecValueData: value, kSecAttrAccessible: kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly]) { $1 }
        return SecItemAdd(q as CFDictionary, nil) == errSecSuccess
    }

    static var pairing: Pairing? {
        get { read("pairing").flatMap { try? JSONDecoder().decode(Pairing.self, from: $0) } }
        set { write("pairing", newValue.flatMap { try? JSONEncoder().encode($0) }) }
    }
    /// Stays the same across reinstalls, so the PC recognises this iPhone.
    static var deviceID: String {
        if let saved = read("device").map({ String(decoding: $0, as: UTF8.self) }) { return saved }
        let new = UUID().uuidString
        write("device", Data(new.utf8))
        return new
    }
}

/// Finds the paired PC on the home network after its address changed.
enum Finder {
    @concurrent static func find(_ fingerprint: String) async -> URL? {
        guard let endpoint = await browse(fingerprint) else { return nil }
        return await resolve(endpoint)
    }

    private static func browse(_ fingerprint: String) async -> NWEndpoint? {
        let browser = NWBrowser(for: .bonjourWithTXTRecord(type: "_photobridge._tcp", domain: nil), using: .tcp)
        defer { browser.cancel() }
        return await first(within: 4) { found in
            browser.browseResultsChangedHandler = { results, _ in
                for result in results {
                    if case .bonjour(let txt) = result.metadata, txt["fp"] == fingerprint { found(result.endpoint) }
                }
            }
            browser.stateUpdateHandler = { if case .failed = $0 { found(nil) } }
            browser.start(queue: .global())
        }
    }

    private static func resolve(_ endpoint: NWEndpoint) async -> URL? {
        let tcp = NWParameters.tcp
        (tcp.defaultProtocolStack.internetProtocol as? NWProtocolIP.Options)?.version = .v4
        let connection = NWConnection(to: endpoint, using: tcp)
        defer { connection.cancel() }
        return await first(within: 4) { found in
            connection.stateUpdateHandler = { [weak connection] state in
                switch state {
                case .ready:
                    guard case .hostPort(.ipv4(let ip), let port)? = connection?.currentPath?.remoteEndpoint else { return found(nil) }
                    let address = ip.rawValue.map(String.init).joined(separator: ".")
                    found(URL(string: "https://\(address):\(port.rawValue)"))
                case .failed: found(nil)
                default: break
                }
            }
            connection.start(queue: .global())
        }
    }

    /// The first answer, or nil after a few seconds.
    private static func first<T: Sendable>(within seconds: Double, _ start: (@escaping @Sendable (T?) -> Void) -> Void) async -> T? {
        let (stream, feed) = AsyncStream.makeStream(of: T?.self)
        start { feed.yield($0); feed.finish() }
        let timer = Task { try? await Task.sleep(for: .seconds(seconds)); feed.yield(nil); feed.finish() }
        defer { timer.cancel() }
        for await answer in stream { return answer }
        return nil
    }
}

/// Knows whether the phone is on mobile data and says when the network comes and goes.
final class NetworkWatch: @unchecked Sendable {
    private let monitor = NWPathMonitor()
    private let lock = NSLock()
    private var cellular = false
    var onCellular: Bool { lock.withLock { cellular } }
    func start(_ changed: @escaping @Sendable (_ connected: Bool) -> Void) {
        monitor.pathUpdateHandler = { [weak self] path in
            guard let self else { return }
            let mobile = path.usesInterfaceType(.cellular) && !path.usesInterfaceType(.wifi) && !path.usesInterfaceType(.wiredEthernet)
            lock.withLock { self.cellular = mobile }
            changed(path.status == .satisfied)
        }
        monitor.start(queue: .global())
    }
}

/// A free Apple ID signs the app for seven days.
enum Expiry {
    static let date: Date? = {
        guard let url = Bundle.main.url(forResource: "embedded", withExtension: "mobileprovision"), let data = try? Data(contentsOf: url),
              let start = data.range(of: Data("<?xml".utf8)), let end = data.range(of: Data("</plist>".utf8)),
              let plist = try? PropertyListSerialization.propertyList(from: data[start.lowerBound..<end.upperBound], format: nil) as? [String: Any]
        else { return nil }
        return plist["ExpirationDate"] as? Date
    }()
}
