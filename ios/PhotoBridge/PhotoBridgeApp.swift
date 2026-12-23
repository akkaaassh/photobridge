import SwiftUI

@main
struct PhotoBridgeApp: App {
    @State private var model = AppModel.shared
    @Environment(\.scenePhase) private var phase

    var body: some Scene {
        WindowGroup {
            RootView()
                .environment(model)
                .onChange(of: phase, initial: true) {
                    if phase == .active { Task { await model.becameActive() } }
                    if phase == .background { model.becameInactive() }
                }
                .task {
                    PhotoBridgeShortcuts.updateAppShortcutParameters()
                    while !Task.isCancelled {
                        await model.probe()
                        try? await Task.sleep(for: .seconds(15))
                    }
                }
        }
    }
}

struct RootView: View {
    @Environment(AppModel.self) private var model
    var body: some View {
        // Set up once: pair, allow photos, choose what to back up. After that a missing PC is shown inside the tabs.
        if model.pairing == nil, !model.scopeChosen { NavigationStack { PairView() } }
        else if !model.hasAccess { AccessView() }
        else if !model.scopeChosen { ScopeView() }
        else {
            TabView {
                Tab("Photos", systemImage: "photo") { PhotosView() }
                Tab("Albums", systemImage: "rectangle.stack") { AlbumsView() }
                Tab("Devices", systemImage: "macbook.and.iphone") { DevicesView() }
                Tab("Settings", systemImage: "slider.horizontal.3") { SettingsView() }
            }
            .tint(.kumkumText)
        }
    }
}
