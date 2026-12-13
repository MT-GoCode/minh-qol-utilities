import ColorSync
import CoreGraphics
import Foundation

/// Absolute orientations, in CoreGraphics' rotation degrees for the built-in screen.
enum Direction: String, CaseIterable {
    case left, right, reset

    var degrees: Double {
        switch self {
        case .left: 270
        case .right: 90
        case .reset: 0
        }
    }
}

enum Screen {
    static let displayplacer = "/opt/homebrew/bin/displayplacer"

    static var builtin: CGDirectDisplayID {
        get throws {
            var ids = [CGDirectDisplayID](repeating: 0, count: 16)
            var n: UInt32 = 0
            CGGetOnlineDisplayList(UInt32(ids.count), &ids, &n)
            guard let id = ids.prefix(Int(n)).first(where: { CGDisplayIsBuiltin($0) != 0 }) else {
                throw Failure("no built-in display online")
            }
            return id
        }
    }

    /// 0 when no built-in screen is online (lid closed): nothing is rotated, so nothing to undo.
    static var degrees: Double { (try? builtin).map(CGDisplayRotation) ?? 0 }

    static func rotate(_ dir: Direction) throws {
        guard FileManager.default.isExecutableFile(atPath: displayplacer) else {
            throw Failure("\(displayplacer) missing — brew install displayplacer")
        }
        let id = try builtin
        let uuid = CFUUIDCreateString(nil, CGDisplayCreateUUIDFromDisplayID(id).takeRetainedValue())! as String
        let p = Process()
        p.executableURL = URL(fileURLWithPath: displayplacer)
        p.arguments = ["id:\(uuid) degree:\(Int(dir.degrees))"]
        p.standardOutput = FileHandle.nullDevice
        p.standardError = FileHandle.nullDevice
        try p.run()
        p.waitUntilExit()
        // displayplacer exits 1 ("could not find res:0x0") even when the rotation applied, so its status
        // says nothing; the display's own rotation is the check.
        guard CGDisplayRotation(id) == dir.degrees else {
            throw Failure("display is at \(Int(CGDisplayRotation(id)))°, wanted \(Int(dir.degrees))°")
        }
    }
}

struct Failure: Error, CustomStringConvertible {
    let description: String
    init(_ d: String) { description = d }
}
