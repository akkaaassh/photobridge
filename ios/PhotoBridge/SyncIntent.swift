import AppIntents
import PhotoBridgeCore

/// Lets a Shortcuts automation start a sync, for example when the iPhone starts charging.
struct SyncPhotosIntent: AppIntent {
    static let title: LocalizedStringResource = "Sync photos"
    static let description = IntentDescription("Opens PhotoBridge and sends new photos and videos to your PC.")
    static let supportedModes: IntentModes = .foreground(.immediate)

    @MainActor func perform() async throws -> some IntentResult {
        // A long sync outlives the time Shortcuts allows, so start it and return.
        await AppModel.shared.refresh()
        AppModel.shared.startSync()
        return .result()
    }
}

struct PhotoBridgeShortcuts: AppShortcutsProvider {
    static var appShortcuts: [AppShortcut] {
        AppShortcut(intent: SyncPhotosIntent(), phrases: ["Sync photos with \(.applicationName)"],
                    shortTitle: "Sync photos", systemImageName: "arrow.triangle.2.circlepath")
    }
}
