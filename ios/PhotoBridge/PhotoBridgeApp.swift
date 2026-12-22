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
        NavigationStack {
            if model.pairing == nil { PairView() }
            else if !model.hasAccess { AccessView() }
            else if !model.scopeChosen { ScopeView() }
            else { HomeView() }
        }
    }
}
