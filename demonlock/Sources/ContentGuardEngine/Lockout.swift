import AppKit
import DemonlockCore

/// Makes the Mac unusable for a while: a cover with a countdown on every display, no keyboard or mouse, no sound.
/// It works the way blockrem's blocks do, and needs nothing from it. The cover goes when this process does, but the enforcer
/// remembers the end, and the next process shows the rest.
@MainActor
enum Lockout {
    /// Swallows every key, click and scroll until it is stopped.
    private final class Tap {
        private var port: CFMachPort?

        init() throws {
            let swallow: CGEventTapCallBack = { _, type, event, tap in
                // macOS turns a tap off when it is slow.
                if type == .tapDisabledByTimeout || type == .tapDisabledByUserInput {
                    CGEvent.tapEnable(tap: Unmanaged<Tap>.fromOpaque(tap!).takeUnretainedValue().port!, enable: true)
                    return Unmanaged.passUnretained(event)
                }
                return nil
            }
            let kinds: [CGEventType] = [.keyDown, .keyUp, .flagsChanged, .leftMouseDown, .leftMouseUp, .rightMouseDown, .rightMouseUp,
                                        .otherMouseDown, .otherMouseUp, .scrollWheel]
            port = CGEvent.tapCreate(tap: .cgSessionEventTap, place: .headInsertEventTap, options: .defaultTap,
                                     eventsOfInterest: kinds.reduce(0) { $0 | 1 << $1.rawValue }, callback: swallow,
                                     userInfo: Unmanaged.passUnretained(self).toOpaque())
            guard let port else { throw GuardError("could not block the keyboard and mouse") }
            CFRunLoopAddSource(CFRunLoopGetMain(), CFMachPortCreateRunLoopSource(nil, port, 0), .commonModes)
        }

        func stop() { CFMachPortInvalidate(port) }  // also takes it off the run loop
    }

    /// Ends early only when `isWanted` says no: `sudo demonlock contentguard disarm` over SSH.
    static func run(until end: Date, _ life: Life, while isWanted: () -> Bool) async throws {
        let tap = try Tap()
        defer { tap.stop() }
        let wasMuted = try sound("output muted of (get volume settings)") == "true"
        try sound("set volume output muted true")
        defer { if !wasMuted { _ = try? sound("set volume output muted false") } }

        NSApp.setActivationPolicy(.accessory)
        var covers: [(window: NSWindow, clock: NSTextField)] = []
        defer { for cover in covers { cover.window.orderOut(nil) } }
        defer { life.checked() }
        while isWanted() {
            let left = Int(end.timeIntervalSinceNow.rounded(.up))
            if left <= 0 { return }
            life.checked(lockUntil: end.timeIntervalSince1970)
            if covers.map(\.window.frame) != NSScreen.screens.map(\.frame) {  // displays come and go
                for cover in covers { cover.window.orderOut(nil) }
                covers = NSScreen.screens.map { make($0.frame) }
            }
            for cover in covers {
                cover.clock.stringValue = String(format: "%d:%02d", left / 60, left % 60)
                cover.window.orderFrontRegardless()  // every time, so nothing can climb on top
            }
            try await Task.sleep(for: .seconds(0.25))
        }
    }

    private static func make(_ frame: NSRect) -> (NSWindow, NSTextField) {
        let window = NSWindow(contentRect: frame, styleMask: .borderless, backing: .buffered, defer: false)
        window.isReleasedWhenClosed = false
        window.level = NSWindow.Level(rawValue: Int(CGShieldingWindowLevel()))
        window.backgroundColor = NSColor(white: 0.11, alpha: 1)
        window.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary, .stationary, .ignoresCycle]
        func label(_ text: String, _ font: NSFont, y: CGFloat, height: CGFloat) -> NSTextField {
            let label = NSTextField(labelWithString: text)
            (label.font, label.textColor, label.alignment) = (font, NSColor(white: 0.85, alpha: 1), .center)
            label.frame = NSRect(x: 0, y: frame.height / 2 + y, width: frame.width, height: height)
            window.contentView!.addSubview(label)
            return label
        }
        _ = label("Locked", .systemFont(ofSize: 46, weight: .semibold), y: 20, height: 70)
        return (window, label("", .monospacedDigitSystemFont(ofSize: 130, weight: .bold), y: -130, height: 150))
    }

    @discardableResult
    private static func sound(_ script: String) throws -> String { try osascript(["-e", script]) }
}

/// Runs AppleScript to its end and returns what it printed.
@discardableResult
func osascript(_ arguments: [String]) throws -> String {
    let process = Process(), output = Pipe()
    process.executableURL = URL(fileURLWithPath: "/usr/bin/osascript")
    (process.arguments, process.standardOutput) = (arguments, output)
    try process.run()
    let text = String(decoding: output.fileHandleForReading.readDataToEndOfFile(), as: UTF8.self)
    process.waitUntilExit()
    guard process.terminationStatus == 0 else { throw GuardError("osascript failed with \(process.terminationStatus)") }
    return text.trimmingCharacters(in: .whitespacesAndNewlines)
}
