import AppKit

// rotate — turn the built-in screen sideways. One binary: `rotate left|right|reset [--mouse-rotate-with]`
// is the CLI; no arguments runs the menu-bar app, which also hosts the pointer fix (an event tap needs a
// live process).

let args = Array(CommandLine.arguments.dropFirst())
if !args.isEmpty {
    let flag = "--mouse-rotate-with"
    guard let dir = Direction(rawValue: args[0]), args.count == 1 || (args.count == 2 && args[1] == flag) else {
        FileHandle.standardError.write(Data("usage: rotate left|right|reset [\(flag)]\n".utf8))
        exit(2)
    }
    MouseSetting.rotatesWith = args.contains(flag)
    do { try Screen.rotate(dir) } catch {
        FileHandle.standardError.write(Data("rotate: \(error)\n".utf8))
        exit(1)
    }
    // The pointer fix lives in the app; find it by path (not bundle id), since the bundle id may be borrowed.
    let bundle = URL(fileURLWithPath: CommandLine.arguments[0]).resolvingSymlinksInPath()
        .deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
    if dir != .reset, !MouseSetting.rotatesWith,
       !NSWorkspace.shared.runningApplications.contains(where: { $0.bundleURL?.standardizedFileURL == bundle.standardizedFileURL }) {
        try! Process.run(URL(fileURLWithPath: "/usr/bin/open"), arguments: ["-gn", bundle.path]).waitUntilExit()
    }
    exit(0)
}

@MainActor
final class AppDelegate: NSObject, NSApplicationDelegate, NSMenuDelegate {
    private var item: NSStatusItem!
    private let pointer = Pointer()
    private var mouseRotatesWith = MouseSetting.rotatesWith
    private var lastError = ""

    func applicationDidFinishLaunching(_ n: Notification) {
        item = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
        item.menu = NSMenu()
        item.menu!.delegate = self
        DistributedNotificationCenter.default().addObserver(forName: MouseSetting.changed, object: nil, queue: .main) { _ in
            MainActor.assumeIsolated {
                self.mouseRotatesWith = MouseSetting.rotatesWith
                self.refresh()
            }
        }
        CGDisplayRegisterReconfigurationCallback({ _, flags, ctx in
            guard !flags.contains(.beginConfigurationFlag) else { return }
            let me = Unmanaged<AppDelegate>.fromOpaque(ctx!).takeUnretainedValue()
            DispatchQueue.main.async { MainActor.assumeIsolated { me.refresh() } }
        }, Unmanaged.passUnretained(self).toOpaque())
        _ = AXIsProcessTrustedWithOptions(["AXTrustedCheckOptionPrompt": true] as CFDictionary)
        refresh()
    }

    private func refresh() {
        let degrees = Screen.degrees
        item.button?.image = NSImage(
            systemSymbolName: degrees == 0 ? "rectangle.landscape.rotate" : "rectangle.portrait.rotate",
            accessibilityDescription: "rotate")
        _ = pointer.start()
        pointer.quarters = mouseRotatesWith ? 0 : Int(degrees) / 90
    }

    func menuNeedsUpdate(_ menu: NSMenu) {
        refresh()
        menu.removeAllItems()
        let degrees = Screen.degrees
        for (title, dir) in [("Rotate Left", Direction.left), ("Rotate Right", .right), ("Reset", .reset)] {
            let m = menu.addItem(withTitle: title, action: #selector(rotate(_:)), keyEquivalent: "")
            m.target = self
            m.representedObject = dir.rawValue
            m.state = degrees == dir.degrees ? .on : .off
        }
        menu.addItem(.separator())
        let mouse = menu.addItem(withTitle: "Mouse Rotates With Screen", action: #selector(toggleMouse), keyEquivalent: "")
        mouse.target = self
        mouse.state = mouseRotatesWith ? .on : .off
        if !pointer.running {
            let warn = menu.addItem(withTitle: "⚠︎ Grant Accessibility so the mouse can stay put…",
                                    action: #selector(openAccessibility), keyEquivalent: "")
            warn.target = self
        }
        if !lastError.isEmpty { menu.addItem(withTitle: "⚠︎ \(lastError)", action: nil, keyEquivalent: "") }
        menu.addItem(.separator())
        menu.addItem(withTitle: "Quit rotate", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
    }

    @objc private func rotate(_ sender: NSMenuItem) {
        do {
            try Screen.rotate(Direction(rawValue: sender.representedObject as! String)!)
            lastError = ""
        } catch { lastError = "\(error)" }
        refresh()
    }

    @objc private func toggleMouse() {
        MouseSetting.rotatesWith = !mouseRotatesWith  // the posted notification updates us like any CLI write
    }

    @objc private func openAccessibility() {
        NSWorkspace.shared.open(URL(string: "x-apple.systempreferences:com.apple.preference.security?Privacy_Accessibility")!)
    }
}

MainActor.assumeIsolated {
    let app = NSApplication.shared
    let delegate = AppDelegate()
    app.delegate = delegate
    app.setActivationPolicy(.accessory)
    app.run()
}
