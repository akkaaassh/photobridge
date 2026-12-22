// swift-tools-version: 6.2
import PackageDescription

let package = Package(
    name: "PhotoBridgeCore",
    platforms: [.iOS("26.0"), .macOS("26.0")],
    products: [.library(name: "PhotoBridgeCore", targets: ["PhotoBridgeCore"])],
    targets: [
        .target(name: "PhotoBridgeCore", linkerSettings: [.linkedLibrary("sqlite3")]),
        .testTarget(name: "PhotoBridgeCoreTests", dependencies: ["PhotoBridgeCore"]),
    ],
    swiftLanguageModes: [.v6]
)
