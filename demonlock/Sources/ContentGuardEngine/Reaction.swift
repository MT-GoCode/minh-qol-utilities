import AppKit
import ApplicationServices
import DemonlockCore

enum Reaction {
    /// Test mode: a notification at every check, for as long as the window stays adult.
    static func notify(_ sightings: [Sighting]) throws {
        for sighting in sightings {
            let level = sighting.level
            try osascript([
                "-e", "on run argv", "-e", "display notification (item 1 of argv) with title (item 2 of argv)", "-e", "end run",
                "\(sighting.title.isEmpty ? "untitled window" : sighting.title) (\(sighting.app))",
                String(format: "Adult %.0f%%, cut-off %.0f%%: would close", sighting.score * 100, level.above * 100)
                    + (level.lockoutSeconds > 0 ? " and lock for \(level.lockoutSeconds) s" : ""),
            ])
        }
    }

    /// Presses each close button, then locks the Mac once, for as long as the strictest level says. A window still open at the
    /// next check gets a second press, for an app that was slow, and after that its app is force quit. Neither locks again.
    static func enforce(_ sightings: [Sighting], _ life: Life, while isWanted: () -> Bool) async throws {
        for sighting in sightings { close(sighting) }
        let seconds = sightings.filter { $0.repeats == 0 }.map(\.level.lockoutSeconds).max() ?? 0
        if seconds > 0 {
            say("locking for \(seconds) s")
            try await Lockout.run(until: Date(timeIntervalSinceNow: Double(seconds)), life, while: isWanted)
        }
    }

    private static func close(_ sighting: Sighting) {
        let name = "\(sighting.app) window \(sighting.window)"
        if sighting.repeats > 1 {
            say("\(name) is still open, force quitting the app")
            if kill(sighting.pid, SIGKILL) != 0, errno != ESRCH { say("could not force quit: \(String(cString: strerror(errno)))") }
        } else if let button = closeButton(sighting.pid, sighting.window) {
            say("closing \(name)")
            // The result is not checked: an app busy asking "Save changes?" reports failure although the press worked.
            AXUIElementPerformAction(button, kAXPressAction as CFString)
        } else {
            say("no close button found for \(name)")
        }
    }

    /// The window's own button. A window that accessibility does not list, such as picture-in-picture, falls back to the
    /// app's window only when there is exactly one. That can still be a different window, but it is the only candidate.
    private static func closeButton(_ pid: pid_t, _ id: CGWindowID) -> AXUIElement? {
        AXUIElementSetMessagingTimeout(AXUIElementCreateSystemWide(), 0.3)  // for every element: a hung app must not hang the guard
        guard let windows = attribute(AXUIElementCreateApplication(pid), kAXWindowsAttribute) as? [AXUIElement] else { return nil }
        let own = windows.first {
            var found: CGWindowID = 0
            return _AXUIElementGetWindow($0, &found) == .success && found == id
        }
        guard let window = own ?? (windows.count == 1 ? windows[0] : nil),
              let button = attribute(window, kAXCloseButtonAttribute) else { return nil }
        return (button as! AXUIElement)
    }

    private static func attribute(_ element: AXUIElement, _ name: String) -> CFTypeRef? {
        var value: CFTypeRef?
        AXUIElementCopyAttributeValue(element, name as CFString, &value)
        return value
    }
}

/// Private, but the only exact link from an accessibility window to a window ID.
@_silgen_name("_AXUIElementGetWindow")
private func _AXUIElementGetWindow(_ element: AXUIElement, _ id: UnsafeMutablePointer<CGWindowID>) -> AXError
