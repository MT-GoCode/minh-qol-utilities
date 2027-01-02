import AppKit

/// A window as macOS lists it.
struct Window {
    let id: CGWindowID
    let pid: pid_t
    let app, bundle, title: String
    let frame: CGRect
    let layer: Int
}

enum Capture {
    /// Every window on screen, on every display, including floating ones such as picture-in-picture. Front to back.
    static func windows() -> [Window] {
        let session = CGSessionCopyCurrentDictionary() as? [String: Any]
        if session?["CGSSessionScreenIsLocked"] as? Bool == true { return [] }
        let list = CGWindowListCopyWindowInfo([.optionOnScreenOnly, .excludeDesktopElements], kCGNullWindowID) as? [[CFString: Any]] ?? []
        let dock = Int(CGWindowLevelForKey(.dockWindow))
        return list.compactMap { info in
            let pid = info[kCGWindowOwnerPID] as! pid_t
            let window = Window(id: info[kCGWindowNumber] as! CGWindowID, pid: pid, app: info[kCGWindowOwnerName] as? String ?? "",
                                bundle: NSRunningApplication(processIdentifier: pid)?.bundleIdentifier ?? "",
                                title: info[kCGWindowName] as? String ?? "",
                                frame: CGRect(dictionaryRepresentation: info[kCGWindowBounds] as! CFDictionary)!,
                                layer: info[kCGWindowLayer] as! Int)
            // From the Dock up, Apple's windows are the system's own: menus, Control Center, notifications. Other apps' still count.
            // Under 64 points a window is a tooltip or a bar, too small to view anything in.
            // Control Center also lays see-through ones over other windows, such as while a display is being connected.
            return window.layer >= 0 && (window.layer < dock || !window.bundle.hasPrefix("com.apple."))
                && !window.bundle.hasPrefix("com.apple.controlcenter") && min(window.frame.width, window.frame.height) >= 64 ? window : nil
        }
    }

    /// The window as it looks without the others in front of it. Nil if it has just closed.
    /// Straight from the window server. ScreenCaptureKit is the official way, but its connection can break without an error,
    /// and then it never answers again. This recovered within 30 s even when its background service, replayd, was killed.
    static func image(of window: Window) -> CGImage? {
        createImage(.null, .optionIncludingWindow, window.id, [.boundsIgnoreFraming, .nominalResolution])?.takeRetainedValue()
    }

    /// The displays' areas, in the same coordinates as window frames.
    static var displays: [CGRect] {
        var ids = [CGDirectDisplayID](repeating: 0, count: 16), count: UInt32 = 0
        CGGetActiveDisplayList(16, &ids, &count)
        return ids.prefix(Int(count)).map(CGDisplayBounds)
    }
}

/// Public, but Swift hides it in favor of ScreenCaptureKit.
@_silgen_name("CGWindowListCreateImage")
private func createImage(_ bounds: CGRect, _ list: CGWindowListOption, _ window: CGWindowID, _ options: CGWindowImageOption) -> Unmanaged<CGImage>?

extension CGImage {
    /// Whether nothing behind it shows through, apart from rounded corners.
    var isOpaque: Bool {
        let side = 16
        var alpha = [UInt8](repeating: 0, count: side * side)
        let context = CGContext(data: &alpha, width: side, height: side, bitsPerComponent: 8, bytesPerRow: side,
                                space: CGColorSpaceCreateDeviceGray(), bitmapInfo: CGImageAlphaInfo.alphaOnly.rawValue)!
        context.draw(self, in: CGRect(x: 0, y: 0, width: side, height: side))
        let corners = [0, side - 1, side * (side - 1), side * side - 1]
        return alpha.indices.allSatisfy { alpha[$0] > 250 || corners.contains($0) }
    }
}

extension CGRect {
    /// What is left of it after `cover` is cut out.
    func cut(by cover: CGRect) -> [CGRect] {
        let hole = intersection(cover)
        if hole.isEmpty { return [self] }
        return [CGRect(x: minX, y: minY, width: width, height: hole.minY - minY),
                CGRect(x: minX, y: hole.maxY, width: width, height: maxY - hole.maxY),
                CGRect(x: minX, y: hole.minY, width: hole.minX - minX, height: hole.height),
                CGRect(x: hole.maxX, y: hole.minY, width: maxX - hole.maxX, height: hole.height)].filter { !$0.isEmpty }
    }
}

struct GuardError: Error, CustomStringConvertible {
    let description: String
    init(_ description: String) { self.description = description }
}
