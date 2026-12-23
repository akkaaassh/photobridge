import Photos
import PhotoBridgeCore
import UniformTypeIdentifiers

/// What the owner chose to back up.
struct Scope: Codable, Equatable, Sendable {
    var after: Date?
    var photos = true
    var videos = true
}

/// Reads the photo library. Nothing in this app ever writes to it.
struct PhotoKitSource: PhotoSource {
    var scope: Scope
    /// iCloud originals are not downloaded over mobile data unless allowed.
    var mayDownload: @Sendable () -> Bool

    static func fetchOptions(newestFirst: Bool) -> PHFetchOptions {
        let options = PHFetchOptions()
        options.includeAllBurstAssets = true
        options.sortDescriptors = [NSSortDescriptor(key: "creationDate", ascending: !newestFirst)]
        return options
    }

    func includes(_ asset: PHAsset) -> Bool {
        guard asset.mediaType == .image ? scope.photos : asset.mediaType == .video && scope.videos else { return false }
        guard let after = scope.after else { return true }
        return asset.creationDate.map { $0 >= after } ?? true
    }

    @concurrent func assets() async -> [AssetRef] {
        var found: [AssetRef] = []
        PHAsset.fetchAssets(with: Self.fetchOptions(newestFirst: false)).enumerateObjects { asset, _, _ in
            if includes(asset) { found.append(asset.ref) }
        }
        return found
    }

    @concurrent func resources(of id: String) async -> [ResourceRef] {
        Self.files(of: id).map(\.ref)
    }

    @concurrent func export(_ kind: ResourceKind, of id: String, to file: HashingFile) async throws {
        guard let resource = Self.files(of: id).first(where: { $0.ref.kind == kind })?.resource else { throw ExportError.missing }
        let options = PHAssetResourceRequestOptions()
        options.isNetworkAccessAllowed = mayDownload()
        let request = Request()
        try await withTaskCancellationHandler {
            try await withCheckedThrowingContinuation { (done: CheckedContinuation<Void, any Error>) in
                let id = PHAssetResourceManager.default().requestData(for: resource, options: options) { data in
                    do { try file.write(data) } catch { request.fail(error) }
                } completionHandler: { error in
                    if let error = request.failure { done.resume(throwing: error) }
                    else if let error { done.resume(throwing: ExportError.unreadable(Self.plain(error))) }
                    else { done.resume() }
                }
                request.started(id)
            }
        } onCancel: { request.fail(CancellationError()) }
    }

    private static func plain(_ error: any Error) -> String {
        switch (error as? PHPhotosError)?.code {
        case .networkAccessRequired: "it is in iCloud, and downloading needs Wi-Fi."
        case .networkError: "the iCloud download failed. It will be tried again."
        default: error.localizedDescription
        }
    }

    /// The original files, plus the finished version when the item was edited. Adjustment data is left out.
    private static func files(of id: String) -> [(ref: ResourceRef, resource: PHAssetResource)] {
        guard let asset = PHAsset.fetchAssets(withLocalIdentifiers: [id], options: fetchOptions(newestFirst: true)).firstObject else { return [] }
        let all = PHAssetResource.assetResources(for: asset)
        func first(_ type: PHAssetResourceType) -> PHAssetResource? { all.first { $0.type == type } }
        func name(_ r: PHAssetResource) -> String {
            Naming.ensureExtension(r.originalFilename, fallback: r.contentType.preferredFilenameExtension)
        }
        var files: [(ResourceRef, PHAssetResource)] = []
        let originals: [(PHAssetResourceType, ResourceKind)] = [(.photo, .photo), (.video, .video), (.pairedVideo, .pairedVideo), (.alternatePhoto, .alternatePhoto)]
        for (type, kind) in originals { if let r = first(type) { files.append((.init(kind: kind, name: name(r)), r)) } }
        let edits: [(PHAssetResourceType, ResourceKind, PHAssetResourceType)] =
            [(.fullSizePhoto, .fullSizePhoto, .photo), (.fullSizeVideo, .fullSizeVideo, .video), (.fullSizePairedVideo, .fullSizePairedVideo, .pairedVideo)]
        for (type, kind, base) in edits {
            guard let r = first(type) else { continue }
            let original = (first(base) ?? first(.photo) ?? first(.video)).map(name) ?? name(r)
            let ext = r.contentType.preferredFilenameExtension ?? (r.originalFilename as NSString).pathExtension
            files.append((.init(kind: kind, name: Naming.edited(original: original, editedExtension: ext)), r))
        }
        return files
    }
}

/// Lets a failed write or a tap on Stop cancel a running export.
private final class Request: @unchecked Sendable {
    private let lock = NSLock()
    private var id: PHAssetResourceDataRequestID?
    private var error: (any Error)?
    var failure: (any Error)? { lock.withLock { error } }
    func started(_ new: PHAssetResourceDataRequestID) {
        if lock.withLock({ id = new; return error != nil }) { PHAssetResourceManager.default().cancelDataRequest(new) }
    }
    func fail(_ why: any Error) {
        let running = lock.withLock { error = error ?? why; return id }
        if let running { PHAssetResourceManager.default().cancelDataRequest(running) }
    }
}

extension PHAsset {
    var ref: AssetRef {
        AssetRef(id: localIdentifier, modified: modificationDate?.timeIntervalSinceReferenceDate ?? 0, created: creationDate, origin: origin)
    }
    private var origin: Origin? {
        Origin.of(screenCapture: !mediaSubtypes.isDisjoint(with: [.photoScreenshot, .videoScreenRecording]), created: creationDate,
                  joined: addedDate, duration: duration, timelapse: mediaSubtypes.contains(.videoTimelapse))
    }
}
