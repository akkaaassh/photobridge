import SwiftUI

struct SettingsView: View {
    @Environment(AppModel.self) private var model
    @Environment(\.dismiss) private var dismiss
    @State private var confirming = false

    var body: some View {
        @Bindable var model = model
        NavigationStack {
            Form {
                Section {
                    Toggle("Photos", isOn: $model.scope.photos).disabled(!model.scope.videos)
                    Toggle("Videos", isOn: $model.scope.videos).disabled(!model.scope.photos)
                    Picker("Back Up", selection: everything) {
                        Text("Everything").tag(true)
                        Text("After a Date").tag(false)
                    }
                    if model.scope.after != nil {
                        DatePicker("Taken After", selection: after, in: ...Date.now, displayedComponents: .date)
                    }
                } header: { Text("What to Back Up") } footer: {
                    Text("Originals are sent in full quality. PhotoBridge never changes or deletes your photos.")
                }
                Section {
                    Toggle("Use Mobile Data", isOn: $model.allowCellular)
                } footer: { Text("When off, files are sent and iCloud originals are downloaded over Wi-Fi only.") }
                Section("Sync Automatically") {
                    Text("PhotoBridge syncs every time it opens. To start it by itself, open the Shortcuts app, choose Automation, pick a trigger such as Charger, then add the action Open App and choose PhotoBridge.")
                        .font(.subheadline).foregroundStyle(.secondary)
                }
                Section("Paired PC") {
                    LabeledContent("Name", value: model.pairing?.hub ?? "None")
                    LabeledContent("Status", value: model.online ? "Online" : "Offline")
                    Button("Unpair", role: .destructive) { confirming = true }
                        .confirmationDialog("Unpair this PC?", isPresented: $confirming, titleVisibility: .visible) {
                            Button("Unpair", role: .destructive) { Task { await model.unpair(); dismiss() } }
                        } message: { Text("Files already on the PC stay there. You need a new code to connect again.") }
                }
                Section {
                    LabeledContent("App Expires", value: expiry)
                } footer: { Text("A free Apple ID keeps the app working for 7 days. Reinstall it from the Mac over this one. Do not delete it first.") }
            }
            .navigationTitle("Settings")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar { ToolbarItem(placement: .confirmationAction) { Button("Done", systemImage: "checkmark") { dismiss() } } }
        }
    }

    private var everything: Binding<Bool> {
        Binding { model.scope.after == nil } set: { model.scope.after = $0 ? nil : Calendar.current.startOfDay(for: .now) }
    }
    private var after: Binding<Date> {
        Binding { model.scope.after ?? .now } set: { model.scope.after = Calendar.current.startOfDay(for: $0) }
    }
    private var expiry: String {
        guard let date = Expiry.date else { return "Unknown" }
        let days = Int((date.timeIntervalSinceNow / 86400).rounded(.down))
        return days < 0 ? "Expired" : days == 0 ? "Today" : days == 1 ? "In 1 day" : "In \(days) days"
    }
}
