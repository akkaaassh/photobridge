import AVFoundation
import SwiftUI
import VisionKit

struct PairView: View {
    @Environment(AppModel.self) private var model
    @Environment(\.dismiss) private var dismiss
    @State private var code = ""
    @State private var scanning = false
    @State private var working = false
    @State private var problem: String?

    var body: some View {
        Form {
            Section {
                VStack(spacing: 12) {
                    Image(systemName: "desktopcomputer.and.arrow.down")
                        .font(.largeTitle).foregroundStyle(.tint).accessibilityHidden(true)
                    Text("Connect to your PC").heading(28)
                    Text("On the PC, open Sandook, choose Devices, then Pair iPhone.")
                        .font(.fig(16)).foregroundStyle(.ink2)
                }
                .multilineTextAlignment(.center)
                .frame(maxWidth: .infinity)
                .padding(.vertical, 8)
            }
            Section {
                MainButton(title: "Scan pairing code") { problem = nil; scanning = true }.listRowInsets(EdgeInsets())
            }
            Section("Or paste the code") {
                TextField("PB2|https://…", text: $code)
                    .textInputAutocapitalization(.never).autocorrectionDisabled()
                    .submitLabel(.go).onSubmit { pair(code) }
                    .accessibilityLabel("Pairing code")
                Button { pair(code) } label: {
                    HStack { Text("Pair"); Spacer(); if working { ProgressView() } }
                }
                .disabled(code.isEmpty || working)
            }
            if let problem {
                Section { Label(problem, systemImage: "exclamationmark.triangle.fill").foregroundStyle(.amber) }
            }
        }
        .navigationTitle("Sandook")
        .scrollContentBackground(.hidden).background(.page)
        .navigationBarTitleDisplayMode(.inline)
        .sheet(isPresented: $scanning) {
            ScanView { text in scanning = false; pair(text) }
        }
    }

    private func pair(_ text: String) {
        guard !working, !text.isEmpty else { return }
        working = true; problem = nil
        Task {
            do { try await model.pair(text); code = ""; dismiss() } catch {
                problem = error.localizedDescription
                AccessibilityNotification.Announcement(problem ?? "").post()
            }
            working = false
        }
    }
}

private struct ScanView: View {
    let found: (String) -> Void
    @Environment(\.dismiss) private var dismiss
    @Environment(\.openURL) private var openURL

    var body: some View {
        NavigationStack {
            Group {
                if DataScannerViewController.isSupported, DataScannerViewController.isAvailable {
                    Scanner(found: found).ignoresSafeArea()
                } else {
                    ContentUnavailableView {
                        Label("Camera not available", systemImage: "camera")
                    } description: {
                        Text("Allow the camera in Settings, or paste the code instead.")
                    } actions: {
                        Button("Open Settings") { openURL(URL(string: UIApplication.openSettingsURLString)!) }
                    }
                }
            }
            .navigationTitle("Scan the code")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar { ToolbarItem(placement: .cancellationAction) { Button("Cancel", role: .cancel) { dismiss() } } }
        }
        .task {
            // Ask first; the scanner reports itself unavailable until camera access is granted.
            if AVCaptureDevice.authorizationStatus(for: .video) == .notDetermined {
                asked = await AVCaptureDevice.requestAccess(for: .video)
            }
        }
        .id(asked)
    }
    @State private var asked = false
}

private struct Scanner: UIViewControllerRepresentable {
    let found: (String) -> Void
    func makeCoordinator() -> Coordinator { Coordinator(found) }
    func makeUIViewController(context: Context) -> DataScannerViewController {
        let scanner = DataScannerViewController(recognizedDataTypes: [.barcode(symbologies: [.qr])], isHighlightingEnabled: true)
        scanner.delegate = context.coordinator
        try? scanner.startScanning()
        return scanner
    }
    func updateUIViewController(_ scanner: DataScannerViewController, context: Context) {}
    static func dismantleUIViewController(_ scanner: DataScannerViewController, coordinator: Coordinator) { scanner.stopScanning() }

    final class Coordinator: NSObject, DataScannerViewControllerDelegate {
        private var found: ((String) -> Void)?
        init(_ found: @escaping (String) -> Void) { self.found = found }
        func dataScanner(_ scanner: DataScannerViewController, didAdd items: [RecognizedItem], allItems: [RecognizedItem]) {
            for case .barcode(let code) in items {
                if let text = code.payloadStringValue { found?(text); found = nil }
            }
        }
    }
}

struct AccessView: View {
    @Environment(AppModel.self) private var model
    @Environment(\.openURL) private var openURL
    var body: some View {
        ContentUnavailableView {
            Label("Allow photo access", systemImage: "photo.stack").font(.fig(24, .bold, .title2))
        } description: {
            Text("Choose Full Access so every photo can be backed up. Sandook only reads your photos. It never changes or deletes them.")
        } actions: {
            if model.access == .notDetermined {
                Button("Continue") { Task { await model.requestAccess() } }.buttonStyle(.glassProminent).tint(.kumkum).controlSize(.large)
            } else {
                Button("Open Settings") { openURL(URL(string: UIApplication.openSettingsURLString)!) }.buttonStyle(.glassProminent).tint(.kumkum).controlSize(.large)
            }
        }
    }
}

/// Asked once, before the first photo is sent.
struct ScopeView: View {
    @Environment(AppModel.self) private var model
    var body: some View {
        ContentUnavailableView {
            Label("What should be backed up?", systemImage: "photo.on.rectangle.angled").font(.fig(24, .bold, .title2))
        } description: {
            Text("You can change this later in Settings.")
        } actions: {
            Button("Everything") { choose(nil) }.buttonStyle(.glassProminent).tint(.kumkum).controlSize(.large)
            Button("Only new photos from today") { choose(Calendar.current.startOfDay(for: .now)) }.buttonStyle(.glass).controlSize(.large)
        }
    }
    private func choose(_ date: Date?) {
        model.scope.after = date
        model.scopeChosen = true
        Task { await model.refresh(); model.startSync() }
    }
}
