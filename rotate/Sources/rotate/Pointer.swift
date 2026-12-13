import AppKit

/// "Mouse rotates with screen": off means the app turns pointer motion back so the pointer follows the
/// finger on the physical panel. Stored in com.minh.rotate prefs; the CLI writes it, the app reads it.
enum MouseSetting {
    static let key = "mouseRotatesWith" as CFString
    static let app = "com.minh.rotate" as CFString
    static let changed = Notification.Name("com.minh.rotate.mouseSettingChanged")

    static var rotatesWith: Bool {
        get {
            CFPreferencesAppSynchronize(app)
            return CFPreferencesCopyAppValue(key, app) as? Bool ?? false
        }
        set {
            CFPreferencesSetAppValue(key, newValue as CFBoolean, app)
            CFPreferencesAppSynchronize(app)
            DistributedNotificationCenter.default().postNotificationName(changed, object: nil, deliverImmediately: true)
        }
    }
}

/// Session event tap that turns every pointer move back by the screen's rotation and warps the cursor
/// there itself, so where the cursor lands and what apps see agree.
@MainActor
final class Pointer {
    /// Quarter turns to undo; 0 means pass events through untouched.
    var quarters = 0 {
        didSet { if quarters != 0, oldValue == 0 { pos = CGEvent(source: nil)!.location } }
    }
    private var tap: CFMachPort?
    private var pos = CGPoint.zero

    var running: Bool { tap != nil }

    /// Needs Accessibility; returns false (and stays off) until it is granted.
    func start() -> Bool {
        if tap != nil { return true }
        let types: [CGEventType] = [.mouseMoved, .leftMouseDragged, .rightMouseDragged, .otherMouseDragged]
        let mask = types.reduce(CGEventMask(0)) { $0 | (1 << $1.rawValue) }
        guard let t = CGEvent.tapCreate(
            tap: .cgSessionEventTap, place: .headInsertEventTap, options: .defaultTap, eventsOfInterest: mask,
            callback: { _, type, event, ctx in
                let me = Unmanaged<Pointer>.fromOpaque(ctx!).takeUnretainedValue()
                return MainActor.assumeIsolated { me.handle(type, event) }
            },
            userInfo: Unmanaged.passUnretained(self).toOpaque())
        else { return false }
        tap = t
        CFRunLoopAddSource(CFRunLoopGetMain(), CFMachPortCreateRunLoopSource(nil, t, 0), .commonModes)
        return true
    }

    private func handle(_ type: CGEventType, _ event: CGEvent) -> Unmanaged<CGEvent>? {
        if type == .tapDisabledByTimeout || type == .tapDisabledByUserInput {
            CGEvent.tapEnable(tap: tap!, enable: true)
            return Unmanaged.passUnretained(event)
        }
        guard quarters != 0 else { return Unmanaged.passUnretained(event) }
        // The event's delta fields are measured from our last warp and so already carry our correction;
        // where the system put the cursor, relative to where we warped it, is the finger's motion.
        var dx = event.location.x - pos.x
        var dy = event.location.y - pos.y
        for _ in 0..<quarters { (dx, dy) = (-dy, dx) }
        pos = clamp(CGPoint(x: pos.x + dx, y: pos.y + dy))
        event.location = pos
        event.setDoubleValueField(.mouseEventDeltaX, value: dx)
        event.setDoubleValueField(.mouseEventDeltaY, value: dy)
        CGWarpMouseCursorPosition(pos)
        CGAssociateMouseAndMouseCursorPosition(1)  // cancels the ~0.25s input freeze a warp otherwise causes
        return Unmanaged.passUnretained(event)
    }

    /// Free movement across displays; stop at the outer edges of the one we are leaving (pos is always on one).
    private func clamp(_ p: CGPoint) -> CGPoint {
        var count: UInt32 = 0
        CGGetDisplaysWithPoint(p, 0, nil, &count)
        if count > 0 { return p }
        var id: CGDirectDisplayID = 0
        CGGetDisplaysWithPoint(pos, 1, &id, &count)
        let b = CGDisplayBounds(id)
        return CGPoint(x: min(max(p.x, b.minX), b.maxX - 1), y: min(max(p.y, b.minY), b.maxY - 1))
    }
}
