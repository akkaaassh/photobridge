import SwiftUI

struct SettingsView: View {
    @Environment(AppModel.self) private var model
    @Environment(\.accessibilityReduceMotion) private var still
    @State private var confirming = false
    @State private var pairing = false
    @Namespace private var thumb

    var body: some View {
        @Bindable var model = model
        Page(title: "Settings") {
            Text("What to back up").heading(22).padding(.bottom, 14)
            choice
            if model.scope.after != nil {
                DatePicker("Taken after", selection: after, in: ...Date.now, displayedComponents: .date)
                    .datePickerStyle(.graphical).tint(.kumkum).padding(.top, 10)
                Rule()
            }
            switchRow("Photos", "Live Photos, RAW and edits too", $model.scope.photos).disabled(!model.scope.videos)
            switchRow("Videos", "Full size, never shrunk", $model.scope.videos).disabled(!model.scope.photos)
            Text("Sandook only reads your photos. It never changes or deletes them.").font(.body15).foregroundStyle(.ink2).padding(.top, 14)

            title("Network")
            switchRow("Use mobile data", "Off means Wi-Fi only, for sending and for iCloud originals", $model.allowCellular)

            title("Paired PC")
            HStack(spacing: 14) {
                Image(systemName: "desktopcomputer").font(.system(size: 22, weight: .medium)).foregroundStyle(.ink).accessibilityHidden(true)
                VStack(alignment: .leading, spacing: 2) {
                    Text(model.pairing?.hub ?? "No PC paired").font(.row).foregroundStyle(.ink)
                    Text(model.pairing == nil ? "Your photos stay on this iPhone" : model.needsNewPairing ? "Needs pairing again" : model.online ? "Online" : "Not answering").font(.body15).foregroundStyle(.ink2)
                }
                .accessibilityElement(children: .combine)
                Spacer(minLength: 0)
                if model.pairing != nil { SmallButton(title: "Unpair") { confirming = true } }
            }
            .padding(20).background(.card, in: .rect(cornerRadius: 24))
            if model.pairing == nil || model.needsNewPairing { MainButton(title: "Scan pairing code") { pairing = true }.padding(.top, 12) }

            title("Sync by itself")
            Text("Sandook syncs every time it opens. To open it by itself, for example when you charge, go to the Shortcuts app, choose Automation, pick Charger, then add the action Open App and choose Sandook.")
                .font(.body15).foregroundStyle(.ink2).fixedSize(horizontal: false, vertical: true)

            title("This app")
            VStack(alignment: .leading, spacing: 4) {
                Text(expiry).font(.row).foregroundStyle(soon ? .amber : .ink)
                Text("\(Expiry.date.map { "Install it again from the Mac by \($0.formatted(.dateTime.weekday(.wide).day().month(.wide)))" } ?? "Install it again from the Mac every 7 days"), over this one. Don’t delete it first, or its pairing is lost.")
                    .font(.body15).foregroundStyle(.ink2).fixedSize(horizontal: false, vertical: true)
                Text("Version \(Bundle.main.infoDictionary?["CFBundleShortVersionString"] as? String ?? "")").font(.body15).foregroundStyle(.ink2).padding(.top, 6)
            }
            .frame(maxWidth: .infinity, alignment: .leading).padding(20).background(.card, in: .rect(cornerRadius: 24))
        }
        .confirmationDialog("Unpair this PC?", isPresented: $confirming, titleVisibility: .visible) {
            Button("Unpair", role: .destructive) { Task { await model.unpair() } }
        } message: { Text("Photos already on the PC stay there. You need a new code to connect again.") }
        .sheet(isPresented: $pairing) { NavigationStack { PairView() } }
    }

    private func title(_ text: String) -> some View { Text(text).heading(22).padding(.top, 34).padding(.bottom, 14) }

    private func switchRow(_ name: String, _ note: String, _ on: Binding<Bool>) -> some View {
        VStack(spacing: 0) {
            Toggle(isOn: on) {
                VStack(alignment: .leading, spacing: 2) { Text(name).font(.row).foregroundStyle(.ink); Text(note).font(.body15).foregroundStyle(.ink2) }
            }
            .tint(.kumkum).padding(.vertical, 12).frame(minHeight: 72)
            Rule()
        }
    }

    private var choice: some View {
        HStack(spacing: 0) {
            ForEach([true, false], id: \.self) { all in
                let chosen = (model.scope.after == nil) == all
                Button {
                    withAnimation(still ? .easeInOut(duration: 0.2) : .spring(duration: 0.5, bounce: 0.2)) {
                        if !chosen { model.scope.after = all ? nil : Calendar.current.startOfDay(for: .now) }
                    }
                } label: {
                    Text(all ? "Everything" : "After a date").font(.fig(15, .bold, .subheadline)).foregroundStyle(.ink).frame(maxWidth: .infinity, minHeight: 44, maxHeight: .infinity)
                        .background { if chosen { RoundedRectangle(cornerRadius: 22).fill(.raised).matchedGeometryEffect(id: "thumb", in: thumb) } }.contentShape(.rect)
                }
                .buttonStyle(.plain).accessibilityAddTraits(chosen ? .isSelected : [])
            }
        }
        .dynamicTypeSize(...DynamicTypeSize.accessibility1).fixedSize(horizontal: false, vertical: true)
        .padding(4).background(.card, in: .rect(cornerRadius: 26)).padding(.bottom, 6)
    }

    private var after: Binding<Date> {
        Binding { model.scope.after ?? .now } set: { model.scope.after = Calendar.current.startOfDay(for: $0) }
    }
    private var days: Int? { Expiry.date.map { Int(($0.timeIntervalSinceNow / 86400).rounded(.down)) } }
    private var soon: Bool { days.map { $0 < 2 } ?? false }
    private var expiry: String {
        guard let days else { return "Expiry date unknown" }
        return days < 0 ? "Expired" : days == 0 ? "Expires today" : days == 1 ? "Expires in 1 day" : "Expires in \(days) days"
    }
}
