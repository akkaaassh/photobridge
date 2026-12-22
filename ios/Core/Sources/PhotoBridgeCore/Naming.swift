import Foundation

public enum ResourceKind: String, Codable, Sendable, CaseIterable {
    case photo, video, pairedVideo, alternatePhoto, fullSizePhoto, fullSizeVideo, fullSizePairedVideo

    /// The rendered result of an edit, as opposed to an original.
    public var isEdited: Bool { self == .fullSizePhoto || self == .fullSizeVideo || self == .fullSizePairedVideo }
}

public enum Naming {
    /// `IMG_1234.HEIC` with an edited JPEG becomes `IMG_E1234.JPG`, the way Apple names edited files.
    public static func edited(original: String, editedExtension: String) -> String {
        let (stem, ext) = split(original)
        let digits = stem.reversed().prefix { $0.isASCII && $0.isNumber }.count
        let head = stem.dropLast(digits)
        let name = digits > 0 && head.hasSuffix("_") ? head + "E" + stem.suffix(digits) : stem + "-Edited"
        var newExt = editedExtension.isEmpty ? ext : editedExtension
        if newExt.lowercased() == "jpeg" { newExt = "jpg" }
        if ext == ext.uppercased() { newExt = newExt.uppercased() }
        return newExt.isEmpty ? String(name) : "\(name).\(newExt)"
    }

    /// Adds an extension only when the original name has none.
    public static func ensureExtension(_ name: String, fallback: String?) -> String {
        guard split(name).ext.isEmpty, let fallback, !fallback.isEmpty else { return name }
        return name + "." + fallback
    }

    static func split(_ name: String) -> (stem: String, ext: String) {
        guard let dot = name.lastIndex(of: "."), dot != name.startIndex else { return (name, "") }
        return (String(name[..<dot]), String(name[name.index(after: dot)...]))
    }
}
